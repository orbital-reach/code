"""SCREEN MODE put together (D-079): the freeze, the pointer or the game, the log.

The router with fakes for the pointer, the game and teleop; then the game's
own end of its pipe, offscreen; then a real game process, fed through the
station's launcher.
"""

import os
import subprocess
import sys
import time

import pytest

from arm_station.control import gamepad as gp
from arm_station.control.gamepad import ScreenState
from arm_station.lander import launcher as ll
from arm_station.ui.screen_mode import ScreenMode


class FakePointer:
    def __init__(self):
        self.active = False
        self.paused = False
        self.fed = []

    def set_active(self, on):
        self.active = on

    def set_paused(self, on):
        self.paused = on

    def feed(self, state):
        self.fed.append(state)


class FakeLander:
    def __init__(self):
        self.running = False
        self.lines = []

    def send_panel(self, lean, rocket, press=False, back=False):
        self.lines.append((lean, bool(rocket), bool(press), bool(back)))
        return True


@pytest.fixture
def rig():
    pointer, lander, asked, noted = FakePointer(), FakeLander(), [], []
    mode = ScreenMode(pointer, asked.append, lander=lander, note=noted.append)
    return mode, pointer, lander, asked, noted


def test_on_freezes_shows_the_pointer_and_logs_off_undoes_all_three(rig):
    mode, pointer, _, asked, noted = rig
    mode.halted_changed(False)
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    assert asked == [True] and pointer.active and noted == [True]
    mode.halted_changed(True)
    mode.on_screen(None, gp.SWITCHED_OFF, [])
    assert asked == [True, False] and not pointer.active and noted == [True, False]


def test_help_in_screen_mode_keeps_the_arm_frozen_after(rig):
    mode, _, _, asked, _ = rig
    mode.halted_changed(False)
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    mode.halted_changed(True)
    mode.on_screen(ScreenState(), None, ['halt'])
    mode.on_screen(None, gp.SWITCHED_OFF, [])
    assert asked == [True]                     # never let go


def test_help_twice_in_screen_mode_lets_the_arm_go_after(rig):
    """Help toggles in SCREEN MODE as it does flying (2026-12-04)."""
    mode, _, _, asked, _ = rig
    mode.halted_changed(False)
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    mode.halted_changed(True)
    mode.on_screen(ScreenState(), None, ['halt'])
    mode.on_screen(ScreenState(), None, [])
    mode.on_screen(ScreenState(), None, ['halt'])
    mode.on_screen(None, gp.SWITCHED_OFF, [])
    assert asked == [True, False]


def test_helps_freeze_is_told_on_each_change(rig):
    mode, _, _, _, _ = rig
    told = []
    mode.on_help = told.append
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    assert told == []                          # teleop not heard yet
    mode.halted_changed(True)
    assert told == [False]                     # SCREEN MODE's own freeze
    mode.on_screen(ScreenState(), None, ['halt'])
    mode.on_screen(ScreenState(), None, [])
    mode.on_screen(ScreenState(), None, ['halt'])
    mode.on_screen(None, gp.SWITCHED_OFF, [])
    assert told == [False, True, False]
    mode.halted_changed(False)
    mode.halted_changed(True)                  # Help, flying
    assert told == [False, True, False, True]


def test_a_panel_lost_in_screen_mode_leaves_the_arm_frozen_and_logs_nothing(rig):
    mode, pointer, _, asked, noted = rig
    mode.halted_changed(False)
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    mode.halted_changed(True)
    mode.on_screen(None, gp.LOST, [])
    assert asked == [True] and not pointer.active and noted == [True]


def test_with_no_game_the_pointer_gets_the_panel(rig):
    mode, pointer, lander, _, _ = rig
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    state = ScreenState(pointer=(1.0, 0.0))
    mode.on_screen(state, None, [])
    assert pointer.fed[-1] is state and not pointer.paused and lander.lines == []


def test_with_the_game_open_the_game_gets_it_and_the_pointer_waits(rig):
    mode, pointer, lander, _, _ = rig
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    before = len(pointer.fed)
    lander.running = True
    mode.on_screen(ScreenState(jump=(-1.0, 1.0)), None, [])
    assert pointer.paused and len(pointer.fed) == before
    assert lander.lines == [(-1, True, False, False)]


def test_the_open_that_pressed_play_is_not_a_press_of_start(rig):
    mode, _, lander, _, _ = rig
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    lander.running = True
    mode.on_screen(ScreenState(click=True), None, [])       # still held
    mode.on_screen(ScreenState(), None, [])
    mode.on_screen(ScreenState(click=True), None, [])       # a new press
    assert [line[2] for line in lander.lines] == [False, False, True]


def test_the_game_shut_or_screen_mode_off_lets_go_in_the_game(rig):
    mode, pointer, lander, _, _ = rig
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    lander.running = True
    mode.on_screen(ScreenState(pointer=(1.0, 1.0)), None, [])
    mode.on_screen(None, gp.SWITCHED_OFF, [])
    assert lander.lines[-1] == (0, False, False, False)
    mode.on_screen(ScreenState(), gp.SWITCHED_ON, [])
    mode.on_screen(ScreenState(pointer=(1.0, 0.0)), None, [])
    lander.running = False
    mode.on_screen(ScreenState(), None, [])
    assert lander.lines[-1] == (0, False, False, False) and not pointer.paused


# --- the game's end of the pipe ------------------------------------------------------

@pytest.fixture
def window(qapp, tmp_path):
    from arm_station.lander import app
    from arm_station.lander.scores import Board
    made = app.LanderWindow(board=Board(tmp_path), seed=1)
    made.show()
    qapp.processEvents()
    yield made
    made.close()


def test_the_line_is_what_the_game_reads():
    assert ll.panel_line(-1, True, False, True) == 'PANEL lean=-1 rocket=1 press=0 back=1\n'


def test_on_the_start_page_open_is_start_and_close_is_close_game(window, qapp):
    assert not window.playing
    assert window.panel_line(ll.panel_line(0, False, True, False))
    assert window.playing
    assert window.view.controls() == (False, 0)
    window.panel_line(ll.panel_line(1, True, False, False))
    assert window.view.controls() == (True, 1)
    window.panel_line(ll.panel_line(0, False, False, False))
    assert window.view.controls() == (False, 0)


def test_close_on_the_start_page_closes_the_game(window, qapp):
    window.panel_line(ll.panel_line(0, False, False, True))
    qapp.processEvents()
    assert not window.isVisible()


def test_a_line_that_is_not_the_panels_is_ignored(window):
    assert not window.panel_line('hello')
    assert not window.panel_line('PANEL lean=x')
    assert not window.playing


def test_lines_arrive_through_a_pipe_in_pieces(window, qapp):
    from arm_station.lander.app import PanelInput
    read_fd, write_fd = os.pipe()
    try:
        reader = PanelInput(window, fd=read_fd)
        line = ll.panel_line(0, False, True, False).encode()
        os.write(write_fd, line[:9])
        reader.read()
        assert not window.playing                       # half a line: nothing
        os.write(write_fd, line[9:])
        reader.read()
        assert window.playing
    finally:
        os.close(read_fd)
        os.close(write_fd)


# --- a real game, started as the station starts it ------------------------------------

def test_the_launcher_sends_lines_a_real_game_reads(tmp_path, monkeypatch):
    """The game started with the station's own spawn: stdin a pipe, never
    blocking, and a line that starts a game is read (the game's log says
    nothing went wrong, and the process is still running)."""
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    monkeypatch.setenv('ARM_STATION_DATA', str(tmp_path))
    monkeypatch.setattr(ll, 'LOG_PATH', str(tmp_path / 'lander.log'))
    launcher = ll.LanderLauncher()
    assert launcher.open() == ll.STARTED
    process = launcher._process
    try:
        assert os.get_blocking(process.stdin.fileno()) is False
        time.sleep(2.0)
        assert launcher.running
        for _ in range(50):
            assert launcher.send_panel(0, False, True, False)
            time.sleep(0.02)
        time.sleep(0.5)
        assert launcher.running
    finally:
        launcher.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    log = (tmp_path / 'lander.log').read_text(errors='replace')
    assert 'Traceback' not in log, log
    assert not launcher.send_panel(0, False)            # gone: nothing sent


def test_the_station_imports_no_game_code_to_route_the_panel():
    """The router stays Qt-free: it must import with no QApplication."""
    out = subprocess.run([sys.executable, '-c', 'import arm_station.ui.screen_mode'],
                         capture_output=True, text=True, cwd=os.getcwd())
    assert out.returncode == 0, out.stderr
