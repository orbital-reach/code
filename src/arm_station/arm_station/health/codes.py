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

# --- input: is anything publishing /joy? ---
CONTROLS_READY = 'CONTROLS_READY'
CONTROLS_DISCONNECTED = 'CONTROLS_DISCONNECTED'

ALL_CODES = (
    CONTROLLERS_READY,
    WAITING_FOR_CONTROLLERS,
    CONTROLLER_NOT_ACTIVE,
    ARM_READY,
    ARM_NOT_RESPONDING,
    ARM_FEEDBACK_LOST,
    ARM_STOPPED,
    ARM_AT_WALL,
    CONTROLS_READY,
    CONTROLS_DISCONNECTED,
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
