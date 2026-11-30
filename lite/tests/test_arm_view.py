"""
Lite's drawn ARM VIEW and its twin, in RViz's and Gazebo's places in the station's GUI.
"""

import types

import numpy as np
import pytest
from PyQt5.QtWidgets import QApplication
from rclpy.qos import DurabilityPolicy
from visualization_msgs.msg import Marker

from station_lite import arm_view, stack
from station_lite import twin as lite_twin
from station_lite.paths import get_package_share_directory

RVIZ = get_package_share_directory('arm_description') + '/rviz/station_arm.rviz'


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def test_lites_twin_answers_every_call_simtwin_does():
    from arm_station.cameras.twin import SimTwin
    theirs = {name for name in dir(SimTwin) if not name.startswith('_')}
    ours = {name for name in dir(lite_twin.LiteTwin) if not name.startswith('_')}
    assert theirs <= ours, theirs - ours
    cameras = types.SimpleNamespace(running=False)
    twin = lite_twin.LiteTwin(cameras)
    assert (twin.tool, twin.last_error, twin.running, twin.stopping) == (None, '', False, False)
    assert twin.start() is True and cameras.running and twin.running
    twin.stop()
    assert not cameras.running


def test_the_app_hands_the_station_lites_view_and_twin(monkeypatch):
    from arm_station import station_app
    from arm_station.ui import views
    from station_lite import app
    monkeypatch.setattr(views, 'EmbeddedRvizView', views.EmbeddedRvizView)
    monkeypatch.setattr(station_app, 'SimTwin', station_app.SimTwin)
    monkeypatch.setattr(station_app, 'twin_available', station_app.twin_available)
    fake = types.SimpleNamespace(view_source=object(),
                                 sim_cameras=types.SimpleNamespace(running=False))
    app.stand_in_for_gazebo_and_rviz(station_app, fake)
    assert station_app.twin_available() is True
    assert isinstance(station_app.SimTwin(), lite_twin.LiteTwin)
    assert views.EmbeddedRvizView.__name__ == '<lambda>'


def test_the_view_is_the_stations_rviz_file():
    config = arm_view.ViewConfig(RVIZ)
    assert config.focal == (0.03, 0.0, 0.18)
    assert (config.distance, round(config.yaw, 3), round(config.pitch, 3)) == (0.95, 0.785, 0.785)
    assert config.background == (0.0, 0.0, 0.0)
    topics = dict(config.topics)
    assert topics['/enclosure_markers'].durability == DurabilityPolicy.TRANSIENT_LOCAL
    assert topics['/station/objects/markers'].durability == DurabilityPolicy.VOLATILE
    assert '/arm_teleop/control_frame' in topics


def test_a_frame_on_tf_is_found_through_the_arms_links():
    links = {'base_link': np.eye(4), 'tcp': arm_view._pose_matrix((0.1, 0.0, 0.2), (0, 0, 0, 1))}
    step = arm_view._pose_matrix((0.0, 0.05, 0.0), (0, 0, 0, 1))
    frames = arm_view.Frames(links, {'control_frame': ('tcp', step)})
    assert np.allclose(frames.pose('control_frame')[:3, 3], (0.1, 0.05, 0.2))
    assert frames.pose('nowhere') is None


def test_an_arrow_by_points_points_from_the_first_to_the_second():
    marker = Marker()
    marker.header.frame_id = 'base_link'
    marker.type = Marker.ARROW
    marker.points = [type(marker.pose.position)(x=0.0, y=0.0, z=0.0),
                     type(marker.pose.position)(x=0.0, y=0.2, z=0.0)]
    marker.scale.x, marker.scale.y = 0.01, 0.02
    marker.color.a = 1.0
    items, _points, _texts = arm_view.marker_drawing(
        marker, arm_view.Frames({'base_link': np.eye(4)}, {}), set())
    world = items[0].mesh.vertices @ items[0].pose[:3, :3].T + items[0].pose[:3, 3]
    assert np.isclose(world[:, 1].max(), 0.2) and abs(world[:, 0]).max() < 0.011


def test_the_drawn_view_draws_the_arm(qapp, ros):
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    source = arm_view.ViewSource(arm_view.ViewConfig(RVIZ))
    source._on_description(String(data=stack.description('adaptive_gripper')))
    source._on_states(JointState(name=['joint1'], position=[0.0]))
    view = arm_view.DrawnArmView(source)
    view.resize(320, 240)
    image = view.grab().toImage()
    lit = sum(1 for y in range(0, 240, 4) for x in range(0, 320, 4)
              if image.pixelColor(x, y).lightness() > 60)
    assert lit > 100, lit
    assert view.last_picture.drawn > 500


# --- the mission's scene, drawn here since Lite has no camera views (2026-11-28) ---

TOOL = 'adaptive_gripper'


def scene_player(scene):
    from station_lite.scene_player import ScenePlayer
    made = ScenePlayer(stack.twin_description(TOOL), stack.park_tool(TOOL), stack.scene_dir())
    made._now = lambda: 100.0
    made.wanted = scene
    made.tick()
    assert made.world is not None and made.world.scene.name == scene
    return made


def arm_source():
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    source = arm_view.ViewSource(arm_view.ViewConfig(RVIZ))
    source._on_description(String(data=stack.description(TOOL)))
    source._on_states(JointState(name=['joint1'], position=[0.0]))
    return source


def block_colours(image):
    out = set()
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            c = image.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            if r > 120 and g < 80 and b < 80:
                out.add('red')
            if g > 120 and r < 80 and b < 100:
                out.add('green')
            if b > 140 and r < 80 and g < 120:
                out.add('blue')
    return out


def test_the_drawn_view_draws_the_missions_blocks(qapp, ros):
    source = arm_source()
    with_scene = arm_view.DrawnArmView(source, scene_player('block_stacking'))
    without = arm_view.DrawnArmView(source)
    for view in (with_scene, without):
        view.resize(480, 360)
    assert block_colours(with_scene.grab().toImage()) >= {'red', 'green', 'blue'}
    assert not block_colours(without.grab().toImage())


def object_marker(ns, n):
    from visualization_msgs.msg import MarkerArray
    marker = Marker()
    marker.header.frame_id = 'base_link'
    marker.ns, marker.id, marker.action = ns, n, Marker.ADD
    marker.type = Marker.CUBE if ns == 'objects' else Marker.TEXT_VIEW_FACING
    marker.scale.x = marker.scale.y = marker.scale.z = 0.03
    marker.color.a = 1.0
    marker.text = 'red block'
    return MarkerArray(markers=[marker])


def test_a_things_plain_box_gives_way_to_the_thing_but_its_name_stays(qapp, ros):
    source = arm_source()
    source._on_markers('/station/objects/markers', object_marker('objects', 0))
    source._on_markers('/station/objects/markers', object_marker('object_labels', 0))
    plain = arm_view.DrawnArmView(source)
    items, _points, texts = plain.scene()
    arm_only = len(arm_view.DrawnArmView(arm_source()).scene()[0])
    assert len(items) == arm_only + 1 and [t[1] for t in texts] == ['red block']
    drawn = arm_view.DrawnArmView(source, scene_player('block_stacking'))
    items, _points, texts = drawn.scene()
    assert len(items) == arm_only + len(drawn._scene_items) and drawn._scene_items
    assert [t[1] for t in texts] == ['red block']


def starfield():
    from visualization_msgs.msg import MarkerArray
    from geometry_msgs.msg import Point
    marker = Marker()
    marker.header.frame_id = 'base_link'
    marker.ns, marker.id, marker.action, marker.type = 'starfield', 0, Marker.ADD, Marker.POINTS
    marker.points = [Point(x=4.0, y=0.0, z=0.0)]
    marker.scale.x = marker.scale.y = 0.02
    marker.color.a = 1.0
    return MarkerArray(markers=[marker])


def test_a_scene_with_a_sky_takes_the_starfields_place(qapp, ros):
    """The user, 2026-11-28: Moon Base Builder "still shows in space"."""
    source = arm_source()
    source._on_markers(arm_view.STARFIELD, starfield())
    moon = arm_view.DrawnArmView(source, scene_player('moon_base'))
    _items, points, _texts = moon.scene()
    assert points == []
    tower = arm_view.DrawnArmView(source, scene_player('block_stacking'))   # no sky of its own
    _items, points, _texts = tower.scene()
    assert len(points) == 1


def ground_share(view, rgba):
    image = view.grab().toImage()
    want = np.array(rgba[:3]) * 255.0
    seen = total = 0
    for y in range(0, image.height(), 3):
        for x in range(0, image.width(), 3):
            c = image.pixelColor(x, y)
            total += 1
            # Shaded by the view's one light: the colour's own hue, darker.
            got = np.array([c.red(), c.green(), c.blue()], float)
            if got.sum() > 30 and np.allclose(got / got.sum(), want / want.sum(), atol=0.03):
                seen += 1
    return seen / total


def test_a_planets_ground_and_sky_are_seen_from_the_arm_views_own_view(qapp, ros):
    """Before clipping (view3d._clip_near), neither was drawn at all from this view."""
    import sim_scenes
    world = scene_player('mars_sample').world
    look = {d.name: d.parts[0].rgba for d in world.scene.decor if d.name in ('ground', 'sky')}
    view = arm_view.DrawnArmView(arm_source(), scene_player('mars_sample'))
    view.resize(480, 360)
    assert ground_share(view, look[sim_scenes.GROUND_NAME]) > 0.3
    view.pitch = 0.05                       # turned to look out level: the sky above the ground
    assert ground_share(view, look[sim_scenes.SKY_NAME]) > 0.2


def test_the_arm_shows_no_holes_from_any_side(qapp):
    """A face wound the wrong way by the meshes' reduction must not leave a hole (robot_view).

    Each picture of the arm as Lite draws it is held against the same arm
    with every face drawn from both sides: wherever that one shows the arm,
    this one must not show the background.
    """
    import math
    from PyQt5.QtGui import QImage, QPainter
    from station_lite import robot_view, view3d
    background = (0.19, 0.19, 0.19)

    def empty(items, camera):
        image = QImage(320, 240, QImage.Format_RGB888)
        painter = QPainter(image)
        view3d.draw(painter, items, camera, 320, 240, background=background)
        painter.end()
        raw = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8)
        pixels = raw.reshape(240, image.bytesPerLine())[:, :960].reshape(240, 320, 3)
        return (np.abs(pixels.astype(int) - round(background[0] * 255)) <= 1).all(axis=2)

    model = robot_view.RobotModel(stack.description(TOOL))
    holes = 0
    for q in ({}, {'joint2': -0.8, 'joint3': 1.2, 'joint4': 0.6}):
        items = model.items(q)
        both = [view3d.Item(i.mesh, i.pose, i.rgba, i.layer, i.glow, True) for i in items]
        for yaw in np.linspace(0.0, 2.0 * math.pi, 6, endpoint=False):
            for pitch in (0.7, -0.3):
                camera = view3d.Camera.orbit((0.0, 0.0, 0.2), 0.8, yaw, pitch, hfov=1.0)
                holes += int((empty(items, camera) & ~empty(both, camera)).sum())
    assert holes == 0, holes


def test_a_scenes_still_parts_are_made_once_and_drawn_the_same(qapp, ros):
    from PyQt5.QtGui import QImage, QPainter
    from station_lite import scene_view, view3d
    world = scene_player('moon_base').world
    made = scene_view.SceneItems()
    first = made.items(world)
    assert made.items(world)[:len(made._still)] == made._still          # not made again
    whole = scene_view.world_items(world, ())
    assert len(first) < len(whole) / 3, (len(first), len(whole))
    camera = view3d.Camera.orbit((0.03, 0.0, 0.18), 0.95, 0.785, 0.5, hfov=1.0)

    def pixels(items):
        image = QImage(320, 240, QImage.Format_RGB888)
        painter = QPainter(image)
        view3d.draw(painter, items, camera, 320, 240)
        painter.end()
        raw = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8)
        return raw.reshape(240, image.bytesPerLine())[:, :960]
    same = (pixels(first) == pixels(whole)).mean()
    assert same > 0.995, same              # triangles of equal depth may swap: a few pixels


def test_a_slow_picture_puts_off_the_next(qapp, ros, monkeypatch):
    import time
    real = arm_view.view3d.draw

    def slow(*args, **kwargs):
        time.sleep(0.05)
        return real(*args, **kwargs)
    monkeypatch.setattr(arm_view.view3d, 'draw', slow)
    source = arm_source()
    view = arm_view.DrawnArmView(source)
    view.resize(200, 150)
    view.show()
    view.grab()
    assert view.draw_s >= 0.05
    asked = []
    monkeypatch.setattr(view, 'update', lambda: asked.append(1))
    source._changed()
    view._maybe_redraw()
    assert asked == [] and view._next_s - time.monotonic() > 0.05
    view._next_s = 0.0
    view._maybe_redraw()
    assert asked == [1]


def test_block_codes_changes_to_the_scene_are_drawn(qapp, ros):
    """The still parts are made once a scene, and again after each change (scene_player.edit)."""
    player = scene_player('block_stacking')
    view = arm_view.DrawnArmView(arm_source(), player)
    view.scene()
    still = len(view._scene_made._still)
    # The grid is still scenery: only made again, it shows.
    ok, _said, _name = player.edit('grid', on=True)
    assert ok
    view.scene()
    assert len(view._scene_made._still) > still


def test_the_scenes_light_lights_the_arm_view(qapp, ros):
    from station_lite import scene_view
    player = scene_player('block_stacking')
    day = scene_view.arm_view_light(player.world)
    player.edit('light', name='night')
    night = scene_view.arm_view_light(player.world)
    assert all(n < d for n, d in zip(night[0] + night[1], day[0] + day[1]))
    assert scene_view.arm_view_light(None) is None       # no scene: RViz's own light
