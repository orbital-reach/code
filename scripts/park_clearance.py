"""READ-ONLY: computes, moves nothing. Run with ROS + the workspace sourced:
    python3 scripts/park_clearance.py

Where every link's collision box sits, by FK, in the home and park poses.

Bare flange first, as a control: the docs say that in the park pose link5 is
5.4 cm under the floor bound (z = 0.020, the enclosure floor plus the 20 mm
body margin) and the tool 7 mm below the base plane. Then the flexible gripper.
"""
import itertools
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain
import numpy as np
import PyKDL as kdl
from urdf_parser_py.urdf import URDF, Box, Cylinder
import xacro
import yaml

share = pathlib.Path(get_package_share_directory('arm_description'))
cfg = yaml.safe_load(open(pathlib.Path(get_package_share_directory('arm_hardware'))
                          / 'config' / 'mycobot_teleop.yaml'))
params = cfg['cartesian_teleop']['ros__parameters']
POSES = {'home': params['home_positions'], 'park': params['park_positions']}


def robot_for(ee):
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280', 'end_effector': ee})
    return URDF.from_xml_string(doc.toxml())


def corners(collision):
    g = collision.geometry
    if isinstance(g, Box):
        h = np.array(g.size) / 2
    elif isinstance(g, Cylinder):
        h = np.array([g.radius, g.radius, g.length / 2])
    else:
        return []
    o = collision.origin
    xyz = np.array(o.xyz if o is not None and o.xyz else [0, 0, 0])
    rpy = o.rpy if o is not None and o.rpy else [0, 0, 0]
    R = kdl.Rotation.RPY(*rpy)
    pts = []
    for s in itertools.product((-1, 1), repeat=3):
        v = R * kdl.Vector(*(h * np.array(s)))
        pts.append(np.array([v[0], v[1], v[2]]) + xyz)
    return pts


def frame_of(robot, link, q_by_name):
    chain, names, _, _ = build_chain(robot, 'base_link', link)
    q = kdl.JntArray(len(names))
    for i, n in enumerate(names):
        q[i] = q_by_name.get(n, 0.0)
    f = kdl.Frame()
    kdl.ChainFkSolverPos_recursive(chain).JntToCart(q, f)
    return f


def report(ee, pose, gripper=None):
    robot = robot_for(ee)
    q = dict(zip(['joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'joint6'], POSES[pose]))
    if gripper is not None:
        q['gripper_joint'] = gripper
    print(f'--- end_effector={ee} pose={pose}' + (f' gripper_joint={gripper:.3f}' if gripper is not None else ''))
    lowest = []
    for link in robot.links:
        if not link.collisions or link.name == 'base_link':
            continue
        try:
            f = frame_of(robot, link.name, q)
        except Exception as e:                       # noqa: BLE001
            print(f'   {link.name}: no chain ({e})')
            continue
        zs = []
        for c in link.collisions:
            for p in corners(c):
                w = f * kdl.Vector(*p)
                zs.append((w[2], w[0], w[1]))
        if zs:
            z, x, y = min(zs)
            lowest.append((z, link.name, x, y))
    for z, name, x, y in sorted(lowest)[:8]:
        print(f'   {name:28s} lowest corner z={z * 1000:7.1f} mm  at x={x * 1000:6.1f} y={y * 1000:6.1f}')
    for tip in ('ee_mount', 'tcp'):
        try:
            f = frame_of(robot, tip, q)
            print(f'   {tip:28s} origin z={f.p[2] * 1000:7.1f} mm  at x={f.p[0] * 1000:6.1f} y={f.p[1] * 1000:6.1f}')
        except Exception:                            # noqa: BLE001
            pass


report('none', 'park')
report('none', 'home')
fg = yaml.safe_load(open(share / 'config' / 'end_effectors' / 'flexible_gripper.yaml'))['flexible_gripper']
for g in (fg['open_angle'], 0.0):
    report('flexible_gripper', 'park', g)
report('flexible_gripper', 'home', fg['open_angle'])
