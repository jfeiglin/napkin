"""The one serializer of napkin: the canonical bytes of a value (`value_bytes`), and the value of
canonical bytes (`decode`).

Each file that napkin writes holds its values in these bytes: the program file (`artifact.py`), the
checkpoint file (`napkin/engine/timeline/checkpoints.py`) and the entries of the run store
(`napkin/store.py`). The same bytes name what is the same: the digest of a program, the hash of a
model (`napkin.model.identity`), the key of a stored run, which combines the configuration's bytes
(`configuration_bytes`) with those of the request, and the fingerprint of a record
(`store.fingerprint`).

Two builds of one model give equal bytes; a change of a number, a unit, a name or the structure
gives different bytes. The encoding is tagged and length-prefixed, so two different values never
share bytes:

- None `N`, a yes/no `T` or `F`, an int `i<n>;`, a float bit for bit `f<hex>;`, a fraction
  `q<n>/<d>;`, a decimal number as written `d<text>;`, a text `s<size>:<its UTF-8>`;
- a tuple `(<n>:...)`, a list `[<n>:...]`, a dict `{<n>:<key><value>...}` in its order, a set
  `<<n>:...>` and a frozenset `z<n>:...>`, their items in the order of their bytes;
- a node of an expression by its kind and its parts, `E<tag>...` (`Ec<value>` for a constant);
- a record (a dataclass) by its class's qualified name and each field of its value in order,
  `R<size>:<name>{<field><value>...}` (a field that the record does not compare is no part of its
  value: a record read back has its default there);
- an object of a class that the caller lists (`objects`) by its class's name and its attributes in
  the order of their names, `O<size>:<name>{<attribute><value>...}`;
- a number of numpy by its type and its value, `g<dtype>:<value>`, and an array of numpy by its type,
  its shape and its items in order, `a<dtype>:<shape><items>`.

Nothing depends on the identity of an object or on the process. A value of any other type is a
TypeError, so nothing is keyed by its `repr`.

`decode` reads the bytes back: it gives a value equal to the one that was encoded, of the same
types, whose nodes are the nodes of `napkin/core/expr` themselves (each is made once), so a program
saved by one process and loaded by another has the same bytes and runs the same. It makes only the
classes that its caller names (`named`).
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from ..core import expr as nodes

# The tag of each kind of node, and the fields that it is made of, in order.
_NODES = (
    (nodes.Ref, b'r', ('name',)),
    (nodes.Unary, b'u', ('op', 'operand')),
    (nodes.Binary, b'b', ('op', 'left', 'right')),
    (nodes.Compare, b'p', ('ops', 'operands')),
    (nodes.BoolOp, b'o', ('op', 'values')),
    (nodes.IfElse, b'i', ('test', 'body', 'orelse')),
    (nodes.Call, b'l', ('function', 'args')),
)


def _node(node, out, memo, objects):
    """A node of an expression; a node that appears again is encoded once and copied."""
    found = memo.get(id(node))
    if found is not None:
        out.append(found)
        return
    own = []
    if isinstance(node, nodes.Const):
        own.append(b'Ec')
        _encode(node.value, own, memo, objects)
    else:
        for kind, tag, names in _NODES:
            if isinstance(node, kind):
                own.append(b'E' + tag)
                for name in names:
                    _encode(getattr(node, name), own, memo, objects)
                break
        else:
            raise TypeError(f'no node of a program: {type(node).__name__}')
    written = b''.join(own)
    # The node lives while the value holds it, so its id stays its own during the encoding.
    memo[id(node)] = written
    out.append(written)


def _encode(value, out, memo, objects):
    kind = type(value)
    if value is None:
        out.append(b'N')
    elif kind is bool:
        out.append(b'T' if value else b'F')
    elif kind is int:
        out.append(b'i%d;' % value)
    elif kind is float:
        out.append(b'f' + value.hex().encode() + b';')
    elif kind is Fraction:
        out.append(b'q%d/%d;' % (value.numerator, value.denominator))
    elif kind is str:
        data = value.encode('utf-8', 'surrogatepass')
        out.append(b's%d:' % len(data))
        out.append(data)
    elif kind is tuple:
        out.append(b'(%d:' % len(value))
        for item in value:
            _encode(item, out, memo, objects)
        out.append(b')')
    elif isinstance(value, nodes.Node):
        _node(value, out, memo, objects)
    elif is_dataclass(value) and not isinstance(value, type):
        name = kind.__qualname__.encode()
        out.append(b'R%d:' % len(name) + name + b'{')
        for item in fields(value):
            if item.compare:
                _encode(item.name, out, memo, objects)
                _encode(getattr(value, item.name), out, memo, objects)
        out.append(b'}')
    elif kind is list:
        out.append(b'[%d:' % len(value))
        for item in value:
            _encode(item, out, memo, objects)
        out.append(b']')
    elif kind is dict:
        out.append(b'{%d:' % len(value))
        for key, item in value.items():
            _encode(key, out, memo, objects)
            _encode(item, out, memo, objects)
        out.append(b'}')
    elif kind is set or kind is frozenset:
        items = sorted(_bytes(item, objects) for item in value)
        out.append((b'<%d:' if kind is set else b'z%d:') % len(items))
        out.extend(items)
        out.append(b'>')
    elif kind is Decimal:
        out.append(b'd' + str(value).encode() + b';')
    elif kind.__module__ == 'numpy':
        _numpy(value, out, memo, objects)
    elif kind in objects:
        name = kind.__qualname__.encode()
        out.append(b'O%d:' % len(name) + name + b'{')
        for key, item in sorted(vars(value).items()):
            _encode(key, out, memo, objects)
            _encode(item, out, memo, objects)
        out.append(b'}')
    else:
        raise TypeError(f'no canonical bytes of a {kind.__qualname__}')


def _numpy(value, out, memo, objects):
    """A number or an array of numpy, of a type that holds no Python object."""
    import numpy as np

    if isinstance(value, np.generic) and not value.dtype.hasobject:
        out.append(b'g' + value.dtype.str.encode() + b':')
        _encode(value.item(), out, memo, objects)
    elif isinstance(value, np.ndarray) and not value.dtype.hasobject:
        out.append(b'a' + value.dtype.str.encode() + b':')
        _encode(tuple(value.shape), out, memo, objects)
        _encode(tuple(value.ravel().tolist()), out, memo, objects)
    else:
        raise TypeError(f'no canonical bytes of a {type(value).__qualname__}')


def _bytes(value, objects=()):
    out = []
    _encode(value, out, {}, objects)
    return b''.join(out)


def program_bytes(program):
    """The canonical bytes of a program."""
    return _bytes(program)


def value_bytes(value, objects=()):
    """The canonical bytes of a value (see the module): a record, a collection, a number, a text, a
    node, and an object of a class of `objects` by its attributes."""
    return _bytes(value, frozenset(objects))


def configuration_bytes(configuration):
    """The canonical bytes of a configuration, without its request, and without its method when it
    chooses none: the engine's own choice of methods is part of the engine, which a stored run keys
    separately (`store.key`), so the hash of a model does not depend on the field."""
    out, memo = [b'Configuration{'], {}
    for item in fields(configuration):
        if item.name != 'request' and not (item.name == 'method' and configuration.method is None):
            _encode(item.name, out, memo, ())
            _encode(getattr(configuration, item.name), out, memo, ())
    out.append(b'}')
    return b''.join(out)


# ---- reading the bytes back ----------------------------------------------------------------------


def named(*kinds):
    """The classes that `decode` may make, by their qualified names: the records and the classes of
    objects that bytes may hold. Two classes of one name are a ValueError: the bytes could not tell
    them apart."""
    found = {}
    for kind in kinds:
        if found.setdefault(kind.__qualname__, kind) is not kind:
            raise ValueError(f'two classes are named {kind.__qualname__}: {found[kind.__qualname__]}, {kind}')
    return found


# The maker of each kind of node by its tag: each takes the fields of its node in their order.
_MAKERS = {
    b'r': nodes.ref,
    b'u': nodes.unary,
    b'b': nodes.binary,
    b'p': nodes.compare,
    b'o': nodes.boolean,
    b'i': nodes.if_else,
    b'l': nodes.call,
}
_FIELDS = {tag: len(names) for _, tag, names in _NODES}
# The closing mark of each collection, and the type that its items make.
_COLLECTIONS = {b'(': (b')', tuple), b'[': (b']', list), b'<': (b'>', set), b'z': (b'>', frozenset)}


class Malformed(ValueError):
    """Bytes that are no canonical value: where they stop being one, and why."""


def decode(data, records):
    """The value of canonical bytes: equal to the value that `value_bytes` encoded, of the same types,
    with the nodes of `napkin/core/expr` themselves. `records` maps the qualified name of each class
    that the bytes may hold (`named`) to the class: a record must have the fields of its class, in
    their order, and an object its attributes in the order of their names. Raises `Malformed` with
    the byte at which the bytes stop being a value."""
    reader = _Reader(bytes(data), records)
    value = reader.value()
    if reader.at != len(reader.data):
        reader.fail('the value ends before the bytes do')
    return value


class _Reader:
    """A cursor over canonical bytes."""

    def __init__(self, data, records):
        self.data, self.records, self.at = data, records, 0

    def fail(self, message):
        raise Malformed(f'byte {self.at}: {message}')

    def take(self, size):
        end = self.at + size
        if end > len(self.data):
            self.fail('the bytes end inside a value')
        found, self.at = self.data[self.at : end], end
        return found

    def until(self, stop):
        """The bytes up to `stop`, which is passed."""
        end = self.data.find(stop, self.at)
        if end < 0:
            self.fail(f'no {stop.decode()} ends the value')
        found, self.at = self.data[self.at : end], end + 1
        return found

    def size(self):
        written = self.until(b':')
        if not written.isdigit():
            self.fail(f'a size is a whole number, not {written!r}')
        return int(written)

    def expect(self, mark):
        if self.take(1) != mark:
            self.at -= 1
            self.fail(f'{mark.decode()} was expected')

    def number(self, read):
        written = self.until(b';')
        try:
            return read(written.decode('ascii'))
        except (ValueError, ZeroDivisionError, InvalidOperation):
            self.fail(f'no number is written {written!r}')

    def value(self):
        tag = self.take(1)
        if tag == b'N':
            return None
        if tag in (b'T', b'F'):
            return tag == b'T'
        if tag == b'i':
            return self.number(int)
        if tag == b'f':
            return self.number(float.fromhex)
        if tag == b'q':
            return self.number(lambda text: Fraction(*map(int, text.split('/'))))
        if tag == b'd':
            return self.number(Decimal)
        if tag == b's':
            return self.take(self.size()).decode('utf-8', 'surrogatepass')
        if tag in _COLLECTIONS:
            close, made = _COLLECTIONS[tag]
            items = made(self.value() for _ in range(self.size()))
            self.expect(close)
            return items
        if tag == b'{':
            items = {}
            for _ in range(self.size()):
                key = self.value()
                items[key] = self.value()
            self.expect(b'}')
            return items
        if tag == b'E':
            return self.node()
        if tag == b'R':
            return self.record()
        if tag == b'O':
            return self.object()
        if tag in (b'g', b'a'):
            return self.numpy(tag)
        self.at -= 1
        self.fail(f'no value starts with {tag!r}')

    def node(self):
        tag = self.take(1)
        if tag == b'c':
            return nodes.const(self.value())
        if tag not in _MAKERS:
            self.at -= 1
            self.fail(f'no node of a program has the tag {tag!r}')
        return _MAKERS[tag](*(self.value() for _ in range(_FIELDS[tag])))

    def kind(self, what):
        """The class of a record or of an object, by its name."""
        name = self.take(self.size()).decode('utf-8')
        kind = self.records.get(name)
        if kind is None or is_dataclass(kind) != (what == 'record'):
            self.fail(f'no {what} of this napkin is named {name}')
        self.expect(b'{')
        return name, kind

    def ends(self):
        """Whether the fields of a record or an object end here."""
        return self.data[self.at : self.at + 1] == b'}'

    def record(self):
        name, kind = self.kind('record')
        values = {}
        for item in fields(kind):
            if not item.compare:
                continue
            if self.ends():
                self.fail(f'the record {name} ends before its field {item.name}')
            found = self.value()
            if found != item.name:
                self.fail(f'the record {name} has the field {item.name} here, not {found!r}')
            values[item.name] = self.value()
        if not self.ends():
            self.fail(f'the record {name} has more fields than this napkin gives it')
        self.at += 1
        try:
            return kind(**values)
        except (TypeError, ValueError) as error:
            self.fail(f'the record {name} cannot be made: {error}')

    def object(self):
        name, kind = self.kind('object')
        made = kind.__new__(kind)
        attributes = vars(made)
        while not self.ends():
            found = self.value()
            if not isinstance(found, str) or (attributes and found <= next(reversed(attributes))):
                self.fail(f'the object {name} has its attributes in the order of their names, not {found!r}')
            attributes[found] = self.value()
        self.at += 1
        return made

    def numpy(self, tag):
        import numpy as np

        written = self.until(b':')
        try:
            dtype = np.dtype(written.decode('ascii'))
        except (TypeError, ValueError, UnicodeDecodeError):
            self.fail(f'no type of numpy is written {written!r}')
        if dtype.hasobject:
            self.fail(f'the type {dtype} holds Python objects')
        if tag == b'g':
            try:
                return dtype.type(self.value())
            except (TypeError, ValueError, OverflowError) as error:
                self.fail(f'no number of the type {dtype}: {error}')
        shape, items = self.value(), self.value()
        if not isinstance(shape, tuple) or not all(type(size) is int for size in shape):
            self.fail(f'the shape of an array is a tuple of whole numbers, not {shape!r}')
        try:
            return np.array(items, dtype=dtype).reshape(shape)
        except (TypeError, ValueError, OverflowError) as error:
            self.fail(f'no array of the type {dtype} and the shape {shape}: {error}')
