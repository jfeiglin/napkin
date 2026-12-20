"""The branches and keyed rows of a smooth segment. The arithmetic on them still moves."""

from ...core import expr as nodes
from ..continuous.integrate import branch_expression, comparison_side, surfaces_of
from ..surfaces import departing
from .collections import greatest, key_node, resolved, where

# What `Region.keyed` gives of a keyed read whose entry the segment does not hold.
UNHELD = object()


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
        keys, filters, _ = self.lookups[name]
        return (*keys, *filters)

    def entries(self, name):
        """The keyed read `name` as a read of resolved entries (`collections.resolved`): the rows of the
        segment name its entries."""
        return self.lookups[name][2]

    def _winners(self, run, signs, operand, unsigned, compare):
        """The entry that each keyed read selects on the branches `signs` (`collections.greatest`), of
        those that its where keeps there (`collections.where`): the greatest key at or below its key,
        the later entry on a tie; None where it selects none, below its first key. A key that the
        branches hold on no side takes the side that `unsigned(name, pair)` gives: 0 inside its band,
        where the key of the member is at or below the key of the read (docs/language/values-and-types.md,
        "Keys")."""
        rows = {}
        for name, (pairs, _, keyed) in self.lookups.items():
            if keyed is run.plan.collections[name] and run.plan.fixed_filter(name):
                members = run.kept_of(name)
            else:
                members = where(
                    enumerate(keyed.tests), lambda _, test: operand(branch_expression(test, signs))
                )
            winner = greatest(
                members,
                lambda k: (signs[pairs[k]] if pairs[k] in signs else unsigned(name, pairs[k])) >= 0,
                lambda a, b: compare(name, (pairs[a][1], pairs[b][1])),
            )
            rows[name] = None if winner is None else keyed.names[winner]
        return rows

    def selected_rows(self, run, signs, operand):
        """The entries that the keyed reads select on the branches `signs` (`_winners`), each key read with
        its band where the branches hold it on no side."""
        comparisons = run.plan.units.comparisons

        def side(pair):
            return comparison_side(pair, operand, comparisons)

        return self._winners(run, signs, operand, lambda _, pair: side(pair), lambda _, pair: side(pair))

    def rank_members(self, run, signs, t, y, side_at, rates, moving, contacted=()):
        """Certify the selected row until its eligibility or its rank changes on this trajectory: a key
        comparison of two values that move takes the side that it leaves on along the field `rates` on
        its switch (`surfaces.departing`), or where the step before located it (`contacted`, or a contact
        that the run consumed at the moment of t); elsewhere in its band it keeps the side that the steps
        through t held, where its gap at t is the one at their end and moves on in the direction in which
        it moved there (`Run.held_side`, `surfaces.motion`); else the two keys are equal, and the member
        created later ranks first, to the first exit from the band. No segment rests on a rank. A key of
        the read that the branches `signs` hold on no side takes its side so too: the step before located
        the first key, below which the read selects no member, whose side past it has no value
        (`MovingTransfers._cases`), and the key goes on to the side to which it moves (change 47). The
        segment holds that side as it holds a rank (`ranks`, `rank_owners`), so that a moment or a set made
        again inside the band of the key keeps it (`MovingTransfers.held_sides`)."""
        operand = side_at(t, y)
        comparisons = run.plan.units.comparisons
        ranks = {}
        self.rank_owners = {}

        def side(pair):
            located = pair in contacted or bool(run.consumed_in((pair,), t))
            return departing(
                pair,
                t,
                y,
                side_at,
                rates,
                comparisons,
                located,
                lambda gap: run.held_side(pair, t, gap),
            )

        def unsigned(name, pair):
            found = side(pair)
            if found is None:
                return comparison_side(pair, operand, comparisons)
            ranks[pair] = found
            self.rank_owners.setdefault(pair, []).append(name)
            return found

        def compare(name, pair):
            a, b = pair
            if a == b or not (moving(a) or moving(b)):
                return comparison_side(pair, operand, comparisons)
            direction = side(pair)
            if direction is not None:
                ranks[pair] = direction
                self.rank_owners.setdefault(pair, []).append(name)
            return direction

        return self._winners(run, signs, operand, unsigned, compare), ranks

    def set(self, signs, rows):
        """Install the active branches and invalidate expressions selected for the previous segment."""
        self.signs, self.rows = signs, rows
        self._expressions = {}

    def expression(self, node):
        """The expression on this segment, evaluated at the trial time and physical state."""
        if node not in self._expressions:
            self._expressions[node] = branch_expression(node, self.signs)
        return self._expressions[node]

    def read_node(self, value):
        """An expression on the branches of this segment, including local rate allocation."""
        return value.read_node(self.expression(value.node))

    def keyed(self, name):
        """The engine name of the entry that a moving keyed read selects on this segment; None where it
        selects none, below its first key: its value fails there (`collections.none_selected`); `UNHELD`
        where the segment holds no entry of it."""
        return self.rows.get(name, UNHELD)


def key_surfaces(plan, names, moving, formulas):
    """Each keyed read's key comparisons and the switches that change its member selection, with the read
    as a read of resolved entries (`collections.resolved`, the one place that says which keys it can
    cross), in the order of the names of the reads (`names` may be a set, whose order differs in each
    process): a keyed read whose key or the key of a member moves (`moving`), or whose where reads what
    moves. Each key of a member is a switch of the read, the first key too: below it the read has no
    value (docs/language/values-and-types.md, "Keys")."""
    result = {}
    for name in sorted(names):
        found = plan.collections.get(name)
        keyed = None if found is None else resolved(found, plan)
        if keyed is None:
            continue
        guards = ()
        if keyed is not found or not plan.fixed_filter(name):
            guards = surfaces_of((test for test in keyed.tests if test is not None), formulas, moving)
        if (
            guards
            or moving(keyed.key)
            or any(isinstance(k, str) and moving(nodes.ref(k)) for k in keyed.keys)
        ):
            pairs = tuple((keyed.key, key_node(k)) for k in keyed.keys)
            result[name] = pairs, guards, keyed
    return result
