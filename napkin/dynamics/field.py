"""The continuous field of one run at its start, outside a simulation (docs/python-api.md, "Dynamics").

Between moments, the stores that flows meet move by the rates of their flows. `VectorField` gives
those rates at any state and time. It reads them from the engine's field of a run of a program under
a configuration at its start (`napkin.engine.field.Field`): the run starts as every run starts, and
the instance of the way of each set that moves gives its rates, on the method that the plan chooses
for the set under `Configuration.method`. So the equations of the analysis are the equations that the
engine runs: one implementation.

- **The state** is the stores of the sets that move, in the order of the program, each in the
  canonical unit of its dimension, as the engine holds it. Several such sets make one field: the
  rates of a set read its own stores only, so its block of the derivative is its own.
- **What holds.** The values that the rates read and that hold between moments keep their values at
  the start: stored values that no flow meets (`held`), captured requests and capacities, the rates
  of the sets that do not move. Nothing of the setup runs and no rule fires. A keyed read by the time
  selects its member at the time at which the field is read.
- **Inside the bounds.** No bound and no stock face holds, so the field is the one inside the bounds,
  where no bound cuts a flow. Capacities, the settings of endpoints and local sharing still apply.
- **Where the field has a value.** Each state of the field is a state that a run accepts, so each
  request follows the rule of its sign there (`napkin.engine.requests`): a request below zero by more
  than its band stops a run, and the field has no value at that state (`OutsideDomain`), as where a
  formula fails or a rate is not finite. A derivative at the edge of that domain takes the difference
  on the side that has a value. A check of the engine on its own work that fails (a failure of the
  kind `internal`) is a defect of the engine, not an edge of the domain: the field gives it as it is.
- **Active and passive.** The analysis follows the active stores: those that the requests and the
  capacities of the flows read, through formulas. A store that only fills or drains and that nothing
  reads, such as a tally that counts, is passive: it has no equilibrium and changes nothing of the
  others. So are the stores of the sets whose rates read nothing that moves.

Other start values and input values make another program and another configuration (`started`,
`configured`): a configuration sets inputs only. A set of a declared solver whose problem moves, and
a set that waits for the solve of the setup, give no field: the constructor names them.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..engine.field import FAILURES, Field
from ..engine.timeline.record import key_of
from ..program import parts as p
from ..program.build import X, expr_of, q
from ..program.config import InputValue, Quantity
from ..program.refs import EnumValue

# The relative step of a finite difference, in units of a store's size.
DIFFERENCE_STEP = 1e-6
# A derivative has a kink where the forward and the backward differences of an entry differ by more
# than this share of the largest entry (in units of the sizes), and the difference stays when the step
# halves. On a smooth field the difference is the curvature times the step, so it halves too.
KINK = 1e-6


class OutsideDomain(ValueError):
    """The field cannot be evaluated at a state: a rate is negative, not finite or fails."""


def value_at(program, path):
    """(member id, name, part) of the value at a path of a member or of the root (`tank.water`,
    `effort`), or KeyError."""
    key = key_of(program, path)
    if len(key.steps) != 1:
        raise KeyError(f'{path} is no value of a member or of the root')
    name = key.steps[0]
    part = program.member(key.owner)[0].part(name) if key.owner else program.root_value(name)
    if not isinstance(part, p.Value):
        raise KeyError(f'{path} is no value of the program')
    return key.owner, name, part


def _member_of(program, value_type, value, path):
    """An enum member's name as the record of its read, after it is checked against its enum."""
    members = program.enum(value_type.enum).members
    if value not in members:
        raise ValueError(f'{path} takes a member of {value_type.enum} ({", ".join(members)}), not {value!r}')
    return EnumValue(value_type.enum, value)


def _typed(program, value_type, value, path):
    """A value as a configuration gives it: a number as a quantity in the declared unit, the name of
    an enum member as that member; any other as it is, which the engine checks against the type."""
    if isinstance(value_type, p.Number):
        return Quantity(float(value), value_type.unit)
    if isinstance(value_type, p.EnumType):
        return _member_of(program, value_type, value, path)
    return value


def configured(program, configuration, values):
    """The configuration with the input values `values`: {path of an input: its value}, a number in
    the input's declared unit, a yes/no, the name of an enum member, a text or a distribution. The
    engine checks each against the input's type and range when a run starts (D2)."""
    given = {(item.member, item.name): item for item in configuration.inputs}
    for path, value in values.items():
        member, name, part = value_at(program, path)
        if part.kind != p.INPUT:
            raise KeyError(f'{path} is no input: a configuration sets only inputs')
        given[(member, name)] = InputValue(member, name, _typed(program, part.type, value, path))
    return replace(configuration, inputs=tuple(given.values()))


def started(program, values):
    """The program whose stored values of `values` start at other values: {path of a stored value of
    a member or of the root: its start value}, a number in the value's declared unit, a yes/no, the
    name of an enum member or a text. The engine checks the bounds of each when a run starts."""
    for path, value in values.items():
        member, name, part = value_at(program, path)
        if part.kind != p.STATE:
            raise KeyError(f'{path} is no stored value: an input is set by a configuration (`configured`)')
        if isinstance(part.type, p.Number):
            init = expr_of(q(float(value), part.type.unit))
        elif isinstance(part.type, p.EnumType):
            init = expr_of(X.read(_member_of(program, part.type, value, path)))
        else:
            init = expr_of(value)
        if not member:
            root = tuple(replace(each, init=init) if each.name == name else each for each in program.root)
            program = replace(program, root=root)
            continue
        template, row = program.member(member)
        own = template.members[row]
        inits = (*((found, each) for found, each in own.values if found != name), (name, init))
        members = list(template.members)
        members[row] = replace(own, values=inits)
        templates = tuple(
            replace(each, members=tuple(members)) if each is template else each for each in program.templates
        )
        program = replace(program, templates=templates)
    return program


class VectorField:
    """The rates of the active stores of a program's run at a state and a time, in canonical units
    per hour (see the module). A call `field(x, t)` gives the rates of the active stores at the active
    values `x`, with every other store of a set that moves at its value at the start."""

    def __init__(self, program, configuration):
        self.program, self.configuration = program, configuration
        engine = self.engine = Field(program, configuration)
        self.state_ids = engine.stores
        self.names, self.passive, self.held = engine.active, engine.passive, engine.held
        index = {name: k for k, name in enumerate(engine.stores)}
        self.rows = np.array([index[name] for name in self.names], dtype=int)
        self.base = np.array([engine.start[name] for name in engine.stores], dtype=float)
        self.scales = np.array([engine.sizes[name] for name in self.names], dtype=float)
        self.lower = np.array([engine.bounds[name][0] for name in self.names], dtype=float)
        self.upper = np.array([engine.bounds[name][1] for name in self.names], dtype=float)
        # One of each active store's declared unit in canonical units: a value divided by it is the
        # value in the store's own unit.
        self.unit_scales = np.array([engine.units[name] for name in self.names], dtype=float)
        self.horizon = engine.horizon

    @property
    def start(self):
        """The active values at the start of the run."""
        return self.base[self.rows].copy()

    def full(self, x):
        """The whole state: the active values `x`, and every other store at its value at the start."""
        y = self.base.copy()
        y[self.rows] = np.asarray(x, dtype=float)
        return y

    def rates_of(self, y, t=0.0):
        """The rate of every store of the state `y` (`state_ids`) at the time t."""
        try:
            derivative = self.engine.rates(t, y)
        except FAILURES as exc:
            if getattr(exc, 'kind', None) == 'internal':
                raise  # a defect of the engine, not a state outside the domain
            raise OutsideDomain(str(exc)) from exc
        if not np.all(np.isfinite(derivative)):
            raise OutsideDomain('A rate is not finite')
        return derivative

    def __call__(self, x, t=0.0):
        return self.rates_of(self.full(x), t)[self.rows]

    def steps(self, x):
        """The finite-difference step of each active store at `x`."""
        return DIFFERENCE_STEP * np.maximum(np.abs(np.asarray(x, dtype=float)), self.scales)

    def _beside(self, x, j, step, t=0.0):
        """The active rates at `x` moved by `step` along the active store j, at the time t. None where
        the moved state lies outside the bounds, or the field has no value there (`OutsideDomain`)."""
        y = np.array(x, dtype=float)
        y[j] += step
        if y[j] < self.lower[j] or y[j] > self.upper[j]:
            return None
        try:
            return self(y, t)
        except OutsideDomain:
            return None

    def jacobian(self, x, t=0.0):
        """The derivative of the active rates by the active values at `x`, per hour: central
        differences, or one-sided ones where a bound lies within one step or the field has no value on
        one side (`_beside`), as where a request falls below zero. `OutsideDomain` where it has no
        value on either side."""
        x = np.asarray(x, dtype=float)
        h = self.steps(x)
        columns = []
        for j in range(len(x)):
            ahead, behind = self._beside(x, j, h[j], t), self._beside(x, j, -h[j], t)
            if ahead is not None and behind is not None:
                columns.append((ahead - behind) / (2 * h[j]))
            elif ahead is not None:
                columns.append((ahead - self(x, t)) / h[j])
            elif behind is not None:
                columns.append((self(x, t) - behind) / h[j])
            else:
                raise OutsideDomain(f'The field has no value on either side of {self.names[j]}')
        return np.array(columns).T if columns else np.zeros((0, 0))

    def one_sided(self, x, t=0.0):
        """(forward, backward, kinks): the derivative of the active rates by the active values at `x`,
        per hour, from forward and from backward differences, column by column, and for each column
        whether the field has a kink at `x`. Where a bound lies within one step, or the field has no
        value on one side (`_beside`), both derivatives take the other side.

        At the kink of a min() or a max(), the central difference mixes the two sides. The test of a kink
        compares the second difference at the step and at half the step: on a smooth field it halves
        with the step, at a kink it stays."""
        x = np.asarray(x, dtype=float)
        n = len(x)
        if not n:
            return np.zeros((0, 0)), np.zeros((0, 0)), np.zeros(0, dtype=bool)
        h = self.steps(x)
        f0 = self(x, t)
        forward, backward = np.zeros((n, n)), np.zeros((n, n))
        both = []
        for j in range(n):
            up, down = self._beside(x, j, h[j], t), self._beside(x, j, -h[j], t)
            if up is None and down is None:
                raise OutsideDomain(f'The field has no value on either side of {self.names[j]}')
            ahead = (up - f0) / h[j] if up is not None else None
            behind = (f0 - down) / h[j] if down is not None else None
            forward[:, j] = ahead if ahead is not None else behind
            backward[:, j] = behind if behind is not None else ahead
            if ahead is not None and behind is not None:
                both.append(j)
        # In units of the sizes, so that one share compares every entry.
        sizes = self.scales[None, :] / self.scales[:, None]
        floor = KINK * float(np.max(np.abs((forward + backward) / 2 * sizes)))
        kinks = np.zeros(n, dtype=bool)
        for j in both:
            jump = np.abs(forward[:, j] - backward[:, j]) * sizes[:, j]
            rows = jump > floor
            if not rows.any():
                continue
            up, down = self._beside(x, j, h[j] / 2, t), self._beside(x, j, -h[j] / 2, t)
            if up is None or down is None:
                continue
            half = np.abs((up - 2 * f0 + down) / (h[j] / 2)) * sizes[:, j]
            kinks[j] = bool(np.any(half[rows] > 0.75 * jump[rows]))
        return forward, backward, kinks

    def values(self, x):
        """{store: value in its own unit} of the active values `x`."""
        return {name: float(v) / scale for name, v, scale in zip(self.names, x, self.unit_scales)}

    def at_bound(self, x):
        """The active stores on a bound at the active values `x`, by the engine's one test of a stock
        on its bound (`napkin.engine.field.Field.at_bound`), as a run reads them."""
        found = set(self.engine.at_bound(self.full(x)))
        return tuple(name for name in self.names if name in found)


def vector_field(program, configuration, values=None):
    """The field of a run of a program under a configuration, with the input values `values`
    (`configured`)."""
    return VectorField(program, configured(program, configuration, values) if values else configuration)
