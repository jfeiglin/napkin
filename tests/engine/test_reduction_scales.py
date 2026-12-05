"""A sum, minimum or maximum over selected members compares at their scales (change 29)."""

import pytest

from napkin.engine import read, run
from napkin.engine.timeline.record import Reader
from napkin.program.build import (
    BOOL,
    SINK,
    Builder,
    after,
    assign,
    event,
    flow,
    fmax,
    fmin,
    formula,
    fsum,
    ifelse,
    input_,
    item,
    q,
    start,
    this,
    value,
)
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.comparison_bands import band_samples
from tests.reference.from_program import run_of, value_at

# Both samples fit inside the coarse unit band and exceed the fine declared scale's band.
FINE_SCALE = 1e-12
SMALL, LARGER = band_samples(Configuration(Request(1)), 1, multiples=(0.125, 0.25))
# Both samples lie outside the coarse unit band.
OUTSIDE = band_samples(Configuration(Request(1)), 1, multiples=(2, 4))


def check(program, reader, keys, times, expected):
    cfg = Configuration(Request(max(1, *times)))
    if reader == 'reference':
        oracle, failure = run_of(program, cfg)
        assert failure is None
        found = [[value_at(oracle, program, key, t) for t in times] for key in keys]
    else:
        record = run(program, cfg)
        assert record.failure is None
        curves = Reader(record, program)
        for key, row in zip(keys, expected, strict=True):
            assert [curves.history(key).at(t) for t in times] == row
        found = [list(h.values) for h in read(record, program, keys, times)]
    assert found == expected


@pytest.mark.parametrize('filtered', [False, True], ids=['all', 'where'])
@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_reduction_compares_with_the_same_scale_as_its_members(reader, filtered):
    """The small and larger samples both differ from zero at the fine declared scale. Their sum has the
    same scale as a+b. A `where` can select any member: its reductions have the largest floor of the
    members, the filtered-out 1 L scale (docs/language/numerics.md), whose band holds both samples.
    Samples outside both bands differ from zero in every form."""

    def program(small, larger):
        b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
        cell = b.template(
            'Cell',
            input_('kept', BOOL, True),
            input_('size', 'L', FINE_SCALE),
            input_('initial', 'L', small),
            input_('divisor', '', 1),
            value('c', 'L', formula(this.initial / this.divisor), scale=this.size),
        )
        a = b.member(cell, 'a')
        second = b.member(cell, 'b', initial=larger)
        if filtered:
            b.member(cell, 'excluded', size=1, kept=False, divisor=0)
        members = cell.instances.where(item.kept) if filtered else cell.instances
        zero = q(0, 'L')
        pairs = [
            ('sum', fsum(members.c), a.c + second.c),
            ('min', fmin(members.c), fmin(a.c, second.c)),
            ('max', fmax(members.c), fmax(a.c, second.c)),
        ]
        b.entity(
            'report',
            *(
                value(name + form, BOOL, formula(expression == zero))
                for name, reduced, explicit in pairs
                for form, expression in [('Members', reduced), ('Explicit', explicit)]
            ),
        )
        return b.finish()

    keys = [
        Key('report', (name + form,)) for name in ('sum', 'min', 'max') for form in ['Members', 'Explicit']
    ]
    check(program(SMALL, LARGER), reader, keys, [1], [[filtered], [False]] * 3)
    check(program(*OUTSIDE), reader, keys, [1], [[False]] * len(keys))


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize('choice', [True, False], ids=['choice', 'fine'])
def test_occurrence_sum_has_the_floor_of_every_occurrence_that_the_program_can_make(reader, choice):
    """Each sample is a formula of an occurrence, a choice of a fine and a coarse value or the fine one
    alone: its floor is the size of its declared unit, 1 L, as for each occurrence of its event, and so
    is that of their sum, before the second sample starts at hour two, after the first freezes, and
    after. The samples lie inside that band at each time; samples outside it do not."""
    chosen = ifelse(this.selectFine, this.fine, this.coarse) if choice else this.fine

    def program(amount):
        b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
        plant = b.entity(
            'plant',
            value('fine', 'L', amount, scale=FINE_SCALE),
            value('coarse', 'L', amount, scale=1),
            value('selectFine', BOOL, True),
            event(
                'sample',
                value('c', 'L', formula(chosen)),
                after(q(1, 'h')),
            ),
            event('again', after(q(2, 'h'), assign(this.selectFine, False), start(this.sample))),
            value('near', BOOL, formula(fsum(this.sample.occurrences.c) == q(0, 'L'))),
        )
        b.setup(start(plant.sample), start(plant.again))
        return b.finish()

    check(program(SMALL), reader, [Key('plant', ('near',))], [3, 0, 1, 2], [[True] * 4])
    check(program(OUTSIDE[0]), reader, [Key('plant', ('near',))], [3, 0, 1, 2], [[False] * 4])


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_subtracting_a_member_cancels_its_scale_in_a_sum(reader):
    b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
    cell = b.template('Cell', input_('size', 'L', FINE_SCALE), value('c', 'L', SMALL, scale=this.size))
    a = b.member(cell, 'a', size=1)
    b.member(cell, 'b')
    b.entity('report', value('near', BOOL, formula(fsum(cell.instances.c) - a.c == q(0, 'L'))))
    check(b.finish(), reader, [Key('report', ('near',))], [0], [[False]])


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize('outside', [False, True], ids=['equal-stores', 'outside-sink'])
@pytest.mark.parametrize('coarse', [True, False], ids=['coarse-flow', 'fine-pipe'])
def test_an_endpoint_reduction_has_the_largest_floor_of_every_flow_that_it_can_have(reader, outside, coarse):
    """The flows of an endpoint are a collection that grows during the run, and a `where` can select
    any of them: the reduction has the largest floor of every flow that the program can make at the
    endpoint, at each time: the coarse 1 L/h of the flow that its filter leaves out, or of the pipe of
    an event, which has the size of its unit whatever its request, before the pipe starts at hour one,
    while it runs and after it finishes at hour two. Both destination stores start at zero; the filter
    tells them apart by identity and keeps the pipe to either the included store or the outside SINK.
    The fine request lies inside that band; requests outside it differ from zero."""

    def program(amount):
        b = Builder({'h': {'time': 1}, 'L': {'volume': 1}})
        other = b.entity('other', value('stock', 'L', 0, lower=0))
        sink = b.entity('sink', value('stock', 'L', 0, lower=0))
        destination = SINK if outside else sink.stock
        kept = this.stock.outflow.flows.where(item.source == this.stock).where(other.stock != item.sink)
        left_out = [flow('other', this.stock, other.stock, request=formula(this.coarse))] if coarse else []
        plant = b.entity(
            'plant',
            value('stock', 'L', 1, lower=0),
            value('fine', 'L/h', amount, scale=FINE_SCALE),
            value('coarse', 'L/h', amount, scale=1),
            flow('base', this.stock, sink.stock, request=formula(this.fine)),
            *left_out,
            event(
                'extra',
                flow('pipe', this.stock, destination, request=formula(this.coarse if coarse else this.fine)),
                after(q(1, 'h')),
            ),
            event('add', after(q(1, 'h'), start(this.extra))),
            value('near', BOOL, formula(fsum(kept.request) == q(0, 'L/h'))),
        )
        b.setup(start(plant.add))
        return b.finish()

    check(program(SMALL), reader, [Key('plant', ('near',))], [3, 0, 1, 2], [[True] * 4])
    check(program(OUTSIDE[0]), reader, [Key('plant', ('near',))], [3, 0, 1, 2], [[False] * 4])
