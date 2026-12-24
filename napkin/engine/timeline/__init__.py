"""The timeline engine: the engine of every run (docs/engine/README.md).

It reads a program (`napkin/program`) under a run configuration and gives the record of the run
(`napkin/program/record.py`): the history of each value as pieces, and the trace.

- `run(program, configuration)`: one run to the horizon, as its `Record`.
- `run(program, configuration, breakpoints)`: a run that a breakpoint stops gives its `Checkpoint`
  (`napkin/program/checkpoint.py`), which holds the record so far, whose last entry is the stop's
  (`paused`); `LiveRun(program, configuration, breakpoints)` runs, takes edits and goes on in place, and
  `resume(program, checkpoint)` goes on in a fresh process (`checkpoints.py`). Both return the
  completed record or the next checkpoint. `dumps(checkpoint)` gives the bytes of its file, and
  `loads(data)` the checkpoint again (`checkpoints.py`).
- `Plan.of(program, configuration)`: what the run reads of the program (`plan.py`). It refuses a part
  that the engine does not run, with its reason (`napkin.engine.failures.Outside`), and a formula that
  reads itself (a `SimulationError` of the kind `reads_itself`); `run` gives that refusal as the failure
  of the run, of its kind (`run.refused`). A check of the plan on what the check of the program holds
  that fails is a fault of the engine (`napkin.engine.failures.InternalFault`), not a refusal: it
  leaves `Plan.of` as it is, and `run` gives it as a failure of the kind `internal` at 0 h.
- `read(record, program, paths, times)`: the values of named paths at chosen times, each in its
  declared unit (`record.py`).
- `methods_for(program, configuration)`: the methods that can hold each connected set of a run at its
  start, which `Configuration.method` chooses (`plan.choose`).

What it runs: inputs (set by the configuration or by their defaults, which a draw can give), stored
numbers, yes/no values, enum members and texts with their bounds, formulas, and directed flows
between stores, from `SOURCE` or to `SINK`, each with a request and a capacity, captured once or
live; templates with members written by hand and table rows, links and paths through them,
collections (`Template.instances`, literals, `where` on fixed fields, `by`), projections, the six
reductions, keyed reads `.at(x)` with their key times or with a key or members that move, assertions
over inputs, and starting values in the order of what they read across members; endpoints with
their capacities, requests and allocations, local sharing across junctions and stores at their
bounds, and flows across members; reversible routes with one signed rate and their legs, and flows
with legs at one served fraction; events with their occurrences, stages, triggers, gates, moves and
the retirement of an occurrence's stores; draws in stages and in events under the modes `median`
and `sampled`, inputs that are distributions, assertions over state and `elapsed` (`chance.py`);
breakpoints, checkpoints and edits (`checkpoints.py`); declared solvers
(`declared.py`); the definitions that stages give formulas, requests and capacities; and status
displays, whose record is the case that applies (`plan.py`). A firing or a test of a stage decided
within tolerance of its boundary is marked in its trace entry as a near-tie (`triggers.py`). The
members of each template are rows of a pool (`pools.py`); collections and
reductions are in `collections.py`. The flows and the stores are one network (`network.py`), whose
local sharing at an instant is a closed form or the general path of rule E (`engine/sharing.py`). A
connected set whose rates read nothing that moves runs on lines (`lines.py`);
a set whose rates move runs on the sparse integrator (`sparse.py`), with the sets whose rates read its
moving rates; `ways.py` holds them, and builds again the sets that a moment changes. A run
(`run.py`) goes from moment to moment: the rounds of a moment (`moment.py`), the occurrences
(`occurrences.py`), and the conditions with the times at which their answers can change
(`triggers.py`).
"""

from __future__ import annotations

from dataclasses import replace

from ...program.artifact import program_digest
from ...program.canonical import Malformed
from ...program.checkpoint import CheckpointError
from ...program.config import METHODS
from ..digest import engine_digest
from ..failures import InternalFault, Outside, SimulationError
from .chance import paused
from .checkpoints import dumps, unpacked
from .plan import Plan, applies
from .record import Reading, read
from .run import Run, refused
from .saved import restore

__all__ = [
    'LiveRun',
    'Plan',
    'Reading',
    'Run',
    'dumps',
    'loads',
    'methods_for',
    'paused',
    'read',
    'resume',
    'run',
    'validate_checkpoint',
]


def run(program, configuration, breakpoints=()):
    """One run of a program under a configuration, to the horizon of its request: its record. A run
    that fails gives the record to the time at which it stopped, with the failure. A run that one of
    the breakpoints stops gives its checkpoint. A part that this engine does not run stops the run
    with a failure of the kind `outside`, a formula that reads itself with one of the kind
    `reads_itself`, and a fault of the engine (`InternalFault`) with one of the kind `internal`: at
    0 h, with no history, where the plan meets it (`run.refused`). A configuration that the program
    cannot take is refused (`napkin.program.config.ConfigurationError`)."""
    try:
        plan = Plan.of(program, configuration)
    # A fault of the engine while the plan is made stops this run as any other failure does, so
    # that a study of many runs goes on (`failures.InternalFault`).
    except (Outside, SimulationError, InternalFault) as refusal:
        return refused(configuration, refusal)
    return Run(plan, breakpoints).run()


def methods_for(program, configuration):
    """The methods that can hold each connected set of a run of a program at its start: {the name of
    the set, its first flow or its solver: the methods, in the order of `config.METHODS`}. A method
    holds a set when it applies to the set and a run that forces it (`Configuration.method`) runs the
    set on it at its start (`Ways.placed`). A part that this engine does not run is refused
    (`Outside`)."""
    found = {}
    for method in METHODS:
        plan = Plan.of(program, replace(configuration, method=method))
        placement = Run(plan).ways.placed(plan.sets)
        for index, connected in enumerate(placement.sets):
            held = found.setdefault(connected.name, [])
            if placement.problem is None and index not in placement.refused and applies(method, connected):
                held.append(method)
    return {name: tuple(methods) for name, methods in found.items()}


def loads(data):
    """The checkpoint of the bytes of its file (`dumps`): what the file holds, with the logical state
    and the record so far of a run made again from its saved state, which does not go on
    (`checkpoints.Breaks.loaded`). Bytes of another format or of another version of the engine are
    refused by name (`CheckpointError`)."""
    found = unpacked(data)
    made = Run(Plan.of(found.program, found.configuration), found.breakpoints)
    try:
        restore(made, found.saved)
    except Malformed as problem:
        raise CheckpointError(f'a damaged checkpoint: its state: {problem}') from None
    return made.breaks.loaded(found)


def resume(program, checkpoint):
    """Go on with a checkpoint of a run of a program, in this process or another: the run is made
    again from the checkpoint's saved state (`saved.py`), with its edits, and goes on from the stop.
    Return the completed record or the next checkpoint. If you resume without an edit, the record is
    the record of the run that did not stop, bit for bit (`docs/language/numerics.md`,
    "Reproducibility"). A checkpoint of another program or of another version of the engine is refused
    (`CheckpointError`), and so is one whose saved state does not make its state again."""
    return LiveRun.restored(program, checkpoint).resume()


class LiveRun:
    """One run of a program under a configuration, for a caller that stops it, edits it and goes on in place
    (`napkin.session`). It gives these operations of the run (`run.Run`) and nothing else of it. A run is
    made or refused at once: a part that the engine does not run is an `Outside`, a formula that reads
    itself a `SimulationError` of the kind `reads_itself`, a configuration that the program cannot take a
    `ConfigurationError`, and a breakpoint that the program cannot take a `CheckpointError`."""

    def __init__(self, program, configuration, breakpoints=()):
        self._run = Run(Plan.of(program, configuration), tuple(breakpoints))

    @classmethod
    def restored(cls, program, checkpoint):
        """The run that a checkpoint stopped, made again from its saved state and waiting at its stop. A
        checkpoint that this engine cannot go on with is refused (`validate_checkpoint`)."""
        validate_checkpoint(program, checkpoint)
        made = cls.__new__(cls)
        made._run = Run.restored(Plan.of(program, checkpoint.configuration), checkpoint)
        return made

    @property
    def configuration(self):
        """The configuration of the run."""
        return self._run.plan.configuration

    def run(self):
        """Run from the start: the record, to the horizon or to the failure that stopped the run, or the
        checkpoint of the first stop."""
        return self._run.run()

    def edit(self, target, value):
        """Give the stored value at a record key a new value at the stop where the run waits. Gives the
        checkpoint with the edit; `CheckpointError` refuses an edit, with nothing changed."""
        return self._run.edit(target, value)

    def resume(self):
        """Go on past the stop where the run waits: the completed record or the next checkpoint."""
        return self._run.resume()


def validate_checkpoint(program, checkpoint):
    """Common identity and saved-state checks before rebuilding a run or a session."""
    if program_digest(program) != program_digest(checkpoint.program):
        raise CheckpointError('the checkpoint is of another program: the SHA-256 of its bytes differs')
    if engine_digest() != checkpoint.engine:
        raise CheckpointError(
            'the checkpoint was made by another version of the engine: resume it with that version'
        )
    if not checkpoint.saved:
        raise CheckpointError('the checkpoint holds no saved state of the engine')
