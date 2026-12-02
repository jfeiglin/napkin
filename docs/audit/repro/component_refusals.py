"""Section 3.3 of the audit: Component stops random networks that Sparse and the reference calculate.

Usage, from the root of the repository:

    python docs/audit/repro/component_refusals.py [FIRST LAST [SECONDS]]

The networks are those of `tests/engine/test_clock_moments.py`, which skips a seed when the engine
stops with "rests on a bound between a flow in and a flow out" (`NO_ANSWER`). For each seed from
FIRST to LAST - 1 that the engine stops in this way, the script runs the reference interpreter of
the test, and the engine again with `plan.LIMIT` set to 0 in memory, which sends the set to Sparse.

The default is the one seed 38 (about 10 s). `0 200 600` runs the 200 seeds of the test, where the
audit found the seeds 38, 105, 109, 129, 153 and 189. SECONDS limits the time (default 50).
"""

import importlib.util
import sys
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location('clock_moments', ROOT / 'tests/engine/test_clock_moments.py')
tcm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tcm)


def on_sparse(program, configuration, keys, oracle):
    with patch('napkin.engine.timeline.plan.LIMIT', 0):
        other = tcm.run(program, configuration)
    if other.failure is not None:
        return 'Sparse stops: ' + other.failure.detail('message')[:110]
    if oracle is None:
        return 'Sparse completes'
    times = list(tcm.TIMES)
    expected = tcm.values_at(oracle, program, keys, times)
    readings = tcm.read(other, program, keys, list(map(float, times)))
    worst = max(
        abs(number - float(target))
        for key, row in zip(keys, readings)
        for number, target in zip(row.values, expected[key])
    )
    return f'Sparse completes; largest difference from the reference {worst:.2e}'


def main():
    first, last = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (38, 39)
    budget = float(sys.argv[3]) if len(sys.argv) > 3 else 50.0
    began = time.perf_counter()
    refused = []
    done = first
    for seed in range(first, last):
        if time.perf_counter() - began > budget:
            print(f'stopped before seed {seed}: the time limit')
            break
        done = seed + 1
        program, keys, _ = tcm.network(seed)
        configuration = tcm.Configuration(tcm.Request(tcm.HORIZON))
        record = tcm.run(program, configuration)
        message = None if record.failure is None else record.failure.detail('message')
        if message is None or not any(reason in message for reason in tcm.NO_ANSWER):
            continue
        refused.append(seed)
        head = f'seed {seed}: Component stops at t = {float(record.failure.t):g} h'
        try:
            oracle, failed = tcm.run_of(program, configuration, [])
        except tcm.NotCovered:
            print(f'{head}; the reference does not cover it; {on_sparse(program, configuration, keys, None)}')
            continue
        if oracle is None or failed is not None:
            print(f'{head}; the reference fails: {str(failed)[:80]}')
            continue
        print(f'{head}; the reference completes; {on_sparse(program, configuration, keys, oracle)}')
    print(f'seeds {first} to {done - 1}: Component stops {refused}')


main()
