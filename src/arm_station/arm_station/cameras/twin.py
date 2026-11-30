"""The SIMULATION views' own Gazebo, started when the switch asks. D-019.

The exhibit runs the mock arm, and later the real one, and neither renders a
camera. So when the cameras window flips to SIMULATION and no simulator is
already running, the station starts `arm_gazebo`'s twin: a private Gazebo
holding a copy of the arm that follows `/joint_states`, whose cameras publish
the `/cameras/sim_*` topics like any other camera. Flipping back stops it -
it costs a quarter of a core idle and more than a core with six views watched
(measured on the OptiPlex, 2026-09-30), so it runs only while it is looked at.

**It is `ros2 launch`, in a session of its own.** Stopping it is SIGINT to
the launch process alone, which then stops its children in order: SIGINT,
then SIGTERM to any still there 5 s later. Anything left in the group after
STOP_WAIT_S is SIGKILLed, since the launch can exit before gzserver does.

SIGINT to the whole GROUP was the first version, and it was wrong. Every child
got SIGINT twice, once from us and once from the launch. The follower then
died with a KeyboardInterrupt traceback inside its own cleanup, and on one of
three stops the bridge segfaulted; the double signal is the likely cause of
both.
Fixing that made the follower exit cleanly, but not the rest: the bridge
still segfaults on exit, and gzserver hangs (STOP_WAIT_S). The "gone within
a second" measured earlier was with nothing watching.

**Each start gets a fresh Gazebo partition.** Flipping over and back quickly
can start a twin while the last one is still exiting, and two twins in one
partition would steer each other's joints.

**The twin carries the tool on the real arm** (D-038): `/station/arm/tool`,
turned into description args by TWIN_TOOL_ARGS, the same table as
scripts/arm_stack.sh's tool_args. Without it the twin always had the
adaptive gripper, whose joint runs over a different range from the flexible
gripper's, so its jaws opened and closed by the wrong amount - and a scene's
blocks are picked up by the jaws. A tool changed while the twin is shown
starts it again with the new one. The twin wears the real arm's printed
plate, as every tool does on the station's arm, and its sim_wrist view rides
on that plate's camera (2026-11-28; the sim bracket until then).

No Qt here: `station_app` calls `start`, `stop` and `reap` from its timers,
and a test can hand this a fake spawn.
"""

import itertools
import os
import signal
import subprocess
import time
from pathlib import Path

from arm_station.children import die_with_parent
from arm_station.power import arm_sequence

TWIN_PACKAGE = 'arm_gazebo'
TWIN_LAUNCH = 'twin.launch.xml'
LOG_PATH = Path(os.environ.get('TMPDIR', '/tmp')) / 'arm_station_twin.log'

# How long a stopping twin gets before SIGKILL: just past the launch's own
# SIGTERM, which it sends 5 s after SIGINT. Not longer, because with views
# being watched gzserver HANGS on the way out: it ignored SIGINT and then
# SIGTERM for 15 s (measured 2026-09-30). The twin holds nothing worth a
# clean shutdown, so waiting longer only keeps a dead Gazebo around.
STOP_WAIT_S = 6.0
# A twin that died is started again, but not in a loop: once per this long.
RESTART_AFTER_S = 5.0


def twin_available(share_dir=None) -> bool:
    """True when this machine has the twin - that is, has Gazebo installed.

    The camera Pi, and any station built without arm_gazebo, has not, and
    there the switch has nothing to show.
    """
    if share_dir is None:
        try:
            from ament_index_python.packages import get_package_share_directory
            share_dir = get_package_share_directory(TWIN_PACKAGE)
        except Exception:                                # noqa: BLE001
            return False
    return (Path(share_dir) / 'launch' / TWIN_LAUNCH).is_file()


# The tool's description args, for twin.launch.xml: tool_args in
# scripts/arm_stack.sh, less camera_mount and wrist_camera, which the launch
# file's defaults give as the station's arm has them. test_twin_process.py holds
# the two tables together. A tool not here - none said, on a development
# machine - gets the launch file's defaults.
TWIN_TOOL_ARGS = {
    'flexible_gripper': ('end_effector:=flexible_gripper',),
    'adaptive_gripper': ('end_effector:=adaptive_gripper',),
    'none': ('end_effector:=none',),
    'lidar': ('end_effector:=none', 'lidar_mount:=rplidar_c1'),
    'magnet': ('end_effector:=none', 'magnet_mount:=adafruit_3872'),
}


def twin_command(partition: str, tool=None) -> list:
    return ['ros2', 'launch', TWIN_PACKAGE, TWIN_LAUNCH, f'partition:={partition}',
            *TWIN_TOOL_ARGS.get(tool, ())]


def spawn_twin(command, env):
    log = open(LOG_PATH, 'ab')
    try:
        # start_new_session: its own process group, so stop() can signal
        # every process the launch started. die_with_parent covers the station
        # being SIGKILLed, when stop() never runs; the launch then takes its
        # children down itself.
        return subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True,
                                preexec_fn=die_with_parent)
    finally:
        log.close()


def send_signal(pid: int, sig, group: bool = False) -> None:
    try:
        if group:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def group_alive(pgid: int) -> bool:
    """Whether anything in the group is left - not only its leader.

    The launch process can exit before gzserver does, so the leader's exit
    status says nothing about whether the twin is gone.
    """
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class SimTwin:
    """Start and stop the twin. See the module docstring."""

    def __init__(self, spawn=spawn_twin, clock=time.monotonic, pid=None,
                 send_signal=send_signal, group_alive=group_alive):
        self._spawn = spawn
        self._signal = send_signal
        self._alive = group_alive
        self._clock = clock
        self._pid = os.getpid() if pid is None else pid
        self._starts = itertools.count(1)
        self._process = None
        self._stopping = []            # (process, deadline for SIGKILL)
        self._last_start = None
        self.last_error = ''
        self.tool = None               # what the next twin carries (TWIN_TOOL_ARGS)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def partition(self, number: int) -> str:
        return f'arm_station_twin_{self._pid}_{number}'

    def start(self) -> bool:
        """Start a twin unless one is running. False if it could not be."""
        if self.running:
            return True
        now = self._clock()
        if (self._process is not None and self._last_start is not None
                and now - self._last_start < RESTART_AFTER_S):
            return False               # it just died; do not spin on it
        try:
            self._process = self._spawn(
                twin_command(self.partition(next(self._starts)), self.tool),
                dict(os.environ))
        except OSError as error:       # no ros2 on PATH, say
            self._process = None
            self.last_error = str(error)
            return False
        self._last_start = now
        self.last_error = ''
        return True

    def stop(self) -> None:
        """Ask the twin to go, without waiting. `reap` finishes the job.

        SIGINT to the launch alone - see the module docstring for why not the
        group.
        """
        process, self._process = self._process, None
        if process is not None and self._alive(process.pid):
            if process.poll() is None:
                self._signal(process.pid, signal.SIGINT)
            else:
                # The launch is already gone and left children behind; there
                # is nobody to pass a SIGINT on, so they get it directly.
                self._signal(process.pid, signal.SIGINT, group=True)
            self._stopping.append((process, self._clock() + STOP_WAIT_S))

    def reap(self) -> None:
        """SIGKILL any stopping twin past its deadline. Call on a timer."""
        still = []
        for process, deadline in self._stopping:
            process.poll()             # reap the leader, if it has exited
            if not self._alive(process.pid):
                continue
            if self._clock() >= deadline:
                # Kept, not dropped: the next reap polls the leader, so an
                # exited launch is collected rather than left as a zombie
                # that makes the group look alive.
                self._signal(process.pid, signal.SIGKILL, group=True)
            still.append((process, deadline))
        self._stopping = still

    @property
    def stopping(self) -> bool:
        return bool(self._stopping)

    def shutdown(self) -> None:
        """Stop everything and wait for it. Called when the station quits."""
        self.stop()
        # Real time, not the injected clock: this one actually waits.
        deadline = time.monotonic() + STOP_WAIT_S
        while self._stopping and time.monotonic() < deadline:
            self.reap()
            if self._stopping:
                time.sleep(0.1)
        for process, _ in self._stopping:
            self._signal(process.pid, signal.SIGKILL, group=True)
        self._stopping = []


class SimulationViews:
    """What the CAMERAS / SIMULATION switch does, apart from drawing tiles.

    Shown: the views come from a simulator if one is running, and from the
    twin if not; either way they are subscribed. Hidden: the views are
    dropped, and the twin is stopped, so neither Gazebo renders for nobody.

    UNLESS THE LIDAR NEEDS IT (D-054). With the lidar fitted and the arm on
    the screen flown, the twin's simulated lidar is where the scans come from
    (arm_lidar's lidar_views, driver sim), so the twin runs whichever side
    the cameras window shows. Its views are still subscribed only while
    shown: an unwatched view renders nothing.

    `tick` restarts a twin that died while wanted (no faster than
    RESTART_AFTER_S) and finishes stopping old ones. `sim_running` is asked
    each time rather than once, so a simulator started or stopped under a
    running station is noticed at the next flip or tick.
    """

    def __init__(self, twin, watch, sim_running):
        self._twin = twin
        self._watch = watch
        self._sim_running = sim_running
        self._shown = False
        # D-039: the station opens on the arm on the screen.
        self._screen_arm = True

    @property
    def shown(self) -> bool:
        return self._shown

    @property
    def lidar_needs_twin(self) -> bool:
        """The lidar is fitted and the screen arm flown: scans come from the twin."""
        return self._twin.tool == 'lidar' and self._screen_arm

    @property
    def wanted(self) -> bool:
        return self._shown or self.lidar_needs_twin

    def _apply(self) -> None:
        if self.wanted:
            if not self._sim_running():
                self._twin.start()
        else:
            self._twin.stop()

    def show(self, shown: bool) -> None:
        self._shown = bool(shown)
        self._apply()
        self._watch(self._shown)

    def tick(self) -> None:
        if self.wanted and not self._twin.running and not self._sim_running():
            self._twin.start()
        self._twin.reap()

    def set_tool(self, tool) -> None:
        """The tool on the real arm changed: a running twin is started again with it."""
        if tool == self._twin.tool:
            return
        self._twin.tool = tool
        if self._twin.running:
            self._twin.stop()
        self._apply()

    def arm_power_changed(self, state) -> None:
        """Follow which arm is flown, from arm_power's report (D-028, D-039).

        The real arm connected: its own lidar scans, and the twin is only for
        the views. The screen arm, or the real arm off: the twin's lidar.
        Anything on the way changes nothing until it lands.
        """
        if state in arm_sequence.CONNECTED:
            screen = False
        elif state in (arm_sequence.ON_SCREEN, arm_sequence.OFF):
            screen = True
        else:
            return
        if screen == self._screen_arm:
            return
        self._screen_arm = screen
        self._apply()
