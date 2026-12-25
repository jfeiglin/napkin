"""A push or a pull that meets its target leaves the face of its stock free (`sharing._Model._stock`).

In a chain of full stocks each stock passes its inflow on, whatever its flows ask. The raised rates meet the inflow
within their roundoff only, and that roundoff must not decide whether the stock limits its inflow: the next stock of
the chain would then ask without end, and the run would stop with `sharing_undetermined`."""

import random

import pytest

from napkin.engine import read, run
from napkin.model.compile import compile_text

UNITS = {'h': {'time': 1}, 'L': {'volume': 1}}


def level(text, path, at):
    model = compile_text(text, UNITS)
    record = run(model.program, model.configuration)
    assert record.failure is None, record.failure
    (found,) = read(record, model.program, [path], [at])
    return found.values[0]


def chain(fill, requests, end='SINK'):
    """Full stocks in a row: `fill` enters the first, and each passes its content on."""
    rows = ['scenario "x"', '    horizon 1 h', 'a:', '    out: L = 0 L in [0 L,]']
    rows += [f'    s{k}: L = 8 L in [0 L, 8 L]' for k in range(len(requests))]
    rows += ['    flow fill: SOURCE -> this.s0', f'        request = {fill!r} L/h']
    for k, asked in enumerate(requests):
        sink = f'this.s{k + 1}' if k + 1 < len(requests) else 'this.out'
        rows += [f'    flow f{k}: this.s{k} -> {sink}', f'        request = {asked!r} L/h']
    return '\n'.join(rows) + '\n'


def test_a_request_at_one_roundoff_from_a_round_number():
    """The last digit of a request changed the answer of the run."""
    for last in (0.5318999999999999, 0.5319, 0.53190000000000015):
        assert level(chain(1.773, [1.2, last]), 'a.out', 1.0) == pytest.approx(1.773, rel=1e-12)


@pytest.mark.parametrize('seed', range(40))
def test_full_stocks_pass_their_inflow_on(seed):
    """The requests are below the inflow, so each stock stays full."""
    rng = random.Random(seed)
    fill = rng.uniform(1, 3)
    requests = [rng.uniform(0, fill) for _ in range(rng.randint(2, 6))]
    assert level(chain(fill, requests), 'a.out', 1.0) == pytest.approx(fill, rel=1e-12)


def test_a_chain_whose_first_stock_gets_empty():
    """`c` is full, so `h` carries its capacity, and `g` brings as much. `b` empties, and from then on it pulls `f`,
    which has no capacity, up to what `g` can take: each flow carries the capacity of `h`."""
    text = """scenario "x"
    horizon 3 h
a:
    b: L = 0.01 L in [0 L,]
    c: L = 2 L in [0 L, 2 L]
    d: L = 0 L in [0 L,]
    flow f: SOURCE -> this.b
        request = 0.005952 L/h
    flow g: this.b -> this.c
        request = 0.02083 L/h
    flow h: this.c -> this.d
        capacity = 0.014192172 L/h
"""
    assert level(text, 'a.b', 3.0) == pytest.approx(0.0, abs=1e-12)
    assert level(text, 'a.d', 3.0) == pytest.approx(3 * 0.014192172, rel=1e-12)
    assert level(text, 'a.f.actual_rate', 3.0) == pytest.approx(0.014192172, rel=1e-12)
