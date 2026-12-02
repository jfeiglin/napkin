"""Draw sweep-uplift.png and sweep-uplift-tipping.png from the uplift sweeps (`sweep_uplift.py`).

Both charts use only units a first-time reader knows: attacks (CNA effects executed) a year, harmful
attacks a year (on a wrong or stale target, or overshooting into collateral damage), and years. AI's
strength and AI's danger are named levels, not numbers; calibration.md says what each level means in
the model.

sweep-uplift.png: three heat maps over AI's strength and AI's danger, in year 20: attacks a year,
harmful attacks a year, and the years until attacks a year double from today (sweep-uplift.csv and
sweep-uplift-quarter.csv).

sweep-uplift-tipping.png: attacks a year in year 20 against AI's strength, for today's assumptions and
two more cautious ones (leaders need more confidence before they delegate, sweep-uplift-bar08.csv;
know-how further from taking off, sweep-uplift-mid16.csv), one panel for each level of AI's danger.

A run that stopped early (an engine limit) has no year-20 value: a grey cell names its last year in the
heat maps, and a cross marks its last reading in the tipping chart. It needs matplotlib. Run it
from the repository root:

    python prototypes/cyber_workforce_sketch/plot_uplift.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, to_rgb  # noqa: E402

HERE = Path(__file__).resolve().parent
INK, SECOND, GRID, REFERENCE = '#191919', '#666666', '#e3e3e3', '#9c9c9c'
# AI's strength (the scale on every profession's AI gain) and AI's danger, as named levels.
STRENGTH = {0: 'None', 0.25: 'Very small', 0.5: 'Small', 1: 'Central\nestimate', 2: 'Large', 3: 'Very large'}
DANGER = {0.0: 'None', 0.5: 'Some', 1.0: 'Full\n(central estimate)'}
# A magnitude: one hue, light to dark (the reference palette's blue ramp).
RAMP = LinearSegmentedColormap.from_list('blue', ['#cce3fd', '#84b9f3', '#338ced', '#1b64be', '#0e3d7e'])
RAMP.set_bad('#eeeeee')


def load(*names):
    runs = {}
    for name in names:
        for row in csv.DictReader(open(HERE / name)):
            if row['executed'] == '':
                continue
            runs.setdefault((float(row['uplift']), float(row['danger'])), {})[int(row['year'])] = row
    return runs


def yearly(series, year):
    """Attacks and harmful attacks in one year of a run."""
    row, before = series[year], series[year - 1]
    attacks = float(row['executed']) - float(before['executed'])
    harm = float(row['wrong']) + float(row['unintended']) * float(row['overshoot'])
    return attacks, attacks * harm


def outcome(series, today):
    """Attacks and harmful attacks a year in the last year of a run, the years until attacks a year
    first reach twice today's (None if never), and the last year."""
    last = max(series)
    attacks, harmful = yearly(series, last)
    doubled = next((y for y in range(1, last + 1) if yearly(series, y)[0] >= 2 * today), None)
    return attacks, harmful, doubled, last


def style(ax):
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        ax.spines[side].set_color('#bdbdbd')
    ax.tick_params(colors=SECOND, labelsize=9, length=0)


def heatmaps():
    runs = load('sweep-uplift.csv', 'sweep-uplift-quarter.csv')
    horizon = max(max(s) for s in runs.values())
    today = yearly(runs[(0.0, 0.0)], horizon)
    strengths, dangers = list(STRENGTH), list(DANGER)
    panels = [
        ('Attacks a year', lambda o: o[0], lambda v: f'{v:.1f}'),
        ('Harmful attacks a year', lambda o: o[1], lambda v: f'{v:.1f}'),
        ('Years until attacks a year double', lambda o: o[2], lambda v: '—' if v is None else f'{v}'),
    ]
    figure, axes = plt.subplots(1, 3, figsize=(15, 5.2), dpi=200, facecolor='white')
    figure.subplots_adjust(left=0.09, right=0.99, top=0.72, bottom=0.17, wspace=0.12)
    figure.text(0.09, 0.95, 'How much CNA, and how much harm, as AI gets stronger', fontsize=17, fontweight='bold',
                color=INK)
    figure.text(0.09, 0.905, f'In year {horizon}. Today, without AI: {today[0]:.1f} attacks a year, {today[1]:.1f} of them '
                'harmful (a wrong or stale target, or collateral damage). All numbers are illustrative.', fontsize=10,
                color=SECOND)
    figure.text(0.09, 0.875, '— : attacks never double within the 20 years.   Grey: the run stopped early (an engine '
                'limit), so it has no year-20 value.', fontsize=10, color=SECOND)
    for ax, (title, pick, text) in zip(axes, panels, strict=True):
        grid, notes = [], []
        for danger in dangers:
            row, note = [], []
            for strength in strengths:
                o = outcome(runs[(strength, danger)], today[0])
                row.append(pick(o))
                note.append(o[3] < horizon)
            grid.append(row)
            notes.append(note)
        values = [v for r, n in zip(grid, notes) for v, stopped in zip(r, n) if v is not None and not stopped]
        top = max(values) if values else 1
        shade = [[(v if v is not None else 0) / top for v in r] for r in grid]
        if title.startswith('Years'):
            # Sooner is more: shade the years so that the fastest doubling is darkest; never is blank.
            shade = [[0 if v is None else 1 - (v - 1) / top for v in r] for r in grid]
        shade = [[float('nan') if notes[i][j] else v for j, v in enumerate(r)] for i, r in enumerate(shade)]
        ax.imshow(shade, cmap=RAMP, vmin=0, vmax=1, aspect='auto')
        for i, r in enumerate(grid):
            for j, v in enumerate(r):
                if notes[i][j]:
                    last = outcome(runs[(strengths[j], dangers[i])], today[0])[3]
                    ax.text(j, i, f'stopped\nyear {last}', ha='center', va='center', fontsize=8.5, color=SECOND)
                    continue
                red, green, blue = to_rgb(RAMP(shade[i][j]))
                ink = 'white' if 0.299 * red + 0.587 * green + 0.114 * blue < 0.55 else INK
                ax.text(j, i, text(v), ha='center', va='center', fontsize=10, color=ink)
        ax.set_title(title, fontsize=11, color=INK, loc='left', pad=8)
        ax.set_xticks(range(len(strengths)))
        ax.set_xticklabels([STRENGTH[s] for s in strengths], fontsize=8.5)
        ax.set_yticks(range(len(dangers)))
        ax.set_yticklabels([DANGER[d] for d in dangers] if ax is axes[0] else [], fontsize=9)
        ax.set_xlabel("AI's strength", fontsize=9, color=SECOND)
        if ax is axes[0]:
            ax.set_ylabel("Danger from AI", fontsize=9, color=SECOND)
        style(ax)
        for side in ('left', 'bottom'):
            ax.spines[side].set_visible(False)
    figure.savefig(HERE / 'sweep-uplift.png', facecolor='white')


PLACEMENTS = {
    "Today's assumptions": ('sweep-uplift.csv', 'sweep-uplift-quarter.csv'),
    'Leaders need more confidence before they delegate': ('sweep-uplift-bar08.csv',),
    'Know-how further from taking off': ('sweep-uplift-mid16.csv',),
}
# The reference categorical palette in its fixed order, with a dash pattern and a marker for each slot.
SERIES = [('#257de0', '-', 'o'), ('#f47230', '--', 's'), ('#00b894', '-.', '^')]


def tipping():
    strengths = [0, 0.25, 0.5, 1, 2]
    figure, axes = plt.subplots(1, 3, figsize=(13, 5.4), dpi=200, sharey=True, facecolor='white')
    figure.subplots_adjust(left=0.06, right=0.98, top=0.68, bottom=0.14, wspace=0.08)
    figure.text(0.06, 0.95, 'How much AI it takes to tip CNA into many more attacks', fontsize=17, fontweight='bold',
                color=INK)
    figure.text(0.06, 0.905, 'Attacks a year in year 20, for today\'s assumptions and two more cautious ones. All '
                'numbers are illustrative.', fontsize=10, color=SECOND)
    figure.text(0.06, 0.875, 'A cross is a run that stopped early (an engine limit), at its last year.', fontsize=10,
                color=SECOND)
    handles = []
    today = None
    for slot, (name, files) in enumerate(PLACEMENTS.items()):
        runs = load(*files)
        horizon = max(max(s) for s in runs.values())
        today = yearly(runs[(0.0, 0.0)], horizon)[0]
        color, dash, marker = SERIES[slot]
        for ax, danger in zip(axes, DANGER, strict=True):
            points = [(k, *outcome(runs[(s, danger)], today)) for k, s in enumerate(strengths) if (s, danger) in runs]
            done = [(k, a) for k, a, _, _, last in points if last == horizon]
            ax.plot([k for k, _ in done], [a for _, a in done], color=color, linestyle=dash, linewidth=2, zorder=3)
            ax.plot([k for k, _ in done], [a for _, a in done], linestyle='none', marker=marker, markersize=6,
                    color=color, markeredgecolor='white', markeredgewidth=1.5, zorder=4)
            for k, a, _, _, last in points:
                if last < horizon:
                    ax.plot([k], [a], marker='X', markersize=8, color=color, markeredgecolor='white',
                            markeredgewidth=1.5, zorder=4)
        handles.append(matplotlib.lines.Line2D([], [], color=color, linestyle=dash, marker=marker, linewidth=2,
                                               markersize=6, markeredgecolor='white'))
    for ax, danger in zip(axes, DANGER, strict=True):
        ax.axhline(today, color=REFERENCE, linewidth=1, linestyle=(0, (2, 2)), zorder=1)
        ax.set_title('Danger from AI: ' + DANGER[danger].replace('\n', ' '), fontsize=10.5, color=INK, loc='left', pad=8)
        ax.set_xlabel("AI's strength", fontsize=9, color=SECOND)
        ax.set_xticks(range(len(strengths)))
        ax.set_xticklabels([STRENGTH[s] for s in strengths], fontsize=8.5)
        ax.set_ylim(0, 26)
        ax.grid(axis='y', color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        style(ax)
    axes[0].set_ylabel('Attacks a year', fontsize=9, color=SECOND)
    axes[0].annotate(f'today: {today:.1f} a year', (4, today), xytext=(-2, 4), textcoords='offset points', ha='right',
                     fontsize=8, color=SECOND)
    figure.legend(handles, list(PLACEMENTS), loc='upper left', bbox_to_anchor=(0.055, 0.845), ncol=3, frameon=False,
                  fontsize=9.5, labelcolor=INK, handlelength=3)
    figure.savefig(HERE / 'sweep-uplift-tipping.png', facecolor='white')


def main():
    heatmaps()
    tipping()


if __name__ == '__main__':
    main()
