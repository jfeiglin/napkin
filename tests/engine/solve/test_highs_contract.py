"""The contract between the engine and HiGHS (docs/design/decisions.md, change 41).

The engine uses HiGHS through its public Python interface, `highspy`, and only
`napkin/engine/solve/highs.py` imports it. The solve library (`solve/kept.py`, `scaled.py`), the
allocation at the bounds of a component (`allocation.py`) and the saved state of a run
(`timeline/saved.py`) read the names of that module. A release of highspy can rename,
move or change a part of the interface. These tests fail first, before a run gives another answer:

- the installed library is the version that `requirements.lock` pins, and `pyproject.toml` admits it;
- only the one module reads the library, and only its public names; no module reads the copy of
  HiGHS that SciPy bundles;
- each name, method, field and option of HiGHS that the engine uses exists;
- the engine's two paths to HiGHS give linprog's answers: `highs.solve` (the allocation at the
  bounds of a component) and a kept instance (`Kept`, the solve library), on a feasible, an
  infeasible and an unbounded program, and on warm starts from a basis that goes through the saved
  form of `saved.py`. The QP of the distance method gives its closed form.
"""

import ast
import importlib.metadata
import re
import tomllib
from pathlib import Path

import numpy as np
import pytest
from packaging.requirements import Requirement
from scipy.optimize import linprog

from napkin.engine.numerics import HIGHS_FEASIBILITY
from napkin.engine.solve import highs
from napkin.engine.solve.kept import OPTIMAL, Kept, Status, quadratic

ROOT = Path(__file__).resolve().parents[3]
# The one module that imports the library; the library, and the copy of HiGHS that SciPy bundles.
ACCESSOR = 'napkin/engine/solve/highs.py'
LIBRARY, BUNDLED = 'highspy', 'scipy.optimize._highspy'

# The parts of HiGHS that the engine uses: the methods of an instance, the fields of the data that it
# takes and gives, the members of its statuses and formats, and the options that it reads and sets by
# name (solve/highs.py, kept.py, ranked.py, fair.py, distance.py; timeline/saved.py).
METHODS = (
    'passOptions',
    'passModel',
    'passHessian',
    'run',
    'getModelStatus',
    'getInfo',
    'getSolution',
    'getBasis',
    'setBasis',
    'getLp',
    'getOptions',
    'getOptionValue',
    'setOptionValue',
    'getRowEntries',
    'changeColsCost',
    'changeColsBounds',
    'changeRowBounds',
    'addCols',
    'addRows',
    'deleteCols',
    'deleteRows',
)
FIELDS = {
    'HighsLp': (
        'num_col_',
        'num_row_',
        'a_matrix_',
        'col_cost_',
        'col_lower_',
        'col_upper_',
        'row_lower_',
        'row_upper_',
    ),
    'HighsHessian': ('dim_', 'format_', 'start_', 'index_', 'value_'),
    'HighsBasis': ('valid', 'alien', 'col_status', 'row_status'),
    'HighsOptions': (
        'presolve',
        'highs_debug_level',
        'log_to_console',
        'output_flag',
        'simplex_strategy',
        'primal_feasibility_tolerance',
        'small_matrix_value',
    ),
}
MATRIX = ('num_col_', 'num_row_', 'format_', 'start_', 'index_', 'value_')
INFO = ('objective_function_value', 'simplex_iteration_count', 'qp_iteration_count')
SOLUTION = ('col_value', 'col_dual', 'row_value', 'row_dual')
MEMBERS = {
    'MatrixFormat': ('kColwise',),
    'HessianFormat': ('kTriangular',),
    'HighsStatus': ('kOk', 'kError'),
    'HighsModelStatus': (
        'kOptimal',
        'kModelEmpty',
        'kInfeasible',
        'kUnbounded',
        'kUnboundedOrInfeasible',
        'kSolveError',
        'kIterationLimit',
    ),
    'HighsBasisStatus': ('kBasic', 'kLower', 'kUpper', 'kZero'),
}
OPTIONS = (
    'primal_feasibility_tolerance',
    'dual_feasibility_tolerance',
    'simplex_strategy',
    'qp_iteration_limit',
)

# max x + 2y with x + y <= 4, x + 3y <= 6, 0 <= x <= 3, 0 <= y: the vertices (0, 0), (3, 0), (3, 1)
# and (0, 2) give 0, 3, 5 and 4, so the one optimum is (3, 1).
FEASIBLE = ([-1.0, -2.0], [[1.0, 1.0], [1.0, 3.0]], [4.0, 6.0], [(0.0, 3.0), (0.0, np.inf)])
# x + y <= 4 and -x - y <= -5: no point holds both.
INFEASIBLE = ([1.0, 1.0], [[1.0, 1.0], [-1.0, -1.0]], [4.0, -5.0], [(0.0, np.inf), (0.0, np.inf)])
# min -x with x - y <= 1 and x, y >= 0: x = 1 + y grows without end.
UNBOUNDED = ([-1.0, 0.0], [[1.0, -1.0]], [1.0], [(0.0, np.inf), (0.0, np.inf)])


def reference(c, a_ub, b_ub, bounds):
    return linprog(c, A_ub=a_ub, b_ub=b_ub, bounds=bounds, method='highs')


def kept(c, a_ub, b_ub, bounds, basis=None):
    """A kept instance of the program (rows `a_ub x <= b_ub`), as a declared solver makes one."""
    a_ub, b_ub, bounds = np.array(a_ub), np.array(b_ub), np.array(bounds)
    made = Kept.of(a_ub, np.full(len(b_ub), -np.inf), b_ub, bounds[:, 0], bounds[:, 1], basis)
    made.set_cost(np.array(c))
    return made


def names(path):
    """The dotted names that a file reads of the library or of SciPy's copy: what it imports (a `from`
    import gives its module and each name that it takes) and each attribute that it reads of the
    module `highspy`."""
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            found = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            found = [node.module, *(f'{node.module}.{alias.name}' for alias in node.names)]
        elif (
            isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == LIBRARY
        ):
            found = [f'{LIBRARY}.{node.attr}']
        else:
            continue
        yield from (name for name in found if name.split('.')[0] == LIBRARY or name.startswith(BUNDLED))


def test_the_installed_library_is_the_pinned_version():
    pins = re.findall(r'^highspy==(\S+)$', (ROOT / 'requirements.lock').read_text(), re.MULTILINE)
    assert len(pins) == 1
    assert importlib.metadata.version('highspy') == pins[0]
    # highspy has the version of the solver that it holds
    assert highs.Highs().version() == pins[0]
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']
    wanted = [Requirement(text) for text in project['dependencies'] if Requirement(text).name == 'highspy']
    assert len(wanted) == 1 and wanted[0].specifier.contains(pins[0])


def test_only_the_accessor_reads_the_library_and_only_its_public_names():
    found = {}
    for path in sorted((ROOT / 'napkin').rglob('*.py')):
        for name in names(path):
            found.setdefault(path.relative_to(ROOT).as_posix(), set()).add(name)
    assert list(found) == [ACCESSOR]
    # no private module or name of highspy (`highspy._core`, `highspy._Highs`), and not SciPy's copy
    private = [name for name in found[ACCESSOR] if any(part.startswith('_') for part in name.split('.'))]
    assert private == []
    assert 'highspy.Highs' in found[ACCESSOR]


def test_each_part_of_highs_that_the_engine_uses_exists():
    solver = highs.Highs()
    assert [name for name in METHODS if not callable(getattr(solver, name, None))] == []
    for kind, names in FIELDS.items():
        made = getattr(highs, kind)()
        assert [name for name in names if not hasattr(made, name)] == [], kind
    assert [name for name in MATRIX if not hasattr(highs.HighsLp().a_matrix_, name)] == []
    assert [name for name in INFO if not hasattr(solver.getInfo(), name)] == []
    assert [name for name in SOLUTION if not hasattr(solver.getSolution(), name)] == []
    for kind, names in MEMBERS.items():
        assert [name for name in names if not hasattr(getattr(highs, kind), name)] == [], kind
    for name in OPTIONS:
        assert solver.getOptionValue(name)[0] == highs.HighsStatus.kOk, name
    # the solver's infinity is the float infinity, as linprog and the engine's bounds write it
    assert highs.kHighsInf == np.inf
    # the engine's one name for the feasibility tolerance of HiGHS is the solver's default
    assert solver.getOptionValue('primal_feasibility_tolerance')[1] == HIGHS_FEASIBILITY
    # a saved basis holds each status as its number (`saved.py`), and the number gives the status back
    for status in MEMBERS['HighsBasisStatus']:
        member = getattr(highs.HighsBasisStatus, status)
        assert highs.HighsBasisStatus(int(member)) == member


def test_the_fast_path_gives_linprogs_answers():
    for program in (FEASIBLE, INFEASIBLE, UNBOUNDED):
        c, a_ub, b_ub, bounds = program
        got, want = highs.solve(c, a_ub, b_ub, None, None, bounds), reference(*program)
        assert (got.success, got.status) == (want.success, want.status)
        if want.success:
            assert got.x.tobytes() == want.x.tobytes()
    assert reference(*FEASIBLE).x.tolist() == [3.0, 1.0]
    assert (reference(*INFEASIBLE).status, reference(*UNBOUNDED).status) == (2, 3)


def test_a_kept_instance_gives_linprogs_answers():
    found = kept(*FEASIBLE).run()
    assert found.status == OPTIMAL and found.answered
    assert found.x == pytest.approx(reference(*FEASIBLE).x, rel=0, abs=1e-12)
    assert found.objective == pytest.approx(reference(*FEASIBLE).fun, rel=0, abs=1e-12)
    assert kept(*INFEASIBLE).run().status == Status.kInfeasible
    assert kept(*UNBOUNDED).run().status in (Status.kUnbounded, Status.kUnboundedOrInfeasible)


def test_a_warm_start_from_a_saved_basis_gives_linprogs_answers():
    first = kept(*FEASIBLE)
    assert first.run().status == OPTIMAL
    # the basis as `saved.py` saves it (numbers) and restores it (statuses)
    basis = first.s.getBasis()
    saved = (tuple(int(each) for each in basis.col_status), tuple(int(each) for each in basis.row_status))
    restored = tuple([highs.HighsBasisStatus(each) for each in part] for part in saved)
    again = kept(*FEASIBLE, basis=restored).run()
    # the basis is optimal, so the run takes no iteration
    assert (again.status, again.iterations) == (OPTIMAL, 0)
    assert again.x.tolist() == first.run().x.tolist()
    # a new cost on the same instance runs from the last basis, as a declared solver's next program
    # does: min -2x - y moves the optimum to (3, 1) still, and min -y to (0, 2)
    for cost, optimum in (([-2.0, -1.0], [3.0, 1.0]), ([0.0, -1.0], [0.0, 2.0])):
        first.set_cost(np.array(cost))
        found = first.run()
        want = reference(cost, *FEASIBLE[1:])
        assert found.status == OPTIMAL and want.x.tolist() == optimum
        assert found.x == pytest.approx(want.x, rel=0, abs=1e-12)


def test_the_qp_of_the_distance_method_gives_its_closed_form():
    # min 1/2 sum w (x - target)^2 within the bounds, with a row that does not bind: each unknown
    # takes its target, cut to its bounds; one with no weight has no target and stays feasible
    target, weight = np.array([2.0, 3.0, -1.0]), np.array([1.0, 4.0, 0.0])
    lower, upper = np.zeros(3), np.array([1.0, 5.0, 2.0])
    status, x, _ = quadratic(
        np.ones((1, 3)), np.array([-np.inf]), np.array([10.0]), lower, upper, target, weight, 100
    )
    assert status == OPTIMAL
    # the QP of HiGHS stops within its own tolerances: 7.5e-8 from the target here
    assert x[:2] == pytest.approx([1.0, 3.0], rel=0, abs=1e-6)
    assert lower[2] <= x[2] <= upper[2]
