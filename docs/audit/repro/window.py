"""Section 3.2 of the audit: Sparse did not see a condition that changes inside one step.

Usage, from the root of the repository:

    python docs/audit/repro/window.py one|two [DEPTH]

A level rises and falls once. A flow counts the hours while the level is at or above a mark.

one   feed -> level -> out. Each stock meets one flow on each side: the plan chooses Component.
two   feed_a -> level and feed_b -> level, each with half of the feed. The level is the same
      function of time. At the audit the stock with two inflows went to Sparse, which counted
      the hours wrong; since L3 the plan chooses Component for it too.

DEPTH is the distance of the mark below the peak, as a fraction of the peak (default 2e-6: the
level is above the mark for 12.6 h). Nothing is patched: the plan chooses each method itself.
Sparse sees the window since repair 1 (R1); `Configuration.method` runs a model on it.
"""

import math
import sys

from scipy.optimize import brentq

from napkin.engine import read, run
from napkin.engine.field import at_start
from napkin.engine.timeline import Plan, Run
from napkin.program.build import SOURCE, Builder, flow, formula, ifelse, input_, q, this, value
from napkin.program.config import Configuration, Request

UNITS = {'h': {'time': 1}, 'day': ({'time': 1}, 24)}
HORIZON = 300 * 24.0
ENTER, LEAVE = 0.0004, 0.00025


def level(when):
    return ENTER / (LEAVE - ENTER) * (math.exp(-ENTER * when) - math.exp(-LEAVE * when))


def program(kind, mark):
    b = Builder(UNITS)
    common = [
        input_('mark', '', 0.3),
        value('level', '', 0, scale=1),
        value('out', '', 0, scale=1),
        value('above', '', 0, scale=1),
        flow('go', this.level, this.out, request=formula(q(LEAVE, '1/h') * this.level)),
        flow(
            'count',
            SOURCE,
            this.above,
            request=formula(ifelse(this.level >= this.mark, q(1, '1/h'), q(0, '1/h'))),
        ),
    ]
    if kind == 'one':
        feeds = [
            value('feed', '', 1, scale=1),
            flow('come', this.feed, this.level, request=formula(q(ENTER, '1/h') * this.feed)),
        ]
    else:
        feeds = [
            value('feed_a', '', 0.5, scale=1),
            value('feed_b', '', 0.5, scale=1),
            flow('come_a', this.feed_a, this.level, request=formula(q(ENTER, '1/h') * this.feed_a)),
            flow('come_b', this.feed_b, this.level, request=formula(q(ENTER, '1/h') * this.feed_b)),
        ]
    cell = b.template('Cell', *common, *feeds)
    b.table('cells', cell, [{'mark': mark}])
    return b.finish()


def main():
    kind = sys.argv[1]
    depth = float(sys.argv[2]) if len(sys.argv) > 2 else 2e-6
    peak = math.log(LEAVE / ENTER) / (LEAVE - ENTER)
    mark = level(peak) * (1 - depth)
    over = brentq(lambda when: level(when) - mark, 0.0, peak, xtol=1e-12)
    under = brentq(lambda when: level(when) - mark, peak, HORIZON, xtol=1e-12)

    made = program(kind, mark)
    configuration = Configuration(Request(HORIZON))
    _, _, ways = at_start(Run(Plan.of(made, configuration)))
    print('methods that the plan chooses:', sorted({type(way).__name__ for way in ways}))
    record = run(made, configuration)
    print(f'the level is above the mark from {over:.3f} h to {under:.3f} h: exact {under - over:.6f} h')
    if record.failure is not None:
        print('failure:', record.failure.detail('message'))
        return
    (reading,) = read(record, made, ['cells[0].above'], [HORIZON])
    print(f'failure: none; hours above the mark that the engine counts: {reading.values[0]:.6f} h')


main()
