"""The books of the stocks (`timeline/books.py`, docs/design/decisions.md, change 37).

A contact puts a stock on its bound; the books keep the residue there, the bound less the method's
level, and test it with the band of the stock at its bound. In shadow, the ledger (`stocks.py`)
still decides each level, and the books' `check` compares the two levels at each accepted time.
"""

import pytest

from napkin.engine.timeline import Plan, Run
from napkin.engine.timeline.books import Books
from napkin.model.compile import compile_text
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


def test_a_line_that_empties_a_large_stock_meets_its_bound_with_no_residue():
    """The line of the tank reaches 0 L exactly at its contact, 3.33 h: the books' residue there is
    0, where the ledger's exact balance is 2.1e-9 L, two bands from the bound (audit 4.2)."""
    model = compile_text(BIG_LEGS, UNITS)
    run = Run(Plan.of(model.program, Configuration(Request(5))))
    run.run()
    assert run.books.residues == {'tank.water': 0.0}


@pytest.mark.parametrize('method', ['sparse', None])
def test_the_ledger_and_the_method_agree_within_the_band_at_each_accepted_time(method, monkeypatch):
    """A solver empties a tank at 2 L/h from 16 L: at each time that the timeline accepts, the
    ledger's balance and the method's level differ by less than the band of the stock, and the
    residue of its contact at 8 h is in the band at 0 L."""
    monkeypatch.setattr(Books, 'check', True)
    model = compile_text(DRAIN, UNITS)
    run = Run(Plan.of(model.program, Configuration(Request(12), method=method)))
    record = run.run()
    assert record.failure is None
    rows = run.books.compared
    assert all(what != 'outside' for _, _, what, *_ in rows)
    steps = [(ledger, level, band) for _, _, what, ledger, level, band, _ in rows if what == 'step']
    assert all(abs(ledger - level) <= band for ledger, level, band in steps)
    (residue,) = run.books.residues.values()
    assert abs(residue) <= run.books.band('tank.water', 0.0, 0.0)
