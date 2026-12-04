"""Stable status codes - the seam between a node and the words a child reads.

A node puts one of these strings in `DiagnosticStatus.message`. The kid-facing
wording lives in `resources/student_logs.yaml` and is looked up locally by the
GUI, so the text can be reworded without touching a node and without a wording
change rippling across the network. See station-contracts.md section 3.

`test_student_logs.py` asserts this file and that catalog agree in both
directions, which is what stops a code from being published with no words
behind it, or words from outliving the code that showed them.
"""

from pathlib import Path

import yaml

CATALOG_PATH = (Path(__file__).resolve().parent.parent
                / 'resources' / 'student_logs.yaml')

# Levels, named here so nothing outside this package imports diagnostic_msgs
# just to say "warning". supervisor.py maps them onto DiagnosticStatus.
OK = 'OK'
WARN = 'WARN'
ERROR = 'ERROR'
STALE = 'STALE'

LEVELS = (OK, WARN, ERROR, STALE)

# Subsystems - DiagnosticStatus.name
SUBSYSTEM_CONTROLLERS = 'controllers'
SUBSYSTEM_ARM = 'arm'
SUBSYSTEM_INPUT = 'input'

# Reported only where the device is configured and has been pinged (D-046).
# One subsystem each, so the log strip logs a change on each device separately.
SUBSYSTEM_ARM_NETWORK = 'arm_network'
SUBSYSTEM_CAMERA_NETWORK = 'camera_network'
SUBSYSTEM_LIGHTS_NETWORK = 'lights_network'

# Reported only once the power has been cut (D-080): health/power_cut.py.
SUBSYSTEM_POWER = 'power'

# The subsystems assess() always reports. The device subsystems are not here.
SUBSYSTEMS = (SUBSYSTEM_CONTROLLERS, SUBSYSTEM_ARM, SUBSYSTEM_INPUT)

# --- controllers: is the ros2_control stack up and running the arm? ---
CONTROLLERS_READY = 'CONTROLLERS_READY'
WAITING_FOR_CONTROLLERS = 'WAITING_FOR_CONTROLLERS'
CONTROLLER_NOT_ACTIVE = 'CONTROLLER_NOT_ACTIVE'

# --- arm: is the arm hearing us, and is it telling us where it is? ---
ARM_READY = 'ARM_READY'
ARM_NOT_RESPONDING = 'ARM_NOT_RESPONDING'
ARM_FEEDBACK_LOST = 'ARM_FEEDBACK_LOST'
ARM_STOPPED = 'ARM_STOPPED'
ARM_AT_WALL = 'ARM_AT_WALL'
# The same hold, where teleop's self check refused the move: the arm's own
# parts, not the walls (/arm_teleop/blocked_by_self, 2026-12-04).
ARM_INTO_ITSELF = 'ARM_INTO_ITSELF'
# D-036: the arm's own servos say it is pushing on something. Both ERROR,
# red in the log strip; HARD has also stopped the arm until STOP.
ARM_TOUCHING = 'ARM_TOUCHING'
ARM_HIT_HARD = 'ARM_HIT_HARD'
# A HARD while Options have switched the arm's stop off (D-066, amended
# 2026-11-11): red as well, and it does not say the arm stopped.
ARM_PUSHING_HARD = 'ARM_PUSHING_HARD'

# --- input: is anything publishing /joy? ---
CONTROLS_READY = 'CONTROLS_READY'
CONTROLS_DISCONNECTED = 'CONTROLS_DISCONNECTED'

# --- devices: does each one answer on the network at all? (D-046) ---
# A device that is silent may be switched off, unplugged, or cut off from the
# network, and a ping cannot say which. So its silence is a WARN, and the
# words say all three.
ARM_NETWORK_UP = 'ARM_NETWORK_UP'
ARM_NETWORK_DOWN = 'ARM_NETWORK_DOWN'
CAMERA_NETWORK_UP = 'CAMERA_NETWORK_UP'
CAMERA_NETWORK_DOWN = 'CAMERA_NETWORK_DOWN'
LIGHTS_NETWORK_UP = 'LIGHTS_NETWORK_UP'
LIGHTS_NETWORK_DOWN = 'LIGHTS_NETWORK_DOWN'

DEVICE_CODES = (
    ARM_NETWORK_UP,
    ARM_NETWORK_DOWN,
    CAMERA_NETWORK_UP,
    CAMERA_NETWORK_DOWN,
    LIGHTS_NETWORK_UP,
    LIGHTS_NETWORK_DOWN,
)

# --- power: did the devices lose their power together? (D-080) ---
# Nothing until a cut has been seen. Then POWER_CUT, an ERROR, while it
# lasts, and POWER_BACK after it, so that the next cut is a change of code,
# which is what the MISSION LOG logs.
POWER_CUT = 'POWER_CUT'
POWER_BACK = 'POWER_BACK'

POWER_CODES = (POWER_CUT, POWER_BACK)

# --- station events: what the station SEES happen, logged by the GUI itself ---
# Never published by a node and never part of the summary line: each one only
# adds a line to the history, so the log says what is going on as well as
# what is wrong. Their words live in the same catalog as everything else a
# child reads. A title may name a value, e.g. {camera} or {step}; LogModel.note
# fills it in.
SUBSYSTEM_CAMERAS = 'cameras'
SUBSYSTEM_CAMERA_COMPUTER = 'camera_computer'
SUBSYSTEM_MISSION = 'mission'
SUBSYSTEM_ARM_POWER = 'arm_power'
SUBSYSTEM_GAMEPAD = 'gamepad'
SUBSYSTEM_PANEL = 'panel'
SUBSYSTEM_CODE = 'code'
SUBSYSTEM_FLASHLIGHT = 'flashlight'
SUBSYSTEM_DOOR = 'door'
SUBSYSTEM_LIDAR = 'lidar'
EVENT_SUBSYSTEMS = (SUBSYSTEM_CAMERAS, SUBSYSTEM_CAMERA_COMPUTER, SUBSYSTEM_MISSION,
                    SUBSYSTEM_ARM_POWER, SUBSYSTEM_GAMEPAD, SUBSYSTEM_PANEL,
                    SUBSYSTEM_CODE, SUBSYSTEM_FLASHLIGHT, SUBSYSTEM_DOOR,
                    SUBSYSTEM_LIDAR)

CAMERA_ON = 'CAMERA_ON'
CAMERA_OFF = 'CAMERA_OFF'
CAMERA_COMPUTER_ON = 'CAMERA_COMPUTER_ON'
CAMERA_COMPUTER_OFF = 'CAMERA_COMPUTER_OFF'
CAMERA_COMPUTER_RESTARTING = 'CAMERA_COMPUTER_RESTARTING'
CAMERA_COMPUTER_STARTING = 'CAMERA_COMPUTER_STARTING'
CAMERA_POWER_FAILED = 'CAMERA_POWER_FAILED'
MISSION_STARTED = 'MISSION_STARTED'
MISSION_STEP = 'MISSION_STEP'
MISSION_COMPLETE = 'MISSION_COMPLETE'
ARM_POWER_ON = 'ARM_POWER_ON'
ARM_POWER_OFF = 'ARM_POWER_OFF'
ARM_POWER_STARTING = 'ARM_POWER_STARTING'
ARM_POWER_STOPPING = 'ARM_POWER_STOPPING'
ARM_POWER_FAILED = 'ARM_POWER_FAILED'
# The screen arm, with the real arm on, left where it was (D-028, D-045).
# Nothing parks the arm by itself since D-045, so ARM_PARKING went with it.
ARM_ON_SCREEN = 'ARM_ON_SCREEN'
ARM_SCREEN_FAILED = 'ARM_SCREEN_FAILED'
# The game controller switched on or off with its Logitech button, or gone
# quiet while it was on (D-027).
GAMEPAD_ON = 'GAMEPAD_ON'
GAMEPAD_OFF = 'GAMEPAD_OFF'
GAMEPAD_DISCONNECTED = 'GAMEPAD_DISCONNECTED'
# The physical control panel heard and in charge, or ignored (THE SCREEN IS
# IN CHARGE, D-079; until then its switch 6), or gone quiet while it was on
# (D-047).
PANEL_ON = 'PANEL_ON'
PANEL_OFF = 'PANEL_OFF'
PANEL_DISCONNECTED = 'PANEL_DISCONNECTED'
# The panel's switch 6, SCREEN MODE, on or off (D-079).
SCREEN_MODE_ON = 'SCREEN_MODE_ON'
SCREEN_MODE_OFF = 'SCREEN_MODE_OFF'
# BLOCK CODE (D-050): switched on or off in the GUI, a program allowed to
# drive or not, and block_bridge gone quiet while one was.
CODE_MODE_ON = 'CODE_MODE_ON'
CODE_MODE_OFF = 'CODE_MODE_OFF'
CODE_ON = 'CODE_ON'
CODE_OFF = 'CODE_OFF'
CODE_DISCONNECTED = 'CODE_DISCONNECTED'
# The flashlight's ESP32 answering, or not (D-056), as flashlight_driver
# says on /station/flashlight/state.
FLASHLIGHT_CONNECTED = 'FLASHLIGHT_CONNECTED'
FLASHLIGHT_DISCONNECTED = 'FLASHLIGHT_DISCONNECTED'
# The enclosure door opened or shut (D-061), as flashlight_driver says on
# /station/door/state.
DOOR_OPEN = 'DOOR_OPEN'
DOOR_CLOSED = 'DOOR_CLOSED'
# The door holding the real arm still, or letting it go (D-061, amended
# 2026-11-30), as cartesian_teleop says on /arm_teleop/door_frozen.
ARM_DOOR_HELD = 'ARM_DOOR_HELD'
ARM_DOOR_FREED = 'ARM_DOOR_FREED'
# The real lidar's scans arriving, or not (docs/lidar.md s22), as
# lidar_remote says on /lidar/state.
LIDAR_CONNECTED = 'LIDAR_CONNECTED'
LIDAR_DISCONNECTED = 'LIDAR_DISCONNECTED'
# A press of SCAN THE ROOM that did not start, and a scan the guard ended
# partway (docs/lidar.md s22), as cartesian_teleop says on
# /arm_teleop/scan_result.
SCAN_NOT_STARTED = 'SCAN_NOT_STARTED'
SCAN_STOPPED = 'SCAN_STOPPED'

EVENT_CODES = (
    CAMERA_ON,
    CAMERA_OFF,
    CAMERA_COMPUTER_ON,
    CAMERA_COMPUTER_OFF,
    CAMERA_COMPUTER_RESTARTING,
    CAMERA_COMPUTER_STARTING,
    CAMERA_POWER_FAILED,
    MISSION_STARTED,
    MISSION_STEP,
    MISSION_COMPLETE,
    ARM_POWER_ON,
    ARM_POWER_OFF,
    ARM_POWER_STARTING,
    ARM_POWER_STOPPING,
    ARM_POWER_FAILED,
    ARM_ON_SCREEN,
    ARM_SCREEN_FAILED,
    GAMEPAD_ON,
    GAMEPAD_OFF,
    GAMEPAD_DISCONNECTED,
    PANEL_ON,
    PANEL_OFF,
    PANEL_DISCONNECTED,
    SCREEN_MODE_ON,
    SCREEN_MODE_OFF,
    CODE_MODE_ON,
    CODE_MODE_OFF,
    CODE_ON,
    CODE_OFF,
    CODE_DISCONNECTED,
    FLASHLIGHT_CONNECTED,
    FLASHLIGHT_DISCONNECTED,
    DOOR_OPEN,
    DOOR_CLOSED,
    ARM_DOOR_HELD,
    ARM_DOOR_FREED,
    LIDAR_CONNECTED,
    LIDAR_DISCONNECTED,
    SCAN_NOT_STARTED,
    SCAN_STOPPED,
)

ALL_CODES = (
    CONTROLLERS_READY,
    WAITING_FOR_CONTROLLERS,
    CONTROLLER_NOT_ACTIVE,
    ARM_READY,
    ARM_NOT_RESPONDING,
    ARM_FEEDBACK_LOST,
    ARM_STOPPED,
    ARM_AT_WALL,
    ARM_INTO_ITSELF,
    ARM_TOUCHING,
    ARM_HIT_HARD,
    ARM_PUSHING_HARD,
    CONTROLS_READY,
    CONTROLS_DISCONNECTED,
    *DEVICE_CODES,
    *POWER_CODES,
    *EVENT_CODES,
)


def load_catalog(path: Path | None = None) -> dict:
    """Read the student-facing text catalog.

    Deliberately NOT soft-failing the way config.load_config does. A missing
    catalog is a packaging bug that would otherwise surface as a station full
    of blank log lines, which is far harder to diagnose than a startup error.
    """
    path = path or CATALOG_PATH
    with open(path, encoding='utf-8') as handle:
        return yaml.safe_load(handle) or {}
