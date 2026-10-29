"""Starting TurboWarp Desktop for BLOCK CODE (D-050).

The editor is its own window, not the station's: TurboWarp Desktop, an
offline Scratch 3, installed from TurboWarp's apt repository
(docs/block-coding.md s6.1). The station only starts it, once, as a child
that dies with the station (children.py), on the starter project
(starter.py), which brings the arm's blocks with it: nobody loads them by
hand.
"""

from pathlib import Path
import shutil
import subprocess

from arm_station.children import die_with_parent

# Where the .deb puts it (measured 2026-10-28), then the PATH.
INSTALLED = Path('/opt/TurboWarp/turbowarp-desktop')
COMMAND = 'turbowarp-desktop'
BLOCKS_DIR = Path(__file__).resolve().parent.parent / 'resources' / 'blocks'
EXTENSION = BLOCKS_DIR / 'arm_blocks.js'


def find_turbowarp():
    """The TurboWarp Desktop program, or None where it is not installed."""
    if INSTALLED.is_file():
        return str(INSTALLED)
    return shutil.which(COMMAND)


class TurboWarpLauncher:
    """Starts TurboWarp once, and again only after it has been closed.

    `project` makes the project to open and returns its path (a seam: the
    station passes starter.write_starter). Where it cannot be written,
    TurboWarp still opens, on its own new project.
    """

    def __init__(self, program=None, popen=subprocess.Popen, project=None):
        self._program = program
        self._popen = popen
        self._project = project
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
        command = [program]
        if self._project is not None:
            try:
                command.append(str(self._project()))
            except OSError:
                pass
        self._child = self._popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, preexec_fn=die_with_parent)
        return True
