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
import time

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

# A read that gets no answer is tried this many times before it counts as
# none. On 2026-10-12 the arm's plug missed two reads four minutes apart,
# about 21 s each, and answered the next in 2.3 s - and one miss had
# cancelled SHUT DOWN, while a switch was already tried three times by the
# sequences. A read changes nothing, so trying it again is free of risk.
#
# And with WAITS between tries (2026-10-13): the camera Pi's plug refused
# every read of a SHUT DOWN with
#   CHIP Error 0x000000DB: The Resource is busy and cannot process the request
# - its secure-session handshake still held by a first attempt that had hung
# 21.7 s. Retries 0.4 s apart all hit that; a second SHUT DOWN 31 s later did
# too; a read by hand ~110 s after answered in 2.3 s. So the plug stays busy
# for >= 32 s and <= ~113 s, and the tries now spread over ~70 s.
READ_WAITS_S = (10.0, 20.0, 40.0)
READ_TRIES = len(READ_WAITS_S) + 1

# How much of chip-tool's log a failure keeps: its last lines, where it says
# why. Those two misses logged only "did not answer", so why is not known.
TAIL_LINES = 6

# chip-tool colours its log even into a pipe.
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_ON_OFF = re.compile(r'Data = (true|false),')
_UNSIGNED = re.compile(r'Data = (\d+) \(unsigned\)')
_SUCCESS = 'status = 0x00 (SUCCESS)'


def read_on_off(output):
    """True or False from `chip-tool onoff read on-off`'s log, None if absent."""
    found = _ON_OFF.findall(_ANSI.sub('', output))
    if len(found) != 1:
        return None
    return found[0] == 'true'


def read_unsigned(output):
    """The number from `chip-tool ... read` of an unsigned attribute, or None."""
    found = _UNSIGNED.findall(_ANSI.sub('', output))
    if len(found) != 1:
        return None
    return int(found[0])


def tail(output, lines=TAIL_LINES):
    """chip-tool's last non-empty lines, uncoloured, as one log line."""
    kept = [line.strip() for line in _ANSI.sub('', output).splitlines()
            if line.strip()]
    return ' | '.join(kept[-lines:]) or '(no output)'


def command_succeeded(output):
    """Whether `chip-tool onoff on|off`'s log carries the plug's SUCCESS."""
    return _SUCCESS in _ANSI.sub('', output)


def _wait(seconds):
    """Sleep between read tries; a test replaces this."""
    time.sleep(seconds)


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

    def is_on(self, tries=READ_TRIES):
        """The plug's state: True, False, or None when it cannot be read.

        Tried `tries` times (READ_TRIES at most), READ_WAITS_S apart; each
        miss is logged with chip-tool's last lines (its reason is the last of
        them), and only the last miss is an error. POWER SWITCHES reads its
        display with one try, so a busy plug costs it one run, not a minute
        (D-055); every sequence reads with all of them.
        """
        tries = max(1, min(int(tries), READ_TRIES))
        for attempt in range(1, tries + 1):
            if attempt > 1:
                _wait(READ_WAITS_S[attempt - 2])
            output = self._chip_tool('onoff', 'read', 'on-off',
                                     self.node, self.endpoint)
            state = read_on_off(output)
            if state is not None:
                self._log.info(f'{self.name} reads {"ON" if state else "OFF"}')
                return state
            self._log.warn(f'{self.name} (Matter node {self.node}): no answer to '
                           f'read {attempt} of {tries}: {tail(output)}')
        self._log.error(f'{self.name} (Matter node {self.node}) did not answer')
        return None

    def up_s(self):
        """Seconds since the plug itself last started, or None if unread.

        General Diagnostics' UpTime, on endpoint 0: a power cut restarts the
        plug, and this says when. One try: it is only ever extra evidence
        (sequence.read_plug), and without it nothing is switched.
        """
        output = self._chip_tool('generaldiagnostics', 'read', 'up-time',
                                 self.node, '0')
        up = read_unsigned(output)
        if up is None:
            self._log.warn(f'{self.name} (Matter node {self.node}): no uptime: '
                           f'{tail(output)}')
        else:
            self._log.info(f'{self.name} has been up {up} s')
        return up

    def switch(self, on) -> bool:
        """Switch it; True only once the plug reported SUCCESS."""
        word = 'on' if on else 'off'
        output = self._chip_tool('onoff', word, self.node, self.endpoint)
        done = command_succeeded(output)
        if done:
            self._log.info(f'{self.name} switched {word}')
        else:
            self._log.error(f'{self.name} did not confirm switching {word}: '
                            f'{tail(output)}')
        return done
