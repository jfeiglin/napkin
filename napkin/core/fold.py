"""The two walks with no recursion (re-audit 15): `walked` runs a computation over the dependency graph,
and `fold` gives the value of an expression from the values of its parts.

A walk that follows formulas, links, reductions or keyed reads goes as deep as the chain that it
follows, so a walk by calls fails on a long chain with Python's recursion limit. Each such walk is a
computation instead: a generator that yields each computation that it needs and is sent its result,
and returns its own. `walked` keeps the computations that wait on an explicit stack. The compiler
walks the model so (`model/semantic.py`), the proofs walk the program so (`program/proofs.py`), and the
engine walks the graph so (the start of a run, the present, the expansions of the plan, the conditions
of a run, the near-ties of a test, the formulas of a component).

`fold(node, table, known)` is the walk of one expression of `expr`. A consumer gives:

- `known(node)`: the value of a node that the consumer settles by itself (a constant, a reference,
  a part that it knows from elsewhere), or `PARTS` for a node whose value its operation gives from the
  values of its parts. A constant and a reference are always settled here. `known` can also give a
  computation, as a handler does (below): so the value of a reference to a formula can be the value of
  the formula's definition, folded in its place.
- `table`: the handler of each operation, by its name (`ops.operation_of`), which `ops.handlers`
  checks. A handler `handler(context, node)` returns the value of the node. A handler that needs the
  value of a part is a generator: it yields the part and is sent its value, so it asks only for the
  parts that it needs, in its own order (the branch that a test takes, the left side after the
  right). A failure of a part is raised in the handler that asked for it, where a call would raise
  it.

The value of each node is kept for the call (`memo`), so a part that an expression holds in many
places is folded once. A failure is not kept. A caller that asks again with the same `known` can give
its own `memo`.

Which consumers fold, and which keep a walk of their own (`docs/design/README.md`, "Expressions and
operations"): the derivative (`derivatives`), the linear form (`linear`), the sign (`signs`) and the
unit (`units`) fold. The value (`evaluation`) writes the code of an expression, which is a walk of its
own; the values of many instances (`arrays`) ask for a part with the instances that need it, so the
value of a part is not one value of the node; the interval (`intervals`) of a part depends on the facts
of its branch, so it is not one value of the node either; the exact value of literals (`literals`)
also reads the trees of the compiler, which are not nodes of `expr` and can hold a cycle of reads.
"""

from __future__ import annotations

from types import GeneratorType

from . import ops

# What `known` gives for a node whose value its operation gives from its parts.
PARTS = object()
# A node that the memo does not hold.
_MISSING = object()


def walked(computation):
    """The result of a computation over the dependency graph (see the module); an exception that a
    needed one raises is thrown into the one that waits for it, where a call would have raised it.
    An evaluation that the core compiles (`timeline/reads.lazily`) cannot yield: it raises
    `engine.failures.Pending` for a value that its computation does not know yet, which yields that
    value's computation and evaluates it again (the reads that it made are kept, so none is made
    twice)."""
    stack, sent, thrown = [computation], None, None
    while True:
        top = stack[-1]
        try:
            asked = top.send(sent) if thrown is None else top.throw(thrown)
        except StopIteration as done:
            stack.pop()
            if not stack:
                return done.value
            sent, thrown = done.value, None
            continue
        except Exception as problem:
            stack.pop()
            if not stack:
                raise
            sent, thrown = None, problem
            continue
        stack.append(asked)
        sent, thrown = None, None


def fold(node, table, known, context=None, memo=None):
    """The value of `node` by the handlers of `table`, each called with `context` (see the module).
    `memo` keeps the value of each node that is folded; with none, a memo lives for this call."""
    memo = {} if memo is None else memo
    found = memo.get(node, _MISSING)
    if found is not _MISSING:
        return found
    found = known(node)
    if found is PARTS:
        found = table[ops.operation_of(node)](context, node)
    if type(found) is not GeneratorType:
        memo[node] = found
        return found
    stack, sent, thrown = [(node, found)], None, None
    while True:
        part, step = stack[-1]
        try:
            asked = step.send(sent) if thrown is None else step.throw(thrown)
        except StopIteration as done:
            stack.pop()
            memo[part] = sent = done.value
            thrown = None
            if not stack:
                return sent
            continue
        except Exception as problem:
            stack.pop()
            if not stack:
                raise
            sent, thrown = None, problem
            continue
        sent, thrown = memo.get(asked, _MISSING), None
        if sent is not _MISSING:
            continue
        try:
            sent = known(asked)
            if sent is PARTS:
                sent = table[ops.operation_of(asked)](context, asked)
        except Exception as problem:
            sent, thrown = None, problem
            continue
        if type(sent) is GeneratorType:
            stack.append((asked, sent))
            sent = None
        else:
            memo[asked] = sent
