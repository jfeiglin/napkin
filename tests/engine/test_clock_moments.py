"""The first round at a new time reads the incoming rates at key times, switches and bounds.

The flows share again after the stages. Later rounds at that time read the preceding round's share.
Firings and assertions read that sharing. Occurrences a firing starts join the next sharing, and a
delay that depends on them waits for it (docs/design/decisions.md, change 27). On leaving a switch, integration follows
the far side from the start of its segment.

Small random networks put stages, changes of branch, key times and firings at the same times. The
engine and interpreter compare their readings and the water in their stores, straight through
and after an edit and a resume. The named cases give the rates and levels worked by hand.
"""

from __future__ import annotations

from contextlib import suppress
from fractions import Fraction

import pytest

from napkin.engine import read, run
from napkin.engine.timeline import Plan, Run, dumps, loads, resume
from napkin.program.build import (
    SINK,
    SOURCE,
    Builder,
    after,
    assertion,
    assign,
    endpoint,
    event,
    flow,
    formula,
    ifelse,
    input_,
    local,
    named,
    param,
    q,
    reset_when,
    start,
    t,
    this,
    value,
    when,
)
from napkin.program.checkpoint import Breakpoint, Checkpoint
from napkin.program.config import Configuration, Request
from napkin.program.record import Key
from tests.engine.networks import FACTORS, HORIZON, LOOK, TIMES, UNITS, compared, network, rate
from tests.engine.resume_parity import assert_resume_parity
from tests.engine.test_checkpoints import in_a_fresh_process
from tests.reference.errors import NotCovered
from tests.reference.from_program import run_of, value_at, values_at


def engine_records(program, configuration, edit):
    """The engine's records of a program: straight through, or with `edit` made at a stop before the
    reading stage, resumed in place and from the checkpoint's saved state (what a fresh process
    loads)."""
    if edit is None:
        return [run(program, configuration)]
    made = Run(Plan.of(program, configuration), (Breakpoint(LOOK),))
    found = made.run()
    if not isinstance(found, Checkpoint):
        return [found]
    edited = made.edit(*edit)
    return [made.resume(), resume(program, loads(dumps(edited)))]


def compare(seed, edit=False, method=None):
    program, keys, change = network(seed)
    configuration = Configuration(Request(HORIZON), method=method)
    try:
        oracle, failed = run_of(program, configuration, [(LOOK, None, [change])] if edit else [])
    except NotCovered as gap:
        pytest.skip(f'the reference interpreter does not cover seed {seed}: {gap}')
    expected = None
    paths = ('edited in place', 'edited from a checkpoint') if edit else ('straight through',)
    for path, record in zip(paths, engine_records(program, configuration, change if edit else None)):
        message = None if record.failure is None else record.failure.detail('message')
        if oracle is None:  # the setup fails
            assert message is not None and record.failure.t == 0, (seed, str(failed))
            continue
        if failed is not None:
            assert message is not None, (seed, str(failed))
            assert record.failure.t == pytest.approx(float(oracle.view.t)), (seed, str(failed), message)
            horizon = oracle.view.t - Fraction(1, 10**9)  # what happens at the failure is not compared
        else:
            assert message is None, (seed, message)
            horizon = Fraction(HORIZON)
        times = [time for time in TIMES if time < horizon]
        if expected is None:
            expected = values_at(oracle, program, keys, times)
        readings = read(record, program, keys, list(map(float, times)))
        for key, row in zip(keys, readings, strict=True):
            for time, number, target in zip(times, row.values, expected[key], strict=True):
                # The sets whose rates move run on Radau: the values agree to its accuracy.
                assert number == pytest.approx(float(target), rel=1e-7, abs=1e-7), (
                    seed,
                    path,
                    str(key),
                    float(time),
                )


# The reference interpreter covers 199 of the seeds 0-199, straight through and after the edit (not
# seed 105: a ring of two empty stores, where rule E has more than one answer and none is the greatest;
# every method stops with `sharing_undetermined`).
COVERED = 199


@pytest.mark.parametrize('seed', range(200))
def test_a_moment_s_own_changes_and_every_reader_agree_with_the_oracle(seed):
    compare(seed)


@pytest.mark.parametrize('seed', range(200))
def test_an_edit_at_a_stop_before_the_read_agrees_in_place_and_resumed(seed):
    compare(seed, edit=True)


@pytest.mark.parametrize('edit', [False, True], ids=['straight', 'edited'])
def test_the_reference_covers_at_least_the_seeds_that_it_covers_today(edit):
    covered = 0
    for seed in range(200):
        program, _, change = network(seed)
        with suppress(NotCovered):
            run_of(program, Configuration(Request(HORIZON)), [(LOOK, None, [change])] if edit else [])
            covered += 1
    assert covered >= COVERED


@pytest.mark.parametrize('method', ['sparse', 'component'])
@pytest.mark.parametrize('seed', [1218, 424])
def test_a_retiring_group_closes_its_own_legs_before_an_occurrence_joins(method, seed):
    # These stops add ops.deliver#0.pipe at a capped endpoint. A correction on the
    # incoming group can use only the legs it carried before the join. Component holds the group
    # too, with the endpoint setting of its stock.
    compare(seed, method=method)
    compare(seed, edit=True, method=method)


def test_an_opening_checkpoint_restores_the_crumb_of_its_stock_and_resumes_as_the_run():
    # The accepted left rates are all zero when ops.look stops at 2 h. A restored run reads the
    # level of s1.water that the run stopped with, and resumes as the run does.
    program, _, edit = network(2120)
    config = Configuration(Request(HORIZON))
    machine = Run(Plan.of(program, config), [Breakpoint(LOOK)])
    stopped = machine.run()
    assert isinstance(stopped, Checkpoint) and stopped.stop.t == 2
    crumb = machine.level('s1.water', 2)
    # The crumb is roundoff: positive, zero or negative in its last places by platform and
    # kernel, and a level within its comparison band of zero is at zero.
    assert abs(crumb) <= machine.comparison_band('s1.water', crumb, 0)
    edited = machine.edit(*edit)
    restored = Run.restored(Plan.of(program, config), loads(dumps(edited)))
    assert restored.level('s1.water', 2) == crumb
    assert_resume_parity(program, config, machine.resume(), restored.resume())


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(200, 2200))
def test_more_moments_and_readers_agree_with_the_oracle(seed):
    compare(seed)


@pytest.mark.deep
@pytest.mark.parametrize('seed', range(200, 2200))
def test_more_edits_at_a_stop_agree_in_place_and_resumed(seed):
    compare(seed, edit=True)


# ---- the named cases, worked by hand -----------------------------------------------------------------


def plant(request, *stages, horizon=4):
    """An empty plant `water` in [0, inf) filled from outside at `request`, and an operator whose event
    `look` runs `stages`: the program and its record."""
    b = Builder(UNITS)
    b.entity('plant', value('water', 'L', 0, lower=0), flow('fill', SOURCE, this.water, request=request))
    b.entity(
        'ops',
        value('seen', 'L/h', -1),
        value('again', 'L/h', -1),
        event('look', *stages),
    )
    b.setup(start(named('ops').look))
    program = b.finish()
    return program, run(program, Configuration(Request(horizon)))


FILL = named('plant').fill.actual_rate
plant_water = named('plant').water


def failure(record):
    """(the time of the failure of a run, its kind), or (None, None) for a run that finished."""
    return (None, None) if record.failure is None else (record.failure.t, record.failure.detail('kind'))


def values(program, record, path, times):
    return list(read(record, program, [path], times)[0].values)


@pytest.mark.parametrize('op', ['lt', 'le'])
def test_a_branch_on_the_time_at_a_stage_s_time_changes_the_next_rounds_rate(op):
    """Both comparisons read 1 L/h in the stage at the switch and 3 L/h after the sharing."""
    request = formula(ifelse(compared(op, t, q(2, 'h')), rate(1), rate(3)))
    program, record = plant(request, after(q(2, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None and values(program, record, 'ops.seen', [2]) == [pytest.approx(1)]
    program, record = plant(request, after(q(2, 'h')), after(q(0, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None
    assert values(program, record, 'ops.seen', [2]) == [pytest.approx(3)]
    assert values(program, record, 'plant.water', [2, 3]) == [pytest.approx(2), pytest.approx(5)]
    program, record = plant(request, after(q(1, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None and values(program, record, 'ops.seen', [1]) == [pytest.approx(1)]


def test_a_keyed_read_at_its_key_time_changes_the_next_rounds_rate():
    """At 3 h the factor steps from 1 to 3. The stage reads 1 L/h and the next round reads 3."""
    for delay, then, expected in ((q(3, 'h'), None, 1), (q(3, 'h'), q(0, 'h'), 3), (q(2.5, 'h'), None, 1)):
        b = Builder(UNITS)
        readings = b.template('Reading', input_('hour', 'h', 0), input_('factor', '', 1))
        b.table('readings', readings, FACTORS)
        request = formula(readings.instances.by('hour').at(t).factor * rate(1))
        b.entity('plant', value('water', 'L', 0, lower=0), flow('fill', SOURCE, this.water, request=request))
        stages = (
            [after(delay, assign(this.seen, FILL))]
            if then is None
            else [after(delay), after(then, assign(this.seen, FILL))]
        )
        b.entity('ops', value('seen', 'L/h', -1), event('look', *stages))
        b.setup(start(named('ops').look))
        program = b.finish()
        record = run(program, Configuration(Request(4)))
        assert failure(record)[0] is None
        assert values(program, record, 'ops.seen', [3.5]) == [pytest.approx(expected)]


@pytest.mark.parametrize('test', ['lt', 'le'])
def test_a_branch_on_a_store_whose_crossing_falls_on_a_stage_s_time(test):
    """Below 2 L the rate is 1 L/h. The stage at that level reads 1, the next round reads 3."""
    request = formula(ifelse(compared(test, plant_water, q(2, 'L')), rate(1), rate(3)))
    program, record = plant(request, after(q(2, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None and values(program, record, 'ops.seen', [2]) == [pytest.approx(1)]
    for stages in ([after(q(2, 'h'), assign(named('ops').again, rate(7)))], [after(q(0.5, 'h'))], []):
        program, record = plant(request, *stages)
        assert failure(record)[0] is None, failure(record)
        found = values(program, record, 'plant.water', [1, 2, 3, 4])
        assert found == [pytest.approx(x, abs=1e-8) for x in (1, 2, 5, 8)]
    program, record = plant(request, after(q(2, 'h')), after(q(0, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None and values(program, record, 'ops.seen', [2]) == [pytest.approx(3)]


def test_a_switch_that_holds_its_store_changes_its_rate_after_the_stages():
    """The plant fills at 1 L/h to 2 L. The stage there reads 1 L/h, then the plant stops filling."""
    request = formula(ifelse(plant_water >= q(2, 'L'), rate(0), rate(1)))
    program, record = plant(request, after(q(2, 'h'), assign(named('ops').seen, FILL)))
    assert failure(record)[0] is None and values(program, record, 'ops.seen', [2]) == [pytest.approx(1)]
    for stages, at in (
        ([after(q(3, 'h'), assign(named('ops').seen, FILL))], 3),
        ([after(q(2, 'h')), after(q(0, 'h'), assign(named('ops').seen, FILL))], 2),
    ):
        program, record = plant(request, *stages)
        assert failure(record)[0] is None, failure(record)
        assert values(program, record, 'ops.seen', [at]) == [pytest.approx(0, abs=1e-9)]
        assert values(program, record, 'plant.water', [2, 4]) == [pytest.approx(2), pytest.approx(2)]


def test_a_switch_whose_far_side_carries_the_store_back_rests_on_it():
    """3 L/h in below 2 L, nothing above, and 1 L/h out: the plant reaches 2 L at 1 h, where each
    side takes it back across the switch (σ− = 2 L/h, σ+ = -1 L/h). It rests there
    (docs/design/decisions.md, change 38) with α = σ+ / (σ+ - σ−) = 1/3: the fill gives 1 L/h, what
    the use takes, and the plant holds 2 L."""
    b = Builder(UNITS)
    b.entity(
        'plant',
        value('water', 'L', 0, lower=0),
        flow('fill', SOURCE, this.water, request=formula(ifelse(this.water < q(2, 'L'), rate(3), rate(0)))),
        flow('use', this.water, SINK, request=rate(1)),
    )
    program = b.finish()
    record = run(program, Configuration(Request(4)))
    assert failure(record) == (None, None)
    (entry,) = [entry for entry in record.trace if entry.kind in ('rest', 'repel')]
    assert (entry.kind, entry.part) == ('rest', 'plant.water against 2 L')
    assert entry.t == pytest.approx(1, abs=1e-12)
    assert dict(entry.details)['alpha'] == pytest.approx(1 / 3, rel=1e-12)
    assert values(program, record, 'plant.water', [0.5, 2, 4]) == pytest.approx([1, 2, 2], abs=1e-12)
    assert values(program, record, 'plant.fill.actual_rate', [0.5, 2, 4]) == pytest.approx(
        [3, 1, 1], abs=1e-12
    )


def deliveries(*parts, capacity=2):
    """A tank of 8 L whose outflow carries at most `capacity` L/h, drained by `main` (2 L/h), and an
    operator whose `deliver` starts at 1 h from a trigger: its pipe (2 L/h) joins the tank's outflow.
    `parts` are the operator's other parts."""
    b = Builder(UNITS)
    b.entity(
        'tank',
        value('water', 'L', 8, lower=0, upper=20, outflow=endpoint(capacity=rate(capacity))),
        flow('main', this.water, SINK, request=rate(2)),
    )
    deliver = event(
        'deliver',
        flow('pipe', named('tank').water, SINK, request=rate(2)),
        after(q(1, 'h')),
        when(t >= q(1, 'h'), start(this.deliver), reset=reset_when(False)),
    )
    b.entity('ops', value('noted', 'L/h', -1), value('at', 'h', -1), deliver, *parts)
    return b


MAIN = named('tank').main.actual_rate


def note(trigger, *steps):
    return event('note', param('copy', 'L/h'), *steps, trigger)


@pytest.mark.parametrize('how', ['capture', 'argument'])
def test_a_firing_reads_the_shared_rate_after_an_earlier_firing_started_a_flow(how):
    """Main gets 2 L/h before the fired occurrence joins. Both captures and start arguments read 2."""
    if how == 'capture':
        trigger = when(
            t >= q(1, 'h'),
            start(this.note, local.got),
            reset=reset_when(False),
            captures=(value('got', 'L/h', MAIN),),
        )
    else:
        trigger = when(t >= q(1, 'h'), start(this.note, MAIN), reset=reset_when(False))
    b = deliveries(note(trigger, after(q(0, 'h'), assign(named('ops').noted, local.copy))))
    program = b.finish()
    record = run(program, Configuration(Request(3)))
    assert failure(record)[0] is None
    assert values(program, record, 'ops.noted', [1]) == [pytest.approx(2)]
    oracle, failed = run_of(program, Configuration(Request(3)))
    assert failed is None and value_at(oracle, program, Key('ops', ('noted',)), Fraction(1)) == 2


def test_a_delay_that_a_firing_reaches_waits_for_the_settling():
    """`note`, started at 1 h after `deliver`, waits main's rate times 1 h²/L: main gets 1 L/h of the
    outflow's 2 L/h once the pipe joins, so its stage is due at 2 h (on HEAD the engine read the 2 L/h
    of before and the stage came at 3 h, the oracle at 2 h)."""
    trigger = when(t >= q(1, 'h'), start(this.note, rate(1)), reset=reset_when(False))
    stage = after(MAIN * q(1, 'h*h/L'), assign(named('ops').at, t))
    program = deliveries(note(trigger, stage)).finish()
    record = run(program, Configuration(Request(3)))
    assert failure(record)[0] is None
    assert values(program, record, 'ops.at', [2.5]) == [pytest.approx(2)]
    oracle, failed = run_of(program, Configuration(Request(3)))
    assert failed is None and value_at(oracle, program, Key('ops', ('at',)), Fraction(5, 2)) == 2


@pytest.mark.parametrize(('limit', 'fails'), [(2, False), (3, True)])
def test_an_assertion_reads_the_settled_state_of_its_round(limit, fails):
    """The outflow carries at most `limit` L/h, and an assertion holds it to 2 L/h. At 1 h `deliver`'s
    pipe joins: the assertion reads the state that the round settled before the firing acts, and the
    next round's: with a limit of 2 L/h main and the pipe share 2 L/h and it holds; with 3 L/h they
    take 3 L/h and it fails at 1 h, as an assertion on the re-shared outflow."""
    b = deliveries(capacity=limit)
    b.entity('watch', assertion(named('tank').water.outflow.actual_rate <= rate(2)))
    program = b.finish()
    record = run(program, Configuration(Request(3)))
    oracle, failed = run_of(program, Configuration(Request(3)))
    at, kind = failure(record)
    if not fails:
        assert at is None and failed is None
        return
    assert at == 1 and kind == 'assertion'
    assert failed is not None and 'assert' in str(failed) and oracle.view.t == 1


def test_a_stop_at_a_switch_keeps_the_incoming_rate_in_place_and_in_a_fresh_process(tmp_path):
    """On either resume, the stage at the plant's 2 L switch reads the incoming 1 L/h."""
    request = formula(ifelse(plant_water < q(2, 'L'), rate(1), rate(3)))
    program, _ = plant(request, after(q(2, 'h'), assign(named('ops').seen, FILL)))
    configuration = Configuration(Request(4))
    made = Run(Plan.of(program, configuration), (Breakpoint(LOOK),))
    stopped = made.run()
    assert isinstance(stopped, Checkpoint) and stopped.stop.t == 2
    for record in (made.resume(), *in_a_fresh_process(program, [stopped], tmp_path)):
        assert failure(record)[0] is None
        assert values(program, record, 'ops.seen', [2]) == [pytest.approx(1)]
