"""What runs did to the entries of a run store on disk (`napkin/store.py`): the entries that they read
and the entries that they wrote. A run that the store holds reads its entry and marks it as used now.
A run that the store does not hold runs, and writes its entry whole to a new file, which takes the
place of the old file if there is one."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

# A time long before any test, in seconds: each entry is dated to it before the runs, so a read shows.
LONG_AGO = 1_000_000


def on_disk(directory, work):
    """The result of `work()` and what it did to the entries of the store in `directory`: the number of
    entries that it read (`read`) and the number that it wrote (`written`)."""
    before = {}
    for path in Path(directory).glob('??/*.run'):
        with contextlib.suppress(FileNotFoundError):
            os.utime(path, (LONG_AGO, LONG_AGO))
            before[path] = path.stat().st_ino
    found = work()
    read = written = 0
    for path in Path(directory).glob('??/*.run'):
        with contextlib.suppress(FileNotFoundError):
            stat = path.stat()
            if before.get(path) != stat.st_ino:
                written += 1
            elif stat.st_mtime != LONG_AGO:
                read += 1
    return found, {'read': read, 'written': written}
