"""A gate must not turn on the sign of the roundoff in the level of a stock that it reads.

A solver brings a stock to its bound to within a few units in the last place, and the sign of that
roundoff depends on the platform's arithmetic (the OpenBLAS kernel, Linux or macOS). A gate that reads
the stock near the end of a solver step must open at one time with either sign: where the stock
enters the band of its bound.
"""

import pytest

from napkin.core import expr as nodes
from napkin.engine.timeline import Plan, Run, read, triggers
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request
from tests.comparison_bands import changes_between

BACKLOG = """scenario "A backlog that empties at a whole hour"
    horizon 20 h
office:
    waiting: L = 16 L in [0,] scale 100 L
    done: L = 0 L
    flow work: this.waiting -> this.done
        request = formula(min(2 L/h, (this.done + 1000 L) / 1 h))
    batch = event():
        until this.waiting <= 0 L
        after 8 h
office.batch.start()
"""


@pytest.mark.parametrize('residue', [-1e-14, 0.0, 1e-14])
def test_a_gate_on_a_stock_that_empties_opens_where_it_empties_whatever_the_sign_of_the_roundoff(
    residue, monkeypatch
):
    """A store drained from 16 L to 0 at 2 L/h on the solver empties at 8 h (its rate reads a store that
    moves, so its set runs on the solver's curve). Near 8 h the gate reads it as 0 and a roundoff,
    whose sign depends on the platform (the Mac and Linux once differed here, in the water model's
    support batches). `office.waiting <= 0 L` holds from where the store enters the band of 0 L,
    1e-7 L (`comparison_factor` times its scale of 100 L), 5e-8 h before 8 h: more than the crossing
    tolerance, so the gate opens at that entry (docs/language/numerics.md, "The band rule"), to the
    crossing tolerance after it (`changes_between`), where the store holds no more than the band and
    no roundoff of 0 is read. The store keeps its level at that entry (docs/design/decisions.md, change
    46). The release changes nothing about its motion, so it goes on at 2 L/h and meets its bound at its
    root, 8 h (docs/language/numerics.md, "The band rule")."""
    side = triggers.Triggers.side

    def rounded(self, node, t):
        found = side(self, node, t)
        if isinstance(node, nodes.Ref) and node.name == 'office.waiting' and abs(float(found)) < 1e-12:
            return float(found) + residue
        return found

    monkeypatch.setattr(triggers.Triggers, 'side', rounded)
    model = compile_text(BACKLOG, {'L': {'volume': 1}, 'h': {'time': 1}})
    # The sparse integrator, not a component.
    record = Run(Plan.of(model.program, Configuration(Request(20), method='sparse'))).run()
    assert record.failure is None
    (release,) = [entry.t for entry in record.trace if entry.kind == 'release']
    numerics = Configuration(Request(20)).numerics
    earliest, latest = changes_between(0, -2, numerics, start=16, scale=100)
    assert earliest <= release <= latest
    (waiting,) = read(record, model.program, ['office.waiting'], [release])
    assert 0 < waiting.values[0] <= numerics.comparison_factor * 100
    (emptied,) = read(record, model.program, ['office.waiting'], [9])
    assert emptied.values[0] == 0
