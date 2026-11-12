"""
The HEAD-mode control frame, checked offline.

Everything HEAD mode steers by is in control_frame.py as pure functions
precisely so it can be proved here, without rclpy, without a robot, and
without RViz. The two things worth the most attention are the claims that
cost real debugging to establish elsewhere in this package:

  - the frame is built from the HEADING ALONE, so gripper spin cannot roll
    it (test_spinning_the_gripper_does_not_move_the_frame);
  - the vertical singularity is continuous, not papered over with a
    tolerance (test_up_is_continuous_through_vertical).
"""
import math

from arm_teleop import control_frame as cf
import PyKDL as kdl
import pytest


def rotation_pointing(head, spin=0.0):
    """
    Build a kdl.Rotation whose +z is `head`, optionally spun about that axis.

    `spin` is what joint6 does: a rotation about the tool's own approach
    axis, which moves local x and y and leaves +z exactly where it was.
    """
    z = kdl.Vector(*head)
    z.Normalize()
    seed = kdl.Vector(0, 0, 1) if abs(z[2]) < 0.9 else kdl.Vector(1, 0, 0)
    x = seed * z
    x.Normalize()
    y = z * x
    return kdl.Rotation(x, y, z) * kdl.Rotation.RotZ(spin)


def frame_pointing(head, spin=0.0, position=(0.2, -0.08, 0.16)):
    return kdl.Frame(rotation_pointing(head, spin), kdl.Vector(*position))


def columns(rot):
    return rot.UnitX(), rot.UnitY(), rot.UnitZ()


def assert_orthonormal(rot):
    """Check the columns are unit, mutually perpendicular and right-handed."""
    forward, left, up = columns(rot)
    for v in (forward, left, up):
        assert v.Norm() == pytest.approx(1.0, abs=1e-12)
    assert kdl.dot(forward, left) == pytest.approx(0.0, abs=1e-12)
    assert kdl.dot(left, up) == pytest.approx(0.0, abs=1e-12)
    assert kdl.dot(up, forward) == pytest.approx(0.0, abs=1e-12)
    # forward x left == up is what makes it right-handed rather than
    # mirrored; a sign slip here would invert every side-to-side key.
    cross = forward * left
    for got, want in zip(cross, up):
        assert got == pytest.approx(want, abs=1e-12)


# The myCobot's measured home heading: 52 deg below horizontal. Every
# "forward is not world +x" claim in this mode rests on it not being level.
HOME_HEADING = (0.6107, -0.0998, -0.7856)


# ---- the basis itself ---------------------------------------------------

@pytest.mark.parametrize('levelled', [False, True])
@pytest.mark.parametrize('head', [
    HOME_HEADING,
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (-0.3, 0.5, 0.81),
    (0.02, -0.01, -0.999),      # nearly straight down
])
def test_the_basis_is_orthonormal_and_right_handed(head, levelled):
    basis = cf.control_basis(frame_pointing(head), 0.4, levelled)
    assert_orthonormal(basis)


def test_the_head_frame_points_where_the_head_points():
    """Forward IS the heading, tilt included - that is the whole mode."""
    basis = cf.control_basis(frame_pointing(HOME_HEADING), 0.0, levelled=False)
    expected = kdl.Vector(*HOME_HEADING)
    expected.Normalize()
    for got, want in zip(basis.UnitX(), expected):
        assert got == pytest.approx(want, abs=1e-9)
    # And it is emphatically NOT world +x, which is what CARTESIAN uses.
    assert basis.UnitX()[2] == pytest.approx(-0.7856, abs=1e-3)


def test_the_levelled_frame_is_flat_and_faces_the_held_azimuth():
    yaw = -0.4
    basis = cf.control_basis(frame_pointing(HOME_HEADING), yaw, levelled=True)
    forward, _, up = columns(basis)
    assert forward[2] == pytest.approx(0.0, abs=1e-12)
    assert cf.azimuth(forward) == pytest.approx(yaw, abs=1e-12)
    for got, want in zip(up, (0.0, 0.0, 1.0)):
        assert got == pytest.approx(want, abs=1e-12)


def test_the_head_frames_up_is_as_close_to_world_up_as_it_can_be():
    """
    Up is world up with the forward component removed - no more, no less.

    Getting this wrong by using the tip's own local y instead would make
    the frame roll with the gripper, which is the failure the next test
    guards against from the other side.
    """
    basis = cf.control_basis(frame_pointing(HOME_HEADING), 0.0, levelled=False)
    forward, _, up = columns(basis)
    world_up = kdl.Vector(0, 0, 1)
    expected = world_up - forward * kdl.dot(world_up, forward)
    expected.Normalize()
    for got, want in zip(up, expected):
        assert got == pytest.approx(want, abs=1e-12)
    assert up[2] > 0.0            # "up" had better point upward


@pytest.mark.parametrize('levelled', [False, True])
def test_spinning_the_gripper_does_not_move_the_frame(levelled):
    """
    joint6 is a pure spin about the heading, so the frame must ignore it.

    Measured on the real chain: max |joint6 axis x heading| = 0.0 and the
    EE moves 0.0 mm per jog. The frame is built from the heading alone for
    exactly this reason - read the tip's local x instead and every gripper
    twist would roll the operator's idea of "left".
    """
    unspun = cf.control_basis(frame_pointing(HOME_HEADING, spin=0.0),
                              0.3, levelled)
    for spin in (0.1, 1.0, -2.5, math.pi):
        spun = cf.control_basis(frame_pointing(HOME_HEADING, spin=spin),
                                0.3, levelled)
        for col_a, col_b in zip(columns(unspun), columns(spun)):
            for got, want in zip(col_b, col_a):
                assert got == pytest.approx(want, abs=1e-12)


# ---- the vertical singularity -------------------------------------------

def test_up_is_continuous_through_vertical():
    """
    The held-azimuth fallback is the limit, not an approximation.

    Approaching straight down along azimuth psi, normalize(z - (z.f)f)
    tends to (cos psi, sin psi, 0). So the branch that fires at the
    singularity must produce the same direction the projection was already
    heading for - otherwise the frame would flick as the head tipped past
    vertical, and every translation key would change meaning with it.
    """
    psi = 0.7
    limit = kdl.Vector(math.cos(psi), math.sin(psi), 0.0)

    previous = None
    for tilt in (1e-2, 1e-3, 1e-4, 1e-5, 1e-6):
        head = (math.sin(tilt) * math.cos(psi),
                math.sin(tilt) * math.sin(psi),
                -math.cos(tilt))
        up = cf.control_basis(frame_pointing(head), psi, levelled=False).UnitZ()
        gap = (up - limit).Norm()
        assert gap < 2 * tilt              # converging, and fast
        if previous is not None:
            assert gap <= previous         # monotonically, not by luck
        previous = gap

    # At exactly vertical the projection is 0/0 and the fallback runs. It
    # must land on the same limit the sequence above was converging to.
    exact = cf.control_basis(frame_pointing((0.0, 0.0, -1.0)), psi,
                             levelled=False)
    assert_orthonormal(exact)
    for got, want in zip(exact.UnitZ(), limit):
        assert got == pytest.approx(want, abs=1e-9)


def test_a_vertical_heading_does_not_produce_a_degenerate_basis():
    """Straight up and straight down both still give a usable frame."""
    for head in ((0.0, 0.0, -1.0), (0.0, 0.0, 1.0)):
        for levelled in (False, True):
            assert_orthonormal(
                cf.control_basis(frame_pointing(head), 1.2, levelled))


def test_sync_yaw_tracks_the_heading_away_from_vertical():
    head = kdl.Vector(*HOME_HEADING)
    assert cf.sync_yaw(0.0, head) == pytest.approx(cf.azimuth(head))


def test_sync_yaw_holds_the_last_good_azimuth_near_vertical():
    """
    Azimuth is not merely noisy near vertical, it is undefined at it.

    A heading 1 deg off vertical has a real azimuth, but an arbitrarily
    small tilt swings it arbitrarily far - so re-syncing there would spin
    the control frame while the arm barely moved. Hold instead.
    """
    held = 1.1
    for tilt_deg in (0.0, 1.0, 5.0, 9.0):
        tilt = math.radians(tilt_deg)
        head = kdl.Vector(math.sin(tilt), 0.0, -math.cos(tilt))
        assert cf.sync_yaw(held, head) == held

    # Just outside the margin it resumes tracking.
    tilt = math.radians(11.0)
    head = kdl.Vector(math.sin(tilt), 0.0, -math.cos(tilt))
    assert cf.sync_yaw(held, head) == pytest.approx(0.0, abs=1e-12)


# ---- the heading locks --------------------------------------------------

def test_a_lock_step_is_bounded_when_the_target_is_far():
    """
    38 deg away, one tick may turn by max_angle and not a degree more.

    Handing back the whole 38 deg would be rejected by the per-tick step
    ceiling at every bisection level, and the arm would refuse to move at
    all rather than slew into place.
    """
    rot = rotation_pointing(HOME_HEADING)
    step = math.radians(5.0)
    turned = cf.slew_toward_lock(rot, cf.LOCK_DOWN, 0.0, step)
    moved = math.acos(max(-1.0, min(1.0, kdl.dot(rot.UnitZ(),
                                                 turned.UnitZ()))))
    assert moved == pytest.approx(step, abs=1e-9)


def test_a_lock_step_lands_exactly_on_target_when_it_is_close():
    rot = rotation_pointing((0.02, 0.0, -0.9998))
    turned = cf.slew_toward_lock(rot, cf.LOCK_DOWN, 0.0, math.radians(5.0))
    assert cf.elevation(turned.UnitZ()) == pytest.approx(-math.pi / 2,
                                                         abs=1e-9)


@pytest.mark.parametrize('lock,want_elevation', [
    (cf.LOCK_DOWN, -math.pi / 2),
    (cf.LOCK_HORIZONTAL, 0.0),
])
def test_repeated_lock_steps_converge_and_then_pin(lock, want_elevation):
    rot = rotation_pointing(HOME_HEADING)
    for _ in range(200):
        rot = cf.slew_toward_lock(rot, lock, 0.0, math.radians(5.0))
    assert cf.elevation(rot.UnitZ()) == pytest.approx(want_elevation,
                                                      abs=1e-9)
    # Pinned: once there, further ticks are a no-op rather than a jitter.
    settled = cf.slew_toward_lock(rot, lock, 0.0, math.radians(5.0))
    for got, want in zip(settled.UnitZ(), rot.UnitZ()):
        assert got == pytest.approx(want, abs=1e-12)


def test_a_lock_leaves_azimuth_alone():
    """
    Only elevation is driven, so joint1 can still turn the head under a lock.

    joint1 is a measured pure-azimuth turn (elevation unchanged), and it
    stays live while a heading lock is held. If the lock reproduced a fixed
    azimuth instead of the current one, it would fight every joint1 jog.
    """
    rot = rotation_pointing(HOME_HEADING)
    before = cf.azimuth(rot.UnitZ())
    turned = cf.slew_toward_lock(rot, cf.LOCK_HORIZONTAL, 0.0,
                                 math.radians(5.0))
    assert cf.azimuth(turned.UnitZ()) == pytest.approx(before, abs=1e-9)


def test_a_lock_preserves_tool_spin():
    """
    Pre-multiplying carries the whole frame rigidly, twist included.

    Two tips differing only by a joint6 spin must still differ by exactly
    that spin after a lock step - otherwise engaging a lock would quietly
    unwind the gripper.
    """
    step = math.radians(5.0)
    plain = cf.slew_toward_lock(rotation_pointing(HOME_HEADING),
                                cf.LOCK_DOWN, 0.0, step)
    spun = cf.slew_toward_lock(rotation_pointing(HOME_HEADING, spin=0.8),
                               cf.LOCK_DOWN, 0.0, step)
    delta = plain.Inverse() * spun
    axis = delta.GetRot()
    assert axis.Norm() == pytest.approx(0.8, abs=1e-9)


def test_an_exactly_antiparallel_lock_still_turns():
    """Head straight up, asked to face straight down: no undefined axis."""
    rot = rotation_pointing((0.0, 0.0, 1.0))
    step = math.radians(5.0)
    turned = cf.slew_toward_lock(rot, cf.LOCK_DOWN, 0.0, step)
    assert_orthonormal(turned)
    moved = math.acos(max(-1.0, min(1.0, kdl.dot(rot.UnitZ(),
                                                 turned.UnitZ()))))
    assert moved == pytest.approx(step, abs=1e-9)


# ---- the markers --------------------------------------------------------

def test_the_triad_is_three_arrows_and_a_label_in_the_control_frame():
    array = cf.frame_markers(cf.CONTROL_FRAME_ID, 'control_frame', 'HEAD')
    assert len(array.markers) == 4
    assert len({m.id for m in array.markers}) == 4
    for marker in array.markers:
        # Anchored in the broadcast frame and frame_locked, so TF does the
        # moving and these never need rebuilding as the head turns.
        assert marker.header.frame_id == cf.CONTROL_FRAME_ID
        assert marker.frame_locked
        assert marker.color.a > 0.0

    forward = array.markers[0]
    assert forward.points[1].x == pytest.approx(cf.FORWARD_LENGTH)
    assert forward.points[1].y == 0.0 and forward.points[1].z == 0.0
    assert array.markers[-1].text == 'HEAD'
    # Its space width: left at 0, RViz draws each space as wide as a letter
    # A 1 m tall, and 'HEAD   gripper' showed as 'gripper', far off to one
    # side (station-gui-testing.md s4, 2026-11-11).
    assert array.markers[-1].scale.x == pytest.approx(cf.LABEL_SPACE)
    assert 0.0 < cf.LABEL_SPACE < cf.LABEL_SIZE
