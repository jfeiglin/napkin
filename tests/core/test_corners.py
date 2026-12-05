"""Where an operation is not smooth is data of its contract (`ops.Operation.kinks` and `switches`). The
engine reads it (`continuous/integrate.switch_pairs`, `corners` and `steps`) and keeps no list of its
own: the kinds of kinks and the switches must agree, so that each reader finds what it needs."""

from napkin.core import ops


def test_the_kind_of_each_kink_is_data_and_only_the_pieces_and_the_orders_have_switches():
    for name, operation in ops.OPERATIONS.items():
        assert operation.kinks in ops.KINKS, name
        if operation.kinks == 'corner':
            assert operation.switches is not None and operation.active is not None, name
        if operation.kinks in ('smooth', 'choice', 'edge') or operation.units == 'condition':
            assert operation.switches is None, name
