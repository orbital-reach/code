"""Where a tag sits on its thing, and the thing's pose from the tag's (placement.py)."""
import math

from conftest import load
import numpy as np
import pytest


# Written out here, not taken from placement.FACES, so a slip there cannot
# also pick the cases it is tested on.
NORMALS = {'top': (0, 0, 1), 'bottom': (0, 0, -1), 'front': (0, -1, 0), 'back': (0, 1, 0),
           'left': (-1, 0, 0), 'right': (1, 0, 0)}
# Every face with every face beside it: where a tag's top can point.
PAIRS = [(f, u) for f in NORMALS for u in NORMALS if abs(np.dot(NORMALS[f], NORMALS[u])) < 0.5]


@pytest.fixture
def place():
    return load('placement')


def yaw_rotation(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def random_rotation(rng):
    q = rng.normal(size=4)
    q /= np.linalg.norm(q)
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def test_a_tags_top_can_point_only_along_its_face(place):
    assert place.ups('top') == ('front', 'back', 'left', 'right')
    assert place.ups('front') == ('top', 'bottom', 'left', 'right')
    assert place.ups('nowhere') == ()
    for face in place.FACES:
        assert place.DEFAULT_UP[face] in place.ups(face)


def test_a_tag_on_top_sits_on_the_top_face_facing_up(place):
    r, p = place.tag_in_box(place.Placement('top'), (0.03, 0.04, 0.05))
    assert np.allclose(p, (0.0, 0.0, 0.025))
    assert np.allclose(r, np.eye(3))          # right +X, top towards the back, out +Z


def test_a_tag_on_the_front_faces_forward_with_its_top_up(place):
    r, p = place.tag_in_box(place.Placement('front'), (0.03, 0.04, 0.05))
    assert np.allclose(p, (0.0, -0.02, 0.0))
    assert np.allclose(r[:, 0], (1, 0, 0)) and np.allclose(r[:, 1], (0, 0, 1))
    assert np.allclose(r[:, 2], (0, -1, 0))


@pytest.mark.parametrize('face', list(NORMALS))
def test_every_face_and_turn_is_a_proper_rotation_out_of_that_face(place, face):
    for up in place.ups(face):
        r, p = place.tag_in_box(place.Placement(face, up), (0.03, 0.04, 0.05))
        assert np.allclose(r.T @ r, np.eye(3)) and np.linalg.det(r) == pytest.approx(1.0)
        assert np.allclose(r[:, 2], place.FACES[face])
        assert np.allclose(r[:, 1], place.FACES[up])


def test_the_offset_is_right_and_up_as_seen_looking_at_the_tag(place):
    # On top with its top towards the box's right (+X), the tag's right is
    # the box's front (-Y).
    _, p = place.tag_in_box(place.Placement('top', 'right', (5.0, 3.0)), (0.03, 0.03, 0.03))
    assert np.allclose(p, (0.003, -0.005, 0.015))


def test_problems_are_said_in_the_teachers_words(place):
    assert place.problems(place.Placement('top')) == []
    assert place.problems(place.Placement('lid'))
    (said,) = place.problems(place.Placement('top', 'bottom'))
    assert 'front, back, left, right' in said
    (past,) = place.problems(place.Placement('top', '', (-20.0, 0.0)), box_mm=(30, 30, 30))
    assert '20 mm left' in past and '15 mm' in past
    assert place.problems(place.Placement('top', '', (10.0, -10.0)), box_mm=(30, 30, 30)) == []
    assert place.problems(place.Placement('top', '', ('a', 0)))


@pytest.mark.parametrize('face,up', PAIRS)
def test_a_level_box_comes_back_from_its_tag_seen_by_any_camera(place, face, up):
    rng = np.random.default_rng(hash((face, up)) % 2**32)
    box = (0.03, 0.045, 0.06)
    placed = place.Placement(face, up, (4.0, -2.0))
    r_box, p_box = yaw_rotation(37.0), np.array([0.21, -0.04, 0.05])
    r_bt, p_bt = place.tag_in_box(placed, box)
    r_tag, p_tag = r_box @ r_bt, r_box @ p_bt + p_box
    for _ in range(3):
        rc, pc = random_rotation(rng), rng.normal(scale=0.3, size=3)
        seen = (rc.T @ r_tag, rc.T @ (p_tag - pc))       # the tag in the camera
        r, p = place.thing_pose((rc, pc), seen, placed, box)
        assert np.allclose(r, r_box, atol=1e-9) and np.allclose(p, p_box, atol=1e-9)


def test_a_wrong_tilt_is_levelled_and_the_tags_centre_kept(place):
    box = (0.03, 0.03, 0.03)
    placed = place.Placement('top')
    r_box, p_box = yaw_rotation(-20.0), np.array([0.2, 0.0, 0.05])
    r_bt, p_bt = place.tag_in_box(placed, box)
    tilt = np.array([[1, 0, 0], [0, math.cos(0.4), -math.sin(0.4)],
                     [0, math.sin(0.4), math.cos(0.4)]])     # 23 degrees about the tag's x
    r_tag, p_tag = r_box @ r_bt @ tilt, r_box @ p_bt + p_box
    r, p = place.thing_pose((np.eye(3), np.zeros(3)), (r_tag, p_tag), placed, box)
    assert np.allclose(r, r_box, atol=1e-9)
    assert np.allclose(p, p_box, atol=1e-9)
    r_raw, _ = place.thing_pose((np.eye(3), np.zeros(3)), (r_tag, p_tag), placed, box,
                                upright=False)
    assert not np.allclose(r_raw, r_box, atol=1e-3)


def test_level_takes_the_heading_from_whichever_side_axis_is_flatter(place):
    assert np.allclose(place.level(yaw_rotation(50.0)), yaw_rotation(50.0))
    on_its_side = np.array([[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]])
    assert np.allclose(place.level(on_its_side), np.eye(3))


def test_the_error_share_falls_with_size_as_measured(place):
    assert place.error_share(10) == 0.041 and place.error_share(500) == 0.006
    assert place.error_share(50) == pytest.approx(0.013)
    shares = [place.error_share(s) for s in range(10, 200, 5)]
    assert shares == sorted(shares, reverse=True)


def test_a_quaternion_turns_into_its_rotation(place):
    tags = load('tags')
    rng = np.random.default_rng(7)
    for r in (random_rotation(rng) for _ in range(20)):
        assert np.allclose(place.rotation_from_quaternion(*tags.quaternion(r)), r)
