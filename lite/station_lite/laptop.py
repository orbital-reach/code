"""
Station Lite on a laptop: the station's window fitted to one screen, and only what it can use.

The station's window is made for the trailer: two monitors, a camera Pi,
the real arm, a control panel, plugs. Step 3 of docs/station-lite.md s7
fits the same window to a school laptop (assumed 1366x768, s5) and leaves
out, rather than greys, every control that needs the trailer (s4: "a
control that can never work on a laptop is not shown"). The station's code
is not changed for it: this is applied to the window the station builds.

- **One window, maximized.** The station's own `single_window` layout
  (arm_station's config.py), written to Lite's own station.toml when there
  is none, so a teacher's choice there stands.
- **As many camera views at once as the screen takes.** The station's own
  CAMERAS AT ONCE choices (6 in three columns, its default, or 4 or 2 in
  two), and the most of them with which the window, PATH open, still fits
  the screen's width. Measured 2026-11-22, the window's least width with
  6 is 1,476 px, with 4 1,268 and with 2 1,524: a 1366-wide laptop gets 4,
  the other two of the six in the strip under them, to swap in. Lite works
  it out as it opens; nobody sets it (docs/station-lite.md s1). It is
  worked out when the SIMULATION side first shows, which is when the
  station turns to it, once the stack is ready: before then the side shown
  has no tiles, and every choice measured the same (1,232 px, 2026-11-22).
- **Only the cameras Lite draws.** The GUI is built from the camera list
  `open_cameras()` gives it; Lite gives it the twin's six SIMULATION views
  alone, so no tile is made for a real camera, the lidar, the radar or the
  sound finder (nodes Lite does not run), and the cameras window has one
  side.
- **Hidden, and kept hidden**: a filter on the whole application hides any
  widget by these object names whenever it is shown, so one the station
  makes or shows later goes too (BLOCK CODE's button is made after the
  window first shows: seen 2026-11-22, when hiding it once at the start
  left it there):

      cameraRestart   RESTART CAMERAS: restarts the camera Pi
      cameraGroup     the CAMERAS / SIMULATION switch: one side in Lite
      shutdownButton  SHUT DOWN: the trailer's plugs; Lite ends with its window
      blockCode       BLOCK CODE: TurboWarp, a second program, not in Lite yet (s3)
      the CONTROLS panel's Flashlight: the twin's flashlight is not drawn
      the CONTROLS panel itself: Lite is flown from the keyboard (the user,
                      2026-11-22), keyboard.py driving the hidden panel

  and the Startup switches page (D-072) is taken out of the CONTROLS mode
  list: they are the trailer's control panel's.

lite/tests/test_laptop.py holds every name above to a widget the station
really builds, so a renamed control fails a test rather than showing up.
"""

import os
from pathlib import Path

from PyQt5.QtCore import QEvent, QObject
from PyQt5.QtWidgets import QWidget

HIDDEN_NAMES = ('cameraRestart', 'cameraGroup', 'shutdownButton', 'blockCode')
LAYOUT = 'single_window'


def write_station_config(config_home) -> Path:
    """Lite's station.toml: one window, unless one has been written already."""
    path = Path(config_home) / 'arm_station' / 'station.toml'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(f'layout = "{LAYOUT}"\n', encoding='utf-8')
        os.replace(tmp, path)
    return path


def lite_cameras(cameras, drawn_ids) -> tuple:
    """The cameras of the station's list that Lite draws: the twin's views."""
    return tuple(c for c in cameras if c.id in set(drawn_ids))


class _KeepHidden(QObject):
    """Hides, whenever it is shown, any widget named in HIDDEN_NAMES, and those it is given."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.widgets = []

    def eventFilter(self, watched, event):  # noqa: N802 - Qt's name
        if event.type() == QEvent.Show and isinstance(watched, QWidget) and (
                watched.objectName() in HIDDEN_NAMES
                or any(watched is w for w in self.widgets)):
            watched.hide()
        return False


def hidden_widgets(shell) -> list:
    """Every widget of the station's windows this hides, found by name and by place."""
    found = []
    for window in shell.windows:
        found += [w for w in window.findChildren(QWidget) if w.objectName() in HIDDEN_NAMES]
    flashlight = getattr(shell.ops_view.control_panel, 'flashlight', None)
    if flashlight is not None:
        found.append(flashlight)
    return found


def drop_startup_page(panel) -> None:
    """Take the Startup switches entry out of the mode list, now and at every refill."""
    from arm_station.ui.control_panel import STARTUP_PAGE
    fill = panel._fill_mode_box

    def fill_without():
        fill()
        box = panel.mode_box
        index = box.findData(STARTUP_PAGE)
        if index >= 0:
            box.blockSignals(True)
            box.removeItem(index)
            last = box.count() - 1
            if last >= 0 and not box.itemText(last) and box.itemData(last) is None:
                box.removeItem(last)        # the separator the station put above it
            box.blockSignals(False)
    panel._fill_mode_box = fill_without
    fill_without()


def settle():
    from PyQt5.QtWidgets import QApplication
    # Twice: one pass reads the old layout (CLAUDE.md's trap table).
    QApplication.processEvents()
    QApplication.processEvents()


def choose_grid(shell, available_width: int) -> tuple:
    """Show the most camera views with which the window fits; (slots, {slots: least width}).

    Measured with PATH open, the widest the window gets, and put back as it was.
    """
    from arm_station.ui.camera_view import GRID_CHOICES
    panel, window, view = shell.cameras_view.panel, shell.windows[0], shell.cameras_view
    path_was = view.path_tab.isChecked()
    view.show_path(True)
    widths, chosen = {}, None
    for slots in sorted(GRID_CHOICES, reverse=True):
        panel.set_grid_slots(slots)
        settle()
        widths[slots] = window.minimumSizeHint().width()
        if widths[slots] <= available_width:
            chosen = slots
            break
    if chosen is None:
        chosen = min(widths, key=widths.get)
        panel.set_grid_slots(chosen)
    view.show_path(path_was)
    return chosen, widths


def available_width(window) -> int:
    from PyQt5.QtGui import QGuiApplication
    screen = window.screen() or QGuiApplication.primaryScreen()
    frame = window.frameGeometry().width() - window.geometry().width()
    return screen.availableGeometry().width() - frame


def fit(shell, screen_width=None) -> list:
    """Hide what a laptop cannot use and fill the screen; returns what it hid now."""
    from PyQt5.QtWidgets import QApplication
    keeper = _KeepHidden(shell.windows[0])
    shell._lite_keep_hidden = keeper        # kept alive with the shell
    QApplication.instance().installEventFilter(keeper)
    QApplication.instance().aboutToQuit.connect(
        lambda: QApplication.instance().removeEventFilter(keeper))
    hidden = hidden_widgets(shell)
    keeper.widgets = [w for w in hidden if w.objectName() not in HIDDEN_NAMES]
    for widget in hidden:
        widget.hide()
    drop_startup_page(shell.ops_view.control_panel)
    # The arm from the keys, not the screen (keyboard.py). The panel is
    # hidden and kept so, and goes on sending what the keys drive.
    from arm_station.control.contract import JoyContract
    from station_lite.keyboard import KeyboardInput
    panel = shell.ops_view.control_panel
    panel.hide()
    keeper.widgets.append(panel)
    window = shell.windows[0]
    shell.lite_keyboard = KeyboardInput(panel, JoyContract.load(), window, parent=window)
    window.setWindowTitle(f'{window.windowTitle()}  -  F1: the keys')
    from arm_station.cameras.registry import GROUP_SIMULATION
    from PyQt5.QtCore import QTimer
    shell.lite_grid = None

    def choose():
        width = (screen_width if screen_width is not None
                 else available_width(shell.windows[0]))
        shell.lite_grid = choose_grid(shell, width)

    def group_shown(group):
        if group == GROUP_SIMULATION and shell.lite_grid is None:
            QTimer.singleShot(0, choose)
    shell.cameras_view.panel.group_changed.connect(group_shown)
    for window in shell.windows:
        window.showMaximized()
    return hidden
