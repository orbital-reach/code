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
- **No camera views: the ARM VIEW is the one view of the arm** (the user,
  2026-11-28: "i dont want the 6 camera views "window" anymore. the only
  view i want of the arm is the 3d view"). The GUI is built with no
  cameras at all (`lite_cameras`), so no tile is made and nothing asks the
  twin for a picture, and the cameras' panel is hidden. What is left of the
  cameras' side is PATH, assisted mode's steps (D-053), kept as narrow as
  its tab, and as its list when open (`narrow_cameras_side`). The mission's
  scene is drawn in the ARM VIEW instead (arm_view.py).
- **The station's CONTROLS panel, open, with its keys on it** (key_caps.py;
  the user, 2026-11-28: "a control layout similar to manual mode in normal
  gui but labeled with keyboard buttons"). It was hidden from 2026-11-22
  (keyboard.py's docstring has why); the keys drive it as they did then.
  It is given the height its controls need, so they do not scroll
  (`room_for_controls`): at 1366 x 728 they needed 8 px more than the
  station's split gave (2026-11-28). Taken from the ARM VIEW, never below
  MIN_ARM_VIEW, and no more once the operator drags the line between them.
- **One list of missions, and none made or changed in Lite** (the user,
  2026-11-28: "there should no longer be a custom missions tab", then
  "remove make a new mission and change this mission from options and get
  rid of the simulations tab which is rduant"): the Custom and Simulation
  tabs are taken off, and with All missions alone the tab row is hidden;
  Options loses "Make a new mission..." and "Change this mission...", the
  only ways into the mission editor (`fit_mission_list`).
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
MIN_ARM_VIEW = 200          # px the ARM VIEW keeps when the controls are given room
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


def lite_cameras(_cameras) -> tuple:
    """The cameras the GUI is built with in Lite: none (the ARM VIEW is its one view)."""
    return ()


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


class _Room(QObject):
    """Grows the CONTROLS panel's row until its controls need no scroll bar (room_for_controls)."""

    def __init__(self, ops_view):
        super().__init__(ops_view)
        self.ops_view = ops_view
        self.dragged = False
        ops_view.rows.splitterMoved.connect(self._dragged)
        scroll = ops_view.control_panel.scroll
        self.watched = (scroll.viewport(), scroll.widget())
        for widget in self.watched:
            widget.installEventFilter(self)
        # Off as the app quits, as keyboard.py's filter is: a resize then
        # must not reach a panel Qt is destroying (docs/station-lite.md s9,
        # "A crash at exit").
        from PyQt5.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(self.quit)

    def quit(self):
        self.dragged = True
        for widget in self.watched:
            widget.removeEventFilter(self)

    def _dragged(self, *_args):
        self.dragged = True

    def eventFilter(self, watched, event):  # noqa: N802 - Qt's name
        if event.type() in (QEvent.Resize, QEvent.LayoutRequest) and not self.dragged:
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(0, self.make_room)
        return False

    def make_room(self):
        rows, panel = self.ops_view.rows, self.ops_view.control_panel
        if self.dragged or panel.collapsed or not panel.scroll.isVisible():
            return
        need = (panel.scroll.widget().minimumSizeHint().height()
                - panel.scroll.viewport().height())
        sizes = rows.sizes()
        here, above = rows.indexOf(panel), rows.indexOf(self.ops_view.split)
        give = min(need, sizes[above] - MIN_ARM_VIEW)
        if give > 0:
            sizes[here] += give
            sizes[above] -= give
            rows.setSizes(sizes)


def room_for_controls(ops_view) -> None:
    """Give the CONTROLS panel the height its controls need, from the ARM VIEW's."""
    ops_view._lite_room = _Room(ops_view)


def fit_mission_list(select_view) -> None:
    """All missions only, no tab row, and no way into the mission editor (above)."""
    from arm_station.missions import search
    bar = select_view.tab_bar
    select_view.set_group(search.GROUP_ALL)
    for index in reversed(range(bar.count())):
        if bar.tabData(index) != search.GROUP_ALL:
            bar.removeTab(index)
    bar.hide()
    for action in (select_view.new_action, select_view.edit_action):
        select_view.options_menu.removeAction(action)


def narrow_cameras_side(view) -> None:
    """The cameras' side, its panel hidden, as wide as PATH: its tab, and its list when open."""
    view.panel.hide()

    def fit_width(_open=None):
        # Each has a fixed width (ui/views.py); a sizeHint is not it.
        view.setFixedWidth(view.path_tab.minimumWidth()
                           + (view.waypoints.minimumWidth() if view.path_tab.isChecked() else 0))
    view.path_tab.toggled.connect(fit_width)
    fit_width()


def fit(shell) -> list:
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
    # The arm from the keys (keyboard.py), which move the panel's own
    # controls; each wears its keys (key_caps.py), and the panel starts open.
    from arm_station.control.contract import JoyContract
    from station_lite import key_caps
    from station_lite.keyboard import KeyboardInput
    panel = shell.ops_view.control_panel
    window = shell.windows[0]
    shell.lite_keyboard = KeyboardInput(panel, JoyContract.load(), window, parent=window)
    key_caps.keep_dressed(panel, shell.lite_keyboard.contract)
    panel.set_collapsed(False)
    room_for_controls(shell.ops_view)
    window.setWindowTitle(f'{window.windowTitle()}  -  F1: the keys')
    keeper.widgets.append(shell.cameras_view.panel)
    narrow_cameras_side(shell.cameras_view)
    fit_mission_list(shell.ops_view.mission_panel.select_view)
    for window in shell.windows:
        window.showMaximized()
    return hidden
