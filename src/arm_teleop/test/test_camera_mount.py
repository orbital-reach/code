"""
Pin the wrist camera mount's description.

Unlike the grippers, there is no vendor CAD to check this against - the
bracket does not exist yet and every number in
config/camera_mounts/arducam_wrist.yaml is a design intent. So these tests
check the things that stay true whatever the bracket turns out to measure:

  - fitting the mount moves the end effector out by the plate's thickness
    along the tool axis and turns it by mount_yaw about that axis - and does
    nothing else;
  - with camera_mount:=none the robot is the one that was there before the
    mount existed, link for link and joint for joint. This is the guard that
    lets the mount default to none in arm.urdf.xacro and stay invisible to
    MoveIt and to the gripper tests;
  - the lens points where the tool is heading, the grasp point is in view,
    and the gripper stays out of the top half of the picture;
  - at the arm's start pose the camera is on TOP of the wrist and the
    picture is the right way up - which it was not, at first;
  - camera_optical_frame is the REP-103 frame, because getting that wrong is a
    silent 90-degree error in anything that projects a pixel into 3D rather
    than a crash;
  - the enclosure guard can see the new links (primitive collisions, not
    meshes - LinkHull drops meshes silently);
  - the arm can still lift its rated payload with the camera's mass on the
    wrist.
"""
import os
import pathlib
import tempfile
import xml.etree.ElementTree as ET

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain, LinkHull
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
JOINTS = ['joint%d' % i for i in range(1, 7)]

# The shipped home pose, as test_head_mode.py uses it.
HOME = [0.0, 0.11, -2.02, 1.00, -0.10, -0.10]

# The pose the arm actually starts in, which is the pose "on top" and "the
# right way up" mean anything at. Read from the shipped file, not restated.
START = [yaml.safe_load(
    (SHARE / 'config' / 'mycobot_280' / 'initial_positions.yaml')
    .read_text())['initial_positions']['joint%d' % i] for i in range(1, 7)]
WORLD_UP = np.array([0.0, 0.0, 1.0])

# Effort ceilings from mycobot_280_macro.xacro's effort_table. Restated rather
# than parsed because the point is to catch a change to either one: if the
# macro's ceilings move, this list should be looked at too.
CEILING = {'joint1': 1.5, 'joint2': 2.0, 'joint3': 1.5, 'joint4': 1.0,
           'joint5': 0.8, 'joint6': 0.5}

# What the arm's 250 g rating leaves once the adaptive gripper is on, as the
# effort table in mycobot_280_macro.xacro reasons about it.
RATED_PAYLOAD = 0.140

G = np.array([0.0, 0.0, -9.80665])


@pytest.fixture(scope='module')
def cfg():
    return yaml.safe_load(
        (SHARE / 'config' / 'camera_mounts' / 'arducam_wrist.yaml')
        .read_text())['arducam_wrist']


def _expand(**extra):
    return xacro.process_file(
        str(SHARE / 'urdf' / 'arm.urdf.xacro'),
        mappings={'robot_model': 'mycobot_280', **extra}).toxml()


def _robot(**extra):
    return URDF.from_xml_string(_expand(**extra))


@pytest.fixture(scope='module')
def bare():
    return _robot(end_effector='adaptive_gripper', camera_mount='none')


@pytest.fixture(scope='module')
def mounted():
    return _robot(end_effector='adaptive_gripper', camera_mount='arducam_wrist')


def _frame(robot, tip, q=HOME, base='base_link'):
    """World pose of `tip` at joint vector q."""
    chain, _, _, _ = build_chain(robot, base, tip)
    jq = kdl.JntArray(chain.getNrOfJoints())
    for i in range(chain.getNrOfJoints()):
        jq[i] = q[i]
    out = kdl.Frame()
    kdl.ChainFkSolverPos_recursive(chain).JntToCart(jq, out)
    return out


def _p(frame):
    return np.array([frame.p[i] for i in range(3)])


def _R(frame):
    return np.array([[frame.M[i, j] for j in range(3)] for i in range(3)])


# --------------------------------------------------------------- the chain

def test_camera_mount_none_is_the_robot_that_was_there_before(bare):
    """
    The mount defaults to none precisely so it changes nothing by default.

    MoveIt builds its description through MoveItConfigsBuilder with no xacro
    mappings, so it gets whatever arm.urdf.xacro defaults to; and the gripper
    tests assert absolute link counts and tcp positions. If this ever fails,
    both of those are being changed underneath their owners.
    """
    names = {link.name for link in bare.links}
    assert 'wrist_camera_link' not in names
    assert 'wrist_camera_mount_base' not in names
    assert 'tool_flange' not in names
    # The gripper still hangs directly off link6.
    mount = next(j for j in bare.joints if j.name == 'gripper_mount_joint')
    assert mount.parent == 'link6'


def test_fitting_the_mount_adds_exactly_four_links(bare, mounted):
    before = {link.name for link in bare.links}
    after = {link.name for link in mounted.links}
    assert after - before == {'wrist_camera_mount_base', 'tool_flange',
                              'wrist_camera_link', 'wrist_optical_frame'}


def test_the_gripper_reparents_onto_the_tool_flange(mounted):
    mount = next(j for j in mounted.joints if j.name == 'gripper_mount_joint')
    assert mount.parent == 'tool_flange'


def _in(robot, parent, child):
    """Pose of `child` in `parent`'s frame. Both on one chain, no joints between."""
    return _frame(robot, child, q=[], base=parent)


@pytest.mark.parametrize('end_effector', ['adaptive_gripper', 'flexible_gripper'])
def test_the_bracket_moves_the_tool_out_by_the_plate_and_nothing_else(end_effector, cfg):
    """
    The only thing fitting the bracket is allowed to do to a gripper.

    A spacer has thickness, so the tcp moves out along link6 +z. It does not
    turn it: each gripper's mount_yaw is its turn on link6 on the real arm,
    which has no bracket, and arm.urdf.xacro takes the bracket's own turn
    off (the flexible gripper's since 2026-10-20, the adaptive gripper's
    since D-063, which until then swung round with the bracket). Anything
    else (a sideways shift, a tilt, a turn) would mean a pose had leaked
    into the mount, and every Cartesian target would inherit it.
    """
    before = _in(_robot(end_effector=end_effector, camera_mount='none'), 'link6', 'tcp')
    after = _in(_robot(end_effector=end_effector, camera_mount='arducam_wrist'),
                'link6', 'tcp')
    expected = _p(before) + np.array([0.0, 0.0, cfg['plate_thickness']])
    assert np.allclose(_p(after), expected, atol=1e-12), (
        'tcp is at %s in link6, expected %s' % (_p(after), expected))
    assert np.allclose(_R(after), _R(before), atol=1e-12), (
        'the mount did more to the tool than move it out along link6 +z')


def test_the_offsets_are_the_yaml_numbers_and_nothing_else(mounted, cfg):
    """
    Why plate_thickness: 0.0 and mount_yaw: 0.0 degenerate to a pure branch.

    Checked structurally rather than by rebuilding with a stubbed YAML: the
    two joints that position everything carry the YAML's numbers verbatim and
    no hidden constant. Asserting the structure beats mutating a shipped
    config file inside a test.
    """
    joints = {j.name: j for j in mounted.joints}
    yaw = cfg['mount_yaw']

    flange = joints['tool_flange_joint']
    assert flange.parent == 'link6'
    assert list(flange.origin.xyz) == [0, 0, cfg['plate_thickness']]
    assert list(flange.origin.rpy) == [0, 0, yaw]

    # The SAME yaw on both, or the lens is aimed at where the gripper is not,
    # plus the gripper's own turn on tool_flange, which the camera follows
    # (test_the_camera_turns_with_the_gripper).
    base = joints['wrist_camera_mount_joint']
    assert base.parent == 'link6'
    assert list(base.origin.xyz) == [0, 0, cfg['flange_offset']]
    tool_turn = joints['gripper_mount_joint'].origin.rpy[2]
    assert list(base.origin.rpy[:2]) == [0, 0]
    assert base.origin.rpy[2] == pytest.approx(yaw + tool_turn, abs=1e-12)

    # And the gripper still contributes its own measured flange-face offset on
    # top, unchanged - the reason tool_flange is a shifted link6 rather than
    # the plate's top face.
    gripper = yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / 'adaptive_gripper.yaml')
        .read_text())['adaptive_gripper']
    assert joints['gripper_mount_joint'].origin.xyz[2] == gripper['mount_offset']


# --------------------------------------------------------------- the camera

def _pixel(cfg, cam, world_point):
    """Project a world point through the simulated camera: (u, v, depth)."""
    width, height = cfg['sensor']['width'], cfg['sensor']['height']
    fx = (width / 2.0) / np.tan(cfg['sensor']['hfov'] / 2.0)
    forward, left, up = _R(cam).T @ (world_point - _p(cam))
    # camera_link is x forward, y LEFT, z up - so image-right is -y.
    return (width / 2.0 - fx * left / forward,
            height / 2.0 - fx * up / forward, forward)


def test_the_lens_points_at_the_aim_point(mounted, cfg):
    """
    The derived tilt really does put aim_point on the optical axis.

    aim_point is in camera_mount_base; the check is done in the world, so it
    also catches a mount_yaw that turned the camera but not the aim.
    """
    cam = _frame(mounted, 'wrist_camera_link')
    base = _frame(mounted, 'wrist_camera_mount_base')
    aim = _p(base * kdl.Frame(kdl.Vector(*cfg['aim_point'])))
    to_aim = aim - _p(cam)

    miss = np.linalg.norm(np.cross(_R(cam)[:, 0], to_aim))
    assert to_aim @ _R(cam)[:, 0] > 0, 'aim_point is behind the lens'
    assert miss < 1e-9, 'optical axis misses aim_point by %.3g m' % miss


def test_the_grasp_point_is_in_view_in_the_lower_third(mounted, cfg):
    """
    The jaws are in view to line up a grasp, without owning the picture.

    Projected through the same pinhole Gazebo builds from hfov and width
    (checked against the live camera_info: fx = fy = 265.23, cx = 160,
    cy = 120 at 320x240). Measured 2026-09-16: the tcp lands at about
    (161, 188). The middle of the picture is where the tool is heading.
    """
    width, height = cfg['sensor']['width'], cfg['sensor']['height']
    u, v, depth = _pixel(cfg, _frame(mounted, 'wrist_camera_link'),
                         _p(_frame(mounted, 'tcp')))

    assert depth > cfg['sensor']['near'], 'the grasp point is clipped away'
    assert abs(u - width / 2.0) < 0.05 * width, 'grasp point at u=%.0f' % u
    assert 2.0 * height / 3.0 < v < 0.95 * height, (
        'grasp point at v=%.0f, not in the lower third' % v)


@pytest.mark.parametrize('end_effector', ['adaptive_gripper', 'flexible_gripper'])
def test_the_camera_turns_with_the_gripper(end_effector):
    """
    No angle between the picture and the jaws, whichever gripper is fitted.

    A gripper fitted turned on tool_flange turns away from the camera unless
    the camera follows. The flexible gripper sits 45 deg round on it, and
    the camera did not follow: the twin's wrist view sat 45.0 deg off its
    jaws (measured 2026-10-15, and the user asked for it gone).
    arm.urdf.xacro now hands the gripper's turn on tool_flange (ee_yaw) to
    the camera's joint as tool_yaw.
    """
    robot = _robot(end_effector=end_effector, camera_mount='arducam_wrist')
    camera = _R(_in(robot, 'link6', 'wrist_camera_mount_base'))
    gripper = _R(_in(robot, 'link6', 'gripper_base'))
    turn = camera.T @ gripper
    off = np.degrees(np.arctan2(turn[1, 0], turn[0, 0]))
    assert np.allclose(turn, np.eye(3), atol=1e-9), (
        'the gripper is turned %.1f deg from the camera' % off)


def test_the_bracket_does_not_turn_the_flexible_gripper():
    """
    The twin has the flexible gripper the way the real arm does.

    Its mount_yaw is a turn on link6, from the real arm, which has no
    bracket; the twin wears the bracket only for its wrist view. Until
    2026-10-20 the bracket's half turn was added on top, and the twin's
    gripper sat 180 deg from the station's. Out by the plate, yes; turned,
    no.
    """
    station = _robot(end_effector='flexible_gripper', camera_mount='none')
    twin = _robot(end_effector='flexible_gripper', camera_mount='arducam_wrist')
    assert np.allclose(_R(_in(twin, 'link6', 'gripper_base')),
                       _R(_in(station, 'link6', 'gripper_base')), atol=1e-9)


def test_the_flexible_grippers_grasp_point_is_in_view_in_the_lower_third(cfg):
    """
    The adaptive gripper's rule, kept with the flexible gripper on.

    Turning the camera with the gripper moves it round the wrist, so this is
    checked again rather than assumed. Measured 2026-10-15: the tcp lands at
    about (160, 207) of 320x240, where the adaptive gripper's is (161, 188).
    """
    robot = _robot(end_effector='flexible_gripper', camera_mount='arducam_wrist')
    width, height = cfg['sensor']['width'], cfg['sensor']['height']
    u, v, depth = _pixel(cfg, _frame(robot, 'wrist_camera_link'),
                         _p(_frame(robot, 'tcp')))
    assert depth > cfg['sensor']['near'], 'the grasp point is clipped away'
    assert abs(u - width / 2.0) < 0.05 * width, 'grasp point at u=%.0f' % u
    assert 2.0 * height / 3.0 < v < 0.95 * height, (
        'grasp point at v=%.0f, not in the lower third' % v)


def test_the_gripper_stays_out_of_the_top_half_of_the_picture(mounted, cfg):
    """
    The picture is for the scene, not for the gripper.

    The first aim - straight at the grasp point - put the gripper's linkage
    and housing across ~57% of the frame once Gazebo could render them. This
    projects every corner of every gripper collision box (jaws fully open, the
    widest they get) and requires none that is in front of the near clip to
    land in the top half of the image. Box corners over-state the real
    meshes, so passing here is conservative.
    """
    width, height = cfg['sensor']['width'], cfg['sensor']['height']
    jaws = yaml.safe_load(
        (SHARE / 'config' / 'end_effectors' / 'adaptive_gripper.yaml')
        .read_text())['adaptive_gripper']['open']
    pose = _link_poses(mounted, START, extra={'gripper_joint': jaws})
    cam = pose['wrist_camera_link']

    offenders = []
    for link in mounted.links:
        if not link.name.startswith('gripper_'):
            continue
        for col in link.collisions or []:
            size = np.array(col.geometry.size)
            centre = np.array(col.origin.xyz if col.origin else [0, 0, 0])
            for signs in np.array(np.meshgrid(*[[-0.5, 0.5]] * 3)).T.reshape(-1, 3):
                corner = pose[link.name] * kdl.Vector(*(centre + size * signs))
                u, v, depth = _pixel(cfg, cam, np.array(list(corner)))
                if depth > cfg['sensor']['near'] and 0 <= u < width and v < height / 2.0:
                    offenders.append((link.name, round(u), round(v)))
    assert not offenders, 'gripper in the top half of the picture: %s' % offenders


def test_the_camera_is_on_top_and_the_picture_is_upright_at_the_start_pose():
    """
    The brief was a camera on TOP of the arm, and the first version was not.

    With the camera on the mount's +y and no mount_yaw, world-up at the start
    pose is link6 -y: the camera hung under the wrist and the picture came out
    upside down (image-up . world-up = -0.79). Two checks, because either can
    fail alone: the lens sits above the tool axis, and the picture's horizon
    is level with sky at the top. The camera looks steeply down, so image-up
    cannot point straight up; it only has to not point down.

    The bracket's own geometry, so on the bare flange. A gripper turns the
    camera with it (test_the_camera_turns_with_the_gripper): both are fitted
    45 deg round on the bracket, and with either the picture's horizon is
    rolled 54.9 deg at this pose, by FK on 2026-11-06 (-1.4 bare). The
    adaptive gripper was the tool here until D-063 fitted it as the
    flexible one is.
    """
    pose = _link_poses(_robot(end_effector='none', camera_mount='arducam_wrist'), START)
    cam, tcp = pose['wrist_camera_link'], pose['tcp']
    axis = _R(pose['link6'])[:, 2]
    offset = _p(cam) - _p(tcp)
    beside = offset - (offset @ axis) * axis        # off the tool axis only

    assert beside @ WORLD_UP > 0, 'the camera is under the wrist'
    image_up, image_left = _R(cam)[:, 2], _R(cam)[:, 1]
    assert image_up @ WORLD_UP > 0, 'the picture is upside down'
    roll = np.degrees(np.arctan2(image_left @ WORLD_UP, image_up @ WORLD_UP))
    assert abs(roll) < 10.0, 'the horizon is rolled %.1f deg' % roll


def test_the_optical_frame_is_rep_103(mounted):
    """
    +z forward, +x right, +y down, relative to camera_link's +x forward.

    Getting this wrong does not crash anything. It silently rotates every
    pixel-to-3D projection by 90 degrees, which surfaces much later as a bad
    extrinsic that nobody can find.
    """
    link = _R(_frame(mounted, 'wrist_camera_link'))
    opt = _R(_frame(mounted, 'wrist_optical_frame'))

    assert np.allclose(opt[:, 2], link[:, 0], atol=1e-12)   # optical z = fwd
    assert np.allclose(opt[:, 0], -link[:, 1], atol=1e-12)  # optical x = right
    assert np.allclose(opt[:, 1], -link[:, 2], atol=1e-12)  # optical y = down
    assert np.allclose(_p(_frame(mounted, 'wrist_optical_frame')),
                       _p(_frame(mounted, 'wrist_camera_link')), atol=1e-12)


def test_the_camera_does_not_occupy_the_same_space_as_the_gripper(cfg):
    """
    Keep the camera board clear of the fingers.

    The tightest clearance in the YAML, and the first thing to check on the
    real bracket. The board hangs out at +y; the adaptive gripper's fingers
    reach up to about +18.5 mm on the same side. 17.5 mm of clearance at the
    shipped numbers.
    """
    board_y = cfg['camera_xyz'][1] + cfg['board_box_min'][2]
    assert board_y > 0.0185, (
        'the camera board reaches y=%.4f, into the fingers' % board_y)


# ----------------------------------------------------------------- the rest

def test_the_guard_can_see_the_new_links(bare, mounted):
    """
    The enclosure guard must cover the camera, not skip it.

    LinkHull understands Box, Cylinder and Sphere and drops mesh collisions
    into `skipped` with only a warning. A mesh here would mean the camera
    could be driven through a wall with the enclosure guard on.
    """
    hull = LinkHull(mounted, 'base_link', 'tcp')
    assert not hull.skipped
    assert 'wrist_camera_mount_base' in hull.names
    assert 'wrist_camera_link' in hull.names
    assert set(LinkHull(bare, 'base_link', 'tcp').names) < set(hull.names)


def test_a_misspelt_camera_mount_aborts_rather_than_building_something():
    """
    A typo must fail loudly, not quietly build a robot with no camera.

    The same trap robot_model and end_effector use. Without it, a misspelling
    produces no camera and no complaint, which looks exactly like a dead
    sensor or a broken bridge and costs an afternoon to tell apart.
    """
    with pytest.raises(Exception):
        _expand(end_effector='adaptive_gripper', camera_mount='arducam_wirst')


def _link_poses(robot, q, extra=None):
    """
    World pose of every link, by walking the joint tree once.

    Deliberately not build_chain per link: that is a chain per link per joint
    per sample, and it cannot reach the off-chain mimic links at all - the
    far jaw would drop out of the mass budget silently, which is exactly the
    kind of quiet omission that makes a torque number look comfortable.
    """
    qmap = dict(zip(JOINTS, q), **(extra or {}))
    children = {}
    for j in robot.joints:
        children.setdefault(j.parent, []).append(j)

    pose = {'base_link': kdl.Frame()}
    stack = ['base_link']
    while stack:
        parent = stack.pop()
        for j in children.get(parent, []):
            origin = j.origin
            xyz = origin.xyz if origin and origin.xyz else [0, 0, 0]
            rpy = origin.rpy if origin and origin.rpy else [0, 0, 0]
            f = kdl.Frame(kdl.Rotation.RPY(*rpy), kdl.Vector(*xyz))
            if j.type in ('revolute', 'continuous'):
                if j.name in qmap:
                    angle = qmap[j.name]
                elif j.mimic is not None:
                    angle = ((j.mimic.multiplier or 1.0)
                             * qmap.get(j.mimic.joint, 0.0)
                             + (j.mimic.offset or 0.0))
                else:
                    angle = 0.0          # the gripper's own commanded joint
                f = f * kdl.Frame(
                    kdl.Rotation.Rot(kdl.Vector(*(j.axis or [0, 0, 1])), angle))
            pose[j.child] = pose[parent] * f
            stack.append(j.child)
    return pose


def _worst_case_torque(robot, samples, payload, seed=11):
    """Worst static gravity torque per joint over random in-limit poses."""
    jd = {j.name: j for j in robot.joints}
    lo = np.array([jd[j].limit.lower for j in JOINTS])
    hi = np.array([jd[j].limit.upper for j in JOINTS])

    children = {}
    for j in robot.joints:
        children.setdefault(j.parent, []).append(j.child)

    def subtree(root):
        out, stack = set(), [root]
        while stack:
            n = stack.pop()
            if n not in out:
                out.add(n)
                stack.extend(children.get(n, []))
        return out

    below = {j: subtree(jd[j].child) for j in JOINTS}
    rng = np.random.default_rng(seed)
    worst = {j: 0.0 for j in JOINTS}

    for _ in range(samples):
        pose = _link_poses(robot, lo + (hi - lo) * rng.random(6))
        masses = []
        for link in robot.links:
            inert = link.inertial
            if inert is None or not inert.mass or link.name not in pose:
                continue
            com = (inert.origin.xyz if inert.origin and inert.origin.xyz
                   else [0, 0, 0])
            masses.append((link.name,
                           _p(pose[link.name] * kdl.Frame(kdl.Vector(*com))),
                           inert.mass))
        if payload:
            masses.append(('tcp', _p(pose['tcp']), payload))

        for name in JOINTS:
            f = pose[jd[name].child]
            axis = _R(f) @ np.array(jd[name].axis or [0, 0, 1])
            origin = _p(f)
            tau = np.zeros(3)
            for link_name, com, mass in masses:
                if link_name in below[name]:
                    tau = tau + np.cross(com - origin, mass * G)
            worst[name] = max(worst[name], abs(float(axis @ tau)))
    return worst


def test_the_arm_still_lifts_its_rated_payload_with_the_camera_on(mounted):
    """
    The camera's mass is not free: it hangs off the wrist all the time.

    Re-derived the same way mycobot_280_macro.xacro's effort_table was, and
    the comment there carries the resulting numbers. joint2 binds, as it does
    without the camera - the margin shrinks from about 16% to about 11%, which
    is worth knowing before hanging anything else off the end.

    Few samples and a fixed seed deliberately: this is a regression guard, not
    the derivation. The real table was sampled far harder offline.
    """
    worst = _worst_case_torque(mounted, samples=400, payload=RATED_PAYLOAD)
    for joint, ceiling in CEILING.items():
        assert worst[joint] < ceiling, (
            '%s needs %.3f N.m of a %.3f N.m ceiling' %
            (joint, worst[joint], ceiling))


# --- instantiating the mount more than once --------------------------------

def _expand_macro(instances):
    """
    Expand the bracket macro on its own, once per (id, with_flange) pair.

    Standalone rather than through arm.urdf.xacro because that file mounts
    exactly one camera, and the thing under test is what happens when the
    macro is used twice - which is the whole reason it takes an id.
    """
    body = '\n'.join(
        f'<xacro:arducam_wrist parent="link6" id="{camera_id}"'
        f' with_flange="{str(flange).lower()}"/>'
        for camera_id, flange in instances)
    doc = (
        '<?xml version="1.0"?>\n'
        '<robot name="t" xmlns:xacro="http://www.ros.org/wiki/xacro">\n'
        '  <link name="link6"/>\n'
        '  <xacro:include filename="$(find arm_description)/urdf/inc/'
        'inertials.xacro"/>\n'
        '  <xacro:include filename="$(find arm_description)/urdf/'
        'camera_mounts/arducam_wrist_macro.xacro"/>\n'
        f'{body}\n</robot>\n')
    with tempfile.NamedTemporaryFile('w', suffix='.xacro', delete=False) as handle:
        handle.write(doc)
        path = handle.name
    try:
        return xacro.process_file(path).toxml()
    finally:
        os.unlink(path)


def _names(xml):
    root = ET.fromstring(xml)
    return ([link.get('name') for link in root.findall('link')],
            [joint.get('name') for joint in root.findall('joint')])


def test_the_default_id_names_every_frame_after_the_camera():
    """
    The default id is `wrist`, and every name is derived from it.

    That is what makes docs/station-contracts.md section 5's
    `<id>_optical_frame` true of this camera as well as the enclosure ones.
    It was `prefix`, defaulting to empty, until 2026-09-29 - which left the
    wrist as the only camera whose frame could not be derived from its id,
    and so the only one whose camera_info disagreed with registry.py.
    """
    links, joints = _names(_expand_macro([('wrist', True)]))
    assert 'wrist_camera_link' in links
    assert 'wrist_optical_frame' in links
    assert 'wrist_camera_mount_base' in links
    assert 'tool_flange' in links
    assert 'wrist_camera_joint' in joints
    # The old unprefixed names are gone, not merely joined.
    assert 'camera_link' not in links
    assert 'camera_optical_frame' not in links


def test_a_second_instance_collides_on_nothing():
    """The point of the parameter: two brackets on one robot."""
    links, joints = _names(_expand_macro([('wrist', True), ('overhead', False)]))
    assert len(links) == len(set(links)), 'duplicate link name'
    assert len(joints) == len(set(joints)), 'duplicate joint name'
    assert 'overhead_camera_link' in links
    assert 'overhead_optical_frame' in links
    assert 'wrist_camera_link' in links


def test_a_second_instance_adds_no_second_tool_flange():
    """
    tool_flange is the ARM's tool seam, not the camera's.

    There is exactly one, arm.urdf.xacro builds the gripper's parent from that
    literal string, and a second one would be a second thing claiming to be
    where the end effector bolts on.
    """
    links, _ = _names(_expand_macro([('wrist', True), ('overhead', False)]))
    assert links.count('tool_flange') == 1
    assert 'overhead_tool_flange' not in links


def test_a_camera_only_instance_has_no_flange_at_all():
    links, joints = _names(_expand_macro([('side', False)]))
    assert 'tool_flange' not in links
    assert 'tool_flange_joint' not in joints
    assert 'side_camera_link' in links
