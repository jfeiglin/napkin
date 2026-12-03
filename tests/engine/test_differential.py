"""Each small model on each method that can hold it, against the engine's own choice of method and the
references (`tests/engine/differential.py`).

The cases:

- each model of the reproductions of the audit (`tests/audit/models/`), with the keys that `tests/audit`
  reads, at the times that it reads them, at 0 h and at the horizon; against the reference interpreter
  where it covers the model, and against the reference of high precision for the models whose rates feed
  back on their stocks (`tests/audit/test_repro_feedback.py`);
- two small models that no other case has (`SMALL`), against the reference interpreter;
- the networks of `tests/engine/networks.py` (`network-<seed>`), with their keys at each quarter of an
  hour, against the reference interpreter where it covers the network.

On each case, the run of each method of `differential.methods` agrees with the run of the engine's own
choice (`default`) and with each reference; the default agrees with each reference.

`KNOWN` holds today's disagreements, each with the section of the audit that explains it (`new` for one
that the audit does not explain) and the package of the repair that removes it. A case with a row is a
strict xfail: when its methods agree, or other methods disagree, the test fails. The package that removes a disagreement deletes its row. `UNCOVERED`
holds the cases that the reference interpreter does not cover today, so that its coverage cannot fall
in silence.
"""

from __future__ import annotations

from contextlib import suppress
from fractions import Fraction

import pytest

from napkin.engine.timeline.record import key_of
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.audit.repro import UNITS, compiled
from tests.audit.test_repro_feedback import MODELS as FEEDBACK
from tests.audit.test_repro_feedback import precise
from tests.engine.differential import disagreements, methods, name_of, records
from tests.engine.networks import HORIZON, KINDS, TIMES, network
from tests.reference.errors import NotCovered
from tests.reference.from_program import run_of

# The models of the audit: (the keys that tests/audit reads, the times at which it reads them).
AUDIT = {
    'slide': (
        (
            'queue.fill.actual_rate',
            'sink.from_queue.actual_rate',
            'sink.rival.actual_rate',
            'queue.stock',
            'sink.stock',
        ),
        (0, 1, 2),
    ),
    'order_one_tank': (('src.f1.actual_rate', 'src.f2.actual_rate'), (0, 1)),
    'order_two_tanks': (('src.f1.actual_rate', 'src.f2.actual_rate'), (0, 1)),
    'tier': (
        ('pool.stock', 'pool.rival.actual_rate', 'line.make.served_fraction', 'line.ship.actual_rate'),
        (1, 10, 100),
    ),
    'big_legs': (('tank.water', 'tank.hours'), (0, 3, 5)),
    'big_legs_scaled': (('tank.water', 'tank.hours'), (0, 3, 5)),
    'refuse': (('tank.fill.actual_rate', 'tank.drain.actual_rate', 'tank.level'), (0, 1, 4)),
    'remedy_formula': (('tank.fill.actual_rate', 'tank.drain.actual_rate', 'tank.level'), (0, 1, 4)),
    'remedy_copy': (('tank.fill.actual_rate', 'tank.drain.actual_rate', 'tank.level'), (0, 1, 4)),
    'soft_request': (('tank.fill.actual_rate', 'tank.drain.actual_rate', 'tank.level'), (0, 4)),
    'goal_plain': (('tank.level', 'tank.grow.actual_rate'), (1, 10, 25, 100, 1000, 2000)),
    'goal_max': (('tank.level', 'tank.grow.actual_rate'), (1, 10, 25, 100, 1000, 2000)),
    'logistic': (('pop.x', 'pop.grow.actual_rate'), (1, 10, 25, 100, 1000, 2000)),
    'relay': (('plant.stock', 'plant.make.actual_rate'), (0, 2, 4, 6, 12, 24)),
    'pulse': (('tank.x', 'tank.seen'), (1, 5, 9.5, 10, 19)),
    'pulse_three_answers': (('tank.x', 'tank.seen'), (1, 5, 9.5, 10, 19)),
    'pulse_plan_picks_sparse': (('tank.x', 'tank.seen'), (1, 5, 9.5, 10, 19)),
    'pulse_resolution': (('tank.x', 'tank.seen'), (1, 5, 9.5, 10, 19)),
    'resume_rest': (
        ('plant.room_a', 'plant.room_b', 'plant.finished', 'plant.used', 'plant.mark'),
        (0, 1, 2, 3, 4, 5, 6),
    ),
}
# Small models that no other case has (`UNITS` of the audit): two outflows that empty a tank at 2.5 h,
# read at that instant; and a declared solver, whose set the methods `declared` and `moving_declared`
# hold.
TWO_OUTFLOWS = """scenario "Two outflows"
    horizon 6 h
tank:
    water: L = 10 L in [0, 20]
    flow a: this.water -> SINK
        request = 3 L/h
    flow b: this.water -> SINK
        request = 1 L/h
"""
SOLVER = """scenario "A solver"
    horizon 4 h
tank:
    water: L = 10 L in [0, 20]
    flow drain: this.water -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.drain.actual_rate
        constraints:
            this.drain.actual_rate <= 2 L/h
"""
SMALL = {
    'two_outflows': (TWO_OUTFLOWS, ('tank.water', 'tank.a.actual_rate', 'tank.b.actual_rate'), (1, 2.5, 4)),
    'solver': (SOLVER, ('tank.water', 'tank.drain.actual_rate'), (1, 2, 3)),
}
# The everyday networks: the cheapest seeds of 0-199 that agree with the reference and that, together,
# have each method that a network can have (158: family, lines, component and sparse) and each kind of
# request (158: constant; 141: keyed; 159: least; 157: time; 150: store), and two seeds whose rows of
# `KNOWN` go with package L3 (38: Component refuses; 105: a ring of stores).
EVERYDAY_SEEDS = (158, 141, 159, 157, 150, 38, 105)
# The deep profile: all the networks of 0-2199 (about 6 min with 2 workers).
DEEP_SEEDS = range(2200)

# The networks on which Component, the engine's own choice, refuses a store on its bound between moving
# flows, and Sparse completes: the reference covers each of them but 1960.
REFUSED = (
    *(38, 109, 129, 153, 189, 226, 256, 307, 422, 434, 445, 482, 530, 610, 650, 684, 710, 827, 904, 935),
    *(957, 1003, 1011, 1061, 1129, 1200, 1226, 1231, 1240, 1286, 1290, 1371, 1499, 1534, 1535, 1633),
    *(1699, 1714, 1775, 1791, 1800, 1821, 2037, 2118),
)
REFUSED_UNCOVERED = (1960,)
# The networks with a ring of stores on a bound: local sharing has no answer (sharing_undefined).
RINGS = (105, 657)
SEEDS_UNCOVERED = (
    *(105, 253, 305, 319, 348, 488, 556, 608, 657, 677, 731, 734, 748, 774, 925, 944, 989, 1108, 1136),
    *(1161, 1171, 1311, 1367, 1465, 1494, 1515, 1531, 1692, 1725, 1760, 1826, 1912, 1954, 1960, 1994),
    *(2100, 2124),
)


def rows(cases, methods, section, package, reason):
    return {(case, method): (section, package, reason) for case in cases for method in methods}


PLAIN = ('default', 'component', 'sparse')
MISSED = 'Sparse does not see x go above the mark inside one step: seen stays 0 L'
COMPONENT_REFUSES = (
    'Component, the default, refuses a store on its bound between moving flows (method_cannot_hold), '
    'where Sparse completes'
)
# Today's disagreements: {(case, method): (section of the audit, package, reason)}. The method is the
# run that disagrees with the default or with a reference, `default` for the default itself.
KNOWN = {
    **rows(
        ['goal_plain', 'logistic'],
        PLAIN,
        '3.1',
        'R1',
        'a request below zero at a trial state stops the run (bad_setting); Component records it at 0 h',
    ),
    **rows(
        ['goal_max'], PLAIN, '3.1', 'C2', 'no rest on the comparison of max(0 L, ...) (departure_unresolved)'
    ),
    **rows(['pulse', 'pulse_three_answers'], ['sparse'], '3.2', 'R1', MISSED),
    **rows(['pulse_plan_picks_sparse', 'pulse_resolution'], ['default', 'sparse'], '3.2', 'R1', MISSED),
    **rows(['refuse', 'remedy_formula'], ['sparse'], '3.3', 'L3', COMPONENT_REFUSES),
    **rows(
        ['big_legs'],
        ['default', 'lines', 'sparse'],
        '4.2',
        'D2b',
        'a residue of roundoff at the contact stops the run (placement_refused)',
    ),
    **rows(['relay'], PLAIN, '4.5', 'C2', 'the relay stops at 5 h (chattering), where it holds 10 L'),
    **rows(
        ['two_outflows'],
        ['sparse'],
        'new',
        'C1',
        'new: Sparse puts the contact of the tank with its bound one float after 2.5 h, so at 2.5 h it '
        'reads the rates of before the contact',
    ),
    **rows([f'network-{seed}' for seed in REFUSED], ['default', 'sparse'], '3.3', 'L3', COMPONENT_REFUSES),
    **rows([f'network-{seed}' for seed in REFUSED_UNCOVERED], ['sparse'], '3.3', 'L3', COMPONENT_REFUSES),
    **rows(
        [f'network-{seed}' for seed in RINGS],
        ['sparse'],
        '3.3',
        'L3',
        'Component, the default, refuses the ring (method_cannot_hold), and Sparse names it (sharing_undefined)',
    ),
    **rows(
        ['network-774'],
        ['component'],
        '3.3',
        'L3',
        "Component's own sharing gives rates to a ring of stores on a bound (the others: sharing_undefined)",
    ),
    **rows(
        ['network-1145'],
        ['component'],
        '3.3',
        'L3',
        "Component's own sharing refuses competing boundary flows at 3 h, and its record keeps the failure "
        'alone, with no value before it (as in 3.1)',
    ),
}
# The cases that the reference interpreter does not cover today.
UNCOVERED = {
    *('slide', 'refuse', 'remedy_formula', 'remedy_copy', 'goal_plain', 'goal_max', 'logistic', 'relay'),
    *('pulse_plan_picks_sparse', 'pulse_resolution', 'resume_rest'),
    *(f'network-{seed}' for seed in SEEDS_UNCOVERED),
}


class Known(Exception):
    """The disagreements of a case are its rows of `KNOWN`."""


def case(name):
    """(program, configuration, keys, times, the references) of a case."""
    if name.startswith('network-'):
        program, keys, _ = network(int(name.removeprefix('network-')))
        configuration, times = Configuration(Request(HORIZON)), TIMES
    else:
        model = compile_text(SMALL[name][0], UNITS) if name in SMALL else compiled(name)
        program, configuration = model.program, model.configuration
        paths, read = SMALL[name][1:] if name in SMALL else AUDIT[name]
        keys = [key_of(program, path) for path in paths]
        horizon = Fraction(configuration.request.horizon)
        times = sorted({Fraction(0), horizon, *(Fraction(str(time)) for time in read)})
    references = []
    with suppress(NotCovered):
        references.append(run_of(program, configuration))
    if name in FEEDBACK:
        references.append(precise(name))
    return program, configuration, keys, times, references


def compared(name):
    """{method: its disagreements} of a case, and whether the reference interpreter covers it: each
    method of `methods` against the default and the references, and the default against the
    references."""
    program, configuration, keys, times, references = case(name)
    found = records(program, configuration)
    problems = {}
    for method, record in found.items():
        others = references if method is None else [found[None], *references]
        problems[method] = [
            line
            for other in others
            for line in disagreements(record, other, program, configuration, keys, times)
        ]
    return problems, any(isinstance(reference, tuple) for reference in references)


def check(name):
    """The disagreements of a case are its rows of `KNOWN` (else the test fails), and the reference
    interpreter covers it unless it is in `UNCOVERED`. A case with rows raises `Known`."""
    problems, covered = compared(name)
    if covered:
        assert name not in UNCOVERED, f'the reference interpreter covers {name} now: take it out of UNCOVERED'
    else:
        assert name in UNCOVERED, f'the reference interpreter does not cover {name}'
    found = {name_of(method): lines for method, lines in problems.items()}
    failing = {method for method, lines in found.items() if lines}
    known = {method for (other, method) in KNOWN if other == name}
    assert failing <= known, {method: found[method] for method in sorted(failing - known)}
    assert known <= failing, (
        f'the rows of KNOWN of {name} for {sorted(known - failing)} agree now: delete them'
    )
    if failing:
        raise Known({method: found[method] for method in sorted(failing)})


def param(name):
    """A case as a parameter: a strict xfail with the reasons of its rows of `KNOWN`, if it has any."""
    known = {method: why for (other, method), why in KNOWN.items() if other == name}
    if not known:
        return pytest.param(name, id=name)
    reason = '; '.join(
        f'{method}: {why} ({package})'
        if section == 'new'
        else f'{method}: audit {section} ({package}): {why}'
        for method, (section, package, why) in known.items()
    )
    return pytest.param(name, id=name, marks=pytest.mark.xfail(strict=True, raises=Known, reason=reason))


EVERYDAY = [*AUDIT, *SMALL, *(f'network-{seed}' for seed in EVERYDAY_SEEDS)]


@pytest.mark.parametrize('name', [param(name) for name in EVERYDAY])
def test_each_method_gives_the_answer_of_the_default_and_of_the_references(name):
    check(name)


@pytest.mark.deep
@pytest.mark.parametrize(
    'name', [param(f'network-{seed}') for seed in DEEP_SEEDS if seed not in EVERYDAY_SEEDS]
)
def test_each_method_gives_the_answer_of_the_default_and_of_the_reference_on_more_networks(name):
    check(name)


def test_the_everyday_cases_hold_each_method_and_the_networks_each_kind_of_request():
    drawn, held = [], set()
    for seed in EVERYDAY_SEEDS:
        program, _, _ = network(seed, drawn=drawn)
        held.update(methods(program, Configuration(Request(HORIZON))))
    assert set(drawn) == set(KINDS)
    assert held == {None, 'family', 'lines', 'component', 'sparse'}
    model = compile_text(SOLVER, UNITS)
    assert set(methods(model.program, model.configuration)) == {None, 'declared', 'moving_declared'}
