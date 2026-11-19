"""
Hold up a fixed camera's nominal place (arm_vision.camera_place, D-070).

Where the file puts each camera, read against the enclosure's own file; the
frame a camera aimed at a spot has; how far off a thing seen through such a
place may be; and every way the file can be wrong. No ROS.
"""
import math

from conftest import load, PKG
import numpy as np
import pytest
import yaml

PLACES_YAML = PKG / 'config' / 'camera_places.yaml'
DESCRIPTION = PKG.parents[0] / 'arm_description' / 'config'
ENCLOSURE_YAML = DESCRIPTION / 'enclosure.yaml'
CAMERAS_YAML = DESCRIPTION / 'cameras' / 'cameras.yaml'
BOX = (np.array([-0.4, -0.3, 0.0]), np.array([0.4, 0.3, 1.0]))


@pytest.fixture
def cp():
    return load('camera_place')


def entry(**changes):
    out = {'corner': [1, 1], 'aims_at_m': [0.0, 0.0, 0.2], 'error_m': 0.1, 'error_deg': 20.0}
    out.update(changes)
    return {k: v for k, v in out.items() if v is not None}


# --- the frame of a camera aimed at a spot -----------------------------------

def test_a_level_camera_looks_at_its_spot_with_the_ceiling_at_its_pictures_top(cp):
    position, spot = np.array([0.4, 0.3, 1.0]), np.array([0.0, 0.0, 0.2])
    r = cp.looking(position, spot)
    right, down, out = r[:, 0], r[:, 1], r[:, 2]
    assert out == pytest.approx((spot - position) / np.linalg.norm(spot - position))
    assert r.T @ r == pytest.approx(np.eye(3), abs=1e-12)
    assert np.linalg.det(r) == pytest.approx(1.0)
    assert right[2] == pytest.approx(0.0)       # held level: its horizon is flat
    assert down[2] < 0                          # and down in the picture is down


def test_right_in_the_picture_is_the_cameras_own_right(cp):
    # Looking along +x from behind the arm, held level: +y, the left wall, is
    # on the picture's left.
    r = cp.looking([-1.0, 0.0, 0.5], [0.0, 0.0, 0.5])
    assert r[:, 0] == pytest.approx((0.0, -1.0, 0.0))
    assert r[:, 1] == pytest.approx((0.0, 0.0, -1.0))


def test_a_camera_looking_straight_down_needs_the_wall_at_its_pictures_top(cp):
    with pytest.raises(cp.PlacesError, match='picture_top'):
        cp.looking([0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
    r = cp.looking([0.0, 0.0, 1.0], [0.0, 0.0, 0.0], picture_top=[1.0, 0.0, 0.0])
    assert r[:, 2] == pytest.approx((0.0, 0.0, -1.0))
    assert -r[:, 1] == pytest.approx((1.0, 0.0, 0.0))    # the front wall at the top
    assert r[:, 0] == pytest.approx((0.0, -1.0, 0.0))    # so the right wall on the right
    with pytest.raises(cp.PlacesError, match='aim at the spot'):
        cp.looking([0.0, 0.0, 1.0], [0.0, 0.0, 1.0])


# --- the file ------------------------------------------------------------------

def test_the_shipped_places_are_the_enclosures_ceiling_corners_and_its_middle(cp):
    low, high = cp.enclosure_box(ENCLOSURE_YAML)
    places = cp.load_places(PLACES_YAML, ENCLOSURE_YAML)
    assert sorted(places) == ['back_left', 'back_right', 'front_left', 'front_right',
                              'overhead']
    # Front is +x and left is +y, as the SIMULATION's corner views have them.
    assert places['front_left'].position == pytest.approx((high[0], high[1], high[2]))
    assert places['front_right'].position == pytest.approx((high[0], low[1], high[2]))
    assert places['back_left'].position == pytest.approx((low[0], high[1], high[2]))
    assert places['back_right'].position == pytest.approx((low[0], low[1], high[2]))
    assert places['overhead'].position == pytest.approx(
        ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, high[2]))
    for camera, place in places.items():
        assert place.source == cp.NOMINAL and place.error_m > 0 and place.error_deg > 0
        assert place.rotation[2, 2] < 0, camera          # every one looks downwards


def test_each_shipped_camera_looks_at_the_spot_its_entry_names(cp):
    places = cp.load_places(PLACES_YAML, ENCLOSURE_YAML)
    raw = yaml.safe_load(PLACES_YAML.read_text())['cameras']
    for camera, place in places.items():
        to_spot = np.array(raw[camera]['aims_at_m']) - place.position
        along = to_spot @ place.rotation[:, 2]
        assert along == pytest.approx(np.linalg.norm(to_spot)), camera
    overhead = places['overhead']
    assert -overhead.rotation[:, 1] == pytest.approx((1.0, 0.0, 0.0))
    for corner in ('front_left', 'front_right', 'back_left', 'back_right'):
        assert places[corner].rotation[2, 0] == pytest.approx(0.0), corner


def test_every_shipped_fixed_camera_is_a_real_camera_and_none_is_the_arms(cp):
    """A camera renamed in cameras.yaml would otherwise lose its place without a word."""
    to = load('tag_objects')
    real = to.real_cameras(CAMERAS_YAML)
    places = cp.load_places(PLACES_YAML, ENCLOSURE_YAML)
    assert set(places) <= set(real), set(places) - set(real)
    assert 'wrist' not in places      # the arm camera's place is TF's, from the joints


def test_the_places_follow_the_enclosure_not_numbers_of_their_own(cp):
    data = {'cameras': {
        'a': entry(corner=[1, -1]),
        'b': entry(corner=[0, 0], aims_at_m=[0.0, 0.0, 0.0], picture_top=[0.0, 1.0, 0.0])}}
    places = cp.parse_places(data, BOX)
    assert places['a'].position == pytest.approx((0.4, -0.3, 1.0))
    assert places['b'].position == pytest.approx((0.0, 0.0, 1.0))
    taller = (BOX[0], np.array([0.5, 0.3, 2.0]))
    assert cp.parse_places(data, taller)['a'].position == pytest.approx((0.5, -0.3, 2.0))


def test_every_problem_in_the_file_is_reported_at_once(cp):
    data = {'cameras': {
        'a': entry(corner=[2, 0]),
        'b': entry(aims_at_m=None),
        'c': entry(error_m=0),
        'd': entry(picture_top=[0, 0, 0]),
        'e': entry(corner=[0, 0], aims_at_m=[0.0, 0.0, 0.0]),     # straight down, no top
        'f': 'in the corner',
        'g': entry(error_deg=None),
    }}
    with pytest.raises(cp.PlacesError) as caught:
        cp.parse_places(data, BOX)
    text = str(caught.value)
    for camera, word in (('a', 'corner'), ('b', 'aims_at_m'), ('c', 'error_m'),
                         ('d', 'picture_top'), ('e', 'picture_top'), ('f', 'mapping'),
                         ('g', 'error_m and error_deg')):
        assert any(line.startswith(f'camera_places.yaml: {camera}') and word in line
                   for line in text.splitlines()), (camera, text)
    assert len(text.splitlines()) == 7
    for bad in ([], {'cameras': {}}, {'cameras': ['overhead']}):
        with pytest.raises(cp.PlacesError):
            cp.parse_places(bad, BOX)


def test_a_missing_or_broken_file_is_a_places_error_naming_it(cp, tmp_path):
    with pytest.raises(cp.PlacesError, match='nowhere.yaml'):
        cp.load_places(tmp_path / 'nowhere.yaml', ENCLOSURE_YAML)
    with pytest.raises(cp.PlacesError, match='no-enclosure.yaml'):
        cp.load_places(PLACES_YAML, tmp_path / 'no-enclosure.yaml')
    bad = tmp_path / 'enclosure.yaml'
    bad.write_text('enclosure: {ros__parameters: {interior_min: [0, 0, 1], '
                   'interior_max: [1, 1, 0.5]}}')
    with pytest.raises(cp.PlacesError, match='above the first'):
        cp.enclosure_box(bad)


def test_a_place_is_named_by_its_corner(cp):
    places = cp.parse_places({'cameras': {
        'fl': entry(corner=[1, 1]), 'br': entry(corner=[-1, -1]),
        'front': entry(corner=[1, 0]),
        'top': entry(corner=[0, 0], aims_at_m=[0.0, 0.0, 0.0], picture_top=[1, 0, 0])}}, BOX)
    assert cp.corner_words(places['fl'], BOX) == 'the front-left ceiling corner'
    assert cp.corner_words(places['br'], BOX) == 'the back-right ceiling corner'
    assert cp.corner_words(places['front'], BOX) == 'the middle of the front wall, at the ceiling'
    assert cp.corner_words(places['top'], BOX) == 'the middle of the ceiling'


# --- how rough ---------------------------------------------------------------------

def test_a_thing_is_as_far_off_as_the_position_and_the_aim_swung_out_to_it(cp):
    place = cp.Place(np.eye(3), np.zeros(3), 0.10, 20.0)
    assert cp.reach_error(place, 0.0) == pytest.approx(0.10)
    assert cp.reach_error(place, 1.2) == pytest.approx(0.10 + 1.2 * math.tan(math.radians(20)))
    assert cp.reach_error(place, 1.2) == pytest.approx(0.537, abs=0.001)


def test_the_shipped_places_leave_a_thing_on_the_floor_about_half_a_metre_out(cp):
    """
    Hold what "really rough" comes to: 0.35 to 0.6 m, for a thing on the floor.

    The floor straight under a camera is the ceiling's height from it, and
    nothing on the floor is nearer. The operator asked for wide. Under the
    0.787 m ceiling (2026-11-18) the overhead camera's 0.15 m and 15 deg
    give 0.36 m there, and a corner's 0.18 m and 20 deg 0.47 m; under the
    1.067 m taken before, both were over 0.4.
    """
    low, high = cp.enclosure_box(ENCLOSURE_YAML)
    for camera, place in cp.load_places(PLACES_YAML, ENCLOSURE_YAML).items():
        assert 0.35 < cp.reach_error(place, high[2] - low[2]) < 0.6, camera


def test_a_rough_place_is_kept_inside_the_walls(cp):
    assert cp.inside([0.9, -0.1, -0.2], BOX) == pytest.approx((0.4, -0.1, 0.0))
    assert cp.inside([0.1, 0.2, 0.3], BOX) == pytest.approx((0.1, 0.2, 0.3))
    assert cp.inside([-5.0, 5.0, 5.0], BOX) == pytest.approx((-0.4, 0.3, 1.0))
    # Standing on the floor at the lowest, its centre that far above it.
    assert cp.inside([0.1, 0.2, 0.001], BOX, 0.015) == pytest.approx((0.1, 0.2, 0.015))
    assert cp.inside([0.1, 0.2, 0.3], BOX, 0.015) == pytest.approx((0.1, 0.2, 0.3))
