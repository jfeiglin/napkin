"""The oracle: a small, slow and exact interpreter of the rules of the rewrite, and its tests.

The new engine is checked against it. It shares no code with napkin's evaluation: a model is plain
data (`model.py`), and `run.py` with its helpers (`evaluate.py`, `network.py`, `order.py`,
`exact.py`, `poly.py`) runs it in fractions. Where it cannot run a model exactly it raises
`errors.NotCovered` with the reason, and never guesses.

`numeric.py` is the same timeline with another way to move between two moments: steps in floats, on
which a moving value is a curve (`curve.py`). It covers what no polynomial with fractions states: a
rate that reads a level that moves, a limit that moves, and a rest on a switch. `judge.py` runs a
program on the exact mode, or else on the numerical one with two lengths of the step, and gives the
estimate of its error. `precise.py` is another reference, for models that a test writes by hand."""
