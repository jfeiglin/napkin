"""Small, typed expression language. Values execute in canonical units; no eval.

Each entry takes an expression as its node (`core/expr.py`), or a number or a yes/no, which is the
constant that it is. A text is a `TypeError`: the engine reads no text of an expression."""

from __future__ import annotations

import math

from .core import evaluation, expr
from .core.errors import ExpressionError
from .core.units import BOOLEAN, NUMBER, STRING, ZERO, Unit, UnitRegistry, UnitSystem

__all__ = [
    'BOOLEAN',
    'NUMBER',
    'STRING',
    'ZERO',
    'ExpressionError',
    'Unit',
    'UnitRegistry',
    'UnitSystem',
    'compile_program',
    'evaluate',
    'names_in',
]

# What an entry says of a source that is no node and no number.
TEXT = 'an expression is a node or a number'


def _no_text(source):
    """Raise the TypeError of a text."""
    if isinstance(source, str):
        raise TypeError(TEXT)


def _number(source):
    """Whether a source is a number or a yes/no, which is the constant that it is."""
    return isinstance(source, (bool, int, float))


def _node(source):
    """The node of a source of a program: a number is the constant that it is."""
    _no_text(source)
    if isinstance(source, expr.Node):
        return source
    if _number(source):
        if not isinstance(source, bool) and not math.isfinite(source):
            raise ExpressionError('Nonfinite literal')
        return expr.const(source)
    raise TypeError(f'{TEXT}, not {type(source).__name__}')


def compile_program(
    assignments,
    outputs,
    *,
    constants=None,
    units=None,
    read=None,
    arguments=('E', 'R'),
    write=True,
    lean=False,
):
    """`evaluation.program` for sources that are nodes or numbers: a straight-line program
    `program(*arguments)` that assigns each named source of `assignments` in order, then returns the
    tuple of `outputs`, with the semantics of evaluating each source in turn (`evaluate`)."""
    return evaluation.program(
        ((name, _node(source)) for name, source in assignments),
        (_node(source) for source in outputs),
        constants=constants,
        units=units,
        read=read,
        arguments=arguments,
        write=write,
        lean=lean,
    )


def names_in(source):
    """The names that an expression reads: a node, or a number (which reads none)."""
    if isinstance(source, expr.Node):
        return expr.names(source)
    if _number(source):
        return frozenset()
    _no_text(source)
    raise TypeError(f'{TEXT}, not {type(source).__name__}')


def evaluate(source, environment, units):
    """The value of an expression in an environment: a node, or a number (which is its own value).
    Each failure is an ExpressionError that names the expression."""
    _no_text(source)
    if _number(source):
        if isinstance(source, (float, int)) and not math.isfinite(source):
            raise ExpressionError('Nonfinite literal')
        return source
    if not isinstance(source, expr.Node):
        raise ExpressionError(f'{source!r}: {TEXT}, not {type(source).__name__}')
    registry = units if isinstance(units, UnitRegistry) else UnitSystem(units)
    return evaluation.checked_value(source, environment, registry)
