"""Texts of the language as trees, and what the relations do with a tree: find the names that it declares,
give them other names, and change its nodes.

A relation changes how a model is written. It does so on the tree of the parser (`napkin/model/language`),
and it writes the tree as text again (`write`). So a changed model goes through the whole compiler, as a model
of an author does. This module imports no part of an engine.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import fields, is_dataclass, replace

from napkin.model.language import nodes as n
from napkin.model.language.format import write
from napkin.model.language.parse import DISTRIBUTIONS, FUNCTIONS, METHODS, RESERVED, TYPE_WORDS, parse

__all__ = ['Renaming', 'declared', 'distinct', 'mapped', 'own_order', 'plain', 'read', 'walk', 'write']

# The words that the language gives a meaning after a dot, or in the origin of a part. A declared name that is
# one of them keeps its name.
FIELDS = frozenset(
    {
        *(
            'actual_rate',
            'request',
            'capacity',
            'allocation',
            'served_fraction',
            'outflow',
            'inflow',
            'flows',
        ),
        *('forward', 'backward', 'source', 'sink', 'instances', 'occurrences', 'started', 'done', 'active'),
        *('mean', 'std', 'status', 'external', 'id', 'title', 'step', 'do', 'then', 'draw', 'setup', 'case'),
        *('constraint', 'objective', 'solve_for', 'inputs', 'args'),
    }
)
FIXED = FIELDS | RESERVED | FUNCTIONS | DISTRIBUTIONS | METHODS | TYPE_WORDS
WORD = re.compile(r'[A-Za-z_]\w*')


def mapped(node, change):
    """A tree with `change` applied to each node, from the leaves to the root. A node that `change` gives as
    a tuple of lines takes the place of one line in its block. A node in which nothing changes stays the
    same object, so `change` can know the nodes of the tree by their identity."""
    if isinstance(node, tuple):
        found = []
        for item in node:
            made = mapped(item, change)
            found += made if isinstance(made, tuple) and isinstance(item, n.Line) else [made]
        same = len(found) == len(node) and all(x is y for x, y in zip(found, node))
        return node if same else tuple(found)
    if not is_dataclass(node) or not type(node).__module__.endswith('language.nodes'):
        return node
    values = {item.name: getattr(node, item.name) for item in fields(node)}
    under = (tuple, n.Node, n.UnitOp)
    made = {name: mapped(value, change) for name, value in values.items() if isinstance(value, under)}
    other = {name: value for name, value in made.items() if value is not values[name]}
    return change(replace(node, **other) if other else node)


def walk(node):
    """Each node of a tree, a parent before its children."""
    if isinstance(node, tuple):
        for item in node:
            yield from walk(item)
    elif is_dataclass(node):
        yield node
        for item in fields(node):
            yield from walk(getattr(node, item.name))


def plain(tree):
    """A tree without what no run reads: the evidence, the notes, the options and the named runs."""

    def bare(node):
        if isinstance(node, n.Described):
            return replace(node, cites=(), evidence=())
        return replace(node, cites=()) if isinstance(node, (n.Assign, n.Move)) else node

    out = (n.Record, n.Options, n.Runs, n.Notes)
    return mapped(replace(tree, items=tuple(item for item in tree.items if not isinstance(item, out))), bare)


def read(text):
    """The tree of a text, without what no run reads."""
    return plain(parse(text))


def declared(tree):
    """The names that a tree declares, in the order of the text: members, templates, values, flows, events,
    solvers, parameters, captures and the members of enums."""
    found = {}
    named = (n.Entity, n.Table, n.Declaration, n.Flow, n.Event, n.Param, n.Capture, n.Solver, n.Binding)
    for node in walk(tree):
        if isinstance(node, (*named, n.Unknown)):
            found[node.name] = None
        elif isinstance(node, n.EnumType):
            found |= dict.fromkeys(node.members)
    return tuple(name for name in found if name not in FIXED)


def own_order(tables):
    """The ids of the rows of the tables: the order of the ids is the order of the rows, so an id has a
    meaning (docs/language/values-and-types.md, "Tables")."""
    found = set()
    for text in tables.values():
        rows = list(csv.reader(io.StringIO(text)))
        columns = [re.split(r'[:@ ]', cell.strip())[0] for cell in rows[0]]
        if 'id' in columns:
            found |= {row[columns.index('id')].strip() for row in rows[1:] if row}
    return found


class Renaming:
    """Other names for the names that a text declares: `names` is {the name: the other name}. The same name
    gets the same other name in each place, so what a name hides stays hidden. The units keep their names."""

    def __init__(self, names):
        self.names = names

    def __call__(self, name):
        return self.names.get(name, name)

    def path(self, text):
        """The path of a value, the origin of a part or the owner of an entry, under the other names."""
        return WORD.sub(lambda found: self(found.group()), text)

    def text(self, tree):
        """The tree under the other names."""

        def renamed(node):
            if isinstance(node, (n.Property, n.Flow)):
                changed = {'path': node.path} if isinstance(node, n.Property) else {}
                if isinstance(node, n.Flow):
                    changed = {'source': node.source, 'sink': node.sink}
                node = replace(node, **{key: tuple(map(self, value)) for key, value in changed.items()})
            if isinstance(node, n.EnumType):
                return replace(node, members=tuple(map(self, node.members)))
            if isinstance(node, n.Case):
                return replace(node, member=self(node.member))
            if isinstance(node, n.Table):
                return replace(node, name=self(node.name), template=self(node.template))
            if isinstance(node, n.Call) and node.named:
                return replace(node, named=tuple((self(name), value) for name, value in node.named))
            if isinstance(node, n.Quantity):
                return replace(node, unit=tuple((op, self(name)) for op, name in node.unit))
            if isinstance(node, (n.Method, n.RunLine, n.Use)) or not hasattr(node, 'name'):
                return node
            return replace(node, name=self(node.name))

        return mapped(tree, renamed)

    def tables(self, tables):
        """The tables under the other names: the columns, the members of enums and the paths of members."""
        found = {}
        for file, text in tables.items():
            rows = list(csv.reader(io.StringIO(text)))
            rows[0] = [WORD.sub(lambda word: self(word.group()), cell, count=1) for cell in rows[0]]
            rows[1:] = [[self.path(cell) for cell in row] for row in rows[1:]]
            out = io.StringIO()
            csv.writer(out, lineterminator='\n').writerows(rows)
            found[file] = out.getvalue()
        return found


def distinct(tree, tables, units, taken=()):
    """Other names for the names of a text, each unlike each name of `taken` and each unit. A suffix gives
    them, so a name keeps its first letter: a capital has a meaning. The ids of tables keep their names."""
    keep = own_order(tables) | set(units)
    names = [name for name in declared(tree) if name not in keep]
    taken, suffix = set(taken) | set(units) | set(declared(tree)) | FIXED, '_z'
    while any(name + suffix in taken for name in names):
        suffix += 'z'
    return Renaming({name: name + suffix for name in names})
