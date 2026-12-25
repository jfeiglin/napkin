"""A condition of several comparisons changes its answer at the first of them, also where that one comes after
an event of a stock that the condition does not read.

The tank `a` of 10 L drains at 2 L/h, so it is at 4 L at (10 - 4) / 2 = 3 h. The tank `c` fills from 8 L to its
9 L at 1 h, and nothing reads it. The engine holds both tanks on lines, in one instance, so the end of `c`
ends the search of each comparison on `a`. The time gives the other comparison its contact at 9 h: the search
goes on past 1 h, and the answer changes at 3 h."""

import pytest

from napkin.engine import run
from napkin.model.compile import compile_text
from tests.engine.differential import disagreements
from tests.reference.from_program import run_of

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}

TANKS = """scenario "x"
    horizon 10 h
s:
    a: L = 10 L in [0 L,]
    c: L = 8 L in [0 L, 9 L]
    n = 0
    flow out: this.a -> SINK
        request = 2 L/h
    flow fill: SOURCE -> this.c
        request = 1 L/h
"""


def answered(text):
    """A run of the engine, which agrees with the exact reference."""
    made = compile_text(TANKS + text, UNITS)
    record = run(made.program, made.configuration)
    oracle = run_of(made.program, made.configuration)
    assert disagreements(record, oracle, made.program, made.configuration, [], []) == []
    return record


def times(record, kind):
    return [float(entry.t) for entry in record.trace if entry.kind == kind]


@pytest.mark.parametrize(
    'condition',
    [
        'this.a <= 4 L or t >= 9 h',
        't >= 9 h or this.a <= 4 L',
        'this.a <= 4 L and t <= 9 h',
        'this.a <= 4 L or this.a + this.c <= 9.5 L',  # the sum is at 9.5 L at 4.75 h
        '(this.a <= 4 L if t <= 9 h else t >= 20 h)',
    ],
)
def test_a_trigger_fires_where_its_first_comparison_changes(condition):
    record = answered(f"""    e = event():
        when {condition}:
            this.e.start()
        after 0 h:
            this.n += 1
""")
    assert times(record, 'fire') == pytest.approx([3])


def test_a_gate_opens_where_its_first_comparison_changes():
    record = answered("""    e = event():
        until this.a <= 4 L or t >= 9 h
        after 0 h:
            this.n += 1
s.e.start()
""")
    assert times(record, 'commit') == pytest.approx([3])


def test_a_reset_arms_its_trigger_where_its_first_comparison_changes():
    record = answered("""    e = event():
        when t >= 0.5 h:
            this.e.start()
            reset when (this.a <= 4 L or t >= 9 h) and since(this.e) >= 2.25 h
        after 0 h:
            this.n += 1
""")
    # The next resets wait 2.25 h after each firing: 5.25, 7.5 and 9.75 h.
    assert times(record, 'fire') == pytest.approx([0.5, 3, 5.25, 7.5, 9.75])


def test_an_assertion_fails_where_its_first_comparison_changes():
    record = answered('    assert this.a >= 4 L and t <= 9 h\n')
    assert record.failure is not None and record.failure.detail('kind') == 'assertion'
    assert float(record.failure.t) == pytest.approx(3, abs=1e-6)


def test_each_event_of_another_stock_leaves_the_contact_where_it_is():
    """Five tanks end one after the other, at 0.5, 1, 1.5, 2 and 2.5 h."""
    more = ''.join(
        f"""    d{k}: L = 0 L in [0 L, {k} L]
    flow into{k}: SOURCE -> this.d{k}
        request = 2 L/h
"""
        for k in range(1, 6)
    )
    record = answered(
        more
        + """    e = event():
        when this.a <= 4 L or t >= 9 h:
            this.e.start()
        after 0 h:
            this.n += 1
"""
    )
    assert times(record, 'fire') == pytest.approx([3])
