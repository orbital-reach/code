"""
ROS message types for Station Lite, built from their .msg definitions. D-069.

The station's code says `from sensor_msgs.msg import Joy` and fills one in.
On a school laptop there is no ROS to import that from, so the packages under
lite/standins carry those names and get their classes here, made at import
from the same .msg text ROS generates its own from (copied into
lite/data/interfaces by lite/tools/sync_interfaces.py).

WHAT A MESSAGE HERE DOES AS rclpy's DOES, because code was written on it:

- A field takes whatever it is given, unchecked, as on ROS 2 Jazzy: a
  float field holds an int if handed one. rclpy checks only when
  ROS_PYTHON_CHECK_FIELDS is 1, which the station never sets; with it set
  these classes check too, and refuse what rclpy refuses, with its
  AssertionError. (First written always checking, from what older ROS did;
  the comparison with the real classes showed otherwise, 2026-11-13.)
- A list given to a field of numbers becomes an `array.array` at once (and a
  fixed-size one a numpy array), checked or not, so `msg.axes = [0.1]` reads
  back 0.10000000149011612, as it does on the station, and a list of the
  wrong kind of number is refused by `array` itself.
- A message handed to a subscriber is a copy, with every float32 rounded to
  what would have crossed the wire (`received()`).

What is not here: services and actions, bounded-size checks, wstring. A
definition that uses one fails loudly when its package is imported.
"""

import array
from collections import UserList, UserString
from collections.abc import Sequence, Set
import math
import os
from pathlib import Path
import re
import struct

import numpy as np

# Where the .msg files are: <root>/<package>/msg/<Name>.msg.
DEFINITIONS = Path(__file__).resolve().parents[2] / 'data' / 'interfaces'

# rclpy's own switch, read once as rclpy reads it. A test may set this.
CHECK_FIELDS = os.environ.get('ROS_PYTHON_CHECK_FIELDS', '') == '1'

# primitive: (array typecode or None, numpy dtype or None, IDL name)
_NUMBERS = {
    'float32': ('f', np.float32, 'float'),
    'float64': ('d', np.float64, 'double'),
    'int8': ('b', np.int8, 'int8'),
    'uint8': ('B', np.uint8, 'uint8'),
    'int16': ('h', np.int16, 'int16'),
    'uint16': ('H', np.uint16, 'uint16'),
    'int32': ('i', np.int32, 'int32'),
    'uint32': ('I', np.uint32, 'uint32'),
    'int64': ('q', np.int64, 'int64'),
    'uint64': ('Q', np.uint64, 'uint64'),
    'char': ('B', np.uint8, 'uint8'),
}
_INT_RANGE = {
    'int8': (-2 ** 7, 2 ** 7 - 1), 'uint8': (0, 2 ** 8 - 1),
    'int16': (-2 ** 15, 2 ** 15 - 1), 'uint16': (0, 2 ** 16 - 1),
    'int32': (-2 ** 31, 2 ** 31 - 1), 'uint32': (0, 2 ** 32 - 1),
    'int64': (-2 ** 63, 2 ** 63 - 1), 'uint64': (0, 2 ** 64 - 1),
    'char': (0, 2 ** 8 - 1),
}
_FLOAT32_MAX = 3.402823466e+38
_PRIMITIVES = set(_NUMBERS) | {'bool', 'byte', 'string'}
_FLOAT32 = struct.Struct('f')

_TYPE = re.compile(r'^(?P<base>[A-Za-z][\w/]*)(?:<=\d+)?(?P<array>\[(?:<=)?\d*\])?$')
_CONSTANT = re.compile(r'^(?P<type>\S+)\s+(?P<name>[A-Z][A-Z0-9_]*)\s*=\s*(?P<value>.+)$')
_FIELD = re.compile(r'^(?P<type>\S+)\s+(?P<name>[a-z][a-z0-9_]*)(?:\s+(?P<default>.+))?$')


class DefinitionError(Exception):
    """A .msg file this module cannot read, or cannot find."""


class Field:
    """One line of a .msg: a name, what it holds, and how many."""

    __slots__ = ('name', 'base', 'package', 'many', 'size', 'default_text')

    def __init__(self, name, base, package, many, size, default_text):
        self.name = name              # the field's name
        self.base = base              # 'float32', or a message's name
        self.package = package        # the message's package; None for a primitive
        self.many = many              # an array of them
        self.size = size              # how many, for a fixed-size array; else None
        self.default_text = default_text

    @property
    def nested(self):
        return self.package is not None


def _strip_comment(line: str) -> str:
    """Return the line without its # comment, minding a # inside quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in '"\'':
            quote = ch
        elif ch == '#':
            return line[:i]
    return line


def parse(text: str, package: str):
    """Read a .msg file's text: (its fields in order, its constants by name)."""
    fields, constants = [], {}
    for raw in text.splitlines():
        line = _strip_comment(raw).strip()
        if not line:
            continue
        constant = _CONSTANT.match(line)
        if constant:
            constants[constant['name']] = _literal(constant['type'], constant['value'].strip())
            continue
        found = _FIELD.match(line)
        kind = _TYPE.match(found['type']) if found else None
        if not kind:
            raise DefinitionError(f'cannot read this line of a .msg: {raw!r}')
        base, brackets = kind['base'], kind['array']
        many = brackets is not None
        size = None
        if many and brackets[1:-1].isdigit():
            size = int(brackets[1:-1])
        if base in _PRIMITIVES:
            owner = None
        elif '/' in base:
            owner, base = base.split('/')[0], base.split('/')[-1]
        elif base == 'Header':
            owner = 'std_msgs'
        elif base == 'wstring':
            raise DefinitionError('wstring fields are not supported')
        else:
            owner = package
        fields.append(Field(found['name'], base, owner, many, size, found['default']))
    return fields, constants


def _literal(kind: str, text: str):
    """Turn a constant's or a default's text into its Python value."""
    base = _TYPE.match(kind)['base']
    if text.startswith('['):
        inner = text.strip()[1:-1].strip()
        return [_literal(base, part.strip()) for part in inner.split(',')] if inner else []
    if base == 'string':
        if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
            return text[1:-1]
        return text
    if base == 'bool':
        return text.lower() in ('true', '1')
    if base in ('float32', 'float64'):
        return float(text)
    if base == 'byte':
        return bytes([int(text, 0)])
    return int(text, 0)


def _is_sequence(value) -> bool:
    return (isinstance(value, (Sequence, Set, UserList))
            and not isinstance(value, (str, UserString)))


def _check_number(base, value, name):
    if base in ('float32', 'float64'):
        assert isinstance(value, float), f"The '{name}' field must be of type 'float'"
        if base == 'float32':
            assert not (value < -_FLOAT32_MAX or value > _FLOAT32_MAX) or math.isinf(value), \
                f"The '{name}' field must be a float in [-3.402823466e+38, 3.402823466e+38]"
    else:
        low, high = _INT_RANGE[base]
        assert isinstance(value, int), f"The '{name}' field must be of type 'int'"
        assert low <= value <= high, \
            f"The '{name}' field must be an integer in [{low}, {high}]"


def _checker(field, lookup):
    """Return what a value goes through to be put in a field: rclpy's own checks."""
    name, base = field.name, field.base

    if field.nested:
        def one(value):
            kind = lookup(field.package, base)
            assert isinstance(value, kind), \
                f"The '{name}' field must be a sub message of type '{base}'"
            return value

        def several(value):
            kind = lookup(field.package, base)
            assert _is_sequence(value) and all(isinstance(v, kind) for v in value), \
                f"The '{name}' field must be a set or sequence and each value of type '{base}'"
            return value
    elif base == 'string':
        def one(value):
            assert isinstance(value, str), f"The '{name}' field must be of type 'str'"
            return value

        def several(value):
            assert _is_sequence(value) and all(isinstance(v, str) for v in value), \
                f"The '{name}' field must be a set or sequence and each value of type 'str'"
            return value
    elif base == 'bool':
        def one(value):
            assert isinstance(value, bool), f"The '{name}' field must be of type 'bool'"
            return value

        def several(value):
            assert _is_sequence(value) and all(isinstance(v, bool) for v in value), \
                f"The '{name}' field must be a set or sequence and each value of type 'bool'"
            return value
    elif base == 'byte':
        def one(value):
            assert isinstance(value, (bytes, bytearray)) and len(value) == 1, \
                f"The '{name}' field must be of type 'bytes' and one long"
            return bytes(value)

        def several(value):
            assert _is_sequence(value) and all(
                isinstance(v, (bytes, bytearray)) and len(v) == 1 for v in value), \
                f"The '{name}' field must be a set or sequence and each value of type 'bytes'"
            return value
    else:
        typecode, dtype, _idl = _NUMBERS[base]

        def one(value):
            _check_number(base, value, name)
            return value

        if field.size is None:
            def several(value):
                if isinstance(value, array.array):
                    assert value.typecode == typecode, \
                        f"The '{name}' array.array() must have the type code of '{typecode}'"
                    return value
                assert _is_sequence(value), \
                    f"The '{name}' field must be a set or sequence"
                for v in value:
                    _check_number(base, v, name)
                return array.array(typecode, value)
        else:
            size = field.size

            def several(value):
                if isinstance(value, np.ndarray):
                    assert value.dtype == dtype, \
                        f"The '{name}' numpy.ndarray() must have the dtype of '{dtype.__name__}'"
                    assert value.size == size, \
                        f"The '{name}' numpy.ndarray() must have a size of {size}"
                    return value
                assert _is_sequence(value) and len(value) == size, \
                    f"The '{name}' field must be a set or sequence with length {size}"
                for v in value:
                    _check_number(base, v, name)
                return np.array(value, dtype=dtype)

    return several if field.many else one


def _taker(field):
    """Return what a value goes through with checking off: a conversion at most."""
    if field.many and field.base in _NUMBERS:
        typecode, dtype, _idl = _NUMBERS[field.base]
        if field.size is None:
            return lambda value: array.array(typecode, value)
        return lambda value: np.array(value, dtype=dtype)
    return lambda value: value


def _default(field, check, lookup):
    """Return a function giving a fresh default value for a field."""
    base = field.base
    if field.default_text is not None:
        # The .msg file's own default, through the same check as any value.
        value = _literal(base + ('[]' if field.many else ''), field.default_text)
        if field.many:
            return lambda: check(list(value))
        return lambda: check(value)
    if field.nested:
        if not field.many:
            return lambda: lookup(field.package, base)()
        if field.size is None:
            return list
        return lambda: [lookup(field.package, base)() for _ in range(field.size)]
    if base in _NUMBERS:
        typecode, dtype, _idl = _NUMBERS[base]
        zero = 0.0 if base in ('float32', 'float64') else 0
        if not field.many:
            return lambda: zero
        if field.size is None:
            return lambda: array.array(typecode)
        return lambda: np.zeros(field.size, dtype=dtype)
    zero = {'string': '', 'bool': False, 'byte': b'\x00'}[base]
    if not field.many:
        return lambda: zero
    if field.size is None:
        return list
    return lambda: [zero] * field.size


def _copier(field):
    """Return how a field's value is copied for a subscriber: as off the wire."""
    base = field.base
    if field.nested:
        if field.many:
            return lambda value: [item.received() for item in value]
        return lambda value: value.received()
    if base in _NUMBERS:
        typecode = _NUMBERS[base][0]
        if not field.many:
            if base == 'float32':
                return lambda value: _FLOAT32.unpack(_FLOAT32.pack(value))[0]
            return None
        if field.size is None:
            return lambda value: array.array(typecode, value)
        return lambda value: value.copy()
    if field.many:
        return list
    return None


def _idl_name(field) -> str:
    if field.nested:
        one = f'{field.package}/{field.base}'
    elif field.base in _NUMBERS:
        one = _NUMBERS[field.base][2]
    else:
        one = {'string': 'string', 'bool': 'boolean', 'byte': 'octet'}[field.base]
    if not field.many:
        return one
    return f'sequence<{one}>' if field.size is None else f'{one}[{field.size}]'


class Message:
    """What every message class here is: fields set by keyword, checked as rclpy checks."""

    __slots__ = ()
    # In capitals, because a field `x` is kept in a slot `_x`, and messages
    # do have fields called `type` and `fields`.
    _FIELDS = ()
    _DEFAULTS = ()
    _COPIERS = ()
    _TYPE_NAME = ''

    def __init__(self, **kwargs):
        for field, default in zip(self._FIELDS, self._DEFAULTS):
            if field.name in kwargs:
                value = kwargs.pop(field.name)
                if field.many and field.size is None and field.base in _NUMBERS:
                    # rclpy's constructor makes the array before the setter
                    # sees it, so even checked, `axes=[1]` is taken here and
                    # refused by `msg.axes = [1]`.
                    value = array.array(_NUMBERS[field.base][0], value)
                setattr(self, field.name, value)
            else:
                object.__setattr__(self, '_' + field.name, default())
        assert not (kwargs and CHECK_FIELDS), \
            'Invalid arguments passed to constructor: %s' % ', '.join(sorted(kwargs))

    @classmethod
    def get_fields_and_field_types(cls):
        return {field.name: _idl_name(field) for field in cls._FIELDS}

    def received(self):
        """Return this message as a subscriber gets it: its own copy, off the wire."""
        twin = object.__new__(type(self))
        for field, copy in zip(self._FIELDS, self._COPIERS):
            slot = '_' + field.name
            value = getattr(self, slot)
            object.__setattr__(twin, slot, value if copy is None else copy(value))
        return twin

    def __eq__(self, other):
        if not isinstance(other, type(self)):
            return False
        for field in self._FIELDS:
            mine, theirs = getattr(self, field.name), getattr(other, field.name)
            if isinstance(mine, np.ndarray) or isinstance(theirs, np.ndarray):
                if not np.array_equal(mine, theirs):
                    return False
            elif mine != theirs:
                return False
        return True

    __hash__ = None

    def __repr__(self):
        package, name = self._TYPE_NAME.split('/msg/')
        parts = ', '.join(f'{f.name}={getattr(self, f.name)!r}' for f in self._FIELDS)
        return f'{package}.msg.{name}({parts})'


_classes = {}


def message_class(package: str, name: str):
    """Return the class for one message type, building it the first time."""
    key = (package, name)
    if key in _classes:
        return _classes[key]
    path = DEFINITIONS / package / 'msg' / f'{name}.msg'
    if not path.is_file():
        raise DefinitionError(
            f'no definition of {package}/msg/{name}: {path} is not there '
            '(lite/tools/sync_interfaces.py copies them in)')
    fields, constants = parse(path.read_text(encoding='utf-8'), package)
    namespace = {
        '__slots__': tuple('_' + field.name for field in fields),
        '__module__': f'{package}.msg',
        '__qualname__': name,
        '_FIELDS': tuple(fields),
        '_TYPE_NAME': f'{package}/msg/{name}',
        '__doc__': f'{package}/msg/{name}, from {path.name}.',
    }
    namespace.update(constants)
    checks = [_checker(field, message_class) for field in fields]
    for field, check in zip(fields, checks):
        namespace[field.name] = _property('_' + field.name, check, _taker(field))
    cls = type(name, (Message,), namespace)
    # Registered before any nested type is looked up, which happens only when
    # a value is first made or checked: two messages may name each other.
    _classes[key] = cls
    cls._DEFAULTS = tuple(_default(field, check, message_class)
                          for field, check in zip(fields, checks))
    cls._COPIERS = tuple(_copier(field) for field in fields)
    return cls


def _property(slot, check, take):
    """Return a field's property: read from its slot, written checked or just taken."""
    def getter(self):
        return getattr(self, slot)

    def setter(self, value):
        object.__setattr__(self, slot, check(value) if CHECK_FIELDS else take(value))
    return property(getter, setter)


def names(package: str):
    """List the message names a package has definitions for."""
    folder = DEFINITIONS / package / 'msg'
    return sorted(path.stem for path in folder.glob('*.msg'))


def export(module_name: str, namespace: dict) -> None:
    """
    Fill a `<package>.msg` module with its classes.

    Called by lite/standins/<package>/msg/__init__.py, so that
    `from <package>.msg import Name` works as it does with ROS.
    """
    package = module_name.split('.')[0]
    found = names(package)
    if not found:
        raise DefinitionError(f'no message definitions for {package} under {DEFINITIONS}')
    for name in found:
        namespace[name] = message_class(package, name)
    namespace['__all__'] = found
