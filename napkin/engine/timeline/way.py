"""The interface of a method (`Way`), and what an installed set publishes and reports when the
timeline reaches a moment."""

from abc import ABC, abstractmethod
from bisect import bisect_right
from contextlib import nullcontext
from functools import cached_property
from math import inf, isfinite, nan
from types import MappingProxyType

import numpy as np

from ...core import expr as nodes
from ...core.errors import ExpressionError
from ...core.units import rational
from .. import failures
from ..allocation import StockFaces
from ..continuous import dense, integrate, loop, rate_guard
from ..continuous.scipy_adapter import step_solution
from ..continuous.transfers import ClockLeg, HeldAmounts, certified_amount, clock_primitive, held_elapsed
from ..failures import UNREAD, InternalFault, SimulationError, budget_spent
from ..surfaces import case, motion, on_switch
from .plan import FORMULA, flow_sides
from .rate_scope import clock_rates, rate_node
from .reads import Held


def flow_endpoints(plan, flow):
    """Declared endpoints met by a flow, in flow order. A setting can change during a run."""
    for key in flow_sides(flow):
        end = plan.ends.get(key)
        if end is not None:
            yield key, end


def switch_texts(pair):
    """The texts of the two sides of a switch: its name in the plain data of a step or a segment that a
    moment keeps (`Sparse.kept`, `MovingDeclared.kept`), and in an entry 'side' of the trace
    (`MovingTransfers.note_rates`)."""
    return nodes.text(pair[0]), nodes.text(pair[1])


def rate_switches(plan, names, held):
    """Of the settings `names` of a way that moves (the engine names of its requests and capacities),
    those that a reader evaluates (a formula, `record.Reader`) and that read a switch or a keyed read
    of `held`, whose entries the way holds through a segment: each with the switches of its formula and
    of the formulas, the reductions and the entries of the keyed reads that it reads
    (`integrate.branch_keys`), and those keyed reads, in their order (`MovingTransfers.note_rates`). It
    reads the plan and no value."""
    found = []
    for name in dict.fromkeys(names):
        value = plan.values.get(name)
        if value is None or value.kind != FORMULA or value.node is None:
            continue
        expanded = plan.expansion_of([name])
        pairs = {}
        for other in (name, *sorted(expanded.formulas)):
            node = getattr(plan.values.get(other), 'node', None)
            if node is not None:
                pairs.update(dict.fromkeys(integrate.branch_keys(node)))
        keyed = tuple(sorted((expanded.leaves | expanded.stepped) & held))
        if pairs or keyed:
            found.append((name, tuple(pairs), keyed))
    return tuple(found)


class Way(ABC):
    """The interface of a method: an instance runs one or more connected sets of a run between its
    moments (`ways.py`), supplies its answers on its installed trajectory, and gives the contacts that
    it located. Every method makes an instance in the same way (`__init__`) and does the eleven
    operations below that are abstract. A method whose rates are a function of the time and of the
    state of its stores also gives them at any state, for a reader of the run (`rates`).

    A way that moves between moments has two positions, which only its own methods move: the end of
    the transfers that it booked (`commit_through`), and `recorded_through`, the end of the history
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

    def _stocks(self, values):
        """Initial stock levels and bounds in the method's store order."""
        run, stores = self.run, self.stores
        self.y = np.array([float(values[name]) for name in stores])
        self.lower = np.array([run.bounds[name][0] for name in stores])
        self.upper = np.array([run.bounds[name][1] for name in stores])
        self.faces = StockFaces.of(run, stores, self.lower, self.upper)

    @abstractmethod
    def begin(self):
        """Start at the time from which the instance runs: its first rates, lines or segment."""

    # The rates that the way reads on the sides of its switches and on the entries of its keyed reads
    # that it holds, with those switches and keyed reads (`rate_switches`): none for a way that holds its
    # values, which reads each switch with its band.
    rated = ()

    @abstractmethod
    def retire(self, key):
        """The set `key` leaves the instance at the run's time: nothing of it moves from now on."""

    @abstractmethod
    def make_next(self):
        """Make what the next event of the instance is read from (`peek`), where it is not made yet:
        a way that moves makes its next step or segment, and a way whose values hold prunes the queue
        of its lines. The run asks each instance at one place, between two moments
        (`Ways.make_next`); a way that follows others asks them first."""

    def decide(self, paid=False):
        """Where the way has no step, decide the start of its next segment: the one door of a decision
        (`Sparse.decide`), which the run opens at fixed places of a moment (`Ways.decide`) and where a
        way starts and makes its next step. Gives whether a way decided there. A read of a way decides
        nothing. A way whose values hold, and a declared solver, which answers at each state that it is
        asked, decide nothing here."""
        return False

    @abstractmethod
    def peek(self):
        """The time of the next event inside the instance (inf for none): a store that reaches or
        leaves a bound, the end of a segment or of a step of its solver. A read: it changes nothing
        (`make_next` made what it reads)."""

    @property
    def holds_peek(self):
        """Whether the time that `peek` gave holds until the instance steps or a moment cuts it (the
        queue of `Ways.peek`): a way whose values hold between moments changes its next event only by
        its own steps, and a way that moves holds its next step or segment once it has made it."""
        return not self.moves or self.pending is not None

    def stands(self, t):
        """Whether a moment at time t leaves the way as it is: the moment neither books, records nor
        cuts it (`Ways.accept_incoming`, `Ways.observe`), and the way keeps its step and the decision
        of its segment. None does here: every moment books, records and cuts every way of these
        methods. A moving declared solver keeps the rest of a segment that the moment leaves as it is
        (`MovingTransfers.outlasts`, `MovingDeclared.cut`), but the moment books and records it all the
        same, before its stages: its record solves its problem again, and a stage can write what the
        problem reads."""
        return False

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
        """The amount that the connection `name` carried from the instance's start to t (`transferred`)."""

    def rates(self, t, y):
        """The rate of each store of the instance (`stores`, per hour, in canonical units) at the time t
        and the state `y` of its stores, for a reader of the run outside a simulation (`engine/field.py`).
        The rates are those inside the bounds: no bound holds a store, and no branch that a segment
        chose holds, because a reader asks for the rates at independent states on each side of a
        switch. Each keyed read that moves holds the entry that it selects at t and `y`. A reader
        accepts the state, so the requests follow the rule of their sign at a state that a run accepts
        (`engine.requests`): a request below zero by more than its band stops the run (`bad_setting`),
        and the rates have no value there. The evaluations count for no budget of the run, and the
        instance stays as it was: a reader can ask at any time of a run.

        Only a method whose rates are a function of the time and of the state of its stores gives
        them (the component's and the sparse integrator's). The rates of the other methods hold
        between moments, or a declared solver gives them, and a reader does not ask for them here."""
        raise InternalFault(f'the method {self.method} gives no rates at a state')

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
    # Whether the answers of the way move between moments, so that the run samples them at each
    # moment (`Ways.sample`), before a stage writes, for each read of the moment (`Ways.shared_value`).
    sample_on_read = False
    probe_until = inf  # a held value or an outgoing line can be read at each time after a moment

    # The state of an instance, which each class of a method declares (`state`), as names apart. A
    # checkpoint saves the arguments of its constructor (`arguments`) and the value of each path of
    # `saved` (a dotted path reaches into a member); at load the constructor makes the instance from
    # them, each path takes its value again, and `restored` makes what derives from those values.
    # Every other attribute that an instance holds is in `derived`: its constructor, the run or
    # `restored` makes it again. Every way saves its course (`course`).
    saved = 'course'
    derived = 'run clock_rates arrival_amounts'
    # The course of each set of the instance, by the id of the set: a count that grows where what a
    # read of the set gives for a time at or after the time of the instance can change, or its next
    # event (`next_course`, `peek_of`). A change that reaches one set of an instance leaves the course
    # of each other set as it is. A prediction keeps the course of each set that it read, and holds
    # while each course holds (`triggers.py`). A checkpoint saves it, so a restored instance has the
    # courses of the instance that did not stop. None: no course grew yet, and each set is at 0.
    course = None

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

    def restored(self):  # noqa: B027 (most methods derive nothing from their saved state)
        """At load, after each saved path has its value again (`saved`): make what derives from them."""

    def next_course(self, keys=None):
        """What a read of the sets `keys` of the instance gives, or their next event, can change from
        here (`course`): a step or a segment made, committed or ended, a decision taken, a line started
        again, a set that leaves. With no `keys`, the change reaches each set of the instance: each
        change of an instance whose sets move together (one set, or the sets that integrate together),
        and the start of an instance. A method that holds the lines of sets apart (the family's and the
        lines') names the sets whose lines or rates a change reaches. A read, a restore, the rest of a
        step that a moment keeps and a trial that a way undoes change no course."""
        course = self.course
        if course is None:
            course = self.course = {}
        for key in self.keys if keys is None else keys:
            course[key] = course.get(key, 0) + 1

    def course_of(self, key):
        """The course of the set `key` of the instance (`course`): a read."""
        return 0 if self.course is None else self.course.get(key, 0)

    def peek_of(self, key):
        """The time of the next event of the instance that can change what a read of the set `key`
        gives, or inf: a read. Each event of an instance whose sets move together (`peek`); a method
        that holds the lines of sets apart gives the next event of the lines of the set."""
        return self.peek()

    # State that only some methods hold, at its value for the others.
    pending = None  # the next step or segment, made and not yet committed, of a way that moves
    solver = None  # the live integrator of a way that steps it one step at a time (the sparse one)
    trial = None  # the state at which a declared solver tries its step (`MovingDeclared`)
    region = None  # the branches that the present segment runs on (`region.Region`)
    faces = None  # the faces of its stocks (`allocation.StockFaces`)
    declared = None  # the declared solver of the set (`plan.Solver`)
    held_rates = frozenset()  # the rates of a way that moves that hold through the present segment
    cap_turns = ()  # the times at which a request on the clock meets a hard limit on it (`capacity_turns`)
    following = MappingProxyType({})  # the ways whose stores a sparse group reads, by store
    # The amounts of the legs at the arrival of a restored run (`saved.restore`), which `_transferred`
    # reads at that time.
    arrival_amounts = None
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

    def prepare_clock_rates(self, *, observe):
        """Bind the scope once per installation, including reconstructed checkpoint ways."""
        self.clock_rates = clock_rates(self.run, self.flows, self.stores, observe=observe)

    def transferred(self, name, t):
        """The amount that the connection `name` carried from the instance's start to t, on the accepted
        prefix (`_transferred`): for the record and the residues of the books, never a level."""
        return self._transferred(name, t)

    def accept_amounts(self, start, end, amounts):
        """Book the amounts that the legs carried over the accepted interval [start, end]."""
        self.amounts.accept(start, end, amounts)

    def watch_leg(self, name, start, *, label=None):
        """Integrate the actual directed rate for a boundary-sensitive stock. Separate an exact
        rectangle or clock primitive from a measured contribution to its physical allowance."""
        run, plan = self.run, self.run.plan
        rate = f'{name}.actual_rate'
        if isinstance(self.amounts, HeldAmounts) or rate in self.held_rates:
            speed = rational(run.value(rate, start))
            return lambda a, b: (held_elapsed(a, b) * speed, 0)
        row = self.leg_rows[name]
        leg = self.amounts.clocks.get(row)
        flow = plan.flows.get(name)
        if leg is None and flow is not None and flow.kind == 'directed' and name not in plan.solved_flows:
            local = not any(plan.settled(end) for _, end in flow_endpoints(plan, flow))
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

    def kink_at(self, t):
        """Whether the pending step of the way ends at time t where its sharing changes which limit binds:
        a time at which a request on the clock meets a hard limit on the clock (`cap_turns`), or, on the
        integration loop, a kink that its step found (`Sparse.kink_at`)."""
        return t in self.cap_turns

    def crossed_operands(self, t, through):
        """Operands of physical switches located in the moment's closed time window."""
        return (
            (at, pair)
            for at, pair in self.detected_switches()
            if at <= through and self.run.clock.within(at, t)
        )

    def detected_switches(self):
        return ()

    def held_sides(self, t):
        """The switches that the step of the way through t holds on a side within their bands
        (`Run.hold_sides`): (the texts of the switch, the gap of its comparison at t, the side, the
        direction in which the gap moves there). A method whose rates hold between moments reads no
        switch whose gap moves, so it holds none."""
        return ()

    def approaches(self, t):
        """The stores that the step of the way through t moves toward one of their bounds inside the band
        of that bound, off it, at a rate above its band, free (`Run.hold_approaches`,
        `StockFaces.approaching`): (the store, its level at t, 1 toward its upper bound or -1 toward its
        lower). A way that decides its stores at t leaves such a store free where its net rate goes on
        moving it toward that bound (`surfaces.held_flags`, `Run.approaching`). A way that has no stores
        holds none."""
        return ()

    def incoming_level(self, name, t):
        """The incoming trajectory, including its continuation to a coalesced moment."""
        return self.level_at(name, t)

    def incoming_rates(self, t):
        """The rates of the legs on the incoming trajectory at t, as a function of the name of a leg: the
        actual rates that the run gives (`Run.value`). A method with a state of its step reads them
        there, and starts no step (`Sparse.incoming_rates`)."""
        run = self.run
        return lambda leg: run.value(f'{leg}.actual_rate', t)

    def accepted_level(self, name, t):
        """The level of the stock `name` that the run accepted at the time t: the one that the arrival
        of the moment kept (`Run.opening_level`), else the one of the incoming trajectory."""
        kept = self.run.opening_level(name, t)
        return self.incoming_level(name, t) if kept is None else kept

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

    def publish(self, t, incoming=False, flows=None, held=False):
        """Publish the segment's numeric answers and the totals of the endpoints it serves, through
        the door of the run (`Run.share`). Where the answers are `held` (`Ways.sample`: those that a
        read of the moment gives), a failure of their evaluation is published as the value of each of
        them (`reads.Held`), and a read of one raises it: an answer that no read takes fails nothing."""
        whole = flows is None
        if whole:
            flows = self.flows
        try:
            answers = self.answers_at(t, incoming, flows)
        except (SimulationError, ExpressionError, ArithmeticError) as problem:
            if not held:
                raise
            answers = dict.fromkeys(self.answer_names(), Held(problem))
        run = self.run
        run.share(answers)
        ends = {}
        for flow in flows:
            for connection in run.plan.flows[flow].connections:
                amount = run.published.get(f'{connection.name}.actual_rate', 0.0)
                for store, side in ((connection.source, 'outflow'), (connection.sink, 'inflow')):
                    if store is not None:
                        ends[store, side] = _added(ends.get((store, side), 0.0), amount)
        for (store, side), installed in ends.items():
            # The installed connections still carry the round's opening answer after a stage
            # changes membership. A partial refresh of fixed rows needs their unchanged neighbours.
            if whole:
                total = installed
            else:
                total = 0
                for c in run.plan.incident(store, side):
                    total = _added(total, run.published.get(f'{c}.actual_rate', 0.0))
            run.share({f'{store}.{side}.actual_rate': total})

    def answer_names(self):
        """The names of the answers that a publication of the set gives (`answers_at`), for a way whose
        answers a read of the moment gives (`sample_on_read`)."""
        raise NotImplementedError(f'{type(self).__name__} publishes no answers that a read samples')


def _added(total, amount):
    """`total` plus `amount`, where either may be a failure that a publication holds (`reads.Held`):
    the sum is then that failure."""
    if type(total) is Held:
        return total
    if type(amount) is Held:
        return amount
    return total + amount


class MovingTransfers(Way):
    """The interface of a method whose rates move between moments (the component's, the sparse
    integrator's and a declared solver's whose problem moves): its stores move on curves (`motion`),
    and a directed connection's accepted prefix reads the dense output of its next step or segment
    (`pending`). Each such method does the operations below that are abstract. What the methods share
    has one definition here (the comparisons that a bound holds, the rows that the step cap compares,
    the releases of a step, the words of a stop, the switches located on a step, the tests of a held
    store, the amount of a leg, the level on the incoming step, whether a moment leaves the next step
    or segment as it is, and the plain data of a step or a segment that a moment keeps): a method gives
    its own part of one at a hook (`_held_flags`, `_operand_moves`, `_side`, `_event_store`,
    `_event_words`, `_stopped_way`, `_located`, `_pending_amounts`, `_incoming_state`,
    `_pending_end`)."""

    moves = True
    _selected_guard = None  # the guard of the arms that the solver last selected (`guard_for`)
    # What a read of the field of the way raises where the state cannot read it (`held_sides`): a
    # formula with no value there. The answer of a declared solver raises its own failure there.
    _unread = UNREAD
    # The state of its step, which the integration loop starts each solver from (`continuous/loop.py`;
    # docs/design/decisions.md, change 39), one for each method that moves: the time `t` at which its
    # stores stand (their levels are in the arguments of the constructor), the first step of its next
    # solver (`last_step`, `loop.accept_step`), its evaluations of the rates, the count of the stall
    # rule (`brief`, `brief_from`) and the held comparisons of its segment.
    saved = 't last_step evaluations brief brief_from held_comparisons'
    derived = (
        'pending recorded_through _selected_guard _authored_guard '
        '_dense_read _amount_read _moving_allocations'
    )
    _dense_read = None  # (the dense output, the time, the state there) of the last read (`_dense`)
    _amount_read = None  # (the dense output, the start, the end, the amounts) of the last read (`_amounts`)

    def _spend(self, count, each=False):
        """Count `count` evaluations of the rates against the budget of the run
        (`Numerics.max_evaluations`): a count past the budget stops the run (`failures.budget_spent`).
        With `each`, the evaluations were made one after the other before they are paid, and the
        count stops at the first one past the budget, as it would have when they were made."""
        total = self.evaluations + count
        limit = self.plan.numerics.max_evaluations
        if total > limit:
            self.evaluations = limit + 1 if each else total
            raise budget_spent()
        self.evaluations = total

    def _start_steps(self, t):
        """Start the solver counters and use the same unit-based absolute floor on restore."""
        self.t = float(t)
        self.evaluations = self.brief = 0
        self.last_step = self.pending = self.brief_from = self.held_comparisons = None
        self.atol = np.array([self.run.amount_tolerance(name) for name in self.stores])

    def _followed_until(self, until):
        """Prepare each producer once, in rate order, before reading any endpoint."""
        if not self.following:
            return until
        producers = dict.fromkeys(self.following.values())
        for way in producers:
            way.make_next()
        return min(until, *(way.peek() for way in producers))

    def _integrator(self, field, t, y, until, atol, *, test=True, timeless=False):
        """Start a segment with one set of tolerances for the solver and the step cap.
        A look ahead from a kept step has already checked the opening state."""
        numerics = self.plan.numerics
        self._request_state().below = False
        solver = loop.solver(
            field,
            t,
            y,
            until,
            step=self.last_step,
            rtol=numerics.rtol,
            atol=atol,
            sparsity=self.pattern(t, y),
        )
        if test:
            self._test_requests(t, y)
        cap = loop.Cap(
            self.run.cap,
            self._read_field,
            numerics.rtol,
            atol,
            numerics.crossing,
            rows=self._compared,
            timeless=timeless,
        )
        return solver, cap

    def _advance_step(self, solver, watches, *, first, cap, capture=None):
        """The solver can stand ahead of the run. All attempts share its trial clock,
        branch guard, settings watch and counters. A cut starts a new segment that
        validates its own opening in place of the discarded solver endpoint."""
        self._request_state().below = False
        with self.run.trial(float(solver.t)):
            return loop.accept_step(
                solver,
                watches,
                guard=self.guard_for(self.region.signs),
                counter=self,
                crossing=self.plan.numerics.crossing,
                failed=self._failed,
                first=first,
                cap=cap,
                capture=capture,
                breaches=self._breaches,
                accepted=self._test_requests,
            )

    def _cap_field(self, field, first):
        """Keep the first reusable read of one step. Checked runs repeat the actual evaluation.
        Each method accounts for a read and restores its own side effects in `_again`."""
        kept = None

        def read(t, y):
            nonlocal kept
            if kept is None:
                change, kept = first(t, y)
            elif failures.FAST_PATHS_CHECKED:
                change = field(t, y)
                self._same_read(kept, change, t)
            else:
                change = self._again(kept, t)
            return change

        return read

    @abstractmethod
    def drift(self):
        """The rate of each store at the present state, which a read after a moment (`Clock.apart`)
        follows before the next step or segment is made."""

    @abstractmethod
    def motion(self, weights):
        """How the sum of the stores of `weights` ({store: weight}) moves inside the next step or
        segment: the function (start, end) -> its `Motion` over a piece (`continuous/dense.py`). A
        search asks it one time (`Triggers._forms`); the function makes the form of each dense output
        that a piece lies in one time (`_form_of`), and a piece runs the arithmetic of its form."""

    def _weighted(self, weights):
        """The rows of the stores of `weights` ({store: weight}) in the state, and their weights."""
        rows = np.array([self.place[name] for name in weights], dtype=np.int64)
        return rows, np.array(list(weights.values()), dtype=float)

    def _form_of(self, forms, output, rows, weights):
        """The motion of the weighted stores `rows` over a piece of one dense output, (start, end) ->
        `Motion`, made one time for a search: `forms` holds what the search made, by the output."""
        found = forms.get(id(output))
        if found is None or found[0] is not output:
            found = forms[id(output)] = (output, self._motion_of(output, rows, weights))
        return found[1]

    def _motion_of(self, output, rows, weights):
        """The motion of the weighted stores `rows` of one dense output: the cubic of a step of the
        solver, which the run reads as it is."""
        return dense.of_step(output, rows, weights)

    # ---- the hooks: what each method that moves gives of its own ---------------------------------

    @abstractmethod
    def pattern(self, t, y):
        """The Jacobian sparsity pattern of a segment opening at t with state y."""

    @abstractmethod
    def _read_field(self, solution):
        """The field read by the step cap on this dense solution."""

    @abstractmethod
    def _held_flags(self):
        """The stores that a bound holds: (a flag for each store that is held on its lower bound, a
        flag for each that is held on its upper bound), two arrays in the order of `place`."""

    @abstractmethod
    def _operand_moves(self, node):
        """Whether what the node of a side of a switch reads now moves between moments."""

    @abstractmethod
    def _side(self, t, y):
        """A function: the value of a side of a switch (a node) at time t and the trial state y (a
        state within the bounds of the stores)."""

    @abstractmethod
    def _event_store(self, row):
        """How an event of a step names the store of `row`, as the other events of the method do."""

    @abstractmethod
    def _event_words(self, owner, kind):
        """The words of an event of a step that is no change of a switch, for the message of a stop
        (`_failed`)."""

    def _stopped_way(self):
        """What the words of a stop add to say which method stopped: nothing for the sets of the
        network; a declared solver names itself."""
        return ''

    @abstractmethod
    def _located(self):
        """The events located on the pending step: (time, owner, kind) of each."""

    @abstractmethod
    def _pending_amounts(self, t):
        """What the legs carry on the pending step through t: an amount for each row, or the one
        amount of amounts that hold a single leg (`MovingAmounts.single`)."""

    @abstractmethod
    def _incoming_state(self, t):
        """The state on the incoming step or segment at t, also past its end up to a moment that it
        joins, or None where no step gives it (`incoming_level` then reads `level_at`)."""

    @abstractmethod
    def _state_through(self, t):
        """The state at time t that the step or the segment through t gives, as the way commits it
        there, or None where the way has neither and stands before t (`held_sides`)."""

    def _segment_signs(self):
        """The side of each switch that the step or the segment of the way holds (`held_sides`)."""
        return self.region.signs

    def held_switches(self):
        """The side of each switch that the step or the segment of the way holds on a side
        (`_segment_signs`), by the texts of its two sides (`switch_texts`): those that a read of the run
        reads in a rate of the way inside their bands (`Run.value`). A read: it keeps nothing."""
        return {switch_texts(pair): int(sign) for pair, sign in self._segment_signs().items() if sign}

    def _request_state(self):
        """The owner of the request layout and negative-trial flag, the way or its declared problem."""
        return self

    def _test_requests(self, t, y):
        """Recheck the authored requests at an accepted state after a negative trial."""
        state = self._request_state()
        if state.below:
            state.below = False
            self._validate_requests(t, y)

    @abstractmethod
    def _validate_requests(self, t, y):
        """Read the requests at an accepted state using the method's own evaluator."""

    @abstractmethod
    def _held_settings(self, t, y):
        """Raw request and limit columns at the held state, without changing the solver or charging evaluations."""

    def _trial_reads(self):
        """A context for reads at a trial state (`held_sides`), after which the way is as it was."""
        return nullcontext()

    @abstractmethod
    def _switch_field(self, t, y):
        """The rate of each store at time t and the state y, with the sides that the way installed: the
        field along which the gap of a switch moves (`surfaces.motion`)."""

    # ---- what the methods that move share ----------------------------------------------------------

    def _clock_bounds(self):
        """Two tests of the store of index k (`place`): whether it is held on its lower bound, and
        whether on its upper bound."""
        lower, upper = self._held_flags()
        return lower.__getitem__, upper.__getitem__

    def _held_comparisons(self, t, trial):
        """The switches of a store that a bound holds against that bound, where the store is in the band
        of the switch, from the trial state at time t: the segment ends where it leaves that band
        (`_releases`), as its store leaves the bound. A switch whose other side the state cannot read
        is none. Each is (the row of the store, the bound, the floor of the band); a sorted tuple holds
        them once each. A checkpoint saves the tuple as it is, so a restored segment finds its releases
        in the order of the segment that did not stop (`integrate.exits_of_held_comparisons`)."""
        watched, side, comparisons = set(), None, self.plan.units.comparisons
        lower, upper = self._held_flags()
        for pair in self.region.surfaces:
            for node, other in (pair, pair[::-1]):
                if (
                    not isinstance(node, nodes.Ref)
                    or node.name not in self.place
                    or self._operand_moves(other)
                ):
                    continue
                i = self.place[node.name]
                if not (lower[i] or upper[i]):
                    continue
                side = side or self._side(t, trial)
                try:
                    limit = side(other)
                except UNREAD:
                    continue
                if not isfinite(limit) or limit not in (self.lower[i], self.upper[i]):
                    continue
                gap, band = comparisons.gap_band(node, other, float(trial[i]), limit)
                if abs(gap) <= band:
                    watched.add((i, limit, comparisons.band_floor(node, other)))
        return tuple(sorted(watched)) or None

    def _releases(self, solution, start, end, y):
        """The held comparisons that the state leaves on the step: each releases its store."""
        if self.held_comparisons:
            for at, row in integrate.exits_of_held_comparisons(
                self.held_comparisons, self.faces.factor, solution, start, end
            ):
                yield at, self._event_store(row), 'release'

    def _breaches(self, solution, start, end, y):
        """A breach ends the step for an authored check, unless an earlier switch ends it first."""
        state = self._request_state()

        def sample(t):
            return state.layout.breach(self._held_settings(t, self._dense(solution, t)))

        yield from loop.first_breach(
            sample,
            start,
            end,
            self.run.cap,
            self.plan.numerics.crossing,
            turns=self.setting_turns,
            tested=not state.below and y is not None,
            covered=getattr(solution, 'cap_checked', False),
        )

    def _compared(self, field):
        """The rows of the state that the step cap compares at a read, from the field there
        (`loop.Cap`): each row that is no held store (a store that no bound holds; a leg, where the
        state has rows of legs after its stores), and each held store that the field moves off its
        bound (its net after the departure comparison is not zero). A held store that stays has a net
        of zero: the cap does not compare it."""
        lower, upper = self._held_flags()
        held = np.zeros(len(field), dtype=bool)
        held[: len(lower)] = lower | upper
        return ~held | (field != 0)

    def _failed(self, t, why, events=None):
        """What a stop of the loop at time t says (`loop.accept_step`): why, and with `events`, where
        the segment ends at its start (it makes no progress): each event there, by its kind."""
        found = f'{loop.stopped(t, why)}{self._stopped_way()}'
        if events is None:
            return found
        said = '; '.join(
            f'a {kind} of the switch ({nodes.text(owner[0])}, {nodes.text(owner[1])})'
            if isinstance(owner, tuple)
            else self._event_words(owner, kind)
            for _, owner, kind in events
        )
        return f'{found}: the segment ends at its start, at {said}'

    def _pending_amount(self, row, t):
        """The amount that the connection of `row` carries on the pending step through t, which the
        accepted prefix reads (`_transferred`)."""
        amounts = self._pending_amounts(t)
        return amounts if self.amounts.single is not None else amounts[row]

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

    def detected_switches(self):
        """The switches located on the pending step: (time, operands) (`Way.crossed_operands`)."""
        if self.pending is not None:
            yield from ((at, pair) for at, pair, kind in self._located() if kind == 'switch')

    def incoming_level(self, name, t):
        """The level of a store on the incoming step or segment, also past its end up to a moment
        that it joins (`Way.incoming_level`)."""
        state = self._incoming_state(t)
        return self.level_at(name, t) if state is None else float(state[self.place[name]])

    def _dense(self, solution, t):
        """The state that `solution`, the dense output of the pending step or segment, gives at the
        time t, as a read-only vector. The reads of a moment ask for one store, one rate or one leg
        each at one time (`level_at`, `incoming_level`, `rate_at`, `_pending_amount`), and each needs
        the whole vector: the last one is kept, by the output and the time. A read at another time,
        or of another step, evaluates again."""
        kept = self._dense_read
        if kept is None or kept[0] is not solution or kept[1] != t:
            state = np.array(solution(t), dtype=float)
            state.flags.writeable = False
            kept = self._dense_read = (solution, t, state)
        return kept[2]

    def _amounts(self, solution, start, end):
        """The amounts of the legs on the pending step or segment from start to end (`_transfer_amount`):
        the last ones are kept, by the dense output and the two ends, as the last state is (`_dense`),
        read-only. The reads of a moment ask for one leg each, with the same ends (`_pending_amounts`)."""
        kept = self._amount_read
        if kept is None or kept[0] is not solution or kept[1] != start or kept[2] != end:
            amounts = self._transfer_amount(solution, start, end)
            if isinstance(amounts, np.ndarray):
                amounts.flags.writeable = False
            kept = self._amount_read = (solution, start, end, amounts)
        return kept[3]

    @cached_property
    def _authored_guard(self):
        if not self.clock_rates:
            return None
        return rate_guard.RateGuard(self.run, self.clock_rates, self.place, rate_node)

    @property
    def setting_turns(self):
        """Clock extrema on the same branch and fixed inputs as the integration guard."""
        guard = self.guard_for(self.region.signs)
        return () if guard is None else guard.turns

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

    def _switch_signs(self, t, state, signs, clocks, located, choose, fields, cased):
        """The side of each switch that the segment holds, from the state `state` at time t, added to
        `signs` layer by layer: the inner switches first, whose sides the outer ones read
        (`integrate.switch_layers`). A fixed clock holds the side that it gives (`clocks`). Off its band,
        a switch takes the side where it is. A switch at which a rate steps (`jumps`) is a contact only on
        the switch: where its two sides are equal to their roundoff (`surfaces.on_switch`), or where the
        method `located` it. Elsewhere in its band it keeps the side that the steps through t held, where
        its gap at t is the one at their end and moves on in the direction in which it moved there
        (`_kept`); else it holds its band, as its comparison does there, to its first exit (the band
        rule, docs/language/numerics.md). A contact takes the sign that the method gives
        (`cased(pair, case, σ−, σ+)`) for its case (`_cases`), along the field of the layer that
        `fields()` gives. After each layer, the method installs the signs (`choose`). A switch that the
        state cannot read is one that the segment does not read. Gives `signs`."""

        # A local allocation takes the actual minimum on its band. Hold a
        # single arm only at a contact or where the preceding step carried
        # that arm here, just as for a comparison at which a rate steps.
        contacts_only = self.jumps
        if self.region.defined:
            contacts_only = contacts_only.union(
                pair
                for name in self.region.defined
                if (value := self.plan.values[name]).local_rate
                for pair in integrate.corners(value.node)
            )

        comparisons = self.plan.units.comparisons
        for layer in self.switch_layers:
            side = self._side(t, state)
            contacts, kept = [], {}
            for pair in layer:
                if pair in clocks:
                    continue
                try:
                    values = side(pair[0]), side(pair[1])
                    if not (isfinite(values[0]) and isfinite(values[1])):
                        continue
                    sign = integrate.comparison_side(pair, side, comparisons, values)
                except UNREAD:
                    continue
                if sign:
                    signs[pair] = sign
                elif pair in contacts_only and not (located(pair) or on_switch(pair, values, comparisons)):
                    held, direction = self.run.held_side(pair, t, comparisons.gap_band(*pair, *values)[0])
                    signs[pair] = held
                    if held:
                        kept[pair] = direction
                else:
                    contacts.append(pair)
            if kept:
                self._kept(t, state, signs, kept, choose)
            along, missed, unread = fields()
            for pair, found, minus, plus in self._cases(contacts, signs, choose, along, missed, unread):
                signs[pair] = cased(pair, found, minus, plus)
            choose(signs)
        return signs

    def note_rates(self, t, signs, rows):
        """The rates that the way reads on its sides (`rated`) read, in the segment from time t, the
        sides of their switches that it holds (`signs`) and the entries of their keyed reads that it
        holds (`rows`: {a keyed read: the engine name of its entry}): the trace notes each rate whose
        sides or entries change there (`Recorder.note_sides`), so that a reader gives the value that the
        step used (`record.Reader`). A switch that the segment does not read (no side) reads its band.
        Not at a horizon that is no other moment (`_traced`)."""
        if not self._traced():
            return
        for rate, pairs, keyed in self.rated:
            sides = tuple((switch_texts(pair), int(signs[pair])) for pair in pairs if pair in signs)
            entries = tuple((name, rows[name]) for name in keyed if rows.get(name) is not None)
            self.recorder.note_sides(t, rate, sides, entries)

    def _traced(self):
        """Whether a decision here gives the trace its entries (`rest`, `repel`, `side`, and `settle` of
        its sharing). Not at a horizon that is no other moment (`Run.bare`): the run ends there, so no
        segment starts there, and a run that goes on has no moment there and no decision in its trace
        there. The way decides there all the same (`Ways.decide`), for the conditions that the moment
        reads after the horizon, at the first time that the run tells apart from it (`drift`)."""
        run = self.run
        return not (run.bare and self.t == run.plan.horizon)

    def _kept(self, t, state, signs, kept, choose):
        """The switches of `kept` ({a switch: the direction in which its gap moved at the end of the steps
        through t}) on the sides that those steps held (`Run.held_side`), from the state at time t: each
        keeps its side where its gap moves on in that direction along the field with these sides
        (`surfaces.motion`); else its gap stops or turns at t, and it holds its band (0). The method
        installs the sides (`choose`) before it reads the field, and again where one is dropped."""
        choose(signs)
        comparisons, side = self.plan.units.comparisons, self._side
        rates = self._switch_field(t, state)
        dropped = False
        for pair, direction in kept.items():
            try:
                moves = motion(pair, side, t, state, rates, comparisons)
            except UNREAD:
                moves = 0
            if moves != direction:
                signs[pair], dropped = 0, True
        if dropped:
            choose(signs)

    def held_sides(self, t):
        """The switches at which a rate steps (`jumps`) that move in the segment (its `surfaces`) and the
        ranks of two moving keys (`Region.rank_members`) that the step or the segment through t holds on a
        side (`_segment_signs`) and that are within their bands at t, off their roots, on the state that it
        reaches there (`_state_through`), before anything at t changes it (`Run.hold_sides`): (the texts
        of the switch, the gap of its comparison at t, the side, the direction in which the gap moves
        there along the field of the step, `surfaces.motion`). A way that decides its switches at t keeps
        such a side where its gap moves on in that direction (`_switch_signs`, `surfaces.departing`). A
        way that has no state at t holds none, and a switch whose side has no value there (a square root
        at its root, `_unread`) none. The reads are those of a trial: they count for no budget of the
        run, and the way keeps nothing of them."""
        signs, region = self._segment_signs(), self.region
        surfaces = set(region.surfaces)
        pairs = [
            pair
            for pair, sign in signs.items()
            if sign and ((pair in self.jumps and pair in surfaces) or pair in region.rank_owners)
        ]
        if not pairs:
            return ()
        y = self._state_through(t)
        if y is None:
            return ()
        comparisons, held, rates = self.plan.units.comparisons, [], None
        with self._trial_reads():
            side = self._side(t, y)
            for pair in pairs:
                try:
                    values = side(pair[0]), side(pair[1])
                    if not (isfinite(values[0]) and isfinite(values[1])):
                        continue
                    if integrate.comparison_side(pair, None, comparisons, values):
                        continue
                    if rates is None:
                        rates = self._switch_field(t, y)
                    direction = motion(pair, self._side, t, y, rates, comparisons)
                except self._unread:
                    continue
                gap = comparisons.gap_band(*pair, *values)[0]
                held.append((switch_texts(pair), gap, signs[pair], direction))
        return held

    def approaches(self, t):
        """`Way.approaches` on the state that the step or the segment through t reaches there
        (`_state_through`), at the rates of its field there (`_switch_field`): the reads are those of a
        trial, which count for no budget of the run and leave the way as it was. A store held on a bound
        (`_held_flags`) is none."""
        if not self.stores:
            return ()
        y = self._state_through(t)
        if y is None:
            return ()
        count = len(self.stores)
        lower, upper = self._held_flags()
        free = ~(np.asarray(lower, dtype=bool) | np.asarray(upper, dtype=bool))
        levels = np.asarray(y[:count], dtype=float)
        low, high = self.faces.flags(levels)
        if not ((low | high) & free).any():
            return ()
        with self._trial_reads():
            rates = self._switch_field(t, y)
        going = self.faces.approaching(levels, rates[:count], free, t)
        found = np.flatnonzero(going).tolist()
        return [(self.stores[i], float(levels[i]), int(going[i])) for i in found]

    def _cases(self, contacts, signs, choose, along, missed, unread):
        """(pair, case, σ−, σ+) of each switch of `contacts` (`surfaces.case`): with σ− and σ+, its rates of
        change along the field with it on its lower side and on its upper side, the other contacts on the
        sides of their thresholds and the other switches on `signs`, each with the change of the switch
        over a short time along that field (`along(pairs)`: `surfaces.leaving` of each). A switch whose
        rates do not step (of `min`, `max`, `clip` or `abs`) gives one rate on its two sides at the
        switch, so both hold: its case is the side to which the field moves it, or its band where it moves
        to neither; these switches share one field, with every contact on the side of its threshold. A
        switch whose change the state cannot read there (`missed`, or an error of `unread` of the field)
        has no case: the segment reads its comparison at each state. A switch at which a rate steps whose
        change the state can read on one side only, as the other side has no value along the short time
        (a square root past its root), takes the side to which the motion goes: the side that it can read,
        where that side moves the state away from the switch into itself, as no motion goes on into a
        side that has no value; else it has no case. The steady switches come first, then the others in
        their order; a sign that the caller gives a contact between two of them changes no field, since
        each field puts every contact on the side of its threshold."""
        threshold = dict.fromkeys(contacts, 0)
        steady = [pair for pair in contacts if pair not in self.jumps]
        if steady:
            choose({**signs, **threshold})
            try:
                ways = along(steady)
            except unread:
                ways = {}
            for pair, (way, (sigma, _)) in ways.items():
                if pair not in missed:
                    yield pair, way, sigma, sigma
        for pair in contacts:
            if pair not in self.jumps:
                continue
            sides = []  # the change on each side, or None where the state cannot read it there
            for side in (-1, 1):
                choose({**signs, **threshold, pair: side})
                try:
                    found = along([pair])[pair]
                except unread:
                    found = None
                if pair in missed:
                    found = None
                    missed.discard(pair)
                sides.append(found)
            if None not in sides:
                (_, (minus, _)), (_, (plus, _)) = sides
                yield pair, case(*sides), minus, plus
            elif sides != [None, None]:
                side = 1 if sides[0] is None else -1  # the side that the state can read
                way, (sigma, _) = sides[(side + 1) // 2]
                if way == side:
                    yield pair, side, *((nan, sigma) if side > 0 else (sigma, nan))

    @abstractmethod
    def _transfer_amount(self, solution, start, end):
        """What the legs carry from start to end of `solution`, by row (`accept_amounts`)."""

    def _book(self, solution, start, end, marked=True):
        """The books of the legs take what `solution` carried from start to end: the clocks of the legs
        select their mode by the held stores (`_clock_bounds`), the amounts take what the legs carried
        (`_transfer_amount`), and, with `marked`, the rates on the clock mark the step (`mark_rates`)."""
        if self.amounts.clocks:
            self.amounts.select_clocks(*self._clock_bounds())
        self.accept_amounts(start, end, self._transfer_amount(solution, start, end))
        if marked:
            self.mark_rates(solution, start, end)

    def _record_pieces(self, pieces, through, recorder):
        """The recorder `recorder` (None: the live one) takes the pieces of each name (`pieces`: (name,
        its pieces) of each); the live one has then recorded through the time `through`."""
        live = recorder is None or recorder is self.recorder
        target = self.recorder if live else recorder
        for name, rows in pieces:
            target.add_pieces(name, rows)
        if live:
            self.recorded_through = through

    @abstractmethod
    def _present_state(self):
        """The state of the stores at the present time, as a read of a level takes it."""

    def _drifted(self, k, t):
        """The value at time t of the store of index k (`place`) before the next step or segment is
        made (at a moment): from its present value (`_present_state`), along its present rate (`drift`)."""
        return float(self._present_state()[k] + (t - self.t) * self.drift()[k])

    @staticmethod
    def _turn(at):
        """The kink of the answers at the time `at` at which a request on the clock meets a hard limit
        on the clock (`turn_in`, `loop.KINK`)."""
        return at, 'a request that meets a hard limit on the clock', loop.KINK

    def linear(self, store):
        """None: a store of a moving set is on a curve."""
        return None

    @staticmethod
    def held_settings(plan, names):
        """Captured settings are fixed for the whole installation, including a capped pipe."""
        return all(plan.values[name].kind == 'capture' for name in names)

    def capacity_turns(self, relations=()):
        """The times at which a request that is affine on the clock meets an individual hard limit that is
        affine on it (a capacity of the flow, of an endpoint that it alone meets, or a relation of
        `relations`), in closed form: the exact path of the kinks of the sharing (`turn_in`). There the
        allocation is continuous and has a kink, and a step of the loop ends there (`loop.KINK`), so
        that no piece of the record of a flow spans it."""
        plan = self.run.plan
        limits = list(relations)
        for name in self.leg_rows:
            flow = plan.flows.get(name)
            if flow is None or flow.kind != 'directed':
                continue
            if flow.capacity is not None:
                limits.append((flow.request, nodes.ref(flow.capacity)))
            for key, end in flow_endpoints(plan, flow):
                if end.capacity is not None and len(plan.incident(*key)) == 1:
                    limits.append((flow.request, nodes.ref(end.capacity)))

        def affine(node, expansion):
            if isinstance(node, nodes.Ref) and node.name in self.run.env and not expansion.time:
                value = plan.values[node.name]
                if value.kind == 'capture':
                    # An endpoint awaiting its first capacity assignment has no finite limit yet.
                    amount = self.run.env[node.name]
                    return None if amount == inf else (rational(amount), 0)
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

    @cached_property
    def _moving_allocations(self):
        """Direct rates and legs that this field reads through their allocation formulas."""
        allocated = {
            name
            for connected in self.sets
            for name in connected.formulas
            if (value := self.plan.values.get(name)) is not None
            and (value.local_rate or value.leg_allocation is not None)
        }
        return tuple(name for name in sorted(allocated) if self._operand_moves(self.plan.values[name].node))

    def turn_in(self, solution, start, end):
        """First hard limit of a flow or of a rate that this field reads.
        End the integration step at a bend so its samples and books describe one arm."""
        turn = None
        if self.cap_turns:
            after = bisect_right(self.cap_turns, start)
            if after < len(self.cap_turns) and self.cap_turns[after] <= end:
                turn = self.cap_turns[after]
        if self._moving_allocations:
            with self._trial_reads():
                bounds = self.recorder.rate_boundaries(
                    self.region,
                    self._moving_allocations,
                    lambda at: self._side(at, self._dense(solution, at)),
                    start,
                    turn if turn is not None else end,
                )
            if len(bounds) > 2:
                return bounds[1]
        return turn

    def _pending_end(self):
        return self.pending.end

    def outlasts(self, t):
        """Whether a moment at time t leaves the next step or segment of the way as it is: it goes on past
        the band of t (`Clock.reach`), and no contact of the way is due in that band. This is the one
        rule of the methods that move (`Sparse.cut`, `Sparse.stands`, `MovingDeclared.cut`). A moment
        that changes what the way reads builds its set again after its stages (`Moment._region`): a
        stage that writes what it reads, a flow that joins or leaves it, a collection that it reads
        whose members or fields change, a store of the set that the moment puts on a level, a set
        whose rates it reads that is built again. And a step of a way that it follows that ends in
        that band ends its segment there too, since the segment ends no later. So the rest of a step
        or a segment that a moment keeps reads what it read when it was made: no new curve starts at
        the moment, and the course of the set holds (`Way.next_course`)."""
        if self.pending is None:
            return False
        through = self.run.clock.reach(t)
        return self._pending_end() > through and not any(self.contacts_at(t, through))

    @staticmethod
    def _event_data(event):
        """An event of a step or a segment as plain data (`kept`): its time, its owner (the place of a
        store, the name of a store or of a keyed read, or the texts of a switch) and its kind."""
        at, owner, kind = event
        if isinstance(owner, tuple):
            owner = switch_texts(owner)
        elif not isinstance(owner, str):
            owner = int(owner)
        return float(at), owner, kind

    @staticmethod
    def _event_of(data, pairs):
        """An event again from its plain data (`_event_data`), with each switch of `pairs` by its texts."""
        at, owner, kind = data
        return at, pairs[owner] if isinstance(owner, tuple) else owner, kind

    @staticmethod
    def _output_data(output):
        """The dense output of a step of Radau as plain data (`kept`): its start, its end, the state at
        its start and the matrix of its polynomial, from which `scipy_adapter.step_solution` makes it
        again; and the notes of the rate guard on it (`rate_guard.mark`)."""
        notes = getattr(output, 'rate_warnings', None) or {}
        notes = tuple(
            (name, (reason, float(allowance), float(bound), float(total)))
            for name, (reason, allowance, bound, total) in notes.items()
        )
        parts = (
            float(output.t_old),
            float(output.t),
            tuple(output.y_old.tolist()),
            tuple(map(tuple, output.Q.tolist())),
        )
        return parts, notes

    @staticmethod
    def _output_of(parts, notes):
        """The dense output of a step again from its plain data (`_output_data`): at each time, the
        floats of the output that the data came from."""
        t_old, t, y_old, q = parts
        output = step_solution(t_old, t, np.array(y_old, dtype=float), np.array(q, dtype=float))
        if notes:
            output.rate_warnings = dict(notes)
        return output

    @property
    def probe_until(self):
        """A read after a moment (`Triggers._apart`) can follow a prepared trajectory only through its
        endpoint."""
        return self._pending_end() if self.pending is not None else inf

    def _transferred(self, name, t):
        row = self.leg_rows[name]
        if t == self.amounts.through:
            return self.amounts.amount(row)
        arrival = self.arrival_amounts
        if arrival is not None and t == arrival.through:
            return arrival.amount(row)
        if self.pending is None or not self.amounts.through < t <= min(
            self.run.clock.reach(self._pending_end()), self.run.now
        ):
            raise InternalFault('transfer requested outside the accepted interval')
        leg = self.amounts.clocks.get(row)
        mode = leg.selection(*self._clock_bounds()) if leg is not None else None
        return self.amounts.prefix(row, t, mode, lambda: self._pending_amount(row, t))
