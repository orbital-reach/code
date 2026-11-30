"""
The robot side of Station Lite: what robot.launch.xml starts for the screen arm. D-069.

On the station, `scripts/arm_stack.sh` runs `arm_bringup/launch/robot.launch.xml`
on mock hardware, with the tool's description args, `real_arm_poses:=true`
(GO HOME and GO TO REST POSE go where the real arm's would) and the real arm's
rest poses read only. Lite makes the same nodes in its own process, from the
station's own node classes and settings files, with the same parameters:

    screen arm      in place of robot_state_publisher, controller_manager and
                    its controllers (screen_arm.py)
    cartesian_teleop    arm_teleop's, unchanged
    gripper_teleop      arm_teleop's, unchanged; only for a tool with jaws
    supervisor      in place of the station's (supervisor.py)

Each parameter is what the launch file gives, typed as rcl types it:
lite/tests_against_real/test_launch_params.py evaluates robot.launch.xml
itself, hands its params files to the real rcl, and holds the result against
`teleop_parameters()` and `gripper_parameters()`, name for name and type for
type, all but NO_WALLS.

**No walls** (the user, 2026-11-28: "can we get rid of the walls in lite",
and asked, both the walls drawn and the arm's limits there, keeping the
floor). The trailer's arm flies in a real box; a laptop's has none. So
teleop's bounds are opened sideways and upwards to NO_WALLS_M, the value
arm_teleop's own tests use for "no walls", and keep the floor's: its
`ee_bounds` and `body_bounds` (NO_WALLS, open_walls). Nothing draws the
walls: the ARM VIEW's enclosure markers are not made.

LEFT OUT, from what the launch file starts for the screen arm: RViz and the
markers made for it (`enclosure_markers`, `joint_edit_markers`,
`joint_highlight`), `keyboard_teleop` (arm_stack.sh passes keyboard:=false),
the camera, and, for now, the lidar and the magnet as tools.
"""

import threading
from pathlib import Path

from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter

from station_lite import params
from station_lite.paths import get_package_share_directory, packages_root

LITE = Path(__file__).resolve().parents[1]
URDF_DIR = LITE / 'data' / 'urdf'

# Teleop's walls, opened (above): the bounds Lite gives otherwise than the
# launch file, and how far out they go.
NO_WALLS = ('ee_bounds_min', 'ee_bounds_max', 'body_bounds_min', 'body_bounds_max')
NO_WALLS_M = 10.0

# scripts/arm_stack.sh's tool_args: the description args each tool flies with.
TOOL_ARGS = {
    'none': {'end_effector': 'none', 'camera_mount': 'none'},
    'flexible_gripper': {'end_effector': 'flexible_gripper', 'camera_mount': 'none'},
    'adaptive_gripper': {'end_effector': 'adaptive_gripper', 'camera_mount': 'none'},
}
# The tools the station has that Lite does not fly yet.
NOT_YET = {'lidar': 'the lidar is left out of Lite (docs/station-lite.md s3)',
           'magnet': 'the magnet is not in Lite yet'}
DEFAULT_TOOL = 'adaptive_gripper'
# arm_stack.sh's ARM_WRIST_CAMERA default; teleop then steers by no camera.
WRIST_CAMERA = 'arducam_flange'


class StackError(ValueError):
    """A tool or setting Lite cannot fly with."""


def _check(tool):
    if tool in NOT_YET:
        raise StackError(f'{tool}: {NOT_YET[tool]}')
    if tool not in TOOL_ARGS:
        raise StackError(f'{tool!r} is not a tool the station knows')


def description(tool: str) -> str:
    """The tool's description, expanded ahead (lite/tools/expand_urdf.py)."""
    _check(tool)
    return (URDF_DIR / f'{tool}.urdf').read_text(encoding='utf-8')


def twin_description(tool: str) -> str:
    """The twin's description for the tool: its SIMULATION views' arm (expand_urdf.py)."""
    _check(tool)
    return (URDF_DIR / f'twin_{tool}.urdf').read_text(encoding='utf-8')


def scene_dir():
    """arm_gazebo's scenes. Read by path: the package finder never finds arm_gazebo (paths.py)."""
    return packages_root() / 'arm_gazebo' / 'config' / 'sim_scenes'


def _share(package, *parts):
    return str(Path(get_package_share_directory(package), *parts))


def park_tool(tool: str) -> str:
    """robot.launch.xml's park_tool: which PARK pose teleop uses."""
    _check(tool)
    return TOOL_ARGS[tool]['end_effector']


def rest_store(config_home) -> str:
    """Where the screen arm reads the rest poses: arm_stack.sh's park_store."""
    return str(Path(config_home) / 'arm_station' / 'rest_poses.yaml')


def teleop_parameters(tool: str, config_home) -> dict:
    """cartesian_teleop's parameters, as robot.launch.xml gives them on the screen arm."""
    out = {}
    out.update(params.read_file(_share('arm_description', 'config', 'enclosure.yaml'),
                                'cartesian_teleop'))
    out.update(params.read_file(_share('arm_hardware', 'config', 'mycobot_teleop.yaml'),
                                'cartesian_teleop'))
    out.update({
        'robot_description': description(tool),
        'closed_loop': False,
        'orientation_weight': 0.01,
        'ik_eps': 1e-10,
        'default_mode': 'HEAD',
        'fly_the_hand': False,
        'tip_link': 'tcp',
        'enforce_enclosure': True,
        # '' with the wrist camera fitted: teleop steers HEAD by no camera.
        'camera_frame': '' if WRIST_CAMERA != 'none' else 'wrist_optical_frame',
        'end_effector': park_tool(tool),
        'park_store': rest_store(config_home),
        'park_store_read_only': True,
    })
    out.update(open_walls(out))
    return out


def open_walls(given: dict) -> dict:
    """Teleop's bounds with the walls and ceiling NO_WALLS_M away, the floor where it was."""
    out = {}
    for name in NO_WALLS:
        far = NO_WALLS_M if name.endswith('_max') else -NO_WALLS_M
        bound = [far, far, NO_WALLS_M if name.endswith('_max') else float(given[name][2])]
        out[name] = bound
    return out


def has_jaws(tool: str) -> bool:
    """robot.launch.xml's `unless end_effector none`: gripper_teleop and its controller."""
    return park_tool(tool) != 'none'


def gripper_parameters(tool: str) -> dict:
    """gripper_teleop's parameters, as robot.launch.xml gives them."""
    out = params.read_file(_share('arm_hardware', 'config', 'mycobot_teleop.yaml'),
                           'gripper_teleop')
    out['robot_description'] = description(tool)
    return out


def controllers(tool: str) -> list:
    """The controllers control.launch.xml spawns for this tool."""
    out = ['joint_state_broadcaster', 'arm_trajectory_controller']
    if has_jaws(tool):
        out.append('gripper_controller')
    return out


def _overrides(values: dict) -> list:
    return [Parameter(name, value=value) for name, value in values.items()]


class Stack:
    """The screen arm, teleop, the supervisor and the twin, spun on a thread of their own."""

    def __init__(self, tool: str, config_home):
        from arm_teleop.cartesian_teleop import CartesianTeleop
        from station_lite.screen_arm import ScreenArm
        from station_lite.supervisor import LiteSupervisor

        self.tool = tool
        self.arm = ScreenArm(description(tool),
                             _share('arm_bringup', 'config', 'ros2_controllers.yaml'),
                             controllers(tool))
        self.teleop = CartesianTeleop(
            parameter_overrides=_overrides(teleop_parameters(tool, config_home)))
        self.nodes = [self.arm, self.teleop]
        if has_jaws(tool):
            from arm_teleop.gripper_teleop import GripperTeleop
            self.gripper = GripperTeleop(parameter_overrides=_overrides(gripper_parameters(tool)))
            self.nodes.append(self.gripper)
        self.supervisor = LiteSupervisor(self.arm.controller_states)
        self.nodes.append(self.supervisor)
        # The twin: the open mission's scene, and the SIMULATION views drawn.
        from station_lite.scene_player import ScenePlayer
        from station_lite.sim_cameras import SimCameras
        self.scene = ScenePlayer(twin_description(tool), park_tool(tool), scene_dir())
        self.sim_cameras = SimCameras(self.scene, twin_description(tool),
                                      _share('arm_description', 'config', 'enclosure.yaml'))
        # And what twin.launch.xml runs beside twin_scene, unchanged: the
        # scene's things on /objects (sim_objects), for assisted mode and the
        # ARM VIEW's objects, and each view's outlines (sim_view_objects).
        from sim_objects import SimObjects
        from sim_view_objects import SimViewObjects
        from station_lite.ros import core as ros_core
        self.sim_objects = SimObjects()
        ros_core.set_parameters('sim_view_objects', {'robot_description': twin_description(tool)})
        self.sim_view_objects = SimViewObjects()
        self.nodes += [self.scene, self.sim_cameras, self.sim_objects, self.sim_view_objects]
        # The ARM VIEW's source (arm_view.py). Not the enclosure's markers:
        # Lite has no walls (above).
        from station_lite.arm_view import ViewConfig, ViewSource
        self.view_source = ViewSource(ViewConfig(_share('arm_description', 'rviz',
                                                        'station_arm.rviz')))
        self.nodes.append(self.view_source)
        # Sound: the station's own sound node, pygame playing (sound.py).
        from station_lite.sound import make_sound_node
        self.sound = make_sound_node(description(tool), self.arm.positions)
        self.nodes.append(self.sound)
        # Block code: block_bridge's job, fed by Lite's own block pane (block_engine.py).
        from station_lite.block_engine import BlockEngine
        self.blocks = BlockEngine(tool, self.scene)
        self.nodes.append(self.blocks)
        self._executor = SingleThreadedExecutor()
        for node in self.nodes:
            self._executor.add_node(node)
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._executor.spin, name='lite-stack',
                                        daemon=True)
        self._thread.start()

    def stop(self, timeout=5.0):
        self._executor.shutdown()
        if self._thread is not None:
            self._thread.join(timeout)
        for node in self.nodes:
            node.destroy_node()
