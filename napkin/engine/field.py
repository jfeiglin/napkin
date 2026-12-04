"""The field of a run at its start, for a reader of the run outside a simulation (docs/python-api.md,
"Dynamics").

A reader of a run at its start reaches the engine through this module: `napkin.dynamics`, which reads
no other part of the engine but its public names (tests/architecture/test_dynamics.py), and the tests
of the engine that read the instances of a run at its start.

- **The start for a reader** (`at_start`). The run starts as every run starts (`Run.prepare`): the
  values at the start, the checks of the setup, and the size and the bounds of each store. A run then
  waits for the commit of its setup to start its connected sets (`moment.py`). A reader does not run
  the setup: it starts each connected set at once, except the sets that wait for the solve of the
  setup (`waiting`). These are the sets of a declared solver, and the sets that read their rates or
  their results, also through other such sets. No stage runs, and no rule fires.
- **The field** (`Field`). The rates of the stores of the sets whose rates move between moments, at a
  state of those stores and a time. The instance of the way of each set gives its rates. The method of
  a set is the method that the plan chooses for it under `Configuration.method` (`plan.choose`), as in
  a run, so the reader reads the equations that the run integrates.
- **The ranges** (`ranges`). The bounds of each value, as the start of a run reads them.
- **A store on its bound** (`Field.at_bound`). The engine's one test of a stock on its bound, as a run
  applies it to its stores and its books test the level that a contact puts there
  (`numerics.on_bound`, `allocation.StockFaces`, `timeline/books.py`).

`_rates` is the one place where a reader reads the internals of a way. It waits for a public
operation of `Way` that gives the same rates.
"""

from __future__ import annotations

import numpy as np

from ..core.errors import ExpressionError
from .allocation import StockFaces
from .failures import SimulationError
from .timeline.plan import COMPONENT, DECLARED, MOVING_DECLARED, SPARSE, STATE, Plan, method_of
from .timeline.run import Run

# What an evaluation of the rates raises where the field has no value at a state: a request or a
# capacity that the run refuses, a formula that fails.
FAILURES = (SimulationError, ExpressionError, ArithmeticError)


def at_start(run):
    """Start a run for a reader of the run at its start (see the module): the start of every run
    (`Run.prepare`), then, at time 0, the instances of the ways of the connected sets that do not wait
    for the solve of the setup (`ways.Ways.build`). Gives (the values at the start, the size of each
    store, the instances of the run)."""
    values = run.prepare()
    plan = run.plan
    run.waiting = _waiting(plan)
    run.ways.build([connected for connected in plan.sets if connected not in run.waiting], run.env, 0.0)
    return values, run.sizes, list(run.ways.instances)


def _waiting(plan):
    """The connected sets of a plan that wait for the solve of the setup: the sets of a declared
    solver, and the sets that read their rates or their results, also through other such sets."""
    waiting = [connected for connected in plan.sets if connected.way == DECLARED]
    given = set()
    for connected in waiting:
        given |= _given(plan, connected)
    while True:
        more = [connected for connected in plan.sets if connected not in waiting and connected.rates & given]
        if not more:
            return waiting
        waiting += more
        for connected in more:
            given |= _given(plan, connected)


def _given(plan, connected):
    """What a set gives that the settings of other sets read: the rates of its flows and of their
    endpoints, and the results of its solver."""
    return {name for flow in connected.flows for name in plan.rates_of_flow(flow)} | set(connected.results)


def _rates(instance, t, y):
    """The rate of each store of an instance of a way whose rates move (`instance.stores`, per hour, in
    canonical units) at the time t and the state `y` of its stores. The rates are those inside the
    bounds: no bound holds a store, and no branch that a segment chose holds, because a reader asks for
    the rates at independent states on each side of a switch. Each keyed read that moves holds the entry
    that it selects at t and `y`. A reader accepts the state, so the requests follow the rule of their
    sign at a state that a run accepts (`engine.requests`): a request below zero by more than its band
    stops the run (`bad_setting`), and the field has no value there. The evaluations count for no
    budget of the run, as the evaluations of the record do.

    This function reads the internals of the instance (`choose`, `sides`, `clock`, the flags of the
    stores on their bounds, `select`, `field`, `below`, `_test_requests`, `evaluations`). It waits for a
    public operation of `Way`, `rates(t, y)`, with this meaning, that leaves the state of the instance
    as it was."""
    evaluations = instance.evaluations
    instance.choose({})
    instance.sides, instance.clock = (), None
    instance.lower_flags = np.zeros(len(instance.stores), dtype=bool)
    instance.upper_flags = np.zeros(len(instance.stores), dtype=bool)
    instance.below = False
    instance.select(t, y)
    try:
        rates = instance.field(t, y)
        instance._test_requests(t, y)
        return rates
    finally:
        instance.evaluations = evaluations


class Field:
    """The field of a run of a program under a configuration at its start (see the module).

    - `stores`: the stores of the sets whose rates move, in the order of the program. A state of the
      field gives a value to each store, in the canonical unit of its dimension.
    - `active`: the stores of `stores` that the rates read, through formulas, reductions and dynamic
      reads.
    - `passive`: the stores of `stores` that the rates do not read, and the stores of the sets whose
      rates do not move.
    - `held`: the stored values outside `stores` that the rates read.
    - `start`, `sizes`, `bounds`, `units`: for each store of `stores`, its value at the start, its size,
      its bounds (low, high), and one of its declared unit in canonical units.
    - `horizon`: the horizon of the run, in hours.

    The values that the rates read and that hold between moments keep their values at the start: the
    held values, the captured requests and capacities, and the rates of the sets that do not move. A
    set of a declared solver whose problem moves, and a set whose rates move and that waits for the
    solve of the setup, give no field: the constructor names them (ValueError)."""

    def __init__(self, program, configuration):
        plan = Plan.of(program, configuration)
        run = Run(plan)
        values, sizes, _ = at_start(run)
        waiting = {id(connected) for connected in run.waiting}
        moving, still, instances = [], [], {}
        for connected in plan.sets:
            name = (connected.flows or (connected.solver,))[0]
            if method_of(connected) == MOVING_DECLARED:
                raise ValueError(
                    f'{name}: a declared solver determines these rates, and its problem moves; the '
                    'field reads the rates of the continuous engine and of the sparse integrator'
                )
            if id(connected) in waiting and connected.way in (COMPONENT, SPARSE):
                raise ValueError(
                    f'{name}: these rates read what a declared solver gives, which settles after the '
                    'setup; the field reads the run at its start'
                )
            # A set whose settings read a moving rate of another set integrates with it, on the
            # sparse integrator (`ways.Ways.build`): its instance says whether it moves.
            instance = run.ways.instance_of(connected.flows[0]) if connected.flows else None
            if instance is not None and instance.moves:
                moving.append(connected)
                instances[id(instance)] = instance
            else:
                still.append(connected)
        place = {name: k for k, name in enumerate(plan.values)}
        stores = {name for instance in instances.values() for name in instance.stores}
        self.stores = tuple(sorted(stores, key=place.__getitem__))
        index = {name: k for k, name in enumerate(self.stores)}
        self._parts = [
            (instance, np.array([index[name] for name in instance.stores], dtype=int))
            for instance in instances.values()
        ]
        reads = set().union(*(connected.reads for connected in moving))
        self.active = tuple(name for name in self.stores if name in reads)
        resting = [name for name in self.stores if name not in reads]
        resting += [store for connected in still for store in connected.stores]
        self.passive = tuple(sorted(set(resting), key=place.__getitem__))
        held = {name for name in reads - stores if name in place and plan.values[name].kind == STATE}
        self.held = tuple(sorted(held, key=place.__getitem__))
        self.start = {name: float(values[name]) for name in self.stores}
        self.sizes = {name: float(sizes[name]) for name in self.stores}
        self.bounds = {name: run.bounds[name] for name in self.stores}
        self.units = {name: _scale(plan, name) for name in self.stores}
        self.horizon = float(plan.horizon)
        lower, upper = (np.array([self.bounds[name][k] for name in self.stores], dtype=float) for k in (0, 1))
        self._faces = StockFaces.of(run, self.stores, lower, upper)

    def rates(self, t, y):
        """The rate of each store of `stores` (per hour, in canonical units) at the time t and the state
        `y`, one value for each store of `stores`. Where the field has no value at the state, the error
        of the engine (`FAILURES`)."""
        y = np.asarray(y, dtype=float)
        derivative = np.zeros(len(y))
        for instance, rows in self._parts:
            derivative[rows] = _rates(instance, float(t), y[rows])
        return derivative

    def at_bound(self, y):
        """The stores of `stores` on one of their bounds at the state `y`, one value for each store of
        `stores`: by the engine's one test of a stock on its bound (`numerics.on_bound`), in the
        comparison band of the stock at the bound, or past it. The band is the comparison factor times
        the largest of the stock's own scale, the size of the bound and the size of its value, as a run
        reads its stores (`allocation.StockFaces`) and its books test a contact (`timeline/books.py`)."""
        low, high = self._faces.flags(np.asarray(y, dtype=float))
        return tuple(name for name, flag in zip(self.stores, (low | high).tolist()) if flag)


def ranges(program, configuration):
    """{name: (low, high)}: the bounds of each input, stored value and captured setting, as the start of
    a run of the program under the configuration reads them (`Run.start`), each in its declared unit.
    An end that a value does not have is infinite."""
    plan = Plan.of(program, configuration)
    run = Run(plan)
    run.start()
    found = {}
    for name, (low, high) in run.bounds.items():
        scale = _scale(plan, name)
        found[name] = (low / scale, high / scale)
    return found


def _scale(plan, name):
    """One of the declared unit of a value in canonical units (1 for a value with no unit)."""
    unit = plan.values[name].unit
    return plan.units.scale(unit) if unit else 1.0
