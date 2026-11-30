"""Mission scenes in the twin (D-038): the rules, the scene files, the arm.

Three kinds of check, none of which starts Gazebo or ROS:

- the rules in sim_scenes.SceneWorld - picking up, carrying, letting go,
  stacking, tipping off an edge, a block on the floor going back;
- the numbers they rest on: the twin's own forward kinematics against
  KDL's, and each gripper's jaw width against the URDF it is drawn from;
- every scene file: it builds, every block starts where the arm can take
  it, and everything its goal asks for can be reached with the gripper
  pointing down - by IK, on the myCobot with the gripper the station runs.
"""
import contextlib
import importlib.util
import io
import math
import pathlib
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import yaml

PKG = pathlib.Path(__file__).resolve().parents[1]
SRC = PKG.parent
SCRIPTS = PKG / 'scripts'
SCENES = PKG / 'config' / 'sim_scenes'
ENCLOSURE = yaml.safe_load(
    (SRC / 'arm_description' / 'config' / 'enclosure.yaml').read_text())
EE_MIN = ENCLOSURE['cartesian_teleop']['ros__parameters']['ee_bounds_min']
EE_MAX = ENCLOSURE['cartesian_teleop']['ros__parameters']['ee_bounds_max']
GRIPPER_CONFIG = SRC / 'arm_description' / 'config' / 'end_effectors'

# sim_scenes and twin_follower import siblings, the way they run once
# installed into lib/arm_gazebo.
sys.path.insert(0, str(SCRIPTS))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ss = _load('sim_scenes')
twin = _load('twin_description')
follower = _load('twin_follower')
assert '/src/arm_gazebo/' in ss.__file__


def _quiet(fn, *args, **kwargs):
    # urdf_parser_py prints every tag it does not know (ros2_control, gazebo).
    with contextlib.redirect_stderr(io.StringIO()):
        return fn(*args, **kwargs)


@pytest.fixture(scope='module', params=sorted(ss.JAWS))
def gripper(request):
    """(end effector, its twin URDF), for each gripper that can pick up."""
    return request.param, _quiet(twin.build_urdf, request.param, 'none', wrist_camera='arducam_flange')


# --- a scene to play with -----------------------------------------------------

BLOCK = 0.03
PAD_TOP = 0.035
# The rules' own tests stand their small scenes on a table at base_link's 0,
# where their numbers were worked out; the floor's own tests, at the end,
# hold the same rules on the enclosure's raised floor.
TABLE = 0.0


def small_scene(goal_count=2, floor=TABLE):
    data = {'scene': {
        'label': 'Test',
        'platforms': [
            {'name': 'shelf', 'shape': 'box', 'size': [0.05, 0.05, PAD_TOP], 'xy': [0.2, 0.1]},
            {'name': 'pad', 'shape': 'cylinder', 'radius': 0.035, 'height': PAD_TOP,
             'xy': [0.2, -0.1]},
        ],
        'blocks': [
            {'name': 'a', 'size': [BLOCK] * 3, 'xy': [0.2, 0.1]},
            {'name': 'b', 'size': [BLOCK] * 3, 'xy': [0.2, -0.1]},
        ],
        'goal': {'platform': 'pad', 'count': goal_count},
    }}
    return ss.parse_scene('test', data, floor)


def tcp_at(x, y, z, yaw=0.0):
    """Return the tcp pointing straight down at (x, y, z), as at the station's HOME."""
    down = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    return ss.frame(ss._rot_z(yaw) @ down, (x, y, z))


OPEN = 0.045
CLOSED = 0.004


class Player:
    """Drives a SceneWorld the way the node does: one tick at a time."""

    def __init__(self, scene, dt=1.0 / 30.0):
        self.world = ss.SceneWorld(scene, 0.0)
        self.t, self.dt = 0.0, dt
        self.tcp, self.gap = tcp_at(0.0, 0.0, 0.3), OPEN

    def tick(self, n=1):
        for _ in range(n):
            self.t += self.dt
            self.world.step(self.t, self.tcp, self.gap)

    def move(self, x, y, z):
        self.tcp = tcp_at(x, y, z)
        self.tick()

    def grip(self, opened=OPEN):
        for gap in np.linspace(opened, CLOSED, 6):
            self.gap = gap
            self.tick()

    def release(self):
        for gap in np.linspace(CLOSED, OPEN, 6):
            self.gap = gap
            self.tick()

    def wait(self, seconds):
        self.tick(int(seconds / self.dt) + 1)

    def block(self, name):
        return self.world.blocks[name]


def centre(block):
    return block.pose[:3, 3]


# --- the rules ------------------------------------------------------------------

def test_blocks_start_standing_on_what_is_under_them():
    world = ss.SceneWorld(small_scene())
    for name, support in (('a', 'shelf'), ('b', 'pad')):
        block = world.blocks[name]
        assert block.state == ss.RESTING and block.support == support
        assert block.bottom == pytest.approx(PAD_TOP)


def test_closing_on_a_block_picks_it_up_and_carries_it():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    assert p.world.held is p.block('a')
    p.move(0.15, 0.0, 0.12)
    assert centre(p.block('a')) == pytest.approx([0.15, 0.0, 0.12])


def test_the_grip_keeps_the_block_where_it_was_in_the_jaws():
    # Grabbed 10 mm above its centre, carried 10 mm above it.
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.06)
    p.grip()
    p.move(0.1, 0.0, 0.2)
    assert centre(p.block('a')) == pytest.approx([0.1, 0.0, 0.19])


def test_jaws_already_shut_go_through_a_block():
    p = Player(small_scene())
    p.gap = CLOSED
    p.tick()
    p.move(0.2, 0.1, 0.05)
    p.tick(5)
    assert p.world.held is None


def test_closing_beside_a_block_picks_nothing_up():
    p = Player(small_scene())
    p.move(0.2 + BLOCK / 2 + ss.GRAB_TOLERANCE_XY + 0.003, 0.1, 0.05)
    p.grip()
    assert p.world.held is None


def test_a_little_off_centre_still_counts():
    p = Player(small_scene())
    p.move(0.2 + BLOCK / 2 + ss.GRAB_TOLERANCE_XY - 0.002, 0.1, 0.05)
    p.grip()
    assert p.world.held is p.block('a')


def test_a_thing_added_at_a_height_stays_there_until_let_go():
    """Block code's "add ... at height" (2026-10-29): it floats where put."""
    p = Player(small_scene())
    floating = p.world.add(KINDS['satellite'], None, (0.22, -0.05), '', z=0.10)
    p.wait(1.0)
    block = p.world.blocks[floating.name]
    assert block.bottom == pytest.approx(0.10) and block.state == ss.RESTING
    # Picked up and let go of, it falls like anything else.
    p.move(0.22, -0.05, block.pose[2, 3])
    p.grip()
    assert p.world.held is block
    p.release()
    p.wait(1.0)
    assert block.bottom == pytest.approx(0.0, abs=1e-6)
    # Put the blocks back: up in the air again, where it was put.
    again = ss.SceneWorld(p.world.scene)
    assert again.blocks[floating.name].bottom == pytest.approx(0.10)


def test_a_platform_added_at_a_height_holds_what_lands_on_it():
    w = _world()
    shelf = w.add(KINDS['pad'], None, (0.22, 0.05), '', z=0.08)
    block = w.add(KINDS['block'], None, (0.22, 0.05), '')
    assert w.blocks[block.name].support == shelf.name
    assert w.blocks[block.name].bottom == pytest.approx(w.scene.floor + 0.08 + shelf.height)
    # Something under a height that reaches higher: it sits on that instead.
    low = w.add(KINDS['block'], None, (0.22, 0.05), 'red', z=0.02)
    assert w.blocks[low.name].support != ss.IN_THE_AIR


def test_a_height_is_from_zero_to_eight_squares():
    w = _world()
    for z in (-0.01, ss.EDIT_HEIGHT + 0.01, float('nan')):
        with pytest.raises(ss.EditError, match='0 to 8 squares'):
            w.add(KINDS['block'], None, (0.22, 0.05), '', z=z)


def test_close_above_a_block_counts_but_well_above_does_not():
    """The operator's satellite (2026-10-29): closed 33 mm over its centre,
    with teleop's guard holding the gripper up, and missed. Close is enough."""
    centre = PAD_TOP + BLOCK / 2
    p = Player(small_scene())
    p.move(0.2, 0.1, centre + 0.033)
    p.grip()
    assert p.world.held is p.block('a')
    p = Player(small_scene())
    p.move(0.2, 0.1, centre + 0.08)
    p.grip()
    assert p.world.held is None


def test_a_block_grabbed_off_to_one_side_comes_into_line_with_the_jaws():
    p = Player(small_scene())
    p.move(0.2, 0.1 + 0.025, PAD_TOP + BLOCK / 2)
    p.grip()
    held = p.world.held
    assert held is p.block('a')
    # Its centre on the tcp's line across the jaws, as closing jaws push it.
    assert held.pose[1, 3] == pytest.approx(0.125, abs=1e-6)


# --- anywhere between the open jaws (2026-10-15) ---------------------------------

# The flexible gripper fully open, at the tcp (sim_scenes.JAWS).
WIDE = 0.141


def test_a_block_between_wide_open_jaws_is_picked_up_and_centred():
    """40 mm off along the jaws' line: outside the block, inside the jaws."""
    p = Player(small_scene())
    p.move(0.2 + 0.040, 0.1, 0.05)
    p.gap = WIDE
    p.tick()
    p.grip(opened=WIDE)
    assert p.world.held is p.block('a')
    # Pushed onto the jaws' line, as closing jaws would push it.
    assert centre(p.block('a'))[:2] == pytest.approx([0.24, 0.1])
    p.move(0.15, 0.0, 0.12)
    assert centre(p.block('a')) == pytest.approx([0.15, 0.0, 0.12])


def test_the_wide_sweep_is_along_the_jaws_only():
    """Across the jaws' line the pads are no wider than before."""
    p = Player(small_scene())
    p.move(0.2, 0.1 + 0.040, 0.05)
    p.gap = WIDE
    p.tick()
    p.grip(opened=WIDE)
    assert p.world.held is None


def test_beyond_the_open_jaws_is_still_a_miss():
    reach = (WIDE - BLOCK) / 2.0 + ss.GRAB_TOLERANCE_XY
    p = Player(small_scene())
    p.move(0.2 + reach + 0.004, 0.1, 0.05)
    p.gap = WIDE
    p.tick()
    p.grip(opened=WIDE)
    assert p.world.held is None


def test_the_sweep_is_from_where_the_jaws_started_closing():
    """Opened wide, closed to 50 mm, then moved over: the jaws now span 50."""
    p = Player(small_scene())
    p.gap = WIDE
    p.tick()
    p.gap = 0.050
    p.tick()
    p.move(0.2 + 0.040, 0.1, 0.05)
    for gap in np.linspace(0.050, CLOSED, 6):
        p.gap = gap
        p.tick()
    assert p.world.held is None


def test_a_close_on_nothing_says_where_the_block_was():
    p = Player(small_scene())
    p.move(0.2, 0.1 + 0.040, 0.05)
    p.gap = WIDE
    p.tick()
    p.grip(opened=WIDE)
    name, local, opened = p.world.missed
    assert name == 'a'
    # tcp_at points the tool down: its y axis is the world's -y.
    assert local == pytest.approx((0.0, 0.040, 0.0), abs=1e-9)
    assert opened == pytest.approx(WIDE)


def test_a_grab_records_no_miss():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    assert p.world.missed is None


@pytest.mark.parametrize('gripper', ['flexible_gripper', 'adaptive_gripper'])
def test_the_jaws_close_along_the_tcps_x_axis(gripper):
    """The sweep is along tcp x, so it must be the jaws' line on both."""
    urdf = _quiet(twin.build_urdf, gripper, 'none', wrist_camera='arducam_flange')
    kinematics, jaws = ss.Kinematics(urdf), ss.JAWS[gripper]
    for q in (jaws.closed, jaws.opened):
        positions = {'gripper_joint': q}
        base = kinematics.link_pose('gripper_base', positions)
        tcp = kinematics.link_pose('tcp', positions)
        # gripper_base x is the line both grippers' jaws close along
        # (test_the_*_grippers_jaw_width_is_the_urdfs measure along it).
        # A line, so either way along it: the flexible gripper's tcp is
        # turned half a turn on its housing (tcp_yaw, 2026-10-20), and
        # _swept_point gives the same point for either sign of the axis.
        assert abs(float(tcp[:3, 0] @ base[:3, 0])) == pytest.approx(1.0, abs=1e-9), \
            (gripper, q)


def test_jaws_wider_than_the_block_hold_nothing():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.gap = BLOCK + ss.GRAB_SLACK + 0.004
    p.tick(3)
    assert p.world.held is None


def test_let_go_over_the_pad_it_falls_onto_the_block_there():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1, 0.15)
    p.release()
    a = p.block('a')
    assert a.state == ss.FALLING
    p.wait(0.5)
    assert a.state == ss.RESTING and a.support == 'b'
    assert a.bottom == pytest.approx(PAD_TOP + BLOCK)
    assert p.world.tower() == ['b', 'a']
    assert p.world.goal_met


def test_it_falls_rather_than_jumps():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1, 0.25)
    p.release()
    heights = []
    for _ in range(8):
        p.tick()
        heights.append(centre(p.block('a'))[2])
    assert heights == sorted(heights, reverse=True)
    assert heights[0] > PAD_TOP + 1.5 * BLOCK + 0.05


def test_it_lands_upright_whatever_angle_it_was_carried_at():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    tilted = tcp_at(0.2, -0.1, 0.15) @ ss.frame(ss._rot_axis(np.array([1.0, 0, 0]), 0.6))
    p.tcp = tilted
    p.tick()
    p.release()
    p.wait(0.5)
    rotation = p.block('a').pose[:3, :3]
    assert rotation[:, 2] == pytest.approx([0.0, 0.0, 1.0])


def test_half_off_a_block_it_slides_down_beside_it():
    # Over b, centre past b's edge but still over the wider pad: it tips off
    # b and comes to rest on the pad next to it.
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1 + 0.022, 0.15)
    p.release()
    p.wait(0.6)
    a = p.block('a')
    assert a.state == ss.RESTING and a.support == 'pad'
    assert abs(centre(a)[1] - (-0.1)) >= BLOCK      # moved clear of b


def test_off_the_edge_of_everything_it_falls_and_goes_back_to_its_start():
    # Overlapping the pad, centre past its edge, nowhere near b.
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1 - 0.045, 0.15)
    p.release()
    p.wait(0.6)
    a = p.block('a')
    assert a.state == ss.ON_FLOOR and a.bottom == pytest.approx(0.0)
    p.wait(ss.RESPAWN_S)
    assert a.state == ss.RESTING and a.support == 'shelf'
    assert centre(a)[:2] == pytest.approx([0.2, 0.1])


def test_let_go_inside_another_block_it_comes_to_rest_on_top():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1, PAD_TOP + BLOCK)   # half sunk into b
    p.release()
    p.tick()
    assert p.block('a').support == 'b'
    assert p.block('a').bottom == pytest.approx(PAD_TOP + BLOCK)


def test_taking_the_bottom_block_brings_the_one_above_down():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.move(0.2, -0.1, 0.15)
    p.release()
    p.wait(0.5)
    assert p.world.tower() == ['b', 'a']
    p.move(0.2, -0.1, PAD_TOP + BLOCK / 2)
    p.grip()
    assert p.world.held is p.block('b')
    p.move(0.2, -0.1, 0.2)
    p.wait(0.5)
    a = p.block('a')
    assert a.support == 'pad' and a.bottom == pytest.approx(PAD_TOP)
    assert not p.world.goal_met


def test_the_jaws_are_held_at_the_blocks_width_only_while_it_is_held(gripper):
    name, _ = gripper
    jaws = ss.JAWS[name]
    p = Player(small_scene())
    assert p.world.hold_position(jaws) is None
    p.move(0.2, 0.1, 0.05)
    p.grip()
    assert jaws.gap(p.world.hold_position(jaws)) == pytest.approx(BLOCK, abs=1e-6)
    p.release()
    assert p.world.hold_position(jaws) is None


def test_nothing_is_picked_up_without_jaws():
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    for _ in range(5):
        p.t += p.dt
        p.world.step(p.t, p.tcp, None)
    assert p.world.held is None


# --- the magnet (D-057) ---------------------------------------------------------------

class MagnetPlayer(Player):
    """A Player with a magnet at the tcp instead of jaws."""

    def __init__(self, scene):
        super().__init__(scene)
        self.magnet = False

    def tick(self, n=1):
        for _ in range(n):
            self.t += self.dt
            self.world.step(self.t, self.tcp, None, self.magnet)

    def switch(self, on):
        self.magnet = on
        self.tick()


A_TOP = PAD_TOP + BLOCK     # block a's top, on the shelf


def test_a_magnet_switched_on_over_a_block_lifts_it_and_carries_it():
    p = MagnetPlayer(small_scene())
    p.move(0.2, 0.1, A_TOP + 0.01)
    assert p.world.held is None
    p.switch(True)
    assert p.world.held is p.block('a')
    # Up against the face: its top where the face is.
    assert centre(p.block('a')) == pytest.approx([0.2, 0.1, A_TOP + 0.01 - BLOCK / 2])
    p.move(0.1, 0.0, 0.2)
    assert centre(p.block('a')) == pytest.approx([0.1, 0.0, 0.2 - BLOCK / 2])


def test_a_magnet_already_on_takes_a_block_as_it_comes_down_onto_it():
    p = MagnetPlayer(small_scene())
    p.switch(True)
    for z in np.linspace(0.2, A_TOP - 0.005, 40):
        p.move(0.2, 0.1, z)
    assert p.world.held is p.block('a')


def test_a_magnet_switched_off_lets_go_and_the_block_falls():
    p = MagnetPlayer(small_scene())
    p.move(0.2, 0.1, A_TOP + 0.005)
    p.switch(True)
    p.move(0.2, -0.1, 0.2)
    p.switch(False)
    assert p.world.held is None
    p.wait(1.0)
    # Onto b, on the pad.
    assert p.block('a').support == 'b'
    assert p.block('a').bottom == pytest.approx(PAD_TOP + BLOCK)


def test_a_magnet_that_is_off_takes_nothing():
    p = MagnetPlayer(small_scene())
    p.move(0.2, 0.1, A_TOP + 0.005)
    p.tick(5)
    assert p.world.held is None


def test_a_magnet_too_far_above_or_below_the_middle_takes_nothing():
    for z in (A_TOP + ss.MAGNET_REACH + 0.003, PAD_TOP + BLOCK / 2 - 0.003):
        p = MagnetPlayer(small_scene())
        p.move(0.2, 0.1, z)
        p.switch(True)
        assert p.world.held is None, z


def test_a_magnet_inside_a_blocks_top_half_holds_it_where_it_is():
    p = MagnetPlayer(small_scene())
    before = centre(p.block('a')).copy()
    p.move(0.2, 0.1, A_TOP - 0.005)
    p.switch(True)
    assert p.world.held is p.block('a')
    assert centre(p.block('a')) == pytest.approx(before)


def test_a_magnet_turned_up_or_sideways_takes_nothing():
    up = ss.frame(np.eye(3), (0.2, 0.1, A_TOP + 0.005))
    sideways = ss.frame(np.array([[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]]),
                        (0.2, 0.1, A_TOP + 0.005))
    for tcp in (up, sideways):
        p = MagnetPlayer(small_scene())
        p.tcp = tcp
        p.switch(True)
        assert p.world.held is None


def test_the_jaws_rules_are_untouched_by_a_magnet_that_is_not_there():
    """None is no magnet: a held block stays in closed jaws."""
    p = Player(small_scene())
    p.move(0.2, 0.1, 0.05)
    p.grip()
    p.t += p.dt
    p.world.step(p.t, p.tcp, p.gap, None)
    assert p.world.held is p.block('a')


# --- the twin's arm and jaws --------------------------------------------------------

def test_the_twins_kinematics_agree_with_kdl(gripper):
    from arm_teleop.cartesian_teleop import build_chain
    import PyKDL as kdl
    from urdf_parser_py.urdf import URDF
    _, urdf = gripper
    kinematics = ss.Kinematics(urdf)
    chain, names, _, _ = build_chain(_quiet(URDF.from_xml_string, urdf), 'base_link', 'tcp')
    assert kinematics.link_pose('base_link', {}) == pytest.approx(np.eye(4))
    rng = np.random.default_rng(7)
    for _ in range(20):
        q = rng.uniform(-2.0, 2.0, len(names))
        joints = kdl.JntArray(len(names))
        for i, v in enumerate(q):
            joints[i] = v
        out = kdl.Frame()
        kdl.ChainFkSolverPos_recursive(chain).JntToCart(joints, out)
        mine = kinematics.link_pose('tcp', dict(zip(names, q)))
        theirs = [[out.M[r, c] for c in range(3)] + [out.p[r]] for r in range(3)]
        assert mine[:3] == pytest.approx(np.array(theirs), abs=1e-9)


def _limits(urdf, joint):
    for element in ET.fromstring(urdf).findall('joint'):
        if element.get('name') == joint:
            limit = element.find('limit')
            return float(limit.get('lower')), float(limit.get('upper'))
    raise AssertionError(f'no {joint}')


def test_each_grippers_jaws_run_from_its_joints_lower_limit_to_its_upper(gripper):
    name, urdf = gripper
    jaws = ss.JAWS[name]
    assert jaws.joint == twin.HOLD_JOINT
    assert (jaws.closed, jaws.opened) == pytest.approx(_limits(urdf, jaws.joint))
    qs = np.linspace(jaws.closed, jaws.opened, 50)
    gaps = [jaws.gap(q) for q in qs]
    assert gaps == sorted(gaps)                       # closed is narrowest
    assert jaws.gap(jaws.position_for(0.03)) == pytest.approx(0.03, abs=1e-6)


def test_the_flexible_grippers_jaw_width_is_the_urdfs():
    """The pads' inner faces, at the tcp's height, measured on the URDF."""
    config = yaml.safe_load((GRIPPER_CONFIG / 'flexible_gripper.yaml').read_text())[
        'flexible_gripper']
    urdf = _quiet(twin.build_urdf, 'flexible_gripper', 'none', wrist_camera='arducam_flange')
    kinematics, jaws = ss.Kinematics(urdf), ss.JAWS['flexible_gripper']
    faces = (('gripper_finger_left', config['left']['pad_min'][0]),
             ('gripper_finger_right', config['right']['pad_max'][0]))
    for q in np.linspace(0.0, 0.75, 16):
        positions = {'gripper_joint': q}
        into_base = np.linalg.inv(kinematics.link_pose('gripper_base', positions))
        height = (into_base @ kinematics.link_pose('tcp', positions))[2, 3]
        xs = []
        for link, face in faces:
            pose = into_base @ kinematics.link_pose(link, positions)
            point, along = pose @ np.array([face, 0.0, 0.0, 1.0]), pose[:3, 2]
            xs.append(point[0] + (height - point[2]) / along[2] * along[0])
        assert xs[0] - xs[1] == pytest.approx(jaws.gap(q), abs=2e-5), q


def test_the_adaptive_grippers_jaw_width_is_the_urdfs():
    """
    Check the adaptive gripper's gap against its fingers' spacing.

    Its fingers stay parallel, so the gap moves as their spacing does;
    pinned to Elephant's CAD closed gap, as test_adaptive_gripper is.
    """
    urdf = _quiet(twin.build_urdf, 'adaptive_gripper', 'none', wrist_camera='arducam_flange')
    kinematics, jaws = ss.Kinematics(urdf), ss.JAWS['adaptive_gripper']

    def spacing(q):
        positions = {'gripper_joint': q}
        into_base = np.linalg.inv(kinematics.link_pose('gripper_base', positions))
        left = into_base @ kinematics.link_pose('gripper_left_finger', positions)
        right = into_base @ kinematics.link_pose('gripper_right_finger', positions)
        return abs(left[0, 3] - right[0, 3])

    closed = spacing(jaws.closed)
    assert jaws.gap(jaws.closed) == pytest.approx(0.00357, abs=1e-5)
    assert jaws.gap(jaws.opened) == pytest.approx(0.04345, abs=1e-4)
    for q in np.linspace(jaws.closed, jaws.opened, 12):
        assert jaws.gap(q) == pytest.approx(0.00357 + spacing(q) - closed, abs=5e-5), q


# --- the follower holds the jaws -------------------------------------------------------

def test_a_hold_stops_the_twins_jaws_and_both_follow_it():
    urdf = _quiet(twin.build_urdf, 'flexible_gripper', 'none', wrist_camera='arducam_flange')
    root = ET.fromstring(urdf)
    joints, mimic_of = twin.movable_joints(root), twin.mimics(root)
    out = follower.targets({'gripper_joint': 0.0}, joints, mimic_of, hold=0.2)
    assert out['gripper_joint'] == pytest.approx(0.2)
    assert out['gripper_mirror_joint'] == pytest.approx(-0.2)
    # Opening past the hold is not held back.
    out = follower.targets({'gripper_joint': 0.5}, joints, mimic_of, hold=0.2)
    assert out['gripper_joint'] == pytest.approx(0.5)
    out = follower.targets({'gripper_joint': 0.0}, joints, mimic_of)
    assert out['gripper_joint'] == pytest.approx(0.0)


# --- the scene files ---------------------------------------------------------------------

SCENE_NAMES = ss.scene_names(SCENES)


def test_there_are_scenes_and_every_one_builds():
    assert 'block_stacking' in SCENE_NAMES
    assert {p.stem for p in SCENES.iterdir()} == set(SCENE_NAMES)
    for name in SCENE_NAMES:
        ss.SceneWorld(ss.load_scene(SCENES, name))


def test_a_broken_scene_says_everything_wrong_with_it():
    with pytest.raises(ss.SceneError) as error:
        ss.parse_scene('bad', {'scene': {
            'platforms': [{'name': 'p', 'shape': 'cone', 'xy': [0, 0]}],
            'blocks': [{'name': 'b', 'size': [0.03, 0.03], 'xy': [0, 0]},
                       {'name': 'c', 'size': [0.03] * 3, 'xy': [0, 0], 'rgba': [2, 0, 0, 1]}],
            'goal': {'platform': 'nowhere', 'count': 1}}})
    assert len(error.value.problems) == 4, error.value.problems
    with pytest.raises(ss.SceneError):
        ss.load_scene(SCENES, 'no_such_scene')
    with pytest.raises(ss.SceneError):
        ss.load_scene(SCENES, '../escape')


@pytest.fixture(scope='module')
def reach():
    """
    Give IK for the tcp pointing straight down.

    On the myCobot with the flexible gripper and no bracket: the arm the
    station flies. True when some heading reaches (x, y, z) within the joint
    limits.
    """
    from arm_teleop.cartesian_teleop import build_chain
    import PyKDL as kdl
    import xacro
    from urdf_parser_py.urdf import URDF
    from ament_index_python.packages import get_package_share_directory
    share = get_package_share_directory('arm_description')
    urdf = xacro.process_file(f'{share}/urdf/arm.urdf.xacro', mappings={
        'robot_model': 'mycobot_280', 'end_effector': 'flexible_gripper'}).toxml()
    chain, names, limits, _ = build_chain(_quiet(URDF.from_xml_string, urdf), 'base_link', 'tcp')
    n = len(names)
    fk, ik = kdl.ChainFkSolverPos_recursive(chain), kdl.ChainIkSolverPos_LMA(chain, 1e-6, 500)
    # The station's HOME on the real arm (mycobot_teleop.yaml), and the mock's.
    seeds = ([0.0, -0.349, -0.873, -0.349, 0.0, 0.0], [0.0, 0.43, -1.33, -0.08, -0.08, 0.1])

    def jnt(values):
        out = kdl.JntArray(n)
        for i, v in enumerate(values):
            out[i] = v
        return out

    def reachable(x, y, z):
        for heading in np.linspace(-math.pi, math.pi, 13):
            turn = kdl.Rotation.RotZ(math.atan2(y, x)) * kdl.Rotation.RPY(math.pi, 0, 0)
            target = kdl.Frame(turn * kdl.Rotation.RotZ(heading), kdl.Vector(x, y, z))
            for seed in seeds:
                q = kdl.JntArray(n)
                ik.CartToJnt(jnt(seed), target, q)
                got = kdl.Frame()
                fk.JntToCart(q, got)
                if ((got.p - target.p).Norm() < 1e-3 and got.M.UnitZ()[2] < -0.999
                        and all(lo - 1e-6 <= q[i] <= hi + 1e-6
                                for i, (lo, hi) in enumerate(limits))):
                    return True
        return False
    # KDL's solvers hold the chain by reference and Python does not know it:
    # let the chain go with this fixture and they solve garbage, quietly.
    reachable.chain = chain
    return reachable


@pytest.mark.parametrize('name', SCENE_NAMES)
def test_every_block_starts_where_the_arm_can_take_it(name, reach):
    scene = ss.load_scene(SCENES, name)
    world = ss.SceneWorld(scene)
    for block in world.blocks.values():
        thing = block.thing
        assert block.state == ss.RESTING, f'{thing.name} starts on the floor'
        x, y, z = centre(block)
        assert EE_MIN[0] < x < EE_MAX[0] and EE_MIN[1] < y < EE_MAX[1], thing.name
        assert math.hypot(x, y) > 0.07, f"{thing.name} is inside the arm's base"
        # Teleop stops the tcp at EE_MIN z: that has to be inside the block,
        # with room, so "down until it stops" takes it.
        assert block.bottom - ss.GRAB_TOLERANCE_Z < EE_MIN[2] < block.top - 0.005, thing.name
        lowest = max(EE_MIN[2], block.bottom)
        assert reach(x, y, lowest) and reach(x, y, z), thing.name
        for jaws in ss.JAWS.values():
            assert jaws.gap(jaws.opened) > thing.grip_width + 0.008, thing.name
            assert jaws.gap(jaws.closed) < thing.grip_width - ss.GRAB_SLACK, thing.name


@pytest.mark.parametrize('name', SCENE_NAMES)
def test_the_goals_tower_can_be_built_with_the_gripper_pointing_down(name, reach):
    scene = ss.load_scene(SCENES, name)
    if scene.goal is None:
        pytest.skip('no goal')
    tallest = max(b.height for b in scene.blocks)
    if scene.goal.places:
        # A goal of places: each block, held by its middle just clear of its
        # own platform, over that platform and over where it starts.
        pads = {p.name: p for p in scene.platforms}
        blocks = {b.name: b for b in scene.blocks}
        for platform, block in scene.goal.places:
            pad, thing = pads[platform], blocks[block]
            carry = pad.z + pad.height + thing.height / 2.0 + 0.005
            assert reach(pad.xy[0], pad.xy[1], carry), f'over {platform}'
            assert reach(thing.xy[0], thing.xy[1], carry), f'lifting {block}'
        return
    pad = next(p for p in scene.platforms if p.name == scene.goal.platform)
    # The last block carried in, held by its middle, just clear of the one
    # below: over the pad, and lifted that high off where every block starts.
    carry = pad.z + pad.height + (scene.goal.count - 1) * tallest + tallest / 2.0 + 0.005
    assert carry < EE_MAX[2]
    assert reach(pad.xy[0], pad.xy[1], carry), 'over the pad'
    for thing in scene.blocks:
        assert reach(thing.xy[0], thing.xy[1], carry), f'lifting {thing.name}'


@pytest.mark.parametrize('name', SCENE_NAMES)
def test_the_goal_can_be_met_by_the_rules(name):
    """Fly it: every block onto the pad, in order, and the beacon comes on."""
    scene = ss.load_scene(SCENES, name)
    if scene.goal is None:
        pytest.skip('no goal')
    pads = {p.name: p for p in scene.platforms}
    blocks = {b.name: b for b in scene.blocks}
    if scene.goal.places:
        trips = [(blocks[b], pads[pl]) for pl, b in scene.goal.places]
    else:
        trips = [(thing, pads[scene.goal.platform])
                 for thing in scene.blocks[:scene.goal.count]]
    p = Player(scene)
    for thing, pad in trips:
        assert not p.world.goal_met
        p.move(thing.xy[0], thing.xy[1], 0.3)
        p.move(thing.xy[0], thing.xy[1], EE_MIN[2])
        p.grip()
        assert p.world.held is not None and p.world.held.thing is thing
        p.move(pad.xy[0], pad.xy[1], 0.2)
        p.release()
        p.wait(0.6)
    assert p.world.goal_met
    assert len(p.world.tower()) == scene.goal.count


def places_scene(**goal):
    """Two blocks on shelves, and a goal of places: a on spot_a, b on spot_b."""
    data = {'scene': {
        'label': 'Places',
        'platforms': [
            {'name': 'shelf_a', 'size': [0.04, 0.04, PAD_TOP], 'xy': [0.1, 0.18]},
            {'name': 'shelf_b', 'size': [0.04, 0.04, PAD_TOP], 'xy': [0.1, -0.18]},
            {'name': 'spot_a', 'shape': 'cylinder', 'radius': 0.022, 'height': PAD_TOP,
             'xy': [0.19, 0.05]},
            {'name': 'spot_b', 'shape': 'cylinder', 'radius': 0.022, 'height': PAD_TOP,
             'xy': [0.19, -0.05]},
        ],
        'blocks': [
            {'name': 'a', 'size': [BLOCK] * 3, 'xy': [0.1, 0.18]},
            {'name': 'b', 'size': [BLOCK] * 3, 'xy': [0.1, -0.18]},
        ],
        'goal': goal or {'places': [{'platform': 'spot_a', 'block': 'a'},
                                    {'platform': 'spot_b', 'block': 'b'}]},
    }}
    return ss.parse_scene('places', data)


def carry(p, name, xy):
    x, y, _ = centre(p.block(name))
    p.move(x, y, 0.3)
    p.move(x, y, EE_MIN[2])
    p.grip()
    assert p.world.held is not None and p.world.held.thing.name == name
    p.move(xy[0], xy[1], 0.2)
    p.release()
    p.wait(0.6)


def test_a_goal_of_places_wants_each_block_on_its_own_platform():
    scene = places_scene()
    assert scene.goal.places == (('spot_a', 'a'), ('spot_b', 'b'))
    assert scene.goal.platforms == ('spot_a', 'spot_b') and scene.goal.count == 2
    p = Player(scene)
    # Swapped: both on a spot, neither on its own, and nothing counts.
    carry(p, 'a', (0.19, -0.05))
    carry(p, 'b', (0.19, 0.05))
    assert p.block('a').support == 'spot_b' and p.block('b').support == 'spot_a'
    assert p.world.tower() == [] and not p.world.goal_met
    # Put right, one at a time: a's place first, through a shelf.
    carry(p, 'a', (0.1, 0.18))
    carry(p, 'b', (0.19, -0.05))
    assert p.world.tower() == ['b'] and not p.world.goal_met
    carry(p, 'a', (0.19, 0.05))
    assert p.world.tower() == ['a', 'b'] and p.world.goal_met
    shot = p.world.snapshot()
    assert shot['goal_met'] and shot['goal_count'] == 2 and shot['goal_platform'] == 'spot_a'


def test_a_goal_of_places_has_a_light_round_each_place():
    scene = places_scene(places=[{'platform': 'spot_a', 'block': 'a'},
                                 {'platform': 'spot_b', 'block': 'b'}], ring='top')
    lights = ss.beacons(scene)
    assert [name for name, _, _ in lights] == ['goal_beacon_1', 'goal_beacon_2']
    assert [thing.xy for _, thing, _ in lights] == [(0.19, 0.05), (0.19, -0.05)]
    for _, thing, lift in lights:
        assert thing.height == pytest.approx(PAD_TOP + BLOCK + 0.03)
        assert lift == pytest.approx(PAD_TOP - ss.BEACON_RING_HEIGHT - 0.001)
    # A tower's goal keeps its one light, under its old name.
    assert [name for name, _, _ in ss.beacons(small_scene())] == [ss.BEACON_NAME]


@pytest.mark.parametrize('goal, words', [
    ({'places': []}, 'list of platform and block'),
    ({'places': [{'platform': 'spot_a', 'block': 'z'}]}, 'place 1 must name'),
    ({'places': [{'platform': 'nowhere', 'block': 'a'}]}, 'place 1 must name'),
    ({'places': [{'platform': 'spot_a', 'block': 'a'},
                 {'platform': 'spot_a', 'block': 'b'}]}, 'a platform of its own'),
    ({'places': [{'platform': 'spot_a', 'block': 'a'},
                 {'platform': 'spot_b', 'block': 'a'}]}, 'a block of its own'),
    ({'places': [{'platform': 'spot_a', 'block': 'a'}], 'count': 1}, 'no platform or count'),
    ({'places': [{'platform': 'spot_a', 'block': 'a'}], 'ring': 'sideways'}, 'ring must be'),
])
def test_a_bad_goal_of_places_is_refused(goal, words):
    with pytest.raises(ss.SceneError, match=words):
        places_scene(**goal)


def test_a_thing_may_not_take_a_beacons_name():
    data = {'scene': {'platforms': [{'name': 'goal_beacon_2', 'size': [0.04, 0.04, 0.035],
                                     'xy': [0.2, 0.0]}]}}
    with pytest.raises(ss.SceneError, match='goal beacons'):
        ss.parse_scene('x', data)


def test_block_code_cannot_remove_what_a_goal_of_places_needs():
    w = ss.SceneWorld(places_scene())
    with pytest.raises(ss.EditError, match='mission needs the'):
        w.remove('a')
    with pytest.raises(ss.EditError, match='stays'):
        w.remove('spot_b')
    w.remove('shelf_a')
    assert w.blocks['a'].state != ss.HELD


def test_the_snapshot_says_where_everything_is_and_what_is_held():
    """What twin_scene publishes for block code (D-050), through a pick and a stack."""
    scene = ss.load_scene(SCENES, 'block_stacking')
    pad = next(p for p in scene.platforms if p.name == scene.goal.platform)
    p = Player(scene)
    shot = p.world.snapshot()
    assert [t['name'] for t in shot['things']] == (
        [t.name for t in scene.platforms] + [t.name for t in scene.blocks])
    assert {t['kind'] for t in shot['things'][:len(scene.platforms)]} == {'platform'}
    first = scene.blocks[0]
    start = next(t for t in shot['things'] if t['name'] == first.name)
    # A block's centre: on its pedestal, half its height up.
    assert start['centre'][:2] == pytest.approx(first.xy)
    assert start['centre'][2] == pytest.approx(scene.floor + PAD_TOP + first.height / 2)
    assert shot['held'] == '' and shot['has_goal'] and not shot['goal_met']
    assert shot['goal_platform'] == scene.goal.platform
    assert shot['goal_count'] == scene.goal.count and shot['tower'] == []

    p.move(first.xy[0], first.xy[1], 0.3)
    p.move(first.xy[0], first.xy[1], EE_MIN[2])
    p.grip()
    assert p.world.snapshot()['held'] == first.name
    p.move(pad.xy[0], pad.xy[1], 0.2)
    carried = next(t for t in p.world.snapshot()['things'] if t['name'] == first.name)
    assert carried['centre'][:2] == pytest.approx(pad.xy, abs=0.01)
    p.release()
    p.wait(0.6)
    shot = p.world.snapshot()
    assert shot['held'] == '' and shot['tower'] == [first.name]


# --- block code's changes (D-050) ------------------------------------------------

KINDS = ss.load_catalogue(PKG / 'config' / 'things.yaml')


def _world(name='block_stacking'):
    return ss.SceneWorld(ss.load_scene(SCENES, name))


def _world_xml():
    import xacro
    doc = xacro.process_file(str(PKG / 'worlds' / 'arm_world.sdf.xacro'), mappings={
        'enclosure_config': str(PKG.parent / 'arm_description' / 'config' / 'enclosure.yaml')})
    return doc.toxml()


def test_every_thing_in_the_catalogue_belongs_somewhere_real():
    assert ss.catalogue_file(PKG) == PKG / 'config' / 'things.yaml'
    scenes = set(SCENE_NAMES)
    for kind in KINDS.values():
        assert set(kind.missions) <= scenes, kind.name
        if kind.pickable:
            assert kind.thing.shape == 'box'
            assert kind.thing.grip_width <= ss.MAX_GRIP_WIDTH
    everyday = [k.name for k in KINDS.values() if not k.missions]
    assert everyday == ['block', 'ball', 'crate', 'stand', 'pad']
    # Each mission with a scene of its own has something of its own to add.
    for name in ('astronaut_rescue', 'mars_sample', 'rocket_launch'):
        own = [k.name for k in ss.kinds_for(KINDS, name)][:-len(everyday)]
        assert own, name
    # A scene with nothing of its own - a program's own, Block stacking -
    # is offered everything, everyday first.
    assert [k.name for k in ss.kinds_for(KINDS, 'own')][:len(everyday)] == everyday
    assert len(ss.kinds_for(KINDS, 'own')) == len(KINDS)


def test_a_catalogue_with_a_bad_thing_is_refused():
    with pytest.raises(ss.SceneError, match='more than the jaws take'):
        ss.parse_catalogue({'things': [{'name': 'boulder', 'size': [0.06, 0.06, 0.06]}]})
    with pytest.raises(ss.SceneError, match='two things are called'):
        ss.parse_catalogue({'things': [{'name': 'a', 'size': [0.03, 0.03, 0.03]}] * 2})
    with pytest.raises(ss.SceneError):
        ss.parse_catalogue({'stuff': []})


def test_a_colour_tints_only_the_parts_marked_for_it():
    w = _world('astronaut_rescue')
    plain = w.add(KINDS['astronaut'], None, (0.2, -0.1), '')
    blue = w.add(KINDS['astronaut'], ss.COLOURS['blue'], (0.2, 0.1), 'blue')
    assert (plain.name, blue.name) == ('astronaut_2', 'blue_astronaut')
    tinted = [p for p in blue.parts if p.tint]
    assert tinted and all(p.rgba == ss.COLOURS['blue'] for p in tinted)
    assert [p.rgba for p in blue.parts if not p.tint] == [
        p.rgba for p in plain.parts if not p.tint]
    assert plain.parts == KINDS['astronaut'].thing.parts
    # Recolouring keeps to the same parts.
    red = w.recolour('blue_astronaut', ss.COLOURS['red'])
    assert all(p.rgba == ss.COLOURS['red'] for p in red.parts if p.tint)
    assert all(p.rgba != ss.COLOURS['red'] for p in red.parts if not p.tint)


@pytest.mark.parametrize('kind', [k for k in KINDS if KINDS[k].pickable])
def test_every_pickable_thing_can_be_picked_up_off_a_stand(kind):
    scene = ss.load_scene(SCENES, 'block_stacking')
    pad = next(p for p in scene.platforms if p.name == 'pad')
    p = Player(scene)
    p.world.add(KINDS['stand'], None, (0.22, 0.0), '')
    thing = p.world.add(KINDS[kind], None, (0.22, 0.0), '')
    p.wait(0.3)
    assert p.world.blocks[thing.name].support == 'stand'
    p.move(0.22, 0.0, 0.3)
    p.move(0.22, 0.0, EE_MIN[2])
    p.grip()
    assert p.world.held is not None and p.world.held.thing.name == thing.name
    p.move(pad.xy[0], pad.xy[1], 0.2)
    p.release()
    p.wait(0.6)
    assert p.world.tower() == [thing.name]


# m. Where teleop's guard stopped the grasp point, pointing down, over the
# floor: 61 mm on the mock stack (2026-10-29), with body_margin 20 mm, and 65
# for a little room. body_margin is 10 mm since 2026-11-10, which lets it
# lower (not measured), and 65 is the harder case.
LOWEST_OVER_FLOOR = 0.065


@pytest.mark.parametrize('kind', [k for k in KINDS if KINDS[k].pickable])
def test_every_pickable_thing_can_be_picked_up_off_the_floor(kind):
    """As low as the guard lets the gripper go is close enough (2026-10-29)."""
    p = Player(ss.load_scene(SCENES, 'block_stacking'))
    thing = p.world.add(KINDS[kind], None, (0.22, 0.0), '')
    assert p.world.blocks[thing.name].state == ss.ON_FLOOR
    p.move(0.22, 0.0, 0.3)
    p.move(0.22, 0.0, p.world.scene.floor + LOWEST_OVER_FLOOR)
    p.grip()
    assert p.world.held is not None and p.world.held.thing.name == thing.name


@pytest.mark.parametrize('kind', list(KINDS))
def test_every_thing_makes_well_formed_sdf(kind):
    thing = ss._tinted(KINDS[kind].thing, ss.COLOURS['green'])
    model = ET.fromstring(ss.model_sdf(ss.MODEL_PREFIX + kind, thing,
                                       static=not KINDS[kind].pickable)).find('model')
    assert model.get('name') == ss.MODEL_PREFIX + kind


def test_a_block_added_on_the_floor_is_lifted_by_a_stand_added_under_it():
    w = _world()
    block = w.add(KINDS['block'], ss.COLOURS['purple'], (0.22, 0.0), 'purple')
    assert block.name == 'purple_block' and block.size == (0.03, 0.03, 0.03)
    assert w.blocks['purple_block'].state == ss.ON_FLOOR
    stand = w.add(KINDS['stand'], ss.COLOURS['grey'], (0.22, 0.0), 'grey')
    assert stand.name == 'grey_stand'
    for i in range(20):
        w.step(0.05 * (i + 1))
    lifted = w.blocks['purple_block']
    assert lifted.state == ss.RESTING and lifted.support == 'grey_stand'
    assert lifted.bottom == pytest.approx(w.scene.floor + PAD_TOP)
    # In the scene, so a reset builds it again.
    names = {t.name for t in w.scene.platforms + w.scene.blocks}
    assert {'purple_block', 'grey_stand'} <= names
    again = ss.SceneWorld(w.scene, 0.0, w.added)
    assert again.blocks['purple_block'].support == 'grey_stand'
    assert again.added == {'purple_block', 'grey_stand'}


def test_added_names_never_repeat_and_places_are_checked():
    w = _world()
    names = [w.add(KINDS['block'], ss.COLOURS['red'], (0.22, 0.1 * i - 0.1), 'red').name
             for i in range(3)]
    # The scene already has a red_block.
    assert names == ['red_block_2', 'red_block_3', 'red_block_4']
    for where, words in (((0.4, 0.0), 'outside the walls'), ((0.03, 0.02), 'base'),
                         ((math.nan, 0.0), 'outside the walls')):
        with pytest.raises(ss.EditError, match=words):
            w.add(KINDS['block'], ss.COLOURS['red'], where, 'red')


def test_there_is_a_limit_on_things_added():
    w = _world()
    for i in range(ss.MAX_ADDED):
        w.add(KINDS['stand'], ss.COLOURS['grey'], (0.25, -0.25 + 0.025 * i), 'grey')
    with pytest.raises(ss.EditError, match='added already'):
        w.add(KINDS['stand'], ss.COLOURS['grey'], (0.1, 0.25), 'grey')
    w.remove('grey_stand')
    w.add(KINDS['stand'], ss.COLOURS['grey'], (0.1, 0.25), 'grey')


def test_removing_lets_what_stood_on_it_fall_and_spares_the_goal():
    w = _world()
    w.remove('pedestal_red')
    w.step(0.05)
    assert w.blocks['red_block'].state == ss.FALLING
    with pytest.raises(ss.EditError, match="tower goes on"):
        w.remove('pad')
    w.remove('green_block')
    assert 'green_block' not in w.blocks
    assert 'green_block' not in {t.name for t in w.scene.blocks}
    with pytest.raises(ss.EditError, match='no purple block'):
        w.remove('purple_block')


def test_a_held_block_cannot_be_moved_or_removed():
    w = _world()
    w.blocks['red_block'].state = ss.HELD
    with pytest.raises(ss.EditError, match='holding the red block'):
        w.remove('red_block')
    with pytest.raises(ss.EditError, match='holding the red block'):
        w.move('red_block', (0.2, 0.0))


def test_moving_a_block_drops_it_at_its_new_place_and_a_platform_carries_its_load():
    scene = ss.load_scene(SCENES, 'block_stacking')
    pad = next(p for p in scene.platforms if p.name == 'pad')
    w = _world()
    moved, carried = w.move('red_block', pad.xy)
    assert carried == [] and moved.xy == pad.xy
    assert w.blocks['red_block'].support == 'pad'
    # The pad goes, the red block on it with it.
    moved, carried = w.move('pad', (0.2, -0.2))
    assert carried == ['red_block']
    block = w.blocks['red_block'].pose
    assert (block[0, 3], block[1, 3]) == pytest.approx((0.2, -0.2))
    for i in range(10):
        w.step(0.05 * (i + 1))
    assert w.blocks['red_block'].support == 'pad'
    assert w.tower() == ['red_block']


def test_recolouring_changes_the_thing_everywhere():
    w = _world()
    w.recolour('pad', ss.COLOURS['blue'])
    w.recolour('green_block', ss.COLOURS['pink'])
    shot = {t['name']: t for t in w.snapshot()['things']}
    assert shot['pad']['rgba'] == ss.COLOURS['blue']
    assert shot['green_block']['rgba'] == ss.COLOURS['pink']
    assert next(t for t in w.scene.platforms if t.name == 'pad').rgba == ss.COLOURS['blue']


bd = _load('backdrops')


def test_the_backgrounds_are_the_backdrops_in_order():
    assert tuple(bd.MAKERS) == ss.BACKGROUNDS


@pytest.mark.parametrize('preset', sorted(ss.BACKGROUND_SCENES))
def test_a_missions_background_keeps_its_sky_and_ground(preset):
    """Space, Mars and Earth: the missions' own skies and grounds, and scenery."""
    source = ss.load_scene(SCENES, ss.BACKGROUND_SCENES[preset])
    theirs = {d.name: d for d in source.decor}
    w = _world()
    changed = dict(w.set_background(preset))
    assert changed[ss.SKY_NAME].parts == theirs[ss.SKY_NAME].parts
    assert changed[ss.GROUND_NAME].parts == theirs[ss.GROUND_NAME].parts
    assert changed[ss.SCENERY_NAME].parts
    assert w.snapshot()['sky'] == theirs[ss.SKY_NAME].parts[0].rgba


@pytest.mark.parametrize('name', list(bd.MAKERS))
def test_scenery_stands_outside_the_walls_and_is_the_same_each_time(name):
    first, again = bd.backdrop(name), bd.backdrop(name)
    assert first == again
    assert len(first.scenery) <= 400, len(first.scenery)
    for part in first.scenery:
        x, y, z = part.xyz
        top = z + part.size[2] / 2
        inside = max(abs(x), abs(y)) < bd.OUTSIDE_M
        # Inside the walls only flat marks on the floor (or a room's ceiling).
        if inside:
            assert top <= bd.FLAT_M + 0.002 or z > 0.6, (name, part)


def test_outdoor_backgrounds_take_the_walls_away_and_rooms_keep_them():
    walls = {n: bd.backdrop(n).walls for n in bd.MAKERS}
    assert walls == {'plain': True, 'space': False, 'moon': False, 'mars': False,
                     'earth': False, 'bay': True}
    w = _world()
    w.set_background('moon')
    assert not w.scene.walls
    w.set_walls(True)
    assert w.scene.walls
    # A reset builds the edited scene: its walls with it.
    assert ss.SceneWorld(w.scene).scene.walls


def test_a_scene_file_can_go_without_walls():
    data = yaml.safe_load((SCENES / 'block_stacking.yaml').read_text())
    assert ss.parse_scene('x', data).walls
    data['scene']['walls'] = False
    assert not ss.parse_scene('x', data).walls
    data['scene']['walls'] = 'no'
    with pytest.raises(ss.SceneError, match='walls must be'):
        ss.parse_scene('x', data)


def test_a_plain_background_takes_the_scenery_away_and_colours_put_one_back():
    w = _world('mars_sample')
    w.set_background('mars')
    assert any(d.name == ss.SCENERY_NAME for d in w.scene.decor)
    assert dict(w.set_background('plain')) == {ss.SKY_NAME: None, ss.GROUND_NAME: None,
                                               ss.SCENERY_NAME: None}
    assert not any(d.name == ss.SCENERY_NAME for d in w.scene.decor)
    assert w.snapshot()['sky'] is None and w.snapshot()['ground'] is None
    w.set_decor(ss.SKY_NAME, ((0.2, 0.4, 0.8, 1.0), 0, 1))
    assert w.snapshot()['sky'] == (0.2, 0.4, 0.8, 1.0)
    with pytest.raises(ss.EditError, match='background can be'):
        w.set_background('jungle')


def test_the_floor_grid_lies_flat_over_the_work_area_and_glows():
    w = _world()
    grid = w.set_grid(True)
    assert grid.name == ss.GRID_NAME and grid in w.scene.decor
    for part in grid.parts:
        x, y, z = part.xyz
        # The lines over the work area, the numbers just outside it, and
        # nothing out where the scenery starts.
        assert max(abs(x), abs(y)) < bd.OUTSIDE_M and part.glow
    lines = [p for p in grid.parts if max(p.size[:2]) >= 0.6 and p.size[2] < 0.002]
    assert len(lines) == 2 * 13 + 2          # a line at every square, and the axes
    assert ss.GRID_SQUARE_M == 0.05
    assert w.set_grid(False) is None and grid not in w.scene.decor


def test_block_code_starts_a_scene_with_the_grid_and_no_walls_drawn():
    """While block code controls the simulation (2026-10-29)."""
    scene = ss.load_scene(SCENES, 'astronaut_rescue')
    looked = ss.block_code_look(scene)
    assert scene.walls and not looked.walls
    names = [d.name for d in looked.decor]
    assert names.count(ss.GRID_NAME) == 1
    # Everything else as the mission has it.
    assert [d for d in looked.decor if d.name != ss.GRID_NAME] == list(scene.decor)
    assert looked.platforms == scene.platforms and looked.blocks == scene.blocks
    # Twice is once: no second grid.
    again = ss.block_code_look(looked)
    assert [d.name for d in again.decor].count(ss.GRID_NAME) == 1
    # And a world built from it has the grid in its look.
    w = ss.SceneWorld(looked)
    assert ss.GRID_NAME in [g[0] for g in w.look()['groups']] and not w.look()['walls']


def test_the_grids_numbers_are_every_square_on_every_edge():
    parts = bd.grid()
    numbers = [p for p in parts if max(abs(p.xyz[0]), abs(p.xyz[1])) > 0.31]
    # Each number's segments, twice for x (two edges) and twice for y.
    per_edge = sum(len(bd.SEGMENTS[ch]) for i in range(-6, 7) for ch in str(i))
    assert len(numbers) == 4 * per_edge
    # A 3 on the x edge sits over x = 3 squares.
    three = [p for p in numbers if abs(p.xyz[1] - bd.LABEL_AT) < 0.02
             and abs(p.xyz[0] - 0.15) < 0.01]
    assert len(three) == len(bd.SEGMENTS['3'])


def test_the_look_lists_everything_the_twin_draws_by_its_owner():
    """What block code's stage draws to match the SIMULATION views (D-050)."""
    w = _world()
    assert w.look()['background'] == '' and w.look()['walls']
    w.set_background('moon')
    w.set_grid(True)
    ship = w.add(KINDS['spaceship'], (0.2, 0.6, 1.0, 1.0), (0.2, -0.1), 'blue')
    look = w.look()
    assert look['background'] == 'moon' and not look['walls']
    groups = [g[0] for g in look['groups']]
    assert groups == [d.name for d in w.scene.decor]
    assert {ss.SKY_NAME, ss.GROUND_NAME, ss.SCENERY_NAME, ss.GRID_NAME} <= set(groups)
    owners = {}
    for owner, part in look['parts']:
        owners.setdefault(owner, []).append(part)
    for decor in w.scene.decor:
        assert owners[decor.name] == list(decor.parts)
    # The ship is drawn by its parts only, tinted as the twin tints them.
    assert not ship.visible and owners[ship.name] == list(ship.parts)
    assert any(part.tint and part.rgba == (0.2, 0.6, 1.0, 1.0) for part in ship.parts)
    # Nothing that is not a decor model or a thing owns a part.
    names = {t['name'] for t in w.snapshot()['things']}
    assert set(owners) <= set(groups) | names
    # Recoloured, the look changes with it; still, it compares equal.
    before = w.look()
    assert w.look() == before
    w.recolour(ship.name, (1.0, 0.2, 0.2, 1.0))
    assert w.look() != before
    # A reset keeps the background's name with the scene it built.
    assert ss.SceneWorld(w.scene).look()['background'] == 'moon'


def test_a_scenes_own_things_may_not_take_block_codes_names():
    data = yaml.safe_load((SCENES / 'block_stacking.yaml').read_text())
    data['scene']['blocks'][0]['name'] = 'grid'
    with pytest.raises(ss.SceneError, match='a name block code uses'):
        ss.parse_scene('x', data)


def test_the_enclosure_can_be_cut_out_of_the_twin_world():
    world = (PKG / 'worlds' / 'arm_world.sdf.xacro')
    text = twin.twin_world(_quiet(_world_xml))
    sdf = twin.enclosure_sdf(text)
    model = ET.fromstring(sdf).find('model')
    assert model.get('name') == twin.ENCLOSURE_MODEL
    assert {link.get('name') for link in model.findall('link')} >= {'wall_xp', 'wall_xn'}
    assert twin.enclosure_sdf('<sdf version="1.9"><world/></sdf>') == ''
    del world


def test_lights_are_presets_or_a_colour_of_day():
    w = _world()
    assert w.set_light('night') == ss.LIGHTS['night']
    assert w.snapshot()['light'] == 'night'
    sun, fill = w.set_light(colour=(1.0, 0.5, 0.0, 1.0))
    assert sun == pytest.approx((0.8, 0.4, 0.0)) and fill == pytest.approx((0.45, 0.225, 0.0))
    assert w.snapshot()['light'] == 'colour'
    with pytest.raises(ss.EditError):
        w.set_light('disco')
    # Night is darker than day, in every channel of both lights.
    for a, b in zip(ss.LIGHTS['night'], ss.LIGHTS['day']):
        assert all(x < y for x, y in zip(a, b))


def test_a_scene_file_can_start_in_the_dark():
    data = yaml.safe_load((SCENES / 'block_stacking.yaml').read_text())
    data['scene']['light'] = 'night'
    assert ss.parse_scene('dark_tower', data).light == 'night'
    data['scene']['light'] = 'disco'
    with pytest.raises(ss.SceneError, match='light must be'):
        ss.parse_scene('dark_tower', data)


def test_the_flashlight_is_a_spot_light_shining_along_z():
    sdf = ss.flashlight_sdf(ss.MODEL_PREFIX + ss.FLASHLIGHT_NAME)
    light = ET.fromstring(sdf).find('model/link/light')
    assert light.get('type') == 'spot'
    assert [float(v) for v in light.find('direction').text.split()] == [0, 0, 1]


def test_the_flashlight_is_dimmed_by_its_colour():
    """The station's slider (D-056) scales the beam's colour, as the sun's is."""
    assert ss.flashlight_colours(0.0) == ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    assert ss.flashlight_colours(1.0)[0] == ss.FLASHLIGHT_COLOUR
    half = ss.flashlight_colours(0.5)[0]
    assert half == pytest.approx(tuple(0.5 * c for c in ss.FLASHLIGHT_COLOUR))
    assert ss.flashlight_colours(4.0) == ss.flashlight_colours(1.0)
    light = ET.fromstring(ss.flashlight_sdf('m', 0.5)).find('model/link/light')
    assert [float(v) for v in light.find('diffuse').text.split()][:3] == pytest.approx(half)


def test_the_flashlights_light_has_a_name_of_its_own():
    """twin_scene dims it by its name (light_config), so not the model's."""
    sdf = ss.flashlight_sdf(ss.MODEL_PREFIX + ss.FLASHLIGHT_NAME)
    light = ET.fromstring(sdf).find('model/link/light')
    assert light.get('name') == ss.FLASHLIGHT_LIGHT
    assert ss.FLASHLIGHT_LIGHT != ss.MODEL_PREFIX + ss.FLASHLIGHT_NAME


def test_every_model_is_well_formed_sdf():
    scene = ss.load_scene(SCENES, 'block_stacking')
    light = ss.beacon(scene)
    sdfs = [ss.model_sdf(ss.MODEL_PREFIX + thing.name, thing, static=False)
            for thing in scene.platforms + scene.blocks]
    sdfs.append(ss.beacon_sdf(ss.MODEL_PREFIX + light.name, light))
    for sdf in sdfs:
        model = ET.fromstring(sdf).find('model')
        assert model.get('name').startswith(ss.MODEL_PREFIX)
        assert model.find('link/collision') is None          # nothing to bump


# --- decoration (2026-10-15, the space missions) -----------------------------------------

def decorated_scene(floor=TABLE, **extra):
    data = {'scene': {
        'label': 'Decorated',
        'platforms': [{'name': 'stand', 'shape': 'cylinder', 'radius': 0.02, 'height': PAD_TOP,
                       'xy': [0.2, 0.1], 'visible': False},
                      {'name': 'pad', 'shape': 'cylinder', 'radius': 0.035, 'height': PAD_TOP,
                       'xy': [0.2, -0.1]}],
        'blocks': [{'name': 'figure', 'size': [BLOCK] * 3, 'xy': [0.2, 0.1], 'visible': False,
                    'parts': [{'shape': 'sphere', 'radius': 0.01, 'xyz': [0, 0, 0.02]},
                              {'shape': 'cylinder', 'radius': 0.01, 'length': 0.03,
                               'rgba': [1, 0, 0, 1], 'glow': True}]}],
        'decor': [{'name': 'tower', 'xyz': [0.3, 0.0, 0.0], 'yaw': 1.0,
                   'parts': [{'shape': 'box', 'size': [0.01, 0.01, 0.2], 'xyz': [0, 0, 0.1]}]}],
        'ground': {'rgba': [0, 0, 0, 1], 'stars': 30, 'seed': 2},
        'sky': {'rgba': [0, 0, 0.01, 1], 'stars': 10},
        'goal': {'platform': 'pad', 'count': 1, 'ring': 'top'},
        **extra}}
    return ss.parse_scene('decorated', data, floor)


def test_decoration_is_parsed_and_the_sky_and_ground_become_decor():
    scene = decorated_scene()
    assert [d.name for d in scene.decor] == [ss.SKY_NAME, ss.GROUND_NAME, 'tower']
    sky, ground, tower = scene.decor
    assert len(sky.parts) == 5 + 10 and len(ground.parts) == 1 + 30
    assert tower.xyz == (0.3, 0.0, 0.0) and tower.yaw == 1.0
    figure = scene.blocks[0]
    assert not figure.visible and len(figure.parts) == 2
    # A part takes its owner's colour unless it says otherwise.
    assert figure.parts[0].rgba == figure.rgba and figure.parts[1].glow
    assert scene.goal.ring == 'top'


def test_decoration_changes_nothing_the_rules_do():
    """An undrawn block with parts is picked up, carried and placed like a cube."""
    p = Player(decorated_scene())
    assert p.block('figure').support == 'stand'
    p.move(0.2, 0.1, 0.05)
    p.grip()
    assert p.world.held is p.block('figure')
    p.move(0.2, -0.1, 0.15)
    p.release()
    p.wait(0.6)
    assert p.world.goal_met


def test_ground_stars_lie_outside_the_enclosure_and_never_change():
    scene = decorated_scene()
    ground = next(d for d in scene.decor if d.name == ss.GROUND_NAME)
    stars = ground.parts[1:]
    assert all(math.hypot(s.xyz[0], s.xyz[1]) >= ss.GROUND_STARS_FROM - 1e-9 for s in stars)
    assert all(s.glow and s.xyz[2] > ss.GROUND_TOP for s in stars)
    # Seeded: the same file draws the same sky every time.
    assert decorated_scene().decor == scene.decor


def test_bad_decoration_says_everything_wrong_with_it():
    with pytest.raises(ss.SceneError) as error:
        ss.parse_scene('bad', {'scene': {
            'blocks': [{'name': 'b', 'size': [BLOCK] * 3, 'xy': [0.2, 0], 'visible': 'no',
                        'parts': [{'shape': 'cone'}]}],
            'platforms': [{'name': 'p', 'size': [0.05] * 3, 'xy': [0.2, 0],
                           'parts': [{'shape': 'sphere', 'radius': 0.01, 'glow': 'yes'}]}],
            'decor': [{'name': 'empty'}, {'name': 'p', 'parts': [{'shape': 'box', 'size': [1, 1, 1]}]}],
            'ground': {'rgba': [0, 0, 0, 1], 'stars': 9999},
            'goal': {'platform': 'p', 'count': 1, 'ring': 'sideways'}}})
    problems = error.value.problems
    # b's visible; p's part's glow; 'empty' has no parts; p named twice;
    # the stars; the ring. b's cone is reported too, before visible stops it.
    assert len(problems) == 6, problems


def test_the_ring_sits_under_a_top_goals_edge_and_on_the_floor_otherwise():
    top = decorated_scene()
    lift = ss.beacon_ring_lift(top)
    assert lift == pytest.approx(PAD_TOP - ss.BEACON_RING_HEIGHT - 0.001)
    floor = decorated_scene(goal={'platform': 'pad', 'count': 1})
    assert ss.beacon_ring_lift(floor) == 0.0


@pytest.mark.parametrize('name', SCENE_NAMES)
def test_every_model_of_every_scene_is_well_formed_sdf(name):
    scene = ss.load_scene(SCENES, name)
    models = [(thing, ss.model_sdf(ss.MODEL_PREFIX + thing.name, thing, static=False))
              for thing in scene.platforms + scene.blocks]
    models += [(decor, ss.decor_sdf(ss.MODEL_PREFIX + decor.name, decor)) for decor in scene.decor]
    for model_name, light, lift in ss.beacons(scene):
        models.append((light, ss.beacon_sdf(ss.MODEL_PREFIX + model_name, light, lift)))
    for owner, sdf in models:
        model = ET.fromstring(sdf).find('model')
        assert model.find('link/collision') is None
        visuals = model.findall('link/visual')
        names = [v.get('name') for v in visuals]
        assert len(names) == len(set(names)), owner.name
        if isinstance(owner, ss.Thing) and not owner.name.startswith(ss.BEACON_NAME):
            assert ('visual' in names) == owner.visible, owner.name
            assert len(visuals) == len(owner.parts) + owner.visible, owner.name
        # Only an undrawn thing with no parts may draw nothing: a stand that
        # something floats on.
        hidden = isinstance(owner, ss.Thing) and not owner.visible and not owner.parts
        assert visuals or hidden, f'{owner.name} draws nothing'


def test_the_space_scenes_are_shipped():
    assert {'rocket_launch', 'astronaut_rescue', 'mars_sample'} <= set(SCENE_NAMES)
    # And the second set (2026-10-30).
    assert {'moon_base', 'station_resupply', 'comet_catcher', 'space_telescope',
            'planet_order'} <= set(SCENE_NAMES)


# --- a thing's printed tag (D-062) --------------------------------------------

def tagged_scene(tag_a=7, tag_pad=None):
    data = {'scene': {
        'label': 'Tagged',
        'platforms': [{'name': 'pad', 'shape': 'cylinder', 'radius': 0.035,
                       'height': PAD_TOP, 'xy': [0.2, -0.1]}],
        'blocks': [{'name': 'a', 'size': [BLOCK] * 3, 'xy': [0.2, 0.1], 'tag': tag_a},
                   {'name': 'b', 'size': [BLOCK] * 3, 'xy': [0.15, 0.0]}],
    }}
    if tag_pad is not None:
        data['scene']['platforms'][0]['tag'] = tag_pad
    return ss.parse_scene('tagged', data)


def test_a_thing_may_carry_a_tag_and_the_snapshot_passes_it_on():
    scene = tagged_scene(tag_a=7, tag_pad=499)
    assert {t.name: t.tag for t in scene.platforms + scene.blocks} == {
        'pad': 499, 'a': 7, 'b': ss.NO_TAG}
    shot = {t['name']: t['tag'] for t in ss.SceneWorld(scene, 0.0).snapshot()['things']}
    assert shot == {'pad': 499, 'a': 7, 'b': -1}


@pytest.mark.parametrize('bad', [0, 587, 7.0, True, 'seven'])
def test_a_tag_that_no_36h11_tag_carries_is_refused(bad):
    with pytest.raises(ss.SceneError, match='tag must be a whole number from 1 to 586'):
        tagged_scene(tag_a=bad)


def test_two_things_may_not_carry_one_tag():
    with pytest.raises(ss.SceneError, match='two things carry tag 7'):
        tagged_scene(tag_a=7, tag_pad=7)


def test_a_block_code_thing_and_a_recoloured_one_keep_their_tags():
    world = ss.SceneWorld(tagged_scene(tag_a=7), 0.0)
    world.recolour('a', (0.1, 0.2, 0.3, 1.0))
    added = world.add(KINDS['block'], None, (0.1, -0.15), '')
    shot = {t['name']: t['tag'] for t in world.snapshot()['things']}
    assert shot['a'] == 7 and shot[added.name] == ss.NO_TAG


# --- the floor (2026-11-30) -----------------------------------------------------
#
# The rules above are tested on a table at z 0 (TABLE). The scenes stand on
# the enclosure's floor, where joint 1 begins: these hold that, and that the
# rules play the same up there.

FLOOR = ENCLOSURE['enclosure']['ros__parameters']['interior_min'][2]


def test_the_floor_is_the_enclosures_and_scenes_stand_on_it():
    assert ss.enclosure_floor() == pytest.approx(FLOOR)
    assert FLOOR == pytest.approx(0.070)
    for name in SCENE_NAMES:
        scene = ss.load_scene(SCENES, name)
        assert scene.floor == pytest.approx(FLOOR), name
        assert all(p.z == pytest.approx(FLOOR) for p in scene.platforms), name
    # Block code's own scene, made with no file, too.
    assert ss.Scene(name='own', label='Own').floor == pytest.approx(FLOOR)


def test_a_scene_plays_the_same_on_the_raised_floor():
    """Every block, every tick, where it is on the table, FLOOR higher."""
    low, high = Player(small_scene(floor=TABLE)), Player(small_scene(floor=FLOOR))
    moves = [(0.2, 0.1, 0.3), (0.2, 0.1, 0.05), 'grip', (0.2, -0.1, 0.2), 'release',
             ('wait', 0.6), (0.2, -0.1, 0.09), 'grip', (0.35, 0.2, 0.2), 'release',
             ('wait', 0.6), ('wait', ss.RESPAWN_S + 0.2)]
    for move in moves:
        for player, lift in ((low, TABLE), (high, FLOOR)):
            if move == 'grip':
                player.grip()
            elif move == 'release':
                player.release()
            elif move[0] == 'wait':
                player.wait(move[1])
            else:
                player.move(move[0], move[1], move[2] + lift)
        for name in ('a', 'b'):
            a, b = low.block(name), high.block(name)
            assert (a.state, a.support) == (b.state, b.support), (move, name)
            assert centre(b) == pytest.approx(centre(a) + [0.0, 0.0, FLOOR]), (move, name)
    # And it did something worth comparing: b was carried off the edge of
    # everything, fell to the floor, and went back to its start.
    assert high.block('b').support == 'pad'


def test_a_block_let_go_over_nothing_lands_on_the_floor():
    p = Player(small_scene(floor=FLOOR))
    p.move(0.2, 0.1, FLOOR + 0.05)
    p.grip()
    p.move(0.32, 0.25, FLOOR + 0.15)
    p.release()
    p.wait(0.5)
    block = p.block('a')
    assert block.state == ss.ON_FLOOR
    assert block.bottom == pytest.approx(FLOOR)


def test_block_codes_heights_are_from_the_floor():
    w = _world()
    # Behind the arm, where Block Tower Training has nothing.
    on = w.add(KINDS['block'], None, (-0.2, -0.15), '')
    up = w.add(KINDS['block'], None, (-0.2, 0.0), 'red', z=0.10)
    stand = w.add(KINDS['stand'], None, (-0.2, 0.15), '', z=0.0)
    assert w.blocks[on.name].bottom == pytest.approx(FLOOR)
    assert w.blocks[on.name].state == ss.ON_FLOOR
    assert w.blocks[up.name].bottom == pytest.approx(FLOOR + 0.10)
    assert stand.z == pytest.approx(FLOOR)


def test_decor_ground_grid_and_lights_stand_on_the_floor():
    scene = decorated_scene(floor=FLOOR)
    decor = {d.name: d for d in scene.decor}
    assert decor['tower'].xyz == pytest.approx((0.3, 0.0, FLOOR))
    assert decor[ss.GROUND_NAME].xyz == pytest.approx((0.0, 0.0, FLOOR))
    assert decor[ss.SKY_NAME].xyz == pytest.approx((0.0, 0.0, FLOOR))
    looked = {d.name: d for d in ss.block_code_look(scene).decor}
    assert looked[ss.GRID_NAME].xyz == pytest.approx((0.0, 0.0, FLOOR))
    (_, light, _), = ss.beacons(scene)
    assert light.z == pytest.approx(FLOOR)
    w = ss.SceneWorld(scene)
    assert w.set_grid(True).xyz == pytest.approx((0.0, 0.0, FLOOR))
    changed = dict(w.set_background('moon'))
    assert all(d.xyz[2] == pytest.approx(FLOOR) for d in changed.values() if d), changed
    assert w.set_decor(ss.GROUND_NAME, ((0.5, 0.5, 0.5, 1.0), 0, 1)).xyz[2] == pytest.approx(FLOOR)
