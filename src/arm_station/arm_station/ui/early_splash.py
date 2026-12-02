"""The loading screen before the station's windows open (switch 2, 2026-12-01).

    scripts/run_station.sh --splash     # how panel_keeper starts the station

The station's windows show their splash (ui/splash.py) from the moment they
open, but run_station.sh opens them last: after building whatever src/ has
changed (install_sync.py), the power nodes, and the control stack with its
20 s wait. Started by the control panel's switch 2, that was 20 s and more
of a bare desktop. The user, 2026-12-01: "could we at least launch like the
loading screen so there is some indication the switch actually did what it
was supposed to?"

So `--splash` starts this first, as a process of its own: the same splash,
maximized on every monitor, the way the station's windows are. It goes:

- once the station's own windows are up: the station ends it
  (`hand_over`, from the PID run_station.sh puts in ARM_STATION_SPLASH_PID);
- when the run_station.sh that started it has gone (`--parent`): a start
  that failed, or a station that closed before it handed over;
- on SIGTERM, which run_station.sh's cleanup sends first;
- STATION_GRACE_S after a process named `station` appears, whatever
  else happens: the station runs from install/, a copy on the OptiPlex,
  and a build install_sync.py could not finish leaves one from before
  `hand_over`, which would never end this.

**`--standby`** (panel_keeper's, for switch 1, control-panel.md s20): it
says STANDBY and Waiting for program start, not Loading Program..., while
no station has been started, and changes to the loading words by itself
once one has (`Starting`, from /proc): switch 2's station takes it over,
and the icon's has it ended by the keeper.

Only PyQt5, splash.py, theme.py and panel/keeper.py (the standard library
alone): it starts before install/ is sourced, from src/ by PYTHONPATH,
while a build may be under way.
"""

import argparse
import os
from pathlib import Path
import signal
import sys
import time

from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import QApplication, QVBoxLayout, QWidget

from arm_station.panel.keeper import station_here
from arm_station.ui.splash import SplashScreen
from arm_station.ui.theme import load_stylesheet

# The PID of this program, for the station to end it.
ENV_PID = 'ARM_STATION_SPLASH_PID'
# What its command line holds: a PID is ended only if it is still this.
MODULE = 'arm_station.ui.early_splash'
WINDOW_TITLE = 'Arm Station'
# Its size before the desktop maximizes it, as the station's windows.
WINDOW_SIZE = (1280, 800)
PARENT_CHECK_MS = 500
# The station's process name, its entry point's (CLAUDE.md: `ps -C
# station` finds it), and how long it may run before this ends itself.
# Its windows normally hand over within seconds; CHOSEN, not measured.
STATION_PROCESS = 'station'
STATION_GRACE_S = 15.0
# The station's side: how often it looks at its windows, how long it leaves
# them up before ending this (the maximize that follows their first expose;
# CHOSEN, not measured), and how long it waits for them at most.
HANDOVER_CHECK_MS = 100
HANDOVER_SETTLE_S = 1.0
HANDOVER_CAP_S = 10.0
# What it says (ui/splash.py): while it stands for switch 1 with no
# station started (the user, 2026-12-02: "it should not say loading
# program. it should say like standby for program start or something"),
# and once one starts, the station's own splash's words.
STANDBY_HEADLINE = 'STANDBY'
STANDBY_MESSAGE = 'Waiting for program start'
LOADING_HEADLINE = 'PLEASE WAIT'
LOADING_MESSAGE = 'Loading Program...'


def say(text: str) -> None:
    """One line of its log. One it cannot write is dropped: `look` says
    why it ends before it quits, and a print that raised there (its output
    a pipe nobody read any more) kept it up, ticking, for good; and
    `follow`'s, before the parent check, would stop that check
    (control-panel.md s20)."""
    try:
        print(f'early_splash: {text}', flush=True)
    except OSError:
        pass


class SplashWindow(QWidget):
    """One monitor's loading screen: the station's splash, on its own."""

    def __init__(self, parent=None, on_click=None, standby=False):
        super().__init__(parent)
        self.setWindowTitle(WINDOW_TITLE)
        # Over every ordinary window (_NET_WM_STATE_ABOVE). It was put
        # under them all (_NET_WM_STATE_BELOW) on 2026-12-01, so that switch
        # 2's terminal would stay on top of it, and it then came up behind
        # VS Code and every other app (the user, 2026-12-02). That terminal
        # is a Wayland window here, which no other program can raise, so it
        # is under this until a click sends this behind (`send_behind`).
        # It never takes the keyboard, so Ctrl-C still reaches the terminal
        # if the desktop focused it (control-panel.md s17).
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.on_click = on_click
        self.splash = SplashScreen()
        if standby:
            self.splash.set_headline(STANDBY_HEADLINE)
            self.splash.set_message(STANDBY_MESSAGE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splash)
        self.resize(*WINDOW_SIZE)
        self._maximize_on_expose = None

    def to_loading(self) -> None:
        """From STANDBY to the station's own loading words."""
        self.splash.set_headline(LOADING_HEADLINE)
        self.splash.set_message(LOADING_MESSAGE)

    def mousePressEvent(self, event) -> None:
        """A click anywhere on it, its labels included (they pass the
        press up): every monitor's goes behind the other windows."""
        if self.on_click is not None:
            self.on_click()
        event.accept()

    def send_behind(self) -> None:
        """Into the desktop's bottom layer, under every other window, as
        it is: still up, still maximized, ended as before. Changed on the
        window itself (QWindow.setFlags), which tells the desktop at once;
        QWidget.setWindowFlags would hide it first."""
        flags = (self.windowFlags() & ~Qt.WindowStaysOnTopHint) | Qt.WindowStaysOnBottomHint
        self.overrideWindowFlags(flags)
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlags(flags)

    def show_maximized_on(self, screen) -> None:
        """Open maximized on `screen`, as StationWindow.show_maximized_on
        does, and for its reason: Mutter left a window shown with
        showMaximized() at its normal size, and maximized one asked once
        it was on the screen (ui/shell.py, 2026-11-16)."""
        area = screen.availableGeometry()
        self.move(area.x() + max(0, (area.width() - self.width()) // 2),
                  area.y() + max(0, (area.height() - self.height()) // 2))
        self.winId()
        self._maximize_on_expose = self.windowHandle()
        self._maximize_on_expose.installEventFilter(self)
        self.show()

    def eventFilter(self, watched, event) -> bool:
        if (watched is self._maximize_on_expose
                and event.type() == QEvent.Expose and watched.isExposed()):
            watched.removeEventFilter(self)
            self._maximize_on_expose = None
            QTimer.singleShot(0, self.showMaximized)
        return super().eventFilter(watched, event)


def show_on(screens, standby=False) -> list:
    """A splash window maximized on each of `screens`, left to right. A
    click on any of them sends them all behind the other windows."""
    windows = []

    def behind():
        if all(w.windowFlags() & Qt.WindowStaysOnBottomHint for w in windows):
            return
        for window in windows:
            window.send_behind()
        say('clicked, so sent behind the other windows')
    for screen in sorted(screens, key=lambda s: (s.geometry().x(), s.geometry().y())):
        window = SplashWindow(on_click=behind, standby=standby)
        window.show_maximized_on(screen)
        windows.append(window)
    return windows


class Starting:
    """Whether a station has been started since this came up: `tick` is
    True once, the first time one is found (keeper.station_here: its
    launcher, by its arguments, or its GUI), and False ever after."""

    def __init__(self, found=station_here):
        self._found = found
        self.seen = False

    def tick(self) -> bool:
        if self.seen or not self._found():
            return False
        self.seen = True
        return True


def follow(windows, starting) -> bool:
    """STANDBY on `windows` until `starting` says a station has started,
    then the loading words, once, and said in the log."""
    if not starting.tick():
        return False
    for window in windows:
        window.to_loading()
    say(f'a station is starting, so it says {LOADING_MESSAGE}')
    return True


def parent_gone(parent: int, getppid=os.getppid) -> bool:
    """Whether the script that started this has exited: its child is then
    handed to another process, and the parent PID changes."""
    return getppid() != parent


def process_running(name: str, proc=Path('/proc')) -> bool:
    """Whether a process of that name runs, by its /proc comm, a zombie
    not counted: panel/keeper.py's script_running, which has the reasons.
    Copied when that was in panel/node.py, which needs rclpy."""
    for comm in proc.glob('[0-9]*/comm'):
        try:
            if comm.read_text().strip() != name[:15]:
                continue
            stat = (comm.parent / 'stat').read_text()
        except OSError:
            continue
        if stat.rsplit(')', 1)[-1].split()[:1] != ['Z']:
            return True
    return False


class Watch:
    """Whether this should end by itself: `tick` says why, or None."""

    def __init__(self, parent=None, getppid=os.getppid,
                 station_running=lambda: process_running(STATION_PROCESS),
                 clock=time.monotonic):
        self._parent = parent
        self._getppid = getppid
        self._station_running = station_running
        self._clock = clock
        self._station_since = None

    def tick(self):
        if self._parent is not None and parent_gone(self._parent, self._getppid):
            return 'its run_station.sh has gone'
        now = self._clock()
        if self._station_since is None:
            if self._station_running():
                self._station_since = now
        elif now - self._station_since >= STATION_GRACE_S:
            return (f'the station has run {STATION_GRACE_S:.0f} s and not ended it'
                    ' (an older station?)')
        return None


# --- the station's side ---------------------------------------------------------


def is_splash(pid: int, proc=Path('/proc')) -> bool:
    """Whether `pid` is still this program, by its command line, so a PID
    the system has since given to something else is never signalled."""
    try:
        args = (proc / str(pid) / 'cmdline').read_bytes().split(b'\0')
    except OSError:
        return False
    return MODULE.encode() in args


def end(environ, proc=Path('/proc'), kill=os.kill) -> bool:
    """End the loading screen `environ` names, if it is still there."""
    try:
        pid = int(environ.get(ENV_PID, ''))
    except ValueError:
        return False
    if pid <= 0 or not is_splash(pid, proc):
        return False
    try:
        kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def windows_up(windows) -> bool:
    """Whether every one of the station's windows is on the screen."""
    for window in windows:
        handle = window.windowHandle()
        if not window.isVisible() or handle is None or not handle.isExposed():
            return False
    return True


class Handover:
    """Ends the loading screen once the station's windows are up.

    HANDOVER_SETTLE_S after they first all are, or HANDOVER_CAP_S after
    the first look whatever they are, so it never stands over a station.
    """

    def __init__(self, windows, finish, clock=time.monotonic):
        self._windows = list(windows)
        self._finish = finish
        self._clock = clock
        self._began = None
        self._up_at = None
        self.done = False

    def tick(self) -> bool:
        """One look; True once it has ended the loading screen."""
        if self.done:
            return True
        now = self._clock()
        if self._began is None:
            self._began = now
        if self._up_at is None and windows_up(self._windows):
            self._up_at = now
        if ((self._up_at is not None and now - self._up_at >= HANDOVER_SETTLE_S)
                or now - self._began >= HANDOVER_CAP_S):
            self.done = True
            self._finish()
        return self.done


def hand_over(windows, environ=os.environ):
    """For station_app: a running QTimer that ends the loading screen once
    `windows` are up, or None where no loading screen was started."""
    if not environ.get(ENV_PID):
        return None
    handover = Handover(windows, lambda: end(environ))
    timer = QTimer()

    def tick():
        if handover.tick():
            timer.stop()
    timer.timeout.connect(tick)
    timer.start(HANDOVER_CHECK_MS)
    timer.handover = handover
    return timer


# --- the program ------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='early_splash', description=__doc__.split('\n')[0])
    parser.add_argument('--parent', type=int, default=None,
                        help='end when this process is no longer the parent')
    parser.add_argument('--standby', action='store_true',
                        help='say STANDBY until a station starts (switch 1, panel_keeper)')
    args = parser.parse_args(argv)

    # X11 wherever there is an X display, as the station does
    # (station_app.choose_platform), so the desktop treats both alike.
    if not os.environ.get('QT_QPA_PLATFORM') and os.environ.get('DISPLAY'):
        os.environ['QT_QPA_PLATFORM'] = 'xcb'
    # Ctrl-C ends it at once, run by hand as from a terminal's script.
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication([sys.argv[0]])
    app.setApplicationName('Arm Station')
    app.setStyleSheet(load_stylesheet())
    windows = show_on(QGuiApplication.screens(), standby=args.standby)
    say(f'on {len(windows)} screen(s)')
    if args.standby:
        say('standing by until a station starts')

    watch, timer = Watch(args.parent), QTimer()
    starting = Starting() if args.standby else None

    def look():
        if starting is not None:
            follow(windows, starting)
        why = watch.tick()
        if why is not None:
            say(why)
            timer.stop()
            app.quit()
    timer.timeout.connect(look)
    timer.start(PARENT_CHECK_MS)
    try:
        return app.exec_()
    finally:
        timer.stop()


if __name__ == '__main__':
    sys.exit(main())
