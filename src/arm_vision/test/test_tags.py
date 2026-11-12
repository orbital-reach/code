"""
Hold up the tag catalog, finding tags, and placing them (arm_vision.tags).

The numbers the assertions use were measured on these same synthetic
pictures on 2026-10-20 (docs/fiducial-tags.md s4), with room left over;
they say what the code does on clean pictures, not what a real camera will.
"""
import math

from conftest import (CAMERA_K, facing, FAMILY, FISHEYE_D, FISHEYE_K, fisheye_picture,
                      picture, PKG, tag_corners)
import cv2
import numpy as np
import pytest


# --- the catalog -------------------------------------------------------------

def test_the_shipped_catalog_loads_and_its_size_test_is_one_tag_per_size(tags):
    catalog = tags.load_catalog(PKG / 'config' / 'tags.yaml')
    assert catalog.dictionary == FAMILY
    test = catalog.with_role('test')
    # Five since 2026-10-29: 501 was cut off the sheet for the test cube.
    assert len(test) == 5, test
    assert len({t.size_mm for t in test}) == len(test)
    assert catalog.get(503).size_m == pytest.approx(0.030)
    assert catalog.get(7) is None


def test_the_test_cube_has_the_size_measured_on_its_paper(tags):
    """The sheet printed at 94.92%; a pose built on 20 mm would be 7% too far."""
    cube = tags.load_catalog(PKG / 'config' / 'tags.yaml').get(501)
    assert (cube.role, cube.name) == ('object', 'test cube')
    assert cube.size_mm == pytest.approx(18.71)


def test_every_problem_in_a_catalog_is_reported_at_once(tags):
    data = {'dictionary': FAMILY, 'tags': [
        {'id': 1, 'size_mm': 30, 'role': 'object', 'name': 'a'},
        {'id': 1, 'size_mm': 30, 'role': 'object', 'name': 'b'},
        {'id': 587, 'size_mm': 30, 'role': 'object', 'name': 'c'},
        {'id': 2, 'size_mm': 0, 'role': 'object', 'name': 'd'},
        {'id': 3, 'size_mm': 30, 'role': 'snack', 'name': 'e'},
        {'id': 4, 'size_mm': 30, 'role': 'object', 'name': ' '},
    ]}
    with pytest.raises(tags.CatalogError) as e:
        tags.parse_catalog(data)
    text = str(e.value)
    for words in ('tag 1 is listed twice', '0 to 586', 'size_mm 0',
                  "role 'snack'", 'tag 4 needs a name'):
        assert words in text, text


def test_a_family_opencv_does_not_have_is_refused(tags):
    with pytest.raises(tags.CatalogError, match='not an OpenCV tag family'):
        tags.parse_catalog({'dictionary': 'DICT_QR', 'tags': []})


# --- finding -----------------------------------------------------------------

def test_a_tag_is_found_by_its_number_with_its_corners_in_printed_order(tags):
    img, true = picture(tags, 42, 0.04, facing(), [0.0, 0.0, 0.5])
    (seen,) = tags.Finder(FAMILY).find(img)
    assert seen.id == 42
    assert np.abs(seen.corners - true).max() < 1.0


def test_corners_stay_in_printed_order_however_the_tag_is_turned(tags):
    # Spun a quarter turn about its face, the printed top-left lands at the
    # picture's bottom-left, and is still listed first.
    img, true = picture(tags, 42, 0.04, facing(spin_deg=90), [0.0, 0.0, 0.5])
    (seen,) = tags.Finder(FAMILY).find(img)
    assert np.abs(seen.corners - true).max() < 1.0
    x, y = seen.corners[0]
    assert x < seen.center[0] and y > seen.center[1]


def test_one_cell_of_white_is_not_enough_on_something_dark_and_two_are(tags):
    # Why the sheet draws two (tag_sheet's docstring): with one, OpenCV keeps
    # the outer edge of the white as the candidate, and it does not decode.
    def found(margin):
        img, _ = picture(tags, 9, 0.04, facing(), [0.0, 0.0, 0.5],
                         margin_cells=margin, background=40)
        return [s.id for s in tags.Finder(FAMILY).find(img)]
    assert found(1) == []
    assert found(2) == [9]


def test_a_40_pixel_tag_reads_through_blur_and_jpeg(tags):
    # Measured 2026-10-20, JPEG 80, 12 spins and places each: every tag read
    # at 20 px sharp, 32 px at blur 1.0, 40 px at blur 1.5; at blur 1.5 not
    # one 32 px tag did. 40 is the planning number for reading a number.
    z = CAMERA_K[0] * 0.04 / 40
    img, _ = picture(tags, 5, 0.04, facing(spin_deg=30), [0.03, -0.02, z],
                     blur=1.5, jpeg=80)
    (seen,) = tags.Finder(FAMILY).find(img)
    assert seen.id == 5
    assert seen.side_px == pytest.approx(40, abs=1.5)


def test_a_picture_with_no_tag_finds_nothing(tags):
    assert tags.Finder(FAMILY).find(np.full((1200, 1600), 255, np.uint8)) == []


# --- placing -----------------------------------------------------------------

def matrix(q):
    """Return the rotation matrix of an (x, y, z, w) quaternion."""
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def angle_between(q1, q2):
    dot = abs(float(np.dot(q1, q2)))
    return math.degrees(2 * math.acos(min(1.0, dot)))


@pytest.mark.parametrize('tilt', [0, 30, 60, 75])
def test_a_tag_is_placed_within_a_few_mm_and_degrees_at_half_a_metre(tags, tilt):
    # Measured: under 1.6 mm at every tilt here. Synthetic, so this is the
    # arithmetic's error, not a camera's.
    where = [0.05, -0.02, 0.5]
    rvec = facing(tilt_deg=tilt)
    img, _ = picture(tags, 3, 0.04, rvec, where)
    (seen,) = tags.Finder(FAMILY).find(img)
    placed = tags.locate(seen.corners, 0.04, CAMERA_K)
    assert np.linalg.norm(np.array(placed.position) - where) < 0.005
    truth = tags.quaternion(cv2.Rodrigues(np.float64(rvec))[0])
    assert angle_between(placed.orientation, truth) < 2.0
    assert placed.reproj_px < 0.5


def test_an_exactly_face_on_square_is_placed_right(tags):
    # Where OpenCV's IPPE_SQUARE alone went wrong 94 times in 100 (locate's
    # docstring): corners that are an exact square, straight from the
    # projection, no picture and no noise.
    rng = np.random.default_rng(5)
    for _ in range(50):
        size, z = rng.choice([0.02, 0.03, 0.06]), rng.uniform(0.3, 1.0)
        rvec = facing(spin_deg=rng.uniform(-180, 180))
        where = [rng.uniform(-0.25, 0.25) * z, rng.uniform(-0.18, 0.18) * z, z]
        corners, _ = cv2.projectPoints(tag_corners(size), np.float64(rvec),
                                       np.float64(where), np.array(CAMERA_K).reshape(3, 3),
                                       np.zeros(5))
        placed = tags.locate(corners.reshape(4, 2), size, CAMERA_K)
        truth = tags.quaternion(cv2.Rodrigues(np.float64(rvec))[0])
        assert angle_between(placed.orientation, truth) < 1.0
        assert np.linalg.norm(np.array(placed.position) - where) < 0.001
        assert placed.ambiguity < 0.3


def test_a_small_tags_wrong_tilt_is_flagged(tags):
    # Two poses fit a small square seen nearly face on (locate's docstring).
    # A seeded sample, so the counts are the same every run.
    rng = np.random.default_rng(11)
    wrong = flagged = 0
    for _ in range(30):
        z = rng.uniform(0.4, 1.0)
        size = 30 * z / CAMERA_K[0]                    # 30 px across
        rvec = facing(tilt_deg=rng.choice([0, 5, 10]), spin_deg=rng.uniform(-180, 180))
        where = [rng.uniform(-0.2, 0.2) * z, rng.uniform(-0.15, 0.15) * z, z]
        img, _ = picture(tags, 11, size, rvec, where, blur=0.8, jpeg=85)
        found = tags.Finder(FAMILY).find(img)
        if not found:
            continue
        placed = tags.locate(found[0].corners, size, CAMERA_K)
        tilt_err = math.degrees(math.acos(np.clip(
            matrix(placed.orientation)[:, 2] @ cv2.Rodrigues(np.float64(rvec))[0][:, 2],
            -1, 1)))
        if tilt_err > 5:
            wrong += 1
            flagged += placed.ambiguity > 0.3
    assert wrong >= 5, wrong
    assert flagged >= 0.8 * wrong, (flagged, wrong)


def test_a_tag_facing_the_camera_points_its_z_back_at_the_lens(tags):
    img, _ = picture(tags, 3, 0.04, facing(), [0.0, 0.0, 0.5])
    (seen,) = tags.Finder(FAMILY).find(img)
    placed = tags.locate(seen.corners, 0.04, CAMERA_K)
    # Third column of the rotation: the tag's z in the camera's frame.
    assert matrix(placed.orientation)[:, 2] == pytest.approx([0.0, 0.0, -1.0], abs=0.02)


def test_the_size_scales_the_distance(tags):
    # The reason tags.yaml is the one place a size is written: tell the
    # detector a 40 mm tag is 20 mm and it puts it at half the distance.
    img, _ = picture(tags, 3, 0.04, facing(), [0.0, 0.0, 0.5])
    (seen,) = tags.Finder(FAMILY).find(img)
    assert tags.locate(seen.corners, 0.02, CAMERA_K).position[2] == pytest.approx(
        0.25, abs=0.002)


def test_no_calibration_or_no_size_places_nothing(tags):
    corners = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], dtype=float)
    assert tags.locate(corners, 0.04, [0.0] * 9) is None
    assert tags.locate(corners, 0.0, CAMERA_K) is None
    assert not tags.calibrated([0.0] * 9)
    assert not tags.calibrated([])
    assert tags.calibrated(CAMERA_K)


# --- a fisheye lens (D-070) -------------------------------------------------------

def fisheye_corners(size_m, rvec, tvec):
    """Return where cv2.fisheye's own projection puts a tag's corners, pixels."""
    seen, _ = cv2.fisheye.projectPoints(
        tag_corners(size_m).reshape(-1, 1, 3), np.float64(rvec), np.float64(tvec),
        np.array(FISHEYE_K).reshape(3, 3), np.array(FISHEYE_D))
    return seen.reshape(4, 2)


def test_ideal_points_take_a_pinhole_lens_bend_out(tags):
    spots = np.array([[0.1, 0.05, 1.0], [-0.3, 0.2, 1.0], [0.4, -0.3, 1.0]])
    d = [-0.3, 0.1, 0.001, -0.002, 0.0]
    pixels, _ = cv2.projectPoints(spots, np.zeros(3), np.zeros(3),
                                  np.array(CAMERA_K).reshape(3, 3), np.array(d))
    ideal = tags.ideal_points(pixels.reshape(-1, 2), CAMERA_K, d, 'plumb_bob')
    # OpenCV undoes a pinhole bend by iteration: off by 1.6e-6 at the worst here.
    assert ideal == pytest.approx(spots[:, :2], abs=1e-5)


def test_ideal_points_take_a_fisheyes_bend_out_far_off_its_axis(tags):
    # The last spot is 63 degrees off the axis, where a pinhole lens could
    # not have seen it inside this picture at all.
    spots = np.array([[0.1, 0.05, 1.0], [-0.5, 0.3, 1.0], [1.9, -0.6, 1.0]])
    pixels, _ = cv2.fisheye.projectPoints(
        spots.reshape(-1, 1, 3), np.zeros(3), np.zeros(3),
        np.array(FISHEYE_K).reshape(3, 3), np.array(FISHEYE_D))
    assert math.degrees(math.atan(math.hypot(1.9, 0.6))) == pytest.approx(63.3, abs=0.1)
    ideal = tags.ideal_points(pixels.reshape(-1, 2), FISHEYE_K, FISHEYE_D, 'equidistant')
    assert ideal == pytest.approx(spots[:, :2], abs=1e-5)


def test_no_ideal_points_for_a_lens_it_does_not_know_or_a_spot_side_on_to_it(tags):
    middle = np.array([[960.0, 540.0]])
    assert tags.ideal_points(middle, FISHEYE_K, FISHEYE_D, 'equidistant') is not None
    assert tags.ideal_points(middle, FISHEYE_K, FISHEYE_D, 'mei') is None
    assert tags.ideal_points(middle, [0.0] * 9, FISHEYE_D, 'equidistant') is None
    # 85 degrees off the axis of a fisheye that bends nothing: 1.48 rad from
    # the middle. A picture without distortion has no place for it.
    side_on = np.array([[960.0 + 611.0 * math.radians(85.0), 540.0]])
    assert tags.ideal_points(side_on, FISHEYE_K, [], 'equidistant') is None


@pytest.mark.parametrize('where', [(0.0, 0.0, 0.5), (0.25, 0.1, 0.5), (-0.5, -0.2, 0.6)])
def test_a_tag_under_a_fisheye_is_placed_from_its_corners(tags, where):
    rvec = facing(tilt_deg=20, spin_deg=35)
    corners = fisheye_corners(0.06, rvec, where)
    placed = tags.locate(corners, 0.06, FISHEYE_K, FISHEYE_D, 'equidistant')
    assert placed.position == pytest.approx(where, abs=1e-4)
    assert angle_between(placed.orientation, tags.quaternion(cv2.Rodrigues(rvec)[0])) < 0.1


def test_the_same_corners_taken_for_a_pinhole_lens_put_the_tag_somewhere_else(tags):
    """What the fisheye model is for: 34 degrees off the axis, 60 mm out without it."""
    where = (0.3, 0.15, 0.5)
    corners = fisheye_corners(0.06, facing(), where)
    as_fisheye = tags.locate(corners, 0.06, FISHEYE_K, FISHEYE_D, 'equidistant')
    as_pinhole = tags.locate(corners, 0.06, FISHEYE_K, [], 'plumb_bob')
    assert np.linalg.norm(np.subtract(as_fisheye.position, where)) < 1e-4
    assert np.linalg.norm(np.subtract(as_pinhole.position, where)) > 0.03


def test_a_lens_it_does_not_know_places_nothing(tags):
    corners = fisheye_corners(0.06, facing(), (0.0, 0.0, 0.5))
    assert tags.locate(corners, 0.06, FISHEYE_K, FISHEYE_D, 'mei') is None


@pytest.mark.parametrize('where', [(0.0, 0.0, 0.5), (0.2, 0.1, 0.5)])
def test_a_tag_in_a_drawn_fisheye_picture_is_found_and_placed(tags, where):
    img, true = fisheye_picture(tags, 7, 0.06, facing(spin_deg=20), where)
    (seen,) = tags.Finder(FAMILY).find(img)
    assert seen.id == 7
    assert np.abs(seen.corners - true).max() < 1.0
    placed = tags.locate(seen.corners, 0.06, FISHEYE_K, FISHEYE_D, 'equidistant')
    assert placed.position == pytest.approx(where, abs=0.005)


def test_quaternions_match_opencvs_rotations(tags):
    rng = np.random.default_rng(1)
    for _ in range(200):
        rvec = rng.uniform(-math.pi, math.pi, 3)
        rot = cv2.Rodrigues(rvec)[0]
        q = tags.quaternion(rot)
        assert q[3] >= 0
        assert np.abs(matrix(q) - rot).max() < 1e-9


# --- showing -----------------------------------------------------------------

def test_annotate_draws_on_a_colour_copy_and_leaves_the_picture_alone(tags):
    img, _ = picture(tags, 3, 0.04, facing(), [0.0, 0.0, 0.5])
    before = img.copy()
    seen = tags.Finder(FAMILY).find(img)
    out = tags.annotate(img, seen)
    assert out.shape == img.shape + (3,)
    assert (img == before).all()
    green = (out[:, :, 1] > 200) & (out[:, :, 0] < 50)
    assert green.sum() > 100
