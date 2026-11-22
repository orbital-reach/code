"""PLAY LUNAR LANDER, from the station's side: one game window, gone with us.

The game runs as its own process (D-034), started here, for three reasons:

- **It cannot slow the station.** The game redraws 60 times a second; the
  station's /joy goes out from a Qt timer on its main thread, and the arm
  treats input older than 0.2 s as let go. A game in the same event loop
  would be one more thing between that timer and the arm.
- **It cannot take the station down.** A game that crashes takes only its
  own window with it.
- **Closing its window is all it takes to stop playing**, which is how the
  operator asked for it to work.

The child is started with PR_SET_PDEATHSIG (`children.py`), as RViz is, so
it goes when the station goes, even by SIGKILL. The station also closes it
when the finished page is left, so a game left open never covers the next
group's mission. A second press while it is open asks it to come to the
front (SIGUSR1) rather than opening another.

**The child runs the code this process is running.** It is started as
`python3 -P -m arm_station.lander` with this package's own folder first on
PYTHONPATH, so a station run from `src/` plays the `src/` game and the
installed station the installed one. `arm_station` installs as a copy, and
that mix-up has cost this repo sessions before (CLAUDE.md).
"""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from arm_station.children import die_with_parent

MODULE = 'arm_station.lander'
LOG_PATH = Path(os.environ.get('TMPDIR', '/tmp')) / 'arm_station_lander.log'

# A press this soon after a start is the same child asking twice, so it is
# ignored rather than sent on: until the game has put its handler in place,
# SIGUSR1's default action would end it.
RAISE_AFTER_S = 3.0

STARTED = 'started'
RAISED = 'raised'
STARTING = 'starting'
FAILED = 'failed'


def package_parent() -> str:
    """The folder that holds the `arm_station` package this process imported."""
    return str(Path(__file__).resolve().parent.parent.parent)


def lander_command() -> list:
    # -P: no script folder or working directory on sys.path, so where the
    # station was started from cannot change which game runs.
    return [sys.executable, '-P', '-m', MODULE]


def lander_env(environ=None) -> dict:
    env = dict(os.environ if environ is None else environ)
    rest = env.get('PYTHONPATH')
    env['PYTHONPATH'] = package_parent() + (os.pathsep + rest if rest else '')
    return env


def spawn_lander(command, env):
    log = open(LOG_PATH, 'ab')
    try:
        # stdin is the control panel's way in (D-079): panel_line() lines.
        process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE,
                                   stdout=log, stderr=subprocess.STDOUT,
                                   preexec_fn=die_with_parent)
    finally:
        log.close()
    # Never wait on a game that is not reading: a line it misses is replaced
    # by the next, 50 a second.
    os.set_blocking(process.stdin.fileno(), False)
    return process


def panel_line(lean: int, rocket: bool, press: bool, back: bool) -> str:
    """One line of the control panel for the game (D-079): lean -1, 0 or 1;
    the rocket held; press (START, or skip) and back (CLOSE GAME) pressed
    this line. `app.PanelInput` reads it."""
    return (f'PANEL lean={int(lean)} rocket={int(bool(rocket))} '
            f'press={int(bool(press))} back={int(bool(back))}\n')


class LanderLauncher:
    """Opens the game, brings it forward, and closes it. No Qt."""

    def __init__(self, spawn=spawn_lander, clock=time.monotonic):
        self._spawn = spawn
        self._clock = clock
        self._process = None
        self._started_at = 0.0

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def open(self) -> str:
        """Start the game, or bring the open one to the front."""
        if self.running:
            if self._clock() - self._started_at < RAISE_AFTER_S:
                return STARTING
            try:
                self._process.send_signal(signal.SIGUSR1)
            except OSError:
                pass
            return RAISED
        try:
            self._process = self._spawn(lander_command(), lander_env())
        except OSError as error:
            print(f'station: Exploration Descent would not start ({error})', file=sys.stderr)
            self._process = None
            return FAILED
        self._started_at = self._clock()
        return STARTED

    def send_panel(self, lean: int, rocket: bool, press: bool = False,
                   back: bool = False) -> bool:
        """The control panel's sticks and buttons, to the open game (D-079).
        False if there is none, or it is not reading."""
        if not self.running:
            return False
        stdin = getattr(self._process, 'stdin', None)
        if stdin is None:
            return False
        try:
            os.write(stdin.fileno(), panel_line(lean, rocket, press, back).encode('ascii'))
        except (BlockingIOError, BrokenPipeError, OSError, ValueError):
            return False
        return True

    def close(self) -> None:
        """Close the game, if it is open. It saves a game in progress first.

        Not waited for: the game takes a moment to save, and the station's
        window must not stop while it does. Python reaps the child later.
        """
        if self.running:
            try:
                self._process.terminate()
            except OSError:
                pass
        self._process = None
