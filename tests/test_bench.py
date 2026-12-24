"""The benchmark harness (`tools/bench/`), on synthetic models and made-up profiles.

Each family compiles and runs at its smallest size, a seed gives one program, and some families are what
their docstrings say, read from the program and the record: parts that read only themselves, a guard that
reads every member, a compartment with a closed form, tanks drained to their bound, a rest on a switch,
and flows that come and go. The closed forms are worked by hand. The attribution of a profile puts each
function in the group of its file, a factorization of C in the linear algebra, moves the time of a
helper to its callers, and keeps the whole. A workload that fails is a record, and the harness goes
on. The document has its slots and goes through JSON. The catalogue is found by its locator and is
opt-in. No test judges a duration: the times are only recorded.
"""

import cProfile
import inspect
import json
import math
import re
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import napkin
from napkin import expressions
from tools import catalogue
from tools.bench import families, measure
from tools.bench.__main__ import main
from tools.bench.workloads import ALL, Workload, workloads

ROOT = catalogue.ROOT


@pytest.fixture(scope='module')
def made(tmp_path_factory):
    """`made(family, n)`: the compiled model of a family at a size and the record of its default run,
    each made once for the module."""
    folder, found = tmp_path_factory.mktemp('families'), {}

    def make(family, n):
        if (family, n) not in found:
            model = napkin.load_scenario(families.write(family, n, folder))
            found[family, n] = (model, napkin.run(model.program, model.configuration))
        return found[family, n]

    return make


def at(made, family, n, paths, times):
    """The values of paths of a family's run at times ([path][time])."""
    model, record = made(family, n)
    return [reading.values for reading in napkin.read(record, model.program, paths, times)]


def reads(made, family, n, path):
    """The origins of the parts that a value of a family's run can read (its evidence trail)."""
    model, record = made(family, n)
    found = napkin.report(record, model.program, model.configuration, [path], [0], table=model.table)
    return {used.origin for used in found.values[0].trail}


# --- The families ---------------------------------------------------------------------------------


@pytest.mark.parametrize('family', list(families.FAMILIES))
def test_each_family_compiles_and_its_run_reaches_its_horizon_at_its_smallest_size(family, made):
    model, record = made(family, 1)
    assert record.failure is None, record.failure
    assert record.manifest.horizon == model.configuration.request.horizon > 0
    assert 'It stresses' in families.FAMILIES[family].stresses


def test_a_family_has_no_size_below_one(tmp_path):
    for n in (0, -1, 1.5, True):
        with pytest.raises(ValueError):
            families.write('events', n, tmp_path)
    with pytest.raises(KeyError):
        families.write('no_such_family', 1, tmp_path)


@pytest.mark.parametrize('family', list(families.FAMILIES))
def test_a_seed_gives_one_program_and_another_seed_another_one(family):
    found = families.FAMILIES[family]
    assert found.package(4) == found.package(4)
    assert found.package(4, seed=1) != found.package(4, seed=2)


def test_a_larger_program_starts_with_the_members_of_a_smaller_one():
    small, large = (families.FAMILIES['independent'].package(n)['cells.csv'] for n in (3, 9))
    assert large.startswith(small)


def test_the_parts_of_independent_read_only_themselves(made):
    """The rows of the table have no names, so the parts are counted through one whole: what the program
    says of a cell reads `this` and the time, and no collection."""
    model, _ = made('independent', 3)
    template = model.program.template('Cell')
    assert len(template.members) == 3
    names = {name for flow in template.flows for name, _ in flow.request.expr.reads}
    assert names and all(name.startswith('this.') for name in names)


def test_the_guard_of_members_counts_every_flag_and_fires_with_the_last(made):
    _, record = made('members', 3)
    rows = families.FAMILIES['members'].package(3)['cells.csv'].splitlines()[1:]
    dues = [float(row.split(',')[0]) for row in rows]
    raised = [
        float(entry.t) for entry in record.trace if (entry.kind, entry.part) == ('start', 'Cell.raise_flag')
    ]
    assert raised == pytest.approx(sorted(dues))
    (sound,) = [entry for entry in record.trace if (entry.kind, entry.part) == ('start', 'watch.sound')]
    assert float(sound.t) == pytest.approx(max(dues))
    assert at(made, 'members', 3, ['watch.alarm'], [0, 100]) == [(False, True)]


def test_one_compartment_drains_in_closed_form(made):
    """The rate is the content over a time of 5 to 20 h, a: the content is e^(-t / a) L."""
    text = families.FAMILIES['compartments'].package(1)['model.scn']
    pace = float(re.search(r'this\.c0 / \(([0-9.]+) h\)', text)[1])
    ((c0,),) = at(made, 'compartments', 1, ['chain.c0'], [10])
    assert c0 == pytest.approx(math.exp(-10 / pace), rel=1e-7)


def test_each_tank_of_sharing_ends_on_its_bound_and_serves_its_inflow(made):
    """The two tanks hold and get the same and serve at the same cap, so they are empty at the same time,
    and from then each serves what comes in: the first one in proportion, the second one its first user
    first."""
    paths = [
        f'{tank}.{path}' for tank in ('fair', 'ranked') for path in ('water', 'water.outflow.actual_rate')
    ]
    fair, fair_out, ranked, ranked_out = at(made, 'sharing', 3, paths, [5, 47])
    assert fair == pytest.approx(ranked) and fair[0] > 1 and fair[1] == pytest.approx(0, abs=1e-6)
    (inflow,) = at(made, 'sharing', 3, ['fair.fill.actual_rate'], [47])
    assert (fair_out[1], ranked_out[1]) == pytest.approx((inflow[0], inflow[0]))
    first, last = at(made, 'sharing', 3, ['ranked.use_0.actual_rate', 'ranked.use_2.actual_rate'], [47])
    assert first[0] > 0 and last[0] == pytest.approx(0, abs=1e-9)


def test_the_level_of_rest_lies_on_its_mark(made):
    warm, mark = at(made, 'rest', 40, ['room.warm', 'room.mark'], [20, 35])
    assert warm == pytest.approx(mark, rel=1e-6)


def test_each_occurrence_of_structure_brings_two_flows_and_takes_them_away(made):
    """Every occurrence has gone 5 h after the last start: only the two flows of the tank are left."""
    _, record = made('structure', 3)
    starts = [entry for entry in record.trace if (entry.kind, entry.part) == ('start', 'tank.trip')]
    assert len(starts) == 3
    assert at(made, 'structure', 3, ['tank.active_trips'], [1.2, 6.4]) == [(2, 0)]


# --- Where the time goes ----------------------------------------------------------------------------


def entry(seconds, callers=None):
    """One function of made-up statistics, in the shape of `pstats.Stats(…).stats`: its own seconds,
    and its callers as {caller: its own seconds under that caller}."""
    callers = {caller: (1, 1, under, under) for caller, under in (callers or {}).items()}
    return (1, 1, seconds, seconds, callers)


PLACES = {
    'analysis': [
        '/x/napkin/model/compile.py',
        '/x/napkin/model/language/parse.py',
        '/x/napkin/program/proofs.py',
    ],
    'expressions': [
        '<string>',
        '<expression>',
        '/x/napkin/core/evaluation.py',
        '/x/napkin/engine/timeline/reads.py',
    ],
    'field': [
        '/x/napkin/engine/allocation.py',
        '/x/napkin/engine/solve/fair.py',
        '/x/napkin/engine/solve/highs.py',
        '/x/napkin/engine/timeline/network.py',
        '/x/napkin/engine/timeline/declared.py',
    ],
    'solver': [
        '/x/napkin/engine/continuous/integrate.py',
        '/x/napkin/engine/timeline/sparse.py',
        '/lib/site-packages/scipy/integrate/_ivp/radau.py',
    ],
    'linear_algebra': [
        '/lib/site-packages/scipy/sparse/linalg/_dsolve/linsolve.py',
        '/lib/site-packages/scipy/linalg/_decomp_lu.py',
        '/lib/site-packages/numpy/linalg/_linalg.py',
    ],
    'scheduler': [
        '/x/napkin/engine/timeline/run.py',
        '/x/napkin/engine/timeline/way.py',
        '/x/napkin/engine/timeline/moment.py',
    ],
    'reporting': ['/x/napkin/engine/reports.py'],
    'other': [
        '/x/napkin/engine/session_notes.py',
        '/usr/lib/python3/copy.py',
        '/elsewhere/continuous/fields.py',
        '/x/napkin/model_notes.py',
        '/x/tools/scheduler.py',
    ],
}


def test_each_function_of_a_made_up_profile_lands_in_the_group_of_its_file():
    stats, expected = {}, dict.fromkeys(measure.GROUPS, 0.0)
    for group, files in PLACES.items():
        for file in files:
            seconds = float(len(stats) + 1)  # each function has its own time, so a swap shows
            stats[file, 10, 'work'] = entry(seconds)
            expected[group] += seconds
            assert measure.group_of((file, 10, 'work')) == group
    assert set(PLACES) == set(measure.GROUPS)
    found = measure.attribution(stats)
    assert set(found['groups']) == set(measure.GROUPS)
    for group in measure.GROUPS:
        assert found['groups'][group]['own_seconds'] == pytest.approx(expected[group])
        assert found['groups'][group]['seconds'] == pytest.approx(expected[group])
    assert found['seconds'] == pytest.approx(sum(expected.values()))
    assert sum(item['share'] for item in found['groups'].values()) == pytest.approx(1)
    assert measure.attribution({})['seconds'] == 0


def test_the_expression_file_is_split_between_analysis_and_evaluation():
    file = '/x/napkin/expressions.py'
    for name in measure.ANALYSIS:
        assert measure.group_of((file, 1, name)) == 'analysis'
    assert measure.group_of((file, 1, '_evaluate')) == 'expressions'
    # The typed nodes, the contracts of the operations, the units and the intervals are analysis; the
    # code of a value is not.
    for name in ('expr', 'ops', 'units', 'intervals'):
        assert measure.group_of((f'/x/napkin/core/{name}.py', 1, 'read')) == 'analysis'
    assert measure.group_of(('/x/napkin/core/evaluation.py', 1, 'function')) == 'expressions'
    # A function inside an analysis function has another name: its place in the file says it. The file
    # here is a small one with an analysis function and an evaluation function.
    inside = (
        'def names_in(source):\n'
        '    def walk(node):\n'
        '        return node\n'
        '\n'
        'def evaluate():\n'
        '    def value():\n'
        '        return 0\n'
    )
    spans = measure.analysis_spans(inside)
    assert spans == ((1, 3),)
    assert measure.group_of((file, 3, 'walk'), spans) == 'analysis'
    assert measure.group_of((file, 3, 'walk')) == 'expressions'
    assert measure.group_of((file, 7, 'value'), spans) == 'expressions'
    # Each analysis function and class at the top of the real file has a span.
    source = Path(expressions.__file__).read_text(encoding='utf-8')
    spans = measure.analysis_spans(source)
    assert len(spans) == len(set(measure.ANALYSIS) & set(dir(expressions)))
    evaluation = inspect.getsourcelines(expressions.evaluate)[1]
    assert measure.group_of((file, evaluation + 1, 'some_inner_name'), spans) == 'expressions'


def test_a_helper_gives_its_time_to_the_functions_that_call_it():
    field = ('/x/napkin/engine/timeline/network.py', 5, 'rates')
    scheduler = ('/x/napkin/engine/timeline/run.py', 7, 'settle')
    resolve = ('/x/napkin/model/model.py', 9, 'resolve')
    built_in = ('~', 0, '<built-in method builtins.sum>')
    wrapper = ('/lib/site-packages/numpy/_core/fromnumeric.py', 3, 'any')
    copy, copy_dict = (
        ('/usr/lib/python3/copy.py', 1, 'deepcopy'),
        ('/usr/lib/python3/copy.py', 2, '_deepcopy_dict'),
    )
    alone = ('/usr/lib/python3/json.py', 4, 'loads')
    stats = {
        field: entry(2.0),
        scheduler: entry(1.0),
        resolve: entry(0.5),
        # A function of C under two groups: three parts of four under the field.
        built_in: entry(4.0, {field: 3.0, scheduler: 1.0}),
        # A library function that the function of C calls: its time goes on to the same callers.
        wrapper: entry(8.0, {built_in: 8.0}),
        # A recursive copy: almost every call of each comes from the other, and one from `resolve`.
        copy: entry(16.0, {resolve: 0.001, copy_dict: 15.999, copy: 5.0}),
        copy_dict: entry(32.0, {copy: 32.0}),
        alone: entry(64.0),
    }
    found = measure.attribution(stats)['groups']
    assert found['field']['seconds'] == pytest.approx(2 + 0.75 * (4 + 8))
    assert found['scheduler']['seconds'] == pytest.approx(1 + 0.25 * (4 + 8))
    assert found['analysis']['seconds'] == pytest.approx(0.5 + 16 + 32)
    assert found['other']['seconds'] == pytest.approx(64)
    assert sum(item['seconds'] for item in found.values()) == pytest.approx(
        sum(item[2] for item in stats.values())
    )
    # The time by the file alone stays apart: the helpers are functions of no group.
    assert found['field']['own_seconds'] == 2 and found['analysis']['own_seconds'] == 0.5
    assert found['other']['own_seconds'] == 4 + 8 + 16 + 32 + 64
    # A helper that the statistics give calls but no time under its callers goes by the calls.
    counted = {
        field: entry(1.0),
        built_in: (4, 4, 2.0, 2.0, {field: (3, 3, 0.0, 0.0), scheduler: (1, 1, 0.0, 0.0)}),
    }
    assert measure.attribution(counted)['groups']['field']['seconds'] == pytest.approx(1 + 0.75 * 2)


def test_a_factorization_of_c_is_linear_algebra_whatever_calls_it():
    """The solver calls the factorization and the solves of SuperLU from its own file. Their time is
    linear algebra, and another function of C that the solver calls stays a helper of the solver."""
    radau = ('/lib/site-packages/scipy/integrate/_ivp/radau.py', 3, 'solve_collocation_system')
    factor = ('~', 0, '<built-in method scipy.sparse.linalg._dsolve._superlu.gstrf>')
    solve = ('~', 0, "<method 'solve' of 'SuperLU' objects>")
    dot = ('~', 0, "<method 'dot' of 'numpy.ndarray' objects>")
    for function in (factor, solve):
        assert measure.group_of(function) == 'linear_algebra'
    assert measure.group_of(dot) == 'other'
    stats = {
        radau: entry(1.0),
        factor: entry(2.0, {radau: 2.0}),
        solve: entry(4.0, {radau: 4.0}),
        dot: entry(8.0, {radau: 8.0}),
    }
    found = measure.attribution(stats)['groups']
    assert found['linear_algebra']['seconds'] == pytest.approx(2 + 4)
    assert found['solver']['seconds'] == pytest.approx(1 + 8)
    assert found['linear_algebra']['own_seconds'] == pytest.approx(2 + 4)


def test_the_statistics_of_a_profile_add_up_functions_that_share_a_key():
    """The functions that the engine generates share a file name, a line and a name. `pstats` keeps one
    of them."""
    functions = []
    for factor in (2, 3):
        functions.append(eval(compile(f'\nlambda x: len(x) * {factor}', '<expression>', 'eval')))

    def work():
        return [functions[0]('ab') for _ in range(3)] + [functions[1]('ab') for _ in range(5)]

    profile = cProfile.Profile()
    profile.enable()
    work()
    profile.disable()
    key = ('<expression>', 2, '<lambda>')
    stats = measure.profile_stats(profile)
    assert stats[key][1] == 8 and stats[key][0] == 8
    (length,) = [function for function in stats if function[0] == '~' and 'len' in function[2]]
    assert stats[length][1] == 8 and stats[length][4][key][0] == 8
    (caller,) = stats[key][4]
    assert caller[2] == 'work' and stats[key][4][caller][0] == 8
    assert measure.group_of(key) == 'expressions'
    assert measure.attribution(stats)['seconds'] == pytest.approx(sum(item[2] for item in stats.values()))


def test_a_function_that_the_profiler_gives_no_entry_of_its_own_keeps_its_time():
    """The profiler can list a function only under its caller. Its time still counts, to its group."""
    from types import SimpleNamespace as Entry

    def code(file, line, name):
        return SimpleNamespace(co_filename=file, co_firstlineno=line, co_name=name)

    field = code('/x/napkin/engine/timeline/network.py', 10, 'rates')
    lost = code('/x/napkin/engine/timeline/network.py', 352, 'solve_it')
    helper = code('/x/site-packages/library.py', 5, 'helper')
    call = Entry(code=lost, callcount=3, reccallcount=0, inlinetime=2.0, totaltime=2.5, calls=None)
    entries = [
        Entry(code=field, callcount=1, reccallcount=0, inlinetime=1.0, totaltime=3.5, calls=[call]),
        # `solve_it` has no entry of its own; the helper that it calls has one, with no caller listed.
        Entry(code=helper, callcount=3, reccallcount=0, inlinetime=0.5, totaltime=0.5, calls=None),
    ]
    stats = measure.profile_stats(SimpleNamespace(getstats=lambda: entries))
    key = ('/x/napkin/engine/timeline/network.py', 352, 'solve_it')
    assert stats[key][:4] == (3, 3, 2.0, 2.5)
    assert stats[key][4] == {('/x/napkin/engine/timeline/network.py', 10, 'rates'): (3, 3, 2.0, 2.5)}
    found = measure.attribution(stats)
    assert found['seconds'] == pytest.approx(3.5)
    assert found['groups']['field']['own_seconds'] == pytest.approx(3.0)


# --- The harness ------------------------------------------------------------------------------------

# A model that compiles and whose run stops: a move of 9 L from 8 L at 1 h.
STOPS = """scenario "A run that stops"
    summary "A move takes more than the tank holds."
    horizon 10 h
    scope "Nothing: the model is synthetic."

tank:
    "The tank."
    water: L = 8 L in [0 L,] @shape
    out: L = 0 L in [0 L,] @shape
    take = event():
        after 1 h:
            move 9 L from this.water to this.out

tank.take.start()

record shape: assumption "A synthetic model of the benchmark, with no source."
"""
BROKEN = STOPS.replace('to this.out', 'to this.nothing_declared')


@pytest.fixture(scope='module')
def records(tmp_path_factory):
    """The records of three workloads, measured in this process: a model that does not compile, a model
    whose run stops, and a model that runs."""
    folder = tmp_path_factory.mktemp('harness')
    selected = []
    for name, text in (('broken', BROKEN), ('stops', STOPS)):
        path = folder / name / 'model.scn'
        path.parent.mkdir()
        path.write_text(text, encoding='utf-8')
        (path.parent / 'units.json').write_text(json.dumps(families.UNITS), encoding='utf-8')
        selected.append(Workload('family', name, path))
    selected += workloads(ROOT, families=['members'], sizes=[2], folder=folder)
    said = []
    found = measure.bench(selected, repeats=2, samples=4, run_task=measure.inline, say=said.append)
    assert len(said) == len(found)
    return found


def measurements(record):
    one = record['values']['one_run']
    return [
        record['compile']['cold'],
        one['cold'],
        one['warm'],
        one['report'],
        one['where'],
        record['values']['every_run'],
        record['values']['batch'],
    ]


def test_a_workload_that_fails_is_a_record_and_the_harness_goes_on(records):
    assert [record['name'] for record in records] == ['broken', 'stops', 'members_2']
    broken, stops, good = records
    # The compile fails: no later measurement is tried, and each says where its failure comes from.
    assert broken['compile']['cold']['failed'].startswith('LanguageError: ')
    assert (
        'nothing_declared' in broken['compile']['cold']['failed'] and 'from' not in broken['compile']['cold']
    )
    for later in measurements(broken)[1:]:
        assert later == {'failed': broken['compile']['cold']['failed'], 'from': 'compile'}
    # The run stops: the compile is measured, and the failure is the first result's.
    assert 'failed' not in stops['compile']['cold']
    failed = stops['values']['one_run']['cold']
    # The failure names its time and its kind (`measure.stopped`), then its words.
    assert failed['failed'].startswith('RuntimeError: the run stops at 1 h (outside_range): ')
    assert 'from' not in failed
    for later in measurements(stops)[2:]:
        assert later == {'failed': failed['failed'], 'from': 'first result'}
    assert not any('failed' in found for found in measurements(good))
    assert good['run'] is None and good['family'] == 'members' and good['size'] == 2


def test_a_run_that_stops_says_its_time_and_its_kind_wherever_the_harness_runs_it(tmp_path):
    """The first result, the warm runs and the survey each run the model. Each says of a run that
    stops when it stopped and the kind of its failure, in the same words (`measure.stopped`): the
    kind is what a reader of the table sorts the failures by, and the words of a long failure lose
    their middle."""
    path = tmp_path / 'stops' / 'model.scn'
    path.parent.mkdir()
    path.write_text(STOPS, encoding='utf-8')
    (path.parent / 'units.json').write_text(json.dumps(families.UNITS), encoding='utf-8')
    said = 'the run stops at 1 h (outside_range): '
    first = measure.perform({'kind': 'first', 'path': str(path), 'started': 0.0})
    assert first['failed'].startswith('RuntimeError: ' + said)
    warm = measure.perform({'kind': 'warm', 'path': str(path), 'repeats': 1})
    assert warm['failed'].startswith('RuntimeError: ' + said)
    model = napkin.load_scenario(path)
    record = napkin.run(model.program, model.configuration)
    assert measure.stopped(record).startswith(said)
    assert measure.stopped(record) == said + record.failure.detail('message')
    # The survey runs each named run of a model: one that stops is a failure in the same words, with
    # no seconds, and the slowest run is of those that completed.
    path = tmp_path / 'one_stops' / 'model.scn'
    path.parent.mkdir()
    path.write_text(ONE_RUN_STOPS, encoding='utf-8')
    (found,) = measure.bench(
        [Workload('family', 'one_stops', path)], repeats=1, survey=True, run_task=measure.inline
    )
    runs = found['values']['every_run']['runs']
    assert list(runs) == ['fine', 'stops'] and 'seconds' in runs['fine']
    assert runs['stops'] == {'failed': runs['stops']['failed']}
    assert runs['stops']['failed'].startswith('RuntimeError: ' + said)
    assert found['values']['every_run']['slowest'] == 'fine'


def test_a_line_of_progress_keeps_the_time_and_the_kind_of_a_stop_whole():
    """A line of progress shortens a long failure, and keeps its kind: the kind is what a reader sorts
    the failures by."""
    said = 'RuntimeError: the run stops at 6.93147 h (sharing_undetermined): '
    text = said + 'the shares of the flows have no unique answer ' * 10
    later = {'failed': text, 'from': 'first result'}
    one = {'cold': {'failed': text}, 'warm': later, 'report': later, 'where': later}
    item = {
        'name': 'case',
        'run': None,
        'compile': {'cold': {}},
        'values': {'one_run': one, 'every_run': later, 'batch': later},
    }
    line = measure._line(item)
    assert said.strip() in line and len(line) < len(text)


def test_a_long_failure_keeps_its_ends():
    failed = measure.failure(ValueError('start ' + 'x' * 5000 + '\n the end'))['failed']
    assert failed.startswith('ValueError: start ') and failed.endswith('the end') and len(failed) < 400
    assert measure.failure(KeyError('name')) == {'failed': "KeyError: 'name'"}
    assert measure.perform({'kind': 'compile', 'path': '/no/such/model.scn'})['failed']


def test_the_document_has_its_slots_and_goes_through_json(records):
    from napkin.store import ENVIRONMENT

    settings = {'repeats': 2, 'samples': 4, 'timeout': 600, 'runs': 'first'}
    document = measure.document(records, settings)
    assert json.loads(json.dumps(document)) == document
    assert {'commit', 'dirty', 'machine', 'processors', 'settings', 'groups', 'workloads'} <= set(document)
    # The files of each role in this revision are in the document, for a comparison by role.
    assert set(document['groups']) == set(measure.GROUPS) - {'other'}
    for group, places in measure.FILES:
        assert set(places) <= set(document['groups'][group])
    assert document['settings'] == settings and document['machine'] == json.loads(json.dumps(ENVIRONMENT))
    assert document['commit'] is None or re.fullmatch(r'[0-9a-f]{40}', document['commit'])
    assert isinstance(document['processors'], int) and len(document['workloads']) == len(records)
    for item in document['workloads']:
        assert {'kind', 'name', 'path', 'run', 'compile', 'values'} <= set(item)
        assert set(item['compile']) == {'cold'} and set(item['values']) == {'one_run', 'every_run', 'batch'}
        assert set(item['values']['one_run']) == {'cold', 'warm', 'report', 'where'}
    good = document['workloads'][-1]
    one = good['values']['one_run']
    assert {'seconds', 'peak_mb'} <= set(good['compile']['cold']) and 'runs' not in good['compile']['cold']
    assert {'seconds', 'peak_mb', 'parts'} <= set(one['cold'])
    assert sum(one['cold']['parts'].values()) == pytest.approx(one['cold']['seconds'])
    warm = one['warm']
    assert warm['repeats'] == 2 == len(warm['seconds'])
    assert warm['median_seconds'] == statistics.median(warm['seconds'])
    assert warm['min_seconds'] == min(warm['seconds'])
    # Two flags and one alarm, each a firing, a start, a commit and a finish; the cells and the watch.
    size = warm['size']
    assert (size['templates'], size['members'], size['flows'], size['events']) == (2, 3, 0, 2)
    assert size['trace_kinds'] == {'commit': 3, 'finish': 3, 'fire': 3, 'start': 3} and size['trace'] == 12
    assert size['pieces'] >= size['histories'] > 0
    assert set(one['where']['groups']) == set(measure.GROUPS)
    assert sum(group['share'] for group in one['where']['groups'].values()) == pytest.approx(1)
    # The report of the run is measured, and the profile is of a run and its report.
    assert one['report']['report_seconds'] > 0 and one['report']['values'] > 0
    assert one['where']['groups']['reporting']['own_seconds'] > 0
    assert one['where']['groups']['scheduler']['own_seconds'] > 0
    assert good['values']['batch'] == {'skipped': 'no draw'}
    assert good['path'] == 'members_2/model.scn'
    # The table: one row for each record, and a failure in the row of its workload.
    lines = measure.table(document).splitlines()
    assert len(lines) == len(records) + 3  # the heads, the rows, the count, the legend
    for item, line in zip(document['workloads'], lines[1:]):
        assert line.startswith(item['name']) and ('FAILED' in line) == (item is not good)
    assert 'FAILED at the compile' in lines[1] and 'FAILED at the first result' in lines[2]


def uncertain(tmp_path):
    """The tank of `TWO_RUNS` with its rate drawn from a uniform distribution."""
    text = TWO_RUNS.replace('= 0.05 fraction/h in', '= uniform(0.02 fraction/h, 0.08 fraction/h).draw() in')
    assert text != TWO_RUNS
    path = tmp_path / 'uncertain' / 'model.scn'
    path.parent.mkdir()
    path.write_text(text, encoding='utf-8')
    return napkin.load_scenario(path)


def test_a_study_measures_a_run_with_a_draw_and_skips_one_without(tmp_path):
    found = measure.study(uncertain(tmp_path), None, 5)
    assert (found['samples'], found['jobs'], found['run']) == (5, 1, None)
    assert 'first_seconds' not in found
    assert found['samples_per_second'] == pytest.approx(5 / found['seconds'])
    plain = napkin.load_scenario(families.write('members', 1, tmp_path))
    assert measure.study(plain, None, 5) == {'skipped': 'no draw'}


def test_a_study_on_two_processes_is_measured_after_its_pool_has_started(tmp_path):
    found = measure.study(uncertain(tmp_path), None, 4, jobs=2)
    assert (found['samples'], found['jobs']) == (4, 2) and found['first_seconds'] > 0


# Two runs of one model: the second has a faster inflow.
TWO_RUNS = """scenario "Two runs"
    summary "A tank fills at one of two rates."
    horizon 10 h
    scope "Nothing: the model is synthetic."

tank:
    "The tank."
    input rate: fraction/h = 0.05 fraction/h in [0 fraction/h, 1 fraction/h] @shape
    water: fraction = 0 in [0,] scale 1 @shape
        "Water in the tank"
    flow fill: SOURCE -> this.water
        request = this.rate

options "Inflow":
    "Slow":
        "The inflow as it is."
    "Fast":
        "A faster inflow."
        tank.rate = 0.5 fraction/h @shape

runs:
    slow = "Slow"
    quick = "Fast"

record shape: assumption "A synthetic model of the benchmark, with no source."
"""


ONE_RUN_STOPS = """scenario "One run of two stops"
    summary "A move takes what an input says from a tank."
    horizon 10 h
    scope "Nothing: the model is synthetic."

tank:
    "The tank."
    input take: fraction = 0 in [0, 2] @shape
    water: fraction = 0.5 in [0,] scale 1 @shape
        "Water in the tank"
    out: fraction = 0 in [0,] scale 1 @shape
        "Water taken"
    drain = event():
        after 1 h:
            move this.take from this.water to this.out

tank.drain.start()

options "Take":
    "Little":
        "The move takes nothing."
    "Much":
        "The move takes more than the tank holds."
        tank.take = 2 @shape

runs:
    fine = "Little"
    stops = "Much"

record shape: assumption "A synthetic model of the benchmark, with no source."
"""


def test_the_survey_times_each_run_of_a_model_in_its_order(tmp_path):
    path = tmp_path / 'two' / 'model.scn'
    path.parent.mkdir()
    path.write_text(TWO_RUNS, encoding='utf-8')
    (record,) = measure.bench(
        [Workload('family', 'two', path)], repeats=1, survey=True, run_task=measure.inline
    )
    assert record['run'] == 'slow'  # the measurements in full are of the first named run
    found = record['values']['every_run']
    assert list(found['runs']) == ['slow', 'quick'] and found['slowest'] in found['runs']
    for item in found['runs'].values():
        assert item['seconds'] > 0 and item['trace'] == 0 and item['histories'] > 0
    slowest = found['runs'][found['slowest']]['seconds']
    assert slowest == max(item['seconds'] for item in found['runs'].values())
    line = measure.table(measure.document([record], {'samples': None})).splitlines()[1]
    assert f'slowest of 2 runs: {found["slowest"]}' in line
    (plain,) = measure.bench([Workload('family', 'two', path)], repeats=1, run_task=measure.inline)
    assert plain['values']['every_run'] == {'skipped': 'no survey asked'}


def test_a_measurement_runs_in_a_process_of_its_own_within_its_time(tmp_path):
    good = families.write('members', 1, tmp_path)
    broken = tmp_path / 'broken.scn'
    broken.write_text(BROKEN, encoding='utf-8')
    (tmp_path / 'units.json').write_text(json.dumps(families.UNITS), encoding='utf-8')
    failed = measure.isolated({'kind': 'compile', 'path': str(broken)}, 120)
    assert failed['failed'].startswith('LanguageError: ') and 'nothing_declared' in failed['failed']
    late = measure.isolated({'kind': 'compile', 'path': str(good)}, 0.01)
    assert late == {'failed': 'TimeoutError: no result after 0.01 s'}


def test_a_process_that_is_stopped_keeps_what_it_saved(tmp_path):
    problem = TimeoutError('no result after 5 s')
    late = {'failed': 'TimeoutError: no result after 5 s'}
    whole, part = tmp_path / 'whole.json', tmp_path / 'part.json'
    whole.write_text('{"seconds": 1.5}', encoding='utf-8')
    part.write_text('{"warm": {"repeats": 2}, "partial": true}', encoding='utf-8')
    assert measure.outcome(tmp_path / 'none.json', problem) == late
    assert measure.outcome(whole, problem) == {'seconds': 1.5}
    assert measure.outcome(part, problem) == {'warm': {'repeats': 2}, **late}
    # The warm process saves after each measurement; its last write is its whole result.
    path = families.write('members', 1, tmp_path)
    task = {'kind': 'warm', 'path': str(path), 'run': None, 'repeats': 1, 'samples': None}
    saved = []
    found = measure.perform(task, saved.append)
    assert [set(item) for item in saved] == [
        {'run', 'warm'},
        {'run', 'warm', 'report'},
        {'run', 'warm', 'report', 'where'},
        {'run', 'warm', 'report', 'where', 'every_run'},
    ]
    assert set(found) == {'run', 'warm', 'report', 'where', 'every_run', 'batch'}
    assert saved[0]['warm'] == found['warm'] and found['every_run'] == {'skipped': 'no survey asked'}
    out = tmp_path / 'result.json'
    assert measure.child(json.dumps(task), out) == 0
    assert set(json.loads(out.read_text(encoding='utf-8'))) == set(found)
    assert list(tmp_path.glob('*.part')) == []

    # In the record, the first measurement that the process did not finish takes the failure.
    def stopped(task, timeout):
        found = measure.inline(task)
        return {'run': found['run'], 'warm': found['warm'], **late} if task['kind'] == 'warm' else found

    (record,) = measure.bench([Workload('family', 'members_1', path)], repeats=1, run_task=stopped)
    assert 'failed' not in record['values']['one_run']['warm']
    assert record['values']['one_run']['report'] == late
    assert record['values']['one_run']['where'] == {**late, 'from': 'report'}
    assert record['values']['every_run'] == {**late, 'from': 'report'}
    assert record['values']['batch'] == {**late, 'from': 'report'}


def test_the_command_measures_a_family_and_writes_the_document(tmp_path, capsys):
    out = tmp_path / 'results' / 'bench.json'
    assert main(['--family', 'members', '--sizes', '1', '--repeats', '1', '--out', str(out)]) == 0
    document = json.loads(out.read_text(encoding='utf-8'))
    (item,) = document['workloads']
    assert item['name'] == 'members_1' and item['kind'] == 'family' and item['run'] is None
    assert not any('failed' in found for found in measurements(item))
    assert item['values']['batch'] == {'skipped': 'no samples asked'}
    assert all(isinstance(found.get('peak_mb'), float) for found in measurements(item)[:3])
    assert document['settings']['families'] == ['members'] and document['settings']['sizes'] == [1]
    assert document['settings']['scenarios'] == [] and document['settings']['repeats'] == 1
    assert document['settings']['jobs'] == 1
    printed = capsys.readouterr().out
    assert 'members_1' in printed and 'FAILED' not in printed


@pytest.mark.parametrize(
    'arguments',
    [
        [],
        ['--scenario', 'SC97'],
        ['--family', 'no_such_family'],
        ['--family', 'members', '--sizes', '0'],
        ['--runs', 'some'],
    ],
)
def test_the_command_stops_when_it_has_nothing_to_measure(arguments, capsys):
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2
    assert 'error' in capsys.readouterr().err


# --- The workloads ----------------------------------------------------------------------------------


def test_the_catalogue_is_opt_in_and_the_list_writes_nothing(tmp_path):
    found = workloads(
        ROOT, examples=True, families=['members', 'stiff', 'members'], sizes=[1, 4], folder=tmp_path
    )
    assert [item for item in found if item.kind == 'catalogue'] == []
    examples = sorted((ROOT / 'examples').glob('*/model.scn'))
    assert examples
    assert [(item.name, item.path) for item in found if item.kind == 'example'] == [
        (f'examples.{path.parent.name}', path) for path in examples
    ]
    made_up = [item for item in found if item.kind == 'family']
    assert [item.name for item in made_up] == ['members_1', 'members_4', 'stiff_1', 'stiff_4']
    assert all(item.path == tmp_path / item.name / 'model.scn' for item in made_up)
    assert [(item.family, item.size) for item in made_up[:2]] == [('members', 1), ('members', 4)]
    assert all(item.run is None for item in found)
    assert list(tmp_path.iterdir()) == []  # the list writes nothing
    assert workloads(ROOT) == []
    for wrong in (
        {'families': ['no_such_family']},
        {'families': ['members'], 'sizes': [0]},
        {'runs': 'some'},
    ):
        with pytest.raises(ValueError):
            workloads(ROOT, examples=True, **wrong)


def test_the_catalogue_workloads_are_owners_that_the_locator_knows():
    entries = catalogue.entries(ROOT)
    assert entries
    everything = workloads(ROOT, scenarios=[*entries, *entries])
    assert [(item.kind, item.name, item.path) for item in everything] == [
        ('catalogue', name, path) for name, path in entries.items()
    ]
    first = next(iter(entries))
    (one,) = workloads(ROOT, scenarios=[first], runs='all')
    assert one.name == first and one.run == ALL
    for name in entries:
        package, _, variant = name.partition(':')
        if variant:
            # A package with variants gives each of its variants, and nothing else.
            named = [item.name for item in workloads(ROOT, scenarios=[package])]
            assert named == [owner for owner in entries if owner.partition(':')[0] == package]
    with pytest.raises(ValueError):
        workloads(ROOT, scenarios=['SC97'])


def test_a_scenario_is_named_whole(tmp_path):
    """On a made-up catalogue: a name is an owner or a package with variants, never a part of a name."""
    for folder in ('SC97', 'SC98', 'SC98/variants/east', 'SC98/variants/west', 'SC99_more'):
        (tmp_path / 'scenarios' / folder).mkdir(parents=True)
        (tmp_path / 'scenarios' / folder / 'model.scn').write_text('', encoding='utf-8')
    assert set(catalogue.entries(tmp_path)) == {'SC97', 'SC98:east', 'SC98:west', 'SC99_more'}

    def named(*scenarios):
        return [item.name for item in workloads(tmp_path, scenarios=scenarios)]

    assert named('SC97') == ['SC97']
    assert named('SC98') == ['SC98:east', 'SC98:west']
    assert named('SC98:west', 'SC97') == ['SC97', 'SC98:west']
    for part in ('SC9', 'SC99', 'SC98:eas', 'SC98:'):
        with pytest.raises(ValueError):
            named(part)
    assert workloads(tmp_path, examples=True) == []


def test_a_paired_sample_of_a_run_that_stops_fails_with_its_time_and_its_kind(monkeypatch, capsys):
    """The paired timings take each sample through the capture of its build (`paired.SAMPLE`). A run
    that stops before its horizon is no sample of speed: it is a failure in the words of
    `measure.stopped`, with no seconds, and its case does not pass."""
    from tools import verify
    from tools.bench import paired

    monkeypatch.setitem(verify.FIXTURES, 'stops', STOPS)
    monkeypatch.setattr(verify, 'TIMING', (verify.Case('stops', 'fixture:stops'),))
    monkeypatch.setattr(sys, 'argv', ['-c', 'stops'])
    exec(paired.SAMPLE, {})
    found = paired.reported(json.loads(capsys.readouterr().out.splitlines()[-1]))
    said = 'the run stops at 1 h (outside_range): '
    assert found['error'].startswith(said) and found['seconds'] is None
    rows = [
        {'case': 'stops', 'pair': pair, 'build': build, **found}
        for pair in range(3)
        for build in ('base', 'candidate')
    ]
    lines, passed = paired.summary(rows, ['stops'], 3)
    assert not passed and lines[0].startswith('FAIL  stops: none')
    assert lines[1].strip().startswith('pair 1 failed: ' + said)
