"""Assertions for a run continued from a breakpoint and the corresponding uninterrupted run.

A run that resumes from a checkpoint gives the record of the run that did not stop, bit for bit
(change 39). `assert_resume_parity` asks for that, and names the first difference."""

from collections import defaultdict
from dataclasses import fields, is_dataclass, replace
from itertools import pairwise
from math import isfinite
from numbers import Integral, Real

from napkin.engine.timeline.record import Reader
from napkin.program.checkpoint import Checkpoint
from tests.engine.band_contacts import decision_identity, paired_fire_details
from tests.engine.decision_trace import decisions

RESUME_TOLERANCE = 1e-4


def _compare(a, b, scales, path, scale=1.0):
    """Keep identities, choices and discrete counts exact. Scale numeric observations in their own units."""
    if isinstance(a, bool) or isinstance(b, bool):
        assert a is b, path
    elif a == b:
        return
    elif isinstance(a, Integral) and isinstance(b, Integral):
        raise AssertionError((path, a, b))
    elif isinstance(a, Real) and isinstance(b, Real):
        limit = RESUME_TOLERANCE * max(scale, abs(a), abs(b))
        assert isfinite(a) and isfinite(b) and abs(a - b) <= limit, (path, a, b, limit)
    elif isinstance(a, tuple) and isinstance(b, tuple):
        if a and isinstance(a[0], str):
            scale = scales.get(a[0], scale)
        for i, (left, right) in enumerate(zip(a, b, strict=True)):
            _compare(left, right, scales, (path, i), scale)
    elif is_dataclass(a) and type(a) is type(b):
        for field in fields(a):
            _compare(getattr(a, field.name), getattr(b, field.name), scales, (path, field.name), scale)
    else:
        raise AssertionError((path, a, b))


def _entries(left, right, scales, horizon):
    shifts = defaultdict(set)
    for a, b in zip(left, right, strict=True):
        assert decision_identity(a) == decision_identity(b), (a, b)
        times = [(a.t, b.t)]
        if a.kind == 'contact':
            times.append((a.detail('located'), b.detail('located')))
        for old, new in times:
            assert abs(old - new) <= 1e-6 * horizon, (a.part, old, new)
            shifts[old].add(new)
        if a.kind == 'draw':
            assert a.details == b.details
        elif a.kind == 'contact':
            # The identity contains the surface. The two clocks were checked above.
            def observations(entry):
                details = dict(entry.details)
                details.pop('located')
                details['near'] = tuple((origin, gap, band) for origin, _, gap, band in details['near'])
                return tuple(details.items())

            _compare(observations(a), observations(b), scales, ('contact', a.part))
        else:
            left_details, right_details = paired_fire_details(a, b)
            _compare(left_details, right_details, scales, (a.kind, a.part))
    return shifts


def _scales(reader):
    unit_scales = {
        name: reader.units.scale(v.unit) if v.unit else 1.0 for name, v in reader.plan.values.items()
    }
    return unit_scales | reader.comparison_scales


def assert_trace_prefix(program, configuration, straight, paused):
    """The trace before the pause follows the uninterrupted run through that moment."""
    prefix = decisions(paused.trace[:-1])
    _entries(
        decisions(straight.trace)[: len(prefix)],
        prefix,
        _scales(Reader(straight, program)),
        straight.manifest.horizon,
    )


def assert_same_manifest_settings(*records):
    """A resumed solver can use a different step sequence. Each record keeps its own check times, and
    the residues of its stocks to where it stopped (`Manifest.residues`)."""
    expected = replace(records[0].manifest, check_times=None, residues=())
    for record in records:
        assert replace(record.manifest, check_times=None, residues=()) == expected
        times = record.manifest.check_times
        assert times and times[0] == 0 and times[-1] == record.end
        assert all(earlier < later for earlier, later in pairwise(times))
        if record.failure is not None and (budget := record.failure.detail('budget')) is not None:
            charged = sum(h.charged_pieces() for h in record.histories if record.manifest.names(h.key))
            assert charged <= budget and record.failure.round == 0
            assert all(p.t < record.end for h in record.histories for p in h.pieces)


def _label(item, index):
    """The name of an item of a sequence in a path: the key of a history, the kind and part of an entry
    of the trace, else its index."""
    key = getattr(item, 'key', None)
    if key is not None:
        return f'[{key}]'
    if getattr(item, 'kind', None) is not None and getattr(item, 'part', None) is not None:
        return f'[{index}: {item.kind} {item.part} at {item.t}]'
    return f'[{index}]'


def _shown(value):
    text = repr(value)
    return text if len(text) <= 160 else text[:157] + '...'


def first_difference(a, b, path='run'):
    """Where two values first differ, as text, or None when they are equal: a dataclass field by field,
    a sequence item by item, a mapping key by key."""
    try:
        if a == b:
            return None
    except (TypeError, ValueError):  # an equality that is not a truth value, such as that of arrays
        pass
    if type(a) is type(b):
        if is_dataclass(a):
            for field in fields(a):
                found = first_difference(
                    getattr(a, field.name), getattr(b, field.name), f'{path}.{field.name}'
                )
                if found is not None:
                    return found
        elif isinstance(a, tuple | list):
            for index, (x, y) in enumerate(zip(a, b)):
                found = first_difference(x, y, path + _label(x, index))
                if found is not None:
                    return found
            if len(a) != len(b):
                return f'{path}: {len(a)} items, now {len(b)}'
        elif isinstance(a, dict):
            for key, value in a.items():
                if key not in b:
                    return f'{path}: no key {key!r} now'
                found = first_difference(value, b[key], f'{path}[{key!r}]')
                if found is not None:
                    return found
            new = [key for key in b if key not in a]
            if new:
                return f'{path}: the new key {new[0]!r}'
    return f'{path}: {_shown(a)}, now {_shown(b)}'


def assert_resume_parity(program, configuration, straight, resumed):
    """The resumed run (a record, or a checkpoint at a later stop) is the run that did not stop, bit for
    bit; else the message names the first difference. The comparison does not read the program and the
    configuration of the run."""
    assert type(straight) is type(resumed)
    difference = first_difference(straight, resumed)
    assert difference is None, f'the resumed run is not the run that did not stop: {difference}'
    assert_same_manifest_settings(straight.record if isinstance(straight, Checkpoint) else straight)
