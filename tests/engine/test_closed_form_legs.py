"""The closed form of local sharing holds flows with legs (`sharing.groups`).

A flow with legs meets a group in supply order through its one leg there: an empty store shares what
flows in among the legs that drain it, each leg within its flow's fraction of its request, as far as
the flow's legs allow (`sharing._fraction`). Its other legs carry the same fraction of their requests. The
closed form must give what the selection order gives (`sharing.general`), as for directed flows
(`test_closed_form_short.py`).

The networks are lines of tasks drawn from a seed: each task takes from the store before it and
completes into the store after it, through one leg between them or through two legs, and books its
hours in a tally. Some stores are empty, some legs have capacities, and a directed flow can drain a
store too. A task that drains one empty store and fills another is coupled across two groups: the
general form solves it.
"""

import math

import numpy as np
import pytest

from napkin.engine import sharing
from napkin.engine.timeline.network import DIRECT, DIRECTED, LEG, LEGS, Asked, Instant, Network

INF = math.inf


def line(seed):
    """(the network, what is asked, the lower flags) of a line of tasks drawn from `seed`."""
    rng = np.random.default_rng(seed)
    queues = int(rng.integers(1, 4))
    stores = [f'q{k}' for k in range(queues)] + ['hours']
    tally = queues
    flows, of, roles, kinds, source, sink, names = [], [], [], [], [], [], []
    requests, capacities = [], []

    def connect(flow, start, end, role, name):
        of.append(flow)
        roles.append(role)
        source.append(start)
        sink.append(end)
        names.append(name)
        asks = 0.0 if rng.random() < 0.08 else float(10 ** rng.uniform(-1, 1))
        requests.append(asks)
        capacities.append(INF if rng.random() < 0.7 else float(asks * rng.uniform(0.2, 1.5)))

    for k in range(queues + 1):
        flow = len(flows)
        flows.append(f'task{k}')
        kinds.append(LEGS)
        before = k - 1 if k > 0 else -1
        after = k if k < queues else -1
        if rng.random() < 0.5:
            connect(flow, before, after, LEG, f'task{k}.move')
        else:
            if before >= 0:
                connect(flow, before, -1, LEG, f'task{k}.take')
            if after >= 0:
                connect(flow, -1, after, LEG, f'task{k}.make')
        connect(flow, -1, tally, LEG, f'task{k}.hours')
    if rng.random() < 0.4:
        flow = len(flows)
        flows.append('spill')
        kinds.append(DIRECTED)
        connect(flow, int(rng.integers(queues)), -1, DIRECT, 'spill')
    network = Network(
        flows,
        stores,
        source,
        sink,
        {},
        np.zeros(len(source)),
        np.zeros(len(stores)),
        of=of,
        roles=np.array(roles),
        kinds=np.array(kinds),
        connections=names,
    )
    asked = Asked(
        np.array(requests),
        np.array(capacities),
        np.zeros((2, len(stores))),
        np.full((2, len(stores)), INF),
    )
    lower = np.array([rng.random() < 0.6 for _ in range(queues)] + [False])
    return network, asked, lower


def values(seed, general=False, monkeypatch=None):
    network, asked, lower = line(seed)
    if general:
        monkeypatch.setattr(sharing, 'groups', lambda part: None)
    instant = Instant(network, asked, lower, np.zeros(len(lower), dtype=bool))
    found = instant.values()
    if general:
        monkeypatch.undo()
    return found, instant.selected, network, asked, lower


@pytest.mark.parametrize(
    'first', [0, *[pytest.param(k, marks=pytest.mark.deep) for k in range(500, 5000, 500)]]
)
def test_the_closed_form_of_flows_with_legs_is_the_selection_order(first, monkeypatch):
    """500 lines from each `first`: the values of each with the closed form are those of the
    selection order alone, within the solver's tolerance, and every empty store passes on no more
    than flows in. Most lines with an empty store take the closed form."""
    closed = 0
    for seed in range(first, first + 500):
        short, selected, network, asked, lower = values(seed)
        whole, everything, *_ = values(seed, general=True, monkeypatch=monkeypatch)
        assert short == pytest.approx(whole, rel=1e-8, abs=1e-9), seed
        rates = network.carried(short, asked)
        for s in np.flatnonzero(lower):
            arriving = rates[network.ends[1].of(s)].sum()
            leaving = rates[network.ends[0].of(s)].sum()
            assert leaving <= arriving * (1 + 1e-12) + 1e-300, seed
        if lower.any() and everything:
            closed += selected < everything
    assert closed > 100


def test_a_task_between_two_empty_queues_takes_the_general_form():
    """A task that drains one empty queue and fills another is in a group and supplies a store at its
    lower bound: the order of the groups would need its fraction first, so the general form solves
    it, as before."""
    network = Network(
        ['a', 'b', 'c'],
        ['q0', 'q1'],
        [-1, 0, 1],
        [0, 1, -1],
        {},
        np.zeros(3),
        np.zeros(2),
        of=[0, 1, 2],
        roles=np.array([LEG, LEG, LEG]),
        kinds=np.array([LEGS, LEGS, LEGS]),
        connections=['a.make', 'b.move', 'c.take'],
    )
    asked = Asked(np.array([1.0, 2.0, 3.0]), np.full(3, INF), np.zeros((2, 2)), np.full((2, 2), INF))
    instant = Instant(network, asked, np.array([True, True]), np.array([False, False]))
    a, b, c = instant.values().tolist()
    assert instant.selected == 1
    assert (a, b * 2, c * 3) == pytest.approx((1.0, 1.0, 1.0))


def test_an_empty_queue_between_two_tasks_takes_the_closed_form():
    """The upstream task fills the empty queue at all that it asks; the downstream task takes what
    comes in, as a fraction of what it asks, and books its hours at that fraction."""
    network = Network(
        ['up', 'down'],
        ['queue', 'hours'],
        [-1, -1, 0, -1],
        [0, 1, -1, 1],
        {},
        np.zeros(4),
        np.zeros(2),
        of=[0, 0, 1, 1],
        roles=np.array([LEG, LEG, LEG, LEG]),
        kinds=np.array([LEGS, LEGS]),
        connections=['up.make', 'up.hours', 'down.take', 'down.hours'],
    )
    asked = Asked(np.array([1.0, 5.0, 4.0, 8.0]), np.full(4, INF), np.zeros((2, 2)), np.full((2, 2), INF))
    instant = Instant(network, asked, np.array([True, False]), np.array([False, False]))
    up, down = instant.values().tolist()
    assert instant.selected == 0
    assert (up, down) == (1.0, 0.25)
    assert network.carried(np.array([up, down]), asked).tolist() == [1.0, 5.0, 1.0, 2.0]
