"""The ARM VIEW's drawing of /objects (D-053, ros/object_markers.py)."""

import math
from pathlib import Path

from arm_interfaces.msg import SceneObject, SceneObjects
import pytest
import yaml
from visualization_msgs.msg import Marker

from arm_station.ros import object_markers as om

RVIZ = Path(__file__).resolve().parents[2] / 'arm_description' / 'rviz' / 'station_arm.rviz'


def an_object(name='red_block', kind='object', shape='box', **kw):
    o = SceneObject(name=name, kind=kind, shape=shape, tag_id=-1, source='sim')
    o.pose.position.x, o.pose.position.y, o.pose.position.z = 0.15, 0.05, 0.035
    o.pose.orientation.w = 1.0
    o.size.x = o.size.y = o.size.z = 0.03
    for key, value in kw.items():
        setattr(o, key, value)
    return o


def objects(*items):
    msg = SceneObjects()
    msg.header.frame_id = 'base_link'
    msg.objects = list(items)
    return msg


def test_each_message_replaces_the_last_drawing():
    out = om.object_markers(objects(an_object(), an_object('pad', 'place')))
    assert out.markers[0].action == Marker.DELETEALL
    bodies = [m for m in out.markers if m.ns == 'objects']
    labels = [m for m in out.markers if m.ns == 'object_labels']
    assert len(bodies) == len(labels) == 2
    assert all(m.header.frame_id == 'base_link' for m in bodies + labels)


def test_a_box_is_its_size_where_it_is_with_its_name_above():
    out = om.object_markers(objects(an_object()))
    body, label = out.markers[1], out.markers[2]
    assert body.type == Marker.CUBE
    assert (body.scale.x, body.scale.y, body.scale.z) == pytest.approx((0.03, 0.03, 0.03))
    assert (body.pose.position.x, body.pose.position.z) == pytest.approx((0.15, 0.035))
    assert label.type == Marker.TEXT_VIEW_FACING and label.text == 'red block'
    assert label.pose.position.z == pytest.approx(0.035 + 0.015 + om.LABEL_GAP)


def test_a_cylinder_and_the_colours():
    can = an_object('can', shape='cylinder')
    held = an_object('held_one', held=True)
    measured = an_object('tag_12', error_m=0.004)
    place = an_object('pad', kind='place')
    markers = om.object_markers(objects(can, held, measured, place)).markers
    bodies = [m for m in markers if m.ns == 'objects']
    labels = [m.text for m in markers if m.ns == 'object_labels']
    assert bodies[0].type == Marker.CYLINDER
    assert bodies[1].color == om.HELD_COLOUR
    assert bodies[2].color.a == pytest.approx(om.MEASURED_ALPHA)
    assert bodies[3].color.a == pytest.approx(om.PLACE_COLOUR.a)
    assert labels == ['can', 'held one', 'tag 12', 'pad']


def test_a_mesh_is_drawn_centred_on_the_object():
    """An STL whose own box centre is at (15, 15, 15) mm, turned 90 deg about z."""
    o = an_object('tag_12', shape='mesh', mesh='file:///tmp/cube.stl', mesh_scale=0.001)
    o.mesh_centre.x = o.mesh_centre.y = o.mesh_centre.z = 15.0
    o.pose.orientation.z, o.pose.orientation.w = math.sin(math.pi / 4), math.cos(math.pi / 4)
    body = om.object_markers(objects(o)).markers[1]
    assert body.type == Marker.MESH_RESOURCE and body.mesh_resource == 'file:///tmp/cube.stl'
    assert (body.scale.x, body.scale.y, body.scale.z) == (0.001, 0.001, 0.001)
    # (-15, -15, -15) mm turned 90 deg about z is (15, -15, -15) mm.
    p = body.pose.position
    assert (p.x, p.y, p.z) == pytest.approx((0.15 + 0.015, 0.05 - 0.015, 0.035 - 0.015))


def test_a_quiet_topic_clears_the_drawing_once():
    watch = om.ObjectsWatch(quiet_s=2.0)
    assert not watch.due_clear(100.0)               # never heard: nothing to clear
    watch.saw(100.0)
    assert not watch.due_clear(101.5)
    assert watch.due_clear(102.0)
    assert not watch.due_clear(103.0)               # once
    assert om.cleared().markers[0].action == Marker.DELETEALL


def test_the_arm_view_draws_the_topic():
    displays = yaml.safe_load(RVIZ.read_text())['Visualization Manager']['Displays']
    (objects_display,) = [d for d in displays if d.get('Name') == 'Objects']
    assert objects_display['Topic']['Value'] == om.OBJECTS_MARKERS_TOPIC
    assert objects_display['Enabled'] is True


def test_every_text_marker_gives_its_space_width():
    """
    Without scale.x, RViz draws each space as wide as a letter A 1 m tall.

    On the station, "tag 501" showed as "tag" alone, far from its box, with
    "501" off the view: the user's "random words floating around"
    (2026-11-11).
    """
    from types import SimpleNamespace
    scene = objects(an_object(), an_object('pad', 'place'))
    plan = [SimpleNamespace(object='red_block', action='pick_up'),
            SimpleNamespace(object='pad', action='put_down')]
    markers = om.object_markers(scene).markers + om.waypoint_markers(scene, plan)
    texts = [m for m in markers if m.type == Marker.TEXT_VIEW_FACING]
    assert len(texts) == 4, len(texts)
    for m in texts:
        assert m.scale.x == pytest.approx(om.LABEL_SPACE)
    assert 0.0 < om.LABEL_SPACE < om.LABEL_HEIGHT
