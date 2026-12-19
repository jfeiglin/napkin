"""The order and error bound of the pairwise sum used by reductions."""

import math
import random

import pytest

from napkin.engine.timeline.trees import pairwise_sum


@pytest.mark.parametrize('count', [0, 1, 2, 3, 7, 8, 9, 100, 1023, 1024, 1025, 5000])
def test_the_total_is_the_sum_within_the_bound_of_a_pairwise_sum(count):
    choose = random.Random(count)
    values = [choose.uniform(-1, 1) * 10 ** choose.uniform(-6, 6) for _ in range(count)]
    total = pairwise_sum(values)
    exact = math.fsum(values)
    depth = max(1, math.ceil(math.log2(max(count, 2))))
    bound = 2.0**-53 * depth * math.fsum(abs(value) for value in values)
    assert abs(total - exact) <= bound

    # An independent scalar walk pins the historical addition order, including cancellation.
    layer = values + [0.0] * (2**depth - count)
    while len(layer) > 1:
        layer = [a + b for a, b in zip(layer[::2], layer[1::2], strict=True)]
    assert total.hex() == layer[0].hex()


def test_adjacent_pairs_keep_their_grouping_after_a_change_of_sign():
    values = [1e16, 1.0, -1e16, 1.0, 2.0]
    assert pairwise_sum(values) == 2.0
    values[1] = -1.0
    assert pairwise_sum(values) == 2.0
