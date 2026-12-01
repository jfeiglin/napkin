"""Map where the effects mission breaks out of the trap and where it stays trapped.

Runs the median run of model.scn over a grid of decision-makers' AI ceiling (how far AI lifts the
senior desk that approves CNA execution) and one scale on all four of AI's danger strengths, and
records each run's CNA share, the two missions' indexed returns and CNA's success per attempt every
year. Writes sweep-threshold.csv (one row per run and year) and prints the CNA share at the horizon.

    python prototypes/cyber_workforce_sketch/sweep_threshold.py [--years 15] [--jobs 3]
        [--decisions 1.3,2,3,4,6] [--dangers 0,0.5,1,1.5] [--out sweep-threshold.csv]
        [--set name=value ...]

`--set` fixes an input for every run of the grid (a JSON value: 1, 0.5, true), to test a variant.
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
DECISIONS = [1.3, 2, 3, 4, 6]  # workforce_authority.ai_eventual
DANGERS = [0, 0.5, 1, 1.5]  # times each central danger strength
STRENGTHS = {  # the central strengths of ai_danger
    'ai_danger.exposure_strength': 1,
    'ai_danger.wrong_target_strength': 1.5,
    'ai_danger.unintended_strength': 1,
    'ai_danger.optimism_strength': 0.25,
}
SERIES = {
    'cna_share': 'workforce_operators.cna_share',
    'cna_index': 'leadership.cna_index',
    'cne_index': 'leadership.cne_index',
    'success': 'cna_value.success_now',
    'perceived': 'cna_value.perceived_success',
    'delegation': 'delegation.level',
}


def run(case):
    decisions, danger, years, fixed = case
    sets = {'workforce_authority.ai_eventual': decisions, **{k: v * danger for k, v in STRENGTHS.items()}, **fixed}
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
        row = {'decisions': decisions, 'danger': danger, 'year': year}
        for name, path in SERIES.items():
            value = readings[path][k]
            row[name] = float(value) if isinstance(value, (int, float)) else ''
        rows.append(row)
    failure = '' if record.failure is None else dict(record.failure.details).get('message', str(record.failure))
    return decisions, danger, seconds, failure, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--years', type=float, default=15)
    parser.add_argument('--jobs', type=int, default=3)
    parser.add_argument('--decisions', default=','.join(f'{d:g}' for d in DECISIONS))
    parser.add_argument('--dangers', default=','.join(f'{g:g}' for g in DANGERS))
    parser.add_argument('--out', default='sweep-threshold.csv')
    parser.add_argument('--set', action='append', default=[], metavar='NAME=VALUE')
    args = parser.parse_args()
    fixed = {name: json.loads(value) for name, value in (item.split('=', 1) for item in args.set)}
    decisions_grid = [float(x) for x in args.decisions.split(',')]
    dangers_grid = [float(x) for x in args.dangers.split(',')]
    cases = [(d, g, args.years, fixed) for g in dangers_grid for d in decisions_grid]
    results = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for decisions, danger, seconds, failure, rows in pool.map(run, cases):
            last = next((r for r in reversed(rows) if r['cna_share'] != ''), rows[0])
            note = f'  FAILED at year {last["year"]}: {failure[:90]}' if failure else ''
            print(f'decisions {decisions:>4}x  danger {danger:>4}  {seconds:5.0f}s  CNA share {last["cna_share"]:.3f}{note}', flush=True)
            results.append((decisions, danger, failure, rows))
    with open(HERE / args.out, 'w', newline='') as handle:
        writer = csv.DictWriter(handle, ['decisions', 'danger', 'year', *SERIES, 'failure'], lineterminator='\n')
        writer.writeheader()
        for decisions, danger, failure, rows in sorted(results, key=lambda r: (r[1], r[0])):
            for row in rows:
                writer.writerow({**row, 'failure': failure if row is rows[-1] else ''})
    print('\nCNA share at the horizon (rows: danger scale; columns: decision-makers\' AI ceiling)')
    print('danger ' + ''.join(f'{d:>8}x' for d in decisions_grid))
    for danger in dangers_grid:
        cells = []
        for decisions in decisions_grid:
            _, _, failure, rows = next(r for r in results if r[0] == decisions and r[1] == danger)
            last = next((r for r in reversed(rows) if r['cna_share'] != ''), rows[0])
            cells.append(f'{last["cna_share"]:>8.3f}{"!" if failure else " "}')
        print(f'{danger:>6} ' + ''.join(cells))
    print('(! the run failed before the horizon; its last reading is shown)')


if __name__ == '__main__':
    main()
