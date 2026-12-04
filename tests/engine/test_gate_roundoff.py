"""A gate must not turn on the sign of the roundoff in the level of a stock that it reads.

A solver brings a stock to its bound to within a few units in the last place, and the sign of that
roundoff depends on the platform's arithmetic (the OpenBLAS kernel, Linux or macOS). A gate that reads
the stock at the end of a solver step must open where the solver finds the stock on its bound, with
either sign.
"""

import pytest

from napkin.core import expr as nodes
from napkin.engine.timeline import Plan, Run, triggers
from napkin.model.compile import compile_text
from napkin.program.config import Configuration, Request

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
    moves, so its set runs on the solver's curve). At the end of the step the
    gate reads it as 0 and a roundoff, whose sign depends on the platform (the Mac and Linux once
    differed here, in the water model's support batches). Read with either sign, it reaches 0 where the
    solver finds it empty (8 h within roundoff): the gate opens there, not at the edge of its band
    5e-8 h before."""
    side = triggers.Triggers.side

    def read(self, node, t):
        found = side(self, node, t)
        if isinstance(node, nodes.Ref) and node.name == 'office.waiting' and abs(float(found)) < 1e-12:
            return float(found) + residue
        return found

    monkeypatch.setattr(triggers.Triggers, 'side', read)
    model = compile_text(BACKLOG, {'L': {'volume': 1}, 'h': {'time': 1}})
    # The sparse integrator, not a component.
    record = Run(Plan.of(model.program, Configuration(Request(20), method='sparse'))).run()
    assert record.failure is None
    (release,) = [entry.t for entry in record.trace if entry.kind == 'release']
    (empty,) = [
        entry.t for entry in record.trace if entry.kind == 'contact' and entry.part == 'office.waiting'
    ]
    assert release == empty == pytest.approx(8.0, abs=1e-12)
