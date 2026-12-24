"""The program that `test_engine_choice.py` runs in processes of its own: a second engine, `echo`, and one
use of each way to run a model.

`echo` gives the names of the default engine, and notes each name that a caller calls, with its process.
While a call of `echo` runs, the default engine may start a run or read a record. Outside such a call this
is a `Leak`: some code reached the default engine past the choice. The processes of a study import this
file again as their main module, so each registers `echo` before it runs a sample.
"""

import contextlib
import io
import os
import sys
import types
from pathlib import Path

from napkin import engine

LOG = Path(os.environ['CHOICE_LOG'])
MODEL = """scenario "Fill and drain"
    horizon 4 h
queue:
    input stay: h = 2 h in [0.5 h, 10 h]
    input arrivals: person/h = uniform(1, 3).draw() in [0 person/h,]
    waiting: person = 4 person in [0 person,]
    flow arrive: SOURCE -> this.waiting
        request = this.arrivals
    flow leave: this.waiting -> SINK
        request = formula(this.waiting / this.stay)
    check = event():
        after 1 h:
            this.waiting += 1 person
queue.check.start()
"""


class Leak(Exception):
    """The default engine ran with no call of `echo`."""


def _echo():
    """The module of the second engine (see the module)."""
    depth = [0]

    def noted(name, function):
        def call(*args, **options):
            with LOG.open('a') as log:
                log.write(f'{os.getpid()} {name}\n')
            depth[0] += 1
            try:
                return function(*args, **options)
            finally:
                depth[0] -= 1

        return call

    def guarded(function):
        def call(*args, **options):
            if not depth[0]:
                raise Leak(function.__qualname__)
            return function(*args, **options)

        return call

    def through(name, given):
        """A class of the engine: a subclass whose own operations note the call."""
        own = {}
        for each, member in vars(given).items():
            if isinstance(member, classmethod):
                own[each] = classmethod(noted(f'{name}.{each}', member.__func__))
            elif isinstance(member, types.FunctionType) and (each == '__init__' or not each.startswith('_')):
                own[each] = noted(f'{name}.{each}', member)
        return type(name, (given,), own)

    from importlib import import_module

    module = types.ModuleType('napkin.engine.echo')
    for name, path in engine.ENGINES[engine.DEFAULT].items():
        found = getattr(import_module(f'napkin.engine.{path}'), name)
        if name in ('Field', 'LiveRun', 'Reader'):
            found = through(name, found)
        elif isinstance(found, types.FunctionType):
            found = noted(name, found)
        setattr(module, name, found)
    from napkin.engine.timeline.record import Reader
    from napkin.engine.timeline.run import Run

    Run.__init__ = guarded(Run.__init__)
    Reader.__init__ = guarded(Reader.__init__)
    return module


sys.modules['napkin.engine.echo'] = _echo()
engine.ENGINES['echo'] = dict.fromkeys(engine.ENGINES[engine.DEFAULT], 'echo')


def _command(*args):
    """The output of a `napkin` command that must succeed."""
    from napkin import cli

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(args))
    assert not code, (code, out.getvalue())
    return out.getvalue()


def _ways(folder):
    """{the name of a way to run a model: a function that uses it}."""
    import napkin
    from napkin import dynamics, store
    from napkin.program.checkpoint import Breakpoint

    path = folder / 'model.scn'
    path.write_text(MODEL)
    model = napkin.load_scenario(path)
    program, configuration = model.program, model.configuration
    stops = (Breakpoint('queue.check.step[0]'),)

    def session():
        live = napkin.Session(program, configuration, stops)
        live.advance()
        live.view()
        live.edit('queue.waiting', 2)
        live.save(folder / 'stop')
        again = napkin.Session.load(folder / 'stop', program)
        assert again.advance() is None and live.advance() is None

    def resumed():
        stop = engine.loads(engine.dumps(engine.run(program, configuration, stops)))
        assert engine.resume(program, stop).failure is None

    def reported():
        record = napkin.run(program, configuration)
        napkin.report(record, program, configuration, ['queue.waiting'], [0, 4], table=model.table)

    def stored():
        with store.use(folder / 'runs'):
            store.run(program, configuration)
        assert store.verify(folder / 'runs', 1) == []

    def equilibria():
        field = dynamics.vector_field(program, configuration, {'queue.arrivals': 2})
        assert len(dynamics.equilibria(field, starts=2)) == 1

    def sensitivity():
        dynamics.input_factors(program, configuration, ['queue.stay'])
        dynamics.run_function(program, configuration, 'queue.waiting')({'queue.stay': 1, 'queue.arrivals': 2})

    def threshold():
        dynamics.input_threshold(
            program,
            configuration,
            'queue.stay',
            0.5,
            10,
            lambda record: engine.read(record, program, ['queue.waiting'], [4])[0].values[0] > 3,
            tol=1,
        )

    paths = ['queue.waiting']
    return {
        'run': lambda: napkin.read(napkin.run(program, configuration), program, paths, [4]),
        'resume': resumed,
        'report': reported,
        'store': stored,
        'session': session,
        'study': lambda: napkin.study(model),
        'monte carlo': lambda: napkin.monte_carlo(
            program, configuration, paths, [4], engine.SamplingSettings(4)
        ),
        'spread in processes': lambda: napkin.spread.spread(model, paths, samples=4, jobs=2),
        'equilibria': equilibria,
        'sensitivity': sensitivity,
        'threshold': threshold,
        'methods': lambda: engine.methods_for(program, configuration),
        'napkin run': lambda: _command('run', str(path)),
        'napkin run --json': lambda: _command('run', str(path), '--json'),
        'napkin sample': lambda: _command('sample', str(path), '--samples', '4', '--jobs', '2'),
        'napkin play': lambda: play(path),
    }


def play(path):
    """`napkin play` with one stop, where the reader goes on."""
    sys.stdin = io.StringIO('go\n')
    return _command('play', str(path), '--break', 'queue.check.step[0]')


if __name__ == '__main__':
    for way, use in _ways(Path(sys.argv[1])).items():
        with LOG.open('a') as log:
            log.write(f'{os.getpid()} == {way}\n')
        use()
