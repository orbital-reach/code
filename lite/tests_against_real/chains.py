"""The arm's chain, built the way teleop builds it, in whichever library is given."""

from pathlib import Path
import xml.etree.ElementTree as ET

URDF_DIR = Path(__file__).resolve().parents[1] / 'data' / 'urdf'


def _numbers(text, default):
    return [float(v) for v in (text or default).split()]


def urdf_joints(tool='adaptive_gripper', base='base_link', tip='tcp'):
    """List the joints from `base` to `tip` in base-to-tip order, as plain dicts."""
    root = ET.parse(URDF_DIR / f'{tool}.urdf').getroot()
    by_child = {j.find('child').get('link'): j for j in root.findall('joint')}
    joints, link = [], tip
    while link != base:
        j = by_child[link]
        origin, axis, limit = j.find('origin'), j.find('axis'), j.find('limit')
        joints.append({
            'name': j.get('name'),
            'type': j.get('type'),
            'xyz': _numbers(origin.get('xyz') if origin is not None else None, '0 0 0'),
            'rpy': _numbers(origin.get('rpy') if origin is not None else None, '0 0 0'),
            'axis': _numbers(axis.get('xyz') if axis is not None else None, '0 0 1'),
            'limit': ((float(limit.get('lower')), float(limit.get('upper')))
                      if limit is not None and limit.get('lower') else None),
        })
        link = j.find('parent').get('link')
    joints.reverse()
    return joints


def build_chain(lib, joints):
    """cartesian_teleop.build_chain's own construction, for either library."""
    chain = lib.Chain()
    for j in joints:
        frame = lib.Frame(lib.Rotation.RPY(*j['rpy']), lib.Vector(*j['xyz']))
        axis = frame.M * lib.Vector(*j['axis'])
        if j['type'] in ('revolute', 'continuous'):
            joint = lib.Joint(j['name'], frame.p, axis, lib.Joint.RotAxis)
        elif j['type'] == 'prismatic':
            joint = lib.Joint(j['name'], frame.p, axis, lib.Joint.TransAxis)
        else:
            joint = lib.Joint(j['name'], lib.Joint.Fixed)
        chain.addSegment(lib.Segment(j['name'], joint, frame))
    return chain


def limits(joints):
    return [j['limit'] for j in joints if j['type'] != 'fixed']


def jnt(lib, values):
    array = lib.JntArray(len(values))
    for i, value in enumerate(values):
        array[i] = float(value)
    return array
