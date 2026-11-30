"""Write task-curves.csv and task-productivity.png from the AI values of each role in model.scn.

Each role's multiplier is 1 + (ai_eventual - 1) * S(3 t / ai_midpoint), with the sigmoid
S(x) = (1 - e^-x) / (1 + e^(3 - x)) of `Role.uplift`. The script reads ai_eventual and ai_midpoint of
every role from a one-hour run of the model, so the chart shows the values that the model uses.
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
MONTHS = 60
# Each role by profession, with the words of its task in calibration.md (R&D by capability family).
ROLES = {
    'analysts': {
        'analysts_cne_proposals': 'Identify CNE proposals',
        'analysts_cna_proposals': 'Identify CNA proposals',
        'analysts_cna_assessment': 'Assess CNA outcomes',
    },
    'collection': {
        'collection_process': 'Process material',
        'collection_collect': 'Collect material',
    },
    'operators': {
        'operators_cne_setup': 'Set up a collection source',
        'operators_cna_preparation': 'Prepare a CNA operation',
        'operators_cne_access': 'Establish CNE access',
        'operators_cna_access': 'Establish CNA access',
        'operators_cne_positioning': 'Position a CNE operation',
        'operators_cna_positioning': 'Position a CNA operation',
        'operators_cna_use': 'Use a ready CNA operation',
    },
    'rd': {
        'rd_collection': 'Collection',
        'rd_initial_access': 'Initial access',
        'rd_lateral_movement': 'Lateral movement',
        'rd_effects': 'Effects',
    },
}
TITLES = {
    'analysts': 'Analysts',
    'collection': 'Collection staff',
    'operators': 'Operators',
    'rd': 'R&D, by capability family',
}
# The reference categorical palette in its fixed order, with a dash pattern and an end marker for
# each slot, so that no line is told apart by color alone.
SERIES = [
    ('#257de0', '-', 'o'),
    ('#f47230', '--', 's'),
    ('#00b894', '-.', '^'),
    ('#f2a600', ':', 'D'),
    ('#ee7fac', (0, (6, 2, 1, 2, 1, 2)), 'v'),
]
INK, SECOND, GRID = '#191919', '#666666', '#e3e3e3'


def sigmoid(x):
    return -math.expm1(-x) / (1 + math.exp(3 - x))


def ai_values():
    """(ai_eventual, ai_midpoint in years) of each role, read from a one-hour run of the model."""
    model = napkin.load_scenario(str(HERE / 'model.scn'))
    configuration = model.configuration
    configuration = replace(configuration, request=replace(configuration.request, horizon=1.0))
    record = napkin.run(model.program, configuration)
    names = [role for roles in ROLES.values() for role in roles]
    paths = [f'{role}.{value}' for role in names for value in ('ai_eventual', 'ai_midpoint')]
    found = {}
    for reading in napkin.read(record, model.program, paths, [0.0]):
        value = float(reading.values[0])
        if reading.path.endswith('.ai_midpoint'):
            value /= {'h': YEAR, 'year': 1.0, 'years': 1.0}[str(reading.unit)]
        found[reading.path] = value
    return {role: (found[f'{role}.ai_eventual'], found[f'{role}.ai_midpoint']) for role in names}


def main():
    values = ai_values()
    years = [k / 12 for k in range(MONTHS + 1)]
    curves = {
        role: [1 + (eventual - 1) * sigmoid(3 * year / midpoint) for year in years]
        for role, (eventual, midpoint) in values.items()
    }
    with open(HERE / 'task-curves.csv', 'w', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(['year', 'profession', 'task', 'multiplier'])
        for profession, roles in ROLES.items():
            for role in roles:
                task = role.removeprefix(f'{profession}_')
                for year, value in zip(years, curves[role], strict=True):
                    writer.writerow([repr(year), profession, task, repr(value)])

    figure = plt.figure(figsize=(13.6, 6.6), dpi=200, facecolor='white')
    grid = figure.add_gridspec(
        2,
        4,
        width_ratios=[1.0, 0.85, 1.0, 0.85],
        left=0.05,
        right=0.98,
        top=0.84,
        bottom=0.08,
        wspace=0.28,
        hspace=0.45,
    )
    figure.text(0.05, 0.95, 'AI productivity by task', fontsize=18, fontweight='bold', color=INK)
    figure.text(
        0.05,
        0.905,
        'Output per labor-hour relative to year 0. Tasks with identical curves share a line.',
        fontsize=10.5,
        color=SECOND,
    )
    top = max(max(curve) for curve in curves.values())
    for place, (profession, roles) in enumerate(ROLES.items()):
        row, column = divmod(place, 2)
        axes = figure.add_subplot(grid[row, 2 * column])
        legend = figure.add_subplot(grid[row, 2 * column + 1])
        # Roles whose curves are the same share a line and a legend row.
        lines = {}
        for role, label in roles.items():
            lines.setdefault(values[role], []).append(label)
        for slot, (key, labels) in enumerate(lines.items()):
            color, dash, marker = SERIES[slot]
            role = next(r for r in roles if values[r] == key)
            axes.plot(years, curves[role], color=color, linestyle=dash, linewidth=2, solid_capstyle='round')
            axes.plot(
                [years[-1]],
                [curves[role][-1]],
                marker=marker,
                markersize=8,
                color=color,
                markeredgecolor='white',
                markeredgewidth=2,
                clip_on=False,
            )
            y = 1 - (slot + 0.5) / 5.6
            legend.plot(
                [0.0, 0.11], [y, y], color=color, linestyle=dash, linewidth=2, transform=legend.transAxes
            )
            legend.plot(
                [0.11],
                [y],
                marker=marker,
                markersize=7,
                color=color,
                markeredgecolor='white',
                markeredgewidth=1.5,
                transform=legend.transAxes,
            )
            legend.text(
                0.15, y, '\n'.join(labels), va='center', fontsize=9, color=INK, transform=legend.transAxes
            )
            legend.text(
                1.0,
                y,
                f'{curves[role][-1]:.2f}×',
                va='center',
                ha='right',
                fontsize=9.5,
                fontweight='bold',
                color=INK,
                transform=legend.transAxes,
            )
        legend.text(
            0.15, 1.0, 'Task', fontsize=9, color=SECOND, fontweight='bold', transform=legend.transAxes
        )
        legend.text(
            1.0,
            1.0,
            'Year 5',
            ha='right',
            fontsize=9,
            color=SECOND,
            fontweight='bold',
            transform=legend.transAxes,
        )
        legend.axis('off')
        axes.set_title(TITLES[profession], loc='left', fontsize=13, fontweight='bold', color=INK, pad=8)
        axes.set_xlim(0, 5)
        axes.set_ylim(0.95, top + 0.1)
        axes.set_xticks(range(6))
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
