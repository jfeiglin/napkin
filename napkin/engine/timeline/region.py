"""The branches and keyed rows of a smooth segment. The arithmetic on them still moves."""

from ...core import expr as nodes
from ..continuous.integrate import branch_expression, comparison_side, surfaces_of
from ..surfaces import departing
from .collections import greatest, where


class Region:
    """A segment's comparisons and selected key rows, shared by its trial evaluations."""

    def __init__(self, surfaces=(), lookups=None, defined=()):
        self.defined = defined  # rates whose arithmetic is part of this trial field
        self.lookups = lookups or {}
        keys = (pair for name in self.lookups for pair in self.lookup_surfaces(name))
        self.surfaces = tuple(dict.fromkeys((*surfaces, *keys)))
        self.rank_owners = {}  # a rank of two moving keys -> the keyed reads that it orders (`rank_members`)
        self.set({}, {})

    def lookup_surfaces(self, name):
        keys, filters = self.lookups[name]
        return (*keys, *filters)

    def _winners(self, run, signs, operand, compare):
        """The entry that each keyed read selects on the branches `signs` (`collections.greatest`), of
        those that its where keeps there (`collections.where`): the greatest key at or below its key,
        the later entry on a tie."""
        rows = {}
        for name, (pairs, _) in self.lookups.items():
            keyed = run.plan.collections[name]
            if run.plan.fixed_filter(name):
                members = run.kept_of(name)
            else:
                members = where(
                    enumerate(keyed.tests), lambda _, test: operand(branch_expression(test, signs))
                )
            winner = greatest(
                members,
                lambda k: signs.get(pairs[k], -1) >= 0,
                lambda a, b: compare(name, (pairs[a][1], pairs[b][1])),
            )
            if winner is not None:
                rows[name] = keyed.names[winner]
        return rows

    def selected_rows(self, run, signs, operand):
        return self._winners(
            run, signs, operand, lambda _, pair: comparison_side(pair, operand, run.plan.units.comparisons)
        )

    def rank_members(self, run, signs, t, y, side_at, rates, moving, contacted=()):
        """Certify the selected row until its eligibility or its rank changes on this trajectory: a key
        comparison of two values that move takes the side that it leaves on along the field `rates` on
        its switch (`surfaces.departing`), or where the step before located it (`contacted`, or a contact
        that the run consumed at the moment of t); elsewhere in its band it keeps the side that the steps
        through t held, where its gap at t is the one at their end and moves on in the direction in which
        it moved there (`Run.held_side`, `surfaces.motion`); else the two keys are equal, and the member
        created later ranks first, to the first exit from the band. No segment rests on a rank."""
        operand = side_at(t, y)
        ranks = {}
        self.rank_owners = {}

        def compare(name, pair):
            a, b = pair
            if a == b or not (moving(a) or moving(b)):
                return comparison_side(pair, operand, run.plan.units.comparisons)
            located = pair in contacted or bool(run.consumed_in((pair,), t))
            direction = departing(
                pair,
                t,
                y,
                side_at,
                rates,
                run.plan.units.comparisons,
                located,
                lambda gap: run.held_side(pair, t, gap),
            )
            if direction is not None:
                ranks[pair] = direction
                self.rank_owners.setdefault(pair, []).append(name)
            return direction

        return self._winners(run, signs, operand, compare), ranks

    def set(self, signs, rows):
        """Install the active branches and invalidate expressions selected for the previous segment."""
        self.signs, self.rows = signs, rows
        self._expressions = {}

    def expression(self, node):
        """The expression on this segment, evaluated at the trial time and physical state."""
        if node not in self._expressions:
            self._expressions[node] = branch_expression(node, self.signs)
        return self._expressions[node]

    def keyed(self, name):
        """The engine name selected by a moving lookup on this segment, if it has one."""
        return self.rows.get(name)


def key_surfaces(plan, names, moving, formulas):
    """Each lookup's key comparisons and the switches that change its member selection, in the order
    of the names of the lookups (`names` may be a set, whose order differs in each process)."""
    result = {}
    for name in sorted(names):
        keyed = plan.collections.get(name)
        if keyed is None or not keyed.indexed:
            continue
        guards = ()
        if not plan.fixed_filter(name):
            guards = surfaces_of((test for test in keyed.tests if test is not None), formulas, moving)
        if (
            guards
            or moving(keyed.key)
            or any(isinstance(k, str) and moving(nodes.ref(k)) for k in keyed.keys)
        ):
            pairs = tuple(
                (keyed.key, nodes.ref(k) if isinstance(k, str) else nodes.const(k)) for k in keyed.keys
            )
            result[name] = pairs, guards
    return result
