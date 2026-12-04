"""What the continuous engine reads of a run besides its system.

A system (`timeline/component.Network`) is the fixed description of one connected set of stores and
flows. This module has two more things that the continuous engine reads of the run that holds it:

- the step cap of the run (`step_cap`), which the integration loop reads (`loop.Cap`);
- a `Context`, which the closed forms of a component read (`kernels`): the formulas at a time and a
  state (`environment`, in their order). A formula is evaluated by one generated program of them all;
  where that fails, each is evaluated where a rate reads it (`Formulas`), so a formula or a value of
  the run on a side that the rate does not take fails nothing (spec: a conditional evaluates only its
  selected side).

The time between two moments that the engine tells apart, to which it locates a crossing, is the
run's own: `Numerics.crossing` of its configuration, which a system holds as `cfg.crossing`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from ...core.errors import ExpressionError
from ...expressions import compile_program, evaluate


def step_cap(numerics):
    """The step cap of a run, in hours (`numerics.max_step`): the interval at which the integration
    loop reads the field and the conditions inside a long step (`loop.Cap`)."""
    cap = float(numerics.max_step)
    if not math.isfinite(cap) or cap <= 0:
        raise ValueError('the step cap must be a finite and positive time')
    return cap


class Context:
    """What the closed forms read of a run beside its system: the formulas that the rates read,
    evaluated at a time and a state.

    `formulas` are (name, node) in an order in which each formula comes after those that it reads.
    `values` are the inputs and the other values that do not move; `missing` are those that have no
    value, with the reason, which a rate that reads one fails with."""

    def __init__(self, states, values, formulas, units, missing=None):
        self.states = tuple(states)
        self.values = dict(values)
        self.missing = dict(missing or {})
        self.order = list(formulas)
        self._formulas = dict(self.order)
        self.units = units
        self._program = None

    def _compile(self, store):
        """The generated program that assigns the formulas in their order, with each input that no
        other name hides as a literal; False when it cannot be made, and the interpreter evaluates
        each formula."""
        hidden = set(self.states) | set(store) | {name for name, _ in self.order} | {'t'}
        constants = {name: value for name, value in self.values.items() if name not in hidden}
        try:
            return compile_program(self.order, [], constants=constants, units=self.units)
        except (SyntaxError, RecursionError, ValueError):
            return False

    def environment(self, t, y, store):
        """The values that a rate reads at time t and state y: the inputs, the store, the state and
        each formula, all of them from the generated program, or else each when it is read."""
        env = {**self.values, **dict(zip(self.states, map(float, y))), **store, 't': float(t)}
        if self._program is None:
            self._program = self._compile(store)
        if self._program:
            try:
                self._program(env, self.units)
                return env
            except (ArithmeticError, ValueError, TypeError, KeyError):
                # A formula on a side that no rate takes may fail: each is evaluated where it is read.
                env = {**self.values, **dict(zip(self.states, map(float, y))), **store, 't': float(t)}
        return Formulas(env, self._formulas, self.missing, self.units)


class Formulas(Mapping):
    """The values that a rate reads (`env`), with each formula evaluated when it is first read and
    then kept; a value that the run has none of (`missing`) raises its reason where it is read."""

    def __init__(self, env, formulas, missing, units):
        self.env, self.formulas, self.missing, self.units = env, formulas, missing, units

    def __getitem__(self, name):
        if name in self.env:
            return self.env[name]
        if name in self.formulas:
            found = self.env[name] = evaluate(self.formulas[name], self, self.units)
            return found
        if name in self.missing:
            raise ExpressionError(self.missing[name])
        raise KeyError(name)

    def __contains__(self, name):
        return name in self.env or name in self.formulas or name in self.missing

    def __iter__(self):
        # The names that have values: a value that has none is no name that a proof may take.
        return iter({*self.env, *self.formulas})

    def __len__(self):
        return len({*self.env, *self.formulas})
