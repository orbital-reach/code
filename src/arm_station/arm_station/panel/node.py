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
after 0.5 s of silence and logs CONTROL PANEL DISCONNECTED. The station half
of the panel (lights, displays, T1-T4) is the planned `panel` node, not this.

On connecting it tells the Pi where the knob is (wiring.hello), and once the
knob has been still for KNOB_STILL_S after turning it logs the count and the
steps the Pi missed: whether the Pi reads the knob fast enough is measured
there.

**It also lights the panel** (D-071), where panel.yaml maps its lights
(`wiring: outputs:`): the GUI's lights from /station/panel/lights while
the GUI publishes them, and its own otherwise (`panel/outputs.py`), as
LIGHTS lines down the same connection. That needs a ROS executor, on a
thread of its own; the link stays on this one.
"""

import os
from pathlib import Path
import signal
import sys
import threading
import time
import tomllib

import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, qos_profile_sensor_data, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import Joy

from arm_station.panel import link
from arm_station.panel import outputs as panel_outputs
from arm_station.panel import startup
from arm_station.panel import starter as panel_starter
from arm_station.panel import wiring as panel_wiring

TOPIC = '/station/panel/joy'
DEFAULT_PORT = 9200
KNOB_STILL_S = 1.0
# How often to ask whether the GUI still publishes the lights.
GUI_CHECK_S = 1.0
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)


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


class LineCounter:
    """What arrived, for the log: lines, lines lost between seqs, bad lines."""

    def __init__(self):
        self.lines = 0
        self.lost = 0
        self.bad = 0
        self._seq = None

    def saw(self, seq):
        if self._seq is not None:
            self.lost += (seq - self._seq - 1) % 65536
        self._seq = seq
        self.lines += 1

    def restart(self):
        self._seq = None

    def __str__(self):
        return f'{self.lines} lines, {self.lost} lost, {self.bad} not understood'


def main(args=None):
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
    node = Node('panel_driver')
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

    # The panel's lights (D-071), where the wiring maps them.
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
        executor = SingleThreadedExecutor()
        executor.add_node(node)

        def spin():
            try:
                executor.spin()
            except ExternalShutdownException:
                pass
        spinner = threading.Thread(target=spin, name='panel_lights', daemon=True)
        spinner.start()
    gui_checked = {'at': 0.0}

    def outgoing():
        if lights_out is None:
            return b''
        now = time.monotonic()
        if now - gui_checked['at'] >= GUI_CHECK_S:
            gui_checked['at'] = now
            # The GUI has gone: its last lights stay latched in this
            # subscription, and would show a station that is not there.
            if lights_out.gui_running and node.count_publishers(startup.LIGHTS_TOPIC) == 0:
                lights_out.gui_lights(None)
                log.info('the GUI has stopped publishing the lights: the panel shows its own')
        return lights_out.take(now)
    hello = panel_wiring.hello(wiring).encode('ascii')
    knob = {'seen': None, 'logged': None, 'changed_at': 0.0}

    def on_line(text):
        now = time.monotonic()
        reading = panel_wiring.parse_line(text)
        joy = reader.joy(reading, now) if reading is not None else None
        if joy is None:
            if counter.bad == 0:
                log.warning(f'not a line this wiring understands: {text[:120]!r}')
            counter.bad += 1
            return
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

    def on_state(state):
        if state == link.CONNECTED:
            counter.restart()
            reader.restart()
            if lights_out is not None:
                lights_out.restart()
            knob.update(seen=None, logged=None)
            log.info(f'control panel at {host}:{port}: connected')
        else:
            log.info(f'control panel at {host}:{port}: not reachable ({counter} so far)')

    log.info(f'reading the control panel at {host}:{port}, publishing {TOPIC}')
    try:
        link.run(host, port, on_line, on_state,
                 keep_going=lambda: not stopping and rclpy.ok(), hello=hello,
                 on_retry=starter.poke if starter is not None else None,
                 outgoing=outgoing)
    finally:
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
