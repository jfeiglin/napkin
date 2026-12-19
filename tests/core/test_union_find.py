"""The connected sets of the program checker and the run."""

import numpy as np
import pytest

from napkin.core.union_find import UnionFind


def test_first_use_and_the_representative_of_the_right_set():
    sets = UnionFind()
    solver, store = ('solver', 0), ('store', 's')
    assert sets.find('alone') == 'alone'
    assert sets.join(solver, 'flow')
    assert sets.join(store, 'second')
    assert sets.join(solver, store)
    assert not sets.join('second', 'flow')
    assert not sets.join(solver, solver)
    assert list(sets) == ['alone', 'flow', solver, 'second', store]
    assert [sets.find(x) for x in sets] == ['alone'] + ['second'] * 4


def test_named_members_are_fixed_and_stay_in_order():
    sets = UnionFind(iter(['b', 'a', 'c']))
    sets.join('b', 'c')
    with pytest.raises(KeyError):
        sets.find('unknown')
    assert list(sets) == ['b', 'a', 'c']
    assert [sets.find(x) for x in sets] == ['c', 'a', 'c']


def test_a_long_dense_chain_needs_no_recursion():
    size = 5000
    sets = UnionFind(size)
    for k in range(size - 1):
        assert sets.join(k, k + 1)
    assert sets.find(0) == size - 1
    assert not sets.join(size - 1, 0)
    assert list(sets) == list(range(size))
    assert all(sets.find(k) == size - 1 for k in sets)
    with pytest.raises(IndexError):
        sets.find(size)


def test_excluding_a_representative_keeps_the_group_and_the_order_of_its_other_members():
    sets = UnionFind(6)
    sets.join(1, 0)
    sets.join(2, 5)
    sets.join(3, 0)
    assert sets.groups(exclude={0, 4}) == [[1, 3], [2, 5]]
    assert sets.groups() == [[0, 1, 3], [2, 5], [4]]


def test_numpy_sizes_use_dense_indices_and_numpy_members_keep_their_names():
    sets = UnionFind(np.int64(3))
    sets.join(2, 0)
    assert sets.groups() == [[0, 2], [1]]
    assert UnionFind(np.array([5, 3])).groups() == [[5], [3]]
