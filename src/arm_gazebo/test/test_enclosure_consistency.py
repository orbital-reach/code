"""
Guard the deliberate duplication inside enclosure.yaml.

enclosure.yaml states the teleop bounds twice: once as the interior box the
Gazebo walls are built from, and once as the explicit ee_bounds_* lists
cartesian_teleop takes as parameters. XML launch cannot do arithmetic, so the
second form has to be written out longhand.

This test is what makes that duplication safe: it fails the build if the two
drift apart, which is the failure that would otherwise show up as an arm that
stops somewhere other than where the wall is.
"""
import pathlib

import yaml

# enclosure.yaml lives in arm_description: it describes the physical box the
# arm stands in, which is as true on the bench as it is in Gazebo. This test
# stays here because it is the only place allowed to reach into all three
# packages at once - arm_gazebo may depend on arm_description and arm_teleop,
# never the reverse.
SRC = pathlib.Path(__file__).resolve().parents[2]
CONFIG = SRC / 'arm_description' / 'config' / 'enclosure.yaml'


def test_ee_bounds_match_interior_minus_margin():
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']
    params = cfg['cartesian_teleop']['ros__parameters']

    margin = enc['ee_margin']
    expected_min = [v + margin for v in enc['interior_min']]
    expected_max = [v - margin for v in enc['interior_max']]

    for axis, (got, want) in enumerate(zip(params['ee_bounds_min'], expected_min)):
        assert abs(got - want) < 1e-9, (
            f'ee_bounds_min[{axis}] is {got}, but interior_min[{axis}] + '
            f'ee_margin is {want}')
    for axis, (got, want) in enumerate(zip(params['ee_bounds_max'], expected_max)):
        assert abs(got - want) < 1e-9, (
            f'ee_bounds_max[{axis}] is {got}, but interior_max[{axis}] - '
            f'ee_margin is {want}')


def test_body_bounds_match_interior_minus_body_margin():
    """Same derivation as ee_bounds, for the box every link must stay in."""
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']
    params = cfg['cartesian_teleop']['ros__parameters']

    margin = enc['body_margin']
    for axis in range(3):
        want_lo = enc['interior_min'][axis] + margin
        want_hi = enc['interior_max'][axis] - margin
        assert abs(params['body_bounds_min'][axis] - want_lo) < 1e-9, (
            f"body_bounds_min[{axis}] is {params['body_bounds_min'][axis]}, "
            f'but interior_min[{axis}] + body_margin is {want_lo}')
        assert abs(params['body_bounds_max'][axis] - want_hi) < 1e-9, (
            f"body_bounds_max[{axis}] is {params['body_bounds_max'][axis]}, "
            f'but interior_max[{axis}] - body_margin is {want_hi}')


def test_floor_z_is_the_interior_floor():
    """PARK's clearance is measured over floor_z: it must be the box's floor."""
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']
    params = cfg['cartesian_teleop']['ros__parameters']
    assert abs(params['floor_z'] - enc['interior_min'][2]) < 1e-9, (
        params['floor_z'], enc['interior_min'][2])


REAL_FLOOR = SRC / 'arm_description' / 'config' / 'enclosure_real_floor.yaml'


def test_the_real_floor_file_is_the_same_box_raised():
    """
    enclosure_real_floor.yaml (2026-11-30, the real arm only) moves z alone.

    The same walls, the same 0.787 m from floor to ceiling, and its teleop
    bounds derived with enclosure.yaml's own margins.
    """
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']
    real = yaml.safe_load(REAL_FLOOR.read_text())
    lo, hi = (real['enclosure']['ros__parameters'][k] for k in ('interior_min', 'interior_max'))
    assert lo[:2] == enc['interior_min'][:2] and hi[:2] == enc['interior_max'][:2]
    assert abs((hi[2] - lo[2]) - (enc['interior_max'][2] - enc['interior_min'][2])) < 1e-9
    assert lo[2] > enc['interior_min'][2]
    params = real['cartesian_teleop']['ros__parameters']
    for prefix, margin in (('ee', enc['ee_margin']), ('body', enc['body_margin'])):
        for axis in range(3):
            assert abs(params[f'{prefix}_bounds_min'][axis] - (lo[axis] + margin)) < 1e-9
            assert abs(params[f'{prefix}_bounds_max'][axis] - (hi[axis] - margin)) < 1e-9
    assert abs(params['floor_z'] - lo[2]) < 1e-9


def test_the_real_arm_launch_loads_the_real_floor_after_the_enclosure():
    launch = (SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml').read_text()
    assert 'config/enclosure_real_floor.yaml' in launch
    for node in ('name="cartesian_teleop"', 'name="enclosure"'):
        body = launch[launch.index(node):]
        body = body[:body.index('</node>')]
        assert (body.index('<param from="$(var enclosure_config)"/>')
                < body.index('<param from="$(var real_floor_config)"/>')), node


def test_margin_does_not_invert_the_box():
    """A margin wider than half the box would put min above max."""
    cfg = yaml.safe_load(CONFIG.read_text())
    params = cfg['cartesian_teleop']['ros__parameters']
    for prefix in ('ee', 'body'):
        for axis, (lo, hi) in enumerate(
                zip(params[f'{prefix}_bounds_min'],
                    params[f'{prefix}_bounds_max'])):
            assert lo < hi, (f'{prefix}_margin has collapsed axis {axis}: '
                             f'{lo} !< {hi}')


def _load_wall_boxes():
    """
    Import wall_boxes() from the marker node.

    By file path rather than `from arm_teleop.enclosure_markers import ...`:
    that would make this test require arm_teleop to be built and on sys.path
    before arm_gazebo can be tested, and the point of the file-path import is
    that it reads the source you are editing either way.
    """
    import importlib.util
    path = SRC / 'arm_teleop' / 'arm_teleop' / 'enclosure_markers.py'
    spec = importlib.util.spec_from_file_location('enclosure_markers', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.wall_boxes


def test_rviz_markers_match_the_gazebo_walls():
    """
    Check the RViz markers land where the Gazebo walls do.

    The wall geometry is implemented twice - once as a xacro macro that becomes
    Gazebo collision boxes, once in Python that becomes RViz markers. If they
    disagree, RViz shows the enclosure somewhere other than where the arm
    actually hits it, which is a genuinely confusing failure to debug.

    This generates the real world SDF and compares it against the Python.
    """
    import re
    import xacro

    wall_boxes = _load_wall_boxes()
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']

    world_xacro = (pathlib.Path(__file__).parent.parent
                   / 'worlds' / 'arm_world.sdf.xacro')  # still ours
    doc = xacro.process_file(str(world_xacro),
                             mappings={'enclosure_config': str(CONFIG)})
    sdf = doc.toxml()

    expected = {name: (size, center) for name, size, center
                in wall_boxes(enc['interior_min'], enc['interior_max'],
                              enc['wall_thickness'], enc['include_ceiling'])}

    found = {}
    for name in expected:
        block = re.search(r'<link name="%s">(.*?)</link>' % name, sdf, re.S)
        assert block, f'{name} missing from the generated world SDF'
        pose = [float(v) for v in
                re.search(r'<pose>([^<]*)</pose>', block.group(1)).group(1).split()]
        size = [float(v) for v in
                re.search(r'<size>([^<]*)</size>', block.group(1)).group(1).split()]
        found[name] = (size, pose[:3])

    for name, (want_size, want_center) in expected.items():
        got_size, got_center = found[name]
        for axis in range(3):
            assert abs(got_size[axis] - want_size[axis]) < 1e-9, (
                f'{name} size[{axis}]: SDF says {got_size[axis]}, '
                f'wall_boxes() says {want_size[axis]}')
            assert abs(got_center[axis] - want_center[axis]) < 1e-9, (
                f'{name} center[{axis}]: SDF says {got_center[axis]}, '
                f'wall_boxes() says {want_center[axis]}')


def test_walls_enclose_the_teleop_bounds():
    """The soft limit must sit inside the hard one, on every axis."""
    cfg = yaml.safe_load(CONFIG.read_text())
    enc = cfg['enclosure']['ros__parameters']
    params = cfg['cartesian_teleop']['ros__parameters']
    for axis in range(3):
        for prefix in ('ee', 'body'):
            assert params[f'{prefix}_bounds_min'][axis] >= enc['interior_min'][axis]
            assert params[f'{prefix}_bounds_max'][axis] <= enc['interior_max'][axis]


def test_the_shipped_rviz_config_actually_shows_the_enclosure():
    """
    The walls exist, the limits bite - and the operator must be able to see it.

    The teleop bounds above are enforced invisibly: the arm simply stops,
    5 cm short of a wall nobody drew. That was reported as "strange limits
    to the arm's motion", and the reason was that view_arm.rviz had no
    display for /enclosure_markers at all. Adding one by hand in RViz does
    not survive, either - RViz saves to the config it LOADED, which is the
    copy under install/, and the next colcon build regenerates that from
    source. So the display has to live in the source config, and this is
    what stops it quietly going missing again.
    """
    rviz = SRC / 'arm_description' / 'rviz' / 'view_arm.rviz'
    assert rviz.is_file(), rviz
    displays = yaml.safe_load(rviz.read_text())['Visualization Manager']['Displays']
    topics = {d.get('Name'): (d.get('Topic') or {}).get('Value')
              for d in displays if isinstance(d.get('Topic'), dict)}
    assert '/enclosure_markers' in topics.values(), (
        'view_arm.rviz has no display subscribed to /enclosure_markers, so '
        f'the enclosure is invisible. Displays with topics: {topics}')
