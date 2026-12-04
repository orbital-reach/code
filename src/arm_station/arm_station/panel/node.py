"""panel_driver: the one thing that talks to the physical control panel (D-040, D-047).

    ros2 run arm_station panel_driver

The GUI never touches hardware (contracts invariant 5), so this node owns the
panel. It connects to the panel's Pi over TCP, reads the raw lines its
`scripts/panel_sender.py` sends, turns each into a sensor_msgs/Joy through
`resources/gamepads/panel.yaml`'s wiring (`panel/wiring.py`), and publishes
it on /station/panel/joy, **never /joy**: the GUI turns it into moves of its
on-screen controls, exactly as it does the F310's /station/gamepad/joy
(D-027), so the CONTROLS panel stays the one /joy publisher.

Where the panel is comes from ~/.config/arm_station/panel.toml, per machine
like lights.toml:

    host = "192.168.0.73"
    port = 9200

Without that file there is no panel on this machine, and the node says so
and exits; run_station.sh starts it only where the file exists.

**With `ssh_user = "pi"` in it, the node starts the panel's program
itself** whenever the port does not answer (D-048, `panel/starter.py`),
piping in the `sender_script` parameter's file, which run_station.sh sets
to the repo's `scripts/panel_sender.py`. It needs this machine's SSH key
in that account on the Pi.

It publishes one message per line, so at the sender's rate (50 a second),
and nothing while the panel is unreachable: the GUI lets go of everything
after 0.5 s of silence and logs CONTROL PANEL DISCONNECTED.
**Nor while the panel reads what no hand could make** (`wiring.impossible`:
every input pressed, a stick two opposite ways, a knob at both ends), a
fault in reading the panel and not a press: those lines are dropped, the
switches never see them, and each run of them is logged (`BadReads`,
control-panel.md s19).

On connecting it tells the Pi where the knob is (wiring.hello), and once the
knob has been still for KNOB_STILL_S after turning it logs the count and the
steps the Pi missed: whether the Pi reads the knob fast enough is measured
there.

**Run as `panel_keeper`** (D-072, `panel/keeper.py`) it is this and the
station computer's half of switches 1 and 2 as well: the screens, starting
the station, and powering off. scripts/run_panel_keeper.sh starts it with
the desktop session; run_station.sh then leaves the panel to it.

**It also lights the panel** (D-072), where panel.yaml maps its lights
(`wiring: outputs:`): the GUI's lights from /station/panel/lights while
the GUI publishes them, and its own otherwise (`panel/outputs.py`), as
LIGHTS lines down the same connection. That needs a ROS executor, on a
thread of its own; the link stays on this one.

**And fills its three 7-segment displays** (2026-12-04), where panel.yaml
maps them (`wiring: outputs: displays:`): the time of day by this
computer's clock, the GUI's mission clock from /station/mission_clock,
and the gripper's speed from TF, as DISPLAYS lines (`panel/displays.py`,
control-panel.md s24).
"""

import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib

import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from sensor_msgs.msg import Joy

from arm_station.panel import displays as panel_displays
from arm_station.panel import keeper as panel_keeper
from arm_station.panel import link
from arm_station.panel import outputs as panel_outputs
from arm_station.panel import startup
from arm_station.panel import starter as panel_starter
from arm_station.panel import wiring as panel_wiring
# Whether a station runs here, from /proc: in keeper.py since 2026-12-02,
# with no rclpy, so the loading screen can ask too (ui/early_splash.py).
from arm_station.panel.keeper import (launcher_running, script_running,  # noqa: F401
                                      station_here, STATION_PROCESS, STATION_SCRIPT_NAME)

TOPIC = '/station/panel/joy'
DEFAULT_PORT = 9200
KNOB_STILL_S = 1.0
# How often to ask whether the GUI still publishes the lights, and its
# mission clock.
GUI_CHECK_S = 1.0
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

# panel_keeper's commands (D-072), each a line in panel.toml's [keeper]
# table to change. The screens by scripts/monitors.sh, which switches every
# monitor off for real by DDC/CI (the user's choice, 2026-11-18), where the
# `monitors_script` parameter names it, as run_panel_keeper.sh does;
# otherwise by DPMS, which only blanks them. A smart plug's command would
# do too (control-panel.md s11). None of them tried on the OptiPlex.
KEEPER_DEFAULTS = {
    'monitors_on': 'xset dpms force on',
    'monitors_off': 'xset dpms force off',
    'power_off': 'systemctl poweroff',
}
# How often panel_keeper asks whether the station runs.
STATION_CHECK_S = 1.0


def tool_from_tf(node, log):
    """A function giving (stamp in seconds, (x, y, z)) for the gripper's tip
    in the arm's base frame from TF, or None; or None for no TF at all.
    Its listener fills the buffer from the node's executor."""
    try:
        from tf2_ros import TransformException
        from tf2_ros.buffer import Buffer
        from tf2_ros.transform_listener import TransformListener
    except ImportError as error:
        log.warning(f'no tf2_ros ({error}): the speed display stays blank')
        return None
    buffer = Buffer()
    listener = TransformListener(buffer, node)

    def tool():
        try:
            t = buffer.lookup_transform(panel_displays.ARM_FRAME,
                                        panel_displays.TOOL_FRAME, Time())
        except TransformException:
            return None
        p = t.transform.translation
        return t.header.stamp.sec + t.header.stamp.nanosec * 1e-9, (p.x, p.y, p.z)
    tool.listener = listener          # kept as long as the function is
    return tool


def panel_path() -> Path:
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'panel.toml'


def read_settings(path: Path):
    """(host, port, ssh_user or None) from panel.toml. Raises ValueError
    saying what is wrong."""
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f'{path} cannot be read: {error}') from error
    host = data.get('host')
    port = data.get('port', DEFAULT_PORT)
    user = data.get('ssh_user')
    if not isinstance(host, str) or not host.strip():
        raise ValueError(f'{path}: host = "<the panel Pi\'s address>" is missing')
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        raise ValueError(f'{path}: port must be a number, 1-65535')
    if user is not None and (not isinstance(user, str) or not user.strip()):
        raise ValueError(f'{path}: ssh_user must be an account name, like "pi"')
    return host.strip(), port, user.strip() if user is not None else None


def read_keeper(path: Path, defaults=None) -> dict:
    """panel.toml's [keeper] commands over `defaults` (KEEPER_DEFAULTS),
    each a list."""
    try:
        table = tomllib.loads(path.read_text(encoding='utf-8')).get('keeper') or {}
    except (OSError, tomllib.TOMLDecodeError):
        table = {}
    out = {}
    for key, default in (defaults or KEEPER_DEFAULTS).items():
        value = table.get(key, default)
        out[key] = shlex.split(value) if isinstance(value, str) else shlex.split(default)
    return out


class LineCounter:
    """What arrived, for the log: lines, lines lost between seqs, bad lines."""

    def __init__(self):
        self.lines = 0
        self.lost = 0
        self.bad = 0
        self.ignored = 0     # of `lines`: reads no hand could make (BadReads)
        self._seq = None

    def saw(self, seq):
        if self._seq is not None:
            self.lost += (seq - self._seq - 1) % 65536
        self._seq = seq
        self.lines += 1

    def restart(self):
        self._seq = None

    def __str__(self):
        return (f'{self.lines} lines, {self.lost} lost, {self.bad} not understood, '
                f'{self.ignored} ignored as bad reads')


# A run of bad reads still going after this long is logged then as well as
# when it ends, so a fault that stays shows while it stays. Longer than the
# longest one measured, at most about 0.9 s (control-panel.md s14).
STILL_BAD_S = 1.0


def clock_time(wall: float) -> str:
    """A wall-clock time as the log's reader matches it: 15:46:30.125."""
    return time.strftime('%H:%M:%S', time.localtime(wall)) + f'.{int(wall % 1 * 1000):03d}'


class BadReads:
    """Runs of panel reads that no hand could make (wiring.impossible).

    panel_driver publishes none of them, so a run is a gap like a dropped
    link: the GUI keeps the last good line and lets go of everything once
    the gap passes its 0.5 s. `step()` takes each line's reason (None for a
    good line) and returns what to log: one line when a run ends, with when
    it began, how long it lasted and how many lines it held, and one more
    if it is still going after STILL_BAD_S (control-panel.md s19).
    """

    def __init__(self, wall=time.time):
        self._wall = wall
        self.runs = 0
        self._run = None

    def step(self, reason, now: float) -> list:
        if reason is None:
            return self.end(now)
        run = self._run
        if run is None:
            run = self._run = {'start': now, 'wall': self._wall(), 'lines': 0,
                               'reasons': [], 'told': False}
            self.runs += 1
        run['lines'] += 1
        if reason not in run['reasons']:
            run['reasons'].append(reason)
        if not run['told'] and now - run['start'] >= STILL_BAD_S:
            run['told'] = True
            return [f'the panel has read what no hand can make since '
                    f'{clock_time(run["wall"])}, {now - run["start"]:.1f} s: '
                    f'{self._reasons(run)}. Nothing from it is used until it reads '
                    'right (a loose wire on the panel? control-panel.md s19)']
        return []

    def end(self, now: float, until='it read right again') -> list:
        """The run, if one is going, ended now: its line for the log."""
        run, self._run = self._run, None
        if run is None:
            return []
        return [f'the panel read what no hand can make from {clock_time(run["wall"])} '
                f'for {now - run["start"]:.2f} s ({run["lines"]} lines, none used), '
                f'until {until}: {self._reasons(run)}']

    @staticmethod
    def _reasons(run):
        shown = run['reasons'][:3]
        more = len(run['reasons']) - len(shown)
        return '; '.join(shown) + (f'; and {more} other kinds' if more else '')


def keeper_main(args=None):
    """panel_keeper: panel_driver, and switches 1 and 2 (D-072)."""
    return main(args, keeper=True)


def main(args=None, keeper=False):
    path = panel_path()
    if not path.exists():
        print(f'panel_driver: no {path}, so no control panel on this machine',
              file=sys.stderr)
        return 0
    try:
        host, port, ssh_user = read_settings(path)
        wiring, axes_index, buttons_index = panel_wiring.load()
    except (ValueError, panel_wiring.WiringError) as error:
        print(f'panel_driver: {error}', file=sys.stderr)
        return 1

    # Before anything slow: a session that ended first would leave this
    # watching the program it was handed to (keeper.ParentWatch).
    session = panel_keeper.ParentWatch() if keeper else None

    # A signal only asks the link to stop, at its next line. Under rclpy's
    # own handlers the SIGTERM kill_sim.sh sends shut the context down, the
    # next line's publish() failed, and every station close ended this log
    # in a traceback and exit 1 (2026-10-23; SIGINT got out cleanly, by the
    # KeyboardInterrupt rclpy also raises). The mycobot_bridge case in
    # mycobot-teleop-investigation.md was fixed the same way, c667965.
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda signum, frame: stopping.append(signum))
    signal.signal(signal.SIGTERM, lambda signum, frame: stopping.append(signum))
    node = Node('panel_keeper' if keeper else 'panel_driver')
    log = node.get_logger()
    publisher = node.create_publisher(Joy, TOPIC, qos_profile_sensor_data)

    # D-048: start the panel's program when its port does not answer, where
    # panel.toml names the account and run_station.sh the script.
    script = node.declare_parameter('sender_script', '').value
    starter = None
    if ssh_user and script and Path(script).is_file():
        starter = panel_starter.SenderStarter(host, ssh_user, port, script, log.info)
        log.info(f'will start {script} on {ssh_user}@{host} when the panel does '
                 f'not answer; its output: {starter.log_path}')
    elif ssh_user:
        log.warning(f'ssh_user is set but sender_script is not a file ({script!r}): '
                    'the panel program has to be started by hand')
    reader = panel_wiring.PanelReader(wiring, axes_index, buttons_index)
    counter = LineCounter()
    bad_reads = BadReads()

    # The panel's lights (D-072), where the wiring maps them.
    lights_out = None
    executor = spinner = None
    if wiring.outputs:
        lights_out = panel_outputs.LightsOut(wiring, buttons_index)
        try:
            from arm_interfaces.msg import PanelLights
        except ImportError:
            log.warning('arm_interfaces has no PanelLights (build it): the panel shows '
                        'only its own lights')
        else:
            node.create_subscription(
                PanelLights, startup.LIGHTS_TOPIC,
                lambda msg: lights_out.gui_lights(
                    panel_outputs.from_message(msg.name, msg.pattern)), LATCHED)

    # Its displays (control-panel.md s24), where the wiring maps them.
    displays_out = None
    if wiring.display_chips:
        displays_out = panel_displays.DisplaysOut(wiring, tool=tool_from_tf(node, log))
        try:
            from arm_interfaces.msg import MissionClock
        except ImportError:
            log.warning('arm_interfaces has no MissionClock (build it): the mission '
                        'display stays blank')
        else:
            node.create_subscription(
                MissionClock, panel_displays.MISSION_CLOCK_TOPIC,
                lambda msg: displays_out.mission_clock(
                    (bool(msg.running), float(msg.seconds),
                     msg.stamp.sec + msg.stamp.nanosec * 1e-9)), LATCHED)
    if lights_out is not None or displays_out is not None:
        executor = SingleThreadedExecutor()
        executor.add_node(node)

        def spin():
            try:
                executor.spin()
            except ExternalShutdownException:
                pass
        spinner = threading.Thread(target=spin, name='panel_outputs', daemon=True)
        spinner.start()
    gui_checked = {'at': 0.0}

    # Switches 1 and 2 (D-072), as panel_keeper.
    keeps = None
    station = {'running': False, 'checked': None, 'closed_by_switch': False}
    marker = panel_keeper.closed_by_switch_path()
    if keeper:
        keeps = panel_keeper.Keeper()
        defaults = dict(KEEPER_DEFAULTS)
        monitors_script = node.declare_parameter('monitors_script', '').value
        if monitors_script:
            defaults['monitors_on'] = f'{shlex.quote(monitors_script)} on'
            defaults['monitors_off'] = f'{shlex.quote(monitors_script)} off'
        commands = read_keeper(path, defaults)
        station_script = node.declare_parameter('station_script', '').value
        terminal = panel_keeper.TERMINAL if shutil.which(panel_keeper.TERMINAL) else None
        if station_script:
            commands['start_station'] = panel_keeper.station_command(station_script, terminal)
            # Switch 1's loading screen, from this keeper's install (control-panel.md s16).
            commands['show_splash'] = panel_keeper.splash_command(os.getpid())
        else:
            log.warning('station_script is not set: switch 2 will not start the station')
        run_log = Path(os.environ.get('TMPDIR', '/tmp')) / 'arm_station_keeper_runs.log'
        log.info(f'keeping switches 1 and 2: {commands}; what they start logs to {run_log}')

        started = []
        # The loading screen switch 1 put up, and the screens' last
        # command, which the power-off waits for (keeper.power_off_after).
        splash = {'child': None}
        last = {}

        def splash_up():
            child = splash['child']
            return child is not None and child.poll() is None

        def run(action):
            if action == panel_keeper.START_STATION and starts is not None:
                # The station takes the loading screen over, if it is up.
                starts.start(splash['child'].pid if splash_up() else None)
            elif action == panel_keeper.SHOW_SPLASH:
                if station_script:
                    splash['child'] = launch(action, commands.get(action))
            elif action == panel_keeper.END_SPLASH:
                if splash_up():
                    log.info('end_splash')
                    splash['child'].terminate()
                splash['child'] = None
            elif action == panel_keeper.POWER_OFF:
                threading.Thread(
                    target=panel_keeper.power_off_after, name='power_off', daemon=True,
                    args=(last.get(panel_keeper.MONITORS_OFF),
                          lambda: launch(action, commands.get(action)),
                          panel_keeper.SCREENS_OFF_WAIT_S, log.warning)).start()
            else:
                last[action] = launch(action, commands.get(action))

        def launch(action, command):
            if not command:
                return None
            log.info(f'{action}: {" ".join(command)}')
            # A station started here is told so: it counts switch 1 or 2
            # first seen off as turned off (control-panel.md s15).
            env = None
            if action == panel_keeper.START_STATION:
                env = dict(os.environ, **{panel_keeper.STARTED_ENV: '1'})
            try:
                with open(run_log, 'a', encoding='utf-8') as out:
                    child = subprocess.Popen(
                        command, stdout=out, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, start_new_session=True, env=env)
            except OSError as error:
                log.error(f'{action} failed: {error}')
                return None
            started.append(child)
            return child

        # Switch 2's start in a terminal window, as the icon's, and
        # straight where no terminal opens (keeper.StationStarts).
        starts = None
        if station_script:
            starts = panel_keeper.StationStarts(
                lambda term, splash_pid: panel_keeper.station_command(
                    station_script, term, splash_pid),
                terminal,
                lambda command: launch(panel_keeper.START_STATION, command),
                log.warning)

        def station_running(now):
            if station['checked'] is None or now - station['checked'] >= STATION_CHECK_S:
                station['checked'] = now
                if starts is not None:
                    starts.check()
                # Reap what this started, so a closed station is not a zombie.
                started[:] = [child for child in started if child.poll() is None]
                station['running'] = (node.count_publishers(startup.LIGHTS_TOPIC) > 0
                                      or station_here())
                # Left by a GUI closing after a SHUT DOWN a switch asked for.
                station['closed_by_switch'] = marker.exists()
            return station['running']

    def outgoing():
        if lights_out is None and displays_out is None:
            return b''
        now = time.monotonic()
        if now - gui_checked['at'] >= GUI_CHECK_S:
            gui_checked['at'] = now
            # The GUI has gone: its last lights stay latched in this
            # subscription, and would show a station that is not there.
            if (lights_out is not None and lights_out.gui_running
                    and node.count_publishers(startup.LIGHTS_TOPIC) == 0):
                lights_out.gui_lights(None)
                log.info('the GUI has stopped publishing the lights: the panel shows its own')
            # And its mission clock, or a closed GUI's mission would go on
            # counting on the panel.
            if (displays_out is not None and displays_out.gui_running
                    and node.count_publishers(panel_displays.MISSION_CLOCK_TOPIC) == 0):
                displays_out.mission_clock(None)
        return ((lights_out.take(now) if lights_out is not None else b'')
                + (displays_out.take(now) if displays_out is not None else b''))
    hello = panel_wiring.hello(wiring).encode('ascii')
    knob = {'seen': None, 'logged': None, 'changed_at': 0.0}

    def on_line(text):
        now = time.monotonic()
        reading = panel_wiring.parse_line(text)
        # A read no hand could make (a fault on the panel's board) is not
        # published: every button pressed in it would be a press, Go home
        # among them (control-panel.md s19).
        why = panel_wiring.impossible(wiring, reading) if reading is not None else None
        if why is not None:
            counter.saw(reading.seq)
            counter.ignored += 1
            reader.skip()
            for message in bad_reads.step(why, now):
                log.warning(message)
            return
        joy = reader.joy(reading, now) if reading is not None else None
        if joy is None:
            if counter.bad == 0:
                log.warning(f'not a line this wiring understands: {text[:120]!r}')
            counter.bad += 1
            return
        for message in bad_reads.step(None, now):
            log.warning(message)
        counter.saw(reading.seq)
        if reading.enc is not None:
            if reading.enc != knob['seen']:
                knob.update(seen=reading.enc, changed_at=now)
            elif knob['seen'] != knob['logged'] and now - knob['changed_at'] >= KNOB_STILL_S:
                log.info(f'knob: count {reading.enc}, {reading.enc_missed} steps missed')
                knob['logged'] = knob['seen']
        msg = Joy()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = 'control_panel'
        msg.axes, msg.buttons = joy
        publisher.publish(msg)
        if lights_out is not None:
            lights_out.panel_buttons(joy[1])
        if keeps is not None:
            switches = {s.number: bool(joy[1][buttons_index[s.name]])
                        for s in startup.SWITCHES if s.name in buttons_index}
            running = station_running(now)
            for action in keeps.step(switches, running, now=now,
                                     asked=bool(reading.asked),
                                     closed_by_switch=station['closed_by_switch'],
                                     splash_up=splash_up()):
                run(action)
            if not running and station['closed_by_switch']:
                # Read once, at the close it was left for.
                marker.unlink(missing_ok=True)
                station['closed_by_switch'] = False

    def on_state(state):
        if state == link.CONNECTED:
            counter.restart()
            reader.restart()
            if lights_out is not None:
                lights_out.restart()
            if displays_out is not None:
                displays_out.restart()
            knob.update(seen=None, logged=None)
            log.info(f'control panel at {host}:{port}: connected')
        else:
            for message in bad_reads.end(time.monotonic(), until='the link dropped'):
                log.warning(message)
            log.info(f'control panel at {host}:{port}: not reachable ({counter} so far)')

    def keep_going():
        if not stopping and session is not None and session.gone():
            log.info(f'the desktop session that started this has ended (its parent, '
                     f'PID {session.parent}, has gone): stopping, so the next '
                     "login's keeper has the panel to itself")
            stopping.append('session')
        return not stopping and rclpy.ok()

    log.info(f'reading the control panel at {host}:{port}, publishing {TOPIC}')
    try:
        link.run(host, port, on_line, on_state,
                 keep_going=keep_going, hello=hello,
                 on_retry=starter.poke if starter is not None else None,
                 outgoing=outgoing)
    finally:
        for message in bad_reads.end(time.monotonic(), until=f'{node.get_name()} stopped'):
            log.warning(message)
        if starter is not None:
            starter.stop()
        if executor is not None:
            executor.shutdown(timeout_sec=1.0)
            spinner.join(timeout=2.0)
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
