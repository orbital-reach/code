"""
joint_highlight: the arm colored by joint in JOINT_EDIT, and nothing otherwise.

Run against the real myCobot 280 with the gripper and the wrist camera
fitted, which is what robot.launch.xml and sim_teleop.launch.xml build. The
properties worth pinning:

- outside JOINT_EDIT the arm looks exactly as it always has;
- every link is tinted by the chain joint that MOVES it, so the whole
  gripper and camera are joint6's color and the base is nobody's;
- the selected joint is marked at its real origin, with a ring that says
  which way it turns - which is the only thing telling joint1 from joint2,
  because they share an origin on this arm.
"""
import pathlib

from ament_index_python.packages import get_package_share_directory
from arm_teleop import joint_highlight as jh
from arm_teleop.cartesian_teleop import chain_joints
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
from visualization_msgs.msg import Marker
import xacro

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
PALETTE = pathlib.Path(__file__).resolve().parents[1] / 'config' / 'joint_colors.yaml'


@pytest.fixture(scope='module')
def robot():
    xml = xacro.process_file(
        str(SHARE / 'urdf' / 'arm.urdf.xacro'),
        mappings={'end_effector': 'adaptive_gripper',
                  'camera_mount': 'arducam_wrist'}).toxml()
    return URDF.from_xml_string(xml)


@pytest.fixture(scope='module')
def joints(robot):
    return [j for j in chain_joints(robot, 'base_link', 'tcp')
            if j.type in jh.MOVABLE]


@pytest.fixture(scope='module')
def palette():
    return jh.load_palette(PALETTE)


def _markers(robot, joints, palette, mode='JOINT_EDIT', selected='joint3'):
    return jh.build_markers(robot, joints, palette, mode, selected).markers


def _by_ns(markers, ns):
    return [m for m in markers if m.ns == ns]


# --- when it draws --------------------------------------------------------

@pytest.mark.parametrize('mode', ['CARTESIAN', 'HEAD', 'HOME', None])
def test_outside_joint_edit_it_only_clears(robot, joints, palette, mode):
    markers = _markers(robot, joints, palette, mode=mode)
    assert [m.action for m in markers] == [Marker.DELETEALL]


def test_every_picture_replaces_the_last_whole(robot, joints, palette):
    """DELETEALL first, so a latched late joiner sees only the current one."""
    markers = _markers(robot, joints, palette)
    assert markers[0].action == Marker.DELETEALL
    assert all(m.action == Marker.ADD for m in markers[1:])


# --- which link is whose --------------------------------------------------

def test_each_link_belongs_to_the_joint_that_moves_it(robot, joints):
    owners = jh.link_owners(robot, [j.name for j in joints])
    assert owners['base_link'] is None
    for i in range(6):
        assert owners[f'link{i + 1}'] == i


def test_the_gripper_and_camera_are_the_last_joints_color(robot, joints):
    owners = jh.link_owners(robot, [j.name for j in joints])
    for link in ('gripper_base', 'gripper_left_finger', 'gripper_right_finger',
                 'wrist_camera_link'):
        assert owners[link] == 5, link


def test_every_link_with_a_visual_is_tinted_except_the_base(robot, joints, palette):
    links = _by_ns(_markers(robot, joints, palette), 'links')
    tinted = {m.header.frame_id for m in links}
    visible = {link.name for link in robot.links if link.visuals}
    assert tinted == visible - {'base_link'}


def test_tints_are_meshes_without_their_own_materials(robot, joints, palette):
    for m in _by_ns(_markers(robot, joints, palette), 'links'):
        assert m.frame_locked
        if m.type == Marker.MESH_RESOURCE:
            assert not m.mesh_use_embedded_materials
            assert m.mesh_resource.startswith('package://')


def test_a_tint_is_a_little_bigger_than_its_link(robot):
    """Exactly the same size, and the two meshes z-fight."""
    checked = 0
    for link in robot.links:
        for visual in link.visuals or ():
            if type(visual.geometry).__name__ != 'Mesh':
                continue
            m = jh.visual_marker(link.name, visual, (1.0, 1.0, 1.0))
            own = visual.geometry.scale or [1.0, 1.0, 1.0]
            assert (m.scale.x, m.scale.y, m.scale.z) == pytest.approx(
                tuple(s * jh.GROW for s in own))
            checked += 1
    assert checked, 'no mesh visuals found - this test checked nothing'
    assert jh.GROW > 1.0


def test_marker_ids_are_unique(robot, joints, palette):
    keys = [(m.ns, m.id) for m in _markers(robot, joints, palette)[1:]]
    assert len(keys) == len(set(keys))


# --- colors ---------------------------------------------------------------

def test_the_selected_joints_links_are_full_color(robot, joints, palette):
    for m in _by_ns(_markers(robot, joints, palette, selected='joint3'), 'links'):
        if m.header.frame_id == 'link3':
            assert (m.color.r, m.color.g, m.color.b) == pytest.approx(palette[2])


def test_the_other_links_are_dimmed_but_keep_their_own_color(robot, joints, palette):
    for m in _by_ns(_markers(robot, joints, palette, selected='joint3'), 'links'):
        if m.header.frame_id == 'link1':
            assert (m.color.r, m.color.g, m.color.b) == pytest.approx(
                jh.dimmed(palette[0]))


def test_the_shipped_arm_has_no_two_joints_alike(joints, palette):
    colors = [jh.color_for(i, palette) for i in range(len(joints))]
    assert len(set(colors)) == len(joints)


def test_colors_wrap_for_a_longer_arm(palette):
    assert jh.color_for(len(palette), palette) == palette[0]


def test_a_bad_color_is_refused(tmp_path):
    bad = tmp_path / 'colors.yaml'
    bad.write_text("colors: ['orange']\n")
    with pytest.raises(ValueError):
        jh.load_palette(bad)


def test_an_empty_palette_is_refused(tmp_path):
    bad = tmp_path / 'colors.yaml'
    bad.write_text('colors: []\n')
    with pytest.raises(ValueError):
        jh.load_palette(bad)


# --- the selected joint ---------------------------------------------------

def test_the_selected_joint_gets_a_sphere_and_a_ring(robot, joints, palette):
    markers = _markers(robot, joints, palette, selected='joint4')
    (sphere,) = _by_ns(markers, 'selected_sphere')
    (ring,) = _by_ns(markers, 'selected_ring')
    joint4 = joints[3]
    for m in (sphere, ring):
        # In the PARENT link, at the joint origin, so it stays put while the
        # joint turns under it.
        assert m.header.frame_id == joint4.parent
        assert m.frame_locked
        assert (m.pose.position.x, m.pose.position.y, m.pose.position.z) == (
            pytest.approx(tuple(joint4.origin.xyz)))
    assert sphere.type == Marker.SPHERE
    assert 0.0 < sphere.color.a < 1.0
    assert ring.type == Marker.LINE_STRIP
    assert (ring.color.r, ring.color.g, ring.color.b) == pytest.approx(palette[3])


def test_the_sphere_clears_the_link_housing(robot, joints, palette):
    (sphere,) = _by_ns(_markers(robot, joints, palette), 'selected_sphere')
    assert sphere.scale.x > 0.05     # housings are ~40-50 mm across


def test_the_ring_goes_around_the_joints_axis(robot, joints, palette):
    for i, joint in enumerate(joints):
        (ring,) = _by_ns(_markers(robot, joints, palette, selected=joint.name),
                         'selected_ring')
        ax = joint.axis
        for p in ring.points:
            along = p.x * ax[0] + p.y * ax[1] + p.z * ax[2]
            assert along == pytest.approx(0.0, abs=1e-9)
            assert (p.x ** 2 + p.y ** 2 + p.z ** 2) ** 0.5 == pytest.approx(
                jh.RING_RADIUS)
        # Closed: a LINE_STRIP that did not come back would leave a gap.
        first, last = ring.points[0], ring.points[-1]
        assert (first.x, first.y, first.z) == pytest.approx((last.x, last.y, last.z))


def test_joint1_and_joint2_are_told_apart_by_their_rings(robot, joints, palette):
    """
    They share an origin on this arm, so the sphere alone cannot.

    Compared in base_link at the zero pose. In each marker's OWN frame the
    two rings are the same circle - both joints turn about their local z -
    and what differs is how that frame sits in the world, which is exactly
    what an operator looking at RViz sees.
    """
    def normal_in_base(index):
        frame = kdl.Frame()
        for joint in joints[:index + 1]:
            frame = frame * kdl.Frame(kdl.Rotation.RPY(*joint.origin.rpy),
                                      kdl.Vector(*joint.origin.xyz))
        normal = frame.M * kdl.Vector(*joints[index].axis)
        return frame.p, normal

    origin1, normal1 = normal_in_base(0)
    origin2, normal2 = normal_in_base(1)
    assert (origin1 - origin2).Norm() == pytest.approx(0.0, abs=1e-6)
    assert abs(kdl.dot(normal1, normal2)) < 0.5, 'the two rings look alike'


def test_an_unknown_selection_tints_but_marks_nothing(robot, joints, palette):
    markers = _markers(robot, joints, palette, selected='gripper_joint')
    assert _by_ns(markers, 'links')
    assert not _by_ns(markers, 'selected_sphere')
    assert not _by_ns(markers, 'selected_ring')
