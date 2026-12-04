"""The station's volume: one slider over every sound it makes (D-033, amended 2026-11-11).

The user, 2026-11-11: "can we add a slider in the controls gui that controls
volume of the gui?". The slider is in the CONTROLS panel, beside the
flashlight's (ui/volume.py). This module is what the GUI and the sound node
share: no Qt and no ROS.

**It scales the station's own levels.** Each of the
sound node's players already has a gain inside its own pipeline (music.py
says why never on the stream): the music's, the voice's, each object's
sound and the static. The slider's gain multiplies every one of them. So
the voice stays as far above the music at any setting, and the panel's
speakers (D-060), which play a copy of this machine's output, are given the
same setting. That last is by construction, since the gain is applied
before the sound leaves the node; nobody has listened to it.

**The computer's own volume is put at full as the station starts**
(`set_desktop_volume`, below; the user, 2026-12-04: "can you make computer
volume default to max that way panel control gets full range"). The
computer's volume and the slider are two controls, one after the other,
and with the computer's turned down the slider's lower part was silent.
The sound node sets it once, as it starts; turned down after that, it stays
down until the next start.

**At 100% the station sounds as it did before the slider.** 100% is the
default, and what a missing or unreadable file means.

**The slider's position is not its gain: gain = level ** 3.** That is the
curve of the desktop's own volume. Read on this OptiPlex, 2026-11-11:
`wpctl get-volume` said 0.23 for a sink whose `channelVolumes` were
0.012425, which is 0.2316 cubed. So half way is -18 dB, where a straight
line would be -6 dB and leave most of the slider's travel loud. How it
sounds to a child at each setting: not listened to.

The level is kept in ~/.config/arm_station/volume, one number from 0 to 1,
written by the GUI (by rename) once the slider has been still for a moment.
The sound node reads it too as it starts, so it never plays at 100% while
the GUI's latched level is on its way.
"""

import math
import os
from pathlib import Path
import re
import subprocess

# The slider's level: std_msgs/Float32, 0 silent to 1 the station's normal
# levels, LATCHED, from the GUI. The sound node follows it. The position,
# not the gain: `gain` below turns one into the other, in the node.
TOPIC = '/station/sound/volume'
SETTINGS_FILE = 'volume'
DEFAULT_LEVEL = 1.0

# The computer's own volume as the station starts, on wpctl's scale (the
# desktop's, cubed like `gain`): 1.0 is the output at its full, 0 dB. The
# sound node's `desktop_volume` parameter; below 0 leaves it alone.
DESKTOP_VOLUME = 1.0
DESKTOP_SINK = '@DEFAULT_AUDIO_SINK@'
WPCTL_TIMEOUT_S = 5.0


def clamp(level) -> float:
    """`level` held to 0..1; anything that is not a number is the default."""
    try:
        level = float(level)
    except (TypeError, ValueError):
        return DEFAULT_LEVEL
    if not math.isfinite(level):
        return DEFAULT_LEVEL
    return max(0.0, min(1.0, level))


def gain(level) -> float:
    """What every one of the station's levels is multiplied by at `level`."""
    return clamp(level) ** 3


def settings_file(config_home=None) -> Path:
    """Return where the level is kept."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / SETTINGS_FILE


def read_level(config_home=None) -> float:
    """The slider's level as last left; 1.0 with no file, or one that makes no sense."""
    try:
        words = settings_file(config_home).read_text(encoding='utf-8').split()
    except (OSError, UnicodeDecodeError):
        return DEFAULT_LEVEL
    return clamp(words[0]) if words else DEFAULT_LEVEL


def save_level(level, config_home=None) -> Path:
    """Keep the level, written by rename so a reader never sees it half written."""
    path = settings_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(f'{clamp(level):.3f}\n', encoding='utf-8')
    os.replace(temp, path)
    return path


def read_desktop_volume(text):
    """`wpctl get-volume`'s answer as (volume, muted), or None if it is not one."""
    found = re.match(r'Volume: ([0-9.]+)( \[MUTED\])?$', str(text).strip())
    return (float(found.group(1)), bool(found.group(2))) if found else None


def set_desktop_volume(level=DESKTOP_VOLUME, run=subprocess.run) -> str:
    """Put the computer's default output at `level` and unmute it; return the log's line.

    Never raises: on a machine with no wpctl or no sound server the volume
    is left as it was, and the line says why. `run` is subprocess.run's
    stand-in for the tests, so that no test moves this machine's volume.
    """
    level = max(0.0, min(1.0, float(level)))

    def wpctl(*words):
        try:
            done = run(['wpctl', *words], capture_output=True, text=True,
                       timeout=WPCTL_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as e:
            return None, f'wpctl {words[0]}: {e}'
        if done.returncode != 0:
            why = (done.stderr or done.stdout or '').strip() or f'exit {done.returncode}'
            return None, f'wpctl {words[0]}: {why}'
        return done.stdout, None

    out, problem = wpctl('get-volume', DESKTOP_SINK)
    before = read_desktop_volume(out) if out is not None else None
    if before is None:
        return f'desktop volume: left alone ({problem or f"read {out.strip()!r}"})'
    for words in (('set-volume', DESKTOP_SINK, f'{level:.2f}'), ('set-mute', DESKTOP_SINK, '0')):
        out, problem = wpctl(*words)
        if problem:
            return f'desktop volume: {before[0]:.2f}, not changed ({problem})'
    out, problem = wpctl('get-volume', DESKTOP_SINK)
    after = read_desktop_volume(out) if out is not None else None
    was = f'{before[0]:.2f}' + (' muted' if before[1] else '')
    if after is None or abs(after[0] - level) > 0.005 or after[1]:
        now = problem or (out or '').strip()
        return f'desktop volume: {was}, asked for {level:.2f}, now reads {now!r}'
    return f'desktop volume: {was} -> {after[0]:.2f}'
