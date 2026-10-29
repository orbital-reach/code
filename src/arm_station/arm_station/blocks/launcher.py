"""Starting TurboWarp Desktop for BLOCK CODE (D-050).

The editor is its own window, not the station's: TurboWarp Desktop, an
offline Scratch 3, installed from TurboWarp's apt repository
(docs/block-coding.md s6.1). The station only starts it, once, as a child
that dies with the station (children.py), and copies the arm's blocks
where a person loading them can find them. Loading them is still a
person's job: Custom Extension, from that file, without the sandbox.
"""

import os
from pathlib import Path
import shutil
import subprocess

from arm_station.children import die_with_parent

# Where the .deb puts it (measured 2026-10-28), then the PATH.
INSTALLED = Path('/opt/TurboWarp/turbowarp-desktop')
COMMAND = 'turbowarp-desktop'
BLOCKS_DIR = Path(__file__).resolve().parent.parent / 'resources' / 'blocks'
EXTENSION = BLOCKS_DIR / 'arm_blocks.js'
# Where a person loading the blocks in TurboWarp can find them. The installed
# copy is deep under install/, which nobody can be asked to click down to.
HANDY_FOLDER = 'Robot arm'


def documents_dir() -> Path:
    """$XDG_DOCUMENTS_DIR's usual answer, ~/Documents, or home without one."""
    documents = Path.home() / 'Documents'
    return documents if documents.is_dir() else Path.home()


def place_extension(folder=None) -> Path:
    """Copy the blocks where TurboWarp's file dialog finds them. The copy's path.

    Copied every time, so a rebuilt station's blocks replace an old copy.
    Never under install/ (contracts: nothing the station writes goes there).
    """
    folder = Path(folder) if folder is not None else documents_dir() / HANDY_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / EXTENSION.name
    shutil.copyfile(EXTENSION, target)
    os.chmod(target, 0o644)
    return target


def find_turbowarp():
    """The TurboWarp Desktop program, or None where it is not installed."""
    if INSTALLED.is_file():
        return str(INSTALLED)
    return shutil.which(COMMAND)


class TurboWarpLauncher:
    """Starts TurboWarp once, and again only after it has been closed."""

    def __init__(self, program=None, popen=subprocess.Popen):
        self._program = program
        self._popen = popen
        self._child = None

    @property
    def program(self):
        return self._program if self._program is not None else find_turbowarp()

    def running(self) -> bool:
        return self._child is not None and self._child.poll() is None

    def start(self) -> bool:
        """Start it unless it is up. False where it is not installed."""
        if self.running():
            return True
        program = self.program
        if program is None:
            return False
        self._child = self._popen(
            [program], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, preexec_fn=die_with_parent)
        return True
