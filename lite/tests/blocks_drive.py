#!/usr/bin/env python3
"""
Run Station Lite whole, make a block program in BLOCK CODE and run it, and say what happened.

    QT_QPA_PLATFORM=offscreen python3 blocks_drive.py

test_blocks_runs.py runs this in a process of its own, as test_lite_runs.py
runs lite_drive.py. Once the splash lifts, BLOCK CODE in the mission pane's
title row is pressed, the program below is made through the blocks' own
fields (a palette block clicked adds it at the end), and RUN is pressed:

    move down 1 square
    repeat 2 times: move left 1 square
    close the gripper
    wait 0.5 seconds
    move up 1 square

Not "move up" from HOME first: there, as teleop holds the gripper's angle
going straight up, joint3 meets its velocity limit and teleop gives the
angle up a little at a time ("giving up wrist angle to keep moving"), and
in 5 of 10 runs of a first version the arm slowed until the block's stall
rule ended it (docs/station-lite.md s9, 2026-11-28).

What the report holds: the tool's place (tcp) before and after, from the
engine's own World; each line the pane said, in turn; which blocks lit up,
in turn; whether the station's BLOCK CODE switch was on, the pane and the
mission pane shown, and CONTROLS folded; and the same after MISSIONS. With
LITE_GRAB, a picture of the window as the program ends.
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
from PyQt5.QtWidgets import QApplication  # noqa: E402

from station_lite import app as lite_app  # noqa: E402
from station_lite import stack as lite_stack  # noqa: E402

GRAB = os.environ.get('LITE_GRAB')
GIVE_UP_S = 90.0
report = {'said': [], 'lit': []}
kept = {}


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


def make_program(pane):
    """The program above, through the palette and each block's fields."""
    def click(kind):
        block = next(b for b in pane.palette_blocks if b.kind == kind)
        block.clicked.emit(kind)
        return pane.script.blocks()[-1]

    def choose(widget, name, value):
        field = next(f for f in widget.fields if f.name == name)
        box = field.widget
        if hasattr(box, 'setText'):
            box.setText(str(value))
        else:
            box.setCurrentIndex(box.findData(value))
            box.activated.emit(box.currentIndex())
    down = click('move')
    choose(down, 'direction', 'down')
    choose(down, 'squares', 1)
    loop = click('repeat')
    choose(loop, 'times', 2)
    pane.add('move', loop.inner, 0)
    left = loop.inner.blocks()[0]
    choose(left, 'direction', 'left')
    choose(left, 'squares', 1)
    grip = click('gripper')
    choose(grip, 'to', 'close')
    wait = click('wait')
    choose(wait, 'seconds', 0.5)
    up = click('move')
    choose(up, 'direction', 'up')
    choose(up, 'squares', 1)


def probe(qt_app):
    state = {'phase': 'waiting', 'started': time.monotonic()}

    def where():
        tool = kept['stack'].blocks.world().tool
        return [round(v, 4) for v in tool] if tool is not None else None

    def step():
        shell = kept.get('shell')
        if time.monotonic() - state['started'] > GIVE_UP_S:
            report['gave_up'] = state['phase']
            qt_app.quit()
            return
        if state['phase'] == 'waiting':
            ready = shell is not None and all(w._stack.currentIndex() == 1 for w in shell.windows)
            if ready and getattr(shell, 'lite_blocks', None) is not None \
                    and shell.ops_view.control_panel.mode:
                pane = shell.lite_blocks
                pane.open_button.click()
                make_program(pane)
                state['phase'] = 'opened'
                state['until'] = time.monotonic() + 1.0
        elif state['phase'] == 'opened' and time.monotonic() >= state['until']:
            pane = shell.lite_blocks
            switch = lite_app.BLOCK_CODE_SWITCH[-1]
            report['open'] = {'switch_on': switch.on, 'pane': pane.isVisible(),
                              'missions': shell.ops_view.mission_panel.isVisible(),
                              'controls_folded': shell.ops_view.control_panel.collapsed,
                              'ready': kept['stack'].blocks.report()['ready'],
                              'program': pane.program}
            report['before'] = where()
            pane.run_button.click()
            state['phase'] = 'running'
            state['until'] = time.monotonic() + 0.5
        elif state['phase'] == 'running':
            pane = shell.lite_blocks
            said = pane.said.text()
            if said and (not report['said'] or report['said'][-1] != said):
                report['said'].append(said)
            lit = [w.ident for w in pane.widgets() if w.property('running')]
            if lit and (not report['lit'] or report['lit'][-1] != lit[0]):
                report['lit'].append(lit[0])
            engine = kept['stack'].blocks.report()
            if time.monotonic() >= state['until'] and not engine['running']:
                report['after'] = where()
                report['result'] = {'said': engine['said'], 'ok': engine['ok']}
                report['idents'] = [w.ident for w in pane.widgets()]
                if GRAB:
                    shell.windows[0].showNormal()
                    shell.windows[0].resize(1366, 728)
                    qt_app.processEvents()
                    shell.windows[0].grab().save(f'{GRAB}/blocks.png')
                pane.back_button.click()
                qt_app.processEvents()
                switch = lite_app.BLOCK_CODE_SWITCH[-1]
                report['back'] = {'switch_on': switch.on, 'pane': pane.isVisible(),
                                  'missions': shell.ops_view.mission_panel.isVisible(),
                                  'controls_folded': shell.ops_view.control_panel.collapsed}
                report['saved'] = json.loads(
                    (Path(os.environ['STATION_LITE_HOME']) / 'block_program.json').read_text())
                qt_app.quit()
                return
        QTimer.singleShot(50, step)

    QTimer.singleShot(50, step)


real_exec = QApplication.exec_


def exec_and_probe(self):
    probe(self)
    return real_exec()


QApplication.exec_ = exec_and_probe

if __name__ == '__main__':
    keep_shell()
    report['exit'] = lite_app.main([])
    print('BLOCKS_DRIVE ' + json.dumps(report))
