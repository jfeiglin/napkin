"""Write task-curves.csv and task-productivity.png from the AI values of each profession in model.scn.

Each profession's multiplier is 1 + (ai_eventual - 1) * S(3 t / ai_midpoint), with the sigmoid
S(x) = (1 - e^-x) / (1 + e^(3 - x)) of `WorkforcePool.uplift`. The script reads ai_eventual and
ai_midpoint of every profession from a one-hour run of the model, so the chart shows the values that
the model uses.
It needs matplotlib, which the engine does not. Run it from the repository root:

    python prototypes/cyber_workforce_sketch/plot_task_curves.py
"""

from __future__ import annotations

import csv
import math
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import matplotlib  # noqa: E402

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

import napkin  # noqa: E402

YEAR = 8760.0
MONTHS = 96
# Each profession's AI curve applies to every task of that profession.
PROFESSIONS = {
    'workforce_developers': 'Developers',
    'workforce_operators': 'Operators',
    'workforce_analysts': 'Analysts',
    'workforce_authority': 'Decision-makers',
}
# The reference categorical palette in its fixed order, with a dash pattern and an end marker for
# each slot, so that no line is told apart by color alone.
SERIES = [
    ('#257de0', '-', 'o'),
    ('#f47230', '--', 's'),
    ('#00b894', '-.', '^'),
    ('#f2a600', ':', 'D'),
]
INK, SECOND, GRID = '#191919', '#666666', '#e3e3e3'


def sigmoid(x):
    return -math.expm1(-x) / (1 + math.exp(3 - x))


def ai_values():
    """(ai_eventual, ai_midpoint in years) of each profession, read from a one-hour run of the model."""
    model = napkin.load_scenario(str(HERE / 'model.scn'))
    configuration = model.configuration
    configuration = replace(configuration, request=replace(configuration.request, horizon=1.0))
    record = napkin.run(model.program, configuration)
    paths = [f'{name}.{value}' for name in PROFESSIONS for value in ('ai_eventual', 'ai_midpoint')]
    found = {}
    for reading in napkin.read(record, model.program, paths, [0.0]):
        value = float(reading.values[0])
        if reading.path.endswith('.ai_midpoint'):
            value /= {'h': YEAR, 'year': 1.0, 'years': 1.0}[str(reading.unit)]
        found[reading.path] = value
    return {name: (found[f'{name}.ai_eventual'], found[f'{name}.ai_midpoint']) for name in PROFESSIONS}


def main():
    values = ai_values()
    years = [k / 12 for k in range(MONTHS + 1)]
    curves = {
        name: [1 + (eventual - 1) * sigmoid(3 * year / midpoint) for year in years]
        for name, (eventual, midpoint) in values.items()
    }
    with open(HERE / 'task-curves.csv', 'w', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(['year', 'profession', 'multiplier'])
        for name, label in PROFESSIONS.items():
            for year, value in zip(years, curves[name], strict=True):
                writer.writerow([repr(year), label, repr(value)])

    figure, axes = plt.subplots(figsize=(9.6, 5.6), dpi=200, facecolor='white')
    figure.subplots_adjust(left=0.08, right=0.8, top=0.8, bottom=0.11)
    figure.text(0.08, 0.93, 'AI productivity by profession', fontsize=17, fontweight='bold', color=INK)
    figure.text(
        0.08,
        0.875,
        'Output per labor-hour relative to year 0 (decisions per person for decision-makers).',
        fontsize=10.5,
        color=SECOND,
    )
    for slot, (name, label) in enumerate(PROFESSIONS.items()):
        color, dash, marker = SERIES[slot]
        axes.plot(years, curves[name], color=color, linestyle=dash, linewidth=2, solid_capstyle='round')
        axes.plot(
            [years[-1]],
            [curves[name][-1]],
            marker=marker,
            markersize=8,
            color=color,
            markeredgecolor='white',
            markeredgewidth=2,
            clip_on=False,
        )
        axes.annotate(
            f'{label}  {curves[name][-1]:.2f}×',
            (years[-1], curves[name][-1]),
            xytext=(12, 0),
            textcoords='offset points',
            va='center',
            fontsize=10,
            color=INK,
            annotation_clip=False,
        )
    top = max(max(curve) for curve in curves.values())
    axes.set_xlim(0, MONTHS / 12)
    axes.set_ylim(0.95, top + 0.1)
    axes.set_xticks(range(MONTHS // 12 + 1))
    axes.set_xlabel('Model year', fontsize=9, color=SECOND)
    axes.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:g}×'))
    axes.grid(axis='y', color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    for side in ('top', 'right'):
        axes.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        axes.spines[side].set_color('#bdbdbd')
    axes.tick_params(colors=SECOND, labelsize=9, length=0)
    figure.savefig(HERE / 'task-productivity.png', facecolor='white')


if __name__ == '__main__':
    main()
