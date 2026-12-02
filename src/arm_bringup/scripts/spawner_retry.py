#!/usr/bin/env python3
"""
Run controller_manager's spawner, and run it again if it fails.

control.launch.xml starts every controller through this. It passes its
arguments to the real spawner unchanged, and when that spawner fails it
asks the controller manager what state the controllers are in: if they
are already active it is done, and otherwise it runs the spawner again,
up to ATTEMPTS times in all.

Why (2026-12-02, docs/station-gui-testing.md s4, "A tool change left
the arm on the screen frozen"): at 00:32 a TOOL change restarted the
arm's stack, and the controller manager loaded joint_state_broadcaster
but logged (the whole line is in the doc):

    failed to send response to /controller_manager/load_controller (timeout)

The spawner waited its 40 s, asked again, was told the controller was
already loaded, and quit with `Failed loading controller
joint_state_broadcaster`, leaving it loaded and never activated. With
no /joint_states the supervisor held the station's splash until the
stack was stopped 23 minutes later. The spawner (ros2_control 4.48.0)
does not look before its retry; a second spawner does
(`Controller already loaded, skipping load_controller`).

What a second spawner does from each state, measured 2026-12-02 against
the real ros2_control_node on a private domain: not loaded, unconfigured
or inactive, it activates the controller and exits 0; already active,
it exits 1 with `Failed to configure controller` and the controller
stays active. Hence the look at the states before each run after the
first.
"""

import signal
import subprocess
import sys
import time

ATTEMPTS = 3          # spawner runs in all, the first included
PAUSE_S = 2.0         # between a failed run and the next
CHECK_TIMEOUT_S = 5.0  # each of: finding list_controllers, its answer


def spawner_path():
    """Return the real spawner, as `ros2 run controller_manager spawner` finds it."""
    from ament_index_python.packages import get_package_prefix
    return f"{get_package_prefix('controller_manager')}/lib/controller_manager/spawner"


def wanted(args):
    """
    Return the controllers named, and the state the spawner leaves them in.

    The names are the arguments before the first option, which is how
    every launch line here writes them. Returns ([], None) when there is
    nothing to check, which makes every failure a reason to run again.
    """
    names = []
    for arg in args:
        if arg.startswith('-'):
            break
        names.append(arg)
    if '--load-only' in args:
        state = 'unconfigured'
    elif '--inactive' in args:
        state = 'inactive'
    else:
        state = 'active'
    return names, (state if names else None)


def manager_name(args, node_namespace='/'):
    """Return the controller manager the spawner talks to, resolved as it does."""
    name = 'controller_manager'
    for flag in ('-c', '--controller-manager'):
        if flag in args[:-1]:
            name = args[args.index(flag) + 1]
    if name.startswith('/'):
        return name
    if node_namespace and node_namespace != '/':
        return f'{node_namespace}/{name}'
    return f'/{name}'


def controller_states(args):
    """
    Return {name: state} from the controller manager, or None with no answer.

    A list_controllers reply can be lost the same way the load reply was;
    the helper asks up to three times, and no answer at all means "run the
    spawner again", which is the safe way to be wrong.
    """
    import rclpy
    from controller_manager.controller_manager_services import list_controllers
    node = rclpy.create_node('spawner_retry_check')
    try:
        reply = list_controllers(node, manager_name(args, node.get_namespace()),
                                 CHECK_TIMEOUT_S, CHECK_TIMEOUT_S)
        return {c.name: c.state for c in reply.controller}
    except Exception:  # noqa: BLE001 - any failure is "unknown"
        return None
    finally:
        node.destroy_node()


def make_log(names):
    """Return the logger these lines go to, named after the first controller."""
    from rclpy.logging import get_logger
    return get_logger(f'spawner_retry_{names[0] if names else "none"}')


class Runner:
    """Runs the spawner as a child, and passes a stop signal on to it."""

    def __init__(self):
        self.child = None
        self.stopping = False

    def on_signal(self, signum, _frame):
        self.stopping = True
        if self.child is not None and self.child.poll() is None:
            self.child.send_signal(signum)

    def run(self, cmd):
        self.child = subprocess.Popen(cmd)
        try:
            return self.child.wait()
        finally:
            self.child = None


def main(argv, run, states, log, sleep=time.sleep, stopping=lambda: False,
         spawner=None):
    """Return the exit status: 0 once the controllers are up, else the last run's."""
    args = list(argv)
    cmd = [sys.executable, spawner or spawner_path(), *args]
    names, state = wanted(args)
    label = ', '.join(names) or 'its controllers'
    rc = 1
    for attempt in range(1, ATTEMPTS + 1):
        if attempt > 1:
            found = states(args) if state else None
            if found is not None and all(found.get(n) == state for n in names):
                log.info(f'spawner for {label}: they are {state} already, done')
                return 0
            if not state:
                seen = 'no controller named to look at'
            elif found is None:
                seen = 'no answer from the controller manager'
            else:
                seen = ', '.join(f'{n} {found.get(n, "not loaded")}' for n in names)
            log.warning(f'spawner for {label} failed (exit {rc}); {seen}; '
                        f'running it again ({attempt} of {ATTEMPTS})')
        rc = run(cmd)
        if rc == 0 or stopping():
            return rc
        if attempt < ATTEMPTS:
            sleep(PAUSE_S)
            if stopping():
                return rc
    log.error(f'spawner for {label} failed {ATTEMPTS} times (exit {rc}); giving up')
    return rc


def entry():
    import rclpy
    from rclpy.signals import SignalHandlerOptions
    runner = Runner()
    signal.signal(signal.SIGINT, runner.on_signal)
    signal.signal(signal.SIGTERM, runner.on_signal)
    # Initialised with the launch's own ROS arguments, so the check node
    # resolves names the way the spawner did, and so these lines reach
    # ~/.ros/log, where last night's failure was found.
    rclpy.init(args=sys.argv, signal_handler_options=SignalHandlerOptions.NO)
    log = make_log(wanted(sys.argv[1:])[0])
    try:
        rc = main(sys.argv[1:], run=runner.run, states=controller_states,
                  log=log, stopping=lambda: runner.stopping)
    finally:
        if rclpy.ok():
            rclpy.shutdown()
    sys.exit(rc)


if __name__ == '__main__':
    entry()
