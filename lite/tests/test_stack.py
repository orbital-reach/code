"""
Lite's stack: robot.launch.xml's choices for the screen arm, and what Lite will not find.

The parameters themselves are held against the real launch file and the real
rcl in lite/tests_against_real/test_launch_params.py; here, the rules.
"""

from pathlib import Path

import pytest

from station_lite import paths, stack


def test_arm_gazebo_is_not_found_so_the_gui_starts_no_twin():
    with pytest.raises(paths.PackageNotFoundError):
        paths.get_package_share_directory('arm_gazebo')
    from arm_station.cameras.twin import twin_available
    assert twin_available() is False


def test_every_package_lite_carries_is_found():
    for package in paths.CARRIED:
        assert paths.get_package_share_directory(package).endswith(package)


def test_the_tools_lite_flies_and_the_ones_it_does_not_yet():
    assert set(stack.TOOL_ARGS) == {'none', 'flexible_gripper', 'adaptive_gripper'}
    for tool in stack.NOT_YET:
        with pytest.raises(stack.StackError, match=tool):
            stack.description(tool)
    with pytest.raises(stack.StackError, match='not a tool'):
        stack.park_tool('spoon')


def test_only_a_tool_with_jaws_gets_gripper_teleop():
    assert stack.has_jaws('adaptive_gripper') and stack.has_jaws('flexible_gripper')
    assert not stack.has_jaws('none')


def test_the_tool_choice_is_the_stations_own_file_in_lites_folder(tmp_path):
    from arm_station.power.tool import save_tool
    from station_lite import app
    assert app.choose_tool(tmp_path) == stack.DEFAULT_TOOL
    save_tool('flexible_gripper', config_home=tmp_path)
    assert app.choose_tool(tmp_path) == 'flexible_gripper'
    save_tool('lidar', config_home=tmp_path)
    assert app.choose_tool(tmp_path) == stack.DEFAULT_TOOL


def test_teleop_gets_no_walls_but_the_floor_and_the_screen_arms_poses(tmp_path):
    got = stack.teleop_parameters('adaptive_gripper', tmp_path)
    far = stack.NO_WALLS_M
    # enclosure.yaml's floor: ee 0.020, body 0.010; its walls 0.361 and 0.371 out.
    assert got['ee_bounds_min'] == [-far, -far, 0.02] and got['ee_bounds_max'] == [far, far, far]
    assert got['body_bounds_min'] == [-far, -far, 0.01]
    assert got['body_bounds_max'] == [far, far, far]
    assert len(got['home_positions']) == 6 and len(got['park_positions_adaptive_gripper']) == 6
    assert got['park_store'] == str(tmp_path / 'arm_station' / 'rest_poses.yaml')
    assert got['park_store_read_only'] is True
    assert type(got['ik_eps']) is float


def test_lite_refuses_to_start_on_a_real_rclpy(monkeypatch):
    import types
    from station_lite import app
    app.check_path()
    real = types.ModuleType('rclpy')
    real.__file__ = '/opt/ros/jazzy/lib/python3.12/site-packages/rclpy/__init__.py'
    monkeypatch.setitem(__import__('sys').modules, 'rclpy', real)
    with pytest.raises(RuntimeError, match="not Station Lite's own"):
        app.check_path()


@pytest.mark.parametrize('name, thing', [('rclpy', 'init'), ('PyKDL', 'Chain')])
def test_lite_refuses_a_real_one_where_its_own_would_be(monkeypatch, name, thing):
    """Packaged, a real rclpy built in by mistake sits where the stand-in does."""
    import sys
    import types
    from station_lite import app
    real = types.ModuleType(name)
    real.__file__ = str(app.os.path.join(app.os.path.dirname(app.__file__), '..', 'standins',
                                         name, '__init__.py'))
    setattr(real, thing, type(thing, (), {'__module__': name}))
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(app.os.path.dirname(real.__file__)), raising=False)
    monkeypatch.setitem(sys.modules, name, real)
    with pytest.raises(RuntimeError, match=f"{name} is not Station Lite's own"):
        app.check_path()


def test_lites_home_is_its_own():
    from station_lite import home
    assert home.lite_home({'STATION_LITE_HOME': '/x'}) == home.Path('/x')
    assert str(home.lite_home({'LOCALAPPDATA': r'C:\Users\a\AppData\Local'}, 'win32')
               ).endswith('StationLite')
    linux = home.lite_home({}, 'linux')
    assert linux.name == 'station_lite' and 'arm_station' not in str(linux)
    env = home.station_environment(home.Path('/h'))
    assert set(env) == {'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'ARM_STATION_DATA'}
    assert all(v.startswith('/h') for v in env.values())


# Names rclpy's Node keeps for itself (and Lite's stand-in for it). A node
# that sets one breaks the Node under it: on 2026-11-22 sim_cameras.py set
# `self._clock`, and every tick failed at get_clock() (station-lite.md s9).
NODE_OWN = ('_clock', '_logger', '_parameters', '_timers', '_publishers', '_subscriptions',
            '_name', '_alive', '_overrides', '_on_set', '_context', '_executor', '_guards',
            '_clients', '_services', '_waitables', '_parameter_overrides', '_descriptors',
            '_node', '_handle')


def test_no_lite_node_takes_a_name_its_node_keeps():
    import re
    from station_lite import ros
    lite = Path(ros.__file__).resolve().parents[1]
    clash = []
    for path in sorted(lite.glob('*.py')):
        text = path.read_text()
        if 'Node)' not in text:
            continue
        for name in re.findall(r'self\.(_[a-z_]+) = ', text):
            if name in NODE_OWN:
                clash.append(f'{path.name}: self.{name}')
    assert not clash, clash
