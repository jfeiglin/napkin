"""The typed core of the compiler: what an expression is, apart from how it was written.

- `expr`: the nodes of an expression, each made once.
- `ops`: the contract of each operation of the language, and the check that a consumer handles each.
- `fold`: the walks with no recursion: the fold of an expression, and the driver of the walks of the
  dependency graph.
- `evaluation`: the value of a node, and the programs of many nodes; `arrays`: the values of a node
  for many instances at once.
- `units`: the units, and the unit of a node.
- `intervals`: the interval of a node over ranges, which proves its domains.
- `derivatives`, `linear`, `signs`: the derivative of a node, its linear form and its sign.
- `comparisons`: the band of a comparison of two numbers; `literals`: the exact value of literals.
- `errors`: the error of an expression, and how a message writes a number.
"""
