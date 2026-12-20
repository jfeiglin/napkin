"""Verify each sparse group that goes on across a moment against a fresh sharing at the settled moment:
the group made again from its state there, as a checkpoint makes it, gives the rates of a fresh group."""

from collections import ChainMap
from copy import copy
from math import isfinite
from unittest.mock import patch

from napkin.core.comparisons import Comparisons
from napkin.engine.timeline import saved
from napkin.engine.timeline.plan import RATE, RESULT, STATE
from napkin.engine.timeline.run import Run
from napkin.engine.timeline.sparse import Sparse
from napkin.engine.timeline.ways import Ways

RATE_TOLERANCE = 1e-4
_RESTART = Ways.restart_at_moment


def watched(check):
    """`Ways.restart_at_moment`, which then calls `check(way, t)` for each sparse group with stores that
    was installed before the restart and goes on after it. A retired way is marked dead, and a
    replacement at the same time is another object."""

    def restart_at_moment(ways, affected, made, changed_names, joined, left):
        previous, t = tuple(ways.instances), ways.run.now
        stay = _RESTART(ways, affected, made, changed_names, joined, left)
        for way in previous:
            if way.method in ('sparse', 'component') and way.alive and way.stores:
                check(way, t)
        return stay

    return restart_at_moment


class _MomentState(Run):
    """Read the levels of the stocks and published external rates without stepping any live solver."""

    def __init__(self, live, t):
        self.__dict__ = vars(live).copy()
        self.now = t
        # The authored plan is shared, but lazy lookups from this probe must not fill live caches.
        self.plan = copy(live.plan)
        for name, values in vars(self.plan).items():
            if name.startswith('_') and isinstance(values, dict):
                setattr(self.plan, name, ChainMap({}, values))
        units = self.plan.units = copy(live.plan.units)
        self.plan.units.comparisons = Comparisons(
            units,
            live.plan.units.comparisons.factor,
            self.plan.comparison_quantity,
        )
        units.comparisons.concrete_definitions = True
        self._kept, self._stepped, self._indexes, self._known = {}, {}, {}, {}
        self.recorder = copy(live.recorder)
        self.recorder.load_trace(())
        self.recorder.run = self
        self.chance = copy(live.chance)
        self.chance.run = self
        self.chance.plan = self.plan
        self.chance.made = []
        self.stock_state = copy(live.stock_state)
        self.stock_state.run = self

    def value(self, name, t=None, tx=None, *, observations=None, at_keys=False):
        part = self.plan.values.get(name)
        kind = part.kind if part is not None else None
        if kind == STATE and name in self.plan.stocks:
            return self.level(name, self.now)
        if name in self.plan.shared or kind in (RATE, RESULT):
            # Moving rates within the group are calculated by the fresh Sparse field itself.
            # Other sets supply their settled, published answers at this instant.
            return self.published[name] if kind == RESULT else self.published.get(name, 0.0)
        return super().value(name, t, tx, observations=observations, at_keys=at_keys)


def _current_field(way, t):
    state = _MomentState(way.run, t)
    values = {store: state.value(store) for store in way.stores}
    sets = [state.ways.sets[key][0] for key in way.keys]
    fresh = Sparse(state, sets, values, t, way.keys)
    fresh._start()  # choose outgoing branches and allocate on the accepted stock faces
    return fresh.field(t, fresh.y)


def _kept_field(way, t):
    """The rates of a group that goes on across the moment at its state there: the group made again
    from its state (`saved.py`), as a checkpoint at t makes it, so that the live group does not change."""
    method, _, data = saved._instance(way)
    kept = saved._made(_MomentState(way.run, t), method, dict(data), observe=False)
    kept._start()
    return kept.field(t, kept.y)


class Guard:
    """Check each group that a restart keeps (`watched`). Report the first failed store."""

    def __init__(self):
        self.groups = self.stores = 0
        self.first_failure = None
        self._patch = patch.object(Ways, 'restart_at_moment', watched(self.check_continuation))
        self._patch.start()

    def close(self):
        self._patch.stop()

    def report(self):
        return dict(
            groups=self.groups,
            stores=self.stores,
            first_failure=self.first_failure,
        )

    def check_continuation(self, way, t):
        # Each group stands at the moment with no solver: it ended its step there, or it keeps the rest
        # of a step that goes on past the band of the moment (`Sparse.cut`).
        pending = way.pending
        assert way.t == t and way.solver is None, (t, way.t, way.stores)
        assert pending is None or pending.end > way.run.clock.reach(t), (
            t,
            pending.start,
            pending.end,
            way.stores,
        )
        self.groups += 1
        kept = _kept_field(way, t)
        fresh = _current_field(way, t)
        for name, kept_rate, fresh_rate in zip(way.stores, kept, fresh, strict=True):
            self.stores += 1
            # Time is in hours, so the absolute floor is one stock scale per hour.
            scale = max(way.run.own_scale(name), abs(kept_rate), abs(fresh_rate))
            limit = RATE_TOLERANCE * scale
            if not isfinite(kept_rate - fresh_rate) or abs(kept_rate - fresh_rate) > limit:
                self.first_failure = dict(
                    time=t,
                    group=tuple(way.stores),
                    store=name,
                    kept_rate=float(kept_rate),
                    fresh_rate=float(fresh_rate),
                    limit=float(limit),
                )
                raise AssertionError(f'The rate of a kept group differs at the moment: {self.first_failure}')


def install():
    """Enable the guard of kept groups for runs in this process. Call guard.close() after the runs."""
    return Guard()
