"""Programs with a known right answer that the present engine does not give.

The judges of the new engine core found them (docs/progress.md, "A new engine core"): most stop a run that has an
answer, and two give a wrong value with no message. Each has its arithmetic. The new core must give every answer. The
marks are strict, so a repair of the present engine shows itself here.
"""

import math
from dataclasses import dataclass

import pytest

from napkin.engine import read, run
from napkin.model.compile import compile_text

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


@dataclass(frozen=True)
class Answer:
    """A program, the value of a path at a time in hours, why it is right, and what the engine does."""

    text: str
    path: str
    at: float
    value: float
    why: str
    today: str


ANSWERS = {
    'a branch that is not selected': Answer(
        """scenario "x"
    horizon 2 h
a:
    w: L = 0 L in [0 L,]
    n = 0
    flow f: SOURCE -> this.w
        request = formula(abs((since(this.v) / (1 h) if count(this.v.occurrences) > 0 else 1) - 2) * (1 L/h))
    v = event():
        after 0 h:
            this.n += 1
""",
        'a.w',
        2.0,
        2.0,
        '|1 - 2| = 1 L/h for 2 h',
        'evaluation: `since` of an event that never started, on the side that the condition does not select',
    ),
    'a key at zero with a second set': Answer(
        """scenario "x"
    horizon 10 h
K:
    input key = 0
    input factor = 1
k0: K
k1: K
    key = 0.75
    factor = 2
a:
    w: L = 50 L in [0 L,]
    x: L = 90 L in [0 L,]
    flow f: this.w -> SINK
        request = formula(K.instances.by(key).at(t / (10 h)).factor * (2 L/h))
    flow g: this.x -> SINK
        request = formula(this.f.actual_rate)
""",
        'a.w',
        10.0,
        25.0,
        '2 L/h until t / (10 h) = 0.75, then 4 L/h: 50 - 7.5 * 2 - 2.5 * 4',
        'evaluation: "no member at or below 0" at 0 h, where a key is 0',
    ),
    'a solver result beside a moving capacity': Answer(
        """scenario "x"
    horizon 5 h
a:
    w: L = 9 L in [0 L,]
    z: L = 0 L in [0 L,]
    x = 0
    flow g: SOURCE -> this.z
        request = 5 L/h
        capacity = formula(0 L/h if this.w > 0 L and this.w < 0 L else this.w / (1000 h))
    flow f: this.w -> SINK
        request = formula(this.x * (1 L/h) + 0 * this.g.actual_rate)
    s = solver:
        inputs:
            me = a
        solve_for:
            me.x
        constraints:
            me.x == 1
""",
        'a.w',
        5.0,
        4.0,
        'x = 1, so 1 L/h: 9 - 5',
        'rate_relation: the solver writes a stored number that a request reads beside a rate that moves',
    ),
    'a capacity that a level sets': Answer(
        """scenario "x"
    horizon 1 h
a:
    w: L = 0.25 L in [0 L,]
    v: L = 0 L in [0 L,]
    flow o: this.w -> SINK
        capacity = formula((0.5 if this.w > 0.25 L else this.w / (1 L)) * (0.9583 L/h))
    flow p: this.w -> SINK
        request = 0.375 L/h
    flow q: SOURCE -> this.v
        request = formula(this.o.actual_rate)
""",
        'a.w',
        0.6,
        0.025,
        'a flow with no request makes no claim: 0.25 - 0.6 * 0.375',
        'bad_setting at 0.21 h, for a capacity that the engine reads at 1 h, after the tank is empty',
    ),
    'a chain whose first tank empties': Answer(
        """scenario "x"
    horizon 3 h
a:
    b: L = 0.01 L in [0 L,]
    c: L = 2 L in [0 L, 2 L]
    d: L = 0 L in [0 L,]
    flow f: SOURCE -> this.b
        request = 0.005952 L/h
    flow g: this.b -> this.c
        request = 0.02083 L/h
    flow h: this.c -> this.d
        capacity = 0.014192172 L/h
""",
        'a.b',
        3.0,
        0.0,
        'it empties at 0.01 / (0.02083 - 0.005952) = 0.67 h, and then passes its inflow on',
        'sharing_undetermined when the first tank gets empty',
    ),
    'a rate read through one leg': Answer(
        """scenario "x"
    horizon 1 h
a:
    w: L = 10 L in [0 L,]
    b: L = 5 L in [0 L,]
    c: L = 5 L in [0 L,]
    flow d: this.b -> SINK
        request = 1 L/h
    flow p:
        flow q: this.w -> SINK
            request = formula(this.b * (0.1 / (1 h)))
    flow r: this.c -> SINK
        request = formula(this.p.q.actual_rate)
""",
        'a.w',
        1.0,
        9.55,
        'the leg carries 0.1 * b / h with b = 5 - t: 10 - 0.1 * (5 - 0.5)',
        'rate_relation: the request of another flow reads the rate of a flow with one leg',
    ),
    'a gate that opens as a level gets to its switch': Answer(
        """scenario "x"
    horizon 12 h
a:
    w: L = 0 L in [0 L,] scale 100 L
    n = 0
    flow fill: SOURCE -> this.w
        request = formula(12 L/h if t < 1 h else 0 L/h)
    flow use: this.w -> SINK
        request = formula(3 L/h if this.w > 0 L else 0 L/h)
    e = event():
        after 2 h
        until this.w <= 0 L
        after 0 h:
            this.n += 1
a.e.start()
""",
        'a.w',
        10.0,
        0.0,
        'a value that a step moves meets its switch at the root (change 47)',
        'silent: the level stays at the band of its switch, 1e-7 L',
    ),
    'a rate that is high in a narrow range of a level': Answer(
        """scenario "x"
    horizon 10 h
a:
    a: L = 5 L in [0 L,]
    b: L = 0 L in [0 L,]
    flow f: SOURCE -> this.a
        request = 0.1 L/h
    flow g: SOURCE -> this.b
        request = formula(100 L/h * exp(-((this.a - 5.3 L) / (0.001 L)) ** 2))
""",
        'a.b',
        10.0,
        math.sqrt(math.pi),
        'the integral of the rate over the level: 100 * 0.001 / 0.1 * sqrt(pi)',
        'silent: the step passes over the range',
    ),
    'a request at one roundoff from a round number': Answer(
        """scenario "x"
    horizon 1 h
a:
    upper: L = 12 L in [0 L, 12 L]
    lower: L = 8 L in [0 L, 8 L]
    out: L = 0 L in [0 L,]
    flow fill: SOURCE -> this.upper
        request = 1.773 L/h
    flow pass_on: this.upper -> this.lower
        request = 1.2 L/h
    flow leave: this.lower -> this.out
        request = 0.53189999999999993 L/h
""",
        'a.out',
        1.0,
        1.773,
        'a full stock passes its inflow on: 1.773 L/h for 1 h',
        'sharing_undetermined for the last digit of a request',
    ),
}


@pytest.mark.parametrize('name', ANSWERS)
def test_the_answer(name, request):
    answer = ANSWERS[name]
    request.applymarker(pytest.mark.xfail(strict=True, reason=answer.today))
    model = compile_text(answer.text, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = read(record, model.program, [answer.path], [answer.at])
    assert found.values[0] == pytest.approx(answer.value, rel=1e-8, abs=1e-9)
