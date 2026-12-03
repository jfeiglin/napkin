"""A reference of high precision (30 digits, mpmath) for small hybrid models of stocks and flows.

The exact interpreter of this folder covers no feedback: a rate that reads a stock that moves. This
module covers it, for small models. It is written from the mathematics of a piecewise smooth system,
not from the engine or from the exact interpreter, and it shares no code with either. A test writes
each model by hand, from the text of its `.scn` file.

**The model.** Stocks, each with a start and an optional lower and upper bound; flows, each between
two stocks, or from SOURCE or to SINK (`None`), with the rate that it asks as a Python function of
the time, the levels and the side of each switch; and switches, each a surface g(t, x). The side of a
switch is +1 where g > 0 and -1 where g < 0. A rate reads the side of a switch, never the sign of g,
so each branch is a smooth function that also holds past the surface.

**The solution** is a sequence of arcs. On an arc the mode is fixed: the side of each switch, the
stocks that a bound holds, and at most one switch on which the motion slides.

- `mpmath.odefun` (a Taylor series method) integrates each arc, in a time scaled to the arc.
- The arc ends at the first event: a switch crossed, a bound reached, a held stock that its rates
  move off its bound, or the end of a slide. A scan of the arc finds the first change of sign of an
  event function, and `mpmath.findroot` places the event in that bracket.
- At a switch, let s- and s+ be dg/dt along the field with the switch at side -1 and at side +1:
  - s- and s+ of one sign: the motion crosses to the side that they point to;
  - s- > 0 > s+: both sides push into the surface, and the motion slides on it with the rate of
    Filippov, f = alpha f- + (1 - alpha) f+ with alpha = s+ / (s+ - s-), so that dg/dt = 0;
  - s- < 0 < s+: both sides push away, and the continuation is not unique (`Undetermined`);
  - s- = s+ = 0 within the precision, where both branches give one field (as at the kink of a
    `max`): the side does not change, because no side gives another motion.
  A slide ends where s- or s+ reaches zero: the motion leaves to the side that no longer pushes in.
- A stock that reaches a bound is held on it: its derivative is zero. At a lower bound its outflows
  share what flows in, in proportion to what they ask; at an upper bound its inflows share the room
  that its outflows make. A flow at two such stocks gets the smaller fraction. A held stock is free
  again where the net rate with the stock free moves it off its bound.

**Limits.**

- An event function that changes its sign twice between two points of the scan is not seen. The
  caller gives a scan step shorter than the shortest feature of the model.
- A flow is never raised above what it asks (the excess of D15, "a request is soft"), and a held
  stock shares only in proportion. A model that needs more is outside this reference.
- One switch slides at a time, and the stock that gives a flow its least share stays the same on an
  arc. Where two surfaces meet at one event, the reference raises `Undetermined`.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

from mpmath import mp

DIGITS = 30
STEPS = 400  # the points of the scan over the horizon, when the caller gives no step
EVENTS = 1_000  # the most events of one solution
SETTLE = 20  # the most rounds of the settlement of a mode at one event


class Undetermined(Exception):
    """The mathematics give no unique continuation of the motion."""


def number(value):
    """A constant of a model at 30 digits: an integer, or a decimal as text ('10.9'). A float or an
    `mpf` made at the default precision of mpmath carries only 16 digits into the model."""
    with mp.workdps(DIGITS):
        return mp.mpf(value)


@dataclass(frozen=True)
class Stock:
    """A stock: its start, and its lower and upper bound (None for no bound)."""

    name: str
    start: object
    lower: object = None
    upper: object = None


@dataclass(frozen=True)
class Flow:
    """A flow from `source` to `sink` (None for SOURCE or SINK). `rate(t, x, side)` gives the rate that
    it asks: `x` maps each stock to its level, and `side` each switch to +1 or -1."""

    name: str
    source: str | None
    sink: str | None
    rate: Callable


@dataclass(frozen=True)
class Switch:
    """A switching surface: `surface(t, x)` gives g, and the side is +1 where g > 0 and -1 where g < 0."""

    name: str
    surface: Callable


@dataclass(frozen=True)
class Model:
    """Stocks, flows and switches. `scale` is the size of the model's numbers: the tolerance of an event
    function is `scale` times 10^(6 - DIGITS)."""

    stocks: tuple
    flows: tuple = ()
    switches: tuple = ()
    scale: object = 1

    def switch(self, name):
        return next(switch for switch in self.switches if switch.name == name)


@dataclass(frozen=True)
class Mode:
    """The discrete state of an arc: the side of each switch, the bound ('lower' or 'upper') that holds
    each held stock, and the switch on which the motion slides, if any."""

    side: tuple = ()  # (switch, +1 or -1), sorted
    held: tuple = ()  # (stock, 'lower' or 'upper'), sorted
    sliding: str | None = None

    def sides(self):
        return dict(self.side)

    def holds(self):
        return dict(self.held)

    def turned(self, switch, side):
        return replace(self, side=tuple(sorted({**self.sides(), switch: side}.items())))

    def holding(self, stock, bound):
        held = self.holds()
        if bound is None:
            held.pop(stock, None)
        else:
            held[stock] = bound
        return replace(self, held=tuple(sorted(held.items())))


@dataclass(frozen=True)
class Arc:
    """One smooth piece of the solution: from `start` to `end` in `mode`; `state(t)` maps each stock to
    its level."""

    start: object
    end: object
    mode: Mode
    state: Callable


class Solution:
    """The solution of a model: its arcs and its events. Each reading is at 30 digits. A rate at the
    time of an event is the rate just after it."""

    def __init__(self, model, arcs, events):
        self.model, self.arcs, self.events = model, arcs, events

    def _arc(self, t):
        t = mp.mpf(t)
        if t < self.arcs[0].start or t > self.arcs[-1].end:
            raise ValueError(f'{t} h is outside the solution')
        return next(arc for arc in reversed(self.arcs) if arc.start <= t)

    def level(self, stock, t):
        with mp.workdps(DIGITS):
            return self._arc(t).state(mp.mpf(t))[stock]

    def rate(self, flow, t):
        """The actual rate of a flow just after t."""
        with mp.workdps(DIGITS):
            arc, t = self._arc(t), mp.mpf(t)
            return _rates(self.model, arc.mode, t, arc.state(t))[flow]

    def mode(self, t):
        """The mode just after t."""
        return self._arc(t).mode

    def alpha(self, t):
        """The fraction of Filippov of the side -1 just after t, on an arc that slides."""
        with mp.workdps(DIGITS):
            arc, t = self._arc(t), mp.mpf(t)
            if arc.mode.sliding is None:
                raise ValueError(f'the motion does not slide at {t} h')
            return _filippov(self.model, arc.mode, t, arc.state(t))[2]


def solve(model, horizon, step=None):
    """The solution of `model` from 0 h to `horizon`. `step` is the step of the scan for events (h)."""
    with mp.workdps(DIGITS):
        end = mp.mpf(horizon)
        step = mp.mpf(step) if step is not None else end / STEPS
        t = mp.zero
        x = {stock.name: mp.mpf(stock.start) for stock in model.stocks}
        side = {switch.name: 1 if switch.surface(t, x) >= 0 else -1 for switch in model.switches}
        mode = _settled(model, Mode(side=tuple(sorted(side.items()))), t, x)
        arcs, events = [], []
        while True:
            state = _arc(model, mode, t, x, end)
            found = _first_event(model, mode, state, t, end, step)
            if found is None:
                arcs.append(Arc(t, end, mode, state))
                return Solution(model, arcs, events)
            when, keys = found
            arcs.append(Arc(t, when, mode, state))
            events.append((when, keys))
            if len(events) > EVENTS:
                raise Undetermined(f'more than {EVENTS} events before {when} h')
            t, x = when, state(when)
            mode = _after(model, mode, t, x, keys)


# --- the field of a mode ------------------------------------------------------------------------------


def _shared(model, side, held, t, x):
    """The actual rate of each flow: what it asks, cut in proportion at each held stock."""
    asked = {flow.name: mp.mpf(flow.rate(t, x, side)) for flow in model.flows}
    if not held:
        return asked
    fraction = dict.fromkeys(asked, mp.one)
    for _ in range(len(model.flows) + 2):
        offer = dict.fromkeys(asked, mp.one)
        for stock, bound in held.items():
            served = [f for f in model.flows if (f.source if bound == 'lower' else f.sink) == stock]
            giving = [f for f in model.flows if (f.sink if bound == 'lower' else f.source) == stock]
            given = mp.fsum(asked[f.name] * fraction[f.name] for f in giving)
            wanted = mp.fsum(asked[f.name] for f in served)
            if wanted > given:
                for f in served:
                    offer[f.name] = min(offer[f.name], given / wanted)
        if offer == fraction:
            break
        fraction = offer
    else:
        raise Undetermined(f'the shares of the held stocks do not settle at {t} h')
    return {name: asked[name] * fraction[name] for name in asked}


def _derivative(model, rates, held):
    """dx/dt of each stock from the actual rates; zero for a held stock."""
    found = {stock.name: mp.zero for stock in model.stocks}
    for flow in model.flows:
        if flow.source is not None:
            found[flow.source] -= rates[flow.name]
        if flow.sink is not None:
            found[flow.sink] += rates[flow.name]
    for stock in held:
        found[stock] = mp.zero
    return found


def _along(surface, t, x, dx):
    """dg/dt along the motion dx/dt at (t, x)."""
    return mp.diff(lambda h: surface(t + h, {name: x[name] + h * dx[name] for name in x}), 0)


def _sides(model, mode, name, t, x):
    """The rates and s = dg/dt with the switch `name` at side -1 and at side +1."""
    sides, held = mode.sides(), mode.holds()
    surface = model.switch(name).surface
    found = []
    for side in (-1, 1):
        rates = _shared(model, {**sides, name: side}, held, t, x)
        found.append((rates, _along(surface, t, x, _derivative(model, rates, held))))
    return found


def _filippov(model, mode, t, x):
    """The rates of both sides of the sliding switch, the fraction alpha of the side -1, s- and s+."""
    (minus, s_minus), (plus, s_plus) = _sides(model, mode, mode.sliding, t, x)
    return minus, plus, s_plus / (s_plus - s_minus), s_minus, s_plus


def _rates(model, mode, t, x):
    """The actual rate of each flow in a mode at (t, x)."""
    if mode.sliding is None:
        return _shared(model, mode.sides(), mode.holds(), t, x)
    minus, plus, alpha, _, _ = _filippov(model, mode, t, x)
    return {name: alpha * minus[name] + (1 - alpha) * plus[name] for name in minus}


def _net(model, mode, stock, t, x):
    """The net rate of a stock with the stock free."""
    free = mode.holding(stock, None)
    return _derivative(model, _rates(model, free, t, x), free.holds())[stock]


def _arc(model, mode, t0, x0, t1):
    """The levels on an arc from (t0, x0) in `mode`, integrated in the time tau = (t - t0) / (t1 - t0)."""
    names = [stock.name for stock in model.stocks]
    span = t1 - t0

    def field(tau, y):
        t, x = t0 + span * tau, dict(zip(names, y))
        dx = _derivative(model, _rates(model, mode, t, x), mode.holds())
        return [span * dx[name] for name in names]

    solution = mp.odefun(field, 0, [x0[name] for name in names])
    return lambda t: dict(zip(names, solution((t - t0) / span)))


# --- events -------------------------------------------------------------------------------------------


def _tolerance(model):
    return mp.mpf(model.scale) * mp.mpf(10) ** (6 - DIGITS)


def _watches(model, mode, t, x):
    """The event functions of a mode at (t, x), each with its key: each stays positive while the mode
    holds."""
    found = []
    if mode.sliding is not None:
        _, _, _, s_minus, s_plus = _filippov(model, mode, t, x)
        found += [(('slide', mode.sliding, -1), s_minus), (('slide', mode.sliding, 1), -s_plus)]
    sides = mode.sides()
    for switch in model.switches:
        if switch.name != mode.sliding:
            found.append((('switch', switch.name), sides[switch.name] * switch.surface(t, x)))
    held = mode.holds()
    for stock in model.stocks:
        if stock.name in held:
            net = _net(model, mode, stock.name, t, x)
            found.append((('release', stock.name), -net if held[stock.name] == 'lower' else net))
            continue
        if stock.lower is not None:
            found.append((('reach', stock.name, 'lower'), x[stock.name] - mp.mpf(stock.lower)))
        if stock.upper is not None:
            found.append((('reach', stock.name, 'upper'), mp.mpf(stock.upper) - x[stock.name]))
    return found


def _first_event(model, mode, state, t0, t1, step):
    """The time of the first event on the arc and the keys of the event functions that change their sign
    there, or None when the arc reaches t1."""
    tolerance = _tolerance(model)
    before, t = t0, t0
    while t < t1:
        t = min(t + step, t1)
        crossed = [key for key, value in _watches(model, mode, t, state(t)) if value < -tolerance]
        if crossed:
            roots = {key: _locate(model, mode, state, key, before, t, before == t0) for key in crossed}
            first = min(roots.values())
            close = mp.mpf(10) ** (8 - DIGITS) * max(1, abs(first))
            return first, sorted(key for key, root in roots.items() if root - first <= close)
        before = t
    return None


def _locate(model, mode, state, key, lo, hi, start):
    """The time in [lo, hi] where the event function `key` reaches zero; it is negative at hi. `start`
    says that lo is the start of the arc."""

    def value(t):
        return dict(_watches(model, mode, t, state(t)))[key]

    if value(lo) <= 0 and not start:  # the scan found the function at zero, within its tolerance
        return lo
    if value(lo) <= 0:  # the arc starts at its previous event: find a point where the function is positive
        width = hi - lo
        for _ in range(4 * DIGITS):
            width /= 2
            if value(lo + width) > 0:
                break
        else:
            raise Undetermined(f'{key} leaves its side at once at {lo} h')
        lo = lo + width
    try:
        root = mp.findroot(value, (lo, hi), solver='anderson', verify=False)
    except (ValueError, ZeroDivisionError):
        root = None
    if root is None or not lo <= root <= hi or abs(value(root)) > _tolerance(model):
        root = _bisect(value, lo, hi)
    return root


def _bisect(value, lo, hi):
    for _ in range(4 * mp.prec):
        middle = (lo + hi) / 2
        if middle in (lo, hi):
            break
        if value(middle) > 0:
            lo = middle
        else:
            hi = middle
    return hi


def _after(model, mode, t, x, keys):
    """The mode after the events `keys` at (t, x); a stock that reaches a bound is put on it."""
    for key in keys:
        kind, name = key[0], key[1]
        if kind == 'switch':
            mode = _crossed(model, mode, name, t, x)
        elif kind == 'slide':
            mode = replace(mode, sliding=None).turned(name, key[2])
        elif kind == 'reach':
            stock = next(stock for stock in model.stocks if stock.name == name)
            x[name] = mp.mpf(stock.lower if key[2] == 'lower' else stock.upper)
            mode = mode.holding(name, key[2])
        else:
            mode = mode.holding(name, None)
    decided = {key[1] for key in keys if key[0] in ('switch', 'slide')}
    return _settled(model, mode, t, x, decided)


def _crossed(model, mode, name, t, x):
    """The mode at a switch that the motion meets, from s- and s+."""
    (_, s_minus), (_, s_plus) = _sides(model, mode, name, t, x)
    tolerance = _tolerance(model)
    if s_minus > tolerance and s_plus > tolerance:
        return mode.turned(name, 1)
    if s_minus < -tolerance and s_plus < -tolerance:
        return mode.turned(name, -1)
    if s_minus > tolerance and s_plus < -tolerance:
        if mode.sliding not in (None, name):
            raise Undetermined(f'{name} and {mode.sliding} hold the motion at once at {t} h')
        return replace(mode, sliding=name)
    if s_minus < -tolerance and s_plus > tolerance:
        raise Undetermined(f'both sides of {name} push away from it at {t} h')
    if abs(s_minus - s_plus) <= tolerance:
        return mode
    raise Undetermined(f'the motion is tangent to {name} at {t} h')


def _settled(model, mode, t, x, decided=()):
    """The mode that holds at (t, x): each stock on a bound held or free by its net rate, and each
    switch on its surface classified, until nothing changes. The switches that the event `decided`
    keep their side: at the end of a slide, the side that stops pushing in is tangent to the surface,
    and the motion leaves on it."""
    tolerance = _tolerance(model)
    for _ in range(SETTLE):
        before = mode
        held = mode.holds()
        for stock in model.stocks:
            if stock.name in held:
                net = _net(model, mode, stock.name, t, x)
                if (net if held[stock.name] == 'lower' else -net) > tolerance:
                    mode = mode.holding(stock.name, None)
                continue
            for bound, sign in (('lower', 1), ('upper', -1)):
                limit = stock.lower if bound == 'lower' else stock.upper
                on = limit is not None and abs(x[stock.name] - mp.mpf(limit)) <= tolerance
                if on and sign * _net(model, mode, stock.name, t, x) < -tolerance:
                    x[stock.name] = mp.mpf(limit)
                    mode = mode.holding(stock.name, bound)
        if mode.sliding is not None:
            _, _, _, s_minus, s_plus = _filippov(model, mode, t, x)
            if s_minus <= 0 or s_plus >= 0:
                mode = replace(mode, sliding=None).turned(mode.sliding, -1 if s_minus <= 0 else 1)
        for switch in model.switches:
            if switch.name in decided or switch.name == mode.sliding:
                continue
            if abs(switch.surface(t, x)) <= tolerance:
                mode = _crossed(model, mode, switch.name, t, x)
        if mode == before:
            return mode
    raise Undetermined(f'the mode does not settle at {t} h')
