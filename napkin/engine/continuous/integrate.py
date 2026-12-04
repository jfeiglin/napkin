"""The switches of the rates of a moving set: the switching surfaces of its settings (`surfaces_of`),
the branch that a formula takes on each side (`branch_expression`), the side that a segment starts on
(`far_sides`, `comparison_side`), and where a switch or the exit from a band is inside a step
(`crossing_time`, `switch_time`, `first_outside`, `exits_of_held_comparisons`)."""

from __future__ import annotations

import math
from itertools import product

import numpy as np
from scipy.integrate import DOP853
from scipy.optimize import brentq

from ...core import expr as nodes
from ...core.comparisons import against, band_from_floor_width
from ...expressions import ExpressionError, names_in
from ..failures import SimulationError
from ..numerics import (
    CURVED_CHEAP_SAFETY,
    CURVED_FINEST_STEPS,
    CURVED_REFINED_EVALUATIONS,
    ROOT_TOLERANCE,
)
from . import affine
from .walk import walked

# The other side of the surface of `abs(x)`: the number zero.
ZERO = nodes.const(0)


def crossing_time(gap, start, end, *, side=None, accepted=None, exact=None, speed=None, within=None):
    """Locate a contact on an incoming trajectory. A switch armed on `side` must leave that
    open side in (start, end]. The caller can also supply a bracket already certified by the
    step, or an analytically known time. At either endpoint the accepted samples take precedence
    over dense interpolation, which can round a bracket away there."""
    first = accepted[0] if accepted is not None else gap(start)
    if side is not None and first * side <= 0:
        return None
    if exact is not None and (start < exact <= end or (side is None and exact == start)):
        return exact
    last = accepted[1] if accepted is not None else gap(end)
    if side is not None and last * side > 0:
        return None
    if first == 0:
        return start
    if last == 0:
        return end

    def difference(at):
        if at == start:
            return first
        if at == end:
            return last
        value = gap(at)
        if speed is not None and value * first < 0:
            # On a monotone piece a candidate on the outgoing side is already the physical
            # crossing to the locator's time precision if the incoming side is that close.
            width = ROOT_TOLERANCE * (1 + abs(at))
            if abs(value) <= speed * width and (at - width <= start or gap(at - width) * first >= 0):
                return 0.0
        return value

    at = brentq(difference, start, end, xtol=ROOT_TOLERANCE, rtol=ROOT_TOLERANCE)
    if at == start and math.nextafter(start, end) >= end:
        return end
    if at == start:
        # The absolute timestamp can round a positive interval to zero. Locate the short interval
        # relative to its start; it occupies at least the following representable time.
        length = brentq(
            lambda h: difference(start + h),
            0,
            end - start,
            xtol=math.ulp(start) if start else np.finfo(float).tiny,
            rtol=ROOT_TOLERANCE,
        )
        at = max(math.nextafter(start, end), start + length)
    if within is not None and not within(at, gap(at)):
        # A narrow operand band can require a much tighter root than the time tolerance.
        # Refine on the same dense trajectory down to adjacent representable instants.
        low, high = start, end
        while low < high:
            mid = low + 0.5 * (high - low)
            if mid in (low, high):
                return min((low, high), key=lambda t: abs(gap(t)))
            residual = gap(mid)
            if within(mid, residual):
                return mid
            if (residual > 0) == (first > 0):
                low = mid
            else:
                high = mid
    return at


def comparison_side(pair, read, comparisons, values=None):
    """The comparison sign on either open side, or zero in the closed equality band."""
    a, b = values if values is not None else (read(node) for node in pair)
    gap, band = comparisons.gap_band(*pair, a, b, read)
    if against('eq', gap, band):
        return 0
    return 1 if gap > 0 else -1


def first_outside(outside, start, end):
    """The first representable time outside the band in a bracket with an inside start."""
    while (mid := start + 0.5 * (end - start)) not in (start, end):
        if outside(mid):
            end = mid
        else:
            start = mid
    return end


def switch_time(pair, reader, start, end, units, side, *, accepted=None, exact=None):
    """Locate departure from held equality or a physical return from the selected open side."""
    if side == 0:

        def outside(t):
            return comparison_side(pair, reader(t), units.comparisons) != 0

        if not outside(end) or outside(start):
            return None
        return first_outside(outside, start, end)

    def gap(t):
        read = reader(t)
        return read(pair[0]) - read(pair[1])

    return crossing_time(
        gap, start, end, side=side, accepted=accepted, exact=exact, within=contact_band(pair, reader, units)
    )


def contact_band(pair, reader, units):
    """Test the residual of a located switch in the units of its two operands."""

    def within(t, gap):
        read = reader(t)
        difference, width = units.comparisons.gap_band(*pair, *(read(node) for node in pair), read, gap)
        return against('eq', difference, width)

    return within


def surfaces_of(sources, formulas, moving):
    """The switching surfaces of some expressions and of the formulas that they read (`formulas`: a
    name -> the node that computes it), in their first order: each pair of the arguments of min, max,
    clip and abs, and of the sides of a comparison or of a membership's ends, of which one side moves
    (`moving(node)`: whether it reads the time or a quantity that moves, through formulas)."""
    found, seen, pending = [], set(), list(sources)
    while pending:
        expr = pending.pop()
        if expr in seen:
            continue
        seen.add(expr)
        found.append(expr)
        pending += [formulas[n] for n in names_in(expr) if n in formulas]
    surfaces = {}
    for expr in found:
        for node in nodes.breadth_first(expr):
            for a, b in switch_pairs(node):
                if moving(a) or moving(b):
                    surfaces[(a, b)] = None
    return tuple(surfaces)


def switch_pairs(node):
    """Operand pairs whose ordering selects a piece of this operation."""
    if isinstance(node, nodes.Compare):
        return [
            (left, right)
            for left, op, right in zip(node.operands, node.ops, node.operands[1:])
            if op not in ('eq', 'ne')
        ]
    if isinstance(node, nodes.Call):
        args = node.args
        if node.function in ('min', 'max'):
            return [(a, b) for k, a in enumerate(args) for b in args[k + 1 :]]
        if node.function == 'clip' and len(args) == 3:
            return [(args[0], args[1]), (args[0], args[2])]
        if node.function == 'abs' and len(args) == 1:
            return [(args[0], ZERO)]
        if nodes.membership(node) is not None:
            return [(args[1], args[0]), (args[0], args[2])]
    return ()


def switch_layers(surfaces, formulas):
    """Group surfaces by the nested branch decisions their operands read, through named formulas.
    The ordering belongs to the installed expressions and is reused at every contact."""
    if len(surfaces) < 2:
        return (surfaces,) if surfaces else ()
    present = set(surfaces)
    depths = {}

    def depth(node):
        if node not in depths:
            children = node.children
            if isinstance(node, nodes.Ref) and node.name in formulas:
                children = (formulas[node.name],)
            value = 0
            for child in children:
                value = max(value, (yield depth(child)))
            depths[node] = value + any(pair in present for pair in switch_pairs(node))
        return depths[node]

    groups = {}
    for a, b in surfaces:
        level = max(walked(depth(a)), walked(depth(b)))
        groups.setdefault(level, []).append((a, b))
    return tuple(groups[k] for k in sorted(groups))


def flow_switches(settings, formulas, moving):
    """The authored flows whose settings include each physical switching surface."""
    owners = {}
    for name, sources in settings:
        for pair in surfaces_of(sources, formulas, moving):
            owners.setdefault(pair, []).append(name)
    return owners


def branch_sides(surfaces, side, comparisons):
    """Classify readable operands in their band, retaining equal-band values for the departure probe.
    An undefined side in an untaken branch leaves its expression alone."""
    signs, equal = {}, {}
    for pair in surfaces:
        try:
            left, right = side(pair[0]), side(pair[1])
            if math.isfinite(left) and math.isfinite(right):
                sign = comparison_side(pair, side, comparisons, (left, right))
                signs[pair] = sign
                if not sign:
                    equal[pair] = left, right
        except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):
            continue
    return signs, equal


class _Exceeded(Exception):
    """A refined trial needs more rate evaluations than its limit."""


def _increments(t, y, h, rates, steps):
    """The increments along a trial of length h in `steps` equal DOP853 steps, never refined, and the
    embedded error estimate of those steps, added. Integrate increments, not the full inventory: a large
    starting level must not set the accuracy of a small relative movement between operands."""
    solver = DOP853(
        lambda s, increment: h * rates(t + s * h, y + increment),
        0.0,
        np.zeros_like(y),
        1.0,
        first_step=1.0 / steps,
        max_step=1.0 / steps,
        rtol=1.0,
        atol=np.inf,
    )
    error = np.zeros_like(y)
    while solver.status == 'running':
        message = solver.step()
        if solver.status == 'failed':
            raise SimulationError(
                f'cannot resolve the departing switch at {t:g} h: {message}', kind='departure_unresolved'
            )
        error += np.abs(solver._estimate_error(solver.K, solver.t - solver.t_old))
    return solver.y, error


class CurvedMotion:
    """Displacements along one short outgoing trial, shared by every curved comparison at a contact.
    The refined trial (DOP853 at the comparison factor) is tried first, with at most
    CURVED_REFINED_EVALUATIONS rate evaluations; nearly all take one step, and then every comparison
    reads it. A trial that needs more can take thousands, or never end: a stock that starts to move
    from rest has an increment far below any tolerance that matters, and a store whose rate is only
    roundoff cannot meet its tolerance at all. Then each comparison is judged on its own operands, with
    cheap estimates of 1, 2, 4 ... CURVED_FINEST_STEPS equal DOP853 steps (`change`). They are never
    refined, so no store can make them fail, and they are made only as far as a comparison needs them."""

    def __init__(self, t, y, h, drift, rates, side_at, place, factor):
        self.t, self.y, self.h, self.rates, self.side_at, self.place = t, y, h, rates, side_at, place
        self.factor = factor
        self.estimates = []
        displacement = h * drift
        middle = h * rates(t + h / 2, y + displacement / 2)
        if np.array_equal(middle, displacement):
            self.refined = self._reader(displacement)  # a constant field: the displacement is exact
            return
        self.middle, self.displacement = middle, displacement
        found = self._trial(CURVED_REFINED_EVALUATIONS)
        self.refined = None if found is None else self._reader(found)

    def _estimate(self, k):
        """The cheap estimate of 2**k equal steps: the motion along it, and that motion shifted by its
        embedded error (only a finer estimate of a pair needs it)."""
        while len(self.estimates) <= k:
            n = len(self.estimates)
            increments, error = _increments(self.t, self.y, self.h, self.rates, 2**n)
            shifted = self._reader(increments + error) if n else None
            self.estimates.append((self._reader(increments), shifted))
        return self.estimates[k]

    def _reader(self, displacement):
        following = self.side_at(self.t + self.h, self.y + displacement)
        place = self.place

        def motion(node, initial):
            if isinstance(node, nodes.Ref) and node.name in place:
                # A small increment may round away in a large starting inventory.
                return displacement[place[node.name]]
            return following(node) - initial

        return motion

    def _trial(self, limit=None):
        """The increments at the end of the refined trial, or None when it needs more than `limit` rate
        evaluations, its rejected steps included, or when its steps become too short to go on."""
        scale = np.maximum(abs(self.middle), abs(self.displacement))
        used = 0

        def increments(s, increment):
            nonlocal used
            used += 1
            if limit is not None and used > limit:
                raise _Exceeded
            return self.h * self.rates(self.t + s * self.h, self.y + increment)

        try:
            solver = DOP853(
                increments,
                0.0,
                np.zeros_like(self.y),
                1.0,
                first_step=1,
                rtol=self.factor,
                atol=np.maximum(np.finfo(float).tiny, self.factor * scale),
            )
            while solver.status == 'running':
                solver.step()
                if solver.status == 'failed':
                    return None
        except _Exceeded:
            return None
        return solver.y

    def band(self, left, right, da, db, both):
        """The band of a comparison of two moving operands: a stock has a directly integrated increment,
        a formula subtracts two rounded coordinates to obtain the same increment. Allow the rounding of
        those coordinates and of the two integrated changes."""
        if not both:
            return 0.0
        error = math.ulp(left) + math.ulp(right) + math.ulp(left + da) + math.ulp(right + db)
        return error + self.factor * (abs(da) + abs(db))

    def change(self, a, left, b, right, both):
        """The change of a - b along the trial, zero inside the band of two moving operands.
        Without the refined trial, two successive cheap estimates (n and 2n steps) settle it, with an
        allowance of CURVED_CHEAP_SAFETY times their difference plus the embedded error of the finer
        one, read through the two operands: both on one side outside the band by more than the
        allowance give the finer change; both inside the band by more than the allowance give zero. Two
        estimates can miss the same turn and agree, which is why the allowance holds the embedded error
        too. Else the next pair of estimates. A change that CURVED_FINEST_STEPS steps cannot settle is
        roundoff: zero, so the watch of the band exit stays armed (`Sparse._changes`) and finds a
        real separation. Only the two operands decide: no other store can stop or slow the decision."""
        if self.refined is not None:
            da, db = self.refined(a, left), self.refined(b, right)
            change = da - db
            return 0 if both and abs(change) <= self.band(left, right, da, db, both) else change
        coarse, _ = self._estimate(0)
        da, db = coarse(a, left), coarse(b, right)
        for k in range(1, CURVED_FINEST_STEPS.bit_length()):
            fine, shifted = self._estimate(k)
            fa, fb = fine(a, left), fine(b, right)
            p1, p2 = da - db, fa - fb
            allowance = (
                CURVED_CHEAP_SAFETY * abs(p1 - p2) + abs(shifted(a, left) - fa) + abs(shifted(b, right) - fb)
            )
            outside = (
                abs(p1) - self.band(left, right, da, db, both),
                abs(p2) - self.band(left, right, fa, fb, both),
            )
            if (p1 > 0) == (p2 > 0) and min(outside) > allowance:
                return p2
            if max(outside) + allowance <= 0:
                return 0
            da, db = fa, fb
        return 0


def affine_departure(pair, values, drift, place, contacted, selected, forms_for, physical, factor):
    """Read the direction of two affine operands on the installed field at a contact.
    Return zero to keep an observed offset inside its band, or None to use the curved trajectory."""
    left, right = values
    forms = forms_for(selected)
    if forms is None:
        return None
    velocity, size = affine.velocity(forms, drift, place)
    if abs(velocity) <= factor * size:
        return None

    coincident = left == right or pair in contacted
    if (
        physical is not None
        and pair not in contacted
        and abs(left - right) <= math.ulp(left) + math.ulp(right)
    ):
        # An integrated stock can miss its physical balance by one rounding at a located
        # change of an inner branch. If the incoming pieces had equal velocities, compare
        # their actual stocks before deciding whether this was a coincidence or a near miss.
        incoming = {key: -sign if key in contacted else sign for key, sign in selected.items()}
        if incoming != selected:
            old = forms_for(incoming)
            stocks = (forms[0].keys() | forms[1].keys()) - {'t'}
            if stocks and old is not None and affine.velocity(old, drift, place)[0] == 0:
                booked = physical(stocks)
                if booked(pair[0]) != booked(pair[1]):
                    return 0
                coincident = True
    if not coincident:
        return None

    return 1 if velocity > 0 else -1


def departing_branches(
    surfaces,
    t,
    y,
    side_at,
    rates,
    place,
    moving,
    contacted,
    comparisons,
    *,
    certify=None,
    hold=None,
    departures=None,
    evidence=None,
):
    """Select the sides a segment leaves on, including comparisons between two moving expressions.
    At a contact their equal values alone cannot pick a side. Compare their values along the
    outgoing trajectory; arithmetic outside the condition continues to read the actual state."""
    if not surfaces:
        return {}
    side = side_at(t, y)
    signs, equal = branch_sides(surfaces, side, comparisons)
    if evidence is not None:
        # A nested branch can move an operand off its surface altogether.
        evidence.update((pair, sign) for pair, sign in signs.items() if sign)
    contacts = {
        pair: values for pair, values in equal.items() if t or values[0] == values[1] or pair in contacted
    }
    if contacts:
        if hold is not None:
            hold(contacts)
        h = math.sqrt(np.finfo(float).eps) * max(1.0, abs(t))
        drift = rates(t, y)
        probe = y + h * drift
        following = side_at(t + h, probe)
        motion = None

        def directed(node, other):
            return (
                isinstance(node, nodes.Ref)
                and (node.name == 't' or (node.name in place and drift[place[node.name]] != 0))
                and not moving(other)
            )

        for (a, b), (left, right) in contacts.items():
            try:
                if certify is not None and not (directed(a, b) or directed(b, a)):
                    sign = certify((a, b), (left, right), drift)
                    if sign is not None:
                        signs[a, b] = sign
                        if departures is not None:
                            departures.add((a, b))
                        if evidence is not None:
                            evidence[a, b] = sign
                        continue
                if left != right and (a, b) not in contacted:
                    # An interpolated inventory at a scheduled cut can miss a physical
                    # tangency by a few ulps. Look for equality on the local trajectory.
                    # A direct stock moving past a fixed limit can cross between two
                    # neighbouring clock floats without ever representing the limit.
                    def touches(toward):
                        at = t
                        for _ in range(8):
                            at = math.nextafter(at, toward)
                            read = side_at(at, y + (at - t) * drift)
                            gap = read(a) - read(b)
                            if gap == 0:
                                return True
                            if (gap > 0) != (left > right) and (directed(a, b) or directed(b, a)):
                                return True
                        return False

                    if not (touches(math.inf) or touches(0.0)):
                        if evidence is not None:
                            evidence[a, b] = 0  # actual offset inside the band; watch its exit
                        continue
                change = (following(a) - left) - (following(b) - right)
                if change == 0 or not (directed(a, b) or directed(b, a)):
                    if motion is None:
                        motion = CurvedMotion(t, y, h, drift, rates, side_at, place, comparisons.factor)
                    change = motion.change(a, left, b, right, moving(a) and moving(b))
            except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):
                continue
            signs[a, b] = int(change > 0) - int(change < 0)
            if departures is not None:
                departures.add((a, b))
            if evidence is not None:
                evidence[a, b] = signs[a, b]
    return signs


def reversal_reason(name):
    """Why a departure is refused when neither side of a switch holds: the rates on each side take the
    state back across it (chattering). Every method gives this reason when its `reversal` is called
    (`far_sides`), framed with the time of its stop (`stopped`)."""
    return f'chattering: the rates switch back and forth at {name}; neither side of it holds'


def consistent_departure(pairs, initial, motion, reversal, at):
    """Test joint proposals on their own fields. Equality keeps the band-exit watch armed.

    Probe only the signs that disagreed in a cycle. A bounded search can diagnose an
    unresolved combination without enumerating all signs of a large network.
    """
    tried = {}
    candidate = initial
    # A single comparison has three possibilities. The limit also allows all
    # combinations of up to three conflicting comparisons.
    limit = 27
    while candidate not in tried and len(tried) < limit:
        observed = tried[candidate] = motion(candidate)
        if None in observed:
            break
        if candidate == observed:
            return
        candidate = observed

    changed = tuple(i for i in range(len(pairs)) if any(a[i] != b[i] for a, b in tried.items()))
    names = ', '.join(f'{nodes.notation(pairs[i][0])} against {nodes.notation(pairs[i][1])}' for i in changed)
    if len(changed) <= 3:
        for values in product((0, -1, 1), repeat=len(changed)):
            alternative = list(candidate)
            for i, value in zip(changed, values, strict=True):
                alternative[i] = value
            choice = tuple(alternative)
            if choice not in tried:
                tried[choice] = motion(choice)
                if choice == tried[choice]:
                    return
        if (
            len(pairs) == 1
            and tried.get((1,)) == (-1,)
            and tried.get((-1,)) == (1,)
            and tried.get((0,)) in ((-1,), (1,))
        ):
            reversal(names)
        raise SimulationError(
            f'cannot resolve the departing comparisons at {at:g} h: {names}', kind='departure_unresolved'
        )
    raise SimulationError(
        f'cannot resolve the departing comparisons at {at:g} h: {len(changed)} of them disagree, and the '
        f'search tries every combination of 3 at most: {names}',
        kind='departure_unresolved',
    )


def branch_expression(source, signs):
    """Read a segment's selected branches with the trial state's actual arithmetic operands.
    Only comparisons that separate smooth fields change. A nested or short-circuit condition
    keeps its own order and the expressions of its untaken branches stay unevaluated."""
    if not signs:
        return source

    def comparison(node):
        parts = []
        for left, op, right in zip(node.operands, node.ops, node.operands[1:]):
            sign = signs.get((left, right))
            # An armed equality holds its ordered comparisons on the entire smooth
            # segment, including trial states perturbed for the numerical Jacobian.
            if sign is None or op in ('eq', 'ne'):
                parts.append(nodes.compare([op], [changed[left], changed[right]]))
            else:
                parts.append(
                    nodes.const({'lt': sign < 0, 'le': sign <= 0, 'gt': sign > 0, 'ge': sign >= 0}[op])
                )
        if len(parts) == 1:
            return parts[0]
        if all(isinstance(part, nodes.Const) for part in parts):
            return nodes.const(all(part.value for part in parts))
        return nodes.boolean('and', parts)

    def chosen(node):
        if isinstance(node, nodes.Compare):
            return comparison(node)
        if isinstance(node, nodes.Call):
            args = node.args
            if node.function == 'abs' and signs.get((args[0], ZERO)):
                value = changed[args[0]]
                return nodes.unary('neg', value) if signs[(args[0], ZERO)] < 0 else value
            if node.function in ('min', 'max') and len(args) >= 2:
                way = 1 if node.function == 'min' else -1
                beaten = set()
                for k, left in enumerate(args):
                    for j in range(k + 1, len(args)):
                        sign = signs.get((left, args[j]))
                        if sign:
                            beaten.add(k if sign * way > 0 else j)
                kept = [changed[arg] for k, arg in enumerate(args) if k not in beaten]
                if len(kept) == 1:
                    return kept[0]
                if kept:
                    return nodes.call(node.function, kept)
            if node.function == 'clip' and len(args) == 3:
                x, low, high = args
                lower_sign, upper_sign = signs.get((x, low)) or None, signs.get((x, high)) or None
                if lower_sign is not None or upper_sign is not None:
                    value = changed[x]
                    if lower_sign is None:
                        value = nodes.call('max', [value, changed[low]])
                    elif lower_sign < 0:
                        value = changed[low]
                    if upper_sign is None:
                        value = nodes.call('min', [value, changed[high]])
                    elif upper_sign > 0:
                        value = changed[high]
                    return nodes.if_else(nodes.compare(['le'], [changed[low], changed[high]]), value, node)
            within = nodes.membership(node)
            if within is not None:
                x, low, high = args
                if (low, x) in signs or (x, high) in signs:
                    # Preserve the native diagnostic for a reversed interval.
                    return nodes.if_else(
                        nodes.compare(['le'], [changed[low], changed[high]]),
                        comparison(within[0]),
                        node,
                    )
            return nodes.call(node.function, (changed[child] for child in args))
        if isinstance(node, nodes.IfElse):
            test = changed[node.test]
            if isinstance(test, nodes.Const):
                return changed[node.body if test.value else node.orelse]
            return nodes.if_else(test, changed[node.body], changed[node.orelse])
        if isinstance(node, nodes.Unary):
            return nodes.unary(node.op, changed[node.operand])
        if isinstance(node, nodes.Binary):
            return nodes.binary(node.op, changed[node.left], changed[node.right])
        if isinstance(node, nodes.BoolOp):
            return nodes.boolean(node.op, (changed[child] for child in node.values))
        return node

    root = source
    changed = {}
    stack = [(root, False)]
    while stack:
        node, ready = stack.pop()
        if node in changed:
            continue
        if ready:
            changed[node] = chosen(node)
        else:
            stack.append((node, True))
            stack.extend((child, False) for child in node.children)
    return changed[root]


def fixed_clock(pair, side, moving):
    """The authored clock time of a switch, or None when its threshold moves."""
    for node, other in (pair, pair[::-1]):
        if isinstance(node, nodes.Ref) and node.name == 't' and not moving(other):
            return side(other)
    return None


def clock_sides(surfaces, t, side, moving, consumed=()):
    """Each fixed clock is evaluated once. An early grouped clock moves the clock probe
    beyond its located time. A past clock keeps its outgoing sign even inside the amount band."""
    limits, far, following = {}, None, math.inf
    for pair in surfaces:
        try:
            limit = fixed_clock(pair, side, moving)
        except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):
            continue
        if limit is None or not math.isfinite(limit):
            continue
        limits[pair] = limit
        if t == limit or (pair in consumed and consumed[pair] == limit and t <= limit):
            beyond = math.nextafter(limit, math.inf)
            far = beyond if far is None else max(far, beyond)
        elif t < limit:
            following = min(following, limit)
    at = t if far is None else far
    signs = {
        pair: 1 if isinstance(pair[0], nodes.Ref) and pair[0].name == 't' else -1
        for pair, limit in limits.items()
        if 0 <= limit <= at
    }
    return None if far is None else (t, far, far), following, signs


def far_sides(
    surfaces,
    layers,
    t,
    y,
    place,
    bounds,
    side_at,
    moving,
    rates,
    choose,
    comparisons,
    *,
    held,
    reversal,
    physical,
    contacted=(),
    consumed=(),
    clocks=None,
    stock_at=None,
):
    """Select the open segment at the actual state after the round's edits. The outgoing clock
    chooses the velocity used to resolve coincident store and composite switches. All fields
    install the same branches; only their evaluation of rates and operands differs."""
    if not surfaces:
        choose({})
        return (), None, {}, None
    side = side_at(t, y)
    if clocks is None:
        clocks = clock_sides(surfaces, t, side, moving, consumed)
    lower, upper = bounds
    clock, _, clock_branches = clocks
    at = t if clock is None else clock[2]  # every store crosses under the rates after the clock switches
    switches, occupied, derivative = [], {}, None
    watched = band_edges = None
    choose(clock_branches)
    for a, b in surfaces:
        for here_node, other in ((a, b), (b, a)):
            if not isinstance(here_node, nodes.Ref) or here_node.name not in place:
                continue
            if moving(other):
                continue
            try:
                limit = side(other)
            except (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError):
                continue
            if not math.isfinite(limit):
                continue
            i = place[here_node.name]
            here = float(y[i])
            if limit in (lower[i], upper[i]) and held(i):
                # While the stock stays in its band a booked residual cannot choose a
                # departure. Exactly on the band's edge the physical direction decides
                # whether the next open interval is still inside it.
                gap, band = comparisons.gap_band(here_node, other, here, limit, side)
                if abs(gap) <= band:
                    # These time-steppers fit a dense accepted segment. Its incoming
                    # piece must end before an otherwise stationary comparison switches.
                    if watched is None:
                        watched = set()
                    watched.add((i, limit, comparisons.band_floor(here_node, other, side)))
                if gap and abs(gap) == band:
                    if band_edges is None:
                        band_edges = {}
                    band_edges[a, b] = i, gap, 1 if here_node == a else -1
            # At the switch means within its band, as every comparison reads it. An exact float
            # test here let a ledger balance one place short of the threshold choose the
            # incoming side by its raw sign.
            gap, band = comparisons.gap_band(here_node, other, here, limit, side)
            if not against('eq', gap, band):
                continue  # away from the switch, or an edit replaced the stock or its threshold
            if held(i):
                continue  # sharing keeps the store on its bound throughout the segment
            velocity = 0.0
            if here != limit:
                # Roundoff at a located switch can reverse the apparent direction of departure.
                contact = y.copy()
                contact[i] = limit
                velocity = rates(at, contact)[i]
            if velocity == 0:
                # If the contact holds the store, keep the approach direction for the far-side probe.
                if derivative is None:
                    derivative = rates(at, y)
                velocity = derivative[i]
            way = 1 if velocity > 0 else -1 if velocity < 0 else 0
            if (limit == lower[i] and way <= 0) or (limit == upper[i] and way >= 0):
                continue  # the store cannot leave its interval
            beyond = math.nextafter(limit, way * math.inf) if way else here
            if way == 0:
                continue
            occupied[a, b] = way if here_node == a else -way
            if (here - beyond) * way >= 0:
                continue  # the stock already occupies the departing side
            probe = np.array(y, dtype=float)
            probe[i] = beyond
            # Leave the arithmetic coordinates alone. A nextafter probe alone is still equal
            # under change 29 and would read the arriving branch on both sides.
            choose({**clock_branches, (a, b): way if here_node == a else -way})
            try:
                outgoing = rates(at, probe)[i]
            finally:
                choose(clock_branches)
            if outgoing * way < 0:
                reversal(here_node.name)
            low, high = (limit - float(band), beyond) if way > 0 else (beyond, limit + float(band))
            switches.append((i, low, high, beyond))
    departure = y.copy()
    for i, low, high, beyond in switches:
        if low <= departure[i] <= high:
            departure[i] = beyond
    reached = set(contacted) | clock_branches.keys()
    if switches:
        # Retain physical contacts at the unperturbed state when a fixed-stock probe
        # moves its coordinate to the neighbouring float.
        _, initial = branch_sides(surfaces, side, comparisons)
        reached.update(pair for pair, (left, right) in initial.items() if left == right)
    # A jump across an enclosing min/max/if changes its winning operand without
    # crossing its incoming root. Read each layer with all inner departures installed.
    signs = dict(clock_branches)

    def booked_reader(stocks):
        # Read only the coordinates present in these affine operands. No trial or ledger
        # cursor is changed, and the ledger is queried at the moment's actual clock.
        booked = departure.copy()
        for name in stocks:
            booked[place[name]] = float(stock_at(name, t)[0])
        return side_at(t, booked)

    def certify(pair, values, drift):
        read = side_at(at, departure)

        def forms_for(choices):
            return affine.operands(
                pair,
                read,
                place,
                moving,
                comparisons.definition,
                lambda node: branch_expression(node, choices),
            )

        return affine_departure(
            pair,
            values,
            drift,
            place,
            contacted,
            signs,
            forms_for,
            booked_reader if stock_at is not None else None,
            comparisons.factor,
        )

    def hold(contacts):
        nonlocal signs
        if any(pair not in signs for pair in contacts):
            signs = {**dict.fromkeys(contacts, 0), **signs}
            choose(signs)

    def directions(layer, departures=None, evidence=None, contacts=reached):
        found = departing_branches(
            layer,
            at,
            departure,
            side_at,
            rates,
            place,
            moving,
            contacts,
            comparisons,
            certify=certify,
            hold=hold,
            departures=departures,
            evidence=evidence,
        )
        if band_edges:
            edges = [pair for pair in band_edges if found.get(pair) == 0]
            if edges:
                physical_motion = physical(at, y)
                for pair in edges:
                    i, gap, order = band_edges[pair]
                    if physical_motion[i] * gap > 0:
                        found[pair] = order if gap > 0 else -order
                        if evidence is not None:
                            evidence[pair] = found[pair]
        return found

    departures = set()
    for layer in layers:
        signs = {**signs, **directions(layer, departures), **clock_branches}
        choose(signs)

    # An equality field can suggest an open side that drives the operands straight
    # back across it. Test the whole proposal on its own field, including the curved
    # probe. Inner and outer comparisons must agree on the same installed rates.
    check = tuple(pair for pair in surfaces if pair in departures and pair not in clock_branches)
    if check:

        def motion(candidate):
            nonlocal signs
            signs = {**signs, **dict(zip(check, candidate, strict=True))}
            choose(signs)
            measured = {}
            directions(check, evidence=measured, contacts=reached | occupied.keys())
            for pair in check:
                if pair in occupied and measured.get(pair) == 0:
                    # The stock already occupied its open side or the contact
                    # probe put it there. A stationary field holds that side.
                    measured[pair] = occupied[pair]
            return tuple(measured.get(pair) for pair in check)

        consistent_departure(check, tuple(signs[pair] for pair in check), motion, reversal, at)
    return tuple(switches), clock, signs, watched


def exits_of_held_comparisons(edges, factor, solution, start, end):
    """First representable time on the far side of a held stock's comparison band.
    This ends the numerical piece without placing the stock on its authored threshold."""
    if not edges:
        return
    initial, final = solution(start), solution(end)
    for row, target, floor in edges:

        def outside(value, target=target, floor=floor):
            return abs(value - target) > band_from_floor_width(factor, floor, value, target)

        if initial[row] == final[row] or outside(initial[row]) or not outside(final[row]):
            continue
        yield first_outside(lambda at: outside(solution(at)[row]), start, end), row
