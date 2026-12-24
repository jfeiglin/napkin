"""Relations inside one run, from its public record: what the rules of the language say of each run.

Each relation takes a `Case` and the engine to ask, and gives the list of what does not hold. The engine's
own report of its checks (the residues of the manifest, the marks) takes no part.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import fields, is_dataclass
from itertools import pairwise

from napkin.core import expr as nodes
from napkin.program import parts as p
from napkin.program.record import Key
from napkin.program.refs import THIS, Named, Path
from tests.engine.relations.runs import CURVE, MOVED, NEAR, NotApplicable, nearness, numeric

# The nodes and the weights of the Gauss rule with four points on [0, 1], exact for a cubic rate and the seventh
# degree; and of the rule with two points, whose difference from the first tells a rate that is no polynomial.
GAUSS = (
    (0.06943184420297371, 0.17392742256872692),
    (0.33000947820757187, 0.32607257743127308),
    (0.66999052179242813, 0.32607257743127308),
    (0.93056815579702629, 0.17392742256872692),
)
PARTS = 4  # the parts of each piece that the rule takes


def stocks(case, answer):
    """The stored numbers of a run, which a flow or a move can touch: {key: its declaration}. The local
    stocks of an occurrence belong to it."""
    found = {}
    for template in case.program.templates:
        for value in template.values:
            if value.kind == p.STATE and isinstance(value.type, p.Number):
                for member in template.members:
                    found[Key(member.id, (value.name,))] = value
    for event in (event for template in case.program.templates for event in template.events):
        for value in event.locals:
            if isinstance(value, p.Value) and value.kind == p.STATE and isinstance(value.type, p.Number):
                for decision in answer.decisions:
                    if decision.kind == 'start' and decision.part == event.origin:
                        found[Key(decision.owner, (value.name,))] = value
    return found


def readable(answer, keys):
    """The keys that have a value to read: an endpoint that no flow meets has none."""
    found = []
    for key in keys:
        try:
            answer.unit(key)
        except KeyError:
            continue
        found.append(key)
    return found


def side(key, name):
    return Key(key.owner, (*key.steps, name, 'actual_rate'))


def within(part, kind):
    """Each part of a kind inside a part of a program."""
    if isinstance(part, kind):
        yield part
    if isinstance(part, tuple):
        for item in part:
            yield from within(item, kind)
    elif is_dataclass(part):
        for item in fields(part):
            yield from within(getattr(part, item.name), kind)


def named(program, kind):
    """The names of the steps of each path inside the parts of a kind."""
    return {step for part in within(program, kind) for path in within(part, Path) for step in path.steps}


def assigned(program):
    """The names of the values that a stage or a solver writes."""
    writes = {part.target.steps[-1] for part in within(program, p.Assign) if part.target.steps}
    return writes | named(program, p.Solver)


def breaks(answer, end):
    """The times at which a value of the run can jump, and those at which a rate can change its form: the
    moments of the decisions, and the starts of the pieces of the record."""
    jumps = sorted({0.0, *(d.t for d in answer.decisions if d.t <= end), end})
    starts = {float(piece.t) for history in answer.record.histories for piece in history.pieces}
    return jumps, sorted({*jumps, *(t for t in starts if 0 < t < end)})


def conserved(case, engine):
    """**What enters a stock less what leaves it is the change of its level**, and a `move` takes from one end
    what it gives the other.

    "What a flow moves out of one stock, it moves into the other: conservation holds to roundoff"
    (docs/language/flows-and-solvers.md), and "At each moment, the change of the level of each stock is the amount
    of its flows, to the residue of the step" (docs/language/numerics.md, "Contacts and placement").

    Between two moments, the level changes by the integral of the inflow less the outflow. The Gauss rule takes
    the integral over each piece of the record, and is exact for a rate that is a polynomial. Across a moment,
    the level of a stock that no stage writes changes by the moves of that moment. The tolerance is `NEAR` of
    the size of the level, and of what its flows carried: the level and the rate that a report reads are two
    curves, each within the tolerance of a step."""
    answer = engine.answer(case)
    end = answer.end if answer.stop is None else answer.stop[1] - 2 * MOVED
    found, written = [], assigned(case.program)
    levels = stocks(case, answer)
    if not levels:
        raise NotApplicable('the model has no stored number')
    sides = {key: readable(answer, (side(key, 'inflow'), side(key, 'outflow'))) for key in levels}
    jumps, parts = breaks(answer, end)
    spans = [(a, b) for a, b in pairwise(jumps) if b - a > 8 * MOVED]
    if not spans:
        raise NotApplicable('the run has no time between two moments')
    times, plan = set(), []
    for start, stop in spans:
        a, b = start + 2 * MOVED, stop - 2 * MOVED
        inner = [t for t in parts if a < t < b]
        edges = [x + (y - x) * k / PARTS for x, y in zip([a, *inner], [*inner, b]) for k in range(PARTS)] + [
            b
        ]
        nodes = [(x + (y - x) * u, (y - x) * w) for x, y in pairwise(edges) if y > x for u, w in GAUSS]
        plan.append((a, b, nodes))
        times |= {a, b, *(t for t, _ in nodes)}
    times = sorted(times)
    place = {t: k for k, t in enumerate(times)}
    read = answer.values([*levels, *(key for pair in sides.values() for key in pair)], times)
    moved = moves(answer)
    for key in levels:
        level = read[key]
        size = max([float(answer.unit(key).scale), *(abs(x) for x in level if numeric(x))])

        def net(t, key=key):
            rates = [read[rate][place[t]] * (1 if rate.steps[-2] == 'inflow' else -1) for rate in sides[key]]
            return sum(rates), sum(map(abs, rates))

        before = None
        for a, b, nodes in plan:
            first, last = level[place[a]], level[place[b]]
            if not numeric(first) or not numeric(last):
                before = None
                continue
            if before is not None and key.steps[-1] not in written:
                t, was = before
                expected = sum(amount for at, amount in moved.get(str(key), ()) if t <= at <= a)
                rate = net(t)[1] + net(a)[1]
                if abs(first - was - expected) > NEAR * size + rate * (a - t):
                    found.append(
                        f'{key} goes from {was!r} to {first!r} at {t!r} h, and its moves bring {expected!r}'
                    )
                    break
            flows = [(weight, *net(t)) for t, weight in nodes]
            brought = sum(weight * rate for weight, rate, _ in flows)
            carried = sum(weight * total for weight, _, total in flows)
            if abs(last - first - brought) > NEAR * (size + carried):
                found.append(
                    f'{key} goes from {first!r} at {a!r} h to {last!r} at {b!r} h, and its flows bring '
                    f'{brought!r}'
                )
                break
            before = b, last
    return found


def moves(answer):
    """{the name of a stock: [(the time, the amount that a move brings to it)]}."""
    found = {}
    for entry in answer.record.trace:
        if entry.kind == 'move':
            for end, sign in (('source', -1), ('destination', 1)):
                found.setdefault(entry.detail(end), []).append(
                    (float(entry.t), sign * float(entry.detail('amount')))
                )
    return found


def limited(case, engine):
    """**The hard limits hold at each time**: a stock stays inside its range, no flow and no endpoint carries more
    than its capacity, a directed flow carries nothing backward, and a `served_fraction` is between 0 and 1.

    "What moves is conserved, a stock stays inside its range" (docs/language/numerics.md, "What a scale can
    change"), the push raises a flow "but never above a capacity", and a capacity is "Hard: a limit on the rate"
    (docs/language/flows-and-solvers.md). The tolerance is that of `runs.differences`: the residue
    of a contact is far less."""
    answer = engine.answer(case)
    end = answer.end if answer.stop is None else answer.stop[1] - 2 * MOVED
    jumps, parts = breaks(answer, max(end, 0.0))
    times = sorted({t for a, b in pairwise(parts) for t in (a + (b - a) / 3, b - (b - a) / 7)})
    times = [t for t in times if all(abs(t - jumps[k]) > 2 * MOVED for k in around(jumps, t))]
    if not times:
        raise NotApplicable('the run has no time between two moments')
    found, pairs, fractions, directed = [], [], [], set()
    for key in answer.keys:
        if key.steps[-1] == 'actual_rate':
            capacity = Key(key.owner, (*key.steps[:-1], 'capacity'))
            if capacity in answer.keys:
                pairs.append((key, capacity))
        elif key.steps[-1] == 'served_fraction':
            fractions.append(key)
    for template in case.program.templates:
        for flow in template.flows:
            if flow.kind == p.DIRECTED:
                directed |= {Key(member.id, (flow.name, 'actual_rate')) for member in template.members}
    ranges = {key: value for key, value in stocks(case, answer).items() if value.lower or value.upper}
    keys = {key for pair in pairs for key in pair} | set(fractions) | directed | set(ranges)
    keys = readable(answer, sorted(keys, key=str))
    read = answer.values(keys, times)

    def check(key, limits, above, what):
        size = max((abs(x) for x in (*read[key], *limits) if numeric(x)), default=0.0)
        slack = nearness(key) * max(size, float(answer.unit(key).scale))
        for t, x, limit in zip(times, read[key], limits):
            if numeric(x) and numeric(limit) and (x - limit if above else limit - x) > slack:
                found.append(f'{key} is {x!r} at {t!r} h, {"above" if above else "below"} {what} {limit!r}')
                return

    for rate, capacity in pairs:
        if rate in read and capacity in read:
            check(rate, read[capacity], True, 'its capacity')
    for key in read:
        if key in directed:
            check(key, [0.0] * len(times), False, 'the rate')
        if key in fractions:
            check(key, [0.0] * len(times), False, 'the fraction')
            check(key, [1.0] * len(times), True, 'the fraction')
        if key in ranges:
            for bound, above in ((ranges[key].lower, False), (ranges[key].upper, True)):
                limit = None if bound is None else constant(case.program, bound)
                if limit is not None:
                    check(key, [limit] * len(times), above, 'its bound')
    return found


def constant(program, expression):
    """The value of an expression that reads nothing, in the canonical unit; None of another."""

    def value(node):
        if isinstance(node, nodes.Const):
            return float(node.value)
        if isinstance(node, nodes.Call) and node.function == 'q':
            return float(node.args[0].value) * float(program.unit(node.args[1].value).scale)
        if isinstance(node, nodes.Unary) and node.op == '-':
            return -value(node.operand)
        x, y = value(node.left), value(node.right)
        return {'+': x + y, '-': x - y, '*': x * y, '/': x / y if y else math.nan}[node.op]

    return None if expression.reads else value(expression.node)


def served(case, engine):
    """**A flow that nothing holds back carries its request**, or its capacity when that is less: when its ends
    have no capacity and no request of their own and stand inside their ranges, and no solver sets it.

    "The request says what a flow asks for. The capacity says what it may carry"
    (docs/language/flows-and-solvers.md, "Request, capacity and actual rate"), and the rules of that page give
    three other limits: the bound of a stock, a setting of an endpoint, and a solver. An end outside the model gives and takes without limit. The tolerance is that
    of a rate."""
    answer = engine.answer(case)
    end = answer.end if answer.stop is None else answer.stop[1] - 2 * MOVED
    _, parts = breaks(answer, max(end, 0.0))
    times = [t for a, b in pairwise(parts) if b - a > 8 * MOVED for t in (a + (b - a) / 3, b - (b - a) / 7)]
    solved = named(case.program, p.Solver)
    declared = stocks(case, answer)
    free = []
    for template in case.program.templates:
        for flow in template.flows:
            if flow.kind != p.DIRECTED or flow.name in solved:
                continue
            for member in template.members:
                ends = [end_of(case.program, member, x) for x in (flow.source, flow.sink)]
                stops = [declared.get(x) for x in ends if x is not None]
                if None in stops or any(
                    side is not None and (side.capacity is not None or side.request is not None)
                    for value in stops
                    for side in (value.outflow, value.inflow)
                ):
                    continue
                free.append((Key(member.id, (flow.name,)), [x for x in ends if x is not None]))
    if not free or not times:
        raise NotApplicable('each flow has an end that can hold it back')
    fields = ('actual_rate', 'request', 'capacity')
    keys = {Key(flow.owner, (*flow.steps, name)) for flow, _ in free for name in fields}
    read = answer.values(sorted(keys | {x for _, ends in free for x in ends}, key=str), times)
    found = []
    for flow, ends in free:
        rate, request, capacity = (read[Key(flow.owner, (*flow.steps, name))] for name in fields)
        scale = float(answer.unit(Key(flow.owner, (*flow.steps, 'request'))).scale)
        slack = CURVE * max(scale, *(abs(x) for x in rate if numeric(x)))
        for k, t in enumerate(times):
            if not (
                numeric(rate[k])
                and numeric(request[k])
                and all(inside(case, declared[x], read[x][k]) for x in ends)
            ):
                continue
            due = max(0.0, min(request[k], capacity[k]) if numeric(capacity[k]) else request[k])
            if abs(rate[k] - due) > slack:
                found.append(f'{flow} carries {rate[k]!r} at {t!r} h, and nothing holds it back from {due!r}')
                break
    return found


def end_of(program, member, end):
    """The key of the stock at an end of a flow of a member: None outside the model, `end` where a link or a
    collection gives it."""
    if isinstance(end, p.Outside):
        return None
    if len(end.steps) == 1 and end.start == THIS:
        return Key(member.id, end.steps)
    if len(end.steps) == 1 and isinstance(end.start, Named):
        return Key(end.start.id, end.steps)
    return end


def inside(case, value, level):
    """Whether a level stands inside its range by a thousandth of its unit at least."""
    if not numeric(level):
        return False
    far = 1e-3 * float(case.program.unit(value.type.unit).scale)
    for bound, sign in ((value.lower, 1), (value.upper, -1)):
        if bound is not None:
            limit = constant(case.program, bound)
            if limit is None or sign * (level - limit) < far:
                return False
    return True


def around(jumps, t):
    """The places in an ordered list of the times around `t`."""
    k = bisect_right(jumps, t)
    return [j for j in (k - 1, k) if 0 <= j < len(jumps)]
