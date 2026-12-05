"""The diagnostics of the compiler, and the records of a basis.

A diagnostic is a dict with a code, a path, a message and a severity (`diagnostic`). A `ModelError`
holds the diagnostics of a model that cannot be compiled or run.
"""

from __future__ import annotations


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
