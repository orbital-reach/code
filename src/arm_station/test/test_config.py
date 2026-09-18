"""Preferences must never be able to stop the station from starting.

A station that will not come up because a config file is malformed is worse
than one that comes up with the wrong layout, so every failure path here falls
back to a default rather than raising.
"""

from arm_station.config import DEFAULTS, load_config


def test_missing_file_gives_defaults(tmp_path):
    assert load_config(tmp_path / 'absent.toml') == DEFAULTS


def test_malformed_file_gives_defaults(tmp_path):
    path = tmp_path / 'station.toml'
    path.write_text('layout = = "broken"', encoding='utf-8')
    assert load_config(path) == DEFAULTS


def test_unknown_values_are_rejected(tmp_path):
    path = tmp_path / 'station.toml'
    path.write_text('layout = "three_window"\narm_view_side = "up"\n', encoding='utf-8')
    assert load_config(path) == DEFAULTS


def test_valid_values_are_honoured(tmp_path):
    path = tmp_path / 'station.toml'
    path.write_text('layout = "single_window"\narm_view_side = "right"\n', encoding='utf-8')
    config = load_config(path)
    assert config['layout'] == 'single_window'
    assert config['arm_view_side'] == 'right'
