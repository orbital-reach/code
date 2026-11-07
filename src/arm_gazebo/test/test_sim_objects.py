"""The twin's SceneState as assisted mode's /objects (D-053, scripts/sim_objects.py).

Real arm_interfaces messages, no ROS graph: objects_from_state is a plain
function. One live check, a private twin with a scene, is in
docs/assisted-mode.md.
"""

import importlib.util
import math
import pathlib

from arm_interfaces import msg as msgs
from geometry_msgs.msg import Point, Vector3
import pytest
from std_msgs.msg import ColorRGBA

PKG = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def sim_objects():
    spec = importlib.util.spec_from_file_location('sim_objects', PKG / 'scripts' / 'sim_objects.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def a_state(held=''):
    s = msgs.SceneState()
    s.header.stamp.sec = 1234
    s.names = ['pad', 'red_block', 'can']
    s.kinds = ['platform', 'block', 'block']
    s.shapes = ['box', 'box', 'cylinder']
    s.centres = [Point(x=0.2, y=0.0, z=0.01), Point(x=0.15, y=0.05, z=0.035),
                 Point(x=0.1, y=-0.1, z=0.04)]
    s.yaws = [0.0, math.pi / 2, 0.3]
    s.sizes = [Vector3(x=0.1, y=0.1, z=0.02), Vector3(x=0.03, y=0.03, z=0.03),
               Vector3(x=0.04, y=0.04, z=0.08)]
    s.colors = [ColorRGBA(r=0.5, a=1.0), ColorRGBA(r=1.0, a=1.0), ColorRGBA(b=1.0, a=1.0)]
    s.visible = [True, True, True]
    s.held = held
    return s


def test_every_thing_becomes_an_object_in_base_link_by_name(sim_objects):
    out = sim_objects.objects_from_state(a_state(), msgs)
    assert out.header.frame_id == 'base_link' and out.header.stamp.sec == 1234
    assert [o.name for o in out.objects] == ['can', 'pad', 'red_block']
    by = {o.name: o for o in out.objects}
    assert by['pad'].kind == 'place' and by['red_block'].kind == 'object'
    assert by['can'].shape == 'cylinder' and by['can'].size.z == pytest.approx(0.08)
    assert all(o.source == 'sim' and o.tag_id == -1 and o.error_m == 0.0 for o in out.objects)
    assert all(o.seen.sec == 1234 for o in out.objects)


def test_the_pose_is_the_centre_turned_by_its_yaw(sim_objects):
    block = {o.name: o for o in sim_objects.objects_from_state(a_state(), msgs).objects}['red_block']
    p, q = block.pose.position, block.pose.orientation
    assert (p.x, p.y, p.z) == pytest.approx((0.15, 0.05, 0.035))
    assert 2 * math.atan2(q.z, q.w) == pytest.approx(math.pi / 2)
    assert q.x == q.y == 0.0


def test_only_the_held_block_is_held(sim_objects):
    by = {o.name: o for o in sim_objects.objects_from_state(a_state('red_block'), msgs).objects}
    assert by['red_block'].held and not by['can'].held and not by['pad'].held
    assert not any(o.held for o in sim_objects.objects_from_state(a_state(''), msgs).objects)


def test_an_empty_scene_is_an_empty_list(sim_objects):
    s = msgs.SceneState()
    assert sim_objects.objects_from_state(s, msgs).objects == []


def test_it_listens_where_twin_scene_speaks():
    text = (PKG / 'scripts' / 'twin_scene.py').read_text()
    assert "STATE_TOPIC = '/station/sim_scene/state'" in text
    launch = (PKG / 'launch' / 'twin.launch.xml').read_text()
    assert 'exec="sim_objects.py"' in launch


def test_it_is_quiet_while_the_real_arm_is_flown(sim_objects):
    assert sim_objects.publishes('') and sim_objects.publishes('OFF')
    assert sim_objects.publishes('ON_SCREEN') and sim_objects.publishes('CONNECTING')
    assert not sim_objects.publishes('ON') and not sim_objects.publishes('ON_PARKED')


def test_its_real_arm_states_are_arm_powers_own(sim_objects):
    import sys
    station = PKG.parents[0] / 'arm_station'
    if str(station) not in sys.path:
        sys.path.insert(0, str(station))
    from arm_station.power import arm_sequence
    assert str(station) in arm_sequence.__file__, arm_sequence.__file__
    assert sim_objects.REAL_ARM_STATES == (arm_sequence.ON, arm_sequence.ON_PARKED)



def test_a_things_tag_reaches_its_object_and_an_older_twin_gives_none(sim_objects):
    """D-062: the sound node and the tag's card find a sim thing by its tag."""
    s = a_state()
    s.tags = [-1, 7, -1]
    by = {o.name: o for o in sim_objects.objects_from_state(s, msgs).objects}
    assert (by['red_block'].tag_id, by['pad'].tag_id, by['can'].tag_id) == (7, -1, -1)
    s.tags = []                         # a twin_scene built before the field
    assert {o.tag_id for o in sim_objects.objects_from_state(s, msgs).objects} == {-1}
