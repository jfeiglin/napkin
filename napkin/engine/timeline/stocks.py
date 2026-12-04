"""The openings of the stocks, and the legs of an incoming installation.

A stock opens once: when the run starts, or when the occurrence that holds it is made (`Stocks.open`).
Where no draw enters them, its opening and the bounds that read other values are evaluated in exact
arithmetic, and its level starts from the opening, rounded once. From then on the level of a stock is
the float of its method (docs/design/decisions.md, change 37; `books.py`).
"""

import math
from fractions import Fraction

from ...core import expr as nodes
from ...core.literals import Literals, node_parts
from ...core.units import rational
from ...expressions import evaluate
from .plan import FORMULA, INPUT
from .reads import Reads


class Stocks:
    def __init__(self, run):
        self.run = run
        self.openings = {}  # name -> (exact opening, time of the opening)
        self.ranges = {}  # exact captured bounds when their float snapshots lose a written digit
        self.ends = {}  # incoming generation membership during a stage's membership edits

    def amount(self, node, units, read):
        """Evaluate one authored amount. Keep exact arithmetic and the usual branch/draw selection; read
        each name as an opening reads it (`_opening_operand`)."""
        reads = Reads(nodes.names(node), read, self.run.now)

        def parts(part):
            op, args, data = node_parts(part)
            if isinstance(part, nodes.Ref):
                value = self._opening_operand(part.name)
                if isinstance(value, nodes.Node):
                    return 'pos', (value,), None
                if value is None:
                    value = units.comparisons.literal_value(part)
                if isinstance(value, Fraction):
                    return 'number', (), (value, '')
            if isinstance(part, nodes.Ref) or op in ('compare', 'within', 'not', 'and', 'or'):
                value = evaluate(part, reads.for_scale(part), units)
                if isinstance(value, int | float | Fraction) and not isinstance(value, bool):
                    return 'number', (), (value, '')
                return 'literal', (), value
            return op, args, data

        exact = Literals(parts, units.exact_scale, units.comparisons.factor).value(node)
        return evaluate(node, reads, units) if exact is None else exact

    def _opening_operand(self, name):
        """What an opening reads of `name` in exact arithmetic: the exact opening of a stock that opened
        at the run's time; the authored value of a stock that has not opened, of a formula or of an
        input; else None, a read through the run (`Run.value_of`), which gives the level of a stock
        that opened earlier."""
        run = self.run
        opened = self.openings.get(name)
        if opened is not None:
            return opened[0] if opened[1] == run.now else None
        value = run.plan.values.get(name)
        if name in run.frozen:
            return None
        if value is not None and (name in run.plan.stocks or value.kind in (FORMULA, INPUT)):
            return value.node
        return None

    def _bounds(self, store, read):
        run = self.run
        value = run.plan.values[store]
        snapshot = run.bounds.get(store, (-math.inf, math.inf))
        limits = []
        for source, rounded in zip((value.lower, value.upper), snapshot, strict=True):
            if source is None or not math.isfinite(rounded):
                limits.append(rounded)
            else:
                limits.append(rational(self.amount(source, run.plan.units, read)))
        if limits[0] > limits[1]:
            # Setup already gave a slightly inverted interval its accepted common point.
            limits = [rational(edge) for edge in snapshot]
        return tuple(limits)

    def bounds(self, store):
        retained = self.ranges.get(store)
        if retained is not None:
            return retained
        return tuple(
            rational(edge) if math.isfinite(edge) else edge
            for edge in self.run.bounds.get(store, (-math.inf, math.inf))
        )

    def open(self, store, rounded, *, node=None):
        """Open the stock `store` when it comes into existence: its exact opening and bounds, and its
        level, the opening rounded once. `rounded` is the float opening, which a draw in `node` keeps."""
        if store in self.openings:
            return
        run = self.run
        units = run.plan.units
        read = run.value_of
        limits = self._bounds(store, read)
        if limits != self.bounds(store):
            self.ranges[store] = limits
        value = rounded
        if node is not None and not (nodes.names(node) & run.plan.draws.keys()):
            value = self.amount(node, units, read)
        opening = rational(value)
        if limits[0] == limits[1] and float(limits[0]) == rounded:
            opening = limits[0]
        self.openings[store] = opening, run.now
        # Numerical trajectories and ordinary reads start from the once-rounded opening.
        run.env[store] = float(opening)

    def incident(self, store, side):
        """The concrete legs of the incoming installation until its last stock is released."""
        names = self.ends.get((store, side))
        return self.run.plan.incident(store, side) if names is None else names
