"""How much CNA happens, and how harmful it is, as AI's uplift grows.

Runs the median run of model.scn over a grid of AI uplift (every profession's AI gain scaled together:
0 is no AI, 1 the central curves of calibration.md) and one scale on all four of AI's danger strengths,
and records every year what the CNA mission does: the effects executed, their success per attempt, the
share of them that hit a wrong or stale target or overshoot into collateral damage, and the political
cost. Writes sweep-uplift.csv (one row per run and year).

    python prototypes/cyber_workforce_sketch/sweep_uplift.py [--years 20] [--jobs 4]
        [--uplifts 0,0.5,1,2,3] [--dangers 0,0.5,1] [--out sweep-uplift.csv] [--set name=value ...]

`--set` fixes an input for every run of the grid (a JSON value: 0.8, true), to test a variant.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import napkin  # noqa: E402
from napkin.engine.study import edits_for  # noqa: E402

YEAR = 8760.0
# The central ceiling of each profession's AI curve (calibration.md); uplift u gives 1 + u * (ceiling - 1).
CEILINGS = {
    'workforce_developers.ai_eventual': 2.5,
    'workforce_operators.ai_eventual': 2.0,
    'workforce_analysts.ai_eventual': 3.0,
    'workforce_authority.ai_eventual': 1.3,
}
STRENGTHS = {
    'ai_danger.exposure_strength': 1,
    'ai_danger.wrong_target_strength': 1.5,
    'ai_danger.unintended_strength': 1,
    'ai_danger.optimism_strength': 0.25,
}
SERIES = {
    'executed': 'cna_execution.completed',
    'success': 'cna_value.success_now',
    'wrong': 'cna_value.executed_wrong',
    'unintended': 'cna_value.unintended',
    'overshoot': 'cna_value.overshoot_share',
    'political': 'cna_account.political',
    'targets_at_once': 'cna_tempo.targets_at_once',
    'cna_share': 'workforce_operators.cna_share',
}


def run(case):
    uplift, danger, years, fixed = case
    sets = {
        **{k: 1 + uplift * (c - 1) for k, c in CEILINGS.items()},
        **{k: v * danger for k, v in STRENGTHS.items()},
        **fixed,
    }
    model = napkin.load_scenario(str(HERE / 'model.scn'))
    cfg = model.configure(edits=edits_for(model, {'set': sets}))
    cfg = replace(cfg, request=replace(cfg.request, horizon=years * YEAR))
    t0 = time.time()
    record = napkin.run(model.program, cfg)
    seconds = time.time() - t0
    marks = list(range(int(years) + 1))
    readings = {r.path: r.values for r in napkin.read(record, model.program, list(SERIES.values()), [m * YEAR for m in marks])}
    rows = []
    for k, year in enumerate(marks):
        row = {'uplift': uplift, 'danger': danger, 'year': year}
        for name, path in SERIES.items():
            value = readings[path][k]
            row[name] = float(value) if isinstance(value, (int, float)) else ''
        rows.append(row)
    failure = '' if record.failure is None else dict(record.failure.details).get('message', str(record.failure))
    return uplift, danger, seconds, failure, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--years', type=float, default=20)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--uplifts', default='0,0.5,1,2,3')
    parser.add_argument('--dangers', default='0,0.5,1')
    parser.add_argument('--out', default='sweep-uplift.csv')
    parser.add_argument('--set', action='append', default=[], metavar='NAME=VALUE')
    args = parser.parse_args()
    fixed = {name: json.loads(value) for name, value in (item.split('=', 1) for item in args.set)}
    uplifts = [float(x) for x in args.uplifts.split(',')]
    dangers = [float(x) for x in args.dangers.split(',')]
    cases = [(u, g, args.years, fixed) for g in dangers for u in uplifts]
    results = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for uplift, danger, seconds, failure, rows in pool.map(run, cases):
            done = [r for r in rows if r['executed'] != '']
            last = done[-1]
            note = f'  STOPPED at year {last["year"]}: {failure[:80]}' if failure else ''
            print(f'uplift {uplift:>4}  danger {danger:>4}  {seconds:5.0f}s  executed {last["executed"]:.1f} by year {last["year"]}{note}', flush=True)
            results.append((uplift, danger, failure, rows))
    with open(HERE / args.out, 'w', newline='') as handle:
        writer = csv.DictWriter(handle, ['uplift', 'danger', 'year', *SERIES, 'failure'], lineterminator='\n')
        writer.writeheader()
        for uplift, danger, failure, rows in sorted(results, key=lambda r: (r[1], r[0])):
            for row in rows:
                writer.writerow({**row, 'failure': failure if row is rows[-1] else ''})


if __name__ == '__main__':
    main()
