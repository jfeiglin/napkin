"""One segment of the continuous part of a run: the step that an engine takes between two moments.

`advance` is that step. The timeline engine (`engine/timeline/component.py`) takes it for one
connected set of stores and flows. It gives the step a system, the state that changes, a field and
the context of the run (`system.Context`); the step reads nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...core.errors import ExpressionError
from .integrate import numerical_segment, segment_roots
from .kernels import Classifier, affine_segment, compartment_solution


@dataclass
class Advance:
    """What `advance` found from the present time and state of a run: `end` and `solution`, the
    segment, as a function of the time that gives the state. `exact` says that a closed form gives
    it; else `numerical` is the result of the solver, whose accepted steps the caller checks.
    `targets` are the bounds that the state reaches at the end ({quantity index: bound}).
    """

    end: float | None = None
    solution: Any = None
    targets: dict | None = None
    exact: bool = False
    numerical: Any = None


def advance(system, run, field, context, end):
    """The segment from `run.time` and `run.y` as far as `end`: a closed form where the structure of
    the segment proves one (`kernels`), else the solver (`integrate.numerical_segment`). The caller
    has cleared the faces of the segment before (`run.right_faces`, `run.zero_faces`)."""
    s, environment = system, field.environment
    roots, descriptors = segment_roots(s, run)
    derivative = field.rates(run.time, run.y)
    initial_rates = field.delivered
    classifier = Classifier(s, run, environment)
    try:
        exact = affine_segment(s, run, classifier, derivative, descriptors, end)
        if exact is not None:
            exact[1].leg_rates = initial_rates
        else:
            exact, repayment_surfaces = compartment_solution(s, run, field, classifier, end, descriptors)
    except ExpressionError:
        # A closed form reads a fixed part that has no value now, on a side that the rates do not
        # take (spec: a conditional evaluates only its selected side): the solver integrates the
        # segment, and its rates read only what they take.
        exact, repayment_surfaces = None, []
    if exact is not None:
        reached, solution, targets = exact
        return Advance(end=reached, solution=solution, targets=targets, exact=True)
    solution, located = numerical_segment(s, run, field, context, roots, end, repayment_surfaces)
    return Advance(end=float(solution.t[-1]), solution=solution.sol, targets=located, numerical=solution)
