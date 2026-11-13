#!/usr/bin/env python3
"""
Print, as JSON, everything the station reads from a parsed URDF, for each tool.

Given whichever `URDF` class is importable: urdf_parser_py's under a sourced
ROS (test_urdf.py runs this file so), Station Lite's from the test itself.
"""

import json
from pathlib import Path
import sys

URDF_DIR = Path(__file__).resolve().parents[1] / 'data' / 'urdf'
TOOLS = ('none', 'flexible_gripper', 'adaptive_gripper', 'lidar', 'magnet')


def plain(value):
    return list(value) if value is not None and not isinstance(value, (str, float)) else value


def dump(urdf_class):
    """Return {tool: what the station reads of it}."""
    out = {}
    for tool in TOOLS:
        robot = urdf_class.from_xml_string((URDF_DIR / f'{tool}.urdf').read_text())
        joints = []
        for j in robot.joints:
            joints.append({
                'name': j.name, 'type': j.type, 'parent': j.parent, 'child': j.child,
                'origin': None if j.origin is None else
                {'xyz': plain(j.origin.xyz), 'rpy': plain(j.origin.rpy)},
                'axis': plain(j.axis),
                'limit': None if j.limit is None else
                {'lower': j.limit.lower, 'upper': j.limit.upper,
                 'velocity': j.limit.velocity, 'effort': j.limit.effort},
                'mimic': None if j.mimic is None else
                {'joint': j.mimic.joint, 'multiplier': j.mimic.multiplier,
                 'offset': j.mimic.offset},
            })
        collisions = {}
        for link in robot.links:
            collisions[link.name] = [{
                'origin': None if c.origin is None else
                {'xyz': plain(c.origin.xyz), 'rpy': plain(c.origin.rpy)},
                'shape': type(c.geometry).__name__,
                # Every attribute teleop tells the shapes apart by.
                'has': [a for a in ('size', 'length', 'radius', 'filename')
                        if hasattr(c.geometry, a)],
                'size': plain(getattr(c.geometry, 'size', None)),
                'radius': getattr(c.geometry, 'radius', None),
                'length': getattr(c.geometry, 'length', None),
            } for c in link.collisions]
        out[tool] = {
            'collisions': collisions,
            'name': robot.name, 'joints': joints,
            'links': [link.name for link in robot.links],
            'joint_map': sorted(robot.joint_map), 'link_map': sorted(robot.link_map),
            'root': robot.get_root(),
        }
    return out


if __name__ == '__main__':
    from urdf_parser_py.urdf import URDF
    if 'lite' in sys.modules['urdf_parser_py.urdf'].__file__:
        raise SystemExit('this must run on the real urdf_parser_py')
    json.dump(dump(URDF), sys.stdout)
