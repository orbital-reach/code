"""
Where Station Lite keeps its own files, never the station's. D-069.

The station keeps its settings in `~/.config/arm_station`, its missions in
`~/.local/share/arm_station` and its locks in `~/.cache/arm_station`, each
found through `XDG_CONFIG_HOME`, `ARM_STATION_DATA` and `XDG_CACHE_HOME`
(arm_station's `config.py`, `missions/store.py`, `power/tool.py` and the
rest). Lite points all three into one folder of its own before any of the
station's code is loaded, so that on a machine with both, the OptiPlex while
Lite is made, neither reads or changes the other's.

    Windows    %LOCALAPPDATA%\\StationLite
    elsewhere  ${XDG_DATA_HOME:-~/.local/share}/station_lite
    or         $STATION_LITE_HOME, for tests

That nothing is written outside it is for the machine to show, not this
docstring: lite/tests/test_lite_runs.py runs Lite with a home of its own
and lists every file that appeared.
"""

import os
from pathlib import Path
import sys

ENV_VAR = 'STATION_LITE_HOME'


def lite_home(environ=None, platform=None) -> Path:
    """Return Lite's own folder for this user."""
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    if environ.get(ENV_VAR):
        return Path(environ[ENV_VAR])
    if platform == 'win32':
        base = environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        return Path(base) / 'StationLite'
    base = environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'station_lite'


def station_environment(home: Path) -> dict:
    """The variables that send the station's own files into Lite's folder."""
    home = Path(home)
    return {
        'XDG_CONFIG_HOME': str(home / 'config'),
        'XDG_CACHE_HOME': str(home / 'cache'),
        'ARM_STATION_DATA': str(home / 'data'),
    }
