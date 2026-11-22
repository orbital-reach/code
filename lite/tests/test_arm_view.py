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
