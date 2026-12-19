"""Change 29: a comparison's band belongs to the quantities it compares."""

from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.model.compile import compile_text
from napkin.program.build import (
    BOOL,
    Builder,
    after,
    assign,
    event,
    formula,
    named,
    q,
    start,
    this,
    value,
    within,
)
from napkin.program.config import Configuration, Numerics, Request
from napkin.program.record import Key
from tests import texts
from tests.comparison_bands import band_samples
from tests.engine.test_solver_memberships import plant
from tests.reference.from_program import run_of, value_at

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}, 'mL': ({'volume': 1}, Fraction(1, 1000))}


def values(program, configuration, names, reader):
    keys = [Key('tank', (name,)) for name in names]
    if reader == 'reference':
        oracle, failure = run_of(program, configuration)
        assert failure is None
        return [value_at(oracle, program, key, 1) for key in keys]
    record = run(program, configuration)
    assert record.failure is None
    return [v.values[0] for v in read(record, program, keys, [1])]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize(('rtol', 'near'), [(1e-9, True), (1e-11, False)])
def test_a_literal_creation_number_preserves_the_selected_quantity(reader, rtol, near):
    """A fixed natural key can select only one member. A field key or an input can select both."""
    model = compile_text(
        """scenario "One row or many"
    horizon 1 h
Entry:
    input size = 1
    x: number = 0 scale this.size
    k = formula(1)
first: Entry
second: Entry
    size = 100
    k = formula(100)
rows = Entry.instances
subset = Entry.instances.where(size <= 1)
input idx = 0
tank:
    direct = formula(Entry.instances.at(0).x == 0.000000005)
    alias = formula(rows.at(0).x == 0.000000005)
    kept = formula(Entry.instances.where(true).at(0).x == 0.000000005)
    near = formula(<second, first>.at(0.9999999995).x == 0.000000005)
    cancelled = formula(Entry.instances.at(0).x - first.x == 0.00000000001)
    varying = formula(rows.at(idx).x == 0.000000005)
    rekeyed = formula(Entry.instances.by(size).at(1).x == 0.000000005)
    filtered = formula(subset.at(0).x == 0.000000005)
    fixed_factor = formula(first.x * rows.at(0).k == 0.000000005)
    varying_factor = formula(first.x * rows.at(idx).k == 0.000000005)
""",
        UNITS,
    )
    config = Configuration(Request(1), numerics=Numerics(rtol=rtol))
    expected = {
        'direct': False,
        'alias': False,
        'kept': False,
        'near': near,
        'cancelled': False,
        'varying': True,
        'rekeyed': True,
        'filtered': True,
        'fixed_factor': False,
        'varying_factor': True,
    }
    assert values(model.program, config, expected, reader) == list(expected.values())


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_formula_alias_preserves_an_exact_literal_factor_and_a_stored_number_has_its_own_floor(reader):
    """The factor is 1/8 either way, so the product has floor 2/8. A stored factor has floor 1."""
    model = compile_text(
        """scenario "A small residual"
    horizon 1 h
tank:
    x: number = 0 scale 2
    a = formula(10000000000000000)
    k = formula(this.a + 0.125 - this.a)
    inline = formula(10000000000000000 + 0.125 - 10000000000000000)
    stored: number = 0.125
    named = formula(this.x * this.k == 0.000000000125)
    direct = formula(this.x * this.inline == 0.000000000125)
    outside = formula(this.x * this.k == 0.000000001)
    inside = formula(this.x * this.stored == 0.000000001)
""",
        UNITS,
    )
    names = ['k', 'inline', 'named', 'direct', 'outside', 'inside']
    assert values(model.program, model.configuration, names, reader) == [
        0.125,
        0.125,
        True,
        True,
        False,
        True,
    ]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_named_end_of_a_clip_gives_the_same_midpoint_as_an_inline_literal(reader):
    """The midpoint factor is 1.00000000025. Its band includes a gap just beyond the lower value's."""
    model = compile_text(
        """scenario "Two nearby ends"
    horizon 1 h
tank:
    x: number = 0
    a = formula(1.0000000005)
    named = formula(this.x * clip(0, this.a, 1) == 0.000000001000000000125)
    direct = formula(this.x * clip(0, 1.0000000005, 1) == 0.000000001000000000125)
""",
        UNITS,
    )
    assert values(model.program, model.configuration, ['named', 'direct'], reader) == [True, True]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize('count', [16, 17, 20])
def test_a_divisor_uses_the_smallest_nonzero_size_after_its_offset(reader, count):
    """8 is an interior choice. After subtracting 8.125 it gives floor 2 / (1/8) = 16."""
    choice = ''.join(f'{i} if this.which == {i} else ' for i in range(1, count)) + str(count)
    model = compile_text(
        f"""scenario "An offset divisor"
    horizon 1 h
tank:
    input which = 8
    x: number = 0 scale 2
    k = formula({choice})
    ratio = formula(this.x / (this.k - 8.125))
    inside = formula(this.ratio == 0.000000005)
    outside = formula(this.ratio == 0.000000017)
""",
        UNITS,
    )
    assert values(model.program, model.configuration, ['k', 'inside', 'outside'], reader) == [8, True, False]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_declared_scales_govern_a_comparison_in_both_orders(reader):
    """The sample exceeds its own band and the band for one mL, and lies inside the coarse peer's band."""
    _, sample_l = band_samples(Configuration(Request(1)), 0.001)
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('signal', 'L', sample_l, scale=sample_l),
        value('alias', 'L', formula(this.signal)),
        value('coarse', 'L', 0),
        value('drop', 'mL', 1000 * sample_l),
        value('fine', BOOL, formula(this.signal == q(0, 'L'))),
        value('backwards', BOOL, formula(q(0, 'L') == this.alias)),
        value('peers', BOOL, formula(this.signal == this.coarse)),
        value('reverse_peers', BOOL, formula(this.coarse == this.signal)),
        value('millilitres', BOOL, formula(this.drop == q(0, 'L'))),
        value('flag', '', 0),
        event('check', after(q(1, 'h'), assign(this.flag, 1), when=this.signal <= this.coarse)),
    )
    b.setup(start(named('tank').check))
    names = ['fine', 'backwards', 'peers', 'reverse_peers', 'millilitres', 'flag']
    assert values(b.finish(), Configuration(Request(1)), names, reader) == [
        False,
        False,
        True,
        True,
        False,
        1,
    ]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize(('precision', 'equal'), [(1e-9, False), (1e-6, True)])
def test_a_configured_band_applies_to_formulas_and_guards(reader, precision, equal):
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('level', 'L', 1.0000005),
        value('flag', '', 0),
        value('answer', BOOL, formula(this.level <= q(1, 'L'))),
        event('check', after(q(1, 'h'), assign(this.flag, 1), when=this.answer)),
    )
    b.setup(start(named('tank').check))
    cfg = Configuration(Request(1), numerics=Numerics(rtol=precision))
    assert values(b.finish(), cfg, ['answer', 'flag'], reader) == [equal, int(equal)]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_membership_whose_ends_compare_equal_is_valid(reader):
    config = Configuration(Request(1))
    inside, _ = band_samples(config, 0.3)
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('lo', 'L', 0.3 + inside),
        value('hi', 'L', 0.3),
        value('accepted', BOOL, formula(within(q(0.3, 'L'), this.lo, this.hi))),
    )
    assert values(b.finish(), Configuration(Request(1)), ['accepted'], reader) == [True]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_an_in_band_inverted_solver_interval_has_one_admissible_point(reader):
    """The midpoint of the two known ends is 0.300000000025 L/h."""
    config = Configuration(Request(1))
    inside, _ = band_samples(config, 0.3)
    midpoint = 0.300000000025
    p = plant(midpoint + inside / 2, midpoint - inside / 2)
    rate = Key('clinic', ('use', 'actual_rate'))
    if reader == 'reference':
        oracle, failed = run_of(p, config)
        assert failed is None
        found = value_at(oracle, p, rate, 1)
    else:
        record = run(p, config)
        assert record.failure is None
        found = read(record, p, [rate], [1])[0].values[0]
    assert float(found) == pytest.approx(0.300000000025, abs=1e-13)


def test_compilation_accepts_constant_interval_ends_within_the_band():
    from napkin.model.compile import compile_text
    from tests.program.examples import UNITS as units

    model = compile_text(
        """scenario "Near interval"
    horizon 1 h

tank:
    level: L = 0.3 L
    ready = formula(this.level in [0.30000000005 L, 0.3 L])
""",
        units,
    )
    assert values(model.program, model.configuration, ['ready'], 'engine') == [True]


@pytest.mark.deep
@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize('magnitude', ['0.001', '0.3', '1', '1000', '1000000000'])
def test_each_relation_at_its_own_scale(magnitude, reader):
    at = Fraction(magnitude)
    (relative_band,) = band_samples(Configuration(Request(1)), 1, multiples=(1,))
    gap = at * Fraction(str(relative_band))
    for multiplier in (0, Fraction(1, 4), 4, -4):
        delta = multiplier * gap
        b = Builder(UNITS)
        b.entity(
            'tank',
            value('amount', 'L', at + delta, scale=at),
            *(
                value(name, BOOL, formula(test))
                for name, test in (
                    ('eq', this.amount == q(at, 'L')),
                    ('ne', this.amount != q(at, 'L')),
                    ('le', this.amount <= q(at, 'L')),
                    ('lt', this.amount < q(at, 'L')),
                    ('ge', this.amount >= q(at, 'L')),
                    ('gt', this.amount > q(at, 'L')),
                )
            ),
        )
        sign = 0 if abs(multiplier) < 1 else 1 if multiplier > 0 else -1
        assert values(
            b.finish(), Configuration(Request(1)), ['eq', 'ne', 'le', 'lt', 'ge', 'gt'], reader
        ) == [
            sign == 0,
            sign != 0,
            sign <= 0,
            sign < 0,
            sign >= 0,
            sign > 0,
        ]


@pytest.mark.parametrize('through_choice', [False, True], ids=['direct', 'selected-formula'])
def test_sparse_template_filters_each_member_at_its_own_scale(through_choice):
    """All four tanks hold the same small signal. Only the rows with scale 1 L count it as zero: their
    requests start at 1 L/h, the finer rows' at 7 L/h. A choice of a coarse and a fine value has the
    larger floor of the two on every row (docs/language/numerics.md): every row counts the signal as
    zero. A signal outside both bands is zero on no row."""
    from napkin.engine.field import at_start
    from napkin.engine.timeline import Plan, Run
    from napkin.program.build import endpoint, flow, ifelse, input_

    cfg = Configuration(Request(1), method='sparse')

    def requests(sample_l):
        b = Builder(UNITS)
        supply = b.entity('supply', value('stock', 'L', 100, lower=0))
        extra = ()
        signal = this.signal
        if through_choice:
            extra = (
                value('coarse', 'L', sample_l, scale=1),
                value('fine', 'L', sample_l, scale=0.001),
                value(
                    'selected', 'L', formula(ifelse(this.resolution > q(0.1, 'L'), this.coarse, this.fine))
                ),
            )
            signal = this.selected + q(0, 'L')
        cell = b.template(
            'Cell',
            input_('resolution', 'L', 1),
            value('signal', 'L', sample_l, scale=this.resolution),
            *extra,
            value('water', 'L', 1, lower=0, inflow=endpoint(capacity=q(12, 'L/h'))),
            flow(
                'fill',
                supply.stock,
                this.water,
                request=formula(ifelse(signal == q(0, 'L'), this.water / q(1, 'h'), q(7, 'L/h'))),
            ),
        )
        b.table('cells', cell, [{'resolution': x} for x in (1, 0.001, 1, 0.001)])
        program = b.finish()
        timeline = Run(Plan.of(program, cfg))
        assert all(way.method == 'sparse' for way in at_start(timeline)[2])
        record = run(program, cfg)
        assert record.failure is None
        names = [Key(f'cells[{i}]', ('fill', 'actual_rate')) for i in range(4)]
        return [series.values[0] for series in read(record, program, names, [0])]

    _, inside = band_samples(cfg, 0.001)  # outside the fine band, inside the coarse one
    _, outside = band_samples(cfg, 1)
    assert requests(inside) == ([1, 1, 1, 1] if through_choice else [1, 7, 1, 7])
    assert requests(outside) == [7, 7, 7, 7]


def test_two_declared_solvers_keep_their_concrete_rows_comparison_scales():
    from napkin.program.build import (
        SOURCE,
        constraint,
        flow,
        given,
        ifelse,
        input_,
        local,
        maximize,
        solve_for,
        solver,
    )

    config = Configuration(Request(1))
    _, sample_l = band_samples(config, 0.001)
    b = Builder(UNITS)
    cell = b.template(
        'Cell',
        input_('resolution', 'L', 1),
        value('signal', 'L', sample_l, scale=this.resolution),
        value('limit', 'L/h', formula(ifelse(this.signal == q(0, 'L'), q(1, 'L/h'), q(7, 'L/h')))),
        value('water', 'L', 0),
        flow('fill', SOURCE, this.water, request=q(10, 'L/h')),
        solver(
            'dispatch',
            given('pipe', this.fill),
            given('limit', this.limit),
            solve_for(local.pipe.actual_rate),
            constraint(local.pipe.actual_rate <= local.limit),
            maximize(local.pipe.actual_rate),
        ),
    )
    b.table('cells', cell, [{'resolution': 1}, {'resolution': 0.001}])
    program = b.finish()
    record = run(program, config)
    oracle, failure = run_of(program, config)
    assert record.failure is None and failure is None
    for i, expected in enumerate((1, 7)):
        keys = [Key(f'cells[{i}]', steps) for steps in [('limit',), ('fill', 'actual_rate'), ('water',)]]
        for result, key in zip(read(record, program, keys, [1]), keys, strict=True):
            assert result.values == (expected,)
            assert value_at(oracle, program, key, 1) == expected


def test_an_inclusive_guard_does_not_prove_a_roundoff_value_nonnegative():
    """x = -1e-11 holds x >= 0 but has no real square root."""
    from napkin.core import intervals
    from napkin.core.errors import ExpressionError
    from napkin.core.units import UnitRegistry

    prove = intervals.prover({'x': (-1, 1)}, UnitRegistry({}))
    with pytest.raises(ExpressionError, match='sqrt argument is nonnegative'):
        prove(texts.read('sqrt(x) if x >= 0 else 0'))


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_solver_locals_inverted_domain_uses_its_own_band(reader):
    from napkin.program.build import solver, unknown

    b = Builder(UNITS)
    b.entity('tank', solver('share', unknown('yielded', 'L', lower=q(0.30000000005, 'L'), upper=q(0.3, 'L'))))
    model = b.finish()
    cfg = Configuration(Request(1))
    key = Key('tank', ('share', 'yielded'))
    if reader == 'reference':
        oracle, failed = run_of(model, cfg)
        assert failed is None
        amount = value_at(oracle, model, key, 1)
    else:
        record = run(model, cfg)
        assert record.failure is None
        amount = read(record, model, [key], [1])[0].values[0]
    assert float(amount) == pytest.approx(0.300000000025, abs=1e-13)


@pytest.mark.parametrize('reader', ['engine', 'reference'])
@pytest.mark.parametrize('declared', ['coarse', 'fine'])
def test_a_redefined_alias_has_the_largest_floor_of_every_definition(reader, declared):
    """At 1 h the alias of one value becomes an alias of the other, of a coarse value and a fine one in
    either order. Its floor is the larger of every definition that the program can make, the coarse
    1 L, before the change as after: a sample inside the coarse band and outside the fine one is zero
    at both times, a sample outside both bands at neither."""
    cfg = Configuration(Request(1))
    later = 'fine' if declared == 'coarse' else 'coarse'

    def zero(sample_l):
        b = Builder(UNITS)
        b.entity(
            'tank',
            value('coarse', 'L', sample_l, scale=1),
            value('fine', 'L', sample_l, scale=0.001),
            value('alias', 'L', formula(getattr(this, declared))),
            value('zero', BOOL, formula(this.alias == q(0, 'L'))),
            event('change', after(q(1, 'h'), assign(this.alias, formula(getattr(this, later))))),
        )
        b.setup(start(named('tank').change))
        program = b.finish()
        key = Key('tank', ('zero',))
        if reader == 'reference':
            oracle, failure = run_of(program, cfg)
            assert failure is None
            return tuple(value_at(oracle, program, key, t) for t in (1, 0))
        record = run(program, cfg)
        assert record.failure is None
        return read(record, program, [key], [1, 0])[0].values

    _, inside = band_samples(cfg, 0.001)
    _, outside = band_samples(cfg, 1)
    assert zero(inside) == (True, True)
    assert zero(outside) == (False, False)


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_request_that_a_stage_can_capture_has_the_floor_of_its_unit(reader):
    """At 1 h a stage puts the number that the fine formula of a request gives in place of it. The
    number counts with the size of its unit, 1 L/h, and the request has the larger floor of its two
    definitions, before the capture as after: a sample inside that band and outside the fine one is
    zero at each time, a sample outside it at none."""
    from napkin.program.build import SINK, flow

    cfg = Configuration(Request(2))

    def zero(sample):
        b = Builder(UNITS)
        b.entity(
            'tank',
            value('stock', 'L', 1, lower=0),
            value('fine', 'L/h', sample, scale=1e-12),
            flow('pipe', this.stock, SINK, request=formula(this.fine)),
            value('zero', BOOL, formula(this.pipe.request == q(0, 'L/h'))),
            event('capture', after(q(1, 'h'), assign(this.pipe.request, this.fine))),
        )
        b.setup(start(named('tank').capture))
        program = b.finish()
        key, times = Key('tank', ('zero',)), (1, 0, 2)
        if reader == 'reference':
            oracle, failure = run_of(program, cfg)
            assert failure is None
            return tuple(value_at(oracle, program, key, at) for at in times)
        record = run(program, cfg)
        assert record.failure is None
        return read(record, program, [key], list(times))[0].values

    _, inside = band_samples(cfg, 0.001)
    _, outside = band_samples(cfg, 1)
    assert zero(inside) == (True, True, True)
    assert zero(outside) == (False, False, False)


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_starting_predicate_reads_a_later_fields_declared_scale(reader):
    """The boolean initializes first. The later field’s fine band separates its sample from zero."""
    from napkin.program.build import input_

    _, sample_l = band_samples(Configuration(Request(1)), 0.001)
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('fine_zero', BOOL, this.fine == q(0, 'L')),
        value('coarse_zero', BOOL, this.coarse == q(0, 'L')),
        value('fine', 'L', sample_l, scale=this.resolution),
        value('coarse', 'mL', 1000 * sample_l, scale=this.wide),
        input_('resolution', 'L', 0.001),
        input_('wide', 'L', 1),
    )
    assert values(b.finish(), Configuration(Request(1)), ['fine_zero', 'coarse_zero'], reader) == [
        False,
        True,
    ]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_fine_concentration_keeps_its_scale_in_inline_and_named_arithmetic(reader):
    """The concentration exceeds its fine band and falls inside a band based on the coarse scale."""
    u = 'mol/m3'
    b = Builder({**UNITS, 'mol': {'substance': 1}, 'm3': {'volume': 1}})
    fields = [
        value('c', u, 1e-12, scale=1e-12),
        value('coarse', u, 0, scale=1),
        value('offset', u, formula(this.c + q(0, u))),
        value('fixed', u, formula(this.offset), scale=1),
    ]
    zero = q(0, u)
    checks = {
        'direct': this.c > zero,
        'inline': this.c + zero > zero,
        'backwards': zero < this.offset,
        'overridden': this.fixed > zero,
        'peers': this.c + this.coarse > zero,
        'peers_reversed': this.coarse + this.c > zero,
    }
    b.entity('tank', *fields, *(value(k, BOOL, formula(v)) for k, v in checks.items()))
    assert values(b.finish(), Configuration(Request(1)), checks, reader) == [
        True,
        True,
        True,
        False,
        False,
        False,
    ]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_choice_has_the_larger_floor_of_its_sides(reader):
    """A choice of a coarse value and a fine formula, named or inline, has the larger floor of the two,
    whichever side its condition selects (docs/language/numerics.md): the selected fine concentration
    lies inside the coarse band, and a concentration outside both bands is positive."""
    from napkin.program.build import ifelse

    u = 'mol/m3'
    zero = q(0, u)
    checks = {
        'selected': this.chosen > zero,
        'selected_inline': ifelse(this.fine_first, this.coarse, this.offset) > zero,
    }

    def positive(c):
        b = Builder({**UNITS, 'mol': {'substance': 1}, 'm3': {'volume': 1}})
        fields = [
            value('c', u, c, scale=1e-12),
            value('coarse', u, 0, scale=1),
            value('offset', u, formula(this.c + q(0, u))),
            value('fine_first', BOOL, False),
            value('chosen', u, formula(ifelse(this.fine_first, this.coarse, this.offset))),
        ]
        b.entity('tank', *fields, *(value(k, BOOL, formula(v)) for k, v in checks.items()))
        return values(b.finish(), Configuration(Request(1)), checks, reader)

    assert positive(1e-12) == [False, False]
    assert positive(2e-9) == [True, True]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_rescaled_quantity_and_its_literal_threshold_keep_the_same_band(reader):
    """Both rescalings preserve the signal’s distance from zero and its distance from the threshold in bands."""
    inside_l, outside_l = band_samples(Configuration(Request(1)), 0.001)
    # Multiplication by 0.001 and the conversion from L to mL cancel in the numeric threshold.
    threshold_ml = outside_l - inside_l
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('signal', 'L', outside_l, scale=0.001),
        value('small', 'mL', formula(0.001 * this.signal)),
        value('multiply', BOOL, formula(this.small > q(0, 'mL'))),
        value('divide', BOOL, formula(q(0, 'L') < this.signal / 1000)),
        value('scaled_inside', BOOL, formula(this.small <= q(threshold_ml, 'mL'))),
    )
    assert values(b.finish(), Configuration(Request(1)), ['multiply', 'divide', 'scaled_inside'], reader) == [
        True,
        True,
        True,
    ]


def test_a_sparse_choice_has_the_larger_floor_of_its_sides_on_each_row():
    """On each row one side of the choice has the scale 1 L and the other 0.001 L: the choice has the
    larger floor, whichever side the row selects. Its 1e-9 L band contains 5e-11 L on every row, and
    5e-9 L lies outside both bands on every row."""
    import numpy as np

    from napkin.core import arrays
    from napkin.core.units import UnitRegistry

    units = UnitRegistry({})
    scales = {'a': 1.0, 'b': 0.001}
    units.comparisons.named = lambda n: (1, scales[n])
    node = texts.read('(c + 0 if pick else d + 0) > 0')
    bindings = {'c': ('a', 'b', 'a', 'b'), 'd': ('b', 'a', 'b', 'a'), 'pick': ('a',) * 4}
    for sample, expected in ((5e-11, [False] * 4), (5e-9, [True] * 4)):
        env = {'c': np.full(4, sample), 'd': np.full(4, sample), 'pick': np.array([True, True, False, False])}
        assert list(arrays.values(node, env, units, 4, bindings)) == expected


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_repeated_reads_of_one_quantity_have_the_same_floor_as_a_literal_multiple(reader):
    """Twice x exceeds one band and falls inside twice that band.
    Subtracting its alias leaves zero contribution from x, so y keeps its fine scale."""
    (x,) = band_samples(Configuration(Request(1)), 1, multiples=(0.75,))
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('x', 'L', x, scale=1),
        value('y', 'L', 1e-12, scale=1e-12),
        value('alias', 'L', formula(this.x + q(0, 'L'))),
        value('doubled', BOOL, formula(2 * this.x > q(0, 'L'))),
        value('added', BOOL, formula(this.x + this.alias > q(0, 'L'))),
        value('cancelled', BOOL, formula(this.x + this.y - this.alias > q(0, 'L'))),
    )
    assert values(b.finish(), Configuration(Request(1)), ['doubled', 'added', 'cancelled'], reader) == [
        False,
        False,
        True,
    ]


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_named_choice_has_the_largest_floor_of_its_sides_at_every_time(reader):
    """The fine side's scale is 1e-12 L, the coarse side's 1 L. Before and after the switch the choice
    has the larger floor, 1 L: a value of 1e-12 L lies inside its band, and a value outside both bands
    is positive at each time. The unselected arm divides by zero: a floor evaluates no side, and a
    division by zero adds nothing to it."""
    from napkin.program.build import ifelse

    def positive(amount):
        b = Builder(UNITS)
        b.entity(
            'tank',
            value('fine', 'L', amount, scale=1e-12),
            value('coarse', 'L', amount, scale=1),
            value('switched', BOOL, False),
            value('choice', 'L', formula(ifelse(this.switched, this.fine, this.coarse))),
            value(
                'guarded',
                'L',
                formula(
                    ifelse(this.switched, this.choice, ifelse(this.switched, this.fine / 0, this.choice))
                ),
            ),
            value('positive', BOOL, formula(this.guarded > q(0, 'L'))),
            event('narrow', after(q(1, 'h'), assign(this.switched, True))),
        )
        b.setup(start(named('tank').narrow))
        program, cfg = b.finish(), Configuration(Request(1))
        key = Key('tank', ('positive',))
        if reader == 'reference':
            oracle, failed = run_of(program, cfg)
            assert failed is None
            return tuple(value_at(oracle, program, key, t) for t in (1, 0, 1))
        record = run(program, cfg)
        assert record.failure is None
        return read(record, program, [key], [1, 0, 1])[0].values

    assert positive(1e-12) == (False, False, False)
    assert positive(2e-9) == (True, True, True)


@pytest.mark.deep
@pytest.mark.parametrize('power', [0.5, 1, 2, 3])
def test_a_power_transforms_the_floor_in_the_results_units(power):
    """x = 1e-12 is a billion bands above zero. Its power has the same relative margin."""
    from napkin.core import arrays, evaluation
    from napkin.core.units import UnitRegistry

    units = UnitRegistry({})
    units.comparisons.named = lambda name: (1, 1e-12)
    n = texts.read(f'x ** {power} > 0')
    env = {'x': 1e-12}
    assert evaluation.value(n, env, units)
    assert evaluation.program([], [n], units=units, write=False)(env, units) == (True,)
    assert arrays.values(n, env, units, 1)


@pytest.mark.parametrize('reader', ['engine', 'checkpoint', 'reference'])
@pytest.mark.parametrize('other', [1, 1e-12], ids=['coarse', 'fine'])
def test_an_occurrence_formula_has_the_floor_of_its_declared_unit(reader, other):
    """The sample, a formula of an occurrence, chooses a value of scale 1e-12 L or one of scale
    `other`: its floor is the size of its declared unit, 1 L, as for each occurrence of its event,
    whatever it can choose, while it runs, when it finishes at hour one and after the source changes
    sides at hour two, also through a checkpoint. A sample of 1e-12 L lies inside that band at each
    time, and a sample outside it is positive."""
    from napkin.engine.timeline import Plan, Run, dumps, loads
    from napkin.program.build import ifelse, t
    from napkin.program.checkpoint import Breakpoint

    def positive(amount):
        b = Builder(UNITS)
        tank = b.entity(
            'tank',
            value('fine', 'L', amount, scale=1e-12),
            value('coarse', 'L', amount, scale=other),
            value('pick', BOOL, True),
            event(
                'job',
                value('sample', 'L', formula(ifelse(this.pick, this.fine, this.coarse))),
                after(q(1, 'h')),
            ),
            event('change', after(q(2, 'h'), assign(this.pick, False))),
            value('sample_positive', BOOL, formula(this.job.occurrences.at(t).sample > q(0, 'L'))),
        )
        b.setup(start(tank.job), start(tank.change))
        p, cfg = b.finish(), Configuration(Request(3))
        key, times = Key('tank', ('sample_positive',)), [3, 0, 1, 2]
        if reader == 'reference':
            oracle, failure = run_of(p, cfg)
            assert failure is None
            return [value_at(oracle, p, key, at) for at in times]
        if reader == 'checkpoint':
            machine = Run(Plan.of(p, cfg), (Breakpoint('tank.change.step[0]'),))
            checkpoint = machine.run()
            record = Run.restored(Plan.of(p, cfg), loads(dumps(checkpoint))).resume()
        else:
            record = run(p, cfg)
        assert record.failure is None
        return list(read(record, p, [key], times)[0].values)

    assert positive(1e-12) == [False] * 4
    assert positive(2e-9) == [True] * 4


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_table_key_has_the_largest_floor_of_the_rows_it_can_select(reader):
    """At 1 h the table switches from row 0, whose scale is 1 L, to row 1, whose scale is 0.001 L. The
    keyed read can select either row: its floor is the larger, 1 L, at each time. A sample inside the
    coarse band and outside the fine one is zero at each time; a sample outside both bands is
    positive."""
    from napkin.program.build import input_, t

    cfg = Configuration(Request(2))

    def positive(sample_l):
        b = Builder(UNITS)
        row = b.template(
            'Reading',
            input_('hour', 'h', 0),
            input_('resolution', 'L', 1),
            value('sample', 'L', sample_l, scale=this.resolution),
        )
        b.table('readings', row, [{'hour': 0, 'resolution': 1}, {'hour': 1, 'resolution': 0.001}])
        sample = row.instances.by('hour').at(t).sample
        b.entity('tank', value('positive', BOOL, formula(sample > q(0, 'L'))))
        program = b.finish()
        key, times = Key('tank', ('positive',)), (1, 0, 2)
        if reader == 'reference':
            oracle, failed = run_of(program, cfg)
            assert failed is None
            return tuple(value_at(oracle, program, key, at) for at in times)
        record = run(program, cfg)
        assert record.failure is None
        return read(record, program, [key], list(times))[0].values

    _, inside = band_samples(cfg, 0.001)
    _, outside = band_samples(cfg, 1)
    assert positive(inside) == (False, False, False)
    assert positive(outside) == (True, True, True)


@pytest.mark.parametrize(
    ('expression', 'scale', 'wanted'),
    [
        ('(x - x + 1) ** -1 > 0', 1, True),
        ('x ** 2 > 0', 1e200, False),
        ('x ** -2 > 0', 1e-200, False),
        ('x ** 2 / 1e200 + 1e192 > 0', 1e200, True),
        ('x ** -2 / 1e200 + 1e192 > 0', 1e-200, True),
        ('(x ** 2 - 1) * 1e200 + 1e-250 > 0', 1e-200, False),
        ('(x ** -2 - 1) * 1e200 + 1e-250 > 0', 1e200, False),
        ('x * x / 1e200 + 1e192 > 0', 1e200, True),
        ('(x * x - 1) * 1e200 + 1e-250 > 0', 1e-200, False),
        ('(x / y - 1) * 1e200 + 1e-250 > 0', 1e-200, False),
        ('(x * 1e200 - x * 1e200) + 1 > 0', 1e200, True),
        ('q(0, "huge") ** 2 == 0', 1, True),
    ],
)
def test_finite_comparisons_keep_the_scale_through_large_and_small_intermediates(expression, scale, wanted):
    """x = y = 1. An intermediate floor of 1e400 divided by 1e200 gives
    a band of 1e191. A floor of 1e-400 times 1e200 gives a band of 1e-209.
    Exact cancellation leaves zero uncertainty from that quantity."""
    import numpy as np

    from napkin.core import arrays, evaluation
    from napkin.core.units import UnitSystem

    registry = UnitSystem({'huge': {'dimensions': {'volume': 1}, 'scale': 1e200}})
    registry.comparisons.named = lambda n: (1.0, scale if n == 'x' else 1e200)
    node = texts.read(expression)
    env = {'x': 1.0, 'y': 1.0}
    assert evaluation.value(node, env, registry) == wanted
    assert evaluation.program([], [node], units=registry, write=False)(env, registry) == (wanted,)
    assert np.all(arrays.values(node, {k: np.ones(2) for k in env}, registry, 2) == wanted)


@pytest.mark.parametrize('reader', ['engine', 'reference'])
def test_a_product_with_a_large_intermediate_floor_can_be_rescaled(reader):
    """Dividing the product scale of 1e400 by 1e200 gives a finite band. The offset lies outside it."""
    _, offset = band_samples(Configuration(Request(1)), 1e200)
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('x', '', 1, scale=1e200),
        value('positive', BOOL, formula(this.x * this.x / 1e200 + offset > 0)),
    )
    assert values(b.finish(), Configuration(Request(1)), ['positive'], reader) == [True]


def test_a_large_floor_gives_a_finite_band_before_comparing():
    """A 1e310 floor has a 1e301 band. The squares 1e300 and 1e302 lie on opposite sides."""
    import numpy as np

    from napkin.core import arrays, evaluation
    from napkin.core.units import UnitRegistry

    units = UnitRegistry({})
    units.comparisons.named = lambda n: (1.0, 1e155)
    n = texts.read('x ** 2 > 0')
    env = {'x': np.array([1e150, 1e151])}
    assert [evaluation.value(n, {'x': x.item()}, units) for x in env['x']] == [False, True]
    assert list(arrays.values(n, env, units, 2, {'x': ('x0', 'x1')})) == [False, True]


@pytest.mark.parametrize('multiple', [0.1, 10])
def test_an_occurrence_formula_without_a_unit_counts_as_one_through_a_checkpoint(multiple):
    """The square of a value of scale 1e200 is a formula of an occurrence with no unit: its floor is
    one, as for each occurrence of its event, while it runs and after it finishes, also through a
    checkpoint. Divided by 1e200 its floor is 1e-200, so the band follows the offset: an offset of a
    tenth of the band at 1e200 is positive, as one of ten such bands."""
    from napkin.engine.timeline import Plan, Run, dumps, loads
    from napkin.program.build import t
    from napkin.program.checkpoint import Breakpoint

    cfg = Configuration(Request(3))
    (offset,) = band_samples(cfg, 1e200, multiples=(multiple,))
    b = Builder(UNITS)
    tank = b.entity(
        'tank',
        value('x', '', 1, scale=1e200),
        event('job', value('square', '', formula(this.x * this.x)), after(q(1, 'h'))),
        event('read_later', after(q(2, 'h'))),
        value('positive', BOOL, formula(this.job.occurrences.at(t).square / 1e200 + offset > 0)),
    )
    b.setup(start(tank.job), start(tank.read_later))
    program = b.finish()
    machine = Run(Plan.of(program, cfg), (Breakpoint('tank.read_later.step[0]'),))
    stopped = loads(dumps(machine.run()))
    restored = Run.restored(Plan.of(program, cfg), stopped).resume()
    for record in (run(program, cfg), restored):
        assert record.failure is None
        assert read(record, program, [Key('tank', ('positive',))], [3, 0])[0].values == (True, True)


@pytest.mark.parametrize(('scale', 'separate'), [(2e158, True), (4e158, False)])
def test_a_gap_and_band_outside_float_range_compare_at_their_own_magnitudes(scale, separate):
    """The gap from -1.7e308 to 1.7e308 is 3.4e308. It exceeds the 2e308
    band and is inside the 4e308 band. Both modeled operands remain finite."""
    import numpy as np

    from napkin.core import arrays, evaluation
    from napkin.core.units import UnitRegistry

    units = UnitRegistry({})
    units.comparisons.named = lambda n: (1.0, scale if n == 'x' else 1e159)
    n = texts.read('x*y + 1.7e308 > -1.7e308')
    env = {'x': 0.0, 'y': 0.0}
    assert evaluation.value(n, env, units) == separate
    assert evaluation.program([], [n], units=units, write=False)(env, units) == (separate,)
    assert list(arrays.values(n, {k: np.zeros(2) for k in env}, units, 2)) == [separate] * 2
