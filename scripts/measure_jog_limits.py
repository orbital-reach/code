#!/usr/bin/env python3
"""
Measure how far Cartesian jogging actually gets, per direction, per robot.

Replays cartesian_teleop's tick loop offline against the REAL description
that arm_description ships, and reports how far the EE travels before motion
stops and how far off the commanded line it drifts getting there.

Why this exists as a script rather than a note in a doc: every number in
docs/teleop-jog-limits.md was measured against the test arm, and the project
has since moved to a myCobot 280. Numbers in prose go stale silently. Run
this instead:

    python3 scripts/measure_jog_limits.py                  # default model
    python3 scripts/measure_jog_limits.py --model test_arm
    python3 scripts/measure_jog_limits.py --no-relax       # ladder off

Offline on purpose. The live sim clamps at the enclosure bounds and needs the
arm returned to an identical home between directions, neither of which is
what this is asking about - the question here is where the KINEMATICS stop
you, not where the safety box does.
"""
import argparse
import pathlib
import subprocess
import sys

import numpy as np

try:
    import PyKDL as kdl
    from urdf_parser_py.urdf import URDF
    import yaml
except ImportError as exc:                                  # pragma: no cover
    sys.exit(f'{exc} - source your ROS 2 workspace first')

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'src' / 'arm_teleop'))
from arm_teleop.cartesian_teleop import (                   # noqa: E402
    BISECT_ATTEMPTS, DEFAULT_JOINT_VELOCITY, LIMIT_CLAMP_TOL,
    MAX_ORIENTATION_SLIP, ORIENTATION_RELAXATION, TICK_RATE_HZ, build_chain)

DIRECTIONS = [('+x', [1, 0, 0]), ('-x', [-1, 0, 0]),
              ('+y', [0, 1, 0]), ('-y', [0, -1, 0]),
              ('+z', [0, 0, 1]), ('-z', [0, 0, -1])]


def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = float(v)
    return a


def jog(chain, home, lo, hi, step, axes, weight, relax, ticks=4000):
    """One direction. Returns (distance along the commanded axis, off-axis drift)."""
    solvers = [kdl.ChainIkSolverPos_LMA(chain, np.array([1., 1., 1., w, w, w]))
               for w in (weight,) + tuple(relax)]
    fk_solver = kdl.ChainFkSolverPos_recursive(chain)

    def fk(qq):
        f = kdl.Frame()
        fk_solver.JntToCart(_jnt(qq), f)
        return f

    dt = 1.0 / TICK_RATE_HZ
    q = np.array(home, dtype=float)
    target = fk(q)
    start = np.array([target.p[i] for i in range(3)])
    axis = int(np.argmax(np.abs(axes)))

    for _ in range(ticks):
        got = None
        for rung, solver in enumerate(solvers):
            for attempt in range(BISECT_ATTEMPTS):
                cand = kdl.Frame(target)
                cand.p = cand.p + kdl.Vector(
                    *[axes[i] * 0.10 * dt * 0.5 ** attempt for i in range(3)])
                out = kdl.JntArray(len(q))
                if solver.CartToJnt(_jnt(q), cand, out) < 0:
                    continue
                qn = np.array([out[i] for i in range(len(q))])
                if np.abs(np.maximum(lo - qn, 0)
                          + np.minimum(hi - qn, 0)).max() > LIMIT_CLAMP_TOL:
                    continue
                qn = np.clip(qn, lo, hi)
                if (np.abs(qn - q) > step).any():
                    continue
                if rung and kdl.Rotation(
                        fk(qn).M.Inverse() * cand.M).GetRot().Norm() \
                        > MAX_ORIENTATION_SLIP:
                    continue
                got = (qn, cand if rung == 0
                       else kdl.Frame(fk(qn).M, cand.p))
                break
            if got:
                break
        if got is None:
            break
        q, target = got

    end = np.array([fk(q).p[i] for i in range(3)])
    return ((end - start)[axis] * np.sign(axes[axis]),
            float(np.linalg.norm(np.delete(end - start, axis))), q)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='mycobot_280',
                    choices=['mycobot_280', 'test_arm'])
    ap.add_argument('--no-relax', action='store_true',
                    help='exact orientation only - shows the bare wall')
    ap.add_argument('--orientation-weight', type=float, default=0.01)
    args = ap.parse_args()

    urdf_path = REPO / 'src' / 'arm_description' / 'urdf' / 'arm.urdf.xacro'
    urdf = subprocess.run(
        ['xacro', str(urdf_path), f'robot_model:={args.model}'],
        capture_output=True, text=True, check=True).stdout
    robot = URDF.from_xml_string(urdf)
    chain, names, limits, vels = build_chain(robot, 'base_link', 'ee_mount')

    cfg = REPO / 'src' / 'arm_description' / 'config'
    ipf = (cfg / 'initial_positions.yaml' if args.model == 'test_arm'
           else cfg / args.model / 'initial_positions.yaml')
    positions = yaml.safe_load(ipf.read_text())['initial_positions']
    home = [positions[n] for n in names]

    lo = np.array([a for a, _ in limits])
    hi = np.array([b for _, b in limits])
    step = np.array([(v if v else DEFAULT_JOINT_VELOCITY) / TICK_RATE_HZ
                     for v in vels])
    relax = () if args.no_relax else ORIENTATION_RELAXATION

    print(f'model      {args.model}')
    print(f'home       {[round(v, 3) for v in home]}')
    print(f'step/tick  {[round(v, 4) for v in step]} rad '
          f'(from the URDF velocity limits)')
    print(f'relaxation {"OFF - exact orientation only" if args.no_relax else relax}')
    print()
    print(f'{"dir":<5}{"travel (m)":>12}{"off-axis (mm)":>15}   limiting joint')
    total = 0.0
    for label, axes in DIRECTIONS:
        dist, drift, q_end = jog(chain, home, lo, hi, step, axes,
                                 args.orientation_weight, relax)
        total += dist
        at_stop = [names[i] for i in range(len(q_end))
                   if min(q_end[i] - lo[i], hi[i] - q_end[i]) < 1e-2]
        print(f'{label:<5}{dist:>12.4f}{drift * 1000:>15.2f}   '
              f'{", ".join(at_stop) if at_stop else "-"}')
    print(f'\nsummed over the six linear directions: {total:.3f} m')


if __name__ == '__main__':
    main()
