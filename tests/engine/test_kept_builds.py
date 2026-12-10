"""A set that is made again finds what depends on its structure one time (`Ways.structures`).

A moment that touches a connected set ends its instance and makes a new one. The constructor of the
new instance found again what depends on the structure of the set and on no value: the switching
surfaces of its settings, the switches at which a rate steps, the flows that each switch decides, the
layers of the switches, and the stores that each flow reads. The classification of the switches at
the new state then made the symbolic rate of change of each switch again (`surfaces.Slope`).

These are now found one time for a structure: the sets of the instance, the names of its settings,
and the names that it takes from other instances. They are kept with the dynamic collections whose
members the finding consulted (`kept.Kept`), so a start of an occurrence finds again the structure
of the sets whose settings consulted the occurrences of its event, and of no other set. A definition
that a commit gives finds every structure again. A finish of an occurrence drops each structure that
names one of its stores, its flows or their settings: no set holds them again. The classification of
the switches at the new state runs at each build, as before.

The run that keeps the structures and the run that finds each again and compares
(`failures.FAST_PATHS_CHECKED`) give the same record.
"""

from collections import Counter

import pytest

from napkin.engine import failures, surfaces
from napkin.engine.continuous import integrate
from napkin.engine.failures import InternalFault
from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline import sparse as sparse_module
from napkin.engine.timeline.plan import Connected
from napkin.engine.timeline.ways import Ways
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from tests.engine.resume_parity import first_difference

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
# The store `b` starts on the switch of the request of `fill` and rests there: the request above the
# switch is zero and the request below it is more than what `out` takes. Each stage of `work` that
# writes `speed` makes the set again, at a state on the switch, so each build classifies a contact.
PROGRAM = """scenario "A set that is made again"
    horizon 6 h
yard:
    a: L = 100 L in [0,]
    b: L = 10 L in [0,]
    speed: L/h = 2 L/h
    seen: L = 0 L
    shown = formula(this.b)
    flow fill: this.a -> this.b
        request = formula(this.speed if this.b < 10 L else 0 L/h)
    flow out: this.b -> SINK
        request = OUT
    batch = event(amount: L):
        after 100 h
    more = event():
        flow extra: this.b -> SINK
            request = 0.5 L/h
        after 1 h
    work = event():
        after 1 h:
            this.speed = 3 L/h
        after 1 h:
            this.speed = 4 L/h
        after 1 h:
            STAGE
        after 1 h:
            this.speed = 5 L/h
yard.work.start()
"""
STEADY = PROGRAM.replace('OUT', '1 L/h')
QUIET = STEADY.replace('STAGE', 'this.seen = this.b')  # no change of structure
OTHER = STEADY.replace('STAGE', 'this.batch.start(1 L)')  # an occurrence that no setting consults
# The request of `out` reads the occurrences of `batch`: a start of one changes what the set reads.
CONSULTS = PROGRAM.replace('OUT', 'formula(1 L/h + sum(this.batch.occurrences.amount) / (1000 h))').replace(
    'STAGE', 'this.batch.start(1 L)'
)
DEFINES = STEADY.replace('STAGE', 'this.shown = formula(2 * this.b)')  # a commit defines a formula
# A flow of an occurrence meets `b` from 3 h to 4 h, where the occurrence finishes.
MORE = STEADY.replace('STAGE', 'this.more.start()')


def machine(text, *breakpoints):
    model = compile_text(text, UNITS)
    return Run(Plan.of(model.program, model.configuration), breakpoints)


@pytest.fixture
def found(monkeypatch):
    """What the runs that follow made: 'made' counts each finding of a part of the structure of a set
    (the derivative of a switch, the switches at which a rate steps, the flows that a switch decides,
    the layers of the switches), and 'builds' holds the time of each build of sets."""
    made, builds = Counter(), []

    def counted(owner, name):
        original = getattr(owner, name)

        def wrapper(*args, **kwargs):
            made[name] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapper)

    counted(surfaces, 'gradient')
    counted(sparse_module, 'stepping')
    counted(integrate, 'flow_switches')
    counted(integrate, 'switch_layers')
    build = Ways.build

    def counted_build(self, sets, values, t):
        builds.extend(t for _ in sets)
        return build(self, sets, values, t)

    monkeypatch.setattr(Ways, 'build', counted_build)
    return {'made': made, 'builds': builds}


ONCE = {'gradient': 1, 'stepping': 1, 'flow_switches': 1, 'switch_layers': 1}


def test_a_set_that_is_made_again_finds_its_structure_one_time(found):
    record = machine(QUIET).run()
    assert record.failure is None
    assert found['builds'] == [0, 1, 2, 4]
    assert [entry.t for entry in record.trace if entry.kind == 'rest'] == [
        0,
        1,
        2,
        4,
    ]  # a contact at each build
    assert dict(found['made']) == ONCE


def test_a_start_of_an_occurrence_that_no_setting_consults_finds_nothing_again(found):
    record = machine(OTHER).run()
    assert record.failure is None
    assert found['builds'] == [0, 1, 2, 4]
    assert dict(found['made']) == ONCE


def test_a_start_of_an_occurrence_that_a_setting_consults_finds_the_structure_again(found):
    record = machine(CONSULTS).run()
    assert record.failure is None
    # The start at 3 h changes what the request of `out` reads: the set is made again there, with a
    # structure of its own, which the build at 4 h has too.
    assert found['builds'] == [0, 1, 2, 3, 4]
    assert dict(found['made']) == {name: 2 for name in ONCE}


def test_a_definition_that_a_commit_gives_finds_every_structure_again(found):
    record = machine(DEFINES).run()
    assert record.failure is None
    assert found['builds'] == [0, 1, 2, 4]
    assert dict(found['made']) == {name: 2 for name in ONCE}


@pytest.mark.parametrize(
    'text', [QUIET, OTHER, CONSULTS, DEFINES, MORE], ids=['quiet', 'other', 'consults', 'defines', 'more']
)
def test_the_kept_structures_and_the_structures_found_again_give_one_run(text, found, monkeypatch):
    kept = machine(text).run()
    made = sum(found['made'].values())
    found['made'].clear()
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    again = machine(text).run()
    assert kept.failure is None and first_difference(kept, again) is None
    assert sum(found['made'].values()) > made  # the checked run found each kept structure again


def test_the_checked_run_refuses_a_kept_structure_that_differs(monkeypatch):
    monkeypatch.setattr(failures, 'FAST_PATHS_CHECKED', True, raising=False)
    live = machine(QUIET, Breakpoint('yard.work.step[0]'))
    assert isinstance(live.run(), Checkpoint)
    table = live.ways.structures.found
    ((key, (structure, facts)),) = table.items()
    assert structure.jumps
    table[key] = (type(structure)(**{**vars(structure), 'jumps': frozenset()}), facts)
    failure = live.resume().failure
    assert failure is not None and failure.detail('kind') == InternalFault.kind


def _names(found):
    """Each text inside what a table keeps: a key, a fact, or a part of one."""
    if isinstance(found, str):
        yield found
    elif isinstance(found, (tuple, frozenset, set)):
        for each in found:
            yield from _names(each)
    elif isinstance(found, Connected):  # a set of a key
        yield from _names((found.stores, found.flows))


def test_a_structure_that_names_a_flow_of_a_finished_occurrence_is_dropped(found):
    live = machine(MORE)
    record = live.run()
    assert record.failure is None
    # The flow of `more` joins the set at 3 h, and leaves it at 4 h: each build finds its structure.
    assert found['builds'] == [0, 1, 2, 3, 4]
    finished = [entry.t for entry in record.trace if entry.kind == 'finish' and entry.owner == 'yard.more#0']
    assert finished == [4]
    table = live.ways.structures
    table.follow()
    kept = [name for key, (_, facts) in table.found.items() for name in _names((key, facts))]
    assert any(name.startswith('yard.') for name in kept)  # the reader sees the names of a key
    assert [name for name in kept if 'more#' in name] == []
    assert [name for fact in table.read_by for name in _names(fact) if 'more#' in name] == []
