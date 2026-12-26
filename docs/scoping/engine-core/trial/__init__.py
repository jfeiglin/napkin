"""A trial of the new engine core, from the prototypes of `docs/scoping/engine-core/`.

`door.py` is the public door: `run`, `resume` and `read`. The other modules, from the bottom:

- `jets.py`: ranges of a value, its slope and its curvature over a piece of time, and polynomials in Bernstein form.
- `emit.py`: an expression as generated Python: its value, its affine rows and its jets.
- `guards.py`: a quantity over a step, the one guard object, and the one walk that finds its first crossing.
- `cells.py`: the slots of a run, the definitions that fill them, and what is out of date.
- `allocate.py`: rule E, with a proof or by the exact search.
- `arms.py`: what sets each rate of a set of flows, held during a step, and where it ends.
- `quiet.py`: the proof that a step has seen each of its settings.
- `problem.py`, `decide.py`: the problem of a declared solver, and what its answer rests on while its numbers move.
- `flows.py`: the flows of a connected set as slots, with the definitions that they read.
- `rests.py`, `orders.py`: what a state rests on, with its shares, and the order of keys that move.
- `settle.py`: the mode of a component just after a time.
- `margins.py`: the numbers whose zero ends what the mode rests on.
- `holds.py`: what must hold in the present mode, and up to where a step is right.
- `lines.py`: rates that hold, and their contacts.
- `steps.py`: the start of a mode, and the steps from there.
- `component.py`: the flows that integrate together: what these three share.
- `network.py`: the flows and endpoints of a run, and which of them integrate together.
- `watch.py`: the time at which a watched condition changes.
- `statements.py`: the statements of triggers and stages, bound to the slots that they name.
- `state.py`: the log of a run, its state as plain data, and the undo of a stage.
- `moment.py`: the agenda, stages, triggers, occurrences and the settling of a moment.
"""


class NotCovered(Exception):
    """The core does not hold a construct of the language: its name. Never an answer."""


class Mutual(NotCovered):
    """Sets of flows that read the rates of each other. Where the plan found such a relation too, it is the failure of
    the run, by its name."""

    def __init__(self):
        super().__init__('rates of sets that read each other')
