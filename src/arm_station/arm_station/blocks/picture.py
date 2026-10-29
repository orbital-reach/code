"""The arm, as block_bridge sends it to TurboWarp's stage (D-050).

The extension draws a stick picture of the arm on the stage, from the ARM
VIEW's viewpoint. This module says what goes into it, from TF: the chain of
frames from the base to the tool, each jaw as a line, the tool point, and the
enclosure while its walls are on. No ROS here, so it is tested on plain data.

One message, metres in base_link (x forward, y left, z up):

    {"picture": {"chain": [[x, y, z], ...],     base first
                 "jaws": [[[x, y, z], [x, y, z]], ...],   pivot, tip
                 "tool": [x, y, z],
                 "box": [[x, y, z], [x, y, z]] or null}}  interior min, max
"""

from pathlib import Path

import yaml

# Frames closer than this to the one before are one point in the picture:
# fixed mounts sit on top of each other (ee_mount on link6's flange).
SAME_POINT_M = 0.003
# Rounded to a tenth of a millimetre: steadier than that is noise, and it
# keeps a still arm's message the same from tick to tick, so it is not resent.
PLACES = 4


def parents_from_yaml(text: str) -> dict:
    """{frame: parent} from tf2's all_frames_as_yaml(). Empty if unreadable."""
    try:
        frames = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {}
    if not isinstance(frames, dict):
        return {}
    return {name: info['parent'] for name, info in frames.items()
            if isinstance(info, dict) and 'parent' in info}


def chain_to(parents: dict, base: str, tip: str):
    """The frames from base to tip, base first; None if tip is not under base."""
    chain = [tip]
    seen = {tip}
    while chain[-1] != base:
        parent = parents.get(chain[-1])
        if parent is None or parent in seen:
            return None
        chain.append(parent)
        seen.add(parent)
    chain.reverse()
    return chain


def drawn_chain(chain, parents: dict, jaws):
    """The frames the arm's line is drawn through.

    With jaws, it ends at the frame the jaws hang from, so the line does not
    run on between them to the tool point, which the picture marks on its own.
    """
    hubs = [parents.get(jaw) for jaw in jaws]
    for i, frame in enumerate(chain):
        if frame in hubs:
            return chain[:i + 1]
    return chain


def _round(point):
    return [round(float(v), PLACES) for v in point]


def thin(points, gap: float = SAME_POINT_M):
    """The points, without any that sit on the one before."""
    kept = []
    for point in points:
        if kept and sum((a - b) ** 2 for a, b in zip(point, kept[-1])) < gap * gap:
            continue
        kept.append(point)
    return kept


def jaw_line(pivot, z_axis, length: float):
    """A jaw: from its pivot, along its own z, as far as its tip."""
    return [pivot, [p + length * a for p, a in zip(pivot, z_axis)]]


def message(chain_points, jaw_lines, tool, box):
    """The picture message, rounded so a still arm sends the same text."""
    return {'picture': {
        'chain': [_round(p) for p in thin(chain_points)],
        'jaws': [[_round(a), _round(b)] for a, b in jaw_lines],
        'tool': _round(tool) if tool is not None else None,
        'box': [_round(box[0]), _round(box[1])] if box is not None else None,
    }}


def read_enclosure(path):
    """(interior_min, interior_max) from arm_description's enclosure.yaml.

    None when the file cannot be read: the picture then has no walls.
    """
    try:
        data = yaml.safe_load(Path(path).read_text())
        params = data['enclosure']['ros__parameters']
        lo, hi = params['interior_min'], params['interior_max']
        return [float(v) for v in lo], [float(v) for v in hi]
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return None
