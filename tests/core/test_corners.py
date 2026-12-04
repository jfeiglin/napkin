"""Where an operation is not smooth is data of its contract (`ops.Operation.kinks` and `switches`), and
the lists of the engine are that data.

Two modules of the engine still name the functions with corners themselves: the integrator
(`continuous/integrate.switch_pairs`, the pairs whose order selects a piece) and the fit of a record
(`timeline/record._layers`, the corners that a fit finds first). Until they read the data, these
tests hold them to it: a new operation with a corner fails here, and is not fitted as smooth in
silence.
"""

import pytest

from napkin.core import expr, ops
from napkin.engine.continuous import integrate
from napkin.engine.timeline import record


def arguments(name):
    """Nodes of the arguments of one operation: references, with the written name of a unit for `q`."""
    operation = ops.OPERATIONS[name]
    args = [expr.ref(n) for n in ('x', 'y', 'z')[: operation.arity or 3]]
    return [args[0], expr.const('h')] if name == 'q' else args


def applied(name, args):
    """The node of one operation on some nodes."""
    if name in expr.COMPARE.values():
        return expr.compare([name], args)
    if name in ('and', 'or'):
        return expr.boolean(name, args)
    if name == 'if':
        return expr.if_else(*args)
    if name in ('neg', 'pos', 'not'):
        return expr.unary(name, *args)
    if name in ('add', 'sub', 'mul', 'div', 'pow'):
        return expr.binary(name, *args)
    return expr.call(name, args)


def switches(name, args):
    operation = ops.OPERATIONS[name]
    return () if operation.switches is None else tuple(operation.switches(*args))


def test_the_kind_of_each_kink_is_data_and_only_the_pieces_and_the_orders_have_switches():
    for name, operation in ops.OPERATIONS.items():
        assert operation.kinks in ops.KINKS, name
        if operation.kinks == 'corner':
            assert operation.switches is not None and operation.active is not None, name
        if operation.kinks in ('smooth', 'choice', 'edge') or operation.units == 'condition':
            assert operation.switches is None, name


@pytest.mark.parametrize('name', sorted(ops.OPERATIONS))
def test_the_pairs_that_the_integrator_switches_on_are_the_switches_of_each_operation(name):
    args = arguments(name)
    assert tuple(integrate.switch_pairs(applied(name, args))) == switches(name, args)


@pytest.mark.parametrize('name', sorted(ops.OPERATIONS))
def test_the_corners_that_a_fit_finds_first_are_those_of_each_operation_with_a_corner(name):
    args = arguments(name)
    corners = switches(name, args) if ops.OPERATIONS[name].kinks == 'corner' else ()
    assert record._layers(applied(name, args)) == integrate.switch_layers(corners, {})
