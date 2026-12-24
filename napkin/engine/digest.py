"""The digest of the engine: one SHA-256 of the code that a run can run (`engine_digest`).

A checkpoint names this digest (`Checkpoint.engine`, `timeline/checkpoints.py`), and a resume refuses a
checkpoint of another digest. The run store keys each run with it (`napkin/store.py`), so a change of
this code is a miss, never a stale result.

The digest covers every file whose change can change a run: each `*.py` file in the folders `engine/`,
`program/` and `core/` of the package, and the files `__init__.py`, `distributions.py`,
`expressions.py` and `session.py` at the top of the package (`FOLDERS`, `FILES`, `files`). These
files hold the code of a run from its program and its configuration, of a resume from a checkpoint,
and of a session that plays a run through its checkpoints (`session.py`). They also hold code that a
run does not import (the studies and the report of `engine/`, the builder of `program/`): a change
there is a miss too. The compiler (`model/`), the commands and the store are outside the digest: a run
reads its program, not the text that the compiler read.

The files are read once, when this module is first imported. So the digest names the code that the
process loaded, also when its files change while a long process runs.

`digest_of` is the one rule for the digest of a set of files. `tools/verify.py digest` applies it to
the tests and the tools.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import DEFAULT, chosen

# The folder of the package, to which the paths in the digest are relative.
PACKAGE = Path(__file__).resolve().parents[1]
FOLDERS = ('engine', 'program', 'core')
FILES = ('__init__.py', 'distributions.py', 'expressions.py', 'session.py')


def _name(path, root):
    return path.relative_to(root).as_posix()


def files():
    """The files of the package that the digest covers (see the module), in the order of their paths."""
    found = [path for folder in FOLDERS for path in (PACKAGE / folder).rglob('*.py')]
    return sorted([*found, *(PACKAGE / name for name in FILES)], key=lambda path: _name(path, PACKAGE))


def digest_of(paths, root):
    """The SHA-256 of files: of each, in the order of its path relative to `root`, that path and the
    SHA-256 of its bytes."""
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda path: _name(path, root)):
        digest.update(_name(path, root).encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


_DIGEST = digest_of(files(), PACKAGE)


def engine_digest():
    """The digest of the engine that this process runs (see the module): of its code, and of its name where
    `NAPKIN_ENGINE` chooses another engine than the default one (`napkin.engine.chosen`). So the store never
    gives a run of one engine for a run of another, and no engine goes on with a checkpoint of another."""
    name = chosen()
    return _DIGEST if name == DEFAULT else hashlib.sha256(f'{name} {_DIGEST}'.encode()).hexdigest()
