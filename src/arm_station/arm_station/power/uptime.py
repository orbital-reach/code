"""How long a computer has been up, read over SSH from its /proc/uptime.

sequence.read_plug compares it with its plug's own uptime: a computer that
started a few seconds after its plug last powered up came up on that plug
(D-082, docs/remote-power.md section 15). Reading it changes nothing
on the computer.
"""

import subprocess

UPTIME_COMMAND = 'cat /proc/uptime'


def parse(text):
    """Seconds from /proc/uptime's text (its first number), or None."""
    try:
        return float(text.split()[0])
    except (IndexError, ValueError):
        return None


def over_ssh(ssh_target, log, timeout=15):
    """`ssh_target`'s uptime in seconds, or None if it could not be read."""
    try:
        result = subprocess.run(
            ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
             ssh_target, UPTIME_COMMAND],
            capture_output=True, stdin=subprocess.DEVNULL, text=True,
            timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        log.warn(f'ssh {ssh_target}: no uptime: {error}')
        return None
    up = parse(result.stdout) if result.returncode == 0 else None
    if up is None:
        log.warn(f'ssh {ssh_target}: no uptime (exit {result.returncode}: '
                 f'{result.stderr.strip()})')
    else:
        log.info(f'{ssh_target} has been up {up:.0f} s')
    return up
