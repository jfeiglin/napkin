"""The time-dependent requests and capacities of one installed physical network."""

from ...core import expr as nodes
from ..continuous.integrate import branch_expression
from .plan import CAPTURE, FIXED, FORMULA

_PARAMETERS = (*FIXED, CAPTURE)


def rate_node(run, name):
    """The arithmetic of one eligible input, including the installed members of a reduction."""
    reduction = run.plan.collections.get(name)
    if reduction is not None and not (reduction.dynamic or reduction.selects):
        return reduction.node(run.kept_of(name))
    return run.plan.values[name].node


class Selection:
    """The settings of an installation with its switches held on some sides (`branch_expression`), and
    whether a side changes any of those that were read."""

    def __init__(self, signs):
        self.signs, self.changed = dict(signs), False

    def __call__(self, run, name):
        node = rate_node(run, name)
        chosen = None if node is None else branch_expression(node, self.signs)
        self.changed |= chosen is not node
        return chosen


def _settings(plan, flows):
    """The formulas that set the connections of some flows, each with the ends of those connections."""
    found = {}
    for flow in flows:
        for connection in plan.flows[flow].connections:
            for name in plan.connection_settings(connection):
                if plan.values[name].kind == FORMULA:
                    found.setdefault(name, set()).update((connection.source, connection.sink))
    return found


def clocked_settings(run, flows):
    """The settings of some flows of which only the clock moves between moments. Whatever else they read
    holds through the installation: a parameter, a stored value or a rate that holds."""
    moving = run.triggers.moving_reads
    return tuple(name for name in _settings(run.plan, flows) if moving(nodes.ref(name)) == {'t'})


def clock_rates(run, flows, stores, *, observe=False):
    """Map an eligible setting to the stocks at the ends of its connections.

    Follow the current definitions, membership and arithmetic rates. A lookup,
    changing collection or state read is outside the explicit-time guard, even
    when the stock or selected member happens to hold still. Captured parameters
    are fixed for this installation. Settlement replaces it when a parameter changes.
    """
    plan = run.plan
    eligible = {}
    for name, adjacent in _settings(plan, flows).items():
        found = plan.inputs_now(plan.expanded(name))
        if not (found.time or found.stepped):
            continue
        if found.stepped or any(
            leaf not in plan.draws and (leaf not in plan.values or plan.values[leaf].kind not in _PARAMETERS)
            for leaf in found.leaves
        ):
            if observe:
                run.unchecked_time_rates.setdefault(name, run.accepted)
        else:
            eligible[name] = tuple(store for store in stores if store in adjacent)
    return eligible
