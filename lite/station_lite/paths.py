"""
Where a package's files are, for Station Lite. D-069.

The station asks ament for a package's installed `share` folder
(`get_package_share_directory('arm_teleop')`) and reads its config from
there. Lite has no install: it reads the same files from a folder of
packages, `<root>/<package>/`. In this repo that is `src/`, where each
package keeps `config/`, `urdf/` and the rest under the names it installs
them by. A packaged Lite sets STATION_LITE_PACKAGES to its own copy.

**Only the packages Lite carries are found** (CARRIED); any other is not
found, as on a machine that never installed it. That is what keeps the
station's GUI from starting things Lite has not got. `arm_gazebo` above
all: where its `launch/twin.launch.xml` is found, the GUI offers SIMULATION
and starts a Gazebo twin with `ros2 launch` (arm_station's
`cameras/twin.py`, `twin_available`), and from a shell with ROS sourced
that twin would join the shell's ROS graph. Step 2 of
docs/station-lite.md s7 needs `arm_gazebo`'s scene files; they are to be
carried without its launch folder.
"""

import os
from pathlib import Path
import sys

ENV_VAR = 'STATION_LITE_PACKAGES'
_SOURCE = Path(__file__).resolve().parents[2] / 'src'
CARRIED = ('arm_bringup', 'arm_description', 'arm_hardware', 'arm_station',
           'arm_teleop', 'arm_vision')


class PackageNotFoundError(KeyError):
    """ament_index_python's error for a package that is not there."""


def packages_root() -> Path:
    """Return the folder that holds one folder a package: packaged, the package's own."""
    value = os.environ.get(ENV_VAR)
    if value:
        return Path(value)
    if getattr(sys, 'frozen', False):
        return Path(sys._MEIPASS) / 'packages'
    return _SOURCE


def get_package_share_directory(package_name: str) -> str:
    """Return the folder a package's files are read from, as a string, as ament does."""
    path = packages_root() / package_name
    if package_name not in CARRIED or not path.is_dir():
        raise PackageNotFoundError(
            f"package '{package_name}' not found, searching: ['{packages_root()}']")
    return str(path)
