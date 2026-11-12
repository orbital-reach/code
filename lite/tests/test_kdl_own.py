"""
What station_lite.kdl must hold with itself, checked with no real PyKDL.

lite/tests_against_real/test_kdl.py compares it with the real library; these
are the checks a school laptop can run too.
"""

import math
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import PyKDL

from station_lite import kdl

URDF_DIR = Path(__file__).resolve().parents[1] / 'data' / 'urdf'
TOOLS = ('none', 'flexible_gripper', 'adaptive_gripper', 'lidar', 'magnet')


def test_pykdl_is_the_stand_in_here_and_ros_is_nowhere():
    assert PyKDL.__file__.endswith('lite/standins/PyKDL.py'), PyKDL.__file__
    assert PyKDL.Vector is kdl.Vector
    assert PyKDL.ChainIkSolverPos_LMA is kdl.ChainIkSolverPos_LMA
    for name in kdl.__all__:
        assert getattr(PyKDL, name) is getattr(kdl, name), name


def chain_for(tool):
    """Build the tool's chain from base_link to tcp, as teleop builds one."""
    root = ET.parse(URDF_DIR / f'{tool}.urdf').getroot()
    by_child = {j.find('child').get('link'): j for j in root.findall('joint')}
    joints, link = [], 'tcp'
    while link != 'base_link':
        joints.append(by_child[link])
        link = by_child[link].find('parent').get('link')
    chain = kdl.Chain()
    for j in reversed(joints):
        origin, axis = j.find('origin'), j.find('axis')
        xyz = [float(v) for v in origin.get('xyz', '0 0 0').split()]
        rpy = [float(v) for v in origin.get('rpy', '0 0 0').split()]
        frame = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
        if j.get('type') == 'revolute':
            turn = frame.M * kdl.Vector(*(float(v) for v in axis.get('xyz').split()))
            joint = kdl.Joint(j.get('name'), frame.p, turn, kdl.Joint.RotAxis)
        else:
            assert j.get('type') == 'fixed', j.get('type')
            joint = kdl.Joint(j.get('name'), kdl.Joint.Fixed)
        chain.addSegment(kdl.Segment(j.get('name'), joint, frame))
    return chain


def jnt(values):
    q = kdl.JntArray(len(values))
    for i, value in enumerate(values):
        q[i] = value
    return q


def test_the_iks_own_get_rot_is_get_rot():
    """The IK's loop reads a turn with its own copy of GetRot, for speed."""
    r = np.random.default_rng(1)
    angles = [0.0, 1e-9, 4e-7, 9e-7, 1.1e-6, 1e-5, 1e-3, 1.0, math.pi - 1e-5,
              math.pi - 2e-7, math.pi] + list(r.uniform(-math.pi, math.pi, 300))
    for angle in angles:
        rotation = kdl.Rotation.Rot(kdl.Vector(*r.uniform(-1, 1, 3)), float(angle))
        turn = rotation.GetRot()
        assert kdl._get_rot(rotation._d) == (turn[0], turn[1], turn[2]), angle
    for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (0, 1, 1), (1, 0, 1)):
        rotation = kdl.Rotation.Rot(kdl.Vector(*axis), math.pi)
        turn = rotation.GetRot()
        assert kdl._get_rot(rotation._d) == (turn[0], turn[1], turn[2]), axis


def test_the_worked_out_chain_agrees_with_going_segment_by_segment():
    """Two ways to the tip: the solvers' multiplied-out form, and the plain one."""
    r = np.random.default_rng(2)
    for tool in TOOLS:
        chain = chain_for(tool)
        compiled = chain._compile()
        assert compiled.n == chain.getNrOfJoints() == 6
        for _ in range(200):
            q = r.uniform(-3, 3, 6)
            _frames, tip = compiled.frames(q)
            rotation, position = kdl._forward(compiled.segments, q, len(compiled.segments))
            np.testing.assert_allclose(tip[:3, :3], rotation, atol=1e-13, err_msg=tool)
            np.testing.assert_allclose(tip[:3, 3], position, atol=1e-13, err_msg=tool)
            np.testing.assert_allclose(tip[3], [0, 0, 0, 1], atol=0)


def test_adding_a_segment_works_the_chain_out_again():
    chain = chain_for('none')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    before = kdl.Frame()
    assert fk.JntToCart(jnt([0.1] * 6), before) == 0
    chain.addSegment(kdl.Segment('more', kdl.Joint('more', kdl.Joint.Fixed),
                                 kdl.Frame(kdl.Vector(0, 0, 0.1))))
    after = kdl.Frame()
    assert fk.JntToCart(jnt([0.1] * 6), after) == 0
    moved = after.p - before.p
    assert abs(moved.Norm() - 0.1) < 1e-12


def test_ik_lands_on_the_goal_and_says_how_many_steps_it_took():
    chain = chain_for('adaptive_gripper')
    fk = kdl.ChainFkSolverPos_recursive(chain)
    ik = kdl.ChainIkSolverPos_LMA(chain, np.array([1.0, 1.0, 1.0, 0.01, 0.01, 0.01]), 1e-10)
    goal = kdl.Frame()
    fk.JntToCart(jnt([0.3, -0.4, 0.5, 0.2, -0.3, 0.1]), goal)
    out = kdl.JntArray(6)
    assert ik.CartToJnt(jnt([0.29, -0.41, 0.52, 0.2, -0.31, 0.1]), goal, out) == 0
    at = kdl.Frame()
    fk.JntToCart(out, at)
    assert (at.p - goal.p).Norm() < 1e-9
    assert 0 < ik.lastNrOfIter < 60
    assert ik.getError() == 0
    assert ik.strError(-5) == 'The maximum number of iterations is exceeded'
