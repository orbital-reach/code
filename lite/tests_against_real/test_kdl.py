"""
station_lite.kdl against the real PyKDL: the same calls, the same numbers.

Lite runs the station's teleop on this module in PyKDL's place (D-069), so
what must hold is not that it is good kinematics but that it is PyKDL's:
quirks, return codes and printed form included. Each test runs one piece of
code twice, once with each library, and compares.

Needs the real PyKDL, so it is skipped where there is none (a school laptop).
"""

import copy
import math
import pickle

from chains import build_chain, jnt, limits, urdf_joints
import numpy as np
import pytest
from station_lite import kdl as lite

real = pytest.importorskip('PyKDL')

TOOLS = ('none', 'flexible_gripper', 'adaptive_gripper', 'lidar', 'magnet')


def test_the_real_library_is_the_compiled_one_and_the_other_is_ours():
    assert real.__file__.endswith('.so'), real.__file__
    assert lite.__file__.endswith('station_lite/kdl.py'), lite.__file__


def numbers(value):
    """Whatever a call gave back, as a flat list of floats."""
    if value is None:
        return []
    if isinstance(value, (bool, int, float)):
        return [float(value)]
    if isinstance(value, (tuple, list)):
        return [n for item in value for n in numbers(item)]
    kind = type(value).__name__
    if kind == 'Vector':
        return [value[0], value[1], value[2]]
    if kind == 'Rotation':
        return [value[i, j] for i in range(3) for j in range(3)]
    if kind == 'Frame':
        return numbers(value.M) + numbers(value.p)
    if kind == 'Twist':
        return [value[i] for i in range(6)]
    if kind == 'JntArray':
        return [value[i] for i in range(value.rows())]
    if kind == 'Jacobian':
        return [value[i, j] for i in range(6) for j in range(value.columns())]
    raise TypeError(f'no numbers in a {kind}')


def same(code, tol=1e-13):
    """Run `code(lib)` with each library; the results must be the same numbers."""
    theirs, ours = numbers(code(real)), numbers(code(lite))
    assert len(theirs) == len(ours), (theirs, ours)
    np.testing.assert_allclose(ours, theirs, rtol=tol, atol=tol)
    return theirs


def rng(seed):
    return np.random.default_rng(seed)


def some_vectors(seed, count=200):
    """Ordinary vectors, tiny ones on every side of 1e-6, and awkward ones."""
    r = rng(seed)
    out = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0),
           (1.0, 1.0, 1.0), (-1.0, 1.0, -1.0), (2.0, 2.0, 1.0), (1.0, 2.0, 2.0)]
    for _ in range(count):
        scale = 10.0 ** r.uniform(-9, 3)
        out.append(tuple(float(v) for v in r.uniform(-1, 1, 3) * scale))
    for size in (9e-7, 1e-6, 1.1e-6, 5e-7, 2e-6, 1e-12):
        for big in range(3):
            v = [size / 3, -size / 2, size / 4]
            v[big] = size
            out.append(tuple(v))
    return out


def some_rotations(lib, seed, count=120):
    """Rotations of every size about every sort of axis, as `lib`'s own."""
    r = rng(seed)
    out = [lib.Rotation(), lib.Rotation.RotX(math.pi), lib.Rotation.RotY(math.pi),
           lib.Rotation.RotZ(math.pi), lib.Rotation.RotZ(math.pi / 2),
           lib.Rotation.RPY(0.3, math.pi / 2, -0.4), lib.Rotation.RPY(0.3, -math.pi / 2, 1.0)]
    angles = ([0.0, 1e-9, 4e-7, 6e-7, 9e-7, 1.1e-6, 1e-5, 1e-3, math.pi - 1e-3,
               math.pi - 1e-5, math.pi - 2e-7, math.pi, -math.pi + 1e-7]
              + [float(a) for a in r.uniform(-math.pi, math.pi, count)])
    for angle in angles:
        axis = lib.Vector(*(float(v) for v in r.uniform(-1, 1, 3)))
        out.append(lib.Rotation.Rot(axis, angle))
    for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (0, 1, 1), (1, 0, 1),
                 (1, 1, 1), (-1, 2, 0.5)):
        out.append(lib.Rotation.Rot(lib.Vector(*axis), math.pi))
        out.append(lib.Rotation.Rot(lib.Vector(*axis), math.pi - 3e-7))
    return out


# --- Vector ---------------------------------------------------------------

def test_vector_construction_and_parts():
    same(lambda k: k.Vector())
    same(lambda k: k.Vector.Zero())
    same(lambda k: k.Vector(k.Vector(1, 2, 3)))
    for v in some_vectors(1, 30):
        same(lambda k: (k.Vector(*v), k.Vector(*v).x(), k.Vector(*v).y(),
                        k.Vector(*v).z(), list(k.Vector(*v))), tol=0)

    def set_parts(k):
        v = k.Vector(1, 2, 3)
        v.x(7)
        v.y(8)
        v.z(9)
        v[1] = -4
        return v
    same(set_parts, tol=0)


def test_vector_arithmetic():
    vectors = some_vectors(2, 60)
    for a, b in zip(vectors, reversed(vectors)):
        same(lambda k: (k.Vector(*a) + k.Vector(*b), k.Vector(*a) - k.Vector(*b),
                        k.Vector(*a) * k.Vector(*b), k.dot(k.Vector(*a), k.Vector(*b)),
                        k.Vector(*a) * 2.5, 2.5 * k.Vector(*a), k.Vector(*a) / 4.0,
                        -k.Vector(*a), k.Vector(*a) == k.Vector(*b),
                        k.Vector(*a) != k.Vector(*b), k.Vector(*a) == k.Vector(*a)),
             tol=0)

    def in_place(k):
        v = k.Vector(1, 2, 3)
        v += k.Vector(0.5, 0.25, -1)
        v -= k.Vector(4, 4, 4)
        v.ReverseSign()
        return v
    same(in_place, tol=0)


def test_vector_norm_has_pykdls_blind_spot_under_a_millionth():
    """Norm() is 0 when x is the largest part and under 1e-6, and only then."""
    for v in some_vectors(3):
        same(lambda k: k.Vector(*v).Norm(), tol=1e-15)
        same(lambda k: k.Vector(*v).Norm(1e-3), tol=1e-15)
    assert lite.Vector(9e-7, 0, 0).Norm() == 0.0 == real.Vector(9e-7, 0, 0).Norm()
    assert lite.Vector(0, 9e-7, 0).Norm() == 9e-7 == real.Vector(0, 9e-7, 0).Norm()


def test_vector_normalize():
    for v in some_vectors(4):
        def normalize(k):
            vector = k.Vector(*v)
            length = vector.Normalize()
            return (length, vector)
        same(normalize, tol=1e-15)


def test_vector_is_a_sequence_of_three_and_no_more():
    for k in (real, lite):
        v = k.Vector(1, 2, 3)
        assert list(v) == [1.0, 2.0, 3.0]
        for bad in (3, -1):
            with pytest.raises(IndexError):
                v[bad]
            with pytest.raises(IndexError):
                v[bad] = 1.0
        with pytest.raises(TypeError):
            k.Vector(1, 2)
        with pytest.raises(TypeError):
            hash(v)


def test_vectors_print_alike():
    for v in some_vectors(5, 40):
        assert repr(lite.Vector(*v)) == repr(real.Vector(*v))


# --- Rotation -------------------------------------------------------------

def test_rotation_construction():
    same(lambda k: k.Rotation())
    same(lambda k: k.Rotation.Identity())
    same(lambda k: k.Rotation(1, 2, 3, 4, 5, 6, 7, 8, 9), tol=0)
    same(lambda k: k.Rotation(k.Vector(1, 2, 3), k.Vector(4, 5, 6), k.Vector(7, 8, 9)), tol=0)
    same(lambda k: k.Rotation(k.Rotation.RotX(0.3)))
    r = rng(6)
    for _ in range(100):
        a, b, c = (float(v) for v in r.uniform(-4, 4, 3))
        same(lambda k: (k.Rotation.RotX(a), k.Rotation.RotY(b), k.Rotation.RotZ(c),
                        k.Rotation.RPY(a, b, c), k.Rotation.EulerZYX(a, b, c)))
        axis = tuple(float(v) for v in r.uniform(-1, 1, 3))
        same(lambda k: k.Rotation.Rot(k.Vector(*axis), a))
        unit = real.Vector(*axis)
        unit.Normalize()
        same(lambda k: k.Rotation.Rot2(k.Vector(unit[0], unit[1], unit[2]), b))
        q = r.normal(size=4)
        q = [float(v) for v in q / np.linalg.norm(q)]
        same(lambda k: k.Rotation.Quaternion(*q))
    same(lambda k: k.Rotation.Rot(k.Vector(0, 0, 0), 0.5))


def test_rotation_readings():
    theirs, ours = some_rotations(real, 7), some_rotations(lite, 7)
    assert len(theirs) == len(ours)
    for a, b in zip(theirs, ours):
        np.testing.assert_allclose(numbers(b), numbers(a), rtol=1e-13, atol=1e-13)
        for reading in ('GetRPY', 'GetEulerZYX', 'GetQuaternion', 'GetRot',
                        'GetRotAngle', 'UnitX', 'UnitY', 'UnitZ', 'Inverse'):
            np.testing.assert_allclose(numbers(getattr(b, reading)()),
                                       numbers(getattr(a, reading)()),
                                       rtol=1e-9, atol=1e-9, err_msg=reading)


def test_get_rot_reads_a_turn_under_half_a_millionth_as_none():
    """The IK cannot see an orientation error this small: PyKDL's own floor."""
    for k in (real, lite):
        tiny = k.Rotation.Rot(k.Vector(0.3, -0.5, 0.8), 1e-7)
        assert numbers(tiny.GetRot()) == [0.0, 0.0, 0.0]
        seen = k.Rotation.Rot(k.Vector(0.3, -0.5, 0.8), 1e-5).GetRot()
        assert seen.Norm() == pytest.approx(1e-5, rel=1e-9)
        nearly_half = k.Rotation.Rot(k.Vector(0.3, -0.5, 0.8), math.pi - 1e-7)
        assert nearly_half.GetRot().Norm() == pytest.approx(math.pi, abs=1e-12)


def test_rotation_products_and_changes_in_place():
    theirs, ours = some_rotations(real, 8, 40), some_rotations(lite, 8, 40)
    vectors = some_vectors(9, 40)
    for i in range(len(theirs) - 1):
        v = vectors[i % len(vectors)]
        np.testing.assert_allclose(numbers(ours[i] * ours[i + 1]),
                                   numbers(theirs[i] * theirs[i + 1]), atol=1e-13)
        np.testing.assert_allclose(numbers(ours[i] * lite.Vector(*v)),
                                   numbers(theirs[i] * real.Vector(*v)),
                                   rtol=1e-13, atol=1e-13)
        np.testing.assert_allclose(numbers(ours[i].Inverse(lite.Vector(*v))),
                                   numbers(theirs[i].Inverse(real.Vector(*v))),
                                   rtol=1e-13, atol=1e-13)

    def changed(k):
        m = k.Rotation.RPY(0.1, 0.2, 0.3)
        m.DoRotX(0.4)
        m.DoRotY(-0.5)
        m.DoRotZ(0.6)
        m.SetInverse()
        m.UnitX(k.Vector(1, 0, 0))
        return (m, m[0, 1], m[2, 0])
    same(changed)
    for k in (real, lite):
        with pytest.raises(IndexError):
            k.Rotation()[3, 0]


def test_rotations_print_alike():
    for a, b in zip(some_rotations(real, 10, 20), some_rotations(lite, 10, 20)):
        # Printed to six figures: the two agree to thirteen, so a last digit
        # could in principle differ. None of these does.
        assert repr(b) == repr(a)


# --- Frame, Twist, diff ---------------------------------------------------

def frames(lib, seed, count=40):
    vectors = some_vectors(seed, count)
    return [lib.Frame(m, lib.Vector(*v))
            for m, v in zip(some_rotations(lib, seed, count), vectors)]


def test_frame_construction_products_and_inverse():
    same(lambda k: k.Frame())
    same(lambda k: k.Frame.Identity())
    same(lambda k: k.Frame(k.Vector(1, 2, 3)))
    same(lambda k: k.Frame(k.Rotation.RotZ(0.5)))
    same(lambda k: k.Frame(k.Frame(k.Rotation.RotZ(0.5), k.Vector(1, 2, 3))))
    theirs, ours = frames(real, 11), frames(lite, 11)
    vectors = some_vectors(12, 40)
    for i in range(len(theirs) - 1):
        v = vectors[i]
        for a, b in ((theirs[i] * theirs[i + 1], ours[i] * ours[i + 1]),
                     (theirs[i].Inverse(), ours[i].Inverse()),
                     (theirs[i] * real.Vector(*v), ours[i] * lite.Vector(*v)),
                     (theirs[i].Inverse(real.Vector(*v)), ours[i].Inverse(lite.Vector(*v))),
                     (real.diff(theirs[i], theirs[i + 1]), lite.diff(ours[i], ours[i + 1])),
                     (real.diff(theirs[i].M, theirs[i + 1].M),
                      lite.diff(ours[i].M, ours[i + 1].M))):
            # Scaled to the size of the numbers: these vectors run to 1000.
            np.testing.assert_allclose(numbers(b), numbers(a), rtol=1e-9, atol=1e-9)
        assert repr(ours[i]) == repr(theirs[i])
        assert [ours[i][r, c] for r in range(3) for c in range(4)] == pytest.approx(
            [theirs[i][r, c] for r in range(3) for c in range(4)], rel=1e-12, abs=1e-12)
    for k in (real, lite):
        with pytest.raises(IndexError):
            k.Frame()[3, 3]


def test_a_frames_parts_are_its_own_and_assigning_copies():
    """`f.p[0] = 9` changes f; `g.p = f.p` does not tie g to f."""
    def run(k):
        f = k.Frame(k.Rotation.RotX(0.3), k.Vector(1, 2, 3))
        f.p[0] = 9
        f.M.DoRotZ(0.5)
        g = k.Frame()
        g.p = f.p
        g.M = f.M
        f.p[1] = -5
        f.M.DoRotY(1.0)
        h = k.Frame(f.M, f.p)
        f.p[2] = 100
        return (f, g, h)
    same(run)


def test_copies_and_pickles():
    for k in (real, lite):
        for thing in (k.Vector(1, 2, 3), k.Rotation.RPY(0.1, 0.2, 0.3),
                      k.Frame(k.Rotation.RotY(0.4), k.Vector(4, 5, 6))):
            for twin in (copy.copy(thing), copy.deepcopy(thing),
                         pickle.loads(pickle.dumps(thing))):
                # Not `==` on the numbers: the real library's pickle of a
                # Rotation comes back one unit in the last place off.
                assert numbers(twin) == pytest.approx(numbers(thing), abs=1e-15)
                assert twin is not thing


def test_twist():
    def run(k):
        t = k.diff(k.Frame(), k.Frame(k.Rotation.RPY(0.1, 0.2, 0.3), k.Vector(1, 2, 3)))
        moved = t.RefPoint(k.Vector(0.5, -1, 2))
        return (t, moved, t.vel, t.rot)
    same(run)
    assert repr(lite.diff(lite.Frame(), lite.Frame(lite.Vector(1, 2, 3)))) == repr(
        real.diff(real.Frame(), real.Frame(real.Vector(1, 2, 3))))


# --- JntArray, Joint, Segment, Chain --------------------------------------

def test_jnt_array():
    def run(k):
        q = k.JntArray(4)
        q[1] = 2.5
        q[3] = -1
        return (q, q.rows(), q.columns(), list(q), k.JntArray(q))
    same(run, tol=0)
    for k in (real, lite):
        q = k.JntArray(3)
        for bad in (3, -1):
            with pytest.raises(IndexError):
                q[bad]
        assert k.JntArray(3) == k.JntArray(3)
    q_theirs, q_ours = jnt(real, [0, 2.5, -1e-7]), jnt(lite, [0, 2.5, -1e-7])
    assert repr(q_ours) == repr(q_theirs)


def test_joint_types_keep_pykdls_numbers():
    for name in ('RotAxis', 'RotX', 'RotY', 'RotZ', 'TransAxis', 'TransX', 'TransY',
                 'TransZ', 'Fixed'):
        assert int(getattr(lite.Joint, name)) == int(getattr(real.Joint, name)), name


def test_joints_and_segments():
    r = rng(13)
    for _ in range(60):
        origin = tuple(float(v) for v in r.uniform(-1, 1, 3))
        axis = tuple(float(v) for v in r.uniform(-1, 1, 3))
        tip_rpy = tuple(float(v) for v in r.uniform(-3, 3, 3))
        tip_xyz = tuple(float(v) for v in r.uniform(-1, 1, 3))
        q, qdot = float(r.uniform(-3, 3)), float(r.uniform(-2, 2))
        for kind in ('RotAxis', 'TransAxis'):
            def run(k):
                joint = k.Joint('j', k.Vector(*origin), k.Vector(*axis), getattr(k.Joint, kind))
                segment = k.Segment('s', joint, k.Frame(k.Rotation.RPY(*tip_rpy),
                                                        k.Vector(*tip_xyz)))
                return (joint.pose(q), joint.twist(qdot), joint.JointAxis(),
                        joint.JointOrigin(), segment.pose(q), segment.twist(q, qdot),
                        segment.getFrameToTip(), segment.pose(0.0))
            same(run, tol=1e-12)
        for kind in ('RotX', 'RotY', 'RotZ', 'TransX', 'TransY', 'TransZ', 'Fixed'):
            def run(k):
                joint = k.Joint('j', getattr(k.Joint, kind))
                segment = k.Segment('s', joint, k.Frame(k.Rotation.RPY(*tip_rpy),
                                                        k.Vector(*tip_xyz)))
                return (joint.pose(q), joint.twist(qdot), segment.pose(q),
                        segment.twist(q, qdot))
            same(run, tol=1e-12)
    for k in (real, lite):
        joint = k.Joint('elbow', k.Vector(0, 0, 0), k.Vector(0, 0, 1), k.Joint.RotAxis)
        assert (joint.getName(), joint.getTypeName()) == ('elbow', 'RotAxis')
        assert k.Segment('upper', joint, k.Frame()).getName() == 'upper'
        assert k.Joint('still', k.Joint.Fixed).getTypeName() == 'Fixed'


def made_up_chain(lib):
    """Build a chain of turning, sliding and fixed joints: what no arm of ours has."""
    chain = lib.Chain()
    chain.addSegment(lib.Segment('a', lib.Joint('a', lib.Joint.Fixed),
                                 lib.Frame(lib.Rotation.RotZ(0.2), lib.Vector(0, 0, 0.1))))
    chain.addSegment(lib.Segment('b', lib.Joint('b', lib.Vector(0.1, 0, 0),
                                                lib.Vector(0, 0, 1), lib.Joint.RotAxis),
                                 lib.Frame(lib.Rotation.RPY(0.1, 0.2, 0.3),
                                           lib.Vector(0.1, 0, 0.2))))
    chain.addSegment(lib.Segment('c', lib.Joint('c', lib.Vector(0, 0.05, 0),
                                                lib.Vector(1, 1, 0), lib.Joint.TransAxis),
                                 lib.Frame(lib.Vector(0, 0.05, 0.1))))
    chain.addSegment(lib.Segment('d', lib.Joint('d', lib.Joint.RotY),
                                 lib.Frame(lib.Rotation.RotX(1.0), lib.Vector(0.2, 0, 0))))
    chain.addSegment(lib.Segment('e', lib.Joint('e', lib.Joint.Fixed),
                                 lib.Frame(lib.Vector(0, 0, 0.05))))
    chain.addSegment(lib.Segment('f', lib.Joint('f', lib.Joint.TransZ), lib.Frame()))
    return chain, [(-3, 3), (-0.2, 0.2), (-3, 3), (-0.1, 0.1)]


def all_chains():
    """(name, the chain in each library, its joints' limits) for every arm."""
    out = []
    for tool in TOOLS:
        joints = urdf_joints(tool)
        out.append((tool, {real: build_chain(real, joints), lite: build_chain(lite, joints)},
                    limits(joints)))
    theirs, bounds = made_up_chain(real)
    out.append(('made up', {real: theirs, lite: made_up_chain(lite)[0]}, bounds))
    return out


def test_every_tool_has_the_six_arm_joints_and_reaches_the_tcp():
    for tool in TOOLS:
        joints = urdf_joints(tool)
        assert [j['name'] for j in joints if j['type'] != 'fixed'] == [
            f'joint{i}' for i in range(1, 7)], tool


def test_chain_counts():
    for name, chains, bounds in all_chains():
        assert chains[lite].getNrOfJoints() == chains[real].getNrOfJoints() == len(bounds), name
        assert chains[lite].getNrOfSegments() == chains[real].getNrOfSegments(), name
        for i in range(chains[real].getNrOfSegments()):
            assert (chains[lite].getSegment(i).getName()
                    == chains[real].getSegment(i).getName())


def test_forward_kinematics_the_whole_chain_and_every_part_of_it():
    for name, chains, bounds in all_chains():
        r = rng(14)
        solvers = {k: k.ChainFkSolverPos_recursive(chains[k]) for k in (real, lite)}
        segments = chains[real].getNrOfSegments()
        for trial in range(300):
            q = [float(r.uniform(lo, hi)) for lo, hi in bounds]
            counts = [-1] if trial > 20 else [-1] + list(range(segments + 1))
            for count in counts:
                out = {}
                for k in (real, lite):
                    frame = k.Frame(k.Rotation.RotX(1), k.Vector(9, 9, 9))
                    assert solvers[k].JntToCart(jnt(k, q), frame, count) == 0
                    out[k] = numbers(frame)
                np.testing.assert_allclose(out[lite], out[real], atol=1e-13,
                                           err_msg=f'{name}, {count} segments')


def test_forward_kinematics_refusals():
    for name, chains, bounds in all_chains():
        q = [(lo + hi) / 2 for lo, hi in bounds]
        codes = {}
        for k in (real, lite):
            solver = k.ChainFkSolverPos_recursive(chains[k])
            codes[k] = (solver.JntToCart(k.JntArray(len(q) + 1), k.Frame()),
                        solver.JntToCart(jnt(k, q), k.Frame(), 99))
        assert codes[lite] == codes[real], name
        assert all(code < 0 for code in codes[real]), codes[real]


def test_pykdl_fills_no_list_of_frames_which_is_why_ours_takes_none():
    """If this fails, PyKDL has learnt to, and ours should too."""
    joints = urdf_joints()
    chain = build_chain(real, joints)
    each = [real.Frame() for _ in range(chain.getNrOfSegments())]
    code = real.ChainFkSolverPos_recursive(chain).JntToCart(
        jnt(real, [0.5] * 6), each)
    assert code == 0
    assert all(numbers(frame) == numbers(real.Frame()) for frame in each)
    with pytest.raises(TypeError):
        lite.ChainFkSolverPos_recursive(build_chain(lite, joints)).JntToCart(
            jnt(lite, [0.5] * 6), [lite.Frame()])


def test_jacobian():
    for name, chains, bounds in all_chains():
        r = rng(15)
        n = len(bounds)
        solvers = {k: k.ChainJntToJacSolver(chains[k]) for k in (real, lite)}
        for _ in range(100):
            q = [float(r.uniform(lo, hi)) for lo, hi in bounds]
            out = {}
            for k in (real, lite):
                jac = k.Jacobian(n)
                assert solvers[k].JntToJac(jnt(k, q), jac) == 0
                out[k] = numbers(jac)
            np.testing.assert_allclose(out[lite], out[real], atol=1e-13, err_msg=name)


def test_the_jacobian_is_how_the_tip_really_moves():
    """Checked on ours alone, against forward kinematics a small step apart."""
    for name, chains, bounds in all_chains():
        chain = chains[lite]
        n = len(bounds)
        fk = lite.ChainFkSolverPos_recursive(chain)
        q = [(lo + hi) / 2 + 0.2 * (hi - lo) / 2 for lo, hi in bounds]
        jac = lite.Jacobian(n)
        lite.ChainJntToJacSolver(chain).JntToJac(jnt(lite, q), jac)
        here = lite.Frame()
        fk.JntToCart(jnt(lite, q), here)
        step = 1e-6
        for j in range(n):
            nudged = list(q)
            nudged[j] += step
            there = lite.Frame()
            fk.JntToCart(jnt(lite, nudged), there)
            moved = numbers(lite.diff(here, there, step))
            # GetRot reads a turn this small as none, so only the position.
            np.testing.assert_allclose([jac[i, j] for i in range(3)], moved[:3],
                                       atol=1e-5, err_msg=f'{name}, joint {j}')


# --- ChainIkSolverPos_LMA -------------------------------------------------

# What teleop builds (cartesian_teleop.py): the jog solver with its
# orientation weight, the heading lock's with the last weight 0, and assisted
# mode's with all six 1. And KDL's own defaults.
IK_SETUPS = (
    ('jog', [1, 1, 1, 0.01, 0.01, 0.01], 1e-10),
    ('lock', [1, 1, 1, 0.01, 0.01, 0.0], 1e-10),
    ('assist', [1, 1, 1, 1, 1, 1], 1e-10),
    ('loose', [1, 1, 1, 0.01, 0.01, 0.01], 1e-5),
)


def solve(k, chain, solver, fk, q_start, q_goal, shove):
    """One IK problem in library `k`: (return code, answer, iterations are not PyKDL's)."""
    n = len(q_start)
    goal = k.Frame()
    fk.JntToCart(jnt(k, q_goal), goal)
    if shove is not None:
        goal.p = goal.p + k.Vector(*shove)
    out = k.JntArray(n)
    code = solver.CartToJnt(jnt(k, q_start), goal, out)
    return code, np.array([out[i] for i in range(n)]), goal


def ik_trials(kind, seed, trials):
    """
    Run `trials` problems of one kind on every tool's chain, in both libraries.

    near          a goal a hundredth of a radian or so away: one teleop tick
    far           a goal anywhere the arm can be
    unreachable   a goal half a metre outside the arm's reach
    """
    results = []
    for tool in TOOLS:
        joints = urdf_joints(tool)
        bounds = limits(joints)
        chains = {k: build_chain(k, joints) for k in (real, lite)}
        fk = {k: k.ChainFkSolverPos_recursive(chains[k]) for k in (real, lite)}
        for label, weights, eps in IK_SETUPS:
            r = rng(seed)
            solvers = {k: k.ChainIkSolverPos_LMA(chains[k], np.array(weights, dtype=float), eps)
                       for k in (real, lite)}
            for _ in range(trials):
                q_start = np.array([r.uniform(lo, hi) for lo, hi in bounds])
                q_goal = (q_start + r.normal(0, 0.01, len(bounds)) if kind == 'near'
                          else np.array([r.uniform(lo, hi) for lo, hi in bounds]))
                shove = (0.5, 0.3, 0.4) if kind == 'unreachable' else None
                theirs = solve(real, chains[real], solvers[real], fk[real],
                               q_start, q_goal, shove)
                ours = solve(lite, chains[lite], solvers[lite], fk[lite],
                             q_start, q_goal, shove)
                # The chain goes along with its solver: a PyKDL solver whose
                # chain has been collected gives wrong answers and no error
                # (CLAUDE.md's trap table), and the next tool's would collect it.
                results.append((tool, label, weights, eps, theirs, ours,
                                fk[real], chains[real]))
    return results


def weighted_error(fk, q, goal, weights):
    """How far `q` leaves the real chain from `goal`, weighed as the solver weighs it."""
    at = real.Frame()
    fk.JntToCart(jnt(real, q), at)
    twist = real.diff(at, goal)
    return float(np.linalg.norm(np.array(weights) * np.array([twist[i] for i in range(6)])))


def test_ik_one_teleop_tick_away_gives_pykdls_answer():
    """The case teleop lives in: every problem solved, to the same joint values."""
    results = ik_trials('near', 16, 60)
    assert len(results) == len(TOOLS) * len(IK_SETUPS) * 60
    worst = 0.0
    for tool, label, weights, eps, theirs, ours, fk, _chain in results:
        assert ours[0] == theirs[0], (tool, label, theirs[0], ours[0])
        if theirs[0] == 0:
            worst = max(worst, float(np.max(np.abs(ours[1] - theirs[1]))))
    # Measured 2026-11-12: 4.5e-12 rad at worst over these 1,200, of which
    # PyKDL solved 1,190. The limit leaves room for another machine's sums.
    assert worst < 1e-7, worst
    solved = sum(1 for result in results if result[4][0] == 0)
    assert solved > 0.95 * len(results), solved


def test_ik_anywhere_in_reach_succeeds_and_fails_where_pykdl_does():
    """
    From anywhere to anywhere: the same problems solved, the same given up on.

    A search this long is not the same arithmetic step for step in two
    programs, so two things are allowed to differ and are counted: WHICH of
    the two giving-up codes comes back (-100 gradient, -101 step), and the
    joint values where a search stalled or found another of the arm's
    several answers. What may not differ is whether it got there.
    """
    results = ik_trials('far', 17, 40)
    other_code, solved = 0, 0
    for tool, label, weights, eps, theirs, ours, fk, _chain in results:
        assert (ours[0] == 0) == (theirs[0] == 0), (tool, label, theirs[0], ours[0])
        if ours[0] != theirs[0]:
            assert {ours[0], theirs[0]} == {-100, -101}, (tool, label, theirs[0], ours[0])
            other_code += 1
        if ours[0] == 0:
            solved += 1
            # Ours is an answer by the REAL library's forward kinematics.
            assert weighted_error(fk, ours[1], theirs[2], weights) < max(
                10 * eps, 1e-6), (tool, label)
    assert solved > 0.5 * len(results), (solved, len(results))
    # Measured 2026-11-12: 4 of these 800, of which PyKDL solved 584.
    assert other_code < 0.03 * len(results), (other_code, len(results))


def test_ik_out_of_reach_gives_up_as_pykdl_does():
    results = ik_trials('unreachable', 18, 15)
    for tool, label, weights, eps, theirs, ours, fk, _chain in results:
        assert theirs[0] < 0, (tool, label, theirs[0])
        assert ours[0] < 0, (tool, label, ours[0])
        # Stalled as near to the goal as the real one stalled, to a millimetre.
        assert weighted_error(fk, ours[1], theirs[2], weights) == pytest.approx(
            weighted_error(fk, theirs[1], theirs[2], weights), abs=1e-3), (tool, label)


def test_ik_already_there_and_its_refusals():
    joints = urdf_joints()
    for k in (real, lite):
        chain = build_chain(k, joints)
        fk = k.ChainFkSolverPos_recursive(chain)
        solver = k.ChainIkSolverPos_LMA(chain, np.array([1.0, 1, 1, 0.01, 0.01, 0.01]), 1e-10)
        q = [0.1, -0.2, 0.3, -0.4, 0.5, -0.6]
        code, answer, _goal = solve(k, chain, solver, fk, q, q, None)
        assert code == 0
        assert list(answer) == q
        assert solver.CartToJnt(k.JntArray(5), k.Frame(), k.JntArray(6)) == -4
        assert solver.CartToJnt(k.JntArray(6), k.Frame(), k.JntArray(5)) == -4


def test_ik_with_kdls_default_weights_and_few_steps():
    joints = urdf_joints()
    out = {}
    for k in (real, lite):
        chain = build_chain(k, joints)
        fk = k.ChainFkSolverPos_recursive(chain)
        q_start, q_goal = [0.0] * 6, [0.4, -0.3, 0.5, 0.2, -0.6, 0.1]
        default = k.ChainIkSolverPos_LMA(chain)
        few = k.ChainIkSolverPos_LMA(chain, 1e-12, 3)
        out[k] = (solve(k, chain, default, fk, q_start, q_goal, None)[:2],
                  solve(k, chain, few, fk, q_start, q_goal, None)[:2])
    for theirs, ours in zip(out[real], out[lite]):
        assert ours[0] == theirs[0]
        np.testing.assert_allclose(ours[1], theirs[1], atol=1e-9)
    assert out[real][1][0] == -5
