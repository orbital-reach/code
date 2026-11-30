"""The arm, as block_bridge sends it to TurboWarp's stage (D-050).

The extension draws the arm on the stage, from the ARM VIEW's viewpoint: the
same 3D models RViz draws, placed where TF says each link is, and a stick
picture where it cannot draw 3D. This module says what goes into it: the
models, from the robot description; each link's pose, the chain of frames
from the base to the tool, each jaw as a line and the tool point, from TF;
and the enclosure while its walls are on. No ROS here, so it is tested on
plain data.

Two messages, metres in base_link (x forward, y left, z up):

    {"model": {"visuals": [...]}}       urdf_visuals(), when it changes
    {"picture": {"chain": [[x, y, z], ...],     base first
                 "jaws": [[[x, y, z], [x, y, z]], ...],   pivot, tip
                 "tool": [x, y, z],
                 "box": [[x, y, z], [x, y, z]] or null,   interior min, max
                 "links": {link: [x, y, z, qx, qy, qz, qw]},
                 "tool_axis": [x, y, z] or null,
                 "floor": z}}                     the floor, walls or not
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


def message(chain_points, jaw_lines, tool, box, links=None, tool_axis=None, floor=0.0):
    """The picture message, rounded so a still arm sends the same text.

    `links` is {link: link_pose(...)} for the links with something to draw;
    `tool_axis` the tool's +z in base_link, which way the flashlight shines;
    `floor` the floor's height in base_link, sent with the walls hidden too:
    the stage draws the floor there, and counts z up from it (2026-11-30).
    """
    return {'picture': {
        'chain': [_round(p) for p in thin(chain_points)],
        'jaws': [[_round(a), _round(b)] for a, b in jaw_lines],
        'tool': _round(tool) if tool is not None else None,
        'box': [_round(box[0]), _round(box[1])] if box is not None else None,
        'links': links or {},
        'tool_axis': _round(tool_axis) if tool_axis is not None else None,
        'floor': round(float(floor), 4),
    }}


def mesh_url(filename: str):
    """'package://pkg/a/b.dae' as the bridge serves it, '/mesh/pkg/a/b.dae'.

    None for anything else: the picture has no use for a file path on disk,
    and the bridge serves only from packages' share folders.
    """
    prefix = 'package://'
    if not filename.startswith(prefix):
        return None
    rest = filename[len(prefix):]
    if '/' not in rest or '..' in rest.split('/'):
        return None
    return '/mesh/' + rest


def _floats(text, count, default):
    try:
        values = [float(v) for v in (text or '').split()]
    except ValueError:
        return list(default)
    return values if len(values) == count else list(default)


def urdf_visuals(text: str):
    """What RViz draws for each link, from the robot description's URDF.

    [{'link', 'shape' ('mesh', 'box', 'cylinder' or 'sphere'), 'url' or
    'size', 'xyz', 'rpy', 'scale', 'rgba'}]; rgba None where the mesh brings
    its own colours. Empty if the URDF cannot be read.
    """
    import xml.etree.ElementTree as ET
    try:
        robot = ET.fromstring(text)
    except ET.ParseError:
        return []
    named = {}
    for material in robot.findall('material'):
        colour = material.find('color')
        if colour is not None:
            named[material.get('name')] = colour.get('rgba')
    visuals = []
    for link in robot.findall('link'):
        for visual in link.findall('visual'):
            geometry = visual.find('geometry')
            if geometry is None or len(geometry) == 0:
                continue
            shape = geometry[0]
            found = {'link': link.get('name'), 'shape': shape.tag}
            if shape.tag == 'mesh':
                url = mesh_url(shape.get('filename', ''))
                if url is None:
                    continue
                found['url'] = url
                found['scale'] = _floats(shape.get('scale'), 3, (1, 1, 1))
            elif shape.tag == 'box':
                found['size'] = _floats(shape.get('size'), 3, (0, 0, 0))
            elif shape.tag in ('cylinder', 'sphere'):
                found['size'] = [float(shape.get('radius', 0)),
                                 float(shape.get('length', 0))]
            else:
                continue
            origin = visual.find('origin')
            found['xyz'] = _floats(origin.get('xyz') if origin is not None else None,
                                   3, (0, 0, 0))
            found['rpy'] = _floats(origin.get('rpy') if origin is not None else None,
                                   3, (0, 0, 0))
            rgba = None
            material = visual.find('material')
            if material is not None:
                colour = material.find('color')
                rgba = colour.get('rgba') if colour is not None else named.get(
                    material.get('name'))
            found['rgba'] = _floats(rgba, 4, (0, 0, 0, 0)) if rgba else None
            visuals.append(found)
    return visuals


def link_pose(position, quaternion):
    """[x, y, z, qx, qy, qz, qw], rounded like the rest of the picture."""
    return _round(list(position) + list(quaternion))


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
