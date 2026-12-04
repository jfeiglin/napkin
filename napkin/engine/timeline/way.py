"""The interface of a method (`Way`), and what an installed set publishes and reports when the
timeline reaches a moment."""

from abc import ABC, abstractmethod
from bisect import bisect_right
from functools import cached_property
from math import inf, nextafter
from types import MappingProxyType

from ...core import expr as nodes
from ...core.units import rational
from ..continuous import rate_guard
from ..continuous.transfers import ClockLeg, HeldAmounts, certified_amount, clock_primitive, held_elapsed
from .rate_scope import clock_rates, rate_node
from .stocks import RestingAmounts, RestingRates


class Way(ABC):
    """The interface of a method: an instance runs one or more connected sets of a run between its
    moments (`ways.py`), supplies its answers on its installed trajectory, and gives the contacts that
    it located. Every method makes an instance in the same way (`__init__`) and does the eleven
    operations below that are abstract.

    A way that moves between moments has two positions, which only its own methods move: the end of
    the transfers in its ledger (`commit_through`), and `recorded_through`, the end of the history
    that the recorder holds (`record_through`). Each moves only forward, and the recorded one never
    passes the booked one, so an observation can book transfers without a fit of the history, and a
    fit reads only booked transfers. A way that holds its values between moments has neither, and
    these methods do nothing."""

    @abstractmethod
    def __init__(self, run, sets, values, t, keys, saved=None):
        """An instance of the method for the connected sets `sets` of a run (`plan.Connected`), with
        the ids `keys` that the run gives them, one for each set, from time t on, where each of their
        stores has its value in `values`. `saved` is None for a new instance; for an instance that a
        checkpoint makes again, it is the state that the checkpoint saved, by path (`saved`), and the
        instance reads from it what it captured when the run first made it, and makes from it what
        derives from that state."""

    @abstractmethod
    def begin(self):
        """Start at the time from which the instance runs: its first rates, lines or segment."""

    @abstractmethod
    def retire(self, key):
        """The set `key` leaves the instance at the run's time: nothing of it moves from now on."""

    @abstractmethod
    def peek(self):
        """The time of the next event inside the instance (inf for none): a store that reaches or
        leaves a bound, the end of a segment or of a step of its solver."""

    @abstractmethod
    def step(self, levels=()):
        """Commit the next event (`peek`), with the stores of `levels` placed at their values there.
        Gives (the stores that change, the rates that change, whether an event ended the step)."""

    @abstractmethod
    def snap(self, t=None, through=None):
        """Put the contacts that are due through `through` on their bounds at the moment's time t.
        Gives (the names that change, the stores that met a bound)."""

    @abstractmethod
    def cut(self, t):
        """The run stands at time t inside the next segment: commit it up to t. Gives the stores
        that the cut brought to a bound, or None."""

    @abstractmethod
    def timing_events(self, through):
        """The contacts located through `through`: (time, store or flow, kind)."""

    @abstractmethod
    def answers_at(self, t, incoming, flows):
        """The numeric answers of the flows `flows` at time t, by engine name: of the incoming
        segment (`incoming`), or of the one that the instance starts there."""

    @abstractmethod
    def level_at(self, store, t):
        """The value of a store (or of a result of a declared solver) at a time t inside the present
        window."""

    @abstractmethod
    def rate_at(self, name, t):
        """What the instance gives of a flow at time t: an actual rate, a route's signed rate or a
        served fraction."""

    @abstractmethod
    def linear(self, store):
        """The line of a store until the next event: (value, rate, since), or None on a curve."""

    @abstractmethod
    def _transferred(self, name, t):
        """The amount that the connection `name` carried from the instance's start to t, before the
        corrections of the ledger (`raw_transferred`)."""

    # What a method can do. Callers ask these, never the class of an instance.
    # The name of the method (`plan.METHODS`), which the registry of the methods maps to its class and
    # under which a checkpoint saves an instance (`ways.WAYS`).
    method = None
    # Whether the sets of one level that a build makes on the method run in one instance (the
    # family's and the lines'), not each set in an instance of its own.
    gathers = False
    # Whether the rates of the way move between moments (`MovingTransfers`): its stores move on curves.
    moves = False
    # Whether each rate that the way gives holds through the present segment (the family's and the
    # lines'). A way that moves names the rates of its that hold (`held_rates`).
    holds_rates = False
    # Whether the way records its incoming step at a moment's opening, before the stages change the
    # inputs that its history reads (`Ways.accept_incoming`), or only when its step ends (the sparse
    # integrator's): such a way books at an observation (`observe`), can hold booked history that the
    # recorder lacks (`has_unrecorded`), and records it at a failure (`record_accepted`).
    records_on_arrival = True
    # Whether a step of the way can end inside the band of a moment, before contacts that the band
    # holds: the way then searches the rest of the band (`lookahead`, the sparse integrator's).
    looks_ahead = False
    # Whether the way gives the answers of its incoming segment at a moment's opening, before the
    # stages write the inputs that the fit of its incoming record reads (`Ways.opening`): a declared
    # solver whose problem moves.
    samples_at_opening = False
    # Whether a read of an answer of the way samples it at the run's time (`Ways.shared_value`).
    sample_on_read = False
    probe_until = inf  # a held value or outgoing line supports the full just-after probe

    # The state of an instance, which each class of a method declares (`state`), as names apart. A
    # checkpoint saves the arguments of its constructor (`arguments`) and the value of each path of
    # `saved` (a dotted path reaches into a member); at load the constructor makes the instance from
    # them, each path takes its value again, and `restored` makes what derives from those values.
    # Every other attribute that an instance holds is in `derived`: its constructor, the run or
    # `restored` makes it again.
    saved = 'donor certified adjustments resting resting_rates arrival'
    derived = 'run clock_rates arrival_rates arrival_amounts'

    @classmethod
    def state(cls):
        """(the paths that a checkpoint saves of an instance of the class, the attributes that are made
        again): what the classes of the method declare, from `Way` on."""
        classes = [each for each in reversed(cls.__mro__) if issubclass(each, Way)]
        saved = tuple(dict.fromkeys(path for each in classes for path in vars(each).get('saved', '').split()))
        derived = frozenset(name for each in classes for name in vars(each).get('derived', '').split())
        return saved, derived

    @property
    def arguments(self):
        """The arguments of the constructor that make the instance again at its present state (`saved`):
        its sets, their keys, the time from which it runs and the value of each of its stores."""
        return self.sets, self.keys, self.t0, dict(zip(self.stores, self.y.tolist(), strict=True))

    @property
    def arrival(self):
        """The rates of the incoming step that a checkpoint at the run's time keeps (`arrival_rates`):
        while a step that starts before then is pending, those of the connections of the stocks at
        rest on a bound. (time, {connection: rate}), or None."""
        kept = self.arrival_rates
        if self.resting is not None and self.pending is not None:
            end = self.run.now
            if self.holds_incoming(end):
                left = self.incoming_rates(nextafter(end, -inf))
                kept = end, {name: left(name) for name in self.resting.incident}
        return kept

    @arrival.setter
    def arrival(self, kept):
        self.arrival_rates = kept

    def restored(self):  # noqa: B027 (most methods derive nothing from their saved state)
        """At load, after each saved path has its value again (`saved`): make what derives from them."""

    # State that only some methods hold, at its value for the others.
    pending = None  # the next step or segment, made and not yet committed, of a way that moves
    solver = None  # the live integrator of a way that steps it one step at a time (the sparse one)
    trial = None  # the state at which a declared solver tries its step (`MovingDeclared`)
    region = None  # the branches that the present segment runs on (`region.Region`)
    faces = None  # the faces of its stocks (`stocks.StockFaces`)
    declared = None  # the declared solver of the set (`plan.Solver`)
    held_rates = frozenset()  # the rates of a way that moves that hold through the present segment
    cap_turns = ()  # the times at which a request meets a hard limit (`capacity_turns`)
    following = MappingProxyType({})  # the ways whose stores a sparse group reads, by store
    # The ledger, as it is (packages D2 and D2c replace it): the single donor of a pipe, the certified
    # prefixes, the corrections, the rates and amounts of the arrival that a checkpoint kept, and the
    # stocks at rest on a bound.
    donor = None
    certified = None
    adjustments = None
    arrival_rates = None
    arrival_amounts = None
    resting_rates = None
    resting = None
    recorded_through = None  # end of the history given to the recorder (None: none yet)

    def breaks(self, start, end):
        """The times strictly between start and end at which the form of the next segment changes (the
        ends of its solver's steps); none for a way whose values hold or follow one form."""
        return []

    def commit_through(self, t):  # noqa: B027 (a way that holds its values books nothing)
        """Book the transfers of the pending step through t, once: the booked position moves only
        forward."""

    def record_through(self, t, recorder=None):  # noqa: B027 (nor records anything)
        """Give the recorder the history of the pending step through t, never past the booked position
        and never twice; into `recorder` (a projection, `Recorder.projection`), the live position stays."""

    def advance(self, t):
        """Book through t, then record through t: the positions move together."""
        self.commit_through(t)
        self.record_through(t)

    def reached(self, t):
        """Whether the recorder holds this way's history through t."""
        return self.recorded_through is not None and self.recorded_through >= t

    def holds_incoming(self, end):
        """Whether a pending step starts before `end`: its incoming rates there are not yet settled."""
        return False

    def prepare_clock_rates(self, *, observe):
        """Bind the scope once per installation, including reconstructed checkpoint ways."""
        self.clock_rates = clock_rates(self.run, self.flows, self.stores, observe=observe)

    def transferred(self, name, t):
        """Cumulative physical amount on an accepted prefix, including precision-certified legs."""
        value = self.raw_transferred(name, t)
        if self.resting is not None:
            value += self.resting.amount(self, name, t)
        return value

    def raw_transferred(self, name, t):
        certified = self.certified
        if certified is not None:
            entry = certified.get(name)
            if entry is not None and t == entry[0] and t <= self.run.now:
                return entry[1]
        value = self._transferred(name, t)
        donor = self.donor
        if donor is not None and name == donor[0]:
            # When almost all of a single pipe's source has left, its remaining stock
            # is better conditioned than subtracting an integral nearly as large as its start.
            level = self.accepted_level(donor[1], t)
            if 0 <= level < donor[2] / 2:
                value = rational(donor[2]) - rational(level)
        if self.resting_rates is not None and (offset := self.resting_rates.offsets.get(name)) is not None:
            since, adjustment = offset
            if since != t:
                value += adjustment * held_elapsed(since, t)
        changes = self.adjustments
        return value + changes.get(name, 0) if changes else value

    def held_value(self, name, t):
        """A value at t on the branches of the present segment (`integrate.branch_expression`), as
        this way applied it there (`region`, None for a way that holds none: inside a segment only a
        located switch changes a branch). A check over the segment's accepted window reads what the
        segment ran on, never a comparison decided again at each time: near a located switch the raw
        comparison can flip inside its band before the switch."""
        region = self.region
        return self.run.value(name, t) if region is None else self.run.in_region(name, t, region)

    def resting_value(self, name, t):
        if self.resting_rates is not None:
            side = self.resting_rates.sides.get(self.place[name])
            if side is not None:
                return float(self.y[self.place[name]])
        if self.resting is not None and name in self.resting.rows:
            bound = self.resting.rows[name][0]
            return bound
        return None

    def set_resting(self, levels, t):
        if not levels and self.resting is None:
            return
        if self.resting is None:
            self.resting = RestingAmounts()
        self.resting.update(self, levels, t)
        if not self.resting.rows:
            self.resting = None

    def balance_rates(self, changed, rates, t):
        if changed:
            if self.resting_rates is None:
                self.resting_rates = RestingRates()
            self.resting_rates.update(self, changed, rates, t)

    def single_donor(self, values):
        if len(self.leg_rows) == 1 and not self.amounts.clocks:
            name = next(iter(self.leg_rows))
            leg = self.run.plan.connections[name]
            if leg.source is not None and leg.source != leg.sink and values[leg.source] > 0:
                self.donor = name, leg.source, float(values[leg.source])

    def correct(self, name, amount):
        if self.resting is not None:
            self.resting.invalidate()
        if self.adjustments is None:
            self.adjustments = {}
        self.adjustments[name] = self.adjustments.get(name, 0) + amount
        if self.certified is not None and name in self.certified:
            t, total = self.certified[name]
            self.certified[name] = t, total + amount

    def accept_amounts(self, start, end, amounts):
        self.amounts.accept(start, end, amounts)
        if self.resting is not None:
            self.resting.invalidate()

    def certify(self, name, start, end, amount):
        """Retain a higher-precision prefix at the time accepted for both ends of this leg."""
        base = self.transferred(name, start)
        if self.certified is None:
            self.certified = {}
        self.certified[name] = end, base + amount
        if self.resting is not None:
            self.resting.invalidate()

    def watch_leg(self, name, start, *, label=None):
        """Integrate the actual directed rate for a boundary-sensitive stock. Separate an exact
        rectangle or clock primitive from a measured contribution to its physical allowance."""
        run, plan = self.run, self.run.plan
        rate = f'{name}.actual_rate'
        if isinstance(self.amounts, HeldAmounts) or rate in self.held_rates:
            speed = rational(run.value(rate, start))
            if (
                self.resting_rates is not None
                and (offset := self.resting_rates.offsets.get(name)) is not None
            ):
                speed += offset[1]
            return lambda a, b: (held_elapsed(a, b) * speed, 0)
        row = self.leg_rows[name]
        leg = self.amounts.clocks.get(row)
        flow = plan.flows.get(name)
        if leg is None and flow is not None and flow.kind == 'directed' and name not in plan.solved_flows:
            ends = (flow.source, 'outflow'), (flow.sink, 'inflow')
            local = not any(key in plan.ends and plan.settled(plan.ends[key]) for key in ends)
            settings = [nodes.ref(n) for n in (flow.request, flow.capacity) if n]
            if local and not run.triggers.moving_reads(*settings):
                speed = rational(run.value(rate, start))
                leg = ClockLeg.of((0, speed), start, flow, self.place, plan)
        if leg is not None:
            mode = leg.selection(*self._clock_bounds())
            if mode == leg.REQUEST:
                return lambda a, b: (leg.integral(a, b), 0)
            if mode == leg.STOPPED:
                return lambda a, b: (0, 0)

        def measured(a, b):
            if b == a:
                return 0, 0
            return 0, certified_amount(
                lambda t: abs(run.value(rate, t)),
                a,
                b,
                label or f'{name}: cannot certify the frozen transfer',
            )

        return measured

    def separate_contacts(self, t, through):
        """Located bounds and thresholds outside their physical comparison bands at t."""
        for at, name, kind in self.timing_events(through):
            if at != t and self.run.clock.within(at, t) and kind in ('lower bound', 'upper bound'):
                target = self.run.bounds[name][kind == 'upper bound']
                actual = self.incoming_level(name, t)
                if abs(actual - target) > self.run.comparison_band(name, actual, target):
                    yield at
        for located, pair in self.crossed_operands(t, through):
            if located != t and not self.run.triggers.anchor(None, *pair, t, located):
                yield located

    def contacts_at(self, t, through):
        for event in self.timing_events(through):
            if self.run.clock.within(event[0], t):
                yield event

    def crossed_operands(self, t, through):
        """Operands of physical switches located in the moment's closed time window."""
        return (
            (at, pair)
            for at, pair in self.detected_switches()
            if at <= through and self.run.clock.within(at, t)
        )

    def detected_switches(self):
        return ()

    def incoming_level(self, name, t):
        """The incoming trajectory, including its continuation to a coalesced moment."""
        return self.level_at(name, t)

    def accepted_level(self, name, t):
        opening = self.run.opening_levels if t == self.run.now else {}
        return opening[name] if name in opening else self.incoming_level(name, t)

    def incoming_rates(self, t):
        """The physical directed rates on the already installed trajectory."""
        return lambda name: self.run.value(f'{name}.actual_rate', t)

    def arrive(self, t, through):
        """Close the incoming segment after the stages and give the names the re-share needs."""
        if self.peek() <= t or any(self.contacts_at(t, through)):
            changed, met = self.snap(t, through)
            yield from changed
            yield from met
        yield from self.cut(t) or ()

    def finish(self, t):  # noqa: B027 (a way with nothing to settle or record at the horizon)
        """At the horizon, where the run stands (`Ways.finish`): settle what the state there gives
        and record it, as a run that goes on would from there."""

    def switched_at(self, t):
        """The flows whose switches this segment reached at t."""
        return ()

    def publish(self, t, incoming=False, flows=None):
        """Publish the segment's numeric answers and the totals of the endpoints it serves."""
        whole = flows is None
        if whole:
            flows = self.flows
        answers = self.answers_at(t, incoming, flows)
        run = self.run
        run.published.update(answers)
        ends = {}
        for flow in flows:
            for connection in run.plan.flows[flow].connections:
                amount = run.published.get(f'{connection.name}.actual_rate', 0.0)
                for store, side in ((connection.source, 'outflow'), (connection.sink, 'inflow')):
                    if store is not None:
                        ends[store, side] = ends.get((store, side), 0.0) + amount
        for (store, side), installed in ends.items():
            # The installed connections still carry the round's opening answer after a stage
            # changes membership. A partial refresh of fixed rows needs their unchanged neighbours.
            total = (
                installed
                if whole
                else sum(run.published.get(f'{c}.actual_rate', 0.0) for c in run.plan.incident(store, side))
            )
            run.published[f'{store}.{side}.actual_rate'] = total
        if self.sample_on_read:
            run.ways.sampled[self.key] = t


class MovingTransfers(Way):
    """The interface of a method whose rates move between moments (the component's, the sparse
    integrator's and a declared solver's whose problem moves): its stores move on curves (`motion`),
    and a directed connection's accepted prefix reads the dense output of its next step or segment
    (`pending`). Each such method does the operations below that are abstract."""

    moves = True
    _selected_guard = None  # the guard of the arms that the solver last selected (`guard_for`)
    # The state of its step, which the integration loop starts each solver from (`continuous/loop.py`;
    # docs/design/decisions.md, change 39), one for each method that moves: the time `t` at which its
    # stores stand (their levels are in the arguments of the constructor), the first step of its next
    # solver (`last_step`, `loop.accept_step`), its evaluations of the rates, the count of the stall
    # rule (`brief`, `brief_from`) and the held comparisons of its segment.
    saved = 't last_step evaluations brief brief_from held_comparisons'
    derived = 'pending recorded_through _selected_guard _authored_guard'

    @abstractmethod
    def drift(self):
        """The rate of each store at the present state, which a read an instant after a moment follows
        before the next step or segment is made."""

    @abstractmethod
    def motion(self, weights, start, end):
        """How the sum of the stores of `weights` ({store: weight}) moves from start to end inside the
        next step or segment (`continuous/dense.py`)."""

    @abstractmethod
    def _clock_bounds(self):
        """Two tests of the store of index k (`place`): whether it is held on its lower bound, and
        whether on its upper bound."""

    @abstractmethod
    def _pending_amount(self, row, t):
        """The amount that the connection of `row` carries on the pending step through t, which the
        prefix of the ledger reads (`_transferred`)."""

    # The hooks of `Way` that only a method that moves fills (a way whose values hold has their
    # defaults there): each moving method does them.

    @abstractmethod
    def breaks(self, start, end):
        """The ends of the steps of its solver strictly between start and end (`Way.breaks`)."""

    @abstractmethod
    def commit_through(self, t):
        """Book the transfers of the pending step through t (`Way.commit_through`)."""

    @abstractmethod
    def record_through(self, t, recorder=None):
        """Give the recorder the history of the pending step through t (`Way.record_through`)."""

    @abstractmethod
    def detected_switches(self):
        """The switches located on the pending step: (time, operands) (`Way.crossed_operands`)."""

    @abstractmethod
    def incoming_level(self, name, t):
        """The level of a store on the incoming step or segment, also past its end up to a moment
        that it joins (`Way.incoming_level`)."""

    @cached_property
    def _authored_guard(self):
        if not self.clock_rates:
            return None
        guard = rate_guard.RateGuard(self.run, self.clock_rates, self.place, rate_node)
        return guard if guard.rates else None

    def guard_for(self, signs):
        """Check the smooth arm that the solver uses, and the requested rate where a switch can turn
        inside a step (`RateGuard.check`)."""
        guard = self._authored_guard
        if guard is None or not signs:
            return guard
        previous = self._selected_guard
        if previous is not None and previous[0] == signs:
            return previous[1]
        from ..continuous.integrate import branch_expression

        guards = {}

        def on_branches(choices):
            """The guard of the rates with these switches on their sides, or the requested one."""
            key = frozenset(choices.items())
            if key not in guards:
                changed = False

                def selected(run, name):
                    nonlocal changed
                    node = rate_node(run, name)
                    chosen = branch_expression(node, choices) if node is not None else None
                    changed |= chosen is not node
                    return chosen

                active = rate_guard.RateGuard(self.run, self.clock_rates, self.place, selected)
                guards[key] = active if changed else guard
            return guards[key]

        selected = on_branches(signs)
        if selected is not guard:
            selected.authored, selected.switches, selected.holding = guard, dict(signs), on_branches
        # A contact can select another arm without replacing this way.
        self._selected_guard = dict(signs), selected
        return selected

    def mark_rates(self, solution, start, end):
        if self.clock_rates and end > start:
            rate_guard.mark(self.run.recorder, solution, start, end)

    @staticmethod
    def held_settings(plan, names):
        """Captured settings are fixed for the whole installation, including a capped pipe."""
        return all(plan.values[name].kind == 'capture' for name in names)

    def capacity_turns(self, relations=()):
        """The times when an affine-clock request meets an individual hard limit.
        Even a continuous allocation can have a kink. Ending Radau's smooth step
        there prevents its later, clipped samples from changing the incoming curve."""
        plan = self.run.plan
        limits = list(relations)
        for name in self.leg_rows:
            flow = plan.flows.get(name)
            if flow is None or flow.kind != 'directed':
                continue
            if flow.capacity is not None:
                limits.append((flow.request, nodes.ref(flow.capacity)))
            for key in ((flow.source, 'outflow'), (flow.sink, 'inflow')):
                end = plan.ends.get(key)
                if end and end.capacity is not None and len(plan.incident(*key)) == 1:
                    limits.append((flow.request, nodes.ref(end.capacity)))

        def affine(node, expansion):
            if isinstance(node, nodes.Ref) and node.name in self.run.env and not expansion.time:
                value = plan.values[node.name]
                if value.kind == 'capture':
                    return rational(self.run.env[node.name]), 0
            if expansion.leaves or expansion.stepped:
                return None
            integral = clock_primitive(node, plan, expansion)
            if integral is not None and len(integral) <= 3:
                return integral[1], 2 * integral[2] if len(integral) == 3 else 0
            return None

        roots = set()
        for request, capacity in limits:
            req = nodes.ref(request)
            left, right = plan.expansion(req), plan.expansion(capacity)
            if not (left.time or right.time):
                continue
            a, b = affine(req, left), affine(capacity, right)
            if a is not None and b is not None and a[1] != b[1]:
                roots.add(float((a[0] - b[0]) / (b[1] - a[1])))
        return sorted(roots)

    def smooth_until(self, start, end):
        if self.cap_turns:
            after = bisect_right(self.cap_turns, start)
            if after < len(self.cap_turns):
                return min(end, self.cap_turns[after])
        return end

    def _pending_end(self):
        return self.pending.end

    def _pending_start(self):
        return self.pending.start

    def holds_incoming(self, end):
        return self.pending is not None and self._pending_start() < end

    @property
    def probe_until(self):
        """A just-after read can follow a prepared trajectory only through its endpoint."""
        return self._pending_end() if self.pending is not None else inf

    def _transferred(self, name, t):
        row = self.leg_rows[name]
        if t == self.amounts.through:
            return self.amounts.amount(row)
        arrival = self.arrival_amounts
        if arrival is not None and t == arrival.through:
            return arrival.amount(row)
        if self.pending is None or not self.amounts.through < t <= min(
            self.run.clock.apart(self._pending_end()), self.run.now
        ):
            raise ValueError('transfer requested outside the accepted interval')
        leg = self.amounts.clocks.get(row)
        mode = leg.selection(*self._clock_bounds()) if leg is not None else None
        return self.amounts.prefix(row, t, mode, lambda: self._pending_amount(row, t))
