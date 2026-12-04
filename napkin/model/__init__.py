"""The scenario language: read a model file and lower it to its program (docs/language/README.md).

The front end (`language/`) parses a file, `semantic` declares it (names, types and units),
`lowering` writes it as a program (`napkin/program`), `solvers` checks what each declared solver says
about what it determines, `runs` gives the configuration of one run under an edit document,
`identity` the hash of a model, and `compile` is the entry of all of them (`load_scenario`,
`compile_text`). `library` gives a model its units and its records, `evidence` checks the shared
evidence library, `support` gives the rule of evidence, `load` reads the JSON files, `ir` holds the
diagnostics of the compiler, and `views` gives what tools read of a compiled model (`instances`).

Each name of the package loads its module on first use, by the rule of the names of `napkin`
(`napkin._exports`). So the import of one module of the compiler loads no other part of it. This
file names each module as text and never imports it.
"""

from .. import _exports

# The names of the package: {name: the module of the package that defines it}.
_EXPORTS = {
    'LanguageError': 'language.problems',
    'ModelError': 'ir',
    'SourceError': 'load',
    'compile_text': 'compile',
    'load_json': 'load',
    'load_library': 'library',
    'load_scenario': 'compile',
}
__all__ = list(_EXPORTS)
__getattr__, __dir__ = _exports(globals(), _EXPORTS)
