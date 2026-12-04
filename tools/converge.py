"""How near the runs of the verify cases come to their converged answers: python -m tools.converge.

    python -m tools.converge [CASE ...] [--set quick|all|timing|repro] [--cases FILE] [--jobs N] [--bound B]

Each case of `tools.verify` (named, each case of a set, or each name of a file, one in each line) runs
twice: with its own numerics, and with the numerics of a converged answer (`CONVERGED`: `rtol` 1e-12,
`atol_factor` 1e-13). Each run gives its readings (`verify._readings`): what `read` gives of each value
that the record lists, at its check times and at even times. At each time that both runs read, each
number of the run gives two differences from the converged one:

- relative to the converged value itself, where that value is more than `FLOOR` times the largest
  size of its series (near zero, a difference relative to the value says nothing);
- relative to the largest size of its series.

One line for each case gives the worst of each, and where the worst relative to the value is. The last
line counts the cases by that worst (`BANDS`). With `--bound`, the exit status is 1 when a case is above
it, or fails.
"""

import argparse
import concurrent.futures
import math
import os
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from tools import verify

CONVERGED = (('rtol', 1e-12), ('atol_factor', 1e-13))
FLOOR = 1e-3
BANDS = (1e-4, 1e-6, 1e-8, 1e-10)


def _number(value):
    return isinstance(value, float) and math.isfinite(value)


def readings(case):
    """The readings of a case with its own numerics and with `CONVERGED`, which override them."""
    from napkin.engine import run

    model = verify._model(case)
    keys = verify._keys(model, case)
    found = []
    for numerics in (case.numerics, (*case.numerics, *CONVERGED)):
        configuration = verify._configuration(model, replace(case, numerics=numerics), keys)
        found.append(verify._readings(model, run(model.program, configuration)))
    return found


def worst(own, converged):
    """The worst difference of the readings `own` from the readings `converged` at the times that both
    read: (difference relative to the value, path, time, own value, converged value), and the worst
    difference relative to the largest size of a series."""
    column = {t: i for i, t in enumerate(converged['times'])}
    common = [(i, column[t]) for i, t in enumerate(own['times']) if t in column]
    series = dict(zip(converged['paths'], converged['values'], strict=True))
    by_value, by_scale = (0.0, None, None, None, None), 0.0
    for path, values in zip(own['paths'], own['values'], strict=True):
        best = series.get(path)
        if best is None:
            continue
        scale = max((abs(v) for v in best if _number(v)), default=0.0)
        if scale == 0:  # a series of zeros has no size to compare with
            continue
        for i, j in common:
            a, b = values[i], best[j]
            if not (_number(a) and _number(b)) or a == b:
                continue
            by_scale = max(by_scale, abs(a - b) / scale)
            if abs(b) > FLOOR * scale:
                relative = abs(a - b) / abs(b)
                if relative > by_value[0]:
                    by_value = (relative, path, own['times'][i], a, b)
    return by_value, by_scale


def one(case):
    try:
        return case.name, worst(*readings(case)), None
    except Exception as problem:  # a case that fails is a result too
        return case.name, None, f'{type(problem).__name__}: {problem}'


def chosen(names, kind, listed):
    known = {case.name: case for each in ('quick', 'all', 'timing', 'repro') for case in verify.cases(each)}
    names = [*names, *(Path(listed).read_text().split() if listed else ())]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise SystemExit(f'not a case of tools.verify: {", ".join(unknown)}')
    return [known[name] for name in names] + (verify.cases(kind) if kind else [])


def band(relative):
    return next((f'>{limit:g}' for limit in BANDS if relative > limit), f'<={BANDS[-1]:g}')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m tools.converge', description=__doc__.split('\n')[0])
    parser.add_argument('cases', nargs='*')
    parser.add_argument('--set', choices=('quick', 'all', 'timing', 'repro'))
    parser.add_argument('--cases', dest='listed', help='a file of case names, one in each line')
    parser.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument('--bound', type=float, help='exit with 1 when a case differs by more than this')
    options = parser.parse_args(argv)
    os.environ.setdefault('NAPKIN_STORE', 'off')
    found, above = Counter(), False
    with concurrent.futures.ProcessPoolExecutor(max_workers=options.jobs) as pool:
        for name, result, error in pool.map(one, chosen(options.cases, options.set, options.listed)):
            if error is not None:
                print(f'{"failed":>9}  {"":9}  {name}  {error}', flush=True)
                found['failed'] += 1
                above = True
                continue
            (relative, path, t, own, best), scaled = result
            where = '' if path is None else f'{path} at {t:g}: {own!r}, converged {best!r}'
            print(f'{relative:9.3g}  {scaled:9.3g}  {name}  {where}', flush=True)
            found[band(relative)] += 1
            above |= options.bound is not None and relative > options.bound
    print('cases by the worst difference relative to the value:', dict(found))
    return 1 if above and options.bound is not None else 0


if __name__ == '__main__':
    sys.exit(main())
