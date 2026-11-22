"""
Station Lite's params-file reader: what its docstring says rcl does, rule by rule.

Against itself here. lite/tests_against_real/test_launch_params.py holds it
against the real rcl, on the station's own files.
"""

import math

import pytest
from station_lite import params


def one(text):
    return params.read(f'n:\n  ros__parameters:\n    p: {text}\n', 'n')['p']


@pytest.mark.parametrize('text, value', [
    ('1e-10', 1e-10),            # a double to rcl, a string to PyYAML
    ('0.01', 0.01),
    ('.5', 0.5),
    ('-3', -3),
    ('0x10', 16),
    ('010', 8),                  # strtol, base 0: octal
    ('08', 8.0),                 # not whole as octal, so strtod's
    ('true', True), ('False', False), ('yes', True), ('Y', True), ('off', False),
    ('HEAD', 'HEAD'),
    ("''", ''),
    ("'1e-10'", '1e-10'),        # quoted: a string
    ('"true"', 'true'),
    ('!!str 5', '5'),
    ('1e400', '1e400'),          # out of strtod's range: rcl keeps the text
    ('inf', math.inf),
])
def test_a_plain_value_is_typed_as_rcl_types_it(text, value):
    got = one(text)
    assert got == value and type(got) is type(value), (text, got)


def test_nan_is_a_double():
    assert math.isnan(one('nan'))


def test_a_list_takes_its_items_one_type():
    assert one('[1.0, 2.5]') == [1.0, 2.5]
    assert one('[1, 2]') == [1, 2] and all(type(v) is int for v in one('[1, 2]'))
    assert one('[a, b]') == ['a', 'b']


def test_a_list_of_two_types_is_refused():
    with pytest.raises(params.ParamsFileError, match='same type'):
        one('[1, 2.5]')


def test_nested_maps_become_dotted_names():
    text = 'n:\n  ros__parameters:\n    a:\n      b: 1\n      c:\n        d: x\n'
    assert params.read(text, 'n') == {'a.b': 1, 'a.c.d': 'x'}


def test_only_the_nodes_own_sections_and_the_wildcards_apply_in_file_order():
    text = ('/**:\n  ros__parameters:\n    p: 1\n    q: 1\n'
            'other:\n  ros__parameters:\n    p: 9\n'
            'n:\n  ros__parameters:\n    p: 2\n'
            '/ns/n:\n  ros__parameters:\n    p: 8\n'
            '/**/n:\n  ros__parameters:\n    q: 3\n')
    assert params.read(text, 'n') == {'p': 2, 'q': 3}
    assert params.read(text, 'other') == {'p': 9, 'q': 1}


def test_a_section_without_ros__parameters_is_refused():
    with pytest.raises(params.ParamsFileError, match='ros__parameters'):
        params.read('n:\n  p: 1\n', 'n')


def test_the_stations_teleop_settings_read():
    from station_lite.paths import get_package_share_directory
    got = params.read_file(
        get_package_share_directory('arm_description') + '/config/enclosure.yaml',
        'cartesian_teleop')
    assert got['ee_bounds_min'] == [-0.361, -0.361, 0.02]
    # The enclosure node's section is not teleop's.
    assert 'interior_min' not in got
