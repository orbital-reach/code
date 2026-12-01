#!/usr/bin/env python3
"""
How low PARK's way down takes the arm's real shape (D-044, 2026-11-30).

Moves nothing and talks to nothing: it builds a cartesian_teleop node in
this process, on a private ROS domain (set below, before rclpy loads), with
the real arm's description (the tool, and the flange camera, as
arm_stack.sh passes them), enclosure.yaml's floor and bounds, and
mycobot_teleop.yaml's HOME. Teleop's own checks use the URDF's collision
boxes, which are bigger than the arm. This also places the arm's VISUAL
meshes by FK (each mesh's convex hull), to say where the arm itself goes.

  scripts/park_way_survey.py                  survey: random homes
  scripts/park_way_survey.py --home j1 .. j6  one home, in detail

The survey draws --homes homes inside the walls (--seed), counts those whose
straight line into the rest pose dips (_park_line_breach: the rule SET HOME
refused by until 2026-11-30, PATH_TOO_LOW), how many of those lines take the
meshes under the floor, and then plans PARK's way down from the first --plan
of them with teleop's own _advance_park_plan. --rest is the rest pose, rad;
by default the operator's magnet rest pose of 2026-11-20.

Sanity lines come first: link1's mesh bottom (0.0674 m when the meshes are
read right) and the tool point by these meshes' FK against KDL's.

Its first run, 2026-11-30, with the magnet: 300 homes of 625 drawn, 71
lines dip, 51 of them under the floor by the meshes; 30 planned of 30, the
lowest 14.6 mm over the floor, which is the rest pose's own. The floor
(0.070) is ESTIMATED (enclosure.yaml).
"""
import argparse
import os
import pathlib
import re
import struct
import sys
import time
import xml.etree.ElementTree as ET

# A private graph, before rclpy reads the environment: this node must never
# join the station's.
os.environ['ROS_DOMAIN_ID'] = '97'
os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'

REPO = pathlib.Path(__file__).resolve().parents[1]
SRC = REPO / 'src'
sys.path.insert(0, str(SRC / 'arm_teleop'))

from ament_index_python.packages import get_package_share_directory  # noqa: E402
import arm_teleop  # noqa: E402
assert str(SRC / 'arm_teleop') in arm_teleop.__file__, arm_teleop.__file__
from arm_teleop import cartesian_teleop as ct  # noqa: E402
import numpy as np  # noqa: E402
import rclpy  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from scipy.spatial import ConvexHull  # noqa: E402
from urdf_parser_py.urdf import URDF  # noqa: E402
import xacro  # noqa: E402
import yaml  # noqa: E402

MAGNET_REST = [0.6656685767106373, -1.2438961578963585, -1.0445795573186063,
               0.8681267699419796, 1.6074482410867774, -0.7239625737272478]
# As arm_stack.sh's tool_args passes them.
TOOLS = {'none': {}, 'flexible_gripper': {}, 'adaptive_gripper': {},
         'lidar': {'lidar_mount': 'rplidar_c1'},
         'magnet': {'magnet_mount': 'adafruit_3872'}}


# ---- the meshes ------------------------------------------------------------

def resolve(filename):
    m = re.match(r'package://([^/]+)/(.*)', filename)
    if m:
        return SRC / m.group(1) / m.group(2)
    return pathlib.Path(filename[7:] if filename.startswith('file://') else filename)


def dae_points(path):
    root = ET.parse(path).getroot()
    ns = {'c': root.tag.split('}')[0].strip('{')}
    unit = root.find('.//c:asset/c:unit', ns)
    scale = float(unit.get('meter')) if unit is not None else 1.0
    for mat in root.findall('.//c:node/c:matrix', ns):
        m = np.array(mat.text.split(), dtype=float).reshape(4, 4)
        assert np.allclose(m, np.eye(4)), f'{path}: a node transform this reader ignores'
    pts = []
    for geom in root.findall('.//c:library_geometries/c:geometry', ns):
        mesh = geom.find('c:mesh', ns)
        src_id = mesh.find('c:vertices/c:input[@semantic="POSITION"]', ns).get('source')[1:]
        for s in mesh.findall('c:source', ns):
            if s.get('id') == src_id:
                pts.append(np.array(s.find('c:float_array', ns).text.split(),
                                    dtype=float).reshape(-1, 3))
    return np.concatenate(pts) * scale


def stl_points(path):
    data = path.read_bytes()
    if data[:5] == b'solid' and b'facet' in data[:400]:
        return np.array(re.findall(rb'vertex\s+(\S+)\s+(\S+)\s+(\S+)', data), dtype=float)
    count = struct.unpack_from('<I', data, 80)[0]
    out = np.empty((count * 3, 3))
    for n in range(count):
        out[3 * n:3 * n + 3] = np.array(struct.unpack_from('<12f', data, 84 + 50 * n)[3:]
                                        ).reshape(3, 3)
    return out


def transform(xyz, rpy):
    r, p, y = rpy
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    t = np.eye(4)
    t[:3, :3] = [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                 [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                 [-sp, cp * sr, cp * cr]]
    t[:3, 3] = xyz
    return t


def turn(axis, a):
    k = np.array(axis, dtype=float) / np.linalg.norm(axis)
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    t = np.eye(4)
    t[:3, :3] = np.eye(3) + np.sin(a) * kx + (1 - np.cos(a)) * kx @ kx
    return t


def origin(o):
    return transform(o.xyz if o and o.xyz else [0, 0, 0], o.rpy if o and o.rpy else [0, 0, 0])


class MeshArm:
    """Every link's visual mesh (its convex hull's corners), placed by FK over the whole tree."""

    def __init__(self, robot, joint_names):
        self.joint_names = list(joint_names)
        self.joints = {j.name: j for j in robot.joints}
        self.children = {}
        for j in robot.joints:
            self.children.setdefault(j.parent, []).append(j)
        self.local = {}
        for link in robot.links:
            chunks = []
            for v in link.visuals:
                g = v.geometry
                if not hasattr(g, 'filename'):
                    continue
                path = resolve(g.filename)
                pts = dae_points(path) if path.suffix.lower() == '.dae' else stl_points(path)
                pts = pts * (np.array(g.scale) if getattr(g, 'scale', None) else 1.0)
                pts = np.unique(np.round(pts, 7), axis=0)
                pts = pts[ConvexHull(pts).vertices] if len(pts) > 4 else pts
                t = origin(v.origin)
                chunks.append(pts @ t[:3, :3].T + t[:3, 3])
            if chunks:
                self.local[link.name] = np.concatenate(chunks)

    def value(self, j, q):
        if j.mimic is not None:
            return ((j.mimic.multiplier or 1.0) * self.value(self.joints[j.mimic.joint], q)
                    + (j.mimic.offset or 0.0))
        return q[self.joint_names.index(j.name)] if j.name in self.joint_names else 0.0

    def frames(self, q):
        out, stack = {'base_link': np.eye(4)}, ['base_link']
        while stack:
            parent = stack.pop()
            for j in self.children.get(parent, []):
                t = out[parent] @ origin(j.origin)
                if j.type in ('revolute', 'continuous'):
                    t = t @ turn(j.axis, self.value(j, q))
                out[j.child] = t
                stack.append(j.child)
        return out

    def lowest(self, q, skip=('base_link', 'link1')):
        """(z, link): the lowest point of any mesh but the base's and link1's."""
        fr = self.frames(q)
        best = (np.inf, None)
        for name, pts in self.local.items():
            if name not in skip:
                z = float((pts @ fr[name][2, :3]).min() + fr[name][2, 3])
                best = min(best, (z, name))
        return best


# ---- teleop ----------------------------------------------------------------

def teleop(tool, rest):
    share = pathlib.Path(get_package_share_directory('arm_description'))
    mappings = {'robot_model': 'mycobot_280', 'camera_mount': 'none',
                'wrist_camera': 'arducam_flange',
                'end_effector': tool if 'gripper' in tool else 'none', **TOOLS[tool]}
    xml = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings=mappings).toxml()
    bounds = yaml.safe_load((SRC / 'arm_description/config/enclosure.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']
    arm = yaml.safe_load((SRC / 'arm_hardware/config/mycobot_teleop.yaml').read_text())[
        'cartesian_teleop']['ros__parameters']
    key = 'park_positions' if tool == 'none' else f'park_positions_{tool}'
    params = [Parameter('robot_description', Parameter.Type.STRING, xml),
              Parameter('tip_link', Parameter.Type.STRING, 'tcp'),
              Parameter('end_effector', Parameter.Type.STRING, tool),
              Parameter('park_store', Parameter.Type.STRING, 'none'),
              Parameter('floor_z', Parameter.Type.DOUBLE, float(bounds['floor_z'])),
              Parameter('home_positions', Parameter.Type.DOUBLE_ARRAY,
                        [float(v) for v in arm['home_positions']]),
              Parameter(key, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in rest])]
    params += [Parameter(n, Parameter.Type.DOUBLE_ARRAY, [float(v) for v in val])
               for n, val in bounds.items() if n != 'floor_z']
    node = ct.CartesianTeleop(parameter_overrides=params)
    assert node.park_q, f'teleop refused the rest pose {rest} at start'
    return node, MeshArm(URDF.from_xml_string(xml), node.joint_names), float(bounds['floor_z'])


def line(a, b, n=ct.PARK_LINE_SAMPLES):
    return [[x + s * (y - x) for x, y in zip(a, b)] for s in np.linspace(0.0, 1.0, n)]


def dense(start, path, step=0.01):
    out, prev = [], np.asarray(start, dtype=float)
    for w in map(np.asarray, path):
        k = max(1, int(np.ceil(np.max(np.abs(w - prev)) / step)))
        out += [list(prev + (w - prev) * i / k) for i in range(1, k + 1)]
        prev = w
    return out


def planned(node, home):
    """Plan PARK's way down from `home` with teleop's own _advance_park_plan: (path, s)."""
    node.q_cmd = list(home)
    node.park_planner = node.park_path = node.park_valid = None
    t0 = time.monotonic()
    while not node._advance_park_plan():
        if node.park_planner is None:          # it gave up
            return None, time.monotonic() - t0
    return node.park_path, time.monotonic() - t0


def slow_ticks(node, start, path):
    slow = [s * ct.SPEED_SHARES[ct.SPEED_SLOW] for s in node.full_step]
    q, ticks = list(start), 0
    for w in path:
        while max(abs(a - b) for a, b in zip(w, q)) > ct.GOAL_REACHED:
            q, ticks = ct.step_toward(q, w, slow), ticks + 1
    return ticks


def one_home(node, arm, floor, home):
    rest = node.park_q
    breach = node._park_line_breach(rest, home)
    z, link = min(arm.lowest(q) for q in line(home, rest))
    print(f'straight line: dips {breach * 1000:.1f} mm too low by the boxes; '
          f'meshes lowest {(z - floor) * 1000:+.1f} mm over the floor ({link}); '
          f'{slow_ticks(node, home, [rest]) / ct.TICK_RATE_HZ:.1f} s at SLOW')
    path, took = planned(node, home)
    if path is None:
        print(f'planned way: none found ({took:.1f} s)')
        return
    z, link = min(arm.lowest(q) for q in dense(home, path))
    print(f'planned way: {len(path)} waypoints in {took:.1f} s; meshes lowest '
          f'{(z - floor) * 1000:+.1f} mm over the floor ({link}); '
          f'{slow_ticks(node, home, path) / ct.TICK_RATE_HZ:.1f} s at SLOW')


def survey(node, arm, floor, count, plan, seed):
    rest = node.park_q
    lo = np.array([a for a, _ in node.base_limits])
    hi = np.array([b for _, b in node.base_limits])
    rng = np.random.default_rng(seed)
    homes, drawn = [], 0
    while len(homes) < count:
        drawn += 1
        q = list(rng.uniform(lo, hi))
        if node._body_violation(q)[0] <= ct.BODY_SKIN:
            homes.append(q)
    dips = [q for q in homes if node._park_line_breach(rest, q) > ct.PARK_LINE_TOLERANCE]
    under = [min(arm.lowest(p)[0] for p in line(q, rest)) - floor for q in dips]
    print(f'{count} homes inside the walls, of {drawn} drawn (seed {seed})')
    print(f'straight line dips (PATH_TOO_LOW until 2026-11-30): {len(dips)}')
    if dips:
        print(f'  of those, under the floor by the meshes: {sum(u < 0 for u in under)}; '
              f'median {np.median(under) * 1000:+.1f} mm, lowest {min(under) * 1000:+.1f} mm')
    found, lows, times = 0, [], []
    for q in dips[:plan]:
        path, took = planned(node, q)
        times.append(took)
        if path is not None:
            found += 1
            lows.append(min(arm.lowest(p)[0] for p in dense(q, path)) - floor)
    if dips[:plan]:
        print(f'planned ways down, from the first {len(dips[:plan])}: {found} found, '
              f'{min(times):.1f}-{max(times):.1f} s to plan')
    if lows:
        print(f'  meshes lowest on them: {min(lows) * 1000:+.1f} mm over the floor')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--tool', default='magnet', choices=list(TOOLS))
    ap.add_argument('--rest', type=float, nargs=6, default=MAGNET_REST)
    ap.add_argument('--home', type=float, nargs=6)
    ap.add_argument('--homes', type=int, default=300)
    ap.add_argument('--plan', type=int, default=30)
    ap.add_argument('--seed', type=int, default=1)
    args = ap.parse_args()
    rclpy.init()
    try:
        node, arm, floor = teleop(args.tool, args.rest)
        tcp_kdl = node._fk(node.park_q).p
        tcp_mesh = arm.frames(node.park_q)['tcp'][:3, 3]
        link1 = arm.local['link1']
        fr = arm.frames([0.0] * node.n)['link1']
        print(f'sanity: link1 mesh bottom {(link1 @ fr[2, :3]).min() + fr[2, 3]:.4f} m '
              f'(0.0674); tool point FK off KDL by '
              f'{np.linalg.norm(tcp_mesh - [tcp_kdl[i] for i in range(3)]) * 1000:.3f} mm')
        zb, lb = node.hull.lowest(node.fk_solver, node._to_jnt(node.park_q))
        zm, lm = arm.lowest(node.park_q)
        print(f'floor {floor:.3f} m; rest pose lowest: boxes {zb:.4f} ({lb}), '
              f'meshes {zm:.4f} ({lm})')
        if args.home:
            one_home(node, arm, floor, args.home)
        else:
            survey(node, arm, floor, args.homes, args.plan, args.seed)
        node.destroy_node()
    finally:
        rclpy.shutdown()


if __name__ == '__main__':
    main()
