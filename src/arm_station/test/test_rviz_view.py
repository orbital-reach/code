"""The ARM VIEW's RViz embed, everything about it that needs no X server.

The X half - that Mutter really lets go and RViz really renders inside the
panel - cannot be proven headless, and is recorded as roadmap evidence
instead. What is here is the part that decides what happens: what command
RViz is started with, when it is started, and what the panel does when RViz
is missing, slow, or dies.
"""

import pytest

from arm_station import station_app
from arm_station.ui import rviz_view
from arm_station.ui.rviz_view import (FAILED, IDLE, NEEDS_X11, SHOWING,
                                      STARTING, STOPPED, EmbeddedRvizView,
                                      rviz_command, window_title)
from arm_station.ui.views import OpsView

ROOT = 1
# The 10x10 window WSLg's window manager keeps for itself ("Weston WM", its
# _NET_SUPPORTING_WM_CHECK window), where it puts a window taken out of its
# frame by anyone else. Nothing in it shows.
WESTON_WM = 7


class FakeProcess:
    def __init__(self):
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class FakeX11:
    root = ROOT

    def __init__(self):
        self.windows = {}          # title -> window id
        self.parents = {}
        self.calls = []
        self.closed = False
        # How many adopts the window manager undoes. 0 is Mutter on the
        # OptiPlex, which leaves a window where it is put (D-018). WSLg's
        # Weston undoes the first and then forgets the window, so 1 is it.
        self.takes_back = 0

    def find(self, title, wm_class):
        assert wm_class == 'rviz2', 'Mutter frames share the title; the class is what tells them apart'
        return self.windows.get(title)

    def parent(self, window):
        return self.parents.get(window, 99)

    def withdraw(self, window):
        self.calls.append(('withdraw', window))
        self.parents[window] = ROOT

    def adopt(self, window, host, width, height):
        self.calls.append(('adopt', window, host))
        if self.takes_back:
            self.takes_back -= 1
            self.parents[window] = WESTON_WM
        else:
            self.parents[window] = host

    def resize(self, window, width, height):
        self.calls.append(('resize', window, width, height))

    def close(self):
        self.closed = True


@pytest.fixture
def rig(qapp):
    spawned = []
    x11 = FakeX11()

    def spawn(command, env):
        process = FakeProcess()
        spawned.append((command, env, process))
        return process

    view = EmbeddedRvizView(config='/cfg/station_arm.rviz', supported=True,
                            spawn=spawn, open_x11=lambda: x11)
    yield view, spawned, x11
    view.shutdown()


# --- the command -----------------------------------------------------------

def test_the_command_hides_rvizs_chrome_and_names_its_window():
    command = rviz_command('/c.rviz', sim_time=False, title='t')
    assert command[0] == 'rviz2'
    assert command[command.index('-d') + 1] == '/c.rviz'
    assert '--fullscreen' in command, 'without it a child sees menus and a Displays tree'
    assert command[command.index('-t') + 1] == 't'


@pytest.mark.parametrize('sim_time, value', [(True, 'true'), (False, 'false')])
def test_sim_time_reaches_rviz(sim_time, value):
    command = rviz_command('/c.rviz', sim_time=sim_time, title='t')
    assert command[command.index('--ros-args'):] == [
        '--ros-args', '-p', f'use_sim_time:={value}']


def test_the_title_is_this_stations_own():
    """A developer's own RViz must never be the one adopted."""
    assert window_title(1234) == 'arm-station-arm-view-1234'
    assert window_title() != window_title(1)


# --- where it cannot work ----------------------------------------------------

def test_off_x11_it_says_so_and_starts_nothing(qapp):
    spawned = []
    view = EmbeddedRvizView(spawn=lambda *a: spawned.append(a))
    assert view.supported is False, 'the suite runs offscreen; this must not think it is X11'
    assert view.state == NEEDS_X11
    assert 'X11' in view.message.text()
    view.start(sim_time=True)
    assert spawned == []


def test_the_ops_window_holds_the_embed(qapp):
    assert isinstance(OpsView().arm_body, EmbeddedRvizView)


def test_a_missing_rviz2_is_a_message_not_a_crash(qapp):
    def spawn(command, env):
        raise FileNotFoundError("No such file or directory: 'rviz2'")
    view = EmbeddedRvizView(config='/c', supported=True, spawn=spawn,
                            open_x11=FakeX11)
    view.start()
    assert view.state == FAILED
    assert 'rviz2' in view.message.text()


# --- the life of one RViz ---------------------------------------------------

def test_it_waits_to_be_started(rig):
    view, spawned, _ = rig
    assert view.state == IDLE
    assert spawned == []


def test_start_launches_rviz_on_x11_with_the_station_config(rig):
    view, spawned, _ = rig
    view.start(sim_time=True)
    command, env, _ = spawned[0]
    assert command == rviz_command('/cfg/station_arm.rviz', True, view.title)
    assert env['QT_QPA_PLATFORM'] == 'xcb', 'RViz on Wayland has no window to adopt'
    assert view.state == STARTING


def test_starting_twice_starts_one_rviz(rig):
    view, spawned, _ = rig
    view.start()
    view.start()
    assert len(spawned) == 1


def test_the_window_is_withdrawn_before_it_is_adopted(rig):
    """The other order and Mutter puts it straight back on the root."""
    view, _, x11 = rig
    view.start()
    view._tick()
    assert view.state == STARTING, 'no window yet, so nothing to adopt'
    x11.windows[view.title] = 42
    view._tick()
    assert [c[0] for c in x11.calls[:2]] == ['withdraw', 'adopt']
    assert x11.calls[1][2] == int(view.host.winId())
    assert view.state == SHOWING
    assert view.currentWidget() is view.host


def test_a_window_that_never_comes_gets_rviz_killed(rig, monkeypatch):
    view, spawned, _ = rig
    view.start()
    monkeypatch.setattr(rviz_view, 'FIND_TIMEOUT_S', -1.0)
    view._tick()
    assert spawned[0][2].returncode == -9


def test_when_rviz_dies_it_says_so_and_comes_back(rig):
    view, spawned, x11 = rig
    view.start(sim_time=True)
    x11.windows[view.title] = 42
    view._tick()
    spawned[0][2].returncode = 1
    view._tick()
    assert view.state == STOPPED
    assert view.currentWidget() is view.message
    view._respawn.timeout.emit()
    assert len(spawned) == 2
    assert spawned[1][0] == spawned[0][0], 'the restart lost sim_time or the config'


def test_the_embedded_window_follows_the_panel(rig):
    view, _, x11 = rig
    view.show()     # Qt holds a hidden widget's resize events until it shows
    view.start()
    x11.windows[view.title] = 42
    view._tick()
    x11.calls.clear()
    view.host.resize(300, 200)
    assert x11.calls and x11.calls[-1][:2] == ('resize', 42)


# --- a window manager that takes the window back -----------------------------

def adopts(x11):
    return [call for call in x11.calls if call[0] == 'adopt']


def show(view, x11):
    view.start()
    x11.windows[view.title] = 42
    view._tick()
    assert view.state == SHOWING


def test_a_window_left_in_the_panel_is_adopted_once(rig):
    """Mutter, on the OptiPlex: every later poll finds it home and does nothing."""
    view, _, x11 = rig
    show(view, x11)
    for _ in range(10):
        view._tick()
    assert len(adopts(x11)) == 1
    assert view.state == SHOWING


def test_a_window_taken_back_is_put_back_in_the_panel(rig):
    """On WSLg, Weston moves it into its own window once, then forgets it."""
    view, _, x11 = rig
    x11.takes_back = 1
    show(view, x11)
    assert x11.parent(42) == WESTON_WM, 'precondition: the first adopt was undone'
    view._tick()
    host = int(view.host.winId())
    assert x11.parent(42) == host
    for _ in range(10):
        view._tick()
    assert [call[2] for call in adopts(x11)] == [host, host]
    assert view.state == SHOWING


def test_a_window_manager_that_never_lets_go_ends_in_a_message(rig):
    """Bounded: a message, not a window flickering five times a second."""
    view, _, x11 = rig
    x11.takes_back = 10_000
    show(view, x11)
    for _ in range(rviz_view.MAX_READOPTS + 10):
        view._tick()
    assert len(adopts(x11)) == 1 + rviz_view.MAX_READOPTS
    assert view.state == FAILED
    assert view.currentWidget() is view.message


def test_a_window_that_has_gone_is_left_to_the_exit_path(rig):
    """On a window that is gone XQueryTree fails, and parent() says None."""
    view, _, x11 = rig
    show(view, x11)
    x11.parents[42] = None
    view._tick()
    assert len(adopts(x11)) == 1
    assert view.state == SHOWING


def test_shutdown_stops_rviz_and_lets_go_of_x(rig):
    view, spawned, x11 = rig
    view.start()
    view.shutdown()
    assert spawned[0][2].terminated
    assert x11.closed
    assert not view.running


# --- which Qt platform the station asks for ---------------------------------

def test_an_x_display_means_xcb():
    env = {'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0'}
    station_app.choose_platform(env)
    assert env['QT_QPA_PLATFORM'] == 'xcb'


@pytest.mark.parametrize('chosen', ['offscreen', 'wayland'])
def test_an_explicit_platform_wins(chosen):
    env = {'DISPLAY': ':0', 'QT_QPA_PLATFORM': chosen}
    station_app.choose_platform(env)
    assert env['QT_QPA_PLATFORM'] == chosen


def test_no_x_display_forces_nothing():
    """SSH to a Wayland monitor has WAYLAND_DISPLAY and no DISPLAY."""
    env = {'WAYLAND_DISPLAY': 'wayland-0'}
    station_app.choose_platform(env)
    assert 'QT_QPA_PLATFORM' not in env
