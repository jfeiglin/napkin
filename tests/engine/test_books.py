"""The books of the stocks (`timeline/books.py`, docs/design/decisions.md, change 37).

A stock has one level, the float of its method. A contact puts it exactly on its bound; the books keep
the residue there, the bound less the method's level, and test it with the band of the stock at its
bound (`contact_residue`). At each moment, the change of each level is the amount of its legs, to the
residue of the step, which the books test with the band of a residue of the step: the band of the stock
over the step, the roundoff of the sums that the step compares, or what its legs move within the
precision of the times of its two reads (`internal`). The record holds the residue of each stock that
has one (`Manifest.residues`).
"""

import pytest

from napkin.engine import read
from napkin.engine.continuous.transfers import HeldAmounts
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.engine.timeline.books import Books
from napkin.model.compile import compile_text
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}

# Section 4.2 of the audit (docs/audit/repro/big_legs.scn).
BIG_LEGS = """scenario "A large stock that a flow with two legs empties"
    horizon 5 h
tank:
    water: L = 100000000 L in [0 L,]
    hours: L = 0 L
    flow drain:
        flow c: this.water -> SINK
            request = 30000000.7 L/h
        flow d: SOURCE -> this.hours
            request = 1 L/h
"""

DRAIN = """scenario "A tank that a solver empties"
    horizon 12 h
tank:
    water: L = 16 L in [0,] scale 100 L
    done: L = 0 L
    flow work: this.water -> this.done
        request = formula(min(2 L/h, (this.done + 1000 L) / 1 h))
"""

# A tank that a pipe fills and empties at the same rate while it is empty: it rests on its bound.
REST = """scenario "A tank that rests on its bound"
    horizon 6 h
tank:
    water: L = 3 L in [0 L,]
    done: L = 0 L
    flow fill: SOURCE -> this.water
        request = 1 L/h
    flow work: this.water -> this.done
        request = 4 L/h
    stop = event():
        after 4 h:
            this.done = 0 L
tank.stop.start()
"""


# A pipe that empties a large stock at 1e8 L/h. The watch at 0.5 L, at 1.000000005 h, is a moment: the
# last step of the books goes from there to 1.000000008 h.
LATE = """scenario "A fast pipe late on the clock"
    horizon 1.000000008 h
tank:
    water: L = 100000001 L
    flow drain: this.water -> SINK
        request = 100000000 L/h
    watch = event():
        when this.water <= 0.5 L:
            this.watch.start()
        after 0 h
"""


def ran(text, horizon, method=None):
    """The run of a model and its record."""
    run = Run(Plan.of(compile_text(text, UNITS).program, Configuration(Request(horizon), method=method)))
    return run, run.run()


def test_a_line_that_empties_a_large_stock_meets_its_bound_within_its_band():
    """The line of the tank reaches 0 L exactly at its contact, 3.33 h, and the run goes on to its end
    (audit 4.2): what the level misses of the legs is in the band of the stock, and the record holds
    it."""
    run, record = ran(BIG_LEGS, 5)
    assert record.failure is None
    assert run.level('tank.water') == 0
    (name, residue), *others = record.manifest.residues or (('tank.water', 0.0),)
    assert not others and name == 'tank.water'
    assert abs(residue) <= run.books.band('tank.water', 0.0, 0.0)
    assert record.manifest.residues == run.books.totals()


@pytest.mark.parametrize('method', ['sparse', None])
def test_a_solver_that_empties_a_tank_puts_it_on_its_bound(method):
    """A solver empties a tank at 2 L/h from 16 L: at 8 h the contact puts it on 0 L, and the residue
    of its contact and its steps is in the band of the stock."""
    run, record = ran(DRAIN, 12, method)
    assert record.failure is None
    assert run.level('tank.water') == 0
    for name, residue in run.books.residues.items():
        assert abs(residue) <= run.books.band(name, 0.0, 0.0), name
    assert record.manifest.residues == run.books.totals()


@pytest.mark.parametrize('method', ['lines', 'sparse'])
def test_a_stock_that_rests_on_its_bound_reads_its_bound(method):
    """The tank empties at 1 h and rests on 0 L while its flows pass 1 L/h through it: it reads 0 L
    exactly, with no residue (audit 3.7)."""
    run, record = ran(REST, 6, method)
    assert record.failure is None
    (reading,) = read(record, run.plan.program, ['tank.water'], [2.0, 3.5, 4.0, 5.0, 6.0])
    assert list(reading.values) == [0, 0, 0, 0, 0]
    assert abs(run.books.residues.get('tank.water', 0.0)) <= run.books.band('tank.water', 0.0, 0.0)


def test_a_contact_outside_its_band_stops_the_run(monkeypatch):
    """A contact whose method misses the bound by more than the band of the stock stops the run, with
    the stock, its target and the miss."""
    monkeypatch.setattr(Books, 'band', lambda self, name, target, level, *_: -1.0)
    record = ran(DRAIN, 12, 'sparse')[1]
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'contact_residue'
    assert failure.t == pytest.approx(8)
    ((name, target, _),) = failure.detail('placements')
    assert (name, target) == ('tank.water', 0)


def test_a_leg_that_misses_the_change_of_its_level_stops_the_run(monkeypatch):
    """The books test each step: where the legs of a stock carry more than its level moved, by more
    than the band of the stock, the method has a defect (`internal`)."""
    amount = HeldAmounts.amount
    monkeypatch.setattr(HeldAmounts, 'amount', lambda self, row, t, rate: 1.001 * amount(self, row, t, rate))
    record = ran(BIG_LEGS, 5, 'lines')[1]
    failure = record.failure
    assert failure is not None and failure.detail('kind') == 'internal'
    assert 'tank.water' in failure.detail('message')


@pytest.mark.parametrize('method', ['component', 'sparse'])
def test_a_fast_pipe_late_on_the_clock_keeps_its_last_step_in_its_band(method):
    """The amount of the pipe reads the decimal of each time (`transfers.ClockLeg`), and the level of
    the tank reads the float. At 1e8 L/h and 1 h, the two differ by up to 1.1e-8 L at each end of the
    last step: more than the band of the stock over the step, 1e-9 L. The band of the step covers it,
    and the run completes, also from a checkpoint at the watch."""
    program = compile_text(LATE, UNITS).program
    configuration = Configuration(Request(1.000000008), method=method)
    straight = Run(Plan.of(program, configuration)).run()
    assert straight.failure is None
    (seen,) = read(straight, program, ['tank.water'], [straight.end])
    assert seen.values == pytest.approx([0.2], abs=1e-6, rel=0)
    stopped = Run(Plan.of(program, configuration), (Breakpoint('tank.watch.step[0]'),)).run()
    assert isinstance(stopped, Checkpoint)
    assert stopped.stop.t == pytest.approx(1.000000005, abs=1e-12, rel=0)
    assert resume(program, loads(dumps(stopped))) == straight


@pytest.mark.parametrize('method', ['lines', 'sparse'])
def test_the_books_go_through_a_checkpoint(method):
    """A run stopped before the stage at 4 h and made again from its checkpoint keeps its books: its
    record, the residues of its manifest too, is the record of the run with no stop."""
    program = compile_text(REST, UNITS).program
    configuration = Configuration(Request(6), method=method)
    straight = Run(Plan.of(program, configuration)).run()
    stopped = Run(Plan.of(program, configuration), (Breakpoint('tank.stop.step[0]'),)).run()
    assert isinstance(stopped, Checkpoint)
    rest = resume(program, loads(dumps(stopped)))
    assert rest == straight
    assert rest.manifest.residues == straight.manifest.residues
