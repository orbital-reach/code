"""Per-machine window preferences.

Kept in ~/.config rather than the workspace: how many monitors a trailer has,
and which side of the desk the camera screen sits on, are properties of that
installation, not of the source tree.
"""

import os
import tomllib
from pathlib import Path

LAYOUTS = ('two_window', 'single_window')
ARM_VIEW_SIDES = ('left', 'right')

DEFAULTS = {
    'layout': 'two_window',
    'arm_view_side': 'left',
}


def config_path() -> Path:
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'station.toml'


def load_config(path: Path | None = None) -> dict:
    """Read preferences, falling back to defaults for anything missing or invalid.

    A station that will not start because a child edited a config file is worse
    than one that starts with the wrong layout, so every failure here is soft.
    """
    path = path or config_path()
    config = dict(DEFAULTS)

    try:
        raw = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError):
        return config

    if raw.get('layout') in LAYOUTS:
        config['layout'] = raw['layout']
    if raw.get('arm_view_side') in ARM_VIEW_SIDES:
        config['arm_view_side'] = raw['arm_view_side']
    return config
