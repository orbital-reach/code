"""The lighting between missions, chosen in Options (D-030, 2026-10-30).

No Qt and no ROS. Kept per machine, beside the song for between missions:

    ~/.config/arm_station/idle_lighting.json    {"lighting": <as in mission.json>}

The lighting is stored in a mission's own form (missions/model.py), so it is
read and checked the same way, and the editor that sets a mission's lighting
sets this one. It names strips by their id in lights.toml, which is why it is
per machine and not in the data folder that missions travel in.

**No file, or no lighting in it, is the station's usual dim white**, from
lights.toml. So is a file that cannot be read: a broken choice must never
leave the room dark or stop the station.
"""

import json
import os
from pathlib import Path

from arm_station.missions import model

IDLE_FILE = 'idle_lighting.json'


def idle_file(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / IDLE_FILE


def read_idle_lighting(config_home=None) -> model.Lighting | None:
    """The lighting between missions, or None for the usual dim white."""
    try:
        raw = json.loads(idle_file(config_home).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    lighting, _problems = model.lighting_from_dict(raw.get('lighting'))
    return lighting


def save_idle_lighting(lighting: model.Lighting | None, config_home=None) -> Path:
    """Save the choice (None: the usual dim white), all at once."""
    path = idle_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps({'lighting': model.lighting_to_dict(lighting)}, indent=1)
                    + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path
