"""
Hold up the LIDAR views (D-054): the cloud, from where the sim views look.

The promise is "the same place and the same lens as the SIMULATION tile", so
the views are checked against the description's own numbers and against the
twin's model of its views (arm_gazebo's sim_view_objects), and then the
drawing: depth honoured, colours by height, dark with a hint until scanned.
"""
import importlib
import importlib.util
import math
import pathlib
import sys

import numpy as np
import pytest
import yaml

PKG = pathlib.Path(__file__).resolve().parents[1]
SRC = PKG.parent
REGISTRY = SRC / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'
SIM_VIEW_OBJECTS = SRC / 'arm_gazebo' / 'scripts' / 'sim_view_objects.py'


@pytest.fixture(scope='module')
def cv():
    """Import the module under test, from this tree."""
    sys.path.insert(0, str(PKG))
    module = importlib.reload(importlib.import_module('arm_lidar.cloud_views'))
    assert str(PKG) in module.__file__, module.__file__
    return module


@pytest.fixture(scope='module')
def urdf(cv):
    return cv.default_views_urdf()


@pytest.fixture(scope='module')
def views(cv, urdf):
    return {v.id: v for v in cv.views_from_urdf(urdf)}


def test_there_is_one_view_per_corner_and_one_from_above(views):
    assert sorted(views) == sorted(
        'lidar_' + n for n in ('front_left', 'front_right', 'back_left',
                               'back_right', 'overhead'))


def test_each_view_sits_where_its_simulation_camera_does(views):
    # arm.urdf.xacro: each top corner at (+-0.28, +-0.28, 0.42), the
    # top-down at (0, 0, 0.55). Front is +x, left is +y.
    where = {'front_left': (0.28, 0.28, 0.42), 'front_right': (0.28, -0.28, 0.42),
             'back_left': (-0.28, 0.28, 0.42), 'back_right': (-0.28, -0.28, 0.42),
             'overhead': (0.0, 0.0, 0.55)}
    for name, xyz in where.items():
        assert views['lidar_' + name].t == pytest.approx(xyz, abs=1e-9), name


def test_the_corners_look_down_at_the_arm_and_the_top_down_straight_down(views):
    for view in views.values():
        forward = view.R[:, 2]            # the optical frame's +z, in base_link
        if view.id == 'lidar_overhead':
            assert forward == pytest.approx((0, 0, -1), abs=1e-9)
            # The picture's top edge faces +x, the front, as sim_overhead's.
            assert -view.R[:, 1] == pytest.approx((1, 0, 0), abs=1e-9)
        else:
            assert forward[2] < -0.3, view.id          # pitched down
            toward_middle = -view.t[:2] / np.linalg.norm(view.t[:2])
            assert forward[:2] @ toward_middle > 0.5, view.id


def test_the_lens_is_the_simulation_views_with_more_pixels(cv, views, urdf):
    # Same field of view as the twin's camera, drawn larger: a point lands at
    # the same place in the picture, scaled, as sim_view_objects has it.
    if not SIM_VIEW_OBJECTS.is_file():
        pytest.skip('no arm_gazebo in this tree')
    spec = importlib.util.spec_from_file_location('svo', SIM_VIEW_OBJECTS)
    svo = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SIM_VIEW_OBJECTS.parent))
    spec.loader.exec_module(svo)
    twin = {c.id: c for c in svo.cameras_from_urdf(urdf)}
    points = np.array([[0.1, 0.05, 0.0], [-0.12, 0.2, 0.15], [0.0, 0.0, 0.3]])
    for view in views.values():
        camera = twin['sim_' + view.id[len('lidar_'):]]
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = view.R, view.t
        theirs, _ = svo.project(camera, pose, points)
        u, v, _ = view.project(points)
        scale = view.width / camera.width
        assert view.height / camera.height == pytest.approx(scale)
        assert len(theirs) == len(points), view.id
        mine = np.column_stack([u, v])
        assert np.allclose(mine, np.array(theirs) * scale, atol=1e-6), view.id


def test_a_point_on_the_axis_lands_in_the_middle(views):
    view = views['lidar_overhead']
    u, v, depth = view.project([[0.0, 0.0, 0.0]])
    assert (u[0], v[0]) == pytest.approx((view.width / 2, view.height / 2))
    assert depth[0] == pytest.approx(0.55)


def test_a_point_behind_a_view_is_not_drawn(cv, views):
    view = views['lidar_overhead']
    u, _, _ = view.project([[0.0, 0.0, 0.9]])
    assert math.isnan(u[0])
    img = cv.render_view(view, [[0.0, 0.0, 0.9]])
    assert (img == cv.BACKGROUND).all()


def test_a_near_point_hides_a_far_one(cv, views):
    view = views['lidar_overhead']
    low, high = [0.0, 0.0, 0.0], [0.0, 0.0, 0.4]      # one above the other
    for order in ((low, high), (high, low)):
        img = cv.render_view(view, np.array(order))
        middle = tuple(img[view.height // 2, view.width // 2])
        # The high point is nearer the camera above, and keeps its colour,
        # whichever order the cloud lists them in.
        near = tuple(cv.shade(cv.height_colours([0.4]), [0.15])[0])
        assert middle == near, order


def test_colours_run_from_the_table_to_the_ceiling(cv):
    low, high = cv.height_colours([0.0, 0.45])
    assert tuple(low) != tuple(high)
    # The table is not drawn in the background's colour (the first render).
    assert sum(abs(int(a) - int(b)) for a, b in zip(low, cv.BACKGROUND)) > 150


def test_an_empty_cloud_says_nothing_is_scanned_yet(cv, views):
    view = views['lidar_front_left']
    empty = cv.render_view(view, np.zeros((0, 3)))
    assert (empty != cv.BACKGROUND).any(axis=2).sum() > 100     # the hint
    some = cv.render_view(view, [[0.0, 0.0, 0.05]])
    hint_rows = slice(view.height - 60, view.height)
    assert (some[hint_rows] != cv.BACKGROUND).any(axis=2).sum() < 100


def test_the_live_slice_is_green_and_on_top(cv, views):
    view = views['lidar_overhead']
    point = [[0.05, 0.05, 0.1]]
    img = cv.render_view(view, point, live=point)
    u, v, _ = view.project(point)
    assert tuple(img[int(round(v[0])), int(round(u[0]))]) == cv.LIVE


def test_a_cached_layer_draws_the_same_picture(cv, views):
    view = views['lidar_back_left']
    rng = np.random.default_rng(1)
    cloud = rng.uniform([-0.3, -0.3, 0], [0.3, 0.3, 0.45], (3000, 3))
    live = cloud[:50]
    layer = cv.Layer(view, cloud)
    assert (cv.compose(view, layer, live, (0, 0, 0.3))
            == cv.render_view(view, cloud, live, (0, 0, 0.3))).all()


def test_a_dot_just_outside_the_picture_still_reaches_in(cv, views):
    view = views['lidar_overhead']
    # The point that projects 2 px left of the picture, at the middle row.
    depth = 0.55
    x_left = -(view.cx + 2) * depth / view.fx
    img = cv.render_view(view, [[0.0, -x_left, 0.0]], voxel_m=0.05)
    edge = img[view.height // 2, :3]
    assert (edge != cv.BACKGROUND).any(axis=1).any()
    # ...and draws no column of colour down the edge, as a clamp would.
    assert not (img[:, 0] != cv.BACKGROUND).any(axis=1).all()


def test_a_view_the_description_lacks_is_an_error_not_a_dark_tile(cv, urdf):
    with pytest.raises(ValueError, match='sim_nowhere'):
        cv.views_from_urdf(urdf, ['nowhere'])


def test_the_registry_lidar_side_is_the_slice_alone(views):
    """D-078: the user had these views taken off the cameras window."""
    cameras = yaml.safe_load(REGISTRY.read_text(encoding='utf-8'))['cameras']
    lidar = {c['id'] for c in cameras if c.get('group') == 'lidar'}
    assert lidar == {'lidar'}
    assert not set(views) & {c['id'] for c in cameras}


def commented_out_entries(text):
    """
    Return the camera entries in `text` that are commented out.

    An entry is a `  # - id:` line and the `  #   key: value` lines under
    it, read back as YAML with the comment marks taken off.
    """
    entries, current = [], None
    for line in text.splitlines():
        if line.startswith('  # - id: '):
            current = [line[4:]]
            entries.append(current)
        elif current is not None and line.startswith('  #   '):
            current.append(line[4:])
        else:
            current = None
    return [yaml.safe_load('\n'.join(lines))[0] for lines in entries]


def test_the_views_wait_in_the_registry_commented_out(views):
    """
    Kept for later (D-078): uncommenting them is all the registry needs.

    Each view this draws is in cameras.yaml as an entry commented out,
    whole, so the LIDAR side gets them back as it had them (D-054).
    """
    kept = commented_out_entries(REGISTRY.read_text(encoding='utf-8'))
    assert {c['id'] for c in kept} == set(views)
    for c in kept:
        assert c['source'] == 'render' and c['group'] == 'lidar', c
        assert c['label'] and c['description'], c


def test_the_views_are_not_started_unless_asked():
    """D-078: lidar_views starts cloud_views only with cloud_views:=true."""
    import xml.etree.ElementTree as ET
    root = ET.parse(PKG / 'launch' / 'lidar_views.launch.xml').getroot()
    (arg,) = [a for a in root.iter('arg') if a.get('name') == 'cloud_views']
    assert arg.get('default') == 'false'
    (node,) = [n for n in root.iter('node') if n.get('exec') == 'cloud_views']
    assert node.get('if') == '$(var cloud_views)'


def test_points_round_trip_through_a_pointcloud2(cv):
    sys.path.insert(0, str(PKG))
    cb = importlib.import_module('arm_lidar.cloud_builder')
    pts = np.array([[0.1, 0.2, 0.3], [-0.4, 0.5, 0.06]], np.float32)
    msg = cb.xyz_cloud(pts, 'base_link', _stamp())
    assert cv.cloud_points(msg) == pytest.approx(pts.astype(float))
    msg = cb.xyz_cloud(np.zeros((0, 3)), 'base_link', _stamp())
    assert cv.cloud_points(msg).shape == (0, 3)


def _stamp():
    from builtin_interfaces.msg import Time
    return Time()
