"""Set the prototype's opening state to the steady state of today's split.

Runs the model's median run with leadership's split frozen and AI off (every profession at 1x) until
it settles, and writes the settled stocks into model.scn as the opening values: the queues, the live
CNE accesses by age, held CNA access, collected material, the capability shelves, CNA know-how,
defender alertness, CNE value per hour, and each role's people within its group. A run then starts
in a steady state at today's split, so what moves it is the loop and AI, not the opening numbers
settling. It also writes today's volume of CNE material as the reference against which more volume
is worth less (`cne_value.reference_volume`). Rerun it after changing a structural input, and for each state profile.

    python prototypes/cyber_workforce_sketch/calibrate_opening.py [--years 30] [--passes 2]
    python prototypes/cyber_workforce_sketch/calibrate_opening.py --check [--years 15]

Each pass runs from the opening the pass before wrote. `--check` writes nothing: it runs from the
current opening and prints how far each opening value drifts.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import napkin  # noqa: E402
from napkin.engine.study import edits_for  # noqa: E402

MODEL = HERE / 'model.scn'
YEAR = 8760.0
FROZEN = {
    'leadership.adjustment': 0,
    'workforce_developers.ai_enabled': False,
    'workforce_operators.ai_enabled': False,
    'workforce_analysts.ai_enabled': False,
    'workforce_authority.ai_enabled': False,
}
# (what the run reads, the entity whose line holds its opening, that line's field, its unit)
STOCKS = [
    *[(f'{q}.operations', q, 'operations', 'operation') for q in (
        'cne_targets', 'cne_new', 'cne_established', 'cne_old',
        'cna_targets', 'cna_accessed', 'cna_ready', 'cna_awaiting_assessment',
    )],
    ('cne_material.waiting', 'cne_material', 'waiting', 'material'),
    ('access_tools.on_shelf', 'access_tools', 'opening_balance', 'capability'),
    ('effects.on_shelf', 'effects', 'opening_balance', 'capability'),
    ('cna_knowhow.lessons', 'cna_knowhow', 'opening_lessons', 'ratio'),
    ('defender.alertness', 'defender', 'opening_alertness', 'ratio'),
    ('cne_accesses.value_per_hour', 'cne_accesses', 'opening_value_per_hour', 'value_point/labor_h'),
    # Not a stock: today's volume of CNE material, against which more volume is worth less.
    ('cne_collection.material_rate', 'cne_value', 'reference_volume', 'material/year'),
]


def blocks(text):
    """Each top-level entity: its name and the span of its block."""
    heads = [m for m in re.finditer(r'^(\w+):[^\n]*$', text, re.M)]
    starts = [m.start() for m in re.finditer(r'^\S', text, re.M)] + [len(text)]
    for m in heads:
        end = next(s for s in starts if s > m.start())
        yield m.group(1), m.start(), end


def block_of(text, entity):
    for name, start, end in blocks(text):
        if name == entity:
            return start, end
    raise KeyError(entity)


def roles(text):
    """Each role instance and its staffing group."""
    found = {}
    for name, start, end in blocks(text):
        body = text[start:end]
        if re.match(rf'^{name}: Role\s*$', body.splitlines()[0]):
            found[name] = re.search(r'^    group = (\w+)$', body, re.M).group(1)
    return found


def opening_people(text, role):
    start, end = block_of(text, role)
    return float(re.search(r'^    opening_people = ([-+0-9.eE]+) person', text[start:end], re.M).group(1))


def number(value):
    if abs(value) < 1e-9:
        return '0'
    return f'{value:.4g}'


def set_opening(text, entity, field, value, unit):
    """Write the opening value of a field into an entity's block, adding the line if it is absent."""
    start, end = block_of(text, entity)
    body = text[start:end]
    line = re.compile(rf'^(    (?:input )?{field}(?:: [^=\n]+)? = )([-+0-9.eE]+)( [^\n]*)?$', re.M)
    m = line.search(body)
    if m:
        body = body[: m.start(2)] + value + body[m.end(2):]
    else:
        kept = body.rstrip('\n')
        body = kept + f'\n    {field} = {value} {unit} @illustration' + body[len(kept):]
    return text[:start] + body + text[end:]


def settle(years):
    """The settled value of each opening stock and role, from the current model."""
    model = napkin.load_scenario(str(MODEL))
    cfg = model.configure(edits=edits_for(model, {'set': FROZEN}))
    cfg = replace(cfg, request=replace(cfg.request, horizon=years * YEAR))
    t0 = time.time()
    record = napkin.run(model.program, cfg)
    if record.failure:
        raise SystemExit(f'the run failed: {record.failure}')
    text = MODEL.read_text()
    team = roles(text)
    paths = [p for p, *_ in STOCKS] + [f'{r}.people' for r in team]
    times = [years * YEAR - YEAR, years * YEAR]
    readings = {r.path: [float(v) for v in r.values] for r in napkin.read(record, model.program, paths, times)}
    print(f'# ran {years:g} y in {time.time() - t0:.0f}s', flush=True)
    return readings, team


def calibrate(years, passes):
    for k in range(passes):
        readings, team = settle(years)
        text = MODEL.read_text()
        print(f'pass {k + 1}: value (opening -> settled; change over the last year)')
        for path, entity, field, unit in STOCKS:
            before, now = readings[path]
            print(f'  {path:40} -> {number(now):>10}   ({(now - before) / max(abs(now), 1e-30):+.1e} in the last year)')
            text = set_opening(text, entity, field, number(now), unit)
        # People: the settled split within each group, rounded so that each group keeps its size.
        groups = {}
        for role, group in team.items():
            groups.setdefault(group, []).append(role)
        for group, members in groups.items():
            size = sum(opening_people(text, r) for r in members)
            settled = {r: readings[f'{r}.people'][1] for r in members}
            total = sum(settled.values())
            rounded = {r: round(settled[r] * size / total, 1) for r in members}
            largest = max(rounded, key=rounded.get)
            rounded[largest] = round(rounded[largest] + size - sum(rounded.values()), 1)
            for r in members:
                print(f'  {r + ".people":40} -> {rounded[r]:>10g}')
                text = set_opening(text, r, 'opening_people', f'{rounded[r]:g}', 'person')
        MODEL.write_text(text)


def check(years):
    readings, team = settle(years)
    text = MODEL.read_text()
    print('value: opening -> after the run (relative change)')
    for path, entity, field, unit in STOCKS:
        start, end = block_of(text, entity)
        m = re.search(rf'^    (?:input )?{field}(?:: [^=\n]+)? = ([-+0-9.eE]+)', text[start:end], re.M)
        opening = float(m.group(1)) if m else 0.0
        now = readings[path][1]
        print(f'  {path:40} {opening:>10.4g} -> {now:>10.4g}   ({(now - opening) / max(abs(opening), abs(now), 1e-30):+.1%})')
    for role in team:
        opening, now = opening_people(text, role), readings[f'{role}.people'][1]
        print(f'  {role + ".people":40} {opening:>10.4g} -> {now:>10.4g}   ({(now - opening) / opening:+.1%})')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--years', type=float, default=None)
    parser.add_argument('--passes', type=int, default=2)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        check(args.years or 15)
    else:
        calibrate(args.years or 30, args.passes)
