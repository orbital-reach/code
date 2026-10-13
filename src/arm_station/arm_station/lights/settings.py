"""Which LED strips this machine has, and how to drive them.

Read from ~/.config/arm_station/lights.toml, per machine like ros.env: which
strip is the ceiling, and how bright "dim" should look inside the enclosure,
are facts of one trailer, not of the source tree. docs/led-strips/ has an
example file and the hardware.

A machine with no lights.toml has no lights: the lights node reports
NOT_CONFIGURED and does nothing else. Like config.py, a bad value never stops
the station. It falls back to the default and says what it skipped.
"""

from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import re
import tomllib

# The firmware has strips 1-8: four outputs on each of two decoders.
MAX_OUTPUT = 8


def lights_path() -> Path:
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'lights.toml'


@dataclass(frozen=True)
class Strip:
    id: str      # what a mission stores, e.g. "ceiling"
    label: str   # what a teacher sees, e.g. "Ceiling"
    output: int  # its number in the firmware: "Strip 3" is decoder 1, output 3


@dataclass(frozen=True)
class Curve:
    """How a brightness the eye sees (0-1) becomes a DMX level (0-255).

    Tuned inside the enclosure, not on the bench: the same level looks
    different there. On the bench DMX 1 was already visible (2026-10-12).
    """

    min_level: int = 1   # the level for the faintest brightness above zero
    gamma: float = 2.2   # 1 is linear; larger gives the dim end more steps


@dataclass(frozen=True)
class LightSettings:
    host: str                       # the ESP32, by address: .local names have failed
    secrets: Path                   # ESPHome's secrets.yaml, for web_password
    strips: tuple[Strip, ...]
    curve: Curve = field(default_factory=Curve)
    # A screen colour is sRGB, the LEDs are linear: (255, 128, 0) means a
    # quarter-strength green on screen, not half. 1.0 sends it as typed.
    color_gamma: float = 2.2
    transition_s: float = 1.0       # fade between one scene and the next
    default_color: tuple[int, int, int] = (255, 255, 255)
    # The station's dim white. 0.4 maps to about DMX 34 through the default
    # curve, near the firmware's own power-up white (38).
    default_brightness: float = 0.4
    # The Matter node id of the smart plug powering the decoder (and later the
    # ESP32), or None for lights with no plug the station switches.
    plug_node: int | None = None

    def strip(self, strip_id: str) -> Strip | None:
        return next((s for s in self.strips if s.id == strip_id), None)


def parse_color(text) -> tuple[int, int, int] | None:
    """'#RRGGBB' to (r, g, b), or None."""
    if isinstance(text, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}', text):
        return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
    return None


def _number(raw, key, default, low, high, problems, cast=float, section=''):
    value = raw.get(key, default)
    key = section + key
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        problems.append(f'{key}: not a number, using {default}')
        return default
    if not (math.isfinite(value) and low <= value <= high):
        problems.append(f'{key}: {value} is outside {low}-{high}, using {default}')
        return default
    return cast(value)


def _strips(raw_strips, problems) -> tuple[Strip, ...]:
    if not isinstance(raw_strips, list):
        problems.append('strips: no [[strips]] entries')
        return ()
    strips, ids, outputs = [], set(), set()
    for n, entry in enumerate(raw_strips, start=1):
        where = f'strips entry {n}'
        if not isinstance(entry, dict):
            problems.append(f'{where}: not a table, skipped')
            continue
        strip_id, output = entry.get('id'), entry.get('output')
        label = entry.get('label', strip_id)
        if not isinstance(strip_id, str) or not strip_id:
            problems.append(f'{where}: no id, skipped')
        elif strip_id in ids:
            problems.append(f'{where}: id "{strip_id}" is used twice, skipped')
        elif (isinstance(output, bool) or not isinstance(output, int)
              or not 1 <= output <= MAX_OUTPUT):
            problems.append(f'{where}: output must be 1-{MAX_OUTPUT}, skipped')
        elif output in outputs:
            problems.append(f'{where}: output {output} is used twice, skipped')
        else:
            ids.add(strip_id)
            outputs.add(output)
            strips.append(Strip(strip_id, label if isinstance(label, str) else strip_id,
                                output))
    return tuple(strips)


def load_settings(path: Path | None = None) -> tuple[LightSettings | None, list[str]]:
    """The settings, or None if this machine has none; and what was skipped."""
    path = path or lights_path()
    problems: list[str] = []
    try:
        raw = tomllib.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None, []
    except (OSError, tomllib.TOMLDecodeError) as error:
        return None, [f'{path}: {error}']

    host = raw.get('host')
    if not isinstance(host, str) or not host:
        return None, [f'{path}: no host']
    secrets = raw.get('secrets')
    if not isinstance(secrets, str) or not secrets:
        return None, [f'{path}: no secrets (the ESPHome secrets.yaml path)']

    strips = _strips(raw.get('strips'), problems)
    curve_raw = raw.get('curve', {}) if isinstance(raw.get('curve'), dict) else {}
    curve = Curve(
        min_level=_number(curve_raw, 'min_level', 1, 1, 254, problems, int, 'curve.'),
        gamma=_number(curve_raw, 'gamma', 2.2, 0.5, 4.0, problems, section='curve.'))
    default_raw = raw.get('default', {}) if isinstance(raw.get('default'), dict) else {}
    color = parse_color(default_raw.get('color', '#FFFFFF'))
    if color is None:
        problems.append('default.color: not #RRGGBB, using white')
        color = (255, 255, 255)

    return LightSettings(
        host=host,
        secrets=Path(os.path.expanduser(secrets)),
        strips=strips,
        curve=curve,
        color_gamma=_number(raw, 'color_gamma', 2.2, 1.0, 3.0, problems),
        transition_s=_number(raw, 'transition_s', 1.0, 0.0, 10.0, problems),
        default_color=color,
        default_brightness=_number(default_raw, 'brightness', 0.4, 0.0, 1.0, problems,
                                   section='default.'),
        plug_node=_plug_node(raw.get('plug_node'), problems),
    ), problems


def _plug_node(value, problems) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        problems.append('plug_node: not a Matter node number, so no plug')
        return None
    return value
