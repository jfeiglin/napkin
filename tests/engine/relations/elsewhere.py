"""The work of the other process of `running.resumed_elsewhere`: run a case of a folder, resume its checkpoint,
and write the bytes of the two records there. The name of a fault of `broken.py` asks for that broken engine."""

import pickle
import sys
from pathlib import Path

from napkin import engine
from napkin.program.canonical import value_bytes
from napkin.program.checkpoint import Checkpoint
from napkin.session import Session
from tests.engine.relations import broken
from tests.engine.relations.broken import Broken


def main(folder, fault=''):
    door = Broken(getattr(broken, fault)) if fault else engine
    # The folder is the work of the parent process, on this machine.
    case = pickle.loads((folder / 'case').read_bytes())
    (folder / 'whole').write_bytes(value_bytes(door.run(case.program, case.configuration)))
    if (folder / 'checkpoint').exists():
        program = door.program(case.program) if fault else case.program
        found = Session.load(folder / 'checkpoint', program).checkpoint
        while isinstance(found, Checkpoint):
            found = door.resume(case.program, found)
        (folder / 'resumed').write_bytes(value_bytes(found))


if __name__ == '__main__':
    main(Path(sys.argv[1]), *sys.argv[2:])
