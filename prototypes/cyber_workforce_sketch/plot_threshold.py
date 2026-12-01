"""Draw sweep-threshold.png and sweep-threshold-edge.png from the sweeps' CSV files (`sweep_threshold.py`).

sweep-threshold.png has one panel for each scale of AI's dangers, each with the CNA share of every
profession over the run for each ceiling of decision-makers' AI (sweep-threshold.csv). Ceilings past
the point where the senior desk stops binding give the same run, so they share one line.

sweep-threshold-edge.png reads all three sweeps (the coarse one and the two refinements,
sweep-fine-danger.csv and sweep-fine-decisions.csv) at year 15: the CNA share along the danger scale
for each decision ceiling, and along the decision ceiling for each danger scale. A run that stopped
before year 15 shows its last reading, marked.

sweep-smoothing.png reads sweep-smooth-<variant>.csv: the CNA share at year 20 along the danger scale
(decisions 2x) for each variant that switches off one mechanism, beside the current model. It needs matplotlib, which the engine does not. Run it from the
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


def share_at(year=15):
    """{(decisions, danger): (CNA share at `year`, or the last before it, whether that is earlier)}."""
    found = {}
    for name in ('sweep-threshold.csv', 'sweep-fine-danger.csv', 'sweep-fine-decisions.csv'):
        for row in csv.DictReader(open(HERE / name)):
            if row['cna_share'] == '' or int(row['year']) > year:
                continue
            key = (float(row['decisions']), float(row['danger']))
            if key not in found or int(row['year']) >= found[key][2]:
                found[key] = (float(row['cna_share']), int(row['year']) < year, int(row['year']))
    return {k: v[:2] for k, v in found.items()}


def style(ax):
    ax.axhline(TODAY, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
    ax.set_ylim(0.1, 0.42)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:.0%}'))
    ax.grid(axis='y', color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        ax.spines[side].set_color('#bdbdbd')
    ax.tick_params(colors=SECOND, labelsize=9, length=0)


def edge():
    shares = share_at(15)
    figure, (left, right) = plt.subplots(1, 2, figsize=(12, 5), dpi=200, sharey=True, facecolor='white')
    figure.subplots_adjust(left=0.07, right=0.93, top=0.78, bottom=0.13, wspace=0.12)
    figure.text(0.07, 0.94, 'How sharp is the threshold?', fontsize=17, fontweight='bold', color=INK)
    figure.text(
        0.07,
        0.885,
        'CNA share of each profession at year 15, across all three sweeps. Today: 25%. '
        'A marker with a cross is a run that stopped earlier: its last reading.',
        fontsize=10.5,
        color=SECOND,
    )
    # Along the danger scale: one line for each decision ceiling, colored as in sweep-threshold.png. The
    # lines meet at high danger, so a legend names them.
    handles, names = [], []
    for slot, decisions in enumerate((1.3, 2.0, 3.0)):
        color, dash, marker = SERIES[slot]
        points = sorted((g, v) for (d, g), v in shares.items() if d == decisions)
        left.plot([g for g, _ in points], [v for _, (v, _) in points], color=color, linestyle=dash, linewidth=2,
                  zorder=3)
        for g, (v, early) in points:
            left.plot([g], [v], marker='X' if early else marker, markersize=7, color=color,
                      markeredgecolor='white', markeredgewidth=1.5, zorder=4)
        handles.append(matplotlib.lines.Line2D([], [], color=color, linestyle=dash, marker=marker, linewidth=2,
                                               markersize=6, markeredgecolor='white'))
        names.append(f"Decision-makers' AI {decisions:g}×" if decisions < 3 else "Decision-makers' AI 3× to 6×")
    left.set_title("Along AI's danger, for each ceiling of decision-makers' AI", fontsize=10.5, color=INK,
                   loc='left', pad=8)
    left.set_xlabel("Scale on AI's four danger strengths (1 = central)", fontsize=9, color=SECOND)
    left.set_xlim(0, 1.5)
    left.legend(handles, names, loc='upper right', frameon=False, fontsize=9, labelcolor=INK, handlelength=3)
    style(left)
    # Along the decision ceiling: one line for each danger scale, a magnitude, in one hue light to dark.
    ramp = {0.0: '#84b9f3', 0.5: '#338ced', 1.0: '#1b64be', 1.5: '#0e3d7e'}
    for danger, color in ramp.items():
        points = sorted((d, v) for (d, g), v in shares.items() if g == danger and d <= 3)
        right.plot([d for d, _ in points], [v for _, (v, _) in points], color=color, linewidth=2, zorder=3)
        for d, (v, early) in points:
            right.plot([d], [v], marker='X' if early else 'o', markersize=7, color=color, markeredgecolor='white',
                       markeredgewidth=1.5, zorder=4)
        last_d, (last_v, _) = points[-1]
        right.annotate(f'danger {danger:g}', (last_d, last_v), xytext=(8, 0), textcoords='offset points',
                       va='center', fontsize=9, color=INK, annotation_clip=False)
    right.set_title("Along decision-makers' AI, for each scale of danger", fontsize=10.5, color=INK, loc='left',
                    pad=8)
    right.set_xlabel("Ceiling of decision-makers' AI (3× to 6× give the same run)", fontsize=9, color=SECOND)
    right.set_xlim(1.3, 3)
    right.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:g}×'))
    style(right)
    left.annotate('today', (0, TODAY), xytext=(4, -5), textcoords='offset points', ha='left', va='top', fontsize=8,
                  color=SECOND)
    figure.savefig(HERE / 'sweep-threshold-edge.png', facecolor='white')


VARIANTS = {
    'adjust': 'Leadership moves\nall the way each year',
    'smoothing': "Leadership reads only\nlast year's returns",
    'respond': 'Leadership strongly\nfavours the better mission',
    'absorb': 'Each report worth the\nsame at any volume',
    'defender': "Defender's alertness\nheld at today's level",
}


def final_shares(variant, year=20):
    """{danger: (CNA share at `year` or the last reading before it, whether the run stopped earlier)}."""
    found = {}
    for row in csv.DictReader(open(HERE / f'sweep-smooth-{variant}.csv')):
        if row['cna_share'] == '' or int(row['year']) > year:
            continue
        danger = float(row['danger'])
        if danger not in found or int(row['year']) >= found[danger][2]:
            found[danger] = (float(row['cna_share']), int(row['year']) < year, int(row['year']))
    return {g: v[:2] for g, v in sorted(found.items())}


def smoothing():
    base = final_shares('base')
    figure, axes = plt.subplots(1, len(VARIANTS), figsize=(14, 4.6), dpi=200, sharey=True, facecolor='white')
    figure.subplots_adjust(left=0.05, right=0.99, top=0.66, bottom=0.14, wspace=0.08)
    figure.text(0.05, 0.94, 'What smooths the threshold', fontsize=17, fontweight='bold', color=INK)
    figure.text(
        0.05,
        0.885,
        "CNA share of each profession at year 20 against AI's danger (decision-makers' AI 2×), with one mechanism "
        'changed in each panel. A cross is a run that stopped earlier: its last reading.',
        fontsize=10.5,
        color=SECOND,
    )
    color, dash, marker = SERIES[0]
    for ax, (variant, title) in zip(axes, VARIANTS.items(), strict=True):
        ax.axhline(TODAY, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        dangers = list(base)
        ax.plot(dangers, [base[g][0] for g in dangers], color=REFERENCE, linewidth=2, linestyle='--', zorder=2)
        for g in dangers:
            ax.plot([g], [base[g][0]], marker='X' if base[g][1] else 'o', markersize=6, color=REFERENCE,
                    markeredgecolor='white', markeredgewidth=1.2, zorder=2)
        shares = final_shares(variant)
        ax.plot(list(shares), [v for v, _ in shares.values()], color=color, linestyle=dash, linewidth=2, zorder=3)
        for g, (v, early) in shares.items():
            ax.plot([g], [v], marker='X' if early else marker, markersize=7, color=color, markeredgecolor='white',
                    markeredgewidth=1.5, zorder=4)
        ax.set_title(title, fontsize=9.5, color=INK, loc='left', pad=8)
        ax.set_xlim(0.45, 1.15)
        ax.set_xticks([0.5, 0.7, 0.9, 1.1])
        ax.set_xlabel("Danger scale", fontsize=9, color=SECOND)
        style(ax)
        ax.set_ylim(0.08, 0.4)
    axes[0].annotate('today', (0.45, TODAY), xytext=(4, -5), textcoords='offset points', ha='left', va='top',
                     fontsize=8, color=SECOND)
    handles = [
        matplotlib.lines.Line2D([], [], color=color, linestyle=dash, marker=marker, linewidth=2, markersize=6,
                                markeredgecolor='white'),
        matplotlib.lines.Line2D([], [], color=REFERENCE, linestyle='--', marker='o', linewidth=2, markersize=6,
                                markeredgecolor='white'),
    ]
    figure.legend(handles, ['With the change', 'Current model'], loc='upper left', bbox_to_anchor=(0.045, 0.84),
                  ncol=2, frameon=False, fontsize=9.5, labelcolor=INK, handlelength=3)
    figure.savefig(HERE / 'sweep-smoothing.png', facecolor='white')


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
    edge()
    smoothing()


if __name__ == '__main__':
    main()
