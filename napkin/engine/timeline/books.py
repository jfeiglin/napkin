"""The books of the stocks: the one level of each stock and what that level misses
(docs/design/decisions.md, change 37).

The level of a stock is the float of its method (`Way.incoming_level`). A contact puts a stock on a
bound or on a threshold that a crossing implies. There the method's level misses its target by a
residue: the books keep it, and test it with the band of the stock at its target, the one test of a
stock on its bound (`numerics.bound_band`, with the comparison factor and the floor of the larger of
the stock's own scale and the size of the target).

In shadow, as now, the books compute these residues beside the stock ledger (`stocks.py`), which
still decides each level: nothing that they find changes an answer. With `check`, they also compare
the ledger's balance of each stock with the method's level at each time that the timeline accepts,
and the ledger's decision at each contact with their own.
"""

import math

from ..numerics import bound_band


class Books:
    """The residues of the contacts of one run, by stock (`place`)."""

    # Debug only: compare the books with the stock ledger at each accepted time and at each contact,
    # and keep each comparison in `compared`. False in every real run.
    check = False

    def __init__(self, run):
        self.run = run
        self.residues = {}  # stock -> the sum of the residues of its contacts
        # With `check`: (time, stock, what, the ledger's level, the books' level, the band there).
        self.compared = []

    def band(self, name, target, level):
        """The band of a stock at a target (`numerics.bound_band`)."""
        run = self.run
        floor = max(run.own_scale(name), abs(target))
        return float(bound_band(run.plan.units.comparisons.factor, floor, level))

    def level(self, name, t):
        """The method's level of a stock at t, on its incoming step or segment."""
        return self.run.ways.instance_of(name).incoming_level(name, t)

    def place(self, levels, t):
        """The decision of the books on the targets `levels` (`contacts.Placements`) at t: each stock
        goes on its one target, and the residue there joins its sum; a stock with several distinct
        targets keeps its level. Gives (the levels decided, the stocks put on a target, the residues
        outside their band). A stage's write or a stock outside a set takes its target as it is."""
        run = self.run
        others = getattr(levels, 'others', {})
        decided, placed, outside = {}, set(), []
        for name, target in levels.items():
            if name in run.written or name not in run.ways.set_of:
                decided[name] = target
                placed.add(name)
                continue
            level = self.level(name, t)
            targets = (target, *others.get(name, ()))
            for each in targets:
                residue = each - level
                if abs(residue) > self.band(name, each, level):
                    outside.append((name, each, level, residue))
            if len(targets) > 1:
                decided[name] = level
                continue
            decided[name] = target
            placed.add(name)
            self.residues[name] = self.residues.get(name, 0.0) + (target - level)
        return decided, placed, outside

    def compare(self, levels, t, decided, own):
        """With `check`: the ledger's decision `decided` on `levels` at t beside the books' own `own`
        (`place`)."""
        run = self.run
        mine, placed, outside = own
        for name, value in decided.items():
            if name in run.written or name not in run.ways.set_of:
                continue
            level = self.level(name, t)
            band = self.band(name, levels[name], level)
            what = 'placed' if name in placed else 'kept'
            self.compared.append((t, name, what, float(value), mine[name], band, level))
        for name, target, level, residue in outside:
            self.compared.append(
                (t, name, 'outside', float(target), level, self.band(name, target, level), residue)
            )

    def accepted(self, t):
        """With `check`: the ledger's balance of each stock of a set at t beside the method's level."""
        run = self.run
        for name in run.ways.set_of:
            if name not in run.plan.stocks or name in run.written or run.ways.instance_of(name) is None:
                continue
            ledger = float(run.stock_balance(name, t))
            level = self.level(name, t)
            if ledger != level:
                scale = max(run.own_scale(name), abs(ledger))
                self.compared.append((t, name, 'step', ledger, level, self.band(name, ledger, level), scale))
            if not math.isfinite(level):
                self.compared.append((t, name, 'nonfinite', ledger, level, 0.0, 0.0))
