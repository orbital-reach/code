"""
The floor drawn while the walls are off (user request, 2026-10-13).

The station's arm view has stars and no grid, so with the walls ghosted the
arm looked as if it floated. A translucent floor comes with the ghosted walls
and goes again when they are solid.
"""
from pathlib import Path

from arm_teleop.enclosure_markers import (EnclosureMarkers, floor_box,
                                          FLOOR_ID, wall_boxes)
import pytest
import rclpy
from std_msgs.msg import Bool
from visualization_msgs.msg import Marker
import yaml

ENCLOSURE_YAML = (Path(__file__).resolve().parents[2] / 'arm_description'
                  / 'config' / 'enclosure.yaml')


@pytest.fixture(scope='module')
def enclosure():
    return yaml.safe_load(ENCLOSURE_YAML.read_text())['enclosure']['ros__parameters']


def test_the_floor_is_under_the_interior_and_covers_the_walls(enclosure):
    lo, hi = enclosure['interior_min'], enclosure['interior_max']
    t = enclosure['wall_thickness']
    (sx, sy, sz), (cx, cy, cz) = floor_box(lo, hi, t)
    assert cz + sz / 2 < lo[2], 'its top face must sit below the interior floor'
    assert cz + sz / 2 == pytest.approx(lo[2], abs=0.002)
    # The same outer footprint as the side walls.
    walls = {name: (size, center) for name, size, center in wall_boxes(lo, hi, t, False)}
    assert sx == pytest.approx(walls['wall_yp'][0][0])
    assert sy == pytest.approx(walls['wall_xp'][0][1])
    assert (cx, cy) == pytest.approx(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2))


def test_the_floor_is_not_a_wall(enclosure):
    """Gazebo's walls are generated from wall_boxes; the floor stays out."""
    names = [name for name, _, _ in wall_boxes(
        enclosure['interior_min'], enclosure['interior_max'],
        enclosure['wall_thickness'], True)]
    assert 'floor' not in names


@pytest.fixture
def node():
    rclpy.init()
    made = EnclosureMarkers()
    sent = []
    made.pub.publish = sent.append
    yield made, sent
    made.destroy_node()
    rclpy.shutdown()


def _floor(msg):
    (floor,) = [m for m in msg.markers if m.id == FLOOR_ID]
    return floor


def test_walls_off_brings_a_translucent_floor(node):
    made, sent = node
    made._on_enclosure(Bool(data=False))
    floor = _floor(sent[-1])
    assert floor.action == Marker.ADD and floor.type == Marker.CUBE
    assert floor.ns == 'enclosure'
    assert 0.0 < floor.color.a < 1.0


def test_walls_on_takes_it_away(node):
    made, sent = node
    made._on_enclosure(Bool(data=False))
    made._on_enclosure(Bool(data=True))
    assert _floor(sent[-1]).action == Marker.DELETE


def test_the_walls_are_still_all_there_both_ways(node):
    made, _ = node
    walls_on = [m.id for m in made.msg.markers if m.id != FLOOR_ID]
    walls_off = [m.id for m in made.msg_off.markers if m.id != FLOOR_ID]
    assert walls_on == walls_off == list(range(5))
