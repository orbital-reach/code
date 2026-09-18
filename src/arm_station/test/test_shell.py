"""The shell builds the same views into one window or two.

The point of these assertions is that single-monitor is a configuration, not a
second implementation: both layouts must reach the same view objects, and the
splash must be able to come back when the stack dies, not only drop once.
"""

from arm_station.ui.shell import ShellController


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
