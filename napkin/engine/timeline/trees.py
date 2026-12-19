"""Deterministic reduction of a collection in creation order."""

import numpy as np


def pairwise_sum(values):
    """Sum adjacent pairs in a balanced tree, padding to a power of two with zeros.

    The grouping depends only on the current list. Each value participates in at most
    ceil(log2(n)) additions, even when the magnitudes differ by many orders of magnitude.
    """
    count = len(values)
    size = 1 << (count - 1).bit_length() if count else 1
    level = np.zeros(size)
    level[:count] = values
    while len(level) > 1:
        level = level[::2] + level[1::2]
    return float(level[0])
