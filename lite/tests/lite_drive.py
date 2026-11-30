#!/usr/bin/env python3
"""
Run Station Lite whole, push the on-screen stick, and say what happened, as JSON.

    QT_QPA_PLATFORM=offscreen python3 lite_drive.py [seconds pushed] [control's label]

test_lite_runs.py runs this in a process of its own, from a shell with no
ROS, with HOME and STATION_LITE_HOME pointed at empty folders. It is Lite's
own start, `station_lite.app.main()`, with three things watched from inside
the window's event loop and nothing else changed:

- the splash: when each window turned from it to the station;
- a CONTROLS panel stick or slider, by its label (the first stick if none
  is named), set as a finger dragging it sets it (`set_value`, the call
  test_control_panel.py makes), held all the way, then let go;
- the screen arm's joints before and after, read off the robot side.

And, asked of the machine while the stick is held (Linux's /proc): every
socket the process has open and which kind, and every child process; and
as it ends, its resident memory and the most it held (VmRSS, VmHWM). After
it closes, the folders it may write in are listed by the test.

Two settings, from the environment: LITE_MISSION opens that mission once
the splash lifts, as a tap on it in the mission list does (`start_mission`),
and LITE_GRAB names a folder to save both windows into as they end
(`QWidget.grab`). With a mission that has a scene, the report says what
Lite's twin drew.

How late the window's own timers ran while teleop flew is measured too: a
20 ms timer's gaps, the GUI thread's share of the one process, apart while
teleop is free and while it is held at a wall (`blocked`), where its ticks
cost most (docs/station-lite.md s6).
"""

import json
import os
from pathlib import Path
import sys
import time

LITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LITE))
import run_lite  # noqa: E402,I100

run_lite.set_path()

from PyQt5.QtCore import QTimer  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from station_lite import app as lite_app  # noqa: E402
from station_lite import stack as lite_stack  # noqa: E402

PUSH_S = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
CONTROL = sys.argv[2] if len(sys.argv) > 2 else None
MISSION = os.environ.get('LITE_MISSION')
GRAB = os.environ.get('LITE_GRAB')
SIZE = os.environ.get('LITE_SIZE')       # e.g. 1366x728: each window, before the grab
KEY = os.environ.get('LITE_KEY')         # a key held for the push, in place of a control
LISTEN = os.environ.get('LITE_LISTEN')   # press LISTEN on the mission's page, once open
GIVE_UP_S = 60.0
report = {'events': []}
kept = {}


def note(what):
    report['events'].append([round(time.monotonic() - T0, 3), what])


class KeptStack(lite_stack.Stack):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kept['stack'] = self


lite_stack.Stack = KeptStack


def keep_shell():
    from arm_station import station_app
    made = station_app.ShellController

    class KeptShell(made):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            kept['shell'] = self
    station_app.ShellController = KeptShell


def sockets():
    """Each open socket, as 'fd N: kind': tcp, udp, raw or unix (with its path, if named).

    The fd says where it came from: 0 to 2 are what the process was started
    with. Run from a Claude Code shell, stdin can be a unix socket into the
    session (2026-11-21, docs/station-lite.md s9), which is not Lite's.
    """
    inodes, fds = {}, {}
    for fd in os.listdir('/proc/self/fd'):
        try:
            target = os.readlink(f'/proc/self/fd/{fd}')
        except OSError:
            continue
        if target.startswith('socket:['):
            inodes[target[8:-1]] = None
            fds[target[8:-1]] = fd
    for kind in ('tcp', 'tcp6', 'udp', 'udp6', 'raw', 'raw6'):
        try:
            lines = Path(f'/proc/net/{kind}').read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            inode = line.split()[9]
            if inode in inodes:
                inodes[inode] = kind
    for line in Path('/proc/net/unix').read_text().splitlines()[1:]:
        parts = line.split()
        if parts[6] in inodes:
            inodes[parts[6]] = 'unix ' + (parts[7] if len(parts) > 7 else '(unnamed)')
    return sorted(f'fd {fds[inode]}: {kind}' for inode, kind in inodes.items())


def children():
    out = []
    for task in os.listdir('/proc/self/task'):
        text = Path(f'/proc/self/task/{task}/children').read_text().split()
        out += text
    return sorted(out)


def joints():
    return kept['stack'].arm.positions()


def probe(qt_app):
    from arm_station.control import scheme as sch
    state = {'phase': 'waiting', 'gaps': {'free': [], 'blocked': []}, 'last': None}

    def ready():
        shell = kept.get('shell')
        return shell is not None and all(w._stack.currentIndex() == 1 for w in shell.windows)

    def gap_timer():
        now = time.monotonic()
        if state['last'] is not None and state['phase'] == 'pushing':
            which = 'blocked' if kept['stack'].teleop.blocked else 'free'
            state['gaps'][which].append(now - state['last'])
        state['last'] = now

    ticker = QTimer()
    ticker.timeout.connect(gap_timer)
    ticker.start(20)
    state['ticker'] = ticker

    def step():
        now = time.monotonic() - T0
        panel = kept['shell'].ops_view.control_panel if 'shell' in kept else None
        if state['phase'] == 'waiting':
            if ready() and panel is not None and panel.mode and panel.widgets:
                note(f'ready, mode {panel.mode}')
                if MISSION:
                    from arm_station.missions.store import data_root, MissionStore
                    mission = MissionStore(data_root()).load(MISSION)
                    kept['shell'].ops_view.mission_panel.start_mission(mission)
                    note(f'opened {MISSION}')
                report['before'] = joints()
                if KEY:
                    state['window'] = window = kept['shell'].windows[0]
                    window.activateWindow()
                    QApplication.setActiveWindow(window)
                    QTest.keyPress(window.windowHandle(), qt_key(KEY))
                    report['pushed'] = ['key', KEY]
                    state['label'] = None
                else:
                    pushed = control(panel)
                    report['pushed'] = [pushed.control.label, list(pushed.control.semantics)]
                    state['label'] = pushed.control.label
                    hold(pushed, 1.0)
                state['phase'] = 'pushing'
                state['until'] = now + PUSH_S
                state['mid'] = now + PUSH_S / 2
            elif now > GIVE_UP_S:
                note('never ready')
                qt_app.quit()
                return
        elif state['phase'] == 'pushing':
            # Found again each time: a change of mode builds the panel anew.
            now_widget = control(panel, state['label']) if state['label'] else None
            if now_widget is not None:
                hold(now_widget, 1.0)
            if KEY and 'held_keys' not in report:
                report['held_keys'] = sorted(kept['shell'].lite_keyboard.held)
            if LISTEN and 'listen' not in state and now >= state['mid']:
                from PyQt5.QtWidgets import QPushButton
                shell = kept['shell']
                buttons = [b for w in shell.windows for b in w.findChildren(QPushButton)
                           if b.objectName() == 'missionSpeakButton' and b.isVisible()]
                state['listen'] = True
                report['listen'] = {'buttons': len(buttons)}
                if buttons:
                    buttons[0].click()
            if LISTEN and state.get('listen') and 'busy' not in report.get('listen', {}):
                voice = kept['stack'].sound._voice
                if voice.read:
                    report['listen'].update(busy=voice.busy, read=voice.read)
            if 'sockets' not in report and now >= state['mid']:
                report['sockets'] = sockets()
                report['children'] = children()
                report['heard_joy'] = kept['stack'].supervisor._last_joy is not None
            if now >= state['until']:
                if now_widget is not None:
                    hold(now_widget, 0.0)
                if KEY:
                    QTest.keyRelease(state['window'].windowHandle(), qt_key(KEY))
                report['mode_at_end'] = panel.mode
                note('let go')
                state['phase'] = 'settling'
                state['until'] = now + 0.5
        elif state['phase'] == 'settling' and now >= state['until']:
            report['after'] = joints()
            stack = kept['stack']
            world = stack.scene.world
            shell = kept['shell']
            from PyQt5.QtWidgets import QWidget
            # The trailer's own controls, named here, not taken from laptop.py:
            # a name dropped there must still be seen showing here.
            trailer_only = ('cameraRestart', 'cameraGroup', 'shutdownButton', 'blockCode')
            named = [w for win in shell.windows for w in win.findChildren(QWidget)
                     if w.objectName() in trailer_only]
            box = shell.ops_view.control_panel.mode_box
            report['laptop'] = {
                'windows': len(shell.windows),
                'named': sorted({w.objectName() for w in named}),
                'named_showing': sorted({w.objectName() for w in named if w.isVisible()}),
                'flashlight_showing': shell.ops_view.control_panel.flashlight.isVisible(),
                'controls_showing': shell.ops_view.control_panel.isVisible(),
                'tiles': sorted(shell.cameras_view.panel._tiles),
                'cameras_panel_showing': shell.cameras_view.panel.isVisible(),
                'cameras_side_width': shell.cameras_view.width(),
                'path_tab_showing': shell.cameras_view.path_tab.isVisible(),
                'mission_tabs': [
                    tabs.tabText(i) for tabs in [shell.ops_view.mission_panel.select_view.tab_bar]
                    for i in range(tabs.count())],
                'mission_tabs_showing':
                    shell.ops_view.mission_panel.select_view.tab_bar.isVisible(),
                'options': [a.text() for a in
                            shell.ops_view.mission_panel.select_view.options_menu.actions()
                            if a.text()],
                'modes': [box.itemText(i) for i in range(box.count())],
                'maximized': all(w.isMaximized() for w in shell.windows)}
            report['twin'] = {
                'scene': world.scene.name if world is not None else None,
                'running': stack.sim_cameras.running,
                'watched': stack.sim_cameras.watched(),
                'pictures': stack.sim_cameras.drawn,
                'drawing_s': round(stack.sim_cameras.draw_s, 3)}
            # What the ARM VIEW draws, drawer out as CHOOSE A MISSION puts it.
            shell.ops_view.arm_panel.set_retracted(False)
            qt_app.processEvents()
            body = shell.ops_view.arm_panel.body
            items, _points, _texts = body.scene()
            report['arm_view'] = {
                'items': len(items),
                'scene_items': len(body._scene_items),
                'object_bodies': sum(1 for (topic, ns, _i), _m in body._source.snapshot()[3]
                                     if (topic, ns) == ('/station/objects/markers', 'objects')),
                'enclosure_markers': sum(1 for (topic, _ns, _i), _m in body._source.snapshot()[3]
                                         if topic == '/enclosure_markers')}
            if SIZE:            # the panel measured at the size asked for (after 'maximized')
                for window in shell.windows:
                    window.showNormal()
                    window.resize(*(int(v) for v in SIZE.split('x')))
                qt_app.processEvents()
                qt_app.processEvents()
            panel = shell.ops_view.control_panel
            report['caps'] = {
                'mode': panel.mode, 'collapsed': panel.collapsed,
                'shown': sorted(label.text() for caps in panel.lite_caps
                                for _where, label in caps.labels if label.isVisible()),
                'panel_height': panel.height(),
                'arm_view_height': shell.ops_view.split.height(),
                'content_needs': [panel.scroll.widget().minimumSizeHint().width(),
                                  panel.scroll.widget().minimumSizeHint().height()],
                'viewport': [panel.scroll.viewport().width(), panel.scroll.viewport().height()],
                'scroll_bars': [panel.scroll.horizontalScrollBar().isVisible(),
                                panel.scroll.verticalScrollBar().isVisible()]}
            if GRAB:
                for i, window in enumerate(kept['shell'].windows):
                    if SIZE:
                        window.showNormal()
                        window.resize(*(int(v) for v in SIZE.split('x')))
                    window.grab().save(f'{GRAB}/window_{i}.png')
            report['memory_kb'] = {
                line.split(':')[0]: int(line.split()[1])
                for line in Path('/proc/self/status').read_text().splitlines()
                if line.startswith(('VmHWM', 'VmRSS'))}
            report['gui_gap_ms'] = {}
            for which, gaps in state['gaps'].items():
                gaps = sorted(gaps)
                if gaps:
                    report['gui_gap_ms'][which] = {
                        'n': len(gaps), 'median': round(gaps[len(gaps) // 2] * 1000, 1),
                        'p95': round(gaps[int(len(gaps) * 0.95)] * 1000, 1),
                        'max': round(gaps[-1] * 1000, 1)}
            note('quit')
            qt_app.quit()
            return
        QTimer.singleShot(50, step)

    def qt_key(char):
        from station_lite.keyboard import QT_KEYS
        return next(k for k, c in QT_KEYS.items() if c == char)

    def control(panel, label=None):
        if label is None and CONTROL is None:
            found = [w for w in panel.widgets if w.control.kind == sch.KIND_JOYSTICK]
        else:
            found = [w for w in panel.widgets if w.control.label == (label or CONTROL)]
        return found[0] if found else None

    def hold(widget, value):
        if widget.control.kind == sch.KIND_JOYSTICK:
            widget.set_value(0.0, value)
        else:
            widget.set_value(value)

    QTimer.singleShot(0, step)


real_exec = QApplication.exec_


def exec_and_probe(self):
    note('window up')
    probe(self)
    return real_exec()     # static in PyQt5: no self


QApplication.exec_ = exec_and_probe

if __name__ == '__main__':
    T0 = time.monotonic()
    keep_shell()
    code = lite_app.main([])
    report['exit'] = code
    report['tool'] = kept['stack'].tool if 'stack' in kept else None
    report['rclpy'] = sys.modules['rclpy'].__file__
    report['PyKDL'] = sys.modules['PyKDL'].__file__
    report['ros_on_path'] = [p for p in sys.path if '/opt/ros' in p]
    print('LITE_DRIVE ' + json.dumps(report))
