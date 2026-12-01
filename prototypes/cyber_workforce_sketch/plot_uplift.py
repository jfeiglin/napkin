"""Draw sweep-uplift.png from sweep-uplift.csv (`sweep_uplift.py`).

Three panels against AI's uplift, one line for each scale of AI's dangers: the CNA effects executed a
year, those that succeed, and those that do harm (a wrong or stale target, or an effect that overshoots
into collateral damage), each as a multiple of today's (the run with no AI), at the last year of each
run. Lines join the runs that reached the horizon; a run that stopped early is a cross at its last
year, not joined. It needs matplotlib. Run it from the
repository root:

    python prototypes/cyber_workforce_sketch/plot_uplift.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
INK, SECOND, GRID, REFERENCE = '#191919', '#666666', '#e3e3e3', '#9c9c9c'
# AI's danger is a magnitude: one hue, light to dark (the reference palette's blue ramp).
RAMP = {0.0: '#84b9f3', 0.5: '#2370cd', 1.0: '#0e3d7e'}
NAMES = {0.0: 'No AI danger', 0.5: 'Half the central danger', 1.0: 'Central danger'}


def load():
    runs = {}
    for row in csv.DictReader(open(HERE / 'sweep-uplift.csv')):
        if row['executed'] == '':
            continue
        runs.setdefault((float(row['uplift']), float(row['danger'])), {})[int(row['year'])] = row
    return runs


def measures(series):
    """Executed, successful and harmful effects a year in the last year of a run, and that year."""
    last = max(series)
    row, before = series[last], series[last - 1]
    executed = float(row['executed']) - float(before['executed'])
    harmful = float(row['wrong']) + float(row['unintended']) * float(row['overshoot'])
    return {'executed': executed, 'successful': executed * float(row['success']), 'harmful': executed * harmful}, last


def main():
    runs = load()
    horizon = max(max(series) for series in runs.values())
    today, _ = measures(runs[(0.0, 0.0)])
    panels = {
        'executed': 'Effects executed a year',
        'successful': 'Effects that succeed a year',
        'harmful': 'Effects that do harm a year',
    }
    figure, axes = plt.subplots(1, 3, figsize=(13, 5.6), dpi=200, facecolor='white')
    figure.subplots_adjust(left=0.06, right=0.87, top=0.70, bottom=0.12, wspace=0.32)
    figure.text(0.06, 0.95, 'How much more CNA, and how much more harm, as AI improves', fontsize=17,
                fontweight='bold', color=INK)
    figure.text(
        0.06,
        0.905,
        f'Year {horizon:g}, as a multiple of today (no AI: {today["executed"]:.1f} executed, '
        f'{today["successful"]:.1f} succeed, {today["harmful"]:.1f} do harm a year). '
        'Harm: a wrong or stale target, or collateral damage.',
        fontsize=10,
        color=SECOND,
    )
    figure.text(0.06, 0.875, 'A cross is a run that stopped early (an engine limit), at its last year.',
                fontsize=10, color=SECOND)
    for ax, (key, title) in zip(axes, panels.items(), strict=True):
        ax.axhline(1, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        for danger, color in RAMP.items():
            points = sorted((u, *measures(s)) for (u, g), s in runs.items() if g == danger)
            done = [(u, m[key] / today[key]) for u, m, last in points if last == horizon]
            ax.plot([u for u, _ in done], [y for _, y in done], color=color, linewidth=2, zorder=3)
            ax.plot([u for u, _ in done], [y for _, y in done], linestyle='none', marker='o', markersize=6,
                    color=color, markeredgecolor='white', markeredgewidth=1.5, zorder=4)
            for u, m, last in points:
                if last < horizon:
                    y = m[key] / today[key]
                    ax.plot([u], [y], marker='X', markersize=8, color=color, markeredgecolor='white',
                            markeredgewidth=1.5, zorder=4)
                    ax.annotate(f'year {last}', (u, y), xytext=(6, -2), textcoords='offset points', fontsize=7.5,
                                color=SECOND, va='top')
            if key == 'harmful':
                ax.annotate(NAMES[danger], done[-1], xytext=(10, 0), textcoords='offset points',
                            va='center', fontsize=9, color=INK, annotation_clip=False)
        ax.set_title(title, fontsize=10.5, color=INK, loc='left', pad=8)
        ax.set_xlabel("AI's uplift (1 = the central curves)", fontsize=9, color=SECOND)
        ax.set_xticks([0, 0.5, 1, 2, 3])
        ax.set_ylim(bottom=0)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:g}×'))
        ax.grid(axis='y', color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        for side in ('left', 'bottom'):
            ax.spines[side].set_color('#bdbdbd')
        ax.tick_params(colors=SECOND, labelsize=9, length=0)
    axes[0].annotate('today', (0, 1), xytext=(4, -5), textcoords='offset points', ha='left', va='top', fontsize=8,
                     color=SECOND)
    handles = [matplotlib.lines.Line2D([], [], color=c, linewidth=2, marker='o', markersize=6, markeredgecolor='white')
               for c in RAMP.values()]
    figure.legend(handles, list(NAMES.values()), loc='upper left', bbox_to_anchor=(0.055, 0.845), ncol=3,
                  frameon=False, fontsize=9.5, labelcolor=INK)
    figure.savefig(HERE / 'sweep-uplift.png', facecolor='white')


if __name__ == '__main__':
    main()
