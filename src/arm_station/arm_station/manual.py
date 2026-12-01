"""Opening the teachers' manual from the station (OPTIONS, 2026-12-01).

The manual is its own repo, `~/arm_manual` (arm_ws docs/manual-repo.md).
Its `scripts/install-offline.sh` builds a copy of the website into
`~/arm_manual/site/`, because the trailer has no internet, and puts a
Manual icon on the desktop that runs `xdg-open` on its `index.html`. The
station opens the same page the same way, so the two cannot differ.

Where that copy has not been built, the website opens instead, which
needs internet; the station says so. The browser is the desktop's, in a
window of its own, and is left open when the station closes: it is a
teacher's to read and to close.
"""

from pathlib import Path
import shutil
import subprocess

MANUAL_DIR = Path.home() / 'arm_manual'
WEBSITE = 'https://orbital-reach.github.io/manual/'
OPENER = 'xdg-open'

OFFLINE = 'offline'     # the copy built on this computer
ONLINE = 'online'       # the website: there was no copy here


def site_index(manual_dir=None) -> Path:
    return Path(manual_dir if manual_dir is not None else MANUAL_DIR) / 'site' / 'index.html'


def manual_address(manual_dir=None):
    """(address, OFFLINE or ONLINE): the copy here when it is built, else the website."""
    index = site_index(manual_dir)
    if index.is_file():
        return index.resolve().as_uri(), OFFLINE
    return WEBSITE, ONLINE


def open_manual(manual_dir=None, popen=subprocess.Popen, which=shutil.which):
    """Open the manual in the desktop's browser. OFFLINE, ONLINE, or None if it could not."""
    opener = which(OPENER)
    if opener is None:
        return None
    address, where = manual_address(manual_dir)
    try:
        popen([opener, address], stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              start_new_session=True)
    except OSError:
        return None
    return where
