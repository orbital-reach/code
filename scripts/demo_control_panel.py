#!/usr/bin/env python3
"""P3's demo: drive the arm entirely from the on-screen control panel.

Unlike `arm_station/test/test_p2_demo.py`, this cannot be a unit test - it
needs a live arm to drive, so it is a script you run against a running stack:

    scripts/run_robot.sh rviz:=false keyboard:=false &
    python3 scripts/demo_control_panel.py

It runs the GUI offscreen, so no display is needed. It asserts the whole
round trip: the panel learns the arm's mode from the latched topic, an
on-screen stick actually moves joints, releasing it stops them, STOP lights
only once the arm confirms the halt, and the mode dropdown does not relayout
until the arm agrees.

`keyboard:=false` matters - with keyboard_teleop also publishing /joy, this
would not be proving the panel drove anything.
"""
import os, time
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import QTimer
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui.control_panel import ControlPanel
from arm_station.ros.bridge import StationBridge

app = QApplication([])
contract = JoyContract.load()
scheme = sch.load(contract=contract)
panel = ControlPanel(contract, scheme)

bridge = StationBridge(node_name='p3_demo_station')
bridge.mode_changed.connect(panel.set_mode)
bridge.halted_changed.connect(lambda v: panel.set_state('halted', v))
bridge.enclosure_changed.connect(lambda v: panel.set_state('enclosure', v))
panel.mode_requested.connect(bridge.request_mode)
panel.joy_ready.connect(bridge.publish_joy)
bridge.start()

timer = QTimer(); timer.timeout.connect(panel.tick); timer.start(50)   # 20 Hz

watcher = Node('p3_demo_watcher')
states = []
watcher.create_subscription(JointState, '/joint_states', states.append, 10)

def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        rclpy.spin_once(watcher, timeout_sec=0.02)
        app.processEvents()

ok = lambda m: print(f'  OK  {m}')
pump(3.0)
assert panel.mode == 'CARTESIAN', f'panel never learned the mode: {panel.mode}'
ok(f'panel learned the arm is in {panel.mode} from the latched topic')
assert panel.widgets, 'no controls drawn'
ok(f'{len(panel.widgets)} controls drawn for {panel.mode}')

# --- drive it with the on-screen stick ----------------------------------
before = list(states[-1].position)
stick = [w for w in panel.widgets if w.control.kind == sch.KIND_JOYSTICK][0]
stick.set_value(0.0, 1.0)              # push "Move" forward
pump(2.5)
stick.release()
pump(0.5)
after = list(states[-1].position)
moved = max(abs(a - b) for a, b in zip(before, after))
assert moved > 0.01, f'the arm did not move: max joint delta {moved:.5f} rad'
ok(f'on-screen stick moved the arm: max joint delta {moved:.4f} rad')

# --- and it stops when released -----------------------------------------
settled = list(states[-1].position)
pump(1.5)
drift = max(abs(a - b) for a, b in zip(settled, list(states[-1].position)))
assert drift < 0.005, f'the arm kept moving after release: {drift:.5f} rad'
ok(f'releasing stopped it: {drift:.5f} rad of drift over 1.5 s')

# --- STOP lights only when the arm agrees --------------------------------
stop = [w for w in panel.widgets if getattr(w.control, 'semantic', '') == 'halt'][0]
assert stop.lit is False
stop.press(); pump(1.5)
assert stop.lit is True, 'STOP never lit - the arm did not confirm the halt'
ok('STOP pressed -> /arm_teleop/halted came back -> the switch lit')
stop.press(); pump(1.5)
assert stop.lit is False
ok('pressed again -> halt released, switch dark')

# --- the mode dropdown asks, and follows ---------------------------------
panel._on_mode_picked(panel.mode_box.findData('HEAD'))
assert panel.mode == 'CARTESIAN', 'panel relayouted before the arm agreed'
ok('picking HEAD did not relayout yet - the panel waits for the arm')
pump(2.0)
assert panel.mode == 'HEAD', f'the arm never confirmed HEAD (still {panel.mode})'
ok(f'arm confirmed HEAD -> panel relayouted to {len(panel.widgets)} controls')

panel.release_all(); pump(0.3)
timer.stop(); watcher.destroy_node(); bridge.stop()
print('\nP3 DEMO PASSED')
