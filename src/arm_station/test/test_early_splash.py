"""The loading screen switch 2 puts up before the station (2026-12-01).

The station's windows open last in run_station.sh, after any build and the
stack's 20 s, so switch 2 showed nothing for that long. `--splash` starts
ui/early_splash.py first; the station ends it once its windows are up, and
it ends itself when its run_station.sh has gone. These hold each of those,
and the script's own block run as a real process.
"""

import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from PyQt5.QtCore import QRect
import pytest

from arm_station.panel import keeper as panel_keeper
from arm_station.ui import early_splash
from arm_station.ui.splash import SplashScreen

WS_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = WS_ROOT / 'scripts' / 'run_station.sh'


# --- the windows -----------------------------------------------------------


class FakeScreen:
    def __init__(self, x, y=0, w=1920, h=1080):
        self._rect = QRect(x, y, w, h)

    def geometry(self):
        return self._rect

    def availableGeometry(self):
        return self._rect


def test_it_is_the_stations_own_splash(qapp):
    window, stations = early_splash.SplashWindow(), SplashScreen()
    labels = {label.text() for label in window.splash.findChildren(type(window.splash._message))}
    assert isinstance(window.splash, SplashScreen)
    assert {'ARM STATION', 'PLEASE WAIT', stations._message.text()} <= labels


def test_it_comes_up_over_every_window_and_takes_no_keyboard(qapp):
    """The user, 2026-12-02: under them, it was behind VS Code and every
    other app. No keyboard, so Ctrl-C still reaches a focused terminal."""
    from PyQt5.QtCore import Qt
    window = early_splash.SplashWindow()
    assert window.windowFlags() & Qt.WindowStaysOnTopHint
    assert not window.windowFlags() & Qt.WindowStaysOnBottomHint
    assert window.testAttribute(Qt.WA_ShowWithoutActivating)


def test_a_click_on_any_of_them_sends_every_one_behind(qapp, capsys):
    """Over the desktop, it would keep a person at the computer from it:
    one click anywhere, a label included, and every monitor's goes under
    the other windows, still up, on the window itself as well as the
    widget, once."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QLabel
    windows = early_splash.show_on([FakeScreen(0), FakeScreen(1920)])
    try:
        qapp.processEvents()
        label = windows[1].splash.findChildren(QLabel)[0]
        QTest.mouseClick(label, Qt.LeftButton)
        for window in windows:
            assert window.isVisible()
            assert window.windowFlags() & Qt.WindowStaysOnBottomHint
            assert not window.windowFlags() & Qt.WindowStaysOnTopHint
            handle = window.windowHandle().flags()
            assert handle & Qt.WindowStaysOnBottomHint and not handle & Qt.WindowStaysOnTopHint
        QTest.mouseClick(windows[0], Qt.LeftButton)
        assert capsys.readouterr().out.count('sent behind') == 1
    finally:
        for window in windows:
            window.close()


def test_one_window_on_each_monitor_left_to_right(qapp):
    windows = early_splash.show_on([FakeScreen(1920), FakeScreen(0), FakeScreen(3840)])
    try:
        assert len(windows) == 3
        xs = [w.pos().x() for w in windows]
        assert xs == sorted(xs) and xs[0] < 1920 <= xs[1] < 3840 <= xs[2], xs
        assert all(w.isVisible() for w in windows)
    finally:
        for w in windows:
            w.close()


# --- switch 1's loading screen says STANDBY until a station starts (s20) ----


def labels(window):
    from PyQt5.QtWidgets import QLabel
    return {label.text() for label in window.splash.findChildren(QLabel)}


def test_switch_1s_loading_screen_says_standby_not_loading(qapp):
    """The user, 2026-12-02: "when loading screen is up but gui switch not
    turned on, it should not say loading program"."""
    window = early_splash.SplashWindow(standby=True)
    try:
        assert {'ARM STATION', early_splash.STANDBY_HEADLINE,
                early_splash.STANDBY_MESSAGE} <= labels(window)
        assert not {early_splash.LOADING_HEADLINE, early_splash.LOADING_MESSAGE} & labels(window)
    finally:
        window.close()


def test_the_loading_words_are_the_stations_own(qapp):
    stations = SplashScreen()
    assert early_splash.LOADING_MESSAGE == stations._message.text()
    assert early_splash.LOADING_HEADLINE == stations._headline.text()


def test_once_a_station_starts_every_monitor_says_loading_once(qapp, capsys):
    windows = early_splash.show_on([FakeScreen(0), FakeScreen(1920)], standby=True)
    found = [False]
    starting = early_splash.Starting(found=lambda: found[-1])
    try:
        assert not early_splash.follow(windows, starting)
        assert all(early_splash.STANDBY_MESSAGE in labels(w) for w in windows)
        found.append(True)
        assert early_splash.follow(windows, starting)
        for window in windows:
            assert {early_splash.LOADING_HEADLINE, early_splash.LOADING_MESSAGE} <= labels(window)
            assert early_splash.STANDBY_HEADLINE not in labels(window)
        # The launcher gone again (a start that failed): it does not go back.
        found.append(False)
        assert not early_splash.follow(windows, starting)
        assert all(early_splash.LOADING_MESSAGE in labels(w) for w in windows)
        assert capsys.readouterr().out.count('a station is starting') == 1
    finally:
        for window in windows:
            window.close()


def test_without_standby_it_says_loading_from_the_start(qapp):
    """run_station.sh's own, for the icon and for a keeper's that went."""
    windows = early_splash.show_on([FakeScreen(0)])
    try:
        assert {early_splash.LOADING_HEADLINE, early_splash.LOADING_MESSAGE} <= labels(windows[0])
    finally:
        windows[0].close()


def test_a_station_starting_is_the_keepers_station_here():
    """Its launcher by its arguments, or its GUI: what the keeper asks too."""
    assert early_splash.Starting()._found is panel_keeper.station_here


def test_main_asks_it_only_when_standing_by():
    text = Path(early_splash.__file__).read_text(encoding='utf-8')
    assert 'show_on(QGuiApplication.screens(), standby=args.standby)' in text
    assert 'starting = Starting() if args.standby else None' in text
    assert len(re.findall(r'^\s+follow\(windows, starting\)$', text, re.M)) == 1


def test_its_parent_gone_is_a_new_parent_pid():
    assert not early_splash.parent_gone(41, getppid=lambda: 41)
    assert early_splash.parent_gone(41, getppid=lambda: 1)


def test_it_ends_when_its_script_has_gone():
    ppid = [41]
    watch = early_splash.Watch(41, getppid=lambda: ppid[0], station_running=lambda: False)
    assert watch.tick() is None
    ppid[0] = 1
    assert 'run_station.sh has gone' in watch.tick()


def test_a_station_that_never_hands_over_still_ends_it():
    """An older station, from a build that could not finish, has no
    hand_over: the splash goes STATION_GRACE_S after it appears."""
    clock, running = [0.0], [False]
    watch = early_splash.Watch(41, getppid=lambda: 41, station_running=lambda: running[0],
                               clock=lambda: clock[0])
    clock[0] = 100.0
    assert watch.tick() is None          # a build: no station for minutes
    clock[0] += 600.0
    assert watch.tick() is None
    running[0] = True
    assert watch.tick() is None          # appears now
    clock[0] += early_splash.STATION_GRACE_S - 0.01
    assert watch.tick() is None
    clock[0] += 0.01
    assert 'station has run' in watch.tick()


def proc_entry(root, pid, comm, state):
    (root / str(pid)).mkdir()
    (root / str(pid) / 'comm').write_text(comm + '\n')
    (root / str(pid) / 'stat').write_text(f'{pid} ({comm}) {state} 1 1')


def test_the_station_is_found_by_its_process_name_and_not_as_a_zombie(tmp_path):
    proc_entry(tmp_path, 10, 'station_supervi', 'S')
    proc_entry(tmp_path, 11, 'station', 'Z')
    assert not early_splash.process_running('station', tmp_path)
    proc_entry(tmp_path, 12, 'station', 'S')
    assert early_splash.process_running('station', tmp_path)


# --- the station ending it -------------------------------------------------


def fake_proc(tmp_path, pid, *args):
    (tmp_path / str(pid)).mkdir()
    (tmp_path / str(pid) / 'cmdline').write_bytes(b'\0'.join(a.encode() for a in args) + b'\0')
    return tmp_path


SPLASH_ARGS = ('python3', '-P', '-m', early_splash.MODULE, '--parent', '7')


def test_the_station_ends_the_splash_by_its_pid(tmp_path):
    proc = fake_proc(tmp_path, 4242, *SPLASH_ARGS)
    sent = []
    assert early_splash.end({early_splash.ENV_PID: '4242'}, proc=proc,
                            kill=lambda pid, sig: sent.append((pid, sig)))
    assert sent == [(4242, signal.SIGTERM)]


@pytest.mark.parametrize('environ, args', [
    ({}, SPLASH_ARGS),
    ({early_splash.ENV_PID: ''}, SPLASH_ARGS),
    ({early_splash.ENV_PID: 'x'}, SPLASH_ARGS),
    ({early_splash.ENV_PID: '4242'}, ('bash', '-c', early_splash.MODULE + ' is only a word here')),
    ({early_splash.ENV_PID: '4242'}, ('/usr/bin/gnome-terminal',)),
    ({early_splash.ENV_PID: '4243'}, SPLASH_ARGS),   # no such process
])
def test_a_pid_that_is_not_the_splash_is_never_signalled(tmp_path, environ, args):
    proc = fake_proc(tmp_path, 4242, *args)
    sent = []
    assert not early_splash.end(environ, proc=proc, kill=lambda pid, sig: sent.append(pid))
    assert sent == []


class FakeHandle:
    def __init__(self, exposed):
        self.exposed = exposed

    def isExposed(self):
        return self.exposed


class FakeWindow:
    def __init__(self, visible=True, exposed=True):
        self.visible, self.handle = visible, FakeHandle(exposed)

    def isVisible(self):
        return self.visible

    def windowHandle(self):
        return self.handle


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_it_waits_for_every_window_then_settles():
    clock, ended = Clock(), []
    windows = [FakeWindow(), FakeWindow(exposed=False)]
    handover = early_splash.Handover(windows, lambda: ended.append(clock.now), clock=clock)
    assert not handover.tick()
    clock.now += 3.0
    assert not handover.tick()          # one window not on the screen yet
    windows[1].handle.exposed = True
    assert not handover.tick()          # up from now
    clock.now += early_splash.HANDOVER_SETTLE_S - 0.01
    assert not handover.tick()
    clock.now += 0.01
    assert handover.tick()
    assert ended == [clock.now]
    clock.now += 5
    assert handover.tick() and len(ended) == 1


def test_windows_never_up_still_end_it_at_the_cap():
    clock, ended = Clock(), []
    handover = early_splash.Handover([FakeWindow(visible=False)], lambda: ended.append(1),
                                     clock=clock)
    handover.tick()
    clock.now += early_splash.HANDOVER_CAP_S - 0.01
    assert not handover.tick() and not ended
    clock.now += 0.01
    assert handover.tick() and ended == [1]


def test_no_splash_started_means_no_handover(qapp):
    assert early_splash.hand_over([FakeWindow()], {}) is None
    timer = early_splash.hand_over([FakeWindow()], {early_splash.ENV_PID: '4242'})
    try:
        assert timer is not None and timer.isActive()
    finally:
        timer.stop()


def test_station_app_hands_over_its_own_windows():
    """The call is there, on the shell's windows, and its timer is kept."""
    text = (WS_ROOT / 'src/arm_station/arm_station/station_app.py').read_text(encoding='utf-8')
    calls = re.findall(r'^    handover = early_splash\.hand_over\(shell\.windows\)$', text, re.M)
    assert len(calls) == 1, calls
    assert re.search(r'^        timers\.append\(handover\)$', text, re.M)
    assert text.index('shell.show_all()') < text.index('early_splash.hand_over(')


# --- switch 2 asks for it ----------------------------------------------------


FLAG = f'{panel_keeper.STARTED_ENV}=1'


def test_switch_2_starts_the_station_with_its_loading_screen():
    assert panel_keeper.station_command('/ws/scripts/run_station.sh') == [
        'env', FLAG, '/ws/scripts/run_station.sh', '--splash']
    assert panel_keeper.station_command('') is None


def test_in_a_terminal_window_as_the_icon_does():
    """The user, 2026-12-01: the little startup terminal back."""
    assert panel_keeper.station_command('/ws/scripts/run_station.sh', 'gnome-terminal') == [
        'gnome-terminal', '--working-directory=/ws', '--',
        'env', FLAG, '/ws/scripts/run_station.sh', '--splash']


def test_the_loading_screen_up_since_switch_1_is_named_on_the_command_line():
    """control-panel.md s16: the station takes it over, not a second."""
    assert panel_keeper.station_command('/ws/scripts/run_station.sh', splash_pid=4242) == [
        'env', FLAG, f'{early_splash.ENV_PID}=4242', '/ws/scripts/run_station.sh', '--splash']
    assert panel_keeper.station_command('/ws/r.sh', 'gnome-terminal', 4242)[3:] == [
        'env', FLAG, f'{early_splash.ENV_PID}=4242', '/ws/r.sh', '--splash']


def test_the_keepers_names_are_the_splash_modules():
    """keeper.py keeps them as strings, as it must not import Qt."""
    assert panel_keeper.SPLASH_PID_ENV == early_splash.ENV_PID
    assert panel_keeper.SPLASH_MODULE == early_splash.MODULE
    assert panel_keeper.splash_command(42, python='/usr/bin/python3') == [
        '/usr/bin/python3', '-m', early_splash.MODULE, '--parent', '42', '--standby']


# What a loading screen started with --standby says after it is up.
STANDING_BY = 'early_splash: standing by until a station starts'


def says_up(child, lines=20):
    """Whether a splash started with its output piped says it is up, past
    what offscreen Qt prints first ("This plugin does not support ...")."""
    for _ in range(lines):
        line = child.stdout.readline()
        if not line or line.startswith('early_splash: on '):
            return bool(line)
    return False


def test_the_keepers_command_starts_a_splash_the_station_can_end(tmp_path):
    """Run as the keeper runs it: up on its screens, and what end() and
    run_station.sh's end_splash look for in its command line."""
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen',
               PYTHONPATH=str(WS_ROOT / 'src' / 'arm_station'))
    child = subprocess.Popen(panel_keeper.splash_command(os.getpid()), env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert says_up(child)
        assert early_splash.is_splash(child.pid)
        assert early_splash.end({early_splash.ENV_PID: str(child.pid)})
        assert child.wait(timeout=5) == -signal.SIGTERM
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def killed_after(child, seconds=10.0):
    """A timer that kills `child` if the test still reads it after
    `seconds`: its next readline() is then '' and the test fails, where a
    line that never came hung the run (2026-12-02, s20)."""
    watchdog = threading.Timer(seconds, child.kill)
    watchdog.daemon = True
    watchdog.start()
    return watchdog


def test_its_end_needs_no_one_reading_its_log():
    """Its output a pipe nobody reads any more (a killed test's): it ends
    when its parent goes, all the same. A print of why kept it up for
    good, as it raised before the quit (s20). `--parent 1` is not its
    parent, so its first look ends it."""
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen',
               PYTHONPATH=str(WS_ROOT / 'src' / 'arm_station'))
    child = subprocess.Popen([sys.executable, '-m', early_splash.MODULE, '--parent', '1',
                              '--standby'], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    watchdog = killed_after(child)
    try:
        assert says_up(child)
        assert child.stdout.readline().strip() == STANDING_BY
        child.stdout.close()
        child.wait(timeout=5)
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.kill()
            child.wait()


def test_the_keepers_command_stands_by(tmp_path):
    """Started as the keeper starts it, it says it stands by. Offscreen, on
    this computer's own /proc: a station running here would change its
    words, which this does not read."""
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen',
               PYTHONPATH=str(WS_ROOT / 'src' / 'arm_station'))
    child = subprocess.Popen(panel_keeper.splash_command(os.getpid()), env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    watchdog = killed_after(child)
    try:
        assert says_up(child)
        assert child.stdout.readline().strip() == STANDING_BY
        assert early_splash.end({early_splash.ENV_PID: str(child.pid)})
        assert child.wait(timeout=5) == -signal.SIGTERM
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.kill()
            child.wait()


class Client:
    """A terminal's client: still running (None) or exited with a code."""

    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


class Starts:
    IN_TERMINAL, STRAIGHT = ['term', '--', 'x'], ['x']

    def __init__(self, terminal=True, client=None):
        self.launched, self.said, self.splash_pids = [], [], []
        self.client = Client() if client is None else client

        def command(term, splash_pid):
            self.splash_pids.append(splash_pid)
            return self.IN_TERMINAL if term else self.STRAIGHT

        def launch(command):
            self.launched.append(command)
            if command is self.IN_TERMINAL:
                return self.client
            return Client()
        self.starts = panel_keeper.StationStarts(
            command, 'term' if terminal else None, launch, self.said.append)


def test_a_terminal_that_opens_is_the_only_start():
    s = Starts()
    s.starts.start()
    s.starts.check()                 # the client still asking
    s.client.code = 0
    s.starts.check()
    s.starts.check()
    assert s.launched == [Starts.IN_TERMINAL]
    assert s.said == []


@pytest.mark.parametrize('code', [1, 127, -15])
def test_a_terminal_that_does_not_open_starts_it_straight_once(code):
    s = Starts()
    s.starts.start()
    s.client.code = code
    s.starts.check()
    s.starts.check()
    assert s.launched == [Starts.IN_TERMINAL, Starts.STRAIGHT]
    assert f'exit {code}' in s.said[0]


def test_a_terminal_that_cannot_be_started_starts_it_straight_at_once():
    s = Starts()
    s.client = None
    s.starts._launch = lambda command: (s.launched.append(command)
                                        or (None if command is Starts.IN_TERMINAL else Client()))
    s.starts.start()
    assert s.launched == [Starts.IN_TERMINAL, Starts.STRAIGHT]
    assert 'could not be started' in s.said[0]


def test_no_terminal_here_starts_it_straight():
    s = Starts(terminal=False)
    s.starts.start()
    s.starts.check()
    assert s.launched == [Starts.STRAIGHT]


def test_both_ways_of_starting_are_handed_the_loading_screen():
    s = Starts()
    s.starts.start(splash_pid=77)
    s.client.code = 1
    s.starts.check()
    assert s.launched == [Starts.IN_TERMINAL, Starts.STRAIGHT]
    assert s.splash_pids == [77, 77]
    s.starts.start()
    assert s.splash_pids[2:] == [None, None]


def test_each_start_watches_only_its_own_terminal():
    """A second start (switch 2 off and on) after a terminal that opened."""
    s = Starts()
    s.starts.start()
    s.client.code = 0
    s.starts.check()
    s.client = Client()
    s.starts.start()
    s.client.code = 1
    s.starts.check()
    assert s.launched == [Starts.IN_TERMINAL, Starts.IN_TERMINAL, Starts.STRAIGHT]


def test_the_keeper_starts_through_them():
    text = (Path(panel_keeper.__file__).parent / 'node.py').read_text(encoding='utf-8')
    assert ("terminal = panel_keeper.TERMINAL if shutil.which(panel_keeper.TERMINAL) else None"
            in text)
    assert ("commands['start_station'] = panel_keeper.station_command(station_script, terminal)"
            in text)
    start = r"starts\.start\(splash\['child'\]\.pid if splash_up\(\) else None\)"
    assert len(re.findall(r'^ {16}' + start + '$', text, re.M)) == 1
    assert len(re.findall(r'^ {20}starts\.check\(\)$', text, re.M)) == 1


def test_the_flag_reaches_a_station_whose_terminal_gives_it_no_environment(tmp_path):
    """A stand-in terminal runs what follows `--` with an EMPTY environment
    and returns, as a terminal's server starts its window's program with
    its own: the station still learns a switch started it, and is the
    shell the keeper's station_here looks for."""
    out = tmp_path / 'seen'
    launcher = tmp_path / 'zz_terminal_probe.sh'
    first = (WS_ROOT / 'scripts' / 'run_station.sh').read_text(encoding='utf-8').splitlines()[0]
    launcher.write_text(first + f'\necho "flag=${{{panel_keeper.STARTED_ENV}:-}}'
                        f' splash=${{{panel_keeper.SPLASH_PID_ENV}:-}} args=$*" > "{out}"'
                        '\nsleep 30\n')
    launcher.chmod(0o755)
    terminal = tmp_path / 'fake-terminal'
    terminal.write_text('#!/bin/sh\n'
                        'while [ "$1" != "--" ]; do shift; done; shift\n'
                        'env -i PATH=/usr/bin:/bin setsid "$@" > /dev/null 2>&1 < /dev/null &\n'
                        'exit 0\n')
    terminal.chmod(0o755)
    command = panel_keeper.station_command(str(launcher), str(terminal), splash_pid=4242)
    env = {k: v for k, v in os.environ.items() if k != panel_keeper.STARTED_ENV}
    assert subprocess.run(command, env=env, timeout=10).returncode == 0
    from arm_station.panel import node as panel_node
    try:
        assert wait_until(lambda: out.exists() and out.read_text().strip(), 5)
        assert out.read_text().strip() == 'flag=1 splash=4242 args=--splash'
        assert wait_until(lambda: panel_node.launcher_running(script=launcher.name), 5)
    finally:
        for cmdline in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                args = cmdline.read_bytes().split(b'\0')
            except OSError:
                continue
            if len(args) > 1 and args[1] == str(launcher).encode():
                os.kill(int(cmdline.parent.name), signal.SIGKILL)
    assert wait_until(lambda: not panel_node.launcher_running(script=launcher.name), 5)


# --- run_station.sh's block, as real processes --------------------------------

# Snap variables VS Code leaks: Qt in a child would die on them
# (station-gui-testing.md s4), and this test would read that as a splash gone.
SNAP_VARS = ('GDK_PIXBUF_MODULE_FILE', 'GDK_PIXBUF_MODULEDIR', 'GTK_PATH', 'GTK_EXE_PREFIX',
             'GIO_MODULE_DIR', 'LOCPATH', 'GSETTINGS_SCHEMA_DIR', 'GTK_IM_MODULE_FILE')


def splash_block(tmp_path, body, splash=1, splash_pid=None):
    """run_station.sh's end_splash and its loading-screen block, then body,
    as a script of its own, offscreen; `splash_pid` in the environment as
    the keeper's station_command puts it."""
    text = LAUNCHER.read_text(encoding='utf-8')
    end = re.search(r'^end_splash\(\) \{$.*?^\}$', text, re.M | re.S).group(0)
    block = re.search(r'^if \[ "\$SPLASH" -eq 1 \].*?^fi$', text, re.M | re.S).group(0)
    script = tmp_path / 'start.sh'
    script.write_text('\n'.join([
        'set -eu', f'WS_ROOT="{WS_ROOT}"', f'SPLASH={splash}', 'CHECK_ONLY=0', 'SPLASH_PID=',
        end, block, body, '']))
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen', TMPDIR=str(tmp_path))
    env.pop('PYTHONPATH', None)
    env.pop(early_splash.ENV_PID, None)
    if splash_pid is not None:
        env[early_splash.ENV_PID] = str(splash_pid)
    return subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True,
                          timeout=30)


def alive(pid):
    try:
        stat = Path(f'/proc/{pid}/stat').read_text()
    except OSError:
        return False
    return stat.rsplit(')', 1)[1].split()[0] != 'Z'


def wait_until(predicate, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def wait_for_splash(log):
    """A shell loop that waits, 10 s at most, for the splash to say it is up."""
    return (f'for _ in $(seq 100); do grep -q "early_splash: on" "{log}" 2>/dev/null'
            ' && break; sleep 0.1; done')


def splash_up(log):
    return log.exists() and 'early_splash: on' in log.read_text()


def test_the_block_starts_it_from_src_and_end_splash_ends_it(tmp_path):
    """The splash comes up, the station's variable names it, and
    end_splash (cleanup's first step) takes it down."""
    log = tmp_path / 'arm_station_splash.log'
    done = splash_block(tmp_path, '\n'.join([
        'echo "pid $SPLASH_PID env $ARM_STATION_SPLASH_PID"',
        wait_for_splash(log),
        'tr "\\0" " " < "/proc/$SPLASH_PID/cmdline"; echo',
        'end_splash',
        'echo "after [$SPLASH_PID]"',
    ]))
    assert done.returncode == 0, done.stderr
    pid, env_pid = re.search(r'pid (\d+) env (\d+)', done.stdout).groups()
    assert pid == env_pid
    assert splash_up(log), log.read_text() if log.exists() else 'no log'
    assert f'{early_splash.MODULE} --parent' in done.stdout
    assert 'after []' in done.stdout
    assert wait_until(lambda: not alive(int(pid)), 5), 'end_splash left it running'


def test_it_ends_itself_when_its_script_has_gone(tmp_path):
    """A start that failed past cleanup, or a cleanup never reached."""
    log = tmp_path / 'arm_station_splash.log'
    done = splash_block(tmp_path, '\n'.join([
        wait_for_splash(log),
        'echo "pid $SPLASH_PID"',
    ]))
    assert done.returncode == 0, done.stderr
    pid = int(re.search(r'pid (\d+)', done.stdout).group(1))
    assert splash_up(log)
    try:
        assert wait_until(lambda: not alive(pid), 5), 'still up with its script gone'
        assert 'its run_station.sh has gone' in log.read_text()
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGTERM)


def test_the_keepers_loading_screen_is_taken_over_not_doubled(tmp_path):
    """Switch 1's, named by the keeper: no second one, the station's
    variable still names it, and end_splash (a failed start's first step)
    takes it down."""
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen',
               PYTHONPATH=str(WS_ROOT / 'src' / 'arm_station'))
    keepers = subprocess.Popen(panel_keeper.splash_command(os.getpid()), env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert says_up(keepers)
        done = splash_block(tmp_path, '\n'.join([
            'echo "pid $SPLASH_PID env $ARM_STATION_SPLASH_PID"',
            'end_splash',
        ]), splash_pid=keepers.pid)
        assert done.returncode == 0, done.stderr
        assert f'pid {keepers.pid} env {keepers.pid}' in done.stdout
        assert not (tmp_path / 'arm_station_splash.log').exists(), 'a second one was started'
        assert keepers.wait(timeout=5) == -signal.SIGTERM
    finally:
        if keepers.poll() is None:
            keepers.kill()
            keepers.wait()


@pytest.mark.parametrize('named', ['other', 'garbage', 'gone'])
def test_a_named_pid_that_is_not_a_loading_screen_gets_one_of_its_own(tmp_path, named):
    other = subprocess.Popen(['sleep', '30'])
    try:
        value = {'other': other.pid, 'garbage': '../1', 'gone': 999999999}[named]
        log = tmp_path / 'arm_station_splash.log'
        done = splash_block(tmp_path, '\n'.join([
            'echo "pid $SPLASH_PID env $ARM_STATION_SPLASH_PID"',
            wait_for_splash(log),
            'end_splash',
        ]), splash_pid=value)
        assert done.returncode == 0, done.stderr
        pid, env_pid = re.search(r'pid (\d+) env (\d+)', done.stdout).groups()
        assert pid == env_pid and pid != str(other.pid)
        assert splash_up(log), log.read_text() if log.exists() else 'no log'
        assert other.poll() is None, 'end_splash signalled a process that was not the splash'
    finally:
        other.kill()
        other.wait()


def test_end_splash_leaves_a_pid_that_is_no_longer_it(tmp_path):
    """The station ended it hours ago, and the PID is now someone else's."""
    other = subprocess.Popen(['sleep', '30'])
    try:
        done = splash_block(tmp_path, f'SPLASH_PID={other.pid}\nend_splash\necho ended',
                            splash=0)
        assert done.returncode == 0, done.stderr
        assert 'ended' in done.stdout
        time.sleep(0.2)
        assert other.poll() is None, 'end_splash signalled a process that was not the splash'
    finally:
        other.kill()
        other.wait()


def test_the_check_starts_no_splash(tmp_path):
    env = {'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin', 'TMPDIR': str(tmp_path),
           'ROS_DISTRO_SETUP': '/nonexistent/setup.bash'}
    done = subprocess.run(['bash', str(LAUNCHER), '--check', '--splash'], env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert 'unknown argument' not in done.stderr
    assert not (tmp_path / 'arm_station_splash.log').exists()


def test_a_failed_start_takes_its_splash_down_at_once(tmp_path):
    """No ROS: die, before the trap is even set. The splash goes with
    hold_window's first step, not half a second later by its own watch."""
    env = {k: v for k, v in os.environ.items() if k not in SNAP_VARS}
    env.update(QT_QPA_PLATFORM='offscreen', TMPDIR=str(tmp_path),
               ROS_DISTRO_SETUP='/nonexistent/setup.bash')
    env.pop('PYTHONPATH', None)
    done = subprocess.run(['bash', str(LAUNCHER), '--splash'], env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert done.returncode == 1
    assert '/nonexistent/setup.bash not found' in done.stderr
    log = tmp_path / 'arm_station_splash.log'
    assert log.exists(), 'the splash was never started'
    # Left to its own watch, it would come up and then say its script had
    # gone, within PARENT_CHECK_MS of its loop starting.
    time.sleep(3)
    assert 'has gone' not in log.read_text(), log.read_text()
