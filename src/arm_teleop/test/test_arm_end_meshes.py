"""
Hold the real arm's printed end, as drawn, to its description (2026-11-28).

scripts/arm_end_from_solidworks.py writes meshes/arm_end/ from the
operator's SolidWorks assembly, each placed by the YAMLs' frames. Nothing
re-reads the CAD here (it is not in the repository); what is held is that
the meshes and the frames, boxes and PARK poses agree:

  - each mesh sits where its link's frame says: the camera's lens top at
    wrist_camera_link, the C1 and the post from the bottom of their body's
    box to its top, their stacks from the pins' collar up to them;
  - teleop's guard drops meshes, so every drawn part is inside one of its
    link's boxes, but for the LEGO pins above the plate (inside whatever
    tool is on them);
  - with the plate fitted, as on the real arm, PARK keeps the tool 10 mm off
    the table all the way down from HOME, for every tool. The plate itself it
    does NOT, by the boxes: the operator takes the poses as they are, held
    as a strict xfail so a change to either is seen (docs/arm-end.md s4).
"""
import pathlib
import struct

from ament_index_python.packages import get_package_share_directory
from arm_teleop.cartesian_teleop import build_chain, LinkHull
import numpy as np
import PyKDL as kdl
import pytest
from urdf_parser_py.urdf import URDF
import xacro
import yaml

SHARE = pathlib.Path(get_package_share_directory('arm_description'))
SRC = pathlib.Path(__file__).resolve().parents[2]
CONFIG = SHARE / 'config'
PLATE = yaml.safe_load((CONFIG / 'camera_mounts' / 'arducam_flange.yaml')
                       .read_text())['arducam_flange']
LIDAR = yaml.safe_load((CONFIG / 'lidar_mounts' / 'rplidar_c1.yaml').read_text())['rplidar_c1']
MAGNET = yaml.safe_load((CONFIG / 'magnet_mounts' / 'adafruit_3872.yaml')
                        .read_text())['adafruit_3872']
REAL_ARM = yaml.safe_load(
    (SRC / 'arm_hardware' / 'config' / 'mycobot_teleop.yaml').read_text()
)['cartesian_teleop']['ros__parameters']
TABLE_CLEARANCE = 0.010   # as for every tool's own PARK test
DRAWN = 0.0005            # how far a mesh may sit off where its frame says

# TOOL -> (its description args, its PARK key, the links that are the tool)
TOOLS = {
    'flexible_gripper': ({'end_effector': 'flexible_gripper'},
                         'park_positions_flexible_gripper', ('gripper',)),
    'adaptive_gripper': ({'end_effector': 'adaptive_gripper'},
                         'park_positions_adaptive_gripper', ('gripper',)),
    'lidar': ({'end_effector': 'none', 'lidar_mount': 'rplidar_c1'},
              'park_positions_lidar', ('lidar_body',)),
    'magnet': ({'end_effector': 'none', 'magnet_mount': 'adafruit_3872'},
               'park_positions_magnet', ('magnet_body',)),
}


def _robot(**args):
    return URDF.from_xml_string(xacro.process_file(
        str(SHARE / 'urdf' / 'arm.urdf.xacro'),
        mappings={'robot_model': 'mycobot_280', 'camera_mount': 'none', **args}).toxml())


@pytest.fixture(scope='module')
def real():
    """{tool: the real arm's description with it on: the plate is fitted}."""
    return {tool: _robot(wrist_camera='arducam_flange', **args)
            for tool, (args, _, _) in TOOLS.items()}


def _stl(name):
    """Return a binary STL's vertices, (n, 3), in metres."""
    data = (SHARE / 'meshes' / 'arm_end' / name).read_bytes()
    (n,) = struct.unpack_from('<I', data, 80)
    assert len(data) == 84 + 50 * n, name
    rec = np.frombuffer(data, dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')],
                        count=n, offset=84)
    return rec['v'].reshape(-1, 3).astype(float)


def _link(robot, name):
    return next(link for link in robot.links if link.name == name)


def _rotation(rpy):
    m = kdl.Rotation.RPY(*rpy)
    return np.array([[m[i, j] for j in range(3)] for i in range(3)])


def _inside_a_box(link, points, slack):
    """Which of `points` (in the link's frame) are inside one of its boxes or cylinders."""
    inside = np.zeros(len(points), dtype=bool)
    for c in link.collisions:
        local = (points - np.array(c.origin.xyz)) @ _rotation(c.origin.rpy)
        if hasattr(c.geometry, 'length'):           # a cylinder, along its z
            inside |= ((np.hypot(local[:, 0], local[:, 1]) <= c.geometry.radius + slack)
                       & (np.abs(local[:, 2]) <= c.geometry.length / 2 + slack))
        else:
            inside |= np.all(np.abs(local) <= np.array(c.geometry.size) / 2 + slack, axis=1)
    return inside


# --- every mesh is a real one, and every visual names one -----------------------

@pytest.mark.parametrize('name', ['plate.stl', 'flashlight.stl', 'camera.stl',
                                  'rplidar_c1.stl', 'lidar_mount.stl',
                                  'magnet.stl', 'magnet_mount.stl'])
def test_each_mesh_is_a_binary_stl_of_finite_points(name):
    v = _stl(name)
    assert len(v) >= 3 * 100
    assert np.isfinite(v).all()


def test_every_arm_end_visual_names_a_mesh_that_is_there(real):
    named = {v.geometry.filename for robot in real.values() for link in robot.links
             for v in link.visuals if hasattr(v.geometry, 'filename')
             and '/arm_end/' in v.geometry.filename}
    assert len(named) == 7
    for filename in named:
        assert filename.startswith('package://arm_description/meshes/arm_end/')
        assert (SHARE / 'meshes' / 'arm_end' / filename.rsplit('/', 1)[1]).is_file()


# --- each sits where its frame says ----------------------------------------------

def test_the_cameras_lens_top_is_at_its_frame_and_the_board_behind_it():
    v = _stl('camera.stl')
    assert v[:, 0].max() == pytest.approx(0.0, abs=DRAWN)
    lens = v[v[:, 0] > -0.004]
    centre = (lens[:, 1:].min(0) + lens[:, 1:].max(0)) / 2
    assert centre == pytest.approx([0.0, 0.0], abs=DRAWN)
    assert v[:, 0].min() < -0.015                              # the board, behind


@pytest.mark.parametrize('body, mesh', [(LIDAR['body'], 'rplidar_c1.stl'),
                                        (MAGNET['body'], 'magnet.stl')])
def test_the_lidar_and_the_post_fill_their_body_end_to_end(body, mesh):
    z = _stl(mesh)[:, 2]
    assert z.min() == pytest.approx(-body[2] / 2, abs=DRAWN)
    assert z.max() == pytest.approx(body[2] / 2, abs=DRAWN)


@pytest.mark.parametrize('cfg, back, mesh', [
    (LIDAR, LIDAR['standoff'], 'lidar_mount.stl'),
    (MAGNET, MAGNET['mount_thickness'], 'magnet_mount.stl'),
])
def test_each_stack_runs_from_the_pins_collar_to_its_tool(cfg, back, mesh):
    """In the body's frame: up to the body's back, down to the collar."""
    z = _stl(mesh)[:, 2]
    assert z.max() == pytest.approx(-cfg['body'][2] / 2, abs=DRAWN)
    collar = PLATE['tool_seat'] - back - cfg['body'][2] / 2
    assert z.min() == pytest.approx(collar, abs=DRAWN)
    assert cfg['stack']['bottom'] == pytest.approx(PLATE['tool_seat'])


def test_the_plate_is_proud_of_the_flange_face_below_the_pins_collar():
    """The plate's top, under the collar a gripper sits on (link6's frame)."""
    v = _stl('plate.stl')
    face = PLATE['flange_offset']
    near_axis = np.hypot(v[:, 0], v[:, 1]) < 0.012
    plate_top = v[~near_axis & (v[:, 2] < face + PLATE['tool_seat']), 2].max()
    assert face < plate_top < face + PLATE['tool_seat']
    assert v[near_axis, 2].max() > face + PLATE['tool_seat']      # the pins, above


# --- the guard's boxes hold what is drawn ----------------------------------------

def test_the_plates_boxes_hold_it_but_the_pins_above_it(real):
    base = _link(real['lidar'], 'wrist_camera_mount_base')
    for mesh in ('plate.stl', 'flashlight.stl'):
        v = _stl(mesh)
        # The two pins, 0 and 12.2 mm off the axis, 3.1 mm round, above the
        # plate's own box, which stops at its top, 3.2 mm proud.
        above = v[:, 2] > PLATE['flange_offset'] + 0.0031
        pins = (np.hypot(v[:, 0], v[:, 1]) < 0.016) & above
        out = ~_inside_a_box(base, v, DRAWN) & ~pins
        assert not out.any(), (mesh, v[out].min(0), v[out].max(0))


def test_the_cameras_box_holds_the_camera(real):
    robot = real['lidar']
    cam = _link(robot, 'wrist_camera_link')
    joint = next(j for j in robot.joints if j.child == cam.name)
    v = _stl('camera.stl') @ _rotation(joint.origin.rpy).T + np.array(joint.origin.xyz)
    assert _inside_a_box(_link(robot, 'wrist_camera_mount_base'), v, DRAWN).all()


@pytest.mark.parametrize('tool, link, meshes', [
    ('lidar', 'lidar_body', ('rplidar_c1.stl', 'lidar_mount.stl')),
    ('magnet', 'magnet_body', ('magnet.stl', 'magnet_mount.stl')),
])
def test_each_tools_boxes_hold_all_of_it(real, tool, link, meshes):
    """The C1's cable connector included, boxed since 2026-11-28."""
    body = _link(real[tool], link)
    for mesh in meshes:
        v = _stl(mesh)
        out = ~_inside_a_box(body, v, DRAWN)
        assert not out.any(), (mesh, v[out].min(0), v[out].max(0))


# --- PARK, with the plate on ------------------------------------------------------

def _jnt(q):
    a = kdl.JntArray(len(q))
    for i, v in enumerate(q):
        a[i] = v
    return a


def _lowest(robot, prefixes, q):
    """Lowest box corner of the links starting with `prefixes`, z in base_link."""
    hull = LinkHull(robot, 'base_link', 'tcp')
    # The chain must outlive the solver (test_flexible_gripper.py has why).
    chain = build_chain(robot, 'base_link', 'tcp')[0]
    fk = kdl.ChainFkSolverPos_recursive(chain)
    groups = [g for g, name in enumerate(hull.names) if name.startswith(prefixes)]
    assert groups, prefixes
    mine = np.isin(hull.owner, groups)
    f = kdl.Frame()
    lowest = np.inf
    for k, seg in enumerate(hull._fk_segments):
        rows = mine & (hull._corner_fk == k)
        if not rows.any():
            continue
        assert fk.JntToCart(_jnt(q), f, seg) >= 0
        rot = np.array([[f.M[i, j] for j in range(3)] for i in range(3)])
        pts = hull.corners[rows] @ rot.T + np.array([f.p[0], f.p[1], f.p[2]])
        lowest = min(lowest, pts[:, 2].min())
    return lowest


def _line(park, n=121):
    home = REAL_ARM['home_positions']
    return [[h + s * (p - h) for h, p in zip(home, park)] for s in np.linspace(0.0, 1.0, n)]


PLATE_IN_THE_TABLE = pytest.mark.xfail(strict=True, reason=(
    'TAKEN AS IT IS, 2026-11-28: with the plate fitted every PARK pose puts '
    'its boxes under z 0, the cable strain relief lowest (59.2 mm under with '
    'the lidar, 62.3 with a gripper). PARK runs without the guard, and in the '
    "lidar's pose, read off the real arm, link4's and link5's own boxes are "
    'under z 0 too (D-024: link5 5.4 cm under the floor bound). The operator: '
    '"assume they are fine for now -- i can reset manually easily if need '
    'be". docs/arm-end.md s4.'))


@pytest.mark.parametrize('tool', sorted(TOOLS))
@pytest.mark.parametrize('what', ['tool', pytest.param('plate', marks=PLATE_IN_THE_TABLE)])
def test_park_keeps_the_plate_and_the_tool_off_the_table_with_the_plate_on(real, tool, what):
    _, park, tool_links = TOOLS[tool]
    links = ('wrist_camera_mount_base',) if what == 'plate' else tool_links
    low = min(_lowest(real[tool], links, q) for q in _line(REAL_ARM[park]))
    assert low >= TABLE_CLEARANCE, f'{what} comes within {low * 1000:.1f} mm of the table'


def test_the_plate_is_in_the_guards_hull_with_nothing_skipped(real):
    hull = LinkHull(real['lidar'], 'base_link', 'tcp')
    assert 'wrist_camera_mount_base' in hull.names
    assert hull.skipped == []
