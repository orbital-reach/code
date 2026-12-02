"""The TOOL dropdown where there is no real arm: the arm on the screen's tool (D-083).

    ros2 run arm_station screen_tool --ros-args \\
        -p arm_stack:=$WS/scripts/arm_stack.sh -p tool:=flexible_gripper

Started by run_station.sh in arm_power's place, on a machine whose ros.env
configures no real arm: a development laptop, the demo laptop. arm_power
answers the TOOL dropdown where the real arm is (D-031), and starts only
there, because its own job is the arm's plug (D-024). Without the arm
nothing answered, and the dropdown, shown only once a tool is said, never
appeared. This answers it, for the only arm such a station has: it saves
the choice, as arm_power does, so the next start has it too, and restarts
the screen arm's stack with it (arm_stack.sh mock).

    /station/arm/tool_request  std_msgs/String  in   a tool from power/tool.py;
                                                     volatile, never latched
    /station/arm/tool          std_msgs/String  out  transient-local; the tool
                                                     the arm on the screen has
    /station/arm/fitted_tool   std_msgs/String  out  transient-local; the same
                                                     word: the dropdown shows it

**It says nothing on /station/arm/power.** The GUI takes any report there
for arm_power, and would show TURN ARM ON for an arm that is not there
(control_panel.py, set_arm_power). So the dropdown is not greyed while a
swap runs; a request that arrives meanwhile is kept, and the last one is
done once the swap ends.

**It swaps only a stack that arm_stack.sh says is the mock one**, read
before every swap, so it can never take a real arm's stack down, whatever
started it. With no stack of the station's own (run_station.sh --no-stack)
there is nothing to restart, and it changes nothing.
"""

import os
from pathlib import Path
import signal
import subprocess
import sys
import threading

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from std_msgs.msg import String

from arm_station.power import tool as tools

LATCHED = QoSProfile(depth=1,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

REQUEST = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)

# What the screen arm carries when nothing says: arm_bringup's
# robot.launch.xml's own end_effector default, which arm_stack.sh leaves to
# it when ARM_END_EFFECTOR is unset (select_arm, mock). test_screen_tool.py
# reads the launch file and holds the two together.
LAUNCH_DEFAULT_TOOL = 'adaptive_gripper'

# arm_stack.sh mock: stopping the old stack waits up to 15 s, and the new
# one starts in the background. arm_power allows the same.
SWAP_TIMEOUT_S = 180


class ToolSwitcher:
    """What a request does, without ROS: tested on its own.

    `stack_mode()` returns arm_stack.sh's status word (real, mock or none);
    `swap_stack(tool)` restarts the mock stack with that tool and returns
    its exit status; `save(tool)` keeps the choice for the next start;
    `publish(tool)` says the tool; `log` is a logger.
    """

    def __init__(self, tool, stack_mode, swap_stack, save, publish, log):
        self.tool = tool
        self._stack_mode = stack_mode
        self._swap_stack = swap_stack
        self._save = save
        self._publish = publish
        self._log = log

    def start(self) -> None:
        """Say the tool the stack was started with."""
        self._publish(self.tool)

    def change(self, wanted) -> bool:
        """Restart the screen arm's stack with `wanted`. True if it was."""
        if wanted not in tools.TOOLS:
            self._log.error(f'not a tool the station knows: {wanted!r}')
            self._publish(self.tool)
            return False
        if wanted == self.tool:
            self._log.info(f'{wanted} is already the tool')
            self._publish(self.tool)
            return False
        mode = self._stack_mode()
        if mode != 'mock':
            self._log.warning(
                f'the stack is {mode!r}, not the arm on the screen\'s: '
                f'not changing the tool to {wanted}')
            self._publish(self.tool)
            return False
        self._save(wanted)
        self.tool = wanted
        # Said before the swap, as arm_power does: the dropdown and the
        # twin follow at once, and the controls come back with it.
        self._publish(wanted)
        self._log.info(f'the tool changed to {wanted}: restarting the arm\'s controls')
        code = self._swap_stack(wanted)
        if code != 0:
            self._log.error(f'arm_stack.sh mock with {wanted} exited {code}')
            return False
        return True


class ScreenTool(Node):

    def __init__(self, **kwargs):
        super().__init__('screen_tool', **kwargs)
        self._stack_script = str(self.declare_parameter(
            'arm_stack', str(Path.home() / 'arm_ws/scripts/arm_stack.sh')).value)
        # ARM_END_EFFECTOR, as run_station.sh had it: the saved choice, else
        # ros.env's; passed only when one of them says.
        tool = str(self.declare_parameter('tool', LAUNCH_DEFAULT_TOOL).value
                   or LAUNCH_DEFAULT_TOOL)
        if tool not in tools.TOOLS:
            self.get_logger().warning(
                f'not a tool the station knows: {tool!r}; saying {LAUNCH_DEFAULT_TOOL}')
            tool = LAUNCH_DEFAULT_TOOL
        self._tool_pub = self.create_publisher(String, '/station/arm/tool', LATCHED)
        self._fitted_pub = self.create_publisher(String, '/station/arm/fitted_tool',
                                                 LATCHED)
        self.switcher = ToolSwitcher(tool, self._stack_mode, self._swap_stack,
                                     tools.save_tool, self._publish,
                                     self.get_logger())
        self._lock = threading.Lock()
        self._wanted = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.create_subscription(String, '/station/arm/tool_request',
                                 self._on_request, REQUEST)
        self.switcher.start()
        self.get_logger().info(f'screen tool: {tool}')
        # A swap waits on arm_stack.sh for seconds: never in a callback.
        self._worker = threading.Thread(target=self._run, name='screen_tool',
                                        daemon=True)
        self._worker.start()

    def _publish(self, tool) -> None:
        if self._stop.is_set():
            return
        self._tool_pub.publish(String(data=tool))
        self._fitted_pub.publish(String(data=tool))

    def _on_request(self, msg) -> None:
        with self._lock:
            self._wanted = str(msg.data)
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                return
            with self._lock:
                wanted, self._wanted = self._wanted, None
            if wanted is not None:
                self.switcher.change(wanted)

    def _stack_mode(self) -> str:
        try:
            result = subprocess.run(['bash', self._stack_script, 'status'],
                                    capture_output=True, stdin=subprocess.DEVNULL,
                                    text=True, timeout=30, check=False)
        except subprocess.TimeoutExpired:
            return 'none'
        mode = result.stdout.strip()
        return mode if mode in ('real', 'mock') else 'none'

    def _swap_stack(self, tool) -> int:
        env = dict(os.environ, ARM_END_EFFECTOR=tool)
        try:
            result = subprocess.run(['bash', self._stack_script, 'mock'],
                                    capture_output=True, stdin=subprocess.DEVNULL,
                                    text=True, timeout=SWAP_TIMEOUT_S, check=False,
                                    env=env)
        except subprocess.TimeoutExpired:
            self.get_logger().error(f'arm_stack.sh mock did not finish in {SWAP_TIMEOUT_S} s')
            return 124
        if result.returncode != 0:
            self.get_logger().error(result.stderr.strip()[-300:])
        return result.returncode

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._worker.join(timeout=3.0)


def main(args=None):
    # Its own handlers: the worker publishes, and rclpy's would shut the
    # context down under it (CLAUDE.md's trap table, panel_driver).
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    node = ScreenTool()
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
    except ExternalShutdownException:
        pass
    finally:
        node.stop()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    sys.exit(main())
