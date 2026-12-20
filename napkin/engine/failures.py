"""The failures of a run, and the other exceptions of the engine (docs/engine/README.md, "When a run
stops").

A run that cannot go on stops with a `SimulationError`. Its message tells in words what stopped the
run. Its `kind` names the rule that stopped it: one of `KINDS`, one kind for each rule, whichever part
of the engine finds it. Its `details` hold what the failure found, as data. The failure entry of the
record keeps the message and the kind. A test reads the kind, not the words. A message writes a time
with the digits that tell it from every other time (`napkin.core.errors.digits`).

`Outside` refuses a part of a program that the engine does not run. A run that meets one stops with a
failure of its kind (`kind_of`), as it stops with a `SimulationError`: no exception of the engine
leaves a run.

`InternalFault` is a check of the engine on its own work that fails: a defect of the engine, not of
the program. It is no `SimulationError` and no error that a handler of the engine catches (a
`ValueError`, an `ArithmeticError`, a `LookupError`, a `RuntimeError`), so that no handler takes it as
a failure of the program, as a value or as a step to try again. A run that meets it stops with a
failure of the kind `internal` (`Run._go`), at 0 h where the plan meets it (`timeline.run`), so
that a study of many runs goes on; anywhere else it leaves as it is.
"""

from __future__ import annotations

import os
from functools import partial

from ..core.errors import ExpressionError

# Whether the engine finds each answer that it keeps, or that a fast path gives, again, and stops with
# an `InternalFault` where the two differ: `NAPKIN_VERIFY_FAST_PATHS=1` in the environment. The run that
# this checks is not the run of the general paths. Local sharing (`sharing.share`) compares the answer
# of a fast path with that of the general path within the band of the part (`sharing._checked`):
# `numerics.SHARING_AGREE` of the largest number that its values are made of or are, and the roundoff of
# the products and quotients that underflow (`numerics.UNDERFLOW_ROUNDOFF`). The run keeps the answer of
# the fast path. A read of the step cap that a step keeps (`Sparse._read_field`) is made again from the
# steady values of the step (`Vector.steady`) and the last answer of the network (`Sparse._answer`): it
# evaluates no setting, and the network only where what the connections ask changed. A kept prediction
# of a condition finds its times within `numerics.KEPT_CONTACT` of the time of the run and one hour
# (`Triggers._same_forecast`). The other users compare what they find again with what they kept, bit for
# bit or as equal findings, and the run goes on with one of the two, which are the same. A module reads
# the switch here at each use (`failures.FAST_PATHS_CHECKED`), so it has one switch. Its users: local
# sharing, the reads of the step cap that a step keeps (`Sparse._read_field`,
# `MovingDeclared._read_field`), the kept problem of a declared solver (`_DeclaredSolver._formed`), the kept
# derivative of a switch (`_Structure.slope`), the kept answer to a read of the rates of a set
# (`Sparse._read_values`), the kept reads of a round and the kept tables of what holds
# (`Triggers._read_once`, `Triggers._still`), the kept predictions and the searches that the run does
# not make again (`Triggers._kept_forecast`, `Triggers._of_the_moment`, `Triggers._later`), the kept
# findings about the structure of the plan (`kept.Kept.get`), and the entry of a line into its band in
# ratios of integers (`Triggers._line_entry`, in fractions from all five lines).
FAST_PATHS_CHECKED = os.environ.get('NAPKIN_VERIFY_FAST_PATHS') == '1'

# {kind: what stops the run}: the rules that can stop a run. A table in docs/engine/README.md gives
# each with the same words.
KINDS = {
    # The setup that the plan finds: the run stops at its start, or when an occurrence starts.
    'outside': (
        'The engine does not run a part of the program, or the part has a type error that the check '
        'of the program does not find. The plan refuses it at the start, or when the run first reads it.'
    ),
    'method_cannot_hold': (
        'A method cannot hold a connected set: the configuration chooses it for the set, or the set '
        'meets a limit of the method as the run goes.'
    ),
    'priority_flow': 'A priority at an endpoint names a flow that is not a flow of that endpoint.',
    'two_writers': 'Two solvers name one value in their solve_for.',
    'two_solvers': (
        'Two solvers meet in one calculation that the check of the program does not follow: a read '
        'through a where, a by, a lookup, a rate or a setting of a flow, a read of the members of a '
        'dynamic collection, a bound of a store that a solver determines, or a flow that an occurrence '
        'connects when it starts. One solver must own the joint decision.'
    ),
    'member_twice': 'A literal of a collection names one member two times.',
    'not_stored': 'A read of a stored value (`elapsed`) names a path that is no stored value.',
    'rate_relation': (
        'A request or a capacity reads a rate or a result that depends on it: a relation between '
        'rates needs a declared solver.'
    ),
    'moving_read': (
        'A connected set of stores reads a rate or a result of a declared solver whose answer moves '
        'between moments, and the engine does not integrate the two sets together.'
    ),
    'reversed_range': 'The lower end of a range is above its upper end.',
    'assertion': 'An assertion of the program does not hold.',
    # Values.
    'reads_itself': 'A value reads itself: a starting value, a formula or a comparison scale.',
    'read_too_early': (
        'A value is read before it has a value: a rate before its flows settle, or a result before '
        'its first solve.'
    ),
    'outside_range': 'A value is outside its range: at the start, after a write or after a move.',
    'past_bound': 'The flows move a store past one of its bounds by more than its tolerance.',
    'not_finite': 'A value, a state or the amount of a write is not a finite number.',
    'bad_setting': 'A request or a capacity is below zero or is not a number, or a request is not finite.',
    'bad_amount': 'A move takes an amount that is below zero or is not finite.',
    'bad_duration': 'A delay or the time of a reset is not a duration of zero or more.',
    'type_error': (
        'A statement meets a part of the wrong type as the run goes: an assignment to what is no '
        'value, or a start of what is no event.'
    ),
    'evaluation': (
        'An expression cannot be evaluated, for example because of a division by zero, or a read of a '
        'collection finds no member: `min` or `max` of an empty collection, or a keyed read below its '
        'first key.'
    ),
    'no_moment': 'A read asks for the mean or the standard deviation of a distribution that has none.',
    'no_outcome': 'No eligible outcome of a categorical draw has a weight.',
    'switch_draw': 'A switch draws from a distribution that is not categorical.',
    # Occurrences and limits.
    'frozen': 'A write, a move or a flow changes a store of a finished occurrence, which is frozen.',
    'retirement': (
        'An occurrence finishes while a store of its own holds more than the band of a residue of the '
        'store at zero.'
    ),
    'occurrence_limit': (
        'An event starts more occurrences than `max_occurrences` allows, or more active occurrences '
        'than `max_active` allows.'
    ),
    'round_limit': (
        'At one time, the run makes more rounds, or more segments of no length, than `max_rounds` allows.'
    ),
    'evaluation_budget': 'A method evaluates its rates more times than `max_evaluations` allows.',
    'fit_limit': 'The fit of a value over a step needs more cuts than the record allows.',
    'record_budget': (
        'The history needs more pieces than the budget of pieces: the record stops at the last check '
        'that fits.'
    ),
    # Between moments.
    'chattering': (
        'The rates switch back and forth at a bound: held there, they move the store off, and free, '
        'back past it; or the steps of the solver stay shorter than the crossing tolerance.'
    ),
    'sliding_undetermined': (
        'Several switches rest at the same time, and their average rates have no unique answer: the '
        'equivalent control is not well conditioned, or one of its alphas is outside 0 to 1.'
    ),
    'integration_failed': 'The integrator cannot make its next step.',
    'no_progress': 'The first event of a segment of the integrator is at its start: the run cannot go on.',
    'transfer_uncertified': 'The engine cannot certify the amount that a curved rate moves over an interval.',
    'contact_uncertified': 'The engine cannot certify the first instant at which a comparison holds.',
    'strict_threshold': 'A strict threshold on a value that changes continuously has no first instant.',
    'contact_residue': (
        'A contact puts a store on its bound or on a threshold, and the level of its method misses '
        'that level by more than the comparison band of the store.'
    ),
    # Local sharing and declared solvers.
    'sharing_undefined': (
        'Local sharing has no answer that the spec defines: a request at an endpoint that a route meets.'
    ),
    'sharing_undetermined': (
        'Rule E of local sharing has more than one answer, none of them the greatest, and one class at each '
        'endpoint gives none; or it has no answer; or a part is too large for its exact search, and its '
        'sweeps reach no state of rule E.'
    ),
    'solver_language': 'The problem of a declared solver has a form that its constraint language does not have.',
    'solve_refused': 'The solve library refuses the problem of a declared solver as the run makes it.',
    'solve_failed': 'A declared solver cannot give the answer of its selection order.',
    # The engine.
    'internal': 'A check of the engine on its own work fails: a defect of the engine, not of the program.',
}


# What the read of an expression of the program raises at a state that cannot read it: a value that
# the state does not give, an argument outside the domain of a function, a division by zero. A probe
# that reads there (a side of a switch, a request that the program writes, an exact line) gives up
# what it probes. It is no failure of the run (`SimulationError`) and no check of the engine
# (`InternalFault`): a handler of these lets both pass.
UNREAD = (ExpressionError, TypeError, ValueError, ArithmeticError, LookupError)


class SimulationError(RuntimeError):
    """A failure that stops a run: its message (`str`), its rule (`kind`, one of `KINDS`), what it
    found (`details`, a dict) and the diagnostics of the run for a report (`diagnostics`)."""

    def __init__(self, message, diagnostics=None, *, kind, details=None):
        if kind not in KINDS:
            raise ValueError(f'no failure has the kind {kind!r}')
        super().__init__(message)
        self.kind = kind
        self.details = dict(details or {})
        items = [{'message': message, **item} for item in diagnostics or []]
        if not any(item.get('severity') == 'error' for item in items):
            items.append({'severity': 'error', 'message': message})
        self.diagnostics = items

    def __reduce__(self):
        """A failure goes through pickle with its kind and the rest of its state (a run in a process
        of a pool, `study._pool`)."""
        return partial(SimulationError, kind=self.kind), (str(self),), self.__dict__


class MissingMember(SimulationError):
    """A fixed key selects no owner. Inside an expression the error belongs to its lazy read."""

    def __init__(self, message, value):
        super().__init__(message, kind='evaluation')
        self.value = value


class InternalFault(Exception):
    """A check of the engine on its own work that fails (module docstring): its message (`str`), and
    what a failure gives to the record and to a report, its kind (`internal`), its `details` (none)
    and its `diagnostics`."""

    kind = 'internal'

    def __init__(self, message):
        super().__init__(message)
        self.details = {}
        self.diagnostics = [{'severity': 'error', 'message': message}]

    def __reduce__(self):
        """A fault goes through pickle with the rest of its state (a run in a process of a pool,
        `study._pool`)."""
        return InternalFault, (str(self),), self.__dict__


class Pending(Exception):
    """The dependency walk must supply these names in order before retrying the expression."""

    @property
    def names(self):
        return self.args


class NeedsSettlement(Exception):
    """A delay reached a rate or a result. Finish reading it after the round settles."""


class SearchTooLarge(Exception):
    """A signal of local sharing, which it catches itself: the exact search of a part of rule E takes
    more steps than SHARING_SEARCH (`sharing._Search`)."""


class Outside(Exception):
    """A part of a program that this engine does not run: the message names the part and the
    reason, a rule of the spec or a type error that the program's check lets through."""


class NoValue(LookupError):
    """The record's signal of a value that it does not hold at a time (`timeline.record`): an operand
    or an input with no recorded value then, a history that the record does not keep, a value before
    its first piece. The record's handlers hold the value as unavailable with the message, and a read
    of the members of a collection takes it as a member that is not one yet (`Plan.members_at`). It
    is a LookupError, as the signal was before it had its own type; a `KeyError` or an `IndexError`
    of a defect of the engine is none, and leaves those handlers."""


def kind_of(problem):
    """The kind of an error that stops a run: the kind of a `SimulationError`, `internal` for a fault
    of the engine (`InternalFault`), `outside` for a part that the engine does not run (`Outside`),
    and `evaluation` for an expression that cannot be evaluated (`ExpressionError`,
    `ArithmeticError`)."""
    if isinstance(problem, (SimulationError, InternalFault)):
        return problem.kind
    if isinstance(problem, Outside):
        return 'outside'
    return 'evaluation'


def budget_spent():
    """What stops a run whose method evaluated its rates more times than the budget of the run allows
    (`Numerics.max_evaluations`). The methods that move count their evaluations at one place
    (`MovingTransfers._spend`)."""
    return SimulationError('Numerical evaluation budget exceeded', kind='evaluation_budget')


def is_budget(problem):
    """Whether an error is the failure of a spent budget of evaluations (`budget_spent`), which no
    shorter step and no other reading of the state answers."""
    return kind_of(problem) == 'evaluation_budget'
