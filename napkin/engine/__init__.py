"""Run programs: the timeline engine and its solvers (`run`, `read` of the record of a run, and the
checkpoint of a run that a breakpoint stops: `paused`, the entry that ends its record so far, and
`resume`, which goes on with a checkpoint in this process or another; `methods_for`, the methods
that can hold each connected set of a run, which `Configuration.method` chooses); the studies of a
program under several configurations (`configurations`, `run_all`, `edits_for`, and the module
`study`); and Monte Carlo studies (`monte_carlo`, `SamplingSettings`).

Each name of the package loads its module on first use, by the rule of the names of `napkin`
(`napkin._exports`). So the import of one module of the engine loads no report, no study and no
compiler. This file names each module as text and never imports it.
"""

from .. import _exports

# The names of the package: {name: the module of the package that defines it}.
_EXPORTS = {
    'SamplingSettings': 'sampling',
    'SimulationError': 'failures',
    'configurations': 'study',
    'edits_for': 'study',
    'methods_for': 'timeline',
    'monte_carlo': 'uncertainty',
    'paused': 'timeline',
    'read': 'timeline',
    'resume': 'timeline',
    'run': 'timeline',
    'run_all': 'study',
}
__all__ = list(_EXPORTS)
__getattr__, __dir__ = _exports(globals(), _EXPORTS)
