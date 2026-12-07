"""The ARM VIEW's body: the real `rviz2`, running inside the panel. D-018.

The station starts its own RViz, finds that window by a title nobody else
uses, and moves it inside a native child widget here. RViz keeps rendering
exactly as it would on its own - robot model, enclosure walls, scene objects -
and none of that had to be rebuilt.

**The station owns the process, rather than adopting one a launch file
started.** A window moved inside ours is destroyed along with ours, so an
adopted RViz outlives a station restart as a process with no window left to
find (measured 2026-09-29). Owning it means one RViz per station, found by a
title with the station's PID in it, and gone when the station goes: the child
is started with PR_SET_PDEATHSIG, so even a SIGKILLed station takes it along.

**What it shows is `station_arm.rviz`, not the developers' `view_arm.rviz`.**
The developer config carries the joint-edit drag rings, which publish
`/joint_jog` straight to `cartesian_teleop` - a second way to drive the arm,
which invariant 4 forbids in the station. `test_station_rviz.py` holds that.

**It only works on X11.** Wayland has no cross-process window adoption, so
under any other Qt platform - including the `offscreen` one every test runs
under - this says so and never starts RViz. `station_app` picks xcb whenever
there is an X display, so the exhibit gets the real thing.
"""

import os
import subprocess
import time
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import QLabel, QStackedWidget, QWidget

from arm_station.children import die_with_parent

CONFIG_PACKAGE = 'arm_description'
CONFIG_RELATIVE = Path('rviz') / 'station_arm.rviz'

RVIZ_WM_CLASS = 'rviz2'
LOG_PATH = Path(os.environ.get('TMPDIR', '/tmp')) / 'arm_station_rviz.log'

POLL_MS = 200
# RViz took 0.4-0.5 s to put a window up on the OptiPlex. Thirty is for a
# first start with cold caches, and for a machine that is busy starting Gazebo.
FIND_TIMEOUT_S = 30.0
RESPAWN_DELAY_MS = 5000
# Mutter let go of a withdrawn window in 0.01-0.03 s in every measured run.
# WSLg's Weston never puts one back on the root, so there this wait runs its
# whole second, once per RViz start (1.009 s, measured 2026-12-07).
WITHDRAW_WAIT_S = 1.0
# WSLg's Weston takes a window back the moment it is reparented out of its
# frame: into "Weston WM", a 10x10 unmapped window of its own, where nothing
# shows. It forgets the window as it does, so the next reparent stays put
# (both measured on two test windows, 2026-12-07). So while showing, every
# poll checks that RViz is still in the panel and puts it back if not. On the
# OptiPlex's Mutter it stays where it is put (D-018) and the check does
# nothing. Bounded, so a manager that kept taking it ends in a message.
MAX_READOPTS = 5

NEEDS_X11 = 'needs_x11'
IDLE = 'idle'
STARTING = 'starting'
SHOWING = 'showing'
STOPPED = 'stopped'
FAILED = 'failed'

MESSAGES = {
    NEEDS_X11: 'The arm view needs X11.\nStart the station with QT_QPA_PLATFORM=xcb.',
    IDLE: 'Waiting for the arm...',
    STARTING: 'Starting the arm view...',
    STOPPED: 'The arm view stopped.\nRestarting it...',
    FAILED: 'The arm view could not start.',
}

def config_path(share_dir=None) -> Path:
    if share_dir is None:
        from ament_index_python.packages import get_package_share_directory
        share_dir = get_package_share_directory(CONFIG_PACKAGE)
    return Path(share_dir) / CONFIG_RELATIVE


def window_title(pid: int | None = None) -> str:
    """Unique per station, so a developer's own RViz is never adopted."""
    return f'arm-station-arm-view-{os.getpid() if pid is None else pid}'


def rviz_command(config, sim_time: bool, title: str) -> list[str]:
    """`--fullscreen` is what takes the menus, toolbar and docks away.

    Nothing about it is fullscreen once the window is inside ours - the size
    is ours to set - but it is the only switch rviz2 has that hides its
    chrome, and a child should see an arm, not a Displays tree.
    """
    return ['rviz2', '-d', str(config), '--fullscreen', '-t', title,
            '--ros-args', '-p', f'use_sim_time:={"true" if sim_time else "false"}']


def spawn_rviz(command, env):
    log = open(LOG_PATH, 'ab')
    try:
        return subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT,
                                preexec_fn=die_with_parent)
    finally:
        log.close()


def _open_x11():
    from arm_station.ui.x11 import X11
    return X11()


class _Host(QWidget):
    """The native window RViz's window becomes a child of."""

    def __init__(self, on_resize, native: bool, parent=None):
        super().__init__(parent)
        self._on_resize = on_resize
        if native:
            # Its own X window, without dragging every ancestor into being
            # native too - the rest of the station stays ordinary widgets.
            self.setAttribute(Qt.WA_DontCreateNativeAncestors)
            self.setAttribute(Qt.WA_NativeWindow)

    def pixel_size(self):
        ratio = self.devicePixelRatioF()
        return round(self.width() * ratio), round(self.height() * ratio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._on_resize()


class EmbeddedRvizView(QStackedWidget):
    """A message until RViz is in, then RViz. See the module docstring."""

    state_changed = pyqtSignal(str)

    def __init__(self, config=None, supported=None, spawn=spawn_rviz,
                 open_x11=_open_x11, parent=None):
        super().__init__(parent)
        self.setObjectName('armViewBody')
        if supported is None:
            supported = QGuiApplication.platformName() == 'xcb'
        self.supported = bool(supported)
        self._config = config
        self._spawn = spawn
        self._open_x11 = open_x11
        self._x11 = None
        self._process = None
        self._window = None
        self._readopts = 0
        self._sim_time = False
        self._started_at = 0.0
        self.title = window_title()

        self.message = QLabel()
        self.message.setObjectName('panelPlaceholder')
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setWordWrap(True)
        self.host = _Host(self._fit, native=self.supported)
        self.addWidget(self.message)
        self.addWidget(self.host)

        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._tick)
        self._respawn = QTimer(self)
        self._respawn.setSingleShot(True)
        self._respawn.setInterval(RESPAWN_DELAY_MS)
        self._respawn.timeout.connect(self._launch)

        self.state = None
        self._set_state(IDLE if self.supported else NEEDS_X11)

    # --- state --------------------------------------------------------------

    def _set_state(self, state: str, detail: str = '') -> None:
        self.state = state
        text = MESSAGES.get(state, '')
        self.message.setText(f'{text}\n{detail}' if detail else text)
        self.setCurrentWidget(self.host if state == SHOWING else self.message)
        self.state_changed.emit(state)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    # --- lifecycle ----------------------------------------------------------

    def start(self, sim_time: bool = False) -> None:
        """Start RViz, once. Later calls while it is up change nothing."""
        if not self.supported or self.running or self._respawn.isActive():
            return
        self._sim_time = bool(sim_time)
        self._launch()

    def _launch(self) -> None:
        try:
            if self._x11 is None:
                self._x11 = self._open_x11()
            config = self._config if self._config is not None else config_path()
            env = dict(os.environ, QT_QPA_PLATFORM='xcb')
            self._process = self._spawn(
                rviz_command(config, self._sim_time, self.title), env)
        except Exception as error:     # a missing rviz2, libX11, or config
            self._set_state(FAILED, str(error))
            return
        self._window = None
        self._started_at = time.monotonic()
        self._set_state(STARTING)
        self._poll.start()

    def shutdown(self) -> None:
        """Stop RViz. Called when the station quits."""
        self._poll.stop()
        self._respawn.stop()
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
        if self._x11 is not None:
            self._x11.close()
            self._x11 = None

    # --- the poll -----------------------------------------------------------

    def _tick(self) -> None:
        if self._process is None:
            self._poll.stop()
            return
        if self._process.poll() is not None:
            self._on_exit()
            return
        if self.state == SHOWING:
            self._keep_adopted()
            return
        if self.state != STARTING:
            return
        window = self._x11.find(self.title, RVIZ_WM_CLASS)
        if window is not None:
            self._adopt(window)
        elif time.monotonic() - self._started_at > FIND_TIMEOUT_S:
            # Up but windowless: kill it and let the exit path retry.
            self._process.kill()

    def _on_exit(self) -> None:
        self._poll.stop()
        self._process = None
        self._window = None
        self._set_state(STOPPED)
        self._respawn.start()

    def _adopt(self, window) -> None:
        self._x11.withdraw(window)
        deadline = time.monotonic() + WITHDRAW_WAIT_S
        while self._x11.parent(window) != self._x11.root and time.monotonic() < deadline:
            time.sleep(0.01)
        # Shown first: the host's X window has to exist, and be the size the
        # layout gave it, before anything is put inside it.
        self._window = window
        self._readopts = 0
        self._set_state(SHOWING)
        width, height = self.host.pixel_size()
        self._x11.adopt(window, int(self.host.winId()), width, height)

    def _keep_adopted(self) -> None:
        """Put RViz back in the panel if the window manager took it. See MAX_READOPTS."""
        host = int(self.host.winId())
        parent = self._x11.parent(self._window)
        # None: the window is gone, and the exit path is about to say so.
        if parent is None or parent == host:
            return
        if self._readopts >= MAX_READOPTS:
            self._set_state(FAILED, 'The window manager keeps taking it back.')
            return
        self._readopts += 1
        self._x11.adopt(self._window, host, *self.host.pixel_size())

    def _fit(self) -> None:
        if self._window is not None and self._x11 is not None:
            self._x11.resize(self._window, *self.host.pixel_size())
