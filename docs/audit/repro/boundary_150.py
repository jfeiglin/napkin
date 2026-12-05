"""Section 3.3 of the audit: one more stock changes a failure into a result.

Usage, from the root of the repository:

    python docs/audit/repro/boundary_150.py PAD

The model is a chain of four stocks a -> b -> c -> d with rates that read a.water, so b and c
rest on their lower bound between two flows with moving rates. PAD more stocks each fill from
outside at a rate that reads a.water, which puts them in the same set. The set has 4 + PAD
stocks. At the audit, the plan chose Component for a set of at most 150 stocks (`plan.LIMIT`), and
Component stopped where a stock rests on its bound between two flows whose rates move:

    PAD = 146   150 stocks: the plan chose Component, and the run stopped at 0 h
    PAD = 147   151 stocks: the plan chose Sparse, and the run completed

Since L3 the plan chooses Component at any size, and Component holds such a stock: both runs
complete, with the same values.
"""

import sys

from napkin.engine import read
from napkin.engine.timeline import Plan, Run
from napkin.program.build import SOURCE, Builder, flow, formula, named, q, this, value
from napkin.program.config import Configuration, Request

UNITS = {'L': {'volume': 1}, 'h': {'time': 1}}
HORIZON = 0.25


def program(pad):
    b = Builder(UNITS)
    b.entity('a', value('water', 'L', 100, lower=0))
    previous = 'a'
    for name, hours in (('b', 4), ('c', 2), ('d', 1)):
        b.entity(
            name,
            value('water', 'L', 0, lower=0),
            flow(
                'fill', named(previous).water, this.water, request=formula(named('a').water / q(hours, 'h'))
            ),
        )
        previous = name
    for i in range(pad):
        b.entity(
            f'p{i}',
            value('water', 'L', 0, lower=0),
            flow('fill', SOURCE, this.water, request=formula(named('a').water / q(8, 'h'))),
        )
    return b.finish()


def main():
    pad = int(sys.argv[1])
    model = program(pad)
    plan = Plan.of(model, Configuration(Request(HORIZON)))
    print(
        f'{4 + pad} stocks; sets of the plan (method, stocks):',
        sorted((s.way, len(s.stores)) for s in plan.sets),
    )
    record = Run(plan).run()
    if record.failure is not None:
        print(f'failure at t = {float(record.failure.t):g} h: {record.failure.detail("message")}')
        return
    paths = ['a.water', 'b.water', 'c.water', 'd.water']
    values = [round(row.values[0], 6) for row in read(record, model, paths, [HORIZON])]
    print(f'failure: none; a, b, c, d at {HORIZON:g} h: {values}')


main()
