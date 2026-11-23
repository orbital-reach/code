#!/usr/bin/env python3
"""
Finish Block Tower Training in Station Lite through its GUI, in assisted mode. JSON out.

    QT_QPA_PLATFORM=offscreen python3 tower_drive.py

Lite starts as lite_drive.py starts it. Once the splash lifts, the mission is
opened as a tap on it opens it, and the arm is flown as a child flies it in
Lite, from the KEYBOARD (keyboard.py), by Qt key events on the window: the
mission's six waypoints in turn (red block, pad, green block, red block,
blue block, green block). The station's assisted mode only takes the arm
OVER a waypoint (GO TO; "the child picks up and puts down by hand",
docs/assisted-mode.md), so each step is: hold W until teleop's leg has
arrived over the thing; let go, and hold W again, which now goes straight
down the tool, until the jaws are at the block, or just over what it is to
be put on; hold V to close or R to open; hold S to lift; X for the next
waypoint. "At the block" is read off the twin's grasp point and the scene,
where a child would judge it by eye.

First, X and then Z (next, previous): the mission's plan reaches teleop before the
scene's things do (docs/station-lite.md s9), and its first leg is planned
again only by those, or by moving the arm. A child would see "cannot get to
red_block" and press them.

How it went is read off the scene itself (Lite's scene player): what each
step left held, where each block rests, and whether the goal is met.
"""

import json
import os
import sys
import time

import lite_drive as drive
from PyQt5.QtCore import QTimer

STEPS = (('red_block', 'Close'), ('pad', 'Open'), ('green_block', 'Close'),
         ('red_block', 'Open'), ('blue_block', 'Close'), ('green_block', 'Open'))
HAND_KEYS = {'Close': 'v', 'Open': 'r'}
LEG_TIMEOUT_S = 60.0
LOWER_TIMEOUT_S = 20.0
LIFT_S = 2.0
# How far over a block's centre the jaws stop to grip it, and over what a
# block is put down on, m: inside the rules' 45 mm along the tool
# (sim_scenes.GRAB_TOLERANCE_Z), and clear of the top it will drop onto.
GRIP_ABOVE = 0.0
DROP_CLEAR = 0.006
report = drive.report
kept = drive.kept


def key(char, down):
    """A key pressed or let go on the station's window, as Qt delivers a real one."""
    from PyQt5.QtTest import QTest
    from station_lite.keyboard import QT_KEYS
    code = next(k for k, c in QT_KEYS.items() if c == char)
    handle = kept['shell'].windows[0].windowHandle()
    (QTest.keyPress if down else QTest.keyRelease)(handle, code)


def tap(char):
    key(char, True)
    key(char, False)


def where_to_stop(world, target, hand):
    """The grasp point's height to stop at, for a grip or a drop onto `target`."""
    if hand == 'Close':
        return world.blocks[target].pose[2, 3] + GRIP_ABOVE
    if target in world.blocks:
        top = world.blocks[target].top
    else:
        pad = next(p for p in world.scene.platforms if p.name == target)
        top = pad.z + pad.height
    held = world.held.thing.height if world.held is not None else 0.03
    return top + held / 2.0 + DROP_CLEAR


def script():
    """A generator: each yield is how long to wait, or a function to wait for."""
    def ready():
        shell = kept.get('shell')
        return shell is not None and all(w._stack.currentIndex() == 1 for w in shell.windows)
    yield ready
    drive.note('ready')
    from arm_station.missions.store import data_root, MissionStore
    mission = MissionStore(data_root()).load('block_tower')
    kept['shell'].ops_view.mission_panel.start_mission(mission)
    drive.note('opened block_tower')
    window = kept['shell'].windows[0]
    window.activateWindow()
    from PyQt5.QtWidgets import QApplication
    QApplication.setActiveWindow(window)
    yield 1.5
    stack = kept['stack']
    for char in ('x', 'z'):
        tap(char)
        yield 0.6
    world = stack.scene.world
    report['steps'] = []
    for index, (target, hand) in enumerate(STEPS):
        began = time.monotonic()
        key('w', True)

        def arrived():
            leg = stack.teleop.assist_leg
            return (leg is not None and leg.arrived) or time.monotonic() - began > LEG_TIMEOUT_S
        yield arrived
        key('w', False)
        leg = stack.teleop.assist_leg
        yield 0.3
        stop_z = where_to_stop(world, target, hand)
        lowered = time.monotonic()

        key('w', True)

        def low_enough():
            tcp, _gap = stack.scene.tcp_and_gap()
            return (tcp is not None and tcp[2, 3] <= stop_z) or stack.teleop.blocked \
                or time.monotonic() - lowered > LOWER_TIMEOUT_S
        yield low_enough
        key('w', False)
        yield 0.3
        key(HAND_KEYS[hand], True)
        yield 1.5
        key(HAND_KEYS[hand], False)
        yield 0.8
        key('s', True)
        yield LIFT_S
        key('s', False)
        yield 0.5
        report['steps'].append({
            'target': target, 'hand': hand,
            'arrived': bool(leg is not None and leg.arrived),
            'seconds': round(time.monotonic() - began, 1),
            'held': world.held.thing.name if world.held is not None else None,
            'rests': {n: b.support for n, b in world.blocks.items()},
            'goal_met': world.goal_met})
        drive.note(f'step {index + 1}: {target} {hand}')
        if index + 1 < len(STEPS):
            tap('x')
            yield 0.8
    report['goal_met'] = world.goal_met
    used = os.times()
    report['cpu'] = {'seconds': round(used.user + used.system, 1),
                     'wall': round(time.monotonic() - drive.T0, 1)}
    report['twin'] = {'pictures': stack.sim_cameras.drawn,
                      'drawing_s': round(stack.sim_cameras.draw_s, 2)}
    if drive.GRAB:
        for i, window in enumerate(kept['shell'].windows):
            window.grab().save(f'{drive.GRAB}/tower_window_{i}.png')
        body = kept['shell'].ops_view.arm_body
        body.resize(640, 480)
        body.grab().save(f'{drive.GRAB}/tower_arm_view.png')
    drive.note('quit')


def probe(qt_app):
    steps = script()
    pending = {'wait': None, 'until': 0.0}

    def advance():
        try:
            while True:
                wait = pending['wait']
                if callable(wait):
                    if not wait():
                        break
                elif time.monotonic() < pending['until']:
                    break
                item = next(steps)
                pending['wait'] = item if callable(item) else None
                pending['until'] = time.monotonic() + (0.0 if callable(item) else float(item))
        except StopIteration:
            qt_app.quit()
            return
        except Exception as error:      # noqa: BLE001 - said in the report, then out
            report['error'] = repr(error)
            qt_app.quit()
            return
        QTimer.singleShot(50, advance)

    QTimer.singleShot(0, advance)


drive.probe = probe

if __name__ == '__main__':
    drive.T0 = time.monotonic()
    drive.keep_shell()
    code = drive.lite_app.main([])
    report['exit'] = code
    print('TOWER_DRIVE ' + json.dumps(report))
    sys.exit(0)
