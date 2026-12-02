"""Draw sweep-uplift.png and sweep-uplift-tipping.png from the uplift sweeps (`sweep_uplift.py`).

Three panels against AI's uplift, one line for each scale of AI's dangers: the CNA effects executed a
year, those that succeed, and those that do harm (a wrong or stale target, or an effect that overshoots
into collateral damage), each as the change in percent from the same settings with AI held at 1x (the
run with no AI; AI's dangers scale with its gain, so they vanish there too), at the last year of each
run. Lines join the runs that reached the horizon; a run that stopped early is a cross at its last
year, not joined.

sweep-uplift-tipping.png compares where today sits against the tipping point: today's placement
(sweep-uplift.csv and sweep-uplift-quarter.csv), a delegation bar of 0.8 instead of 0.7
(sweep-uplift-bar08.csv), and know-how further below the learning curve's steep part, a midpoint of
16 lessons instead of 12.5 (sweep-uplift-mid16.csv, from its own recalibrated copy of the model). One
panel for each scale of AI's dangers, the effects executed a year against AI's uplift, as the change
in percent from each placement's own run with AI held at 1x. It needs matplotlib. Run it from the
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


def load(*names):
    runs = {}
    for name in names or ('sweep-uplift.csv',):
        for row in csv.DictReader(open(HERE / name)):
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


def change(value, baseline):
    """The change from the same settings with AI held at 1x (no AI), in percent."""
    return (value / baseline - 1) * 100


PERCENT = matplotlib.ticker.FuncFormatter(lambda v, _: f'{v:+,.0f}%' if v else '0%')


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
        f'Year {horizon:g}: change from the same settings with AI held at 1× ({today["executed"]:.1f} executed, '
        f'{today["successful"]:.1f} succeed, {today["harmful"]:.1f} do harm a year). '
        'Harm: a wrong or stale target, or collateral damage.',
        fontsize=10,
        color=SECOND,
    )
    figure.text(0.06, 0.875, 'A cross is a run that stopped early (an engine limit), at its last year.',
                fontsize=10, color=SECOND)
    for ax, (key, title) in zip(axes, panels.items(), strict=True):
        ax.axhline(0, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        for danger, color in RAMP.items():
            points = sorted((u, *measures(s)) for (u, g), s in runs.items() if g == danger)
            done = [(u, change(m[key], today[key])) for u, m, last in points if last == horizon]
            ax.plot([u for u, _ in done], [y for _, y in done], color=color, linewidth=2, zorder=3)
            ax.plot([u for u, _ in done], [y for _, y in done], linestyle='none', marker='o', markersize=6,
                    color=color, markeredgecolor='white', markeredgewidth=1.5, zorder=4)
            for u, m, last in points:
                if last < horizon:
                    y = change(m[key], today[key])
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
        ax.set_ylim(bottom=-100)
        ax.yaxis.set_major_formatter(PERCENT)
        ax.grid(axis='y', color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        for side in ('left', 'bottom'):
            ax.spines[side].set_color('#bdbdbd')
        ax.tick_params(colors=SECOND, labelsize=9, length=0)
    axes[0].annotate('AI at 1×', (0, 0), xytext=(4, -5), textcoords='offset points', ha='left', va='top', fontsize=8,
                     color=SECOND)
    handles = [matplotlib.lines.Line2D([], [], color=c, linewidth=2, marker='o', markersize=6, markeredgecolor='white')
               for c in RAMP.values()]
    figure.legend(handles, list(NAMES.values()), loc='upper left', bbox_to_anchor=(0.055, 0.845), ncol=3,
                  frameon=False, fontsize=9.5, labelcolor=INK)
    figure.savefig(HERE / 'sweep-uplift.png', facecolor='white')
    tipping()


PLACEMENTS = {
    "Today's placement": ('sweep-uplift.csv', 'sweep-uplift-quarter.csv'),
    'Leaders need more confidence to delegate (bar 0.8)': ('sweep-uplift-bar08.csv',),
    'Know-how further below the steep part (midpoint 16)': ('sweep-uplift-mid16.csv',),
}
# The reference categorical palette in its fixed order, with a dash pattern and a marker for each slot.
SERIES = [('#257de0', '-', 'o'), ('#f47230', '--', 's'), ('#00b894', '-.', '^')]


def tipping():
    uplifts = [0, 0.25, 0.5, 1, 2]
    figure, axes = plt.subplots(1, 3, figsize=(13, 5.4), dpi=200, sharey=True, facecolor='white')
    figure.subplots_adjust(left=0.06, right=0.98, top=0.68, bottom=0.12, wspace=0.08)
    figure.text(0.06, 0.95, 'How much AI it takes to tip CNA into much more', fontsize=17, fontweight='bold',
                color=INK)
    figure.text(0.06, 0.905, 'Effects executed a year in year 20: change from the same placement with AI held at 1×, for '
                'three placements of today against the tipping point.', fontsize=10, color=SECOND)
    figure.text(0.06, 0.875, 'A cross is a run that stopped early (an engine limit), at its last year.', fontsize=10,
                color=SECOND)
    handles = []
    for slot, (name, files) in enumerate(PLACEMENTS.items()):
        runs = load(*files)
        horizon = max(max(series) for series in runs.values())
        today, _ = measures(runs[(0.0, 0.0)])
        color, dash, marker = SERIES[slot]
        for ax, danger in zip(axes, RAMP, strict=True):
            points = [(u, *measures(runs[(u, danger)])) for u in uplifts if (u, danger) in runs]
            done = [(u, change(m['executed'], today['executed'])) for u, m, last in points if last == horizon]
            ax.plot([u for u, _ in done], [y for _, y in done], color=color, linestyle=dash, linewidth=2, zorder=3)
            ax.plot([u for u, _ in done], [y for _, y in done], linestyle='none', marker=marker, markersize=6,
                    color=color, markeredgecolor='white', markeredgewidth=1.5, zorder=4)
            for u, m, last in points:
                if last < horizon:
                    ax.plot([u], [change(m['executed'], today['executed'])], marker='X', markersize=8, color=color,
                            markeredgecolor='white', markeredgewidth=1.5, zorder=4)
        handles.append(matplotlib.lines.Line2D([], [], color=color, linestyle=dash, marker=marker, linewidth=2,
                                               markersize=6, markeredgecolor='white'))
    for ax, danger in zip(axes, RAMP, strict=True):
        ax.axhline(0, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        ax.set_title(NAMES[danger], fontsize=10.5, color=INK, loc='left', pad=8)
        ax.set_xlabel("AI's uplift (1 = the central curves)", fontsize=9, color=SECOND)
        ax.set_xticks(uplifts)
        ax.set_xticklabels(['0', '¼', '½', '1', '2'])
        ax.set_ylim(-20, 420)
        ax.yaxis.set_major_formatter(PERCENT)
        ax.grid(axis='y', color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        for side in ('left', 'bottom'):
            ax.spines[side].set_color('#bdbdbd')
        ax.tick_params(colors=SECOND, labelsize=9, length=0)
    axes[0].annotate('AI at 1×', (2, 0), xytext=(-2, 4), textcoords='offset points', ha='right', fontsize=8,
                     color=SECOND)
    figure.legend(handles, list(PLACEMENTS), loc='upper left', bbox_to_anchor=(0.055, 0.845), ncol=3, frameon=False,
                  fontsize=9.5, labelcolor=INK, handlelength=3)
    figure.savefig(HERE / 'sweep-uplift-tipping.png', facecolor='white')


if __name__ == '__main__':
    main()
