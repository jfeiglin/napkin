"""The values of engine names at a time, as arrays (`Columns`).

A formula that the members of a template share is evaluated once over the rows
(`napkin/core/arrays.values`) with each of its names read as a column when the evaluation first reads
it, and any other value is read from the start of the run, or from the keyed read by the time that
holds it. A column with no value for a row that another row's branch reads makes each row evaluate by
itself, reading only its own branch (`reads.py`). The values are found with no recursion
(`fold.walked`): an evaluation that reads a formula, a reduction, a keyed read or a column that this
read has not found yet asks for it (`Pending`), which is found first on the driver's stack, and
evaluates again with the reads that it made kept; so a chain of formulas of any length is read to its
end, and each value once in a read.
"""

from __future__ import annotations

import numpy as np

from ...core import arrays
from ...core.errors import ExpressionError
from ...core.fold import walked
from .plan import FORMULA
from .reads import Dependencies, Reads, lazily


class Columns:
    """The values of engine names at a time (see the module), for one run."""

    def __init__(self, run, sets):
        self.run, self.plan = run, run.plan
        # A stock field expands local meter rates as formulas. Rates in
        # Connected.rates still come from the earlier set that published them.
        self.defined = set(self.plan.local_rates(name for connected in sets for name in connected.formulas))

    def at(self, names, t):
        """The values of engine names at time t, as an array in their order."""
        return walked(self._at(list(names), Dependencies(float(t), self._one, self._evaluated)))

    def _formula(self, name):
        value = self.plan.values.get(name)
        return value if value is not None and (value.kind == FORMULA or name in self.defined) else None

    def _evaluated(self, name, known):
        """The read of one operand of a formula, scalar or over a column."""
        if isinstance(name, tuple):
            return known.read(name)
        if name == 't':
            return known.t
        collection = self.plan.collections.get(name)
        if self._formula(name) is not None or (collection is not None and not collection.dynamic):
            return known.read(name)
        return self.run.value_of(name, at_keys=True)

    def _one(self, name, known):
        """The computation of a scalar name or of a column requested by a template."""
        plan, run, t = self.plan, self.run, known.t
        if isinstance(name, tuple):
            return (yield self._at(name, known))
        if name == 't':
            return t
        if (value := self._formula(name)) is not None:
            node = value.read_node()
            return (yield from known.evaluate(name, lambda read: lazily(node, read, plan.units, t)))
        collection = plan.collections.get(name)
        if collection is None or collection.dynamic:
            return run.value_of(name, at_keys=True)
        members = collection.present(run, at_keys=True)
        if members.stepped is not None:
            return (yield self._one(members.stepped.name_at(t), known))
        if collection.selects:
            return (
                yield from known.evaluate(
                    name, lambda read: collection.value(read, plan.units, t, members, at_keys=True)
                )
            )
        asked = collection.asked(members)
        found = yield self._at(asked, known)
        return collection.value(dict(zip(asked, found)).__getitem__, plan.units, t, members)

    def _at(self, names, known):
        """The computation of `at` (`fold.walked`)."""
        plan = self.plan
        unique = list(dict.fromkeys(names))
        found, groups = {}, {}
        for name in unique:
            value = self._formula(name)
            if value is not None and value.shape is not None:
                groups.setdefault(id(value.shape), []).append(name)
            elif name in known:
                found[name] = known.read(name)
            else:
                found[name] = yield self._one(name, known)
        for members in groups.values():
            first = plan.values[members[0]]
            columns = {
                read: tuple(dict(plan.values[name].binding)[read] for name in members)
                for read, _ in first.binding
            }

            def evaluate(read):
                env = Reads(frozenset(columns), lambda key: read(columns[key]))
                return arrays.values(first.shape, env, plan.units, len(members), columns)

            try:
                computed = yield from known.evaluate(tuple(members), evaluate)
            except ExpressionError:
                # One row may have no value in a branch only another row needs.
                computed = []
                for name in members:
                    computed.append((yield self._one(name, known)))
            computed = np.broadcast_to(np.asarray(computed), (len(members),))
            for name, number in zip(members, computed.tolist()):
                found[name] = number
        return np.array([found[name] for name in names])
