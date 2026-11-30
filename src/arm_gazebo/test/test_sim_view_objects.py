"""Where each thing is in each of the twin's views (D-053, scripts/sim_view_objects.py).

The geometry on its own, then the twin's own description: its six views, and
Block Tower Training's things in the overhead one. That the outlines land on
the things in Gazebo's own pictures was checked by eye on 2026-10-29
(docs/assisted-mode.md s8); these hold the arithmetic that made them.
"""

import importlib.util
import math
import pathlib
import sys

from arm_interfaces import msg as msgs
from geometry_msgs.msg import Point, Vector3
import numpy as np
import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = PKG / 'scripts'
sys.path.insert(0, str(SCRIPTS))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


views = _load('sim_view_objects')
twin = _load('twin_description')
scenes = _load('sim_scenes')


@pytest.fixture(scope='module')
def twin_urdf():
    return twin.build_urdf('flexible_gripper', 'none', wrist_camera='arducam_flange')


def straight_ahead_camera(width=320, height=240, hfov=1.0):
    return views.SimCamera('sim_test', 'sim_test_optical_frame', width, height, hfov, 0.02)


def test_the_lens_is_gazebos_pinhole():
    cam = straight_ahead_camera(320, 240, 1.0856)
    assert cam.fx == pytest.approx(160 / math.tan(1.0856 / 2))
    assert (cam.cx, cam.cy) == (160.0, 120.0) and cam.fy == cam.fx


def test_a_point_on_the_axis_lands_in_the_middle_and_one_behind_is_left_out():
    cam = straight_ahead_camera()
    pose = np.eye(4)                            # optical frame = base_link
    pixels, distance = views.project(cam, pose, np.array([[0.0, 0.0, 0.5], [0.0, 0.0, -0.5]]))
    assert pixels == [(pytest.approx(160.0), pytest.approx(120.0))]
    assert distance == pytest.approx(0.0, abs=1e-9)  # the two points' centre is the lens


def test_the_outline_is_the_hull_of_the_box_corners():
    pts = views.box_points((0.0, 0.0, 0.0), (0.2, 0.1, 0.05), 0.0, 'box')
    assert len(pts) == 8
    assert pts[:, 0].min() == pytest.approx(-0.1) and pts[:, 1].max() == pytest.approx(0.05)
    square = views.hull([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1)])
    assert sorted(square) == [(0, 0), (0, 2), (2, 0), (2, 2)]
    can = views.box_points((0.0, 0.0, 0.0), (0.04, 0.04, 0.08), 0.0, 'cylinder')
    assert len(can) == 2 * views.CYLINDER_SIDES
    assert np.hypot(can[:, 0], can[:, 1]) == pytest.approx(np.full(len(can), 0.02))


def test_the_twins_description_has_its_six_views(twin_urdf):
    cams = {c.id: c for c in views.cameras_from_urdf(twin_urdf)}
    assert set(cams) == {'sim_front_left', 'sim_front_right', 'sim_back_left',
                         'sim_back_right', 'sim_overhead', 'sim_wrist'}
    kin = scenes.Kinematics(twin_urdf)
    assert all(kin.has_link(c.frame) for c in cams.values())
    assert cams['sim_front_left'].fx == pytest.approx(160 / math.tan(1.5 / 2))


def scene_state():
    s = msgs.SceneState()
    s.names = ['red_block', 'pad']
    s.kinds = ['block', 'platform']
    s.shapes = ['box', 'cylinder']
    s.centres = [Point(x=0.19, y=0.06, z=0.05), Point(x=0.17, y=-0.11, z=0.018)]
    s.yaws = [0.0, 0.0]
    s.sizes = [Vector3(x=0.03, y=0.03, z=0.03), Vector3(x=0.07, y=0.07, z=0.035)]
    s.visible = [True, True]
    return s


def test_the_overhead_view_shows_both_things_inside_its_picture(twin_urdf):
    cams = {c.id: c for c in views.cameras_from_urdf(twin_urdf)}
    cam = cams['sim_overhead']
    pose = scenes.Kinematics(twin_urdf).link_pose(cam.frame, {})
    seen = {name: (kind, outline, d) for name, kind, outline, d
            in views.things_in_view(cam, pose, scene_state())}
    assert set(seen) == {'red_block', 'pad'}
    assert seen['red_block'][0] == 'object' and seen['pad'][0] == 'place'
    for _, outline, d in seen.values():
        assert all(0 <= u <= cam.width and 0 <= v <= cam.height for u, v in outline)
    # The live run had the red block 0.538 m from this lens.
    assert seen['red_block'][2] == pytest.approx(0.538, abs=0.002)


def test_a_thing_out_of_the_picture_is_left_out(twin_urdf):
    cams = {c.id: c for c in views.cameras_from_urdf(twin_urdf)}
    cam = cams['sim_front_left']
    pose = scenes.Kinematics(twin_urdf).link_pose(cam.frame, {})
    s = scene_state()
    s.centres[0] = Point(x=0.6, y=0.6, z=0.6)            # behind and above the camera
    assert [n for n, *_ in views.things_in_view(cam, pose, s)] == ['pad']


def test_a_hidden_thing_is_not_outlined(twin_urdf):
    cams = {c.id: c for c in views.cameras_from_urdf(twin_urdf)}
    cam = cams['sim_overhead']
    s = scene_state()
    s.visible = [False, True]
    pose = scenes.Kinematics(twin_urdf).link_pose(cam.frame, {})
    assert [n for n, *_ in views.things_in_view(cam, pose, s)] == ['pad']


def test_it_starts_with_the_twin():
    launch = (PKG / 'launch' / 'twin.launch.xml').read_text()
    assert 'exec="sim_view_objects.py"' in launch
    assert 'scripts/sim_view_objects.py' in (PKG / 'CMakeLists.txt').read_text()



# --- tagged things, as a tag the view reads (D-062) ----------------------------

def tagged_state(tag=7, centre=(0.0, 0.0, 0.5), size=0.06, yaw=0.0):
    s = msgs.SceneState()
    s.names, s.kinds, s.shapes = ['beacon'], ['platform'], ['box']
    s.centres = [Point(x=centre[0], y=centre[1], z=centre[2])]
    s.yaws = [yaw]
    s.sizes = [Vector3(x=size, y=size, z=size)]
    s.visible = [True]
    s.tags = [tag]
    return s


def test_a_tagged_thing_in_front_is_read_with_its_box_and_centre():
    cam = straight_ahead_camera()                 # optical frame = base_link
    found = views.tags_in_view(cam, np.eye(4), tagged_state())
    assert len(found) == 1
    tag, corners, side, centre = found[0]
    assert tag == 7 and centre == pytest.approx((0.0, 0.0, 0.5))
    (l, t), (r, t2), (r2, b), (l2, b2) = corners       # printed order: TL TR BR BL
    assert (t, r, b, l) == (t2, r2, b2, l2) and l < 160 < r and t < 120 < b
    # Its near face, 0.47 m off, is 0.06 m across.
    assert side == pytest.approx(cam.fx * 0.06 / 0.47, rel=0.01)


def test_an_untagged_thing_is_no_tag_and_neither_is_one_from_an_older_twin():
    cam = straight_ahead_camera()
    assert views.tags_in_view(cam, np.eye(4), tagged_state(tag=-1)) == []
    s = tagged_state()
    s.tags = []
    assert views.tags_in_view(cam, np.eye(4), s) == []


def test_a_tag_is_read_only_whole_and_big_enough():
    cam = straight_ahead_camera()                 # 320 px wide: 8 px is the least
    assert views.MIN_TAG_SHARE * cam.width == pytest.approx(8.0)
    # Half out of the picture's left edge.
    half_out = tagged_state(centre=(-(160 / cam.fx) * 0.5, 0.0, 0.5))
    assert views.tags_in_view(cam, np.eye(4), half_out) == []
    # Behind the lens.
    assert views.tags_in_view(cam, np.eye(4), tagged_state(centre=(0.0, 0.0, -0.5))) == []
    # Far enough off to be under 8 px: fx * 0.06 / d < 8 at d > 2.1 m.
    assert views.tags_in_view(cam, np.eye(4), tagged_state(centre=(0.0, 0.0, 2.5))) == []
    assert views.tags_in_view(cam, np.eye(4), tagged_state(centre=(0.0, 0.0, 1.6)))


def test_the_overhead_view_reads_a_tagged_block_on_the_table(twin_urdf):
    cams = {c.id: c for c in views.cameras_from_urdf(twin_urdf)}
    cam = cams['sim_overhead']
    pose = scenes.Kinematics(twin_urdf).link_pose(cam.frame, {})
    s = scene_state()
    s.tags = [12, -1]
    found = views.tags_in_view(cam, pose, s)
    assert [f[0] for f in found] == [12]
    # Its distance, as the tile shows it, is the outline's: 0.538 m.
    assert np.linalg.norm(found[0][3]) == pytest.approx(0.538, abs=0.003)


def test_the_view_publishes_its_tags_beside_its_outlines():
    source = (SCRIPTS / 'sim_view_objects.py').read_text()
    assert "f'/cameras/{c.id}/tags'" in source
    assert 'tags_in_view(c, pose, self._state)' in source
