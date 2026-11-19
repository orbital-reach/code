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


# --- a place learned from the arm camera (D-074) -----------------------------

FLOOR = [(0.25, 0.2), (-0.2, 0.25), (-0.25, -0.2), (0.2, -0.25), (0.0, 0.0)]


def moved(cp, rotation, position, shift, turn_deg, axis=(0.3, -0.5, 0.8)):
    """Return a camera's (rotation, position) shifted `shift` m, turned `turn_deg` about `axis`."""
    axis = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    return (cp._exp(axis * math.radians(turn_deg)) @ rotation,
            np.asarray(position) + np.asarray(shift, dtype=float))


def spot(cp, true, b, at, rng=None, side_px=40.0):
    """Return what a camera at `true` and the arm camera say of a tag at `b`; noisy with `rng`."""
    r, t = true
    b = np.asarray(b, dtype=float)
    a = r.T @ (b - t)
    distance = float(np.linalg.norm(a))
    along = load('placement').error_share(side_px) * distance / cp.BOUND_SIGMAS
    if rng is not None:
        u = a / distance
        noise = rng.normal(0.0, cp.ACROSS_SHARE * along, 3)
        noise += (rng.normal(0.0, along) - noise @ u) * u
        a, b = a + noise, b + rng.normal(0.0, 0.005, 3)
    return cp.Spot(a, b, along, 0.005, at)


def off(cp, learner, true, b):
    """(how far off the learned place puts a tag at `b`, how far off it says it may be)."""
    r, t = true
    a = r.T @ (np.asarray(b, dtype=float) - t)
    got = learner.place.rotation @ a + learner.place.position
    return float(np.linalg.norm(got - b)), cp.place_error(learner.place, a)


@pytest.fixture
def front_left(cp):
    return cp.load_places(PLACES_YAML, ENCLOSURE_YAML)['front_left']


def test_a_learner_starts_at_the_nominal_place(cp, front_left):
    learner = cp.PlaceLearner(front_left)
    assert learner.place is front_left and learner.place.source == cp.NOMINAL
    r, t, cov = cp.fit(front_left, [])
    assert r == pytest.approx(front_left.rotation) and t == pytest.approx(front_left.position)
    # Where nothing is said, the nominal errors come back out as they went in.
    a = front_left.rotation.T @ (np.zeros(3) - front_left.position)
    assert cp.place_error(front_left, a) == cp.reach_error(front_left, np.linalg.norm(a))
    w = np.array([0.1, -0.2, 0.3])
    assert cp._log(cp._exp(w)) == pytest.approx(w)


def test_one_spot_moves_a_place_only_as_far_as_it_can_say(cp, front_left):
    true = moved(cp, front_left.rotation, front_left.position, (-0.12, -0.08, -0.05), 12.0)
    learner = cp.PlaceLearner(front_left)
    before = off(cp, learner, true, (0.0, 0.0, 0.015))
    assert learner.add(spot(cp, true, (0.15, 0.1, 0.015), 0.0)) == 'taken'
    here = learner.place
    assert here.source == cp.LEARNED and here.covariance.shape == (6, 6)
    assert here.error_m < front_left.error_m
    # One spot cannot say how the camera is turned about its own line to it.
    assert here.error_deg == pytest.approx(front_left.error_deg)
    # Measured 2026-11-18: 13.7 cm off at the floor's middle before, 3.7 cm
    # after, and said to be 6.2 cm.
    after = off(cp, learner, true, (0.0, 0.0, 0.015))
    assert before[0] > 0.1 and after[0] < 0.05 and after[0] <= after[1] < before[1]


def test_a_few_spots_spread_out_put_a_moved_camera_within_a_few_cm(cp, front_left):
    """
    The operator, 2026-11-18: after a few shared sightings, good to a few cm.

    Each trial hangs the camera somewhere within its errors, shares six
    noisy spots across the floor (the noise each Spot says it has), and
    asks where a seventh tag is. ON THE FIT'S OWN NOISE MODEL: what real
    pictures do is not measured yet. Measured 2026-11-18 over 300 trials:
    0.8 cm off at the median, 2.2 at the 95th, the claim covering 287.
    """
    errors, covered = [], 0
    trials = 60
    for k in range(trials):
        rng = np.random.default_rng(k)
        shift = rng.uniform(-1.0, 1.0, 3)
        shift *= front_left.error_m * rng.uniform(0.3, 1.0) / np.max(np.abs(shift))
        true = moved(cp, front_left.rotation, front_left.position, shift,
                     front_left.error_deg * rng.uniform(0.3, 1.0), rng.normal(size=3))
        learner = cp.PlaceLearner(front_left)
        for i in range(6):
            b = (rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 0.015)
            learner.add(spot(cp, true, b, 10.0 * i, rng))
        error, claim = off(cp, learner, true,
                           (rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 0.015))
        errors.append(error)
        covered += error <= claim
    assert np.median(errors) < 0.015
    assert sum(e < 0.03 for e in errors) >= 0.9 * trials
    assert covered >= 0.9 * trials


def test_near_its_spots_a_learned_place_is_finer_than_its_errors_added(cp, front_left):
    true = moved(cp, front_left.rotation, front_left.position, (-0.12, -0.08, -0.05), 12.0)
    learner = cp.PlaceLearner(front_left)
    for i, (x, y) in enumerate(FLOOR):
        assert learner.add(spot(cp, true, (x, y, 0.015), 10.0 * i)) == 'taken'
    error, claim = off(cp, learner, true, (0.1, -0.1, 0.03))
    a = true[0].T @ (np.array([0.1, -0.1, 0.03]) - true[1])
    assert error <= claim == pytest.approx(cp.MIN_ERROR_M)
    # error_m and error_deg added as if off independently: 6.9 cm here,
    # measured, where the place is 0.3 mm off.
    assert cp.reach_error(learner.place, np.linalg.norm(a)) > 3 * claim


def test_the_same_still_tag_counts_once(cp, front_left):
    """Seen again where it was, it has the same error: one spot, refreshed now and then."""
    true = moved(cp, front_left.rotation, front_left.position, (0.05, 0.0, 0.0), 5.0)
    learner = cp.PlaceLearner(front_left)
    results = [learner.add(spot(cp, true, (0.1, 0.1, 0.015), 0.1 * i)) for i in range(50)]
    assert results[0] == 'taken' and set(results[1:]) == {'same'}
    assert len(learner.spots) == 1
    # Later, and 5 mm away: the same place, refreshed.
    assert learner.add(spot(cp, true, (0.105, 0.1, 0.015), cp.SPOT_REFRESH_S + 1.0)) == 'taken'
    assert len(learner.spots) == 1 and learner.spots[0].in_base[0] == pytest.approx(0.105)


def test_a_far_spot_is_turned_away_and_three_in_a_row_say_the_camera_moved(cp, front_left):
    first = moved(cp, front_left.rotation, front_left.position, (-0.12, -0.08, -0.05), 12.0)
    learner = cp.PlaceLearner(front_left)
    for i, (x, y) in enumerate(FLOOR + [(0.3, 0.0)]):
        learner.add(spot(cp, first, (x, y, 0.015), 10.0 * i))
    assert len(learner.spots) == 6
    # Bumped 10 cm and turned 5 degrees: some 20 sd off what was learned.
    second = moved(cp, first[0], first[1], (0.10, 0.0, 0.0), 5.0, axis=(0.0, 0.0, 1.0))
    b1, b2, b3 = (0.1, 0.1, 0.015), (-0.1, 0.2, 0.015), (0.2, -0.15, 0.015)
    assert learner.add(spot(cp, second, b1, 100.0)) == 'turned away'
    assert learner.add(spot(cp, second, b1, 101.0)) == 'turned away'
    assert len(learner.turned_away) == 1                  # the same place counts once
    assert learner.add(spot(cp, second, b2, 102.0)) == 'turned away'
    assert learner.add(spot(cp, second, b3, 103.0)) == 'moved'
    assert learner.moves == 1 and len(learner.spots) == 3 and learner.turned_away == []
    assert learner.add(spot(cp, second, (-0.2, -0.1, 0.015), 104.0)) == 'taken'
    error, claim = off(cp, learner, second, (0.0, 0.1, 0.03))
    assert error < 0.01 and error <= claim


def test_one_wild_spot_is_turned_away_and_the_next_good_one_ends_the_run(cp, front_left):
    true = moved(cp, front_left.rotation, front_left.position, (-0.12, -0.08, -0.05), 12.0)
    learner = cp.PlaceLearner(front_left)
    for i, (x, y) in enumerate(FLOOR):
        learner.add(spot(cp, true, (x, y, 0.015), 10.0 * i))
    good = spot(cp, true, (0.1, 0.0, 0.015), 99.0)
    wild = cp.Spot(good.in_camera, np.array([0.1, 0.5, 0.015]), good.along_m, 0.005, 99.0)
    assert learner.add(wild) == 'turned away' and len(learner.spots) == 5
    assert learner.add(spot(cp, true, (0.3, 0.0, 0.015), 100.0)) == 'taken'
    assert learner.turned_away == [] and learner.moves == 0
    learner.forget()
    assert learner.place is front_left and learner.spots == []
