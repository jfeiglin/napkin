"""`docs/audit/repro/report_cost.py` (section 3.10 of the audit): the report of a run cost more than the
read of the same values. The text of `napkin run` built the evidence trail of each value, which it
does not print, and the proofs walked the read graph of the program again for each value (repair 12).
The script times the run, the read and the two reports of iv_fluid_shortage. A limit of time depends
on the machine, so the tests count the work of the reports in place of their time: the report of
the text builds no proof and no trail, and gives the values of the read; the report with the trails
finds what each part of the program reads once, for all the values."""

import re
import runpy
import sys
from collections import Counter
from pathlib import Path

import pytest

from napkin import read
from napkin.engine import reports as reporting
from napkin.program.proofs import Proofs

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'docs' / 'audit' / 'repro' / 'report_cost.py'
FOLDER = ROOT / 'scenarios' / 'iv_fluid_shortage'
NUMBER = r'(\d+\.\d+)'


@pytest.fixture(scope='module')
def script():
    """The functions of the script, without its run."""
    return runpy.run_path(str(SCRIPT))


def test_the_script_times_the_run_the_read_and_the_two_reports(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), str(FOLDER)])
    runpy.run_path(str(SCRIPT), run_name='__main__')
    head, times = capsys.readouterr().out.splitlines()
    assert re.fullmatch(rf"{re.escape(str(FOLDER))}, run '\w+': \d+ values", head), head
    assert re.fullmatch(
        rf'  run {NUMBER} s; read {NUMBER} s; report {NUMBER} s without trails, {NUMBER} s with trails', times
    ), times


def test_the_report_of_the_text_builds_no_proof_and_the_trails_read_each_part_once(script, monkeypatch):
    model, name, configuration, record, _, paths = script['case'](FOLDER)
    assert len(paths) > 100

    class Refused:
        def __init__(self, *args, **kwargs):
            raise AssertionError('the report of the text built the proofs of a trail')

    with monkeypatch.context() as patched:
        patched.setattr(reporting, 'Proofs', Refused)
        text = script['reported'](model, name, configuration, record, paths, False)
    # The values of the read, but for a status display, which the report shows with its rating.
    readings = read(record, model.program, paths, [record.end])
    pairs = [(value.values, reading.values) for value, reading in zip(text.values, readings, strict=True)]
    plain = [(shown, values) for shown, values in pairs if not isinstance(shown[0], reporting.Shown)]
    assert len(plain) > 100 and all(shown == values for shown, values in plain)
    assert all(value.trail is None for value in text.values) and text.records is None

    found = Counter()
    edges = Proofs._edges

    def counted(self, part, index, places):
        found[part] += 1
        return edges(self, part, index, places)

    monkeypatch.setattr(Proofs, '_edges', counted)
    full = script['reported'](model, name, configuration, record, paths, True)
    assert [value.values for value in full.values] == [value.values for value in text.values]
    parts = [(used.kind, used.origin, used.owner) for value in full.values for used in value.trail]
    assert {(part.kind, part.origin, part.owner) for part in found} == set(parts)
    # Each value has a trail of its own, so the trails name the parts many times (15,438 times 249
    # parts at 0c0aaba); what each part reads was found once.
    assert len(parts) > 10 * len(found) and set(found.values()) == {1}
