"""
A ROS parameters file, read for one node as rcl reads it, for Station Lite. D-069.

The station hands its nodes settings from files like
`arm_description/config/enclosure.yaml`, through `<param from="..."/>` in a
launch file. Lite has no launch, so its stack reads the same files with this.

**Typed as rcl types them, not as Python's YAML does.** rcl's parser (C,
libyaml) decides a plain value's type itself: `1e-10` is a double there,
where PyYAML reads the same text as a string, because its float needs a dot.
Measured 2026-11-21: robot.launch.xml's `<param name="ik_eps" value="1e-10"/>`
goes into the node's params file as the plain `1e-10`, and arrives a double.
So each plain scalar is typed here by rcl's own order, from
`rcl_yaml_param_parser/src/parse.c` as it was read from memory, and the
result is held against the real rcl's on the station's own files in
lite/tests_against_real/test_launch_params.py:

- quoted, or tagged `!!str`: a string
- one of rcl's bool words (`true`, `yes`, `on`, `y`, in three cases): a bool
- what C's `strtol(text, &end, 0)` reads whole: an int (so `0x10` is 16 and
  `010` is 8)
- what C's `strtod` reads whole: a double (`1e-10`, `.5`, `inf`, `nan`)
- anything else: a string

A sequence takes its items' one type; items of two types are refused, as
rcl refuses them. Nested maps under `ros__parameters` become dotted names.

**Which sections apply** to a node named `name`: `/**`, `name`, `/name` and
`/**/name`, in the order the file has them, a later one over an earlier one.
Lite has no namespaces, so a section naming one is another node's.
"""

import math
import re

import yaml

_TRUE = {'y', 'Y', 'yes', 'Yes', 'YES', 'true', 'True', 'TRUE', 'on', 'On', 'ON'}
_FALSE = {'n', 'N', 'no', 'No', 'NO', 'false', 'False', 'FALSE', 'off', 'Off', 'OFF'}

# strtol, base 0: an optional sign, then hex after 0x, octal after a 0, or
# decimal. "08" is not whole as octal, so it falls through to strtod.
_INT = re.compile(r'[+-]?(0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)')
_FLOAT = re.compile(r'[+-]?(([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?'
                    r'|0[xX]([0-9a-fA-F]+\.?[0-9a-fA-F]*|\.[0-9a-fA-F]+)([pP][+-]?[0-9]+)?'
                    r'|inf|infinity|nan)', re.IGNORECASE)
_STR_TAG = 'tag:yaml.org,2002:str'
_UNTAGGED = '!lite-untagged'
_INT_LIMIT = 2 ** 63


class ParamsFileError(ValueError):
    """A parameters file rcl would refuse."""


class _Loader(yaml.SafeLoader):
    """PyYAML's reader with its typing turned off: a plain scalar keeps no tag.

    `yaml.compose` would otherwise tag a plain `1e-10` as a string, its own
    reading, and an explicit `!!str 5` could not be told from a plain `5`.
    """

    def resolve(self, kind, value, implicit):
        if kind is yaml.ScalarNode:
            return _UNTAGGED
        return super().resolve(kind, value, implicit)


def _scalar(node):
    if node.style in ("'", '"') or node.tag == _STR_TAG:
        return node.value
    text = node.value
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    if _INT.fullmatch(text):
        value = int(text, 0) if not re.fullmatch(r'[+-]?0[0-7]+', text) else int(text, 8)
        if -_INT_LIMIT <= value < _INT_LIMIT:
            return value
        # strtol overflows into ERANGE, which rcl does not take as an int.
    if _FLOAT.fullmatch(text):
        bare = text.lstrip('+-').lower()
        value = float.fromhex(text) if bare.startswith('0x') else float(text)
        # 1e400 is out of range for strtod (ERANGE): rcl keeps it a string.
        if not math.isinf(value) or 'inf' in bare:
            return value
    if text == '':
        raise ParamsFileError('a parameter with no value')
    return text


def _sequence(node, name):
    values = [_scalar(item) if isinstance(item, yaml.ScalarNode) else None
              for item in node.value]
    if not values or None in values:
        raise ParamsFileError(f'{name}: a list of plain values, not empty, is needed')
    kinds = {type(v) for v in values}
    if len(kinds) > 1:
        raise ParamsFileError(f'{name}: Sequence should be of same type, '
                              f'has {sorted(k.__name__ for k in kinds)}')
    return values


def _flatten(node, prefix, out):
    for key_node, value_node in node.value:
        name = f'{prefix}{key_node.value}'
        if isinstance(value_node, yaml.MappingNode):
            _flatten(value_node, name + '.', out)
        elif isinstance(value_node, yaml.SequenceNode):
            out[name] = _sequence(value_node, name)
        else:
            out[name] = _scalar(value_node)


def _applies(section, node_name):
    return section in ('/**', node_name, f'/{node_name}', f'/**/{node_name}')


def read(text: str, node_name: str) -> dict:
    """Return {parameter: value} that a params file's text gives node `node_name`."""
    root = yaml.compose(text, Loader=_Loader)
    out = {}
    if root is None:
        return out
    if not isinstance(root, yaml.MappingNode):
        raise ParamsFileError('a parameters file is a map of node names')
    for key_node, body in root.value:
        if not _applies(key_node.value, node_name):
            continue
        if not isinstance(body, yaml.MappingNode):
            raise ParamsFileError(f'{key_node.value}: holds no ros__parameters')
        for inner_key, inner in body.value:
            if inner_key.value != 'ros__parameters':
                raise ParamsFileError(
                    f'{key_node.value}: {inner_key.value!r} where ros__parameters belongs')
            _flatten(inner, '', out)
    return out


def read_file(path, node_name: str) -> dict:
    """Return {parameter: value} that the params file at `path` gives `node_name`."""
    with open(path, encoding='utf-8') as handle:
        return read(handle.read(), node_name)
