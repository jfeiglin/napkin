"""Nothing replays a run (docs/design/decisions.md, change 39): "A checkpoint holds the whole state of the
run." And: "Nothing replays a run: not the plan, not a session, and not the reader of a record."

That a restored run goes on as the run that did not stop is a matter of runs:
`tests/engine/test_instances_of_a_method.py` and `tests/engine/test_restore_is_live.py`.
"""

import re
from pathlib import Path

NAPKIN = Path(__file__).resolve().parents[2] / 'napkin'


def test_no_module_names_a_replay():
    found = [path for path in NAPKIN.rglob('*.py') if re.search('replay', path.read_text(), re.IGNORECASE)]
    assert found == []
