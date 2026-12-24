"""The run configuration: everything that one run of a program needs besides the program itself.

One engine invocation runs one program under one configuration and gives one record (D9). The
configuration holds the values of the inputs, the mode and the seed, the limits of a runaway run
(D6), the solver budgets (D0), the numerical settings, and the request of what to record. It has no
player and no pick (docs/design/decisions.md, change 15): a caller who wants another value stops
the run at a breakpoint and edits it (`checkpoint.py`).

- **An input value** follows the declared type (D2): a number with a unit of its dimension, a
  yes/no, an enum member, a text, or a distribution for a distribution-valued input. A number
  overrides a default draw: the draw is skipped. Its unit is a spelling of the program's table, or a
  unit of the library that the program does not spell, given whole with its dimension and scale
  (`parts.Unit`), so a caller can write a repair time in days for a model that spells only hours.
- **The mode** is `sampled` (each executed draw samples, under the seed) or `median` (a numeric
  draw is its distribution's median, a categorical one the most likely eligible outcome, the first
  declared of them on a tie). A median run has no seed.
- **Budgets** count work, never seconds, so a run that succeeds on one machine succeeds on another:
  the linear programs of one fair-sharing step, the Newton steps of each distance stage, and the
  iterations of its exact fallback. A step that cannot finish within its budget stops the run with
  a diagnostic that names it.
- **The range of a setting** is checked when the configuration is made (`ConfigurationError`), so
  that a run never meets a setting that it cannot take. A limit, a budget and `max_evaluations` are
  counts: each is a whole number from 1, and no value turns one off (the engine counts to it).
  `rtol`, `atol_factor`, `max_step` and `crossing` are finite numbers above zero.
- **The request** says until when and what to record, within a budget of pieces (R-A4a-07): the
  values that the record holds have at most that many pieces, and a record that would hold more ends
  at the last time at which they fit, with a failure that names the budget (`record.Record.within`).
  The store keys the requested record by its horizon, selection and budget together with the
  rest of the configuration (`store.key`).
- **The method** (docs/engine/methods.md) is None, and the engine chooses the method of each
  connected set, or one of `METHODS`, which then runs each set that it applies to: a plain method
  (`lines`, `sparse`) each set of no declared solver, `declared` or
  `moving_declared` each set of a declared solver. A run whose method cannot hold a set that it
  applies to stops, and names the set (`napkin.engine.timeline.plan.choose`). A checkpoint keeps the
  method, so a resumed run keeps it.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING

from ..core.units import finite_number
from .parts import Unit
from .refs import Distribution, EnumValue, Number

if TYPE_CHECKING:  # record.py imports Numerics: a record's manifest holds the settings of its run
    from .record import Key

SAMPLED, MEDIAN = 'sampled', 'median'
# The methods that run a connected set (docs/engine/methods.md), which a configuration can choose.
METHODS = ('lines', 'sparse', 'declared', 'moving_declared')
LINES, SPARSE, DECLARED, MOVING_DECLARED = METHODS
# The older names of methods, each with the method that runs its sets now.
RENAMED = {'component': 'sparse', 'family': 'lines'}


class ConfigurationError(ValueError):
    """A configuration that no run can take."""


def checked_hours(value, setting):
    """The time in hours as the run holds it. Only a horizon may be zero."""
    if (
        not isinstance(value, Number)
        or not finite_number(value)
        or value < 0
        or (setting == 'resolution' and float(value) == 0)
    ):
        sign = 'positive' if setting == 'resolution' else 'nonnegative'
        raise ConfigurationError(f'the {setting} must be a finite {sign} number of hours')
    return float(value)


@dataclass(frozen=True)
class Quantity:
    """A number in a unit: a spelling of the program's table (`''` for a plain number), or a unit of
    the library with its dimension and scale, `Unit('day', (('time', 1),), Fraction(24))`."""

    number: Number
    unit: str | Unit = ''


@dataclass(frozen=True)
class InputValue:
    """The value of one input of one member (`''` names the root)."""

    member: str
    name: str
    value: Quantity | bool | EnumValue | str | Distribution


def _in_range(record, counts):
    """Refuse a setting of a record out of its range (see the module): a count (a name in `counts`)
    is a whole number from 1, and any other setting is a finite number above zero."""
    for item in fields(record):
        value = getattr(record, item.name)
        if item.name in counts:
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ConfigurationError(f'{item.name} must be a whole number from 1, not {value!r}')
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < math.inf:
            raise ConfigurationError(f'{item.name} must be a positive finite number, not {value!r}')


@dataclass(frozen=True)
class Limits:
    """The limits of a runaway run (D6): starts of one event over the run, occurrences of one event
    alive at once, and rounds at one time."""

    max_occurrences: int = 1_000_000
    max_active: int = 100_000
    max_rounds: int = 1_000

    def __post_init__(self):
        _in_range(self, counts=('max_occurrences', 'max_active', 'max_rounds'))


@dataclass(frozen=True)
class Budgets:
    """The work that one solve of the selection order may spend on its two costly steps (D0), which
    the solve library takes as it is (`napkin/engine/solve/solver.py`, `Solver`): the linear
    programs of the fair-sharing step over all its tiers, the Newton steps of each distance stage,
    and the iterations of the QP of HiGHS that is the exact fallback of a distance stage. Budgets
    count deterministic work, never seconds, so that a run that succeeds on one machine succeeds on
    another.

    The defaults pass the cases of prototype A3 at 3,000 places with room to spare: there fair
    sharing takes 50 to 170 programs, and the distance method converges on the face that fair
    sharing leaves in 98 to 177 Newton steps (163 at 1,000 places with shortage), with no fallback
    (`scratch/rewrite/b1/solve/bench.py` at af5428b). A3's QP took 20,561 iterations on that face."""

    fair_programs: int = 1_000
    newton_steps: int = 500
    qp_iterations: int = 100_000

    def __post_init__(self):
        _in_range(self, counts=('fair_programs', 'newton_steps', 'qp_iterations'))


@dataclass(frozen=True)
class Numerics:
    """The numerical settings: the relative tolerance of integration, the absolute tolerance of a
    store as a factor of its scale, the longest step (h), the most evaluations of one run, and the
    half width of the window of a moment (h, `crossing`): the window of a moment at time t holds the
    times from t - `crossing` to t + `crossing`, both included, and the first time that the engine
    tells apart from t is the first float time past it (`moment.Clock`). A change of a
    trigger's condition or of a keyed read is placed to within `crossing`, and the arrival of a store
    at a bound closer, at its root (docs/python-api.md, "The time between two moments")."""

    rtol: float = 1e-9
    atol_factor: float = 1e-10
    max_step: float = 1.0
    max_evaluations: int = 2_000_000
    crossing: float = 1e-8

    def __post_init__(self):
        _in_range(self, counts=('max_evaluations',))

    @property
    def comparison_factor(self):
        """The factor of the comparison band (docs/language/numerics.md): the larger of rtol and atol_factor."""
        return max(self.rtol, self.atol_factor)


@dataclass(frozen=True)
class Request:
    """What to record: the horizon (h, an inclusive cutoff), and every value or only `keys`, within a
    budget of pieces (R-A4a-07): the most pieces that the values of the record may have, which the
    record enforces (see the module).

    The horizon is held as the run holds every time (`engine.timeline.moment.Clock`): its exact value,
    rounded once to a float. A model's `horizon 0.3 days` is the exact 36/5 h, and the request holds
    7.2, the very float of the run's last moment and of a caller's `7.2 h`, so a read at the horizon
    however it is spelled is a read at the time that the run reached, not past it."""

    horizon: Number
    everything: bool = True
    keys: tuple[Key, ...] = ()
    pieces: int = 10_000_000

    def __post_init__(self):
        object.__setattr__(self, 'horizon', checked_hours(self.horizon, 'horizon'))
        if isinstance(self.pieces, bool) or not isinstance(self.pieces, int) or self.pieces < 1:
            raise ConfigurationError(
                f'the budget of pieces must be a whole number from 1, not {self.pieces!r}'
            )


@dataclass(frozen=True)
class Configuration:
    """One run's inputs, mode, seed, limits, budgets, numerics, request and method (see the module)."""

    request: Request
    inputs: tuple[InputValue, ...] = ()
    mode: str = MEDIAN
    seed: int | None = None
    limits: Limits = Limits()
    budgets: Budgets = Budgets()
    numerics: Numerics = Numerics()
    method: str | None = None

    def __post_init__(self):
        if self.mode not in (SAMPLED, MEDIAN):
            raise ConfigurationError(f'the mode is sampled or median, not {self.mode!r}')
        object.__setattr__(self, 'method', RENAMED.get(self.method, self.method))
        if self.method is not None and self.method not in METHODS:
            raise ConfigurationError(f'the method is one of {", ".join(METHODS)}, not {self.method!r}')
        if self.mode == SAMPLED and (isinstance(self.seed, bool) or not isinstance(self.seed, int)):
            raise ConfigurationError('a sampled run needs a whole-number seed')
        if self.mode == MEDIAN and self.seed is not None:
            raise ConfigurationError('a median run has no seed')
        counts = Counter((item.member, item.name) for item in self.inputs)
        twice = sorted(str(key) for key, count in counts.items() if count > 1)
        if twice:
            raise ConfigurationError(f'an input is given twice: {", ".join(twice)}')
