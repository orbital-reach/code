"""Whether the arm stops itself when it hits something hard (D-066, amended 2026-11-11).

`mycobot_bridge` reports a HARD contact on /arm/contact, and `cartesian_teleop`
then holds the arm where it measured and latches the stop. A grown-up can
switch that stop off in the mission list's Options, behind the PIN, in case
the detector turns out to stop the arm when nothing was hit. Detection goes
on: the station still shows every contact in red.

The choice is kept in ~/.config/arm_station/contact_stop, `on` or `off`, and
sent LATCHED on SET_TOPIC, so a teleop started after the station (every
SWITCH TO REAL ARM) still has it. No file, or anything in it but `off`: the
stop is on. Teleop answers on STATE_TOPIC, which the supervisor reads to
choose its words on a HARD.
"""
import os
from pathlib import Path

SET_TOPIC = '/arm_teleop/set_contact_stop'
STATE_TOPIC = '/arm_teleop/contact_stop'
SETTINGS_FILE = 'contact_stop'
OFF = 'off'
ON = 'on'


def settings_file(config_home=None) -> Path:
    """Return where the choice is kept."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / SETTINGS_FILE


def read_stop_on(config_home=None) -> bool:
    """Whether a hard contact stops the arm. True unless Options switched it off."""
    try:
        return settings_file(config_home).read_text(encoding='utf-8').split()[:1] != [OFF]
    except OSError:
        return True


def save_stop_on(on: bool, config_home=None) -> Path:
    """Keep the choice, written by rename so a reader never sees it half written."""
    path = settings_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text((ON if on else OFF) + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path
