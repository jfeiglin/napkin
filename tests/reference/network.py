"""The rates and the solver results of one instant, and how they move until the next moment.

`settle` cuts the unknowns of the instant into independent calculations, assembles each as a
problem of `order.select`, and publishes the answers. A calculation is "affected" when its assembled
problem differs from the one that it solved last: only then is it solved again.

**Sharing is local** (decision of G0; rule E). Each endpoint shares among its own flows by its own
rule, and the rates of a calculation without a declared solver are the fixed point of rule E that
the oracle finds (`sharing.py`, `_shared`): each capacity, each face of a store on a bound and each
request is a point that limits or raises the flows that meet it, and every flow takes the least of
what limits it and the most of what raises it. So with 1 L/h into a junction that feeds A and a
second junction of B and C, the first junction splits 1/2 and 1/2 and the second 1/4 and 1/4. Where
rule E has more than one fixed point, the one of one class at each endpoint answers if it is a fixed
point; else the calculation is not covered.

**A declared solver decides only what it names** (the owner's rule after G2). A flow of the
calculation that the solver does not name keeps the local sharing of its endpoints: its value is that
of rule E, with every flow of the calculation as local sharing has it, at the bounds that the problem
holds (`_kept`), and the problem fixes it there, so that the books still balance. The endpoints' rules
rank the claims of the flows that it names among themselves, in layers (`_layers`), and a store at its
lower bound whose connections are all the solver's (its own junction, `_junctions`) passes the layers
of its inflows to its outflows, whose own ranks stay: the claims of one layer share a tier, and an
endpoint claims its request in each layer of the flows that the solver names there, over those of
that layer or an earlier one (ruling R5 of change 36). So a solver over the four requesting flows of
the junctions gives A, B and C 1/3 each; one that names only the feed leaves 1/2, 1/4 and 1/4; and
where the first junction ranks A ahead of the onward pipe, B and C, which that pipe serves, wait for
A. A relation or an objective of the solver that reads a flow that it does not name is refused: to
decide who is served, it names them.

**Just after the instant** (the rule of every moment): the rates over the interval after a moment are
those of the state just after it, whether or not a moment falls there. So a solve reads its settings
as just after the instant (mode 'germ': a comparison at the closed side of its switch answers for the
instants after it), and again with the stores moving as its answer moves them where that changes them
(`settle`); and a store holds its bound only while the answer keeps it there: for local sharing, one
solve with every store held decides (a sign test), and for a declared solver, the bounds that its
answer leaves are released and it is solved again (`solve`).

The structure of an instant is that of the connections that can carry flow: one of capacity zero,
at its flow or at an endpoint, and a leg that asks nothing, pass neither supply nor room, close no
ring and rank in no class.

`motion` gives the level of each store and the rate of each flow as polynomials in the time after
the moment, and the times at which a rate input or a store bound asks for a new settlement.
"""

from dataclasses import dataclass, replace
from fractions import Fraction

from . import sharing as rule_e
from .errors import Diagnostic, NotCovered, RunFailed
from .evaluate import Cell, Coll, End, FlowRT, LegRT, Res, Scope, Sol, _rows, label
from .model import Unknown, show
from .order import Lin, relation, select
from .poly import Poly, plain


@dataclass(eq=False)
class Component:
    """One independent calculation: its unknowns, its flows and at most one declared solver."""

    vars: list
    flows: list
    sols: list
    key: frozenset
    faces: frozenset  # allocation constraints at this instant; balances stay in the view
    busy: bool = False
    done: bool = False
    released: frozenset = frozenset()  # (store, 'lo' or 'hi'): a bound that its solve does not hold
    signature: tuple = None  # the signature of the problem that its solve settled on (`_moving`)


def var_of(flow):
    """The one independent unknown of a flow: its rate, or the served fraction of a flow with legs."""
    return ('frac' if flow.kind == 'legs' else 'rate', flow)


def connections(flow):
    """The connections of a flow: its legs (a reversible flow has two), or itself."""
    return list(flow.legs.values()) if flow.legs else [flow]


def stores_of(flow):
    """The modeled stores at the ends of a flow's connections."""
    return {cell for c in connections(flow) for cell in (c.src, c.dst) if cell is not None}


def incident(flows, end):
    """The connections of `store.outflow` or `store.inflow` that are present, in creation order."""
    found = []
    for f in flows:
        for c in connections(f):
            if (c.src if end.side == 'outflow' else c.dst) == end.cell:
                found.append((c, f))
    return sorted(found, key=lambda p: p[0].number)


# --- the structure of an instant ---------------------------------------------------------------------


def _targets(x, entry):
    if isinstance(x, Res) and not isinstance(x.var[1], (End, LegRT)):
        return [x.var]
    if isinstance(x, Cell):
        return [('cell', x)]
    if isinstance(x, Coll):
        return [v for _, _, item in x.items for v in _targets(item, entry)]
    raise Diagnostic(f'solve_for {show(entry)}: not a rate, a served fraction or a stored field')


def declarations(run):
    """Each solver, its scope and the results it determines at this instant."""
    view = run.view
    for ent in run.ents.values():
        for decl in ent.template.solvers:
            sol = Sol(ent, decl.name)
            ev = run.Ev(run, view, Scope(ent))
            scope = Scope(ent, None, {name: ev.ref(e) for name, e in decl.inputs.items()})
            claimed = []
            for entry in decl.solve_for:
                if isinstance(entry, Unknown):
                    scope.extra[entry.name] = Res(('local', sol, entry.name))
                    claimed.append(('local', sol, entry.name))
                else:
                    claimed += _targets(run.Ev(run, view, scope).ref(entry), entry)
            yield sol, decl, scope, claimed


def structure(run):
    """The components of this instant. Flows that share a store are one calculation, and so are
    the unknowns of one declared solver."""
    view = run.view
    sols, owner = list(declarations(run)), {}
    for sol, _, _, claimed in sols:
        for v in claimed:
            if v in owner:
                raise Diagnostic(f'{label(v)} has two writers: {label(owner[v])} and {label(sol)}')
            owner[v] = sol
    parent = {}

    def find(v):
        parent.setdefault(v, v)
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    def union(vs):
        for v in vs[1:]:
            parent[find(v)] = find(vs[0])

    at_store = {}
    for f in view.live:
        find(var_of(f))
        for c in connections(f):
            for cell in (c.src, c.dst):
                if cell is not None:
                    at_store.setdefault(cell, []).append(var_of(f))
    for vs in at_store.values():
        union(vs)
    for _, _, _, claimed in sols:
        for v in claimed:
            find(v)
        union(claimed)
    groups = {}
    for v in parent:
        groups.setdefault(find(v), []).append(v)
    comps = []
    for vs in groups.values():
        flows = sorted((f for f in view.live if var_of(f) in vs), key=lambda f: f.number)
        mine = [s for s in sols if s[3] and s[3][0] in vs]
        if len(mine) > 1:
            raise Diagnostic(
                'two solvers meet in one calculation: '
                + ' and '.join(label(s[0]) for s in mine)
                + '; one solver must own the joint decision'
            )
        cells = {cell for flow in flows for cell in stores_of(flow)}
        faces = frozenset(
            (cell, which)
            for cell in cells
            for which, bound in zip(('lo', 'hi'), view.bounds.get(cell, (None, None)), strict=True)
            if run.on_stock_target(cell, view.cells[cell], bound)
        )
        comps.append(Component(vs, flows, mine, frozenset(label(v) for v in vs), faces))
    comps.sort(key=lambda c: min(sorted(c.key)))
    return comps


def settle(run):
    """Rates and solver results for the state as it stands, as they hold just after the instant (the
    rule of every moment: the rates over the interval after a moment are those of the state just
    after it, whether or not a moment falls there). Each affected calculation is solved once, and
    again where its settings, read with the stores moving as its answer moves them, are not those
    that it was solved with (`_moving`)."""
    comps = structure(run)
    run.components = comps
    run.component_of = {v: c for c in comps for v in c.vars}
    run.solved_cells = {v[1] for c in comps for v in c.vars if v[0] == 'cell'}
    previous, run.view.results = run.view.results, {}
    run.settling, run.assumed = True, False
    try:
        for comp in comps:
            if not comp.done:
                solve(run, comp)
        _moving(run, comps)
    except (RunFailed, NotCovered):
        run.view.results = previous
        raise
    finally:
        run.settling = None


def _moving(run, comps):
    """Solve again each calculation whose problem, read with the stores moving as the published rates
    move them (a comparison on a store at the closed side of its switch, which the store crosses as it
    moves: `s <= 2 L` while s rises from 2 L), differs from the one that it was solved with, with the
    stores moving, until no problem changes. Where the answers move the stores back across their
    switches, the rates switch back and forth and local sharing has no answer that holds just after
    the moment. An answer that read a switch inside its band on the side in force, with the stores
    held still (`Run.assumed`, `Ev.sided`), is read again with the stores at rest where nothing moves
    after the moment, so that the band rule decides it: that read is one pass more."""
    view = run.view
    for _ in range(len(comps) + 1 + run.assumed):
        try:
            changed, _, _, _ = _trajectories(run, settling=True)
            for comp in changed:
                comp.done = False
            for comp in changed:
                if not comp.done:
                    solve(run, comp)
        finally:
            view.levels, view.rates = {}, {}
            run.carried = False
        if not changed:
            return
    raise NotCovered(
        'the rates switch back and forth: the answer of '
        + ', '.join(
            c.sols[0][0].label if c.sols else 'the flows ' + ', '.join(f.label for f in c.flows)
            for c in changed
        )
        + ' moves a store back across a switch of its settings'
    )


def pull(run, var):
    """A calculation reads the result of another: that one is solved first."""
    comp = run.component_of.get(var)
    if comp is None or comp.done:
        return
    if comp.busy:
        raise Diagnostic(f'{label(var)} depends on its own solve through another computed result')
    solve(run, comp)


def solve(run, comp):
    """Assemble one component, solve it unless the cache holds the same problem, and publish.

    The answer is the one that holds just after the instant (the rule of every moment: the rates over
    the interval after a moment are those of the state just after it, whether or not a moment falls
    there). So the settings are read as just after it (`_after`: a branch on the time at the closed
    side of its comparison takes its other branch), and a store holds its bound only where the answer
    keeps it there.

    Local sharing is rule E: one solve with each store on its bounds, and a sign test. A store that
    the answer moves off its bound is released, and the answer stands: the face of a store that its
    net rate leaves limits nothing, and its pull or push raises nothing, so the answer holds with the
    store free.

    A declared solver: a store at a bound that the answer moves off is released, and the problem is
    solved again without that bound, until the bounds that it holds stay. Where the answer with a
    released store free moves it back past its bound, no answer holds just after the instant: the run
    stops by name (`NotCovered`, as the engine stops; docs/design/decisions.md, change 10). The cache
    holds the problem that the solve settled on, with its answer and its releases: it serves again
    where the problem is that one, as assembled or with the bounds released that the cached answer
    moves off. The solve is noted once.

    A store inside the band of a bound, off it, that the step before moved toward that bound
    (`Run.approaching`) is free first: where the answer with it free moves it on toward that bound by
    more than the comparison band of its rates (`Run.rests`), it stays free, and `motion` finds where it
    meets the bound, at its root. Else the moment stops it or turns it there: it counts as on the bound,
    and the component is solved again with its face (docs/language/numerics.md, "The band rule"); the
    solve that it stopped leaves no note."""
    comp.busy = True
    going = {face for face in comp.faces if run.approaching(*face)}
    comp.faces -= going
    noted = len(run.trace)
    while True:
        problem = _after(run, comp)
        answer = (_settled if problem['sharing'] is not None else _released)(run, comp, problem)
        stopped = {face for face in going if not _goes_on(run, problem, answer, *face)}
        if not stopped:
            break
        del run.trace[noted:]
        going -= stopped
        comp.faces |= stopped
    run.view.results.update(answer)
    for leg, request in problem['leg_request'].items():
        run.view.results['rate', leg] = answer['frac', leg.flow] * request
    comp.busy, comp.done = False, True


def _goes_on(run, problem, answer, cell, which):
    """Whether the answer moves the store `cell` toward its bound `which` ('lo' or 'hi') by more than the
    comparison band of its rates (`Run.rests`)."""
    lo, hi = run.view.bounds[cell]
    rate = problem['nets'][cell].at(answer)
    return (rate if which == 'hi' else -rate) > run.rests(cell, hi if which == 'hi' else lo)


def _settled(run, comp, problem):
    """The answer of local sharing (rule E, `_shared`); the stores that the answer moves off their
    bounds are released. The cache serves the answer again where the problem is the one that it
    answered, or that problem with the stores released that the answer moved off (they have left
    their bounds since, and nothing else changed: the engine does not share such a part again), until
    a store of the part is written (`written`)."""
    comp.released = frozenset()
    cached = run.cache.get(comp.key)
    if cached is not None and problem['signature'] in cached[0]:
        answer = cached[1]
    else:
        answer = _select(run, comp, problem)
        run._note('solve', 'network', origin='')
    comp.released = frozenset(_moved(problem, answer, _one_bound(problem, comp), inward=True))
    made = problem['sharing']
    gone = {(label(cell), which) for cell, which in comp.released}
    free = [
        rule_e.Stock(s.name, s.lower and (s.name, 'lo') not in gone, s.upper and (s.name, 'hi') not in gone)
        for s in made.stocks
    ]
    after = rule_e.problem(made.flows, [s for s in free if s.lower or s.upper], made.endpoints)
    run.cache[comp.key] = ((problem['signature'], ('rule E', after)), answer)
    comp.signature = problem['signature']
    return answer


def written(run, cell):
    """A write of the store `cell` by a stage or by an edit, even of the level that it holds: the engine
    shares the flows that meet it again (docs/language/events.md, "Edits": "The engine calculates the
    rates that depend on the value again"), so the cache of `_settled` no longer serves their answer.
    Where the answer released a store, the problem with that store free can have more than one state of
    rule E: the edit of a junction in `tests/engine/test_local_sharing_rule.py`."""
    if cell in run.stores:
        for comp in run.components:
            if not comp.sols and any(cell in stores_of(f) for f in comp.flows):
                run.cache.pop(comp.key, None)


def _released(run, comp, problem):
    """The answer of a declared solver, with the bounds released that it moves off (see `solve`)."""
    answer = _cached(run, comp, problem)
    if answer is None:
        answer = _select(run, comp, problem)
        while True:
            leaving = _moved(problem, answer, _one_bound(problem, comp), inward=True)
            if not leaving:
                break
            before = comp.released
            comp.released = before | leaving
            trial = _after(run, comp)
            found = _select(run, comp, trial)
            back = _moved(trial, found, leaving, inward=False)
            if back:
                cell, which = sorted(back, key=lambda b: label(b[0]))[0]
                raise NotCovered(
                    f'{label(cell)}: the solver {label(comp.sols[0][0])} has no answer that holds just after '
                    f'the moment: held at its {"lower" if which == "lo" else "upper"} bound, its sharing moves '
                    'it off, and free, back past it; the rates switch back and forth at its bound'
                )
            problem, answer = trial, found
        run.cache[comp.key] = (problem['signature'], answer)
        comp.signature = problem['signature']
        run._note('solve', label(comp.sols[0][0]), origin=comp.sols[0][1].origin)
    else:
        comp.signature = run.cache[comp.key][0]  # served again: the problem that it settled on
    return answer


def _after(run, comp):
    """The problem of a component as it holds just after the instant: each setting
    read in the time since the moment (mode 'germ'), at its value as that time starts, so that a
    comparison answers for the instants just after the moment. A request that moves gives its value
    at the moment (`motion` follows it)."""
    ev = run.Ev(run, run.view, None, mode='germ', unknowns=set(comp.vars))
    return assemble(run, comp, ev, {})


def _cached(run, comp, problem):
    """The cached answer of a component whose problem is the one that it settled on last, as
    assembled or with the bounds released that the cached answer moves off (then released here
    too); else None."""
    cached = run.cache.get(comp.key)
    if cached is None:
        return None
    if cached[0] == problem['signature']:
        return cached[1]
    leaving = _moved(problem, cached[1], _one_bound(problem, comp), inward=True)
    if leaving:
        comp.released = frozenset(leaving)
        if _after(run, comp)['signature'] == cached[0]:
            return cached[1]
        comp.released = frozenset()
    return None


def _select(run, comp, problem):
    """The answer of the problem of a component: by rule E for local sharing (`_shared`), else by the
    selection order."""
    if problem['sharing'] is not None:
        return _shared(comp, problem['sharing'])
    try:
        return select(
            comp.vars,
            problem['rows'],
            problem['objectives'],
            problem['tiers'],
            problem['prefs'],
            problem['groups'],
            rational=run.Ev.numeric,
        )
    except RunFailed as e:
        who = label(comp.sols[0][0]) if comp.sols else 'the flows ' + ', '.join(f.label for f in comp.flows)
        raise type(e)(f'{e} [{who}, t = {run.view.t} h]') from None


def _shared(comp, made):
    """The values of local sharing by rule E of the flows of a component (`_rule_e`)."""
    values = _rule_e(made, comp.flows)
    return {var_of(f): values[f.label] for f in comp.flows}


def _kept(made, flows, unnamed):
    """{label: value} by rule E (`_rule_e`) of the flows `unnamed` (labels) of the problem `made` of a
    solver's component, whose flows are `flows`: only the parts that hold such a flow are solved, as
    the engine does (`network.Instant.local`)."""
    chosen = [part for part in rule_e.split(made) if any(flow.name in unnamed for flow in part.flows)]
    stocks = {stock.name: stock for part in chosen for stock in part.stocks}
    ends = {(end.stock, end.side): end for part in chosen for end in part.endpoints}
    within = rule_e.problem(
        [flow for part in chosen for flow in part.flows], list(stocks.values()), list(ends.values())
    )
    return _rule_e(within, flows)


def _rule_e(made, flows):
    """{label: value} of local sharing by rule E (`sharing.py` of this folder) of the problem `made`,
    part by part (the flows that share a point): the one fixed point of the part. Where it has more than
    one, the greatest of them, where one is (the ruling R2 under change 36: each flow carries at least
    as much as in every other); else the fixed point of the part with one class at each endpoint, where
    it has exactly one and it is a fixed point of the part (the engine notes each); else no answer, as
    the engine stops (`sharing_undetermined`). `flows` are those that a failure names."""
    values, one = {}, None
    try:
        solution = rule_e.solve(made)
        for n, part in enumerate(solution.parts):
            alone = solution.part(n)
            found = alone.unique
            if found is None:
                found = alone.greatest
            if found is None and part:
                if one is None:
                    ends = tuple(replace(e, priority=()) for e in made.endpoints)
                    one = rule_e.solve(rule_e.Problem(made.flows, made.stocks, ends))
                names = set(part[0].values)
                same = [m for m, other in enumerate(one.parts) if other and set(other[0].values) == names]
                single = one.part(same[0]).unique if same else None
                if single is not None and any(
                    all(single[name] == value for name, value in each.values.items()) for each in part
                ):
                    found = single
            if found is None:
                many = alone.continuum or len(part) > 1
                raise NotCovered(
                    f'local sharing: rule E has {"more than one answer" if many else "no answer"} for the '
                    'flows '
                    + ', '.join(f.label for f in flows)
                    + (', none of them the greatest,' if many else ',')
                    + ' and one class at each endpoint gives none'
                )
            values.update(found)
    except rule_e.TooLarge:
        raise NotCovered(
            'local sharing: the search of the oracle of rule E is too large for the flows '
            + ', '.join(f.label for f in flows)
        ) from None
    return values


def _named(cell):
    """The name of a store in a problem of rule E: None for SOURCE and SINK."""
    return None if cell is None else label(cell)


def _one_bound(problem, comp):
    """The bounds (store, 'lo' or 'hi') that a problem holds, of the stores held at one bound only: a
    store held at both balances, and moves neither way."""
    found = set()
    for cell in problem['nets']:
        lo, hi = (_held(cell, which, comp) for which in ('lo', 'hi'))
        if lo != hi:
            found.add((cell, 'lo' if lo else 'hi'))
    return found


def _departs(change, traffic):
    """The owner's strict traffic-relative release, on exact values or their outgoing polynomials."""
    difference = change * 10**12 - traffic
    return difference.sign_after() > 0 if isinstance(difference, Poly) else difference > 0


def _moved(problem, answer, bounds, inward):
    """The bounds of `bounds` whose store the answer moves off (`inward`) or past (not `inward`)."""
    found = set()
    for cell, which in bounds:
        rate = problem['nets'][cell].at(answer)
        off = rate if which == 'lo' else -rate  # positive when the store moves off its bound
        change = off if inward else -off
        if change <= 0:
            continue
        gross = sum(side.at(answer) for side in problem['traffic'][cell])
        # Compare the exact rational rates without an absolute rate floor.
        if _departs(change, gross):
            found.add((cell, which))
    return found


# --- one calculation as a problem ----------------------------------------------------------------------


def _canon(x):
    return (
        x.k,
        tuple(sorted((label(v), c) for v, c in x.c.items())),
        tuple(sorted(_canon(p) for p in x.parts)),
    )


def _layers(flows, rankings, junctions=()):
    """The priority layer of each flow. `rankings` holds, for each endpoint that ranks its
    connections, its classes (sets of flows) from first to last, and `junctions` the solver's own
    junctions, each (its inflows, its outflows). A flow is decided after every flow that some
    endpoint ranks ahead of it, and no earlier than each flow that arrives at a junction that it
    leaves; flows that come before each other (a before b here, b before a there, or through
    junctions) share a layer."""
    edges = {f: [] for f in flows}  # the edges into each flow: (a flow before it, the layers between)
    for classes in rankings:
        for i, cls in enumerate(classes):
            for f in cls:
                edges[f] += [(g, 1) for earlier in classes[:i] for g in earlier]
    for inflows, outflows in junctions:
        for f in outflows:
            edges[f] += [(g, 0) for g in inflows]
    before = {f: {g for g, _ in edges[f]} for f in flows}
    changed = True
    while changed:  # everything that comes before something before f comes before f
        changed = False
        for f in flows:
            more = set().union(*(before[g] for g in before[f])) - before[f] if before[f] else set()
            if more:
                before[f] |= more
                changed = True
    layer = {}

    def of(f):
        if f not in layer:
            same = {f} | {g for g in before[f] if f in before[g]}  # with the flows of its cycles
            top = max((of(g) + steps for h in same for g, steps in edges[h] if g not in same), default=1)
            layer.update(dict.fromkeys(same, top))
        return layer[f]

    return {f: of(f) for f in flows}


def _held(cell, which, comp):
    """The stock is in this bound's band and the allocation has not released it."""
    return (cell, which) in comp.faces and (cell, which) not in comp.released


def _signed(ev, f, request, moving):
    """The request of the directed flow `f` by the rule of its sign (docs/design/decisions.md, change 48):
    zero where it is below zero inside the band of the comparison `request >= 0` (its floor, the size
    of its unit, or its size: change 29), and a failure where it is below zero by more than that band.
    `moving`, the request just after the instant as a polynomial (mode 'germ'), fails where it leaves
    the band below zero just after the instant. Its first time after the instant at which it leaves the
    band below zero, its breach, is a stop of the motion (`motion`): the run stops there, not at a later
    moment. A request that counts as zero, below zero in the band, has a stop where it is zero again,
    from where the flow follows it. A request that the flow follows (`_carried`) has none at its zero:
    up to its breach, the rate follows it below zero by no more than the band, and a moment at a
    root of a switch inside its band would read that switch again."""
    if ev.numeric:
        return ev.nonnegative(Cell(f, 'request'), request, f.label)
    edge = ev.band(Cell(f, 'request'), Fraction(0), Fraction(0), Fraction(0))
    gap = None if moving is None else moving + Poly([edge])
    if request < -edge or (gap is not None and gap.c[0] == 0 and gap.sign_after() < 0):
        raise RunFailed(f'{f.label}: a request below zero')
    if moving is not None:
        zero, breach = moving.first_root() if request < 0 else None, gap.first_root()
        ev.shared.stops.extend(at for at in (zero, breach) if at is not None)
        ev.run.breaches.add(breach)
    return max(request, Fraction(0))


def _zero_or_more(ev, cell, number, what):
    """The setting `number` of the cell `cell`, a capacity or a leg or endpoint request, by the rule of
    its sign (docs/design/decisions.md, changes 48 and 50), as the request of a flow has (`_signed`):
    zero where it is below zero inside the band of the comparison `setting >= 0` (its floor, the size
    of its unit, or its size: change 29), and a failure where it is below zero by more than that band.
    None for no setting."""
    if ev.numeric and number is not None:
        return ev.nonnegative(cell, number, what)
    if number is None or number >= 0:
        return number
    if -number > ev.band(cell, Fraction(0), number, Fraction(0)):
        raise RunFailed(f'{what}: a {cell.name} below zero')
    return Fraction(0)


def assemble(run, comp, ev, follow=None):
    """The problem of one component at this instant.

    With an evaluator in mode 'germ' the same code looks just after the instant: a rate input must
    then be constant, except the request of a directed flow, which `follow` receives as a
    polynomial when it moves."""
    view = run.view
    rows, objectives, claims, prefs, rankings = [], [], [], [], []
    flow_targets, other_targets = {}, {}
    decided = {v for _, _, _, claimed in comp.sols for v in claimed}  # what the solver determines
    leg_request = {}
    at_store = {}
    nets = {}  # the net rate of each store, inflow less outflow
    traffic = {}  # the two gross rates at stocks where allocation can decide a departure
    shut = (
        set()
    )  # the connections that cannot carry flow at this instant: a capacity of zero, a leg that asks nothing
    # The problem of rule E of a calculation: its flows, stocks on their bounds and endpoints with a
    # setting, as `sharing.py` of this folder states them. It answers a calculation of local sharing (no
    # declared solver), and the flows that a declared solver does not name (`_kept`).
    local = not comp.sols
    shared_flows, shared_stocks, shared_ends = [], [], []

    def fixed(value, what, flow=None):
        value = ev.now(plain(value))
        if isinstance(value, Lin):
            raise Diagnostic(f'{what} reads an unknown of the same solve')
        if isinstance(value, Poly):
            if follow is None or flow is None:
                raise NotCovered(f'{what} changes continuously between two moments')
            follow[flow] = value
            return value(0)
        if value is not None and (isinstance(value, bool) or not isinstance(value, Fraction)):
            raise RunFailed(f'{what} must be a number, and is {value!r}')
        return value

    def setting(e, owner, name, flow=None):
        c = Cell(owner, name)
        return fixed(e.setting(c), label(c), flow)

    for f in comp.flows:
        fe = ev.fork(f.scope)
        if f.kind == 'legs':
            x = Lin.var(('frac', f))
            rows += [relation(x, '>=', 0), relation(x, '<=', 1)]
            parts = []
            for one in f.legs.values():
                r = setting(fe, one, 'request') or Fraction(0)
                cap = _zero_or_more(fe, Cell(one, 'capacity'), setting(fe, one, 'capacity'), one.label)
                r = _zero_or_more(fe, Cell(one, 'request'), r, one.label)
                leg_request[one] = r
                if r == 0 or cap == 0:
                    shut.add(one)
                if cap is not None:
                    rows.append(relation(x * r, '<=', cap))
                parts.append(rule_e.leg(one.name, _named(one.src), _named(one.dst), r, cap))
            shared_flows.append(rule_e.legs(f.label, *parts))
            asks = any(leg_request[one] > 0 for one in f.legs.values())
            if asks:
                claims.append((f, x, Fraction(1), connections(f), var_of(f) in decided))
            else:
                rows.append(relation(x, '==', 0))  # every leg asks for nothing: the fraction is zero
            flow_targets['frac', f] = (Fraction(1 if asks else 0), Fraction(1))
        else:
            x = Lin.var(('rate', f))
            cap = _zero_or_more(fe, Cell(f, 'capacity'), setting(fe, f, 'capacity'), f.label)
            req = setting(fe, f, 'request', f if f.kind == 'directed' else None) or Fraction(0)
            if cap == 0:
                shut.update(connections(f))
            if f.kind == 'directed':
                req = _signed(fe, f, req, follow.get(f) if follow is not None else None)
                rows.append(relation(x, '>=', 0))
                if cap is not None:
                    rows.append(relation(x, '<=', cap))
                if req > 0:
                    claims.append((f, x, req, [f], var_of(f) in decided))
            else:
                if cap is not None:
                    rows += [relation(x, '<=', cap), relation(x, '>=', -cap)]
                if req != 0:  # the signed request names the direction of the one claim
                    claims.append((f, x if req > 0 else -x, abs(req), connections(f), var_of(f) in decided))
            if f.kind == 'directed':
                shared_flows.append(rule_e.directed(f.label, _named(f.src), _named(f.dst), req, cap))
            else:
                forward = f.legs['forward']
                shared_flows.append(rule_e.route(f.label, _named(forward.src), _named(forward.dst), req, cap))
            # Every number is in the canonical unit of its dimension, so one canonical unit is 1.
            flow_targets['rate', f] = (req, Fraction(1))
        for c in connections(f):
            for side, cell in (('outflow', c.src), ('inflow', c.dst)):
                if cell is not None:
                    at_store.setdefault(cell, {'outflow': [], 'inflow': []})[side].append((c, f))

    def term(c, f):
        """The nonnegative rate of one connection."""
        if f.kind == 'directed':
            return Lin.var(('rate', f))
        if f.kind == 'legs':
            return Lin.var(('frac', f)) * leg_request[c]
        x = Lin.var(('rate', f))
        return (x if c.name == 'forward' else -x).positive()

    def signed(c, f):
        """The same rate with its sign kept: a reversible flow counts once, on its forward leg."""
        if f.kind == 'reversible':
            return Lin.var(('rate', f)) if c.name == 'forward' else Lin()
        return term(c, f)

    for cell, sides in at_store.items():  # an endpoint of capacity zero closes its connections
        owner_ev = ev.fork(run.scope_of(cell.owner))
        for side in ('outflow', 'inflow'):
            end = End(cell, side)
            cap = _zero_or_more(
                owner_ev, Cell(end, 'capacity'), setting(owner_ev, end, 'capacity'), label(end)
            )
            if cap == 0:
                shut.update(c for c, _ in sides[side])
    for cell, sides in at_store.items():
        level = view.cells[cell]
        lo, hi = view.bounds.get(cell, (None, None))
        if (lo is not None and level < lo and (cell, 'lo') not in comp.faces) or (
            hi is not None and level > hi and (cell, 'hi') not in comp.faces
        ):
            raise RunFailed(f'{label(cell)} holds {level}, outside its range [{lo}, {hi}]')
        net = sum((signed(c, f) for c, f in sides['inflow']), Lin()) - sum(
            (signed(c, f) for c, f in sides['outflow']), Lin()
        )
        nets[cell] = net
        if _held(cell, 'lo', comp):
            rows.append(relation(net, '>=', 0))  # at its lower bound: what leaves must also arrive
        if _held(cell, 'hi', comp):
            rows.append(relation(net, '<=', 0))  # at its upper bound: what arrives must also leave
        if local and ((cell, 'lo') in comp.faces or (cell, 'hi') in comp.faces):
            # Rule E holds each store on its bounds; the answer releases those that it moves off.
            shared_stocks.append(
                rule_e.Stock(label(cell), (cell, 'lo') in comp.faces, (cell, 'hi') in comp.faces)
            )
        elif not local and (_held(cell, 'lo', comp) or _held(cell, 'hi', comp)):
            # A solver holds the bounds that it has not released, and so does the local sharing of
            # the flows that it does not name.
            shared_stocks.append(rule_e.Stock(label(cell), _held(cell, 'lo', comp), _held(cell, 'hi', comp)))
        owner_ev = ev.fork(run.scope_of(cell.owner))
        for side in ('outflow', 'inflow'):
            end = End(cell, side)
            here = sides[side]
            total = sum((term(c, f) for c, f in here), Lin())
            if (cell, 'lo') in comp.faces or (cell, 'hi') in comp.faces:
                traffic.setdefault(cell, []).append(total)
            cap = _zero_or_more(
                owner_ev, Cell(end, 'capacity'), setting(owner_ev, end, 'capacity'), label(end)
            )
            req = _zero_or_more(owner_ev, Cell(end, 'request'), setting(owner_ev, end, 'request'), label(end))
            req = req or Fraction(0)
            if cap is not None:
                rows.append(relation(total, '<=', cap))
            if req > 0:
                if total.parts:
                    raise NotCovered(f'{label(end)}.request with a reversible flow at that endpoint')
                # the solver's where it determines a connection of the endpoint that can carry flow
                mine = any(var_of(f) in decided for c, f in here if c not in shut)
                claims.append((end, total, req, list(here), mine))
            alloc = owner_ev.setting(Cell(end, 'allocation'))
            if alloc is not None and alloc.classes:
                present = dict(here)
                for cls in alloc.classes:
                    for c in cls:
                        if not isinstance(c, (FlowRT, LegRT)) or (c not in present and _live(view, c)):
                            raise Diagnostic(
                                f'priority(...) at {label(end)} names {label(c)}, which is not a connection '
                                'of that endpoint; name the leg of that direction'
                            )
                # A connection that cannot carry flow is not eligible, and ranks nothing.
                listed = [tuple(c for c in cls if c in present and c not in shut) for cls in alloc.classes]
                rest = tuple(c for c, _ in here if c not in shut and not any(c in cls for cls in listed))
                classes = [cls for cls in listed if cls] + ([rest] if rest else [])
                # The endpoint ranks the flows that the solver determines among themselves.
                mine = [{present[c] for c in cls if var_of(present[c]) in decided} for cls in classes]
                rankings.append([cls for cls in mine if cls])
                if req > 0:  # the preferred routes carry the aggregate request first
                    carried = Lin()
                    for cls in classes[:-1]:
                        carried = carried + sum((term(c, present[c]) for c in cls), Lin())
                        prefs.append((carried, req))
            # The classes of rule E name connections: a flow, `flow.leg`, `route.forward`.
            order = (
                []
                if alloc is None
                else [tuple(label(c) for c in cls if c in dict(here)) for cls in alloc.classes]
            )
            order = [names for names in order if names]
            if cap is not None or req > 0 or order:
                shared_ends.append(rule_e.endpoint(label(cell), side, cap, req, order))

    for sol, decl, scope, claimed in comp.sols:
        se = ev.fork(scope)

        def scale(declared, lo, hi):
            if declared is not None:
                return fixed(se.val(declared), 'a scale')
            return hi - lo if lo is not None and hi is not None and hi > lo else Fraction(1)

        for entry in decl.solve_for:
            if isinstance(entry, Unknown):
                var = ('local', sol, entry.name)
                lo = fixed(se.val(entry.lo), f'the range of {entry.name}') if entry.lo is not None else None
                hi = fixed(se.val(entry.hi), f'the range of {entry.name}') if entry.hi is not None else None
                if lo is not None and hi is not None and lo > hi:
                    floor = (
                        abs(fixed(se.val(entry.scale), 'a scale'))
                        if entry.scale is not None
                        else entry.unit_size
                    )
                    band = max(run.config.atol_factor, run.config.rtol) * max(floor, abs(lo), abs(hi))
                    if lo - hi <= band:
                        lo = hi = (lo + hi) / 2
                if lo is not None and hi == lo:
                    rows.append(relation(Lin.var(var), '==', lo))
                else:
                    rows += [relation(Lin.var(var), '>=', lo)] if lo is not None else []
                    rows += [relation(Lin.var(var), '<=', hi)] if hi is not None else []
                init = entry.init
                target = (
                    fixed(se.val(init), f'the initializer of {entry.name}')
                    if init is not None
                    else Fraction(0)
                )
                other_targets[var] = (target, scale(entry.scale, lo, hi))
        for var in claimed:
            if var[0] == 'cell':
                lo, hi = view.bounds.get(var[1], (None, None))
                if lo is not None and hi == lo:
                    rows.append(relation(Lin.var(var), '==', lo))
                else:
                    rows += [relation(Lin.var(var), '>=', lo)] if lo is not None else []
                    rows += [relation(Lin.var(var), '<=', hi)] if hi is not None else []
                declared = run.fields.get(var[1])
                other_targets[var] = (view.cells[var[1]], scale(declared.scale if declared else None, lo, hi))
        for c in decl.constraints:
            found = _rows(se.val(c))
            for rel in found:
                _refuse_undecided(sol, rel.lin, decided, show(c))
            rows += found
        for sense, e in decl.objective:
            v = se.val(e)
            if isinstance(v, Lin):
                _refuse_undecided(sol, v, decided, show(e))
                objectives.append((v if sense == 'min' else -v, show(e)))

    if local:
        # Local sharing is rule E: the problem holds every number that its answer reads.
        shared = rule_e.problem(shared_flows, shared_stocks, shared_ends)
        signature = ('rule E', shared)
        tiers, prefs = [], []
    else:
        # The flows that the solver does not name keep local sharing (`_kept`), and the claims of those
        # that it names share the tiers of their layers, passed downstream through its own junctions.
        shared, tiers = None, {}
        unnamed = {f.label for f in comp.flows if var_of(f) not in decided}
        if unnamed:
            kept = _kept(rule_e.problem(shared_flows, shared_stocks, shared_ends), comp.flows, unnamed)
            for f in comp.flows:
                if f.label in unnamed:
                    rows.append(relation(Lin.var(var_of(f)), '==', kept[f.label]))
        layer = _layers(comp.flows, rankings, _junctions(at_store, comp, decided, shut))
        for node, amount, r, here, mine in claims:
            if mine and not isinstance(node, End):
                tiers.setdefault(layer.get(node, 1), []).append((amount, r))
            elif mine:  # an endpoint's claim in each layer of its flows that the solver names (R5)
                named = {layer.get(f, 1) for c, f in here if c not in shut and var_of(f) in decided}
                for k in sorted(named):
                    ahead = [
                        (c, f)
                        for c, f in here
                        if c in shut or var_of(f) not in decided or layer.get(f, 1) <= k
                    ]
                    tiers.setdefault(k, []).append((sum((term(c, f) for c, f in ahead), Lin()), r))
        tiers = [tiers[k] for k in sorted(tiers)]
        signature = (
            tuple(sorted((leg.label, request) for leg, request in leg_request.items())),
            tuple(sorted((r.op, _canon(r.lin)) for r in rows)),
            tuple(_canon(o) for o, _ in objectives),
            tuple(tuple(sorted((_canon(a), r) for a, r in tier)) for tier in tiers),
            tuple((_canon(a), r) for a, r in prefs),
            tuple(sorted((label(v), x) for v, x in {**flow_targets, **other_targets}.items())),
        )
    return {
        'sharing': shared,
        'rows': rows,
        'objectives': objectives,
        'tiers': tiers,
        'prefs': prefs,
        'groups': [flow_targets, other_targets],
        'signature': signature,
        'leg_request': leg_request,
        'nets': nets,
        'traffic': traffic,
    }


def _junctions(at_store, comp, decided, shut):
    """The solver's own junctions, each (its inflows, its outflows), which pass the layers of its
    claims downstream (`_layers`): a store at its lower bound whose connections that can carry flow
    (not in `shut`) are all of flows that the solver determines (`decided`)."""
    own = []
    for cell, sides in at_store.items():
        live = [(c, f) for side in ('outflow', 'inflow') for c, f in sides[side] if c not in shut]
        inflows = [f for c, f in sides['inflow'] if c not in shut]
        if _held(cell, 'lo', comp) and inflows and all(var_of(f) in decided for _, f in live):
            own.append((inflows, [f for c, f in sides['outflow'] if c not in shut]))
    return own


def _refuse_undecided(sol, value, decided, text):
    """A relation or an objective of a solver that reads the rate of a flow of its calculation that
    it does not determine is refused: such a flow keeps the local sharing of its endpoints."""
    for v in value.c:
        if v[0] in ('rate', 'frac') and v not in decided:
            raise Diagnostic(
                f'{label(sol)}: {text} reads {label(v)}, which the solver does not determine; a flow '
                'that a solver does not name keeps the local sharing of its endpoints: name it in '
                'solve_for to decide it'
            )
    for part in value.parts:
        _refuse_undecided(sol, part, decided, text)


def _live(view, c):
    return (c.flow if isinstance(c, LegRT) else c) in view.live


def _rises(comp, f, request):
    """A flow at rate zero whose moving request is zero at this moment and positive just after, as
    `t * 1 L/h/h` at 0 h or `since(e) * 1 L/h/h` when e starts: it follows its request (D3) unless
    an end of it is a store held at the bound that the flow would leave, which the flow cannot
    start to move by itself; such a flow, and one whose rate is zero below a positive request, is
    held at zero, starved. A store that the solve releases at this moment holds no bound after it
    (`_held`), so it does not starve the flow (audit 3.4)."""
    return (
        request(0) == 0
        and request.sign_after() > 0
        and not _held(f.src, 'lo', comp)
        and not _held(f.dst, 'hi', comp)
    )


# --- between two moments -----------------------------------------------------------------------------


def _carried(run, follow=None):
    """The motion after this moment of the published rates. Give the level of each moving store,
    the rate of each flow that follows a moving request, the transfers for the ledger, and those
    requests. The first look reads requests with stores held still, and a rate reads each switch
    inside its band on the side in force (`Ev.sided`). Later looks use the supplied polynomials."""
    view = run.view
    if follow is None:
        follow = {}
        for comp in run.components:
            assemble(run, comp, run.Ev(run, view, None, mode='germ', unknowns=set(comp.vars)), follow)
    net, moving, rates = {}, [], {}

    def carry(src, dst, p, name):
        if p.c != (0,):
            moving.append((src, dst, p, name))
            for cell, q in ((src, -p), (dst, p)):
                if cell is not None:
                    net[cell] = net.get(cell, Poly([0])) + q

    for f in view.live:
        if f.kind == 'legs':
            for one in f.legs.values():
                carry(one.src, one.dst, Poly([view.results['rate', one]]), one.label)
            continue
        rate = view.results.get(('rate', f), Fraction(0))
        p = follow.get(f)
        if p is not None and (
            rate != 0 or _rises(run.component_of[var_of(f)], f, p)
        ):  # the flow follows a moving request
            ends = [(c, s) for c, s in ((f.src, 'outflow'), (f.dst, 'inflow')) if c is not None]
            free = (
                not run.component_of['rate', f].sols
                and view.cells.get(Cell(f, 'capacity')) is None
                and rate == p(0)
                and all(
                    view.cells.get(Cell(End(c, s), k)) is None
                    for c, s in ends
                    for k in ('capacity', 'request')
                )
            )
            if not free:
                raise NotCovered(
                    f'{f.label}: a request that changes continuously on a flow that something limits'
                )
            rates['rate', f] = p
        else:
            p = Poly([rate])
        carry(f.src, f.dst, p, f.label)
    levels = {cell: Poly([view.cells[cell]]) + p.integral() for cell, p in net.items() if p.c != (0,)}
    # A held stock still books each physical leg. Its small net is not a
    # departure when comparing branches. A genuinely rising curved inflow
    # without opposing traffic, including one that is zero now, can depart.
    held = {c for comp in run.components for c, face in comp.faces - comp.released if c in levels}
    view.held_drifts = set()
    if held:
        traffic = {c: Poly([0]) for c in held}
        for src, dst, rate, _ in moving:
            amount = -rate if rate.sign_after() < 0 else rate
            for c in (src, dst):
                if c in held:
                    traffic[c] = traffic[c] + amount
        for c in held:
            speed = -net[c] if net[c].sign_after() < 0 else net[c]
            if not _departs(speed, traffic[c]):
                direction = net[c].sign_after()
                for bound in view.bounds[c]:
                    if run.on_stock_target(c, view.cells[c], bound):
                        edge = run.stock_band_edge(c, bound, direction)
                        if ((levels[c] - edge) * direction).sign_after() < 0:
                            view.held_drifts.add(c)
    return levels, rates, moving, follow


def _trajectories(run, *, settling):
    """Propagate polynomial requests, rates and store levels over the incoming dependencies.

    The problems immediately after a contact depend on these same trajectories as the
    contact search. A first pass can see the clock's rate but still hold a store-driven
    or downstream rate constant. Only the converged pass can choose an outgoing branch.
    The first look reads the stores held still, and a switch of a rate inside its band
    on the side in force (`Run.carried`, `Ev.sided`): it gives the motion of the answers
    and decides none. Where nothing moves after it, the settling stands, unless an answer
    rests on a read on the side in force (`Run.assumed`): the later looks then read it
    again with the stores at rest. Else they read the switch with the motion.
    """
    view = run.view
    view.levels, view.rates = {}, {}
    run.carried, assumed = False, run.assumed
    view.levels, view.rates, moving, follow = _carried(run)
    # The view holds the motion after the moment from here, and a rate reads it (`Ev.sided`).
    run.carried, run.assumed = True, assumed
    if settling and not (view.levels or view.rates or run.assumed):
        return [], moving, [], []
    run.assumed = False  # each answer is read again below, with the motion or with the stores at rest
    for depth in range(len(view.live) + 1):
        changed, stops, contacts, again = [], [], [], {}
        run.sides_read = {}  # the sides of this pass alone (`Ev.kept_side`)
        run.breaches = set()
        for comp in run.components:
            ev = run.Ev(run, view, None, mode='germ', unknowns=set(comp.vars))
            problem = assemble(run, comp, ev, again)
            if settling and problem['signature'] != comp.signature:
                changed.append(comp)
            stops += ev.shared.stops
            contacts.extend(ev.shared.contacts)
        difference = next(
            (
                f
                for f in view.live
                if (f in again) != (f in follow) or (f in again and again[f].c != follow[f].c)
            ),
            None,
        )
        if difference is None:
            return changed, moving, stops, contacts
        if depth == len(view.live):
            raise NotCovered(
                f'{difference.label}: a request that reads a store while that store moves in a feedback loop'
            )
        view.levels, view.rates, moving, follow = _carried(run, again)


def motion(run):
    """Set the exact store and rate trajectories and find their first setting and bound contacts."""
    view = run.view
    _, moving, stops, contacts = _trajectories(run, settling=False)
    run.bound_contacts = []
    for cell, p in view.levels.items():
        lo, hi = view.bounds.get(cell, (None, None))
        for bound, outward in ((lo, -1), (hi, 1)):
            if bound is None:
                continue
            gap = p - bound
            if cell in view.held_drifts and run.on_stock_target(cell, view.cells[cell], bound):
                # An accumulated physical net can end this allocation regime even
                # though no single instantaneous rate was large enough to release it.
                for direction in (-1, 1):
                    edge = run.stock_band_edge(cell, bound, direction)
                    reached = (p - edge).first_root()
                    if reached is not None:
                        stops.append(reached)
            if gap.c[0] == 0 and gap.sign_after() == outward:
                raise NotCovered(
                    f'{label(cell)} would leave its range: a rate that moves while its store is on a bound'
                )
            root = gap.first_root()
            if root is not None:
                stops.append(root)
                run.bound_contacts.append((root, cell, bound))
    run.moving = moving
    run.switch_contacts = contacts
    return stops
