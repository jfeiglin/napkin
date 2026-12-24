"""The judge of a program: its run on the reference, exact or numerical, with the size of its error.

`judged(program, configuration)` runs a program on the exact mode of the reference (`run.py`). Where that does
not cover the program, it runs the numerical mode (`numeric.py`) two times: with the longest step `step`, and
with half of it and a finer accuracy. The answer is the second run. The two runs must make the same
decisions, and their levels and rates must agree within `PROMISED` at `LOOKS` times over the run: else the
judge raises `NotCovered`. The
differences of the two runs, times `SAFETY`, are its estimate of its own error (`Judged.error`,
`Judged.late`).

A step can pass over a peak that is much narrower than itself, in both runs. The caller names the narrowest
one (`narrowest`), or gives the longest step (`step`).
"""

from dataclasses import dataclass
from fractions import Fraction

from .errors import NotCovered, RunFailed
from .from_program import config_of, drive, model_of, run_of, values_at
from .numeric import NumericRun

PROMISED = 1e-6  # the largest error that the judge gives an answer with, relative to the scale of a value
SAFETY = 4  # the estimate of an error is this many times the difference of the two runs
FINER = 1e-2  # the accuracy of the second run, as a part of that of the first
ACCURACY = 1e-9  # the accuracy of the first run (`NumericRun`)
PEAK = 8  # the steps across the narrowest peak
LOOKS = 61  # the parts of the run at whose ends the levels and the rates of the two runs must agree
DECISIONS = ('start', 'done', 'stage', 'skip', 'fire', 'draw', 'move', 'edit')


@dataclass(frozen=True)
class Judged:
    """A run of the reference as `run_of` gives it (the run and its failure), and a second run of the numerical
    mode with longer steps (None for the exact mode, which has no error)."""

    run: object
    failure: object
    program: object
    rough: object = None

    @property
    def exact(self):
        return self.rough is None

    def values(self, keys, times):
        """One series for each key of the record, in its declared unit (`values_at`)."""
        return values_at(self.run, self.program, keys, times)

    def error(self, keys, times):
        """The estimate of the error of each value of `values`, zero for the exact mode. At a time at which the two
        runs are on two sides of a jump, that is the size of the jump."""
        if self.exact:
            return {key: [0.0] * len(times) for key in keys}
        fine, rough = self.values(keys, times), values_at(self.rough, self.program, keys, times)
        return {key: [_error(a, b) for a, b in zip(fine[key], rough[key])] for key in keys}

    @property
    def late(self):
        """The estimate of the error of the time of a decision and of the end of the run, in hours."""
        return 0.0 if self.exact else SAFETY * _late(self.run, self.rough)


def _error(a, b):
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return SAFETY * abs(float(a - b))
    return 0.0 if a == b else float('inf')


def _decisions(run):
    return [entry for entry in run.trace if entry.kind in DECISIONS]


def _late(run, other):
    """The largest difference between the times of two runs that make the same decisions."""
    times = [(run.view.t, other.view.t)]
    times += [(a.t, b.t) for a, b in zip(_decisions(run), _decisions(other))]
    return max(abs(float(a - b)) for a, b in times)


def longest_step(configuration, step=None, narrowest=None):
    """The longest step of a run, in hours: `step`, else a part of the narrowest peak that the caller names, else
    the step cap of the configuration, and at most an eighth of the horizon."""
    if step is not None:
        return float(step)
    if narrowest is not None:
        return float(narrowest) / PEAK
    return min(configuration.numerics.max_step, configuration.request.horizon / PEAK)


def numerical(program, configuration, step=None, narrowest=None, stops=()):
    """The answer of the numerical mode (`Judged`), also for a program that the exact mode covers."""
    longest = longest_step(configuration, step, narrowest)
    runs = []
    for h, accuracy in ((longest, ACCURACY), (longest / 2, ACCURACY * FINER)):
        try:
            run = NumericRun(model_of(program), config_of(program, configuration), step=h, accuracy=accuracy)
        except RunFailed as e:
            return Judged(None, e, program)
        runs.append(drive(run, program, stops))
    (rough, failed), (fine, failure) = runs
    _agree(fine, failure, rough, failed)
    return Judged(fine, failure, program, rough)


def judged(program, configuration, step=None, narrowest=None, stops=()):
    """The run of a program on the exact mode, or on the numerical mode where the exact one does not cover it."""
    try:
        run, failure = run_of(program, configuration, stops)
        return Judged(run, failure, program)
    except NotCovered:
        return numerical(program, configuration, step, narrowest, stops)


def _agree(fine, failure, rough, failed):
    """Refuse two runs of the numerical mode that do not tell the same story."""
    ends = [type(failure), type(failed)]
    if ends[0] is not ends[1]:
        raise NotCovered(
            f'the two steps end in two ways: {failure or "the horizon"}, {failed or "the horizon"}'
        )
    a, b = _decisions(fine), _decisions(rough)
    if [(x.kind, x.label, x.step) for x in a] != [(x.kind, x.label, x.step) for x in b]:
        raise NotCovered('the two steps make two series of decisions')
    if (late := _late(fine, rough)) > PROMISED:
        raise NotCovered(f'the times of the two steps differ by {late:.3g} h')
    for k in range(LOOKS + 1):
        at = min(fine.view.t, rough.view.t) * Fraction(k, LOOKS)
        levels, others = fine.state_at(at), rough.state_at(at)
        for name, (value, size) in levels.items():
            other = others[name][0] if name in others else 0
            if abs(value - other) > PROMISED * max(size, abs(value)):
                raise NotCovered(
                    f'{name} at {float(at):.6g} h: the two steps give {float(value)!r} and {float(other)!r}'
                )
