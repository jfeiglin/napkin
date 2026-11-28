"""Diagnostics, frozen data and the names of the flat structure that the engine runs.

A scenario builds into one flat structure for each set of options that set start states
(docs/python-api.md). The name of each part of an entity is qualified (`entity.member`); an output
of the main keeps its own name. An event is `entity.event`, and each of its outcomes
`entity.event.outcome`. Expressions are rewritten to these names, so the engine evaluates them in
one flat environment. Derived symbols the engine maintains end in a reserved suffix: `<event>__count`,
`<event>__time` (the last occurrence, valid when the count is positive) and `<mode>__entered` (when
the current value was entered).
"""

from __future__ import annotations

import copyreg
import re
from collections.abc import Mapping
from types import MappingProxyType

# The version of the language, which the model hash covers (docs/language/README.md): the identity of a model
# changes with the language, never with the version of the package. It imports nothing of the package's
# root, so the run store's key does not read the root's exports (docs/engine/README.md, "The run store").
LANGUAGE_VERSION = '0.0.1'
EVENT_TIME_TOLERANCE_H = 1e-8
RESERVED = '__'
COUNT, TIME, ENTERED = '__count', '__time', '__entered'
# The names of the values that an event reads when it fires (`lower/expressions.Firing`): `entity.event__draw0`.
FIRING_VALUE = re.compile(r'__(?:draw|delayed)[0-9]+$')


def basis_records(basis):
    """The records of a resolved basis: one record, or each record of a list of two or more."""
    if basis is None:
        return []
    return list(basis) if isinstance(basis, (list, tuple)) else [basis]


def diagnostic(code, path, message, severity='error', **extra):
    return {'code': code, 'path': path, 'message': str(message), 'severity': severity, **extra}


class ModelError(ValueError):
    """A model that cannot be compiled or run, with structured diagnostics (code, path, message)."""

    def __init__(self, diagnostics):
        if isinstance(diagnostics, str):
            diagnostics = [diagnostic('model', '', diagnostics)]
        self.diagnostics = list(diagnostics)
        super().__init__('; '.join(f'{d.get("path", "")}: {d["message"]}' for d in self.diagnostics))


def _frozen_mapping(items):
    return MappingProxyType(items)


# A completed study carries frozen model data; it pickles as plain items and is frozen again on
# loading, so studies can be evaluated in one process and read in another.
copyreg.pickle(MappingProxyType, lambda mapping: (_frozen_mapping, (dict(mapping),)))


# The module of the typed parts of a compiled model (`structure.py`), which imports nothing from here.
TYPED = 'napkin.model.structure'


def freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(item) for item in value)
    return value


# The types that a model and a report hold, tested by their exact type before the general rule.
_MAPPINGS = (dict, MappingProxyType)
_SEQUENCES = (list, tuple)
_PLAIN = (str, int, float, bool, type(None))


def thaw(value):
    """Plain data that the caller can change: each mapping a dict, each tuple a list. A typed part of
    a compiled model is an error (see `structure.thawed`)."""
    kind = type(value)
    if kind in _MAPPINGS:
        return {key: thaw(item) for key, item in value.items()}
    if kind in _SEQUENCES:
        return [thaw(item) for item in value]
    if kind in _PLAIN:
        return value
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(item) for item in value]
    if kind.__module__ == TYPED:
        # A typed part is no plain data. To give it back as it is would let a caller go on with a
        # record where it asked for a copy that it can change.
        raise TypeError(f'thaw takes plain data, not a {kind.__name__}: use its plain()')
    return value


# The distributions of numbers that an event can draw when it fires, with their parameters in order.
DRAWN = {
    'uniform': ('min', 'max'),
    'triangular': ('min', 'mode', 'max'),
    'pert': ('min', 'mode', 'max'),
    'loguniform': ('min', 'max'),
    'normal': ('mean', 'sd', 'min', 'max'),
    'lognormal': ('median', 'gsd', 'min', 'max'),
    'beta': ('a', 'b'),
}
