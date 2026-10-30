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
    return twin.build_urdf('flexible_gripper', 'arducam_wrist')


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
