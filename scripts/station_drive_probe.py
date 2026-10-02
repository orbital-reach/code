#!/usr/bin/env python3
"""
Drive the arm gently from the REAL station GUI, and time the GUI while it does.

    scripts/station_drive_probe.sh      # brings up everything else, runs this

This runs arm_station's own main() - every window, the camera views, the arm
view - and adds three things, nothing else:

  1. It moves the panel's real stick and slider widgets, by calling their
     set_value(), which is exactly what their mouse handlers call. So /joy
     comes from the panel's own 20 Hz Qt timer on the GUI's main thread, as it
     does under a finger.
  2. It timestamps every call of that timer (ControlPanel.tick). A gap there
     is a /joy message that was never sent on time.
  3. A 10 ms watchdog timer on the same thread, whose lateness is how long the
     GUI thread was too busy to answer.

WHY. The operator found the real arm jittery when driven from the panel, and
smooth from the keyboard. cartesian_teleop treats /joy older than 0.2 s as the
controls released, so a GUI thread that stalls longer than that would stop
the arm and lurch it back into motion.

SAFETY. Gentle by construction: 30% deflection, 1.5 s holds, each move
followed by its opposite, so the tip goes a couple of centimetres and comes
back. It never touches STOP, Go home, the walls switch or the hand controls.
If any joint moves more than MAX_DRIFT_DEG from where it started, or comes
within LIMIT_MARGIN_DEG of its stop, every control is released and the run
ends. A hard deadline does the same.
"""
import math
import sys
import threading
import time

DEFLECTION = 0.3
HOLD_S = 1.5
REST_S = 1.5
CYCLES = 3
# Stop if any joint moves further than this from where driving began. Not
# tighter: near the base's vertical axis a 1.5 cm sideways tip move needs a
# large base rotation - 10 deg tripped in 1.1 s on the mock rehearsal.
MAX_DRIFT_DEG = 25.0
# ...or comes this close to its firmware stop (mycobot_bridge's table).
LIMIT_MARGIN_DEG = 15.0
LIMITS_DEG = [(-168.0, 168.0), (-140.0, 140.0), (-150.0, 150.0),
              (-150.0, 150.0), (-155.0, 160.0), (-180.0, 180.0)]
DEADLINE_S = 240.0
SETTLE_AFTER_READY_S = 5.0
WATCHDOG_MS = 10

ticks = []          # monotonic time of every ControlPanel.tick
watchdog = []       # lateness, ms, of every watchdog firing
events = []         # (monotonic time, text) - what the driver did, and when
joints = {'start': None, 'now': None, 'names': None, 'max_drift': 0.0}


def log(text):
    """Record and print one driver event."""
    events.append((time.monotonic(), text))
    print('[probe %.2f] %s' % (time.monotonic(), text), flush=True)


def stats(xs):
    """Compact distribution string."""
    if not xs:
        return 'none'
    s = sorted(xs)

    def q(p):
        return s[int(round(p * (len(s) - 1)))]
    return ('n=%d  p50 %.1f  p90 %.1f  p99 %.1f  max %.1f'
            % (len(s), q(0.5), q(0.9), q(0.99), s[-1]))


def watch_joints():
    """Follow /joint_states in a thread of its own, for the drift guard."""
    import rclpy
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import JointState

    node = rclpy.create_node('station_drive_probe_watch')

    def on_state(msg):
        joints['names'] = list(msg.name)
        joints['now'] = list(msg.position)

    node.create_subscription(JointState, '/joint_states', on_state,
                             qos_profile_sensor_data)
    executor = SingleThreadedExecutor()
    executor.add_node(node)

    def spin():
        try:
            executor.spin()
        except Exception:                       # noqa: BLE001 - at shutdown
            pass
    threading.Thread(target=spin, daemon=True).start()


def drift_deg():
    """Largest joint drift since driving began, in degrees, or None."""
    if joints['start'] is None or joints['now'] is None:
        return None
    return max(abs(math.degrees(a - b))
               for a, b in zip(joints['now'], joints['start']))


def near_limit():
    """Describe the first joint within LIMIT_MARGIN_DEG of a stop, or ''."""
    if joints['now'] is None:
        return ''
    for i, (pos, (lo, hi)) in enumerate(zip(joints['now'], LIMITS_DEG), 1):
        deg = math.degrees(pos)
        if deg < lo + LIMIT_MARGIN_DEG or deg > hi - LIMIT_MARGIN_DEG:
            return 'joint%d at %.1f deg, within %.0f of its stop' % (
                i, deg, LIMIT_MARGIN_DEG)
    return ''


def plan(move, lift):
    """The moves: (seconds, what to do, description)."""
    steps = []
    for _ in range(CYCLES):
        for x, y, what in ((-DEFLECTION, 0.0, 'Move: left'),
                           (DEFLECTION, 0.0, 'Move: right'),
                           (0.0, DEFLECTION, 'Move: forward'),
                           (0.0, -DEFLECTION, 'Move: back')):
            steps.append((HOLD_S, lambda x=x, y=y: move.set_value(x, y), what))
            steps.append((REST_S, move.release, 'release'))
        if lift is not None:
            for v, what in ((DEFLECTION, 'Up and down: up'),
                            (-DEFLECTION, 'Up and down: down')):
                steps.append((HOLD_S, lambda v=v: lift.set_value(v), what))
                steps.append((REST_S, lift.release, 'release'))
    return steps


def main():
    """Patch in the instruments, then run the station's own main()."""
    from PyQt5.QtCore import QTimer
    from PyQt5.QtWidgets import QApplication

    from arm_station import station_app
    from arm_station.ui import control_panel, controls, shell

    real_tick = control_panel.ControlPanel.tick

    def timed_tick(self):
        ticks.append(time.monotonic())
        real_tick(self)
    control_panel.ControlPanel.tick = timed_tick

    state = {'shell': None, 'ready_at': None, 'steps': None, 'step': 0,
             'step_end': None, 'started': time.monotonic(), 'last': None,
             'finished': False, 'said_waiting': False}

    real_init = shell.ShellController.__init__
    real_set_ready = shell.ShellController.set_ready

    def set_ready(self, ready):
        if ready and state['ready_at'] is None:
            state['ready_at'] = time.monotonic()
            log('station READY')
        real_set_ready(self, ready)
    shell.ShellController.set_ready = set_ready

    def finish(reason):
        if state['finished']:
            return
        state['finished'] = True
        panel = state['shell'].ops_view.control_panel
        panel.release_all()
        log('finished: %s' % reason)
        QTimer.singleShot(int(REST_S * 1000), report_and_quit)

    def report_and_quit():
        gaps = [(b - a) * 1000.0 for a, b in zip(ticks, ticks[1:])]
        print('\n==== GUI THREAD ====', flush=True)
        print('panel tick (the /joy send) intervals, ms: %s' % stats(gaps))
        print('  intervals over 100 ms: %d, over 200 ms (teleop stops): %d'
              % (sum(g > 100 for g in gaps), sum(g > 200 for g in gaps)))
        print('watchdog lateness, ms (%d ms timer): %s'
              % (WATCHDOG_MS, stats(watchdog)))
        print('  late by over 50 ms: %d, over 150 ms: %d'
              % (sum(w > 50 for w in watchdog), sum(w > 150 for w in watchdog)))
        worst = sorted(((g, t) for g, t in zip(gaps, ticks[1:])),
                       reverse=True)[:5]
        t0 = state['started']
        print('  worst tick gaps (ms at s since start): %s' % ', '.join(
            '%.0f@%.1f' % (g, t - t0) for g, t in worst))
        print('joint drift: largest during the run %.1f deg, at the end %s deg'
              % (joints['max_drift'], '%.1f' % drift_deg()
                 if drift_deg() is not None else 'unknown'))
        sys.stdout.flush()
        QApplication.instance().quit()

    def drive():
        """One driver step; called every 20 ms on the GUI thread."""
        now = time.monotonic()
        if state['finished']:
            return
        if now - state['started'] > DEADLINE_S:
            finish('deadline')
            return
        if state['last'] is not None:
            watchdog.append((now - state['last']) * 1000.0 - WATCHDOG_MS)
        state['last'] = now
        if state['steps'] is None:
            if state['ready_at'] is None or \
                    now - state['ready_at'] < SETTLE_AFTER_READY_S:
                return
            panel = state['shell'].ops_view.control_panel
            sticks = [w for w in panel.widgets
                      if isinstance(w, controls.VirtualJoystick)]
            sliders = [w for w in panel.widgets
                       if isinstance(w, controls.VirtualSlider)]
            move = next((w for w in sticks
                         if tuple(w.semantics) == ('linear_y', 'linear_x')),
                        None)
            lift = next((w for w in sliders
                         if getattr(w, 'semantic_name', '') == 'linear_z'),
                        None)
            if move is None:
                if not state['said_waiting']:
                    state['said_waiting'] = True
                    log('no Move stick on the panel (mode %r) - waiting'
                        % panel.mode)
                return
            if joints['now'] is None:
                return
            joints['start'] = list(joints['now'])
            state['steps'] = plan(move, lift)
            log('driving: %d steps, mode %s' % (len(state['steps']),
                                                 panel.mode))
            state['step_end'] = now
        d = drift_deg()
        if d is not None:
            joints['max_drift'] = max(joints['max_drift'], d)
        if d is not None and d > MAX_DRIFT_DEG:
            finish('a joint drifted %.1f deg - released everything' % d)
            state['steps'] = []
            return
        near = near_limit()
        if near:
            finish('%s - released everything' % near)
            state['steps'] = []
            return
        if now >= state['step_end']:
            if state['step'] >= len(state['steps']):
                if state['steps']:
                    state['steps'] = []
                    finish('all moves done')
                return
            seconds, action, what = state['steps'][state['step']]
            action()
            log(what)
            state['step'] += 1
            state['step_end'] = now + seconds

    def init(self, *a, **kw):
        real_init(self, *a, **kw)
        state['shell'] = self
        timer = QTimer()
        timer.timeout.connect(drive)
        timer.start(WATCHDOG_MS)
        state['timer'] = timer                       # keep it alive
        QTimer.singleShot(3000, watch_joints)        # after the bridge's init
    shell.ShellController.__init__ = init

    return station_app.main([])


if __name__ == '__main__':
    sys.exit(main())
