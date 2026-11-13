"""
Where a package's files are, for Station Lite. D-069.

The station asks ament for a package's installed `share` folder
(`get_package_share_directory('arm_teleop')`) and reads its config from
there. Lite has no install: it reads the same files from a folder of
packages, `<root>/<package>/`. In this repo that is `src/`, where each
package keeps `config/`, `urdf/` and the rest under the names it installs
them by. A packaged Lite sets STATION_LITE_PACKAGES to its own copy.
"""

import os
from pathlib import Path

ENV_VAR = 'STATION_LITE_PACKAGES'
_SOURCE = Path(__file__).resolve().parents[2] / 'src'


class PackageNotFoundError(KeyError):
    """ament_index_python's error for a package that is not there."""


def packages_root() -> Path:
    """Return the folder that holds one folder a package."""
    value = os.environ.get(ENV_VAR)
    return Path(value) if value else _SOURCE


def get_package_share_directory(package_name: str) -> str:
    """Return the folder a package's files are read from, as a string, as ament does."""
    path = packages_root() / package_name
    if not path.is_dir():
        raise PackageNotFoundError(
            f"package '{package_name}' not found, searching: ['{packages_root()}']")
    return str(path)
