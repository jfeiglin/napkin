"""The switches of the rates of a moving set: the switching surfaces of its settings (`surfaces_of`),
the branch that a formula takes on each side (`branch_expression`), the side of a switch at a state
(`comparison_side`) and of a clock (`clock_sides`), and where a switch or the exit from a band is inside a
step (`switch_time`, `exits_of_held_comparisons`, which search with `locate.py`). How a segment meets a
switch, and the rest on it, is in `surfaces.py`."""

from __future__ import annotations

import math
import weakref
from contextlib import suppress

from ...core import expr as nodes
from ...core import ops
from ...core.comparisons import against, band_from_floor_width
from ...core.fold import walked
from ...expressions import names_in
from ..failures import UNREAD
from ..locate import EXIT, OUTSIDE, Edge, first_change

# The other side of the surface of `abs(x)`: the number zero.
ZERO = nodes.const(0)
# The switches of each expression (`_switches_in`), while its node lives.
_SWITCHES = weakref.WeakKeyDictionary()


def comparison_side(pair, read, comparisons, values=None):
    """The comparison sign on either open side, or zero in the closed equality band."""
    a, b = values if values is not None else (read(node) for node in pair)
    gap, band = comparisons.gap_band(*pair, a, b)
    if against('eq', gap, band):
        return 0
    return 1 if gap > 0 else -1


def switch_time(pair, reader, start, end, units, side, *, accepted=None, exact=None):
    """Locate departure from held equality or a physical return from the selected open side
    (`locate.first_change`): the first instant out of the band of an equality that holds at the start,
    or the root of the difference of the sides where it leaves the open side `side`, within the band of
    its operands. The ends decide: each call reads its interval afresh. A side that has no value at a
    time past the start ends what the search sees there (`locate.first_change`)."""
    if side == 0:

        def outside(t):
            return -1.0 if comparison_side(pair, reader(t), units.comparisons) != 0 else 1.0

        if outside(start) < 0:
            return None
        return first_change(outside, start, end, held=0, edges=(Edge(0.0, -1, EXIT, OUTSIDE),))

    def gap(t):
        read = reader(t)
        return read(pair[0]) - read(pair[1])

    return first_change(
        gap,
        start,
        end,
        exact=exact,
        held=None,
        side=side,
        accepted=accepted,
        within=contact_band(pair, reader, units),
    )


def contact_band(pair, reader, units):
    """Test the residual of a located switch in the units of its two operands."""

    def within(t, gap):
        read = reader(t)
        difference, width = units.comparisons.gap_band(*pair, *(read(node) for node in pair), gap)
        return against('eq', difference, width)

    return within


def surfaces_of(sources, formulas, moving):
    """The switching surfaces of some expressions and of the formulas that they read (`formulas`: a
    name -> the node that computes it), in their first order: each pair of operands whose order selects
    a piece or a yes/no of an operation (`switch_pairs`), of which one side moves (`moving(node)`:
    whether it reads the time or a quantity that moves, through formulas). The formulas that an
    expression reads are taken in the order of their names: a set of names has another order in each
    process, and this order is that of the switches of a set, which its checkpoint saves and its
    trace follows."""
    found, seen, pending = [], set(), list(sources)
    while pending:
        expr = pending.pop()
        if expr in seen:
            continue
        seen.add(expr)
        found.append(expr)
        pending += [formulas[n] for n in sorted(names_in(expr)) if n in formulas]
    surfaces = {}
    for expr in found:
        for a, b in _switches_in(expr):
            if moving(a) or moving(b):
                surfaces[(a, b)] = None
    return tuple(surfaces)


def _switches_in(expr):
    """The switches of each node of an expression (`switch_pairs`), level by level
    (`nodes.breadth_first`): found once for a node while it lives."""
    found = _SWITCHES.get(expr)
    if found is None:
        found = _SWITCHES[expr] = tuple(
            pair for node in nodes.breadth_first(expr) for pair in switch_pairs(node)
        )
    return found


def switch_pairs(node):
    """The operand pairs whose order selects a piece or a yes/no of the operation of a node: its
    switches, data of its contract (`ops.Operation.switches`); of a chain of comparisons, those of
    each of its comparisons. A node with no operation, or with arguments that its operation does not
    take, has none."""
    if isinstance(node, nodes.Compare):
        found = []
        for op, left, right in zip(node.ops, node.operands, node.operands[1:]):
            switches = ops.OPERATIONS[op].switches
            if switches is not None:
                found += switches(left, right)
        return found
    operation = ops.OPERATIONS.get(ops.operation_of(node))
    if operation is None or operation.switches is None:
        return ()
    args = node.children
    return operation.switches(*args) if ops.arity_holds(operation, len(args)) else ()


def switched(node):
    """Whether the operation of a node has switches (`ops.Operation.switches`): its operands are the
    sides of switches (`branch_expression`)."""
    operation = ops.OPERATIONS.get(ops.operation_of(node))
    return operation is not None and operation.switches is not None


def corners(node):
    """The switches of the operation of a node where it is made of smooth pieces (`ops.KINKS`,
    'corner'): the pairs whose order selects its piece; none for any other node."""
    return _of_kind(node, 'corner')


def steps(node):
    """The switches of the operation of a node where its value is a yes/no (`ops.KINKS`, 'step'): the
    pairs whose order changes its answer; none for any other node."""
    return _of_kind(node, ops.STEP)


def _of_kind(node, kinks):
    operation = ops.OPERATIONS.get(ops.operation_of(node))
    return switch_pairs(node) if operation is not None and operation.kinks == kinks else ()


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
                    # Inside the band of inverted ends, the step keeps the pieces that it holds: the
                    # midpoint is for ends at rest (docs/design/decisions.md, change 49). Past the band,
                    # the clip itself fails by name.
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


def branch_keys(source):
    """The switches whose sides `branch_expression` reads in `source`: for signs that are not empty, what
    it gives depends on the signs of these alone (an `abs` reads the side of its first argument against
    zero whatever its arguments)."""
    found, seen, pending = {}, set(), [source]
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        if isinstance(node, nodes.Call) and node.function == 'abs' and node.args:
            found[(node.args[0], ZERO)] = None
        found.update(dict.fromkeys(switch_pairs(node)))
        pending.extend(node.children)
    return tuple(found)


def fixed_clock(pair, side, moving):
    """The authored clock time of a switch, or None when its threshold moves."""
    for node, other in (pair, pair[::-1]):
        if isinstance(node, nodes.Ref) and node.name == 't' and not moving(other):
            return side(other)
    return None


def fixed_clocks(surfaces, side, moving):
    """The time of each switch at a fixed time. Each is evaluated once."""
    limits = {}
    for pair in surfaces:
        with suppress(*UNREAD):
            limit = fixed_clock(pair, side, moving)
            if limit is not None and math.isfinite(limit):
                limits[pair] = limit
    return limits


def _outgoing(pair):
    """The side of a switch at a fixed time after that time."""
    return 1 if isinstance(pair[0], nodes.Ref) and pair[0].name == 't' else -1


def fixed_sides(surfaces, t, side, moving, consumed):
    """The side of each switch at a fixed time as a rate reads it at the time t: with no band. A clock that
    a contact consumed is past."""
    return {
        pair: _outgoing(pair) if limit <= t or consumed.get(pair) == limit else -_outgoing(pair)
        for pair, limit in fixed_clocks(surfaces, side, moving).items()
    }


def clock_sides(surfaces, t, side, moving, consumed=()):
    """An early grouped clock moves the clock probe beyond its located time. A past clock keeps
    its outgoing sign even inside the amount band."""
    limits, far, following = fixed_clocks(surfaces, side, moving), None, math.inf
    for pair, limit in limits.items():
        if t == limit or (pair in consumed and consumed[pair] == limit and t <= limit):
            beyond = math.nextafter(limit, math.inf)
            far = beyond if far is None else max(far, beyond)
        elif t < limit:
            following = min(following, limit)
    at = t if far is None else far
    signs = {pair: _outgoing(pair) for pair, limit in limits.items() if 0 <= limit <= at}
    return None if far is None else (t, far, far), following, signs


def exits_of_held_comparisons(edges, factor, solution, start, end):
    """First representable time on the far side of a held stock's comparison band: the exit of the band
    of a hold (`locate.first_change`, `held=0`; the ends of the step decide). A hold that starts out of
    its band leaves it one band further, or past its band on the other side.
    This ends the numerical piece without placing the stock on its authored threshold. The exits come
    in the order of `edges`, a sorted tuple (`MovingTransfers._held_comparisons`)."""
    if not edges:
        return
    initial, final = solution(start), solution(end)
    states = {start: initial, end: final}

    def state(t):
        found = states.get(t)
        if found is None:
            found = states[t] = solution(t)
        return found

    for row, target, floor in edges:
        if initial[row] == final[row]:
            continue

        def band(t, row=row, target=target, floor=floor):
            return band_from_floor_width(factor, floor, state(t)[row], target)

        at = first_change(
            lambda t, row=row, target=target: state(t)[row] - target, start, end, band=band, held=0
        )
        if at is not None:
            yield at, row
