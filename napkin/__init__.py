"""napkin: a small typed language for simulation models, and its engine.

The model package reads and compiles a model file into its declared model and its program; the engine
runs a program under a configuration and gives the record of the run, which the report reads; the
studies run a program under many configurations; the dynamics package finds its rest states; the draw
package gives its static picture; the run store keeps the records of runs between commands. The
repository's maintainer tools (the checks, the comparisons, the publisher and the evidence tools) are
in `tools/`, outside the package.

The public Python API is the names of `_EXPORTS`:

    import napkin

    model = napkin.load_scenario('model.scn')
    record = napkin.run(model.program, model.configuration)
    found = napkin.report(record, model.program, model.configuration, ['tunings_done'], [0, 8760],
                          table=model.table)

- compile: `load_scenario` (a model file or package folder, with its run and edits), `load_package`
  (every model of a package);
- run and read: `run`, `read` (values at times) and `report` (values with their units, labels, lags
  `Lag`, status displays, evidence trails and near-ties);
- play: `Session` (one run stopped at breakpoints, shown and edited at each stop, saved, and resumed
  in this process or another: `napkin/session.py`);
- study: `study` (the named runs of a model), `edits_for` (an edit document for a model's
  revision), `monte_carlo` (samples of one run) and the module `spread` (a Monte Carlo study as a
  command asks for it);
- the run store: the module `store`, whose `use` and `default_directory` a script calls to keep its
  runs between processes;
- read the model: `instances` (the members of a template); `dynamics` (its rest states).

Each one loads its module on first use, so `import napkin` loads no other module of the package, nor
numpy or scipy. This file names the module of each export as text and never imports it. Everything
else is internal and may change in a minor version.

`_exports` gives the lazy names of a package: of this one, of `napkin.engine` and of `napkin.model`.
"""

from importlib import import_module as _import_module
from importlib import metadata as _metadata
from pathlib import Path as _Path


def _version():
    """The version of the installed distribution, `napkin-sim`, from its metadata. A source checkout
    that is not installed has no metadata: its version is the one that its `pyproject.toml` gives."""
    try:
        return _metadata.version('napkin-sim')
    except _metadata.PackageNotFoundError:
        pass
    import tomllib

    try:
        project = tomllib.loads(
            (_Path(__file__).resolve().parent.parent / 'pyproject.toml').read_text('utf-8')
        )
        return str(project['project']['version'])
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return '0+unknown'


__version__ = _version()
# The version of the documents that the engine reads: the edit document (`napkin/schema/`).
SCHEMA_VERSION = '0.0.1'


def _exports(namespace, table):
    """(`__getattr__`, `__dir__`) of the package whose globals are `namespace`: its names load on first
    use. `table` gives each name of the package the module that defines it, as its path in the
    package (`'model.compile'` in `napkin`), or a function that gives this path for the name, when the
    package chooses it at the first use (`napkin.engine`). A name whose path is the name itself is that
    module (`'spread': 'spread'`). Any other name that does not start with `_` is a module of the package,
    which loads on first use, or no attribute. A value is kept in the package after its first use.

    The package file names each module as text and imports none of them: `import napkin` loads no
    other module of the package. This is the one rule of the lazy names of the package
    (`napkin`, `napkin.engine` and `napkin.model`)."""
    package = namespace['__name__']

    def __getattr__(name):
        path = table.get(name)
        if callable(path):
            path = path(name)
        if path is not None:
            module = _import_module(f'{package}.{path}')
            value = module if path == name else getattr(module, name)
        elif name.startswith('_'):
            raise AttributeError(f'module {package!r} has no attribute {name!r}')
        else:
            try:
                value = _import_module(f'{package}.{name}')
            except ModuleNotFoundError as missing:
                if missing.name != f'{package}.{name}':
                    raise
                raise AttributeError(f'module {package!r} has no attribute {name!r}') from None
        namespace[name] = value
        return value

    def __dir__():
        return sorted({*namespace, *table})

    return __getattr__, __dir__


# The public API: {name: the module that defines it, as its path in the package}. `spread`, `store`
# and `dynamics` are modules.
_EXPORTS = {
    'load_scenario': 'model.compile',
    'load_package': 'package',
    'run': 'engine',
    'read': 'engine',
    'report': 'engine',
    'Lag': 'engine',
    'Session': 'session',
    'study': 'engine',
    'edits_for': 'engine',
    'monte_carlo': 'engine',
    'spread': 'spread',
    'store': 'store',
    'instances': 'model.views',
    'dynamics': 'dynamics',
}
__all__ = list(_EXPORTS)
__getattr__, __dir__ = _exports(globals(), _EXPORTS)
