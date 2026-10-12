"""A Matter smart plug, switched with the chip-tool snap.

The station has two: node 1 powers the camera Pi (camera_pi_power), node 2 the
myCobot (arm_power). Pairing, the plugs' facts and every trap below are in
docs/remote-power.md section 15.

**chip-tool's output must come back through a pipe, never a file.** The snap
is denied any file it inherits (AppArmor `file_inherit`), and then prints
nothing and still exits 0. That is also why nothing here trusts its exit code:
a read counts only with its `Data = true,` / `Data = false,` line, and a switch
only with the plug's `status = 0x00 (SUCCESS)`. A log that says neither is
treated as no answer, which fails closed: the sequences shut nothing down
without a plug they can read.

**One chip-tool at a time, on this host.** Every run takes CHIP_TOOL_LOCK,
and scripts/pi_wake.sh takes the same file with flock(1). chip-tool keeps
the fabric's keys and counters in state files every run shares
(~/snap/chip-tool/common), and whether two runs at once can share them has
never been tried - while the icon starts both power nodes in the same second
(D-026). The lock costs a waiting run one plug call, about 2.3 s.
"""

import fcntl
from pathlib import Path
import re
import subprocess

# By full path: /snap/bin is not on the PATH the desktop icon's `env -i`
# launch gives the station's nodes.
CHIP_TOOL = '/snap/bin/chip-tool'

# The plug answers in about 2.3 s. Allow for a slow Wi-Fi reconnect, and no
# more: a hung chip-tool must not hold a sequence forever.
CHIP_TOOL_TIMEOUT_S = 45.0

# A fixed path, not TMPDIR: the icon's processes and a terminal running
# pi_wake.sh need not agree on TMPDIR, and then they would not exclude each
# other. Taken in this process; chip-tool never inherits it (subprocess
# closes it, and pi_wake.sh uses flock -o), because the snap is denied any
# file it inherits.
CHIP_TOOL_LOCK = Path.home() / '.cache' / 'arm_station' / 'chip-tool.lock'

# chip-tool colours its log even into a pipe.
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_ON_OFF = re.compile(r'Data = (true|false),')
_SUCCESS = 'status = 0x00 (SUCCESS)'


def read_on_off(output):
    """True or False from `chip-tool onoff read on-off`'s log, None if absent."""
    found = _ON_OFF.findall(_ANSI.sub('', output))
    if len(found) != 1:
        return None
    return found[0] == 'true'


def command_succeeded(output):
    """Whether `chip-tool onoff on|off`'s log carries the plug's SUCCESS."""
    return _SUCCESS in _ANSI.sub('', output)


class MatterPlug:
    """One paired plug: read it, switch it, and log what happened."""

    def __init__(self, node, endpoint, log, name='the plug'):
        self.node = str(node)
        self.endpoint = str(endpoint)
        self.name = name
        self._log = log

    def _chip_tool(self, *args):
        """chip-tool's log, through a pipe, or '' if it could not be run."""
        try:
            CHIP_TOOL_LOCK.parent.mkdir(parents=True, exist_ok=True)
            with open(CHIP_TOOL_LOCK, 'a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                result = subprocess.run([CHIP_TOOL, *args], capture_output=True,
                                        stdin=subprocess.DEVNULL, text=True,
                                        timeout=CHIP_TOOL_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            self._log.warn(f'chip-tool {" ".join(args)}: {error}')
            return ''
        return result.stdout + result.stderr

    def is_on(self):
        """The plug's state: True, False, or None when it cannot be read."""
        state = read_on_off(self._chip_tool('onoff', 'read', 'on-off',
                                            self.node, self.endpoint))
        if state is None:
            self._log.error(f'{self.name} (Matter node {self.node}) did not answer')
        else:
            self._log.info(f'{self.name} reads {"ON" if state else "OFF"}')
        return state

    def switch(self, on) -> bool:
        """Switch it; True only once the plug reported SUCCESS."""
        word = 'on' if on else 'off'
        done = command_succeeded(self._chip_tool('onoff', word, self.node,
                                                 self.endpoint))
        if done:
            self._log.info(f'{self.name} switched {word}')
        else:
            self._log.error(f'{self.name} did not confirm switching {word}')
        return done
