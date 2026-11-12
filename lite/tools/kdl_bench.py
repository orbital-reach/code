#!/usr/bin/env python3
"""
Time Station Lite's numpy PyKDL, beside the real PyKDL where there is one.

The tests say the two agree (lite/tests_against_real/test_kdl.py). This says
what the stand-in costs: one IK solve of the size teleop asks for every tick
(a goal about a hundredth of a radian away, weights 1 1 1 0.01 0.01 0.01,
eps 1e-10), and one forward kinematics call.

    env -i HOME="$HOME" PATH=/usr/bin:/bin taskset -c 0 python3 lite/tools/kdl_bench.py
"""

from pathlib import Path
import sys
import time

import numpy as np

LITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LITE))
sys.path.insert(0, str(LITE / 'tests_against_real'))

from chains import build_chain, jnt, limits, urdf_joints  # noqa: E402,I100
from station_lite import kdl as lite  # noqa: E402

try:
    import PyKDL as real
except ImportError:
    real = None

SOLVES = 300
WEIGHTS = [1.0, 1.0, 1.0, 0.01, 0.01, 0.01]
EPS = 1e-10


def problems(bounds):
    """Return the same starts and goals every run: (start, goal) joint values."""
    rng = np.random.default_rng(1)
    out = []
    for _ in range(SOLVES):
        start = np.array([rng.uniform(lo, hi) for lo, hi in bounds])
        out.append((start, start + rng.normal(0, 0.01, len(bounds))))
    return out


def run(lib, joints, cases):
    """Time `lib` on every case: (ms a solve, microseconds an FK, answers, steps)."""
    chain = build_chain(lib, joints)
    fk = lib.ChainFkSolverPos_recursive(chain)
    ik = lib.ChainIkSolverPos_LMA(chain, np.array(WEIGHTS), EPS)
    n = chain.getNrOfJoints()
    prepared = []
    for start, goal in cases:
        frame = lib.Frame()
        fk.JntToCart(jnt(lib, goal), frame)
        prepared.append((jnt(lib, start), frame))
    answers, steps = [], 0
    began = time.perf_counter()
    for q_start, frame in prepared:
        out = lib.JntArray(n)
        code = ik.CartToJnt(q_start, frame, out)
        answers.append((code, [out[i] for i in range(n)]))
        steps += getattr(ik, 'lastNrOfIter', 0)
    solve_ms = 1000 * (time.perf_counter() - began) / len(prepared)
    frame = lib.Frame()
    began = time.perf_counter()
    for _ in range(10):
        for q_start, _goal in prepared:
            fk.JntToCart(q_start, frame)
    fk_us = 1e6 * (time.perf_counter() - began) / (10 * len(prepared))
    return solve_ms, fk_us, answers, steps / len(prepared)


def main() -> int:
    joints = urdf_joints('adaptive_gripper')
    cases = problems(limits(joints))
    ours = run(lite, joints, cases)
    print(f'ours   {ours[0]:.3f} ms a solve, {ours[3]:.1f} steps a solve, '
          f'{1000 * ours[0] / ours[3]:.0f} us a step, FK {ours[1]:.1f} us')
    if real is None:
        print('no real PyKDL here to compare with')
        return 0
    theirs = run(real, joints, cases)
    print(f'PyKDL  {theirs[0]:.3f} ms a solve, FK {theirs[1]:.1f} us')
    same_codes = sum(1 for a, b in zip(ours[2], theirs[2]) if a[0] == b[0])
    worst = max(max(abs(x - y) for x, y in zip(a[1], b[1]))
                for a, b in zip(ours[2], theirs[2]) if a[0] == b[0] == 0)
    print(f'{same_codes} of {len(cases)} return codes the same; where both solved, '
          f'joint values differ by {worst:.2e} rad at most')
    print(f'ours takes {ours[0] / theirs[0]:.1f} times as long a solve')
    return 0


if __name__ == '__main__':
    sys.exit(main())
