"""The enclosure door's topic and words, as the station uses them (D-061).

The door's magnetic switch is wired to the flashlight's ESP32, so
arm_hardware's flashlight_driver reads it and defines its topic and words.
They are written again here so the GUI imports nothing from arm_hardware,
which it never has; test_door.py reads the driver's file and holds the two
copies together.

**It holds the real arm** (D-061, amended 2026-11-30). The real arm's
cartesian_teleop holds the arm, and gripper_teleop the jaws, while the door
is not reported shut: OPEN, UNKNOWN (the board silent) or nothing heard.
The screen arm flies with the door open. Teleop says when it holds the arm
on FROZEN_TOPIC, which the MISSION LOG shows.

DOOR SENSOR OFF, in the mission list's Options behind the PIN, is for a
broken sensor: the real arm then moves with the door open. The choice is
kept in ~/.config/arm_station/door_sensor, `on` or `off`, and sent LATCHED
on SET_TOPIC, so every SWITCH TO REAL ARM's new teleop has it. No file, or
anything in it but `off`: the sensor is used. As contact_stop.py does.
"""
import os
from pathlib import Path

# What the board last said about the door: std_msgs/String, latched, from
# flashlight_driver, which runs only where flashlight.toml exists. UNKNOWN
# when the board is not answering, or has no door in its firmware.
STATE_TOPIC = '/station/door/state'
OPEN = 'OPEN'
CLOSED = 'CLOSED'
UNKNOWN = 'UNKNOWN'

# cartesian_teleop's (DOOR_SET_TOPIC, DOOR_STOP_TOPIC, DOOR_FROZEN_TOPIC
# there): Options' DOOR SENSOR OFF, teleop's answer, and whether the door
# holds the arm now. Std_msgs/Bool, all latched.
SET_TOPIC = '/arm_teleop/set_door_stop'
STOP_TOPIC = '/arm_teleop/door_stop'
FROZEN_TOPIC = '/arm_teleop/door_frozen'
SETTINGS_FILE = 'door_sensor'
SENSOR_OFF = 'off'
SENSOR_ON = 'on'


def settings_file(config_home=None) -> Path:
    """Return where DOOR SENSOR OFF's choice is kept."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / SETTINGS_FILE


def read_sensor_on(config_home=None) -> bool:
    """Whether the door holds the real arm. True unless Options switched it off."""
    try:
        return settings_file(config_home).read_text(encoding='utf-8').split()[:1] != [SENSOR_OFF]
    except OSError:
        return True


def save_sensor_on(on: bool, config_home=None) -> Path:
    """Keep the choice, written by rename so a reader never sees it half written."""
    path = settings_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text((SENSOR_ON if on else SENSOR_OFF) + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path
