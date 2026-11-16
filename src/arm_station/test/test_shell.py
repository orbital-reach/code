"""The shell builds the same views into one window or two.

The point of these assertions is that single-monitor is a configuration, not a
second implementation: both layouts must reach the same view objects, and the
splash must be able to come back when the stack dies, not only drop once.
"""

from arm_station.ui.shell import screens_for, ShellController
from PyQt5.QtCore import QRect


def test_two_window_layout_makes_two_windows(qapp):
    shell = ShellController(layout='two_window')
    assert len(shell.windows) == 2


def test_single_window_layout_makes_one_window(qapp):
    shell = ShellController(layout='single_window')
    assert len(shell.windows) == 1


def test_both_layouts_expose_the_same_views(qapp):
    two = ShellController(layout='two_window')
    one = ShellController(layout='single_window')
    for shell in (two, one):
        assert shell.cameras_view is not None
        assert shell.ops_view is not None


def test_windows_start_on_the_splash(qapp):
    shell = ShellController(layout='two_window')
    assert all(window.showing_splash for window in shell.windows)


def test_ready_swaps_every_window_to_content(qapp):
    shell = ShellController(layout='two_window')
    shell.set_ready(True)
    assert not any(window.showing_splash for window in shell.windows)


def test_splash_returns_when_the_stack_goes_away(qapp):
    shell = ShellController(layout='single_window')
    shell.set_ready(True)
    shell.set_ready(False)
    assert all(window.showing_splash for window in shell.windows)


def test_arm_view_side_orders_the_ops_panels(qapp):
    # Hold both controllers: dropping one lets Python collect it, and Qt then
    # deletes the widgets underneath the assertions.
    left_shell = ShellController(arm_view_side='left')
    right_shell = ShellController(arm_view_side='right')

    assert left_shell.ops_view.split.widget(0) is left_shell.ops_view.arm_panel
    assert right_shell.ops_view.split.widget(0) is right_shell.ops_view.mission_panel


class FakeScreen:
    """
    A QScreen as show_all reads one.

    Where it is, and its free area: here less a 32 px top bar, as GNOME's.
    """

    def __init__(self, x, y, width=1920, height=1080):
        self._rect = QRect(x, y, width, height)

    def geometry(self):
        return QRect(self._rect)

    def availableGeometry(self):
        return QRect(self._rect.adjusted(0, 32, 0, 0))


# Listed right first, as Qt may list them (the primary first, wherever it
# stands), so only sorting by place puts the cameras on the left.
RIGHT = FakeScreen(1920, 0)
LEFT = FakeScreen(0, 0)


def test_two_monitors_give_the_cameras_the_left_one():
    assert screens_for(['cameras', 'ops'], [RIGHT, LEFT]) == [LEFT, RIGHT]


def test_monitors_stacked_go_top_first():
    top, bottom = FakeScreen(0, 0), FakeScreen(0, 1080)
    assert screens_for(['cameras', 'ops'], [bottom, top]) == [top, bottom]


def test_one_monitor_places_nothing():
    assert screens_for(['cameras', 'ops'], [LEFT]) is None


def test_one_window_places_nothing():
    assert screens_for(['both'], [RIGHT, LEFT]) is None


def test_a_third_monitor_is_left_alone():
    third = FakeScreen(3840, 0)
    assert screens_for(['cameras', 'ops'], [third, RIGHT, LEFT]) == [LEFT, RIGHT]


def _on(window, screen):
    return screen.geometry().contains(window.normalGeometry().center())


def _settle(qapp, shell):
    """Run events until every window is maximized, or 50 passes (2 offscreen)."""
    for _ in range(50):
        if all(window.isMaximized() for window in shell.windows):
            return
        qapp.processEvents()


def test_show_all_maximizes_each_window_on_its_own_monitor(qapp):
    shell = ShellController(layout='two_window')
    shell.show_all([RIGHT, LEFT])
    _settle(qapp, shell)
    cameras, ops = shell.windows
    assert cameras is shell.cameras_view.window()
    assert ops is shell.ops_view.window()
    assert cameras.isMaximized() and ops.isMaximized()
    assert _on(cameras, LEFT) and not _on(cameras, RIGHT)
    assert _on(ops, RIGHT) and not _on(ops, LEFT)
    for window in shell.windows:
        window.close()


def test_the_maximize_waits_until_the_window_is_on_screen(qapp):
    # Mutter left a window maximized before it was mapped at its normal
    # size (2026-11-16, station-gui-testing.md s4): it is asked on expose.
    shell = ShellController(layout='two_window')
    shell.show_all([RIGHT, LEFT])
    assert all(window.isVisible() for window in shell.windows)
    assert not any(window.isMaximized() for window in shell.windows)
    _settle(qapp, shell)
    assert all(window.isMaximized() for window in shell.windows)
    for window in shell.windows:
        window.close()


def test_show_all_on_one_monitor_maximizes_nothing(qapp):
    shell = ShellController(layout='two_window')
    shell.show_all([LEFT])
    for _ in range(5):
        qapp.processEvents()
    assert all(window.isVisible() for window in shell.windows)
    assert not any(window.isMaximized() for window in shell.windows)
    for window in shell.windows:
        window.close()
