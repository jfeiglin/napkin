"""Draw sweep-threshold.png from sweep-threshold.csv (`sweep_threshold.py`).

One panel for each scale of AI's dangers, each with the CNA share of every profession over the run for
each ceiling of decision-makers' AI. Ceilings past the point where the senior desk stops binding give
the same run, so they share one line. It needs matplotlib, which the engine does not. Run it from the
repository root:

    python prototypes/cyber_workforce_sketch/plot_threshold.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
TODAY = 0.25
PANELS = {0.0: 'No AI danger', 0.5: 'Half the central danger', 1.0: 'Central danger', 1.5: '1.5× the central danger'}
# The reference categorical palette in its fixed order, with a dash pattern and an end marker for each
# slot, so that no line is told apart by color alone (orange and aqua are below 3:1 on white).
SERIES = [('#257de0', '-', 'o'), ('#f47230', '--', 's'), ('#00b894', '-.', '^')]
INK, SECOND, GRID, REFERENCE = '#191919', '#666666', '#e3e3e3', '#9c9c9c'


def load():
    rows = list(csv.DictReader(open(HERE / 'sweep-threshold.csv')))
    runs = {}
    for row in rows:
        key = (float(row['danger']), float(row['decisions']))
        if row['cna_share'] != '':
            runs.setdefault(key, []).append((int(row['year']), float(row['cna_share'])))
        if row['failure']:
            runs.setdefault(('failed', key), True)
    return runs


def lines(runs, danger):
    """The decision ceilings of one panel, those whose runs are the same merged into one line."""
    found = []
    for decisions in sorted({d for (g, d) in runs if g == danger}):
        series = runs[(danger, decisions)]
        same = next((line for line in found if line['series'] == series), None)
        if same:
            same['ceilings'].append(decisions)
        else:
            found.append({'ceilings': [decisions], 'series': series, 'failed': ('failed', (danger, decisions)) in runs})
    return found


def label(ceilings):
    return f'{ceilings[0]:g}×' if len(ceilings) == 1 else f'{ceilings[0]:g}× to {ceilings[-1]:g}×'


def main():
    runs = load()
    figure, axes = plt.subplots(1, len(PANELS), figsize=(13, 4.9), dpi=200, sharey=True, facecolor='white')
    figure.subplots_adjust(left=0.06, right=0.985, top=0.72, bottom=0.13, wspace=0.08)
    figure.text(0.06, 0.94, 'Where the effects mission breaks out', fontsize=17, fontweight='bold', color=INK)
    figure.text(
        0.06,
        0.885,
        "CNA share of each profession over the run, by the strength of AI's dangers (panels) and the ceiling of "
        "decision-makers' AI (lines). Today: 25%.",
        fontsize=10.5,
        color=SECOND,
    )
    legend = []
    for ax, (danger, title) in zip(axes, PANELS.items(), strict=True):
        ax.axhline(TODAY, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        for slot, line in enumerate(lines(runs, danger)):
            color, dash, marker = SERIES[slot]
            years, share = zip(*line['series'], strict=True)
            ax.plot(years, share, color=color, linestyle=dash, linewidth=2, solid_capstyle='round', zorder=3)
            end = 'X' if line['failed'] else marker
            ax.plot([years[-1]], [share[-1]], marker=end, markersize=8, color=color, markeredgecolor='white',
                    markeredgewidth=2, clip_on=False, zorder=4)
            if danger == 0.0:
                legend.append((label(line['ceilings']), color, dash, marker))
            if line['failed']:
                ax.annotate(f'run stopped, year {years[-1]}', (years[-1], share[-1]), xytext=(-4, 10),
                            textcoords='offset points', ha='right', fontsize=8, color=SECOND)
        ax.set_title(title, fontsize=10.5, color=INK, loc='left', pad=8)
        ax.set_xlim(0, 15)
        ax.set_xticks([0, 5, 10, 15])
        ax.set_ylim(0.1, 0.42)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:.0%}'))
        ax.grid(axis='y', color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        for side in ('left', 'bottom'):
            ax.spines[side].set_color('#bdbdbd')
        ax.tick_params(colors=SECOND, labelsize=9, length=0)
        ax.set_xlabel('Model year', fontsize=9, color=SECOND)
    axes[0].annotate('today', (0, TODAY), xytext=(4, -5), textcoords='offset points', ha='left', va='top',
                     fontsize=8, color=SECOND)
    handles = [
        matplotlib.lines.Line2D([], [], color=color, linestyle=dash, marker=marker, linewidth=2, markersize=6,
                                markeredgecolor='white')
        for _, color, dash, marker in legend
    ]
    figure.legend(handles, [f"Decision-makers' AI {name}" for name, *_ in legend], loc='upper left',
                  bbox_to_anchor=(0.055, 0.86), ncol=len(handles), frameon=False, fontsize=9.5, labelcolor=INK,
                  handlelength=3)
    figure.savefig(HERE / 'sweep-threshold.png', facecolor='white')


if __name__ == '__main__':
    main()
