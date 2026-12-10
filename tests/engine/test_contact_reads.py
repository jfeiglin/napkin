"""What one contact search of a condition reads (`Triggers._contact`).

The search of the first time at which a comparison of values on curves changes halves the window of
its sets, piece by piece (`locate.first_change`). At each time it reads the difference of the two
sides, and for a comparison with a band it reads the band there, which is made from the same two
sides. For each piece it asks each way for the motion of its part of the difference.

- Each side was read again for the band, and again where a root was tested against the band: up to
  four reads of one side at one time. The search now reads a side one time at a time
  (`triggers._Asked`).
- A way prepared the motion of its part again for each piece: the rows of its stores and their
  weights, and the weighted form of the step. A search now asks a way one time
  (`Way.motion(weights)` gives the function of a piece), the form of a dense output is made one
  time (`continuous/dense.py`), and a piece runs its arithmetic only.
- The weights of a side were made again for each side that reads them. They are kept from one
  moment to the next with their time (`Triggers._weights`), and each caller gets its own table.
- The search of an assertion made the nodes of its edges again at each prediction, because nothing
  held them (`core/expr.py`). The run keeps them (`Triggers._edges`), so what the engine keeps by
  node finds them again.

The three methods that move, each on a small program with a trigger on a store on a curve.
"""

import collections
import gc
import weakref
from dataclasses import replace

import pytest

from napkin.engine.continuous import dense
from napkin.engine.timeline import Plan, Run, triggers
from napkin.engine.timeline.triggers import Triggers
from napkin.engine.timeline.ways import WAYS
from napkin.model.compile import compile_text

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
TANKS = """scenario "Two tanks"
    horizon 6 h
yard:
    a: L = 10 L in [0,]
    b: L = 1 L in [0,]
    seen: L = 0 L
    flow ab: this.a -> this.b
        request = formula(this.a / (5 h))
    flow out: this.b -> SINK
        request = formula(this.b / (2 h))
    low = event():
        when this.a <= 5 L:
            this.low.start()
        after 0 h:
            this.seen = this.a
    assert this.b <= this.a
"""
SOLVED = """scenario "A solver"
    horizon 6 h
yard:
    a: L = 10 L in [0, 20]
    seen: L = 0 L
    flow out: this.a -> SINK
        request = 4 L/h
    plan = solver:
        solve_for:
            this.out.actual_rate
        constraints:
            this.out.actual_rate <= this.a / (2 h)
    low = event():
        when this.a <= 5 L:
            this.low.start()
        after 0 h:
            this.seen = this.a
"""
CASES = {'sparse': TANKS, 'component': TANKS, 'moving_declared': SOLVED}


def machine(method):
    model = compile_text(CASES[method], UNITS)
    return Run(Plan.of(model.program, replace(model.configuration, method=method)))


@pytest.fixture
def searches(monkeypatch):
    """One entry for each contact search of the run that follows, in their order: how many times it
    read each of its two sides at each time (`sides`), how many times it asked a way for a motion
    (`asked`), how many times it made the form of each dense output (`forms`), and how many pieces it
    asked the motion of (`pieces`)."""
    found, depth, alive = [], [0], []
    contact, side = Triggers._contact, Triggers.side

    def counted_contact(self, left, op, right, *args, **kwargs):
        depth[0] += 1
        if depth[0] == 1:
            found.append(
                {
                    'of': (left, right),
                    'sides': collections.Counter(),
                    'asked': 0,
                    'forms': collections.Counter(),
                    'pieces': 0,
                }
            )
        try:
            return contact(self, left, op, right, *args, **kwargs)
        finally:
            depth[0] -= 1

    def counted_side(self, node, t):
        if depth[0] and any(node is each for each in found[-1]['of']):
            found[-1]['sides'][node is found[-1]['of'][0], float(t)] += 1
        return side(self, node, t)

    def counted_form(original):
        def form(output, *rest):
            if depth[0]:
                alive.append(output)  # so that no later output takes its identity
                found[-1]['forms'][id(output)] += 1
            return original(output, *rest)

        return form

    monkeypatch.setattr(Triggers, '_contact', counted_contact)
    monkeypatch.setattr(Triggers, 'side', counted_side)
    for name in ('of_step', 'of_exponential'):
        monkeypatch.setattr(dense, name, counted_form(getattr(dense, name)))
    for cls in {each for way in WAYS.values() for each in way.__mro__ if 'motion' in vars(each)}:
        if not getattr(vars(cls)['motion'], '__isabstractmethod__', False):
            monkeypatch.setattr(cls, 'motion', _counted_motion(vars(cls)['motion'], found, depth))
    return found


def _counted_motion(original, found, depth):
    """`Way.motion` of a class, which counts for the search in progress each motion that a way
    prepares (`asked`) and each piece whose motion the search asks for (`pieces`)."""

    def motion(self, weights, *piece):
        if piece:  # a way that makes the motion of one piece at each call
            if depth[0]:
                found[-1]['asked'] += 1
                found[-1]['pieces'] += 1
            return original(self, weights, *piece)
        over = original(self, weights)
        if not depth[0]:
            return over
        entry = found[-1]
        entry['asked'] += 1

        def counted(start, end):
            entry['pieces'] += 1
            return over(start, end)

        return counted

    return motion


@pytest.mark.parametrize('method', sorted(CASES))
def test_a_contact_search_reads_each_side_one_time_at_each_time(method, searches):
    record = machine(method).run()
    assert record.failure is None and len(record.entries('fire')) == 1
    # A search reads its sides at more times than its two ends, and each side one time at a time.
    assert max(len(search['sides']) for search in searches) > 4
    assert max(max(search['sides'].values(), default=0) for search in searches) == 1


@pytest.mark.parametrize('method', sorted(CASES))
def test_a_way_prepares_the_motion_of_its_part_one_time_for_a_search(method, searches):
    record = machine(method).run()
    assert record.failure is None
    # One set moves in each program: a search asks its way one time, and makes the form of each
    # dense output one time, for more pieces than forms.
    assert max(search['asked'] for search in searches) == 1
    assert max(max(search['forms'].values(), default=0) for search in searches) == 1
    assert sum(search['pieces'] for search in searches) > sum(len(search['forms']) for search in searches) > 0


def test_the_weights_of_a_side_are_made_one_time_between_two_moments(monkeypatch):
    run = machine('component')
    run.run()
    reader = run.triggers
    node = next(node for key, node in reader.watched() if key[0] != 'assert').operands[0]
    moving = reader.moving_reads(node)
    assert moving == {'yard.a'}
    made, form = [], triggers._form

    def counted(*args, **kwargs):
        made.append(args[0])
        return form(*args, **kwargs)

    monkeypatch.setattr(triggers, '_form', counted)
    reader.analysis = {}  # as from the end of a moment (`predict_all`)
    first = reader._weights(node, moving, run.now)
    assert first == {'yard.a': 1.0}
    first['yard.a'] = 7.0  # a caller changes its own table
    assert reader._weights(node, moving, run.now) == {'yard.a': 1.0}
    assert len(made) == 1
    reader.analysis = None  # inside a moment, which can change what a weight reads
    assert reader._weights(node, moving, run.now) == {'yard.a': 1.0}
    assert len(made) == 2


def test_the_search_of_an_assertion_keeps_the_nodes_of_its_edges(monkeypatch):
    """The two sides of the assertion `b <= a` move, so the band of its edge turns with them, and the
    search reads the edge as comparisons of nodes that it derives from the two sides
    (`Triggers._assertion_contact`). A node that nothing holds is made again when it is asked again
    (`core/expr.py`), so the run holds them: the nodes of one prediction are alive at the next one."""
    predictions, alive = [], []
    contact, predict_all = Triggers._contact, Triggers.predict_all

    def kept(self, left, op, right, *args, **kwargs):
        if kwargs.get('zero_band'):
            predictions[-1] += [weakref.ref(left), weakref.ref(right)]
        return contact(self, left, op, right, *args, **kwargs)

    def counted(self):
        gc.collect()
        alive.append([node() is not None for nodes in predictions for node in nodes])
        predictions.append([])
        return predict_all(self)

    monkeypatch.setattr(Triggers, '_contact', kept)
    monkeypatch.setattr(Triggers, 'predict_all', counted)
    record = machine('component').run()
    assert record.failure is None
    assert len([nodes for nodes in predictions if nodes]) >= 2
    assert alive[-1] and all(alive[-1])


def test_a_motion_has_no_dictionary_and_adds_as_before():
    one = dense.Motion(1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
    assert not hasattr(one, '__dict__')
    assert one + dense.line(2.0, -1.0, 3.0) == dense.Motion(3.0, 1.0, 3.0, 7.0, 7.0, 6.0, 3.0)
    with pytest.raises(AttributeError):
        one.value = 0.0
