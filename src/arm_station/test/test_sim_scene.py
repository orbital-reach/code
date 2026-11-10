"""The station's side of D-038: a mission's own simulation scene.

- Mission schema 5: `sim_scene`, the default (None) for every older mission
  and every mission made in Options; the editor keeps a pre-made one's.
- `/station/sim_scene` names the open mission's scene, latched, '' when
  none is open; arm_gazebo's twin_scene.py listens on the same name, and
  every seed's scene is a file arm_gazebo has.
- The cameras window turns to SIMULATION when a mission with a scene opens.
  And it follows the arm flown (2026-10-31): SIMULATION at the station's
  first ready and when SWITCH TO SIMULATION lands, CAMERAS when the real arm
  is connected. Once each, on the change. SIMULATION is locked while the
  real arm is flown (2026-11-10), so a scene mission opened then turns
  nothing.
- The twin carries the tool on the real arm (cameras/twin.py), by the same
  table as scripts/arm_stack.sh.
"""

import json
from pathlib import Path
import re
import time

import pytest

from arm_station.cameras import registry as reg
from arm_station.cameras import scene as scene_mod
from arm_station.cameras import twin as twin_mod
from arm_station.cameras.scene import SceneDirector, ScreenArmViews, SIM_SCENE_TOPIC
from arm_station.cameras.twin import SimTwin, SimulationViews, twin_command
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.power import arm_sequence as arm
from arm_station.power import tool as tools
from arm_station.ui.camera_view import CamerasPanel
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_panel import MissionPanel

TEST_DOMAIN = 198
SRC = Path(__file__).resolve().parents[2]
SCRIPTS = SRC.parent / 'scripts'
SCENES = SRC / 'arm_gazebo' / 'config' / 'sim_scenes'
TWIN_SCENE = SRC / 'arm_gazebo' / 'scripts' / 'twin_scene.py'
SEEDS = Path(model.__file__).resolve().parent.parent / 'missions_seed'


def draft(mission_id='alpha', sim_scene=None):
    return model.Mission(id=mission_id, name=mission_id.title(), briefing_text='Go.',
                         steps=(model.Step(text='Do it.'),), sim_scene=sim_scene)


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


# --- the mission file ------------------------------------------------------------

def test_a_version_4_mission_has_the_default_scene_and_saves_at_the_current_version():
    data = model.to_dict(draft())
    data['schema_version'] = 4
    del data['sim_scene']
    mission = model.from_dict(data, 'alpha')
    assert mission.sim_scene is None and not mission.read_only
    assert model.to_dict(mission)['schema_version'] == model.SCHEMA_VERSION >= 5


def test_a_scene_survives_a_save_and_load(store):
    store.save(draft(sim_scene='block_stacking'), new=True)
    on_disk = json.loads((store.root / 'missions' / 'alpha' / 'mission.json').read_text())
    assert on_disk['sim_scene'] == 'block_stacking'
    assert store.load_all().missions[0].sim_scene == 'block_stacking'


@pytest.mark.parametrize('bad', ['../escape', 'Block Stacking', 7, True])
def test_a_scene_must_be_a_scene_name(bad):
    data = model.to_dict(draft())
    data['sim_scene'] = bad
    with pytest.raises(model.MissionError, match='sim_scene'):
        model.from_dict(data, 'alpha')


def test_an_empty_scene_is_the_default():
    data = model.to_dict(draft())
    data['sim_scene'] = ''
    assert model.from_dict(data, 'alpha').sim_scene is None


def test_every_seeds_scene_is_one_arm_gazebo_has():
    paths = sorted(SEEDS.glob('*/mission.json'))
    named = {}
    for path in paths:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data['schema_version'] == model.SCHEMA_VERSION, path
        assert 'sim_scene' in data, path
        if data['sim_scene']:
            named[path.parent.name] = data['sim_scene']
            assert (SCENES / f"{data['sim_scene']}.yaml").is_file(), path
    assert named == {'block_tower': 'block_stacking',
                     # The space missions (2026-10-15).
                     'rocket_launch': 'rocket_launch',
                     'astronaut_rescue': 'astronaut_rescue',
                     'mars_sample': 'mars_sample',
                     # The second set (2026-10-30).
                     'moon_base': 'moon_base',
                     'station_resupply': 'station_resupply',
                     'comet_catcher': 'comet_catcher',
                     'space_telescope': 'space_telescope',
                     'planet_order': 'planet_order',
                     # The objects' sounds (D-062).
                     'sound_hunt': 'sound_hunt'}


def test_the_block_tower_seed_loads():
    data = json.loads((SEEDS / 'block_tower' / 'mission.json').read_text(encoding='utf-8'))
    mission = model.from_dict(data, 'block_tower')
    assert mission.sim_scene == 'block_stacking'
    for image in mission.images():
        assert (SEEDS / 'block_tower' / image).is_file(), image


# --- the editor ------------------------------------------------------------------------

def test_editing_a_mission_keeps_its_scene(store, qapp):
    store.save(draft(sim_scene='block_stacking'), new=True)
    editor = MissionEditor(store)
    editor.load(store.load_all().missions[0])
    editor.briefing_edit.setPlainText('Go, carefully.')
    assert editor.save(), editor.problems
    saved = store.load_all().missions[0]
    assert saved.briefing_text == 'Go, carefully.'
    assert saved.sim_scene == 'block_stacking'


def test_a_mission_made_in_options_has_the_default_scene(store, qapp):
    editor = MissionEditor(store)
    editor.load(None)
    editor.name_edit.setText('My Mission')
    editor.step_rows[0].text_edit.setPlainText('Fly.')
    assert editor.save(), editor.problems
    assert store.load_all().missions[0].sim_scene is None


# --- the scene follows the open mission ------------------------------------------------

class Director:
    def __init__(self):
        self.published, self.shown = [], []
        self.director = SceneDirector(self.published.append,
                                      lambda: self.shown.append('simulation'))


def test_the_station_starts_on_the_default_scene():
    d = Director()
    d.director.station_started()
    assert d.published == [''] and d.shown == []


def test_a_mission_with_a_scene_names_it_and_shows_it_until_it_closes():
    d = Director()
    d.director.mission_opened(draft(sim_scene='block_stacking'))
    assert d.published == ['block_stacking'] and d.shown == ['simulation']
    d.director.mission_closed()
    assert d.published == ['block_stacking', '']
    assert d.shown == ['simulation'], 'closing never turns the window'


def test_a_mission_with_no_scene_has_the_default_and_leaves_the_window_alone():
    d = Director()
    d.director.mission_opened(draft())
    assert d.published == [''] and d.shown == []


def test_the_scene_follows_the_panels_own_signals(store, qapp):
    store.save(draft('tower', sim_scene='block_stacking'), new=True)
    store.save(draft('plain'), new=True)
    panel = MissionPanel(store)
    d = Director()
    panel.mission_started.connect(d.director.mission_opened)
    panel.mission_closed.connect(d.director.mission_closed)
    by_id = {m.id: m for m in panel.select_view.missions_shown}
    panel.start_mission(by_id['tower'])
    panel.back_to_select()
    panel.start_mission(by_id['plain'])
    panel.show_welcome()
    assert d.published == ['block_stacking', '', '', '']
    assert d.shown == ['simulation']


# --- the window follows the arm flown (2026-10-31) ---------------------------------------

class Views:
    def __init__(self):
        self.turned = []
        # Every call, turns and SIMULATION's lock alike, in the order made.
        self.calls = []
        self.views = ScreenArmViews(lambda: self._turn('simulation'),
                                    lambda: self._turn('cameras'),
                                    lambda locked: self.calls.append(
                                        'locked' if locked else 'free'))

    def _turn(self, side):
        self.turned.append(side)
        self.calls.append(side)

    @property
    def locked(self):
        """Whether SIMULATION is locked now, by the last lock call."""
        locks = [c for c in self.calls if c in ('locked', 'free')]
        return bool(locks) and locks[-1] == 'locked'

    def report(self, *states):
        for state in states:
            self.views.arm_power_changed(state)


def test_the_station_opens_on_the_simulation_at_the_first_ready():
    v = Views()
    v.views.station_ready(False)
    assert v.turned == [], 'not before the stack is ready'
    v.views.station_ready(True)
    assert v.turned == ['simulation']
    # A stack swapped by either SWITCH says NOT ready, then ready again
    # (the supervisor's log, 2026-10-30 22:36): that turns nothing.
    v.views.station_ready(False)
    v.views.station_ready(True)
    assert v.turned == ['simulation']


def test_the_screen_arm_the_station_opens_on_turns_nothing_more():
    # D-039: wake comes up ON_SCREEN with nobody pressing anything, after
    # STARTING if the plug was off, or OFF if the arm's computer was silent.
    for states in ((arm.UNKNOWN, arm.STARTING, arm.ON_SCREEN),
                   (arm.UNKNOWN, arm.ON_SCREEN),
                   (arm.UNKNOWN, arm.OFF)):
        v = Views()
        v.views.station_ready(True)
        v.report(*states)
        assert v.turned == ['simulation'], states


def test_switch_to_real_arm_shows_the_cameras():
    # The first SWITCH TO REAL ARM of the day: until 2026-10-31 it turned
    # nothing, since the station opened ON_SCREEN with no switch seen.
    v = Views()
    v.views.station_ready(True)
    v.report(arm.UNKNOWN, arm.ON_SCREEN, arm.CONNECTING, arm.ON_PARKED)
    assert v.turned == ['simulation', 'cameras']
    v.report(arm.ON, arm.ON, arm.ON_PARKED)
    assert v.turned == ['simulation', 'cameras'], 'parked or not, the same arm'


def test_switch_to_simulation_shows_the_simulation_each_time():
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.ON,
             arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN,
             arm.CONNECTING, arm.ON_PARKED,
             arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN)
    assert v.turned == ['simulation', 'cameras', 'simulation', 'cameras', 'simulation']
    v.report(arm.ON_SCREEN, arm.ON_SCREEN)
    assert v.turned[-1] == 'simulation' and len(v.turned) == 5, \
        'a repeated report changes nothing'


def test_the_operators_own_switch_holds_until_the_arm_changes():
    # The window is turned on a change only, so a turn back by hand stays:
    # nothing here is called again until another arm is flown.
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN)
    # (the operator turns the window to CAMERAS here)
    v.report(arm.ON_SCREEN, arm.CHANGING_TOOL, arm.ON_SCREEN)
    assert v.turned == ['simulation']


def test_turn_arm_on_from_off_shows_the_cameras():
    v = Views()
    v.views.station_ready(True)
    v.report(arm.OFF, arm.CHECKING, arm.STARTING, arm.CONNECTING, arm.ON_PARKED)
    assert v.turned == ['simulation', 'cameras']


def test_turning_the_arm_off_leaves_the_window_alone():
    # TURN ARM OFF and SHUT DOWN: a twin started as the station closes
    # would be no use to anyone. From the screen arm too (D-043).
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.ON,
             arm.CHECKING, arm.STOPPING, arm.OFF)
    assert v.turned == ['simulation', 'cameras']
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CHECKING, arm.STOPPING, arm.OFF)
    assert v.turned == ['simulation']


def test_turn_arm_on_after_off_shows_the_cameras_again():
    # Whatever the operator turned the window to while the arm was off.
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.ON, arm.STOPPING, arm.OFF,
             arm.CHECKING, arm.STARTING, arm.CONNECTING, arm.ON)
    assert v.turned == ['simulation', 'cameras', 'cameras']


def test_a_tool_change_turns_nothing():
    for arm_up in (arm.ON_SCREEN, arm.ON):
        v = Views()
        v.report(arm_up)
        before = list(v.turned)
        v.report(arm.CHANGING_TOOL, arm_up)
        assert v.turned == before, arm_up


def test_a_failed_switch_turns_nothing():
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.FAILED_CONNECT, arm.ON_SCREEN)
    assert v.turned == ['simulation']
    v = Views()
    v.report(arm.ON, arm.CHECKING, arm.FAILED_SCREEN, arm.ON)
    assert v.turned == ['cameras']


def test_a_real_arm_flown_before_the_ready_keeps_the_cameras():
    # D-040's panel toggle can connect the real arm at start-up.
    v = Views()
    v.report(arm.UNKNOWN, arm.CONNECTING, arm.ON_PARKED)
    v.views.station_ready(True)
    assert v.turned == ['cameras']
    assert v.locked


# --- SIMULATION locked while the real arm is flown (2026-11-10) ----------------------------

def test_the_real_arm_locks_the_simulation_and_the_screen_arm_frees_it():
    v = Views()
    v.views.station_ready(True)
    v.report(arm.UNKNOWN, arm.ON_SCREEN)
    assert not v.locked
    v.report(arm.CONNECTING)
    assert not v.locked, 'not until the real arm is flown'
    v.report(arm.ON)
    assert v.locked
    for state in (arm.ON_PARKED, arm.CHANGING_TOOL, arm.ON, arm.CHECKING,
                  arm.TO_SCREEN, arm.FAILED_SCREEN, arm.ON):
        v.report(state)
        assert v.locked, state
    v.report(arm.TO_SCREEN, arm.ON_SCREEN)
    assert not v.locked


def test_the_lock_is_lifted_before_switch_to_simulation_shows_the_views():
    # Locked, the panel would refuse the turn: the order is the feature.
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.ON)
    del v.calls[:]
    v.report(arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN)
    assert v.calls == ['free', 'simulation']


def test_turning_the_real_arm_off_lifts_the_lock_and_leaves_the_window():
    v = Views()
    v.views.station_ready(True)
    v.report(arm.ON_SCREEN, arm.CONNECTING, arm.ON, arm.CHECKING, arm.STOPPING)
    assert v.locked
    v.report(arm.OFF)
    assert not v.locked
    assert v.turned == ['simulation', 'cameras']


def test_a_scene_mission_opened_on_the_real_arm_leaves_the_cameras(store, qapp):
    # The operator's report, 2026-11-10: Mars sample return clicked by
    # mistake while the real arm was flown turned the window to SIMULATION,
    # which started the twin. With the real pieces wired as station_app does.
    store.save(draft('mars', sim_scene='mars_sample'), new=True)
    panel = MissionPanel(store)
    real = [reg.Camera(id='cam', label='Cam')]
    sims = [reg.Camera(id='sim', label='Sim', group=reg.GROUP_SIMULATION)]
    cameras = CamerasPanel(real + sims)
    cameras.set_simulation_available(True)
    views = ScreenArmViews(lambda: cameras.set_group(reg.GROUP_SIMULATION),
                           lambda: cameras.set_group(reg.GROUP_CAMERAS),
                           cameras.set_simulation_locked)
    published = []
    director = SceneDirector(published.append,
                             lambda: cameras.set_group(reg.GROUP_SIMULATION))
    panel.mission_started.connect(director.mission_opened)
    panel.mission_closed.connect(director.mission_closed)
    views.station_ready(True)
    for state in (arm.ON_SCREEN, arm.CONNECTING, arm.ON):
        views.arm_power_changed(state)
    assert cameras.group == reg.GROUP_CAMERAS

    panel.start_mission({m.id: m for m in panel.select_view.missions_shown}['mars'])
    assert published == ['mars_sample'], 'still named, for a twin started later'
    assert cameras.group == reg.GROUP_CAMERAS
    # SWITCH TO SIMULATION with the mission still open shows its scene.
    for state in (arm.CHECKING, arm.TO_SCREEN, arm.ON_SCREEN):
        views.arm_power_changed(state)
    assert cameras.group == reg.GROUP_SIMULATION
    panel.back_to_select()
    assert published == ['mars_sample', '']


def test_the_station_hands_the_lock_to_the_views():
    text = (Path(__file__).resolve().parents[1] / 'arm_station' / 'station_app.py'
            ).read_text(encoding='utf-8')
    call = text[text.index('screen_views = ScreenArmViews('):]
    call = call[:call.index('\n\n')]
    assert 'cameras_panel.set_simulation_locked)' in call, call


def test_the_station_listens_for_the_ready_before_it_subscribes():
    # /station/ready is latched and said only on a change, and bridge.start()
    # subscribes to it: a slot connected after start() can miss it, and then
    # the window would never open on SIMULATION. The side is offered first.
    text = (Path(__file__).resolve().parents[1] / 'arm_station' / 'station_app.py'
            ).read_text(encoding='utf-8')
    # The call, not the comments that name it.
    calls = [m.start() for m in re.finditer(r'^\s*bridge\.start\(\)$', text, re.M)]
    assert len(calls) == 1, calls
    start = calls[0]
    offered = text.index('ready and cameras_panel.set_simulation_available(')
    turned = text.index('bridge.ready_changed.connect(screen_views.station_ready)')
    assert offered < turned < start, (offered, turned, start)
    assert text.count('screen_views.station_ready') == 1


# --- the twin carries the tool -----------------------------------------------------------

def test_the_twins_tools_are_arm_stacks_less_the_bracket():
    text = (SCRIPTS / 'arm_stack.sh').read_text(encoding='utf-8')
    body = text[text.index('tool_args() {'):text.index('\n}\n', text.index('tool_args() {'))]
    stack = {}
    for words, args in re.findall(r'^\s*([a-z_|]+)\) TOOL_ARGS=\(([^)]*)\)', body, re.M):
        given = tuple(a for a in args.split() if not a.startswith('camera_mount:='))
        for word in words.split('|'):
            stack[word] = tuple(a.replace('"$1"', word) for a in given)
    assert set(stack) == set(tools.TOOLS) == set(twin_mod.TWIN_TOOL_ARGS)
    for tool, args in stack.items():
        assert twin_mod.TWIN_TOOL_ARGS[tool] == args, tool


def test_the_twin_launch_takes_every_arg_the_tools_give():
    launch = (SRC / 'arm_gazebo' / 'launch' / 'twin.launch.xml').read_text(encoding='utf-8')
    for args in twin_mod.TWIN_TOOL_ARGS.values():
        for arg in args:
            assert f'<arg name="{arg.split(":=")[0]}"' in launch, arg


def test_no_tool_said_gets_the_launch_defaults():
    assert twin_command('p') == ['ros2', 'launch', 'arm_gazebo', 'twin.launch.xml',
                                 'partition:=p']
    assert twin_command('p', 'flexible_gripper')[-1] == 'end_effector:=flexible_gripper'


class FakeProcess:
    pids = iter(range(6000, 7000))

    def __init__(self):
        self.pid = next(self.pids)

    def poll(self):
        return None


@pytest.fixture
def twin():
    spawned, alive = [], set()

    def spawn(command, env):
        process = FakeProcess()
        alive.add(process.pid)
        spawned.append(command)
        return process
    sim_twin = SimTwin(spawn=spawn, clock=lambda: 100.0, pid=77,
                       send_signal=lambda *a, **k: None, group_alive=alive.__contains__)
    views = SimulationViews(sim_twin, watch=lambda shown: None, sim_running=lambda: False)
    return sim_twin, views, spawned


def test_a_tool_change_starts_a_shown_twin_again_with_the_new_tool(twin):
    sim_twin, views, spawned = twin
    views.set_tool('flexible_gripper')
    views.show(True)
    assert spawned[-1][-1] == 'end_effector:=flexible_gripper'
    views.set_tool('magnet')
    assert len(spawned) == 2
    assert spawned[-1][-2:] == ['end_effector:=none', 'magnet_mount:=adafruit_3872']
    views.set_tool('magnet')
    assert len(spawned) == 2, 'the same tool again changes nothing'


def test_a_tool_change_while_hidden_waits_for_the_next_show(twin):
    """On the real arm, whose own lidar scans: the twin is only for views."""
    from arm_station.power import arm_sequence
    sim_twin, views, spawned = twin
    views.arm_power_changed(arm_sequence.ON)
    views.set_tool('lidar')
    assert spawned == []
    views.show(True)
    assert spawned[-1][-2:] == ['end_effector:=none', 'lidar_mount:=rplidar_c1']


# --- the simulated lidar (D-054) -------------------------------------------------

def test_the_screen_arms_lidar_keeps_the_twin_running_while_hidden(twin):
    """The twin's simulated lidar is the screen arm's only source of scans."""
    sim_twin, views, spawned = twin
    views.set_tool('lidar')                   # the station opens on the screen arm
    assert spawned[-1][-2:] == ['end_effector:=none', 'lidar_mount:=rplidar_c1']
    assert sim_twin.running and not views.shown
    views.show(True)
    views.show(False)
    assert sim_twin.running, 'hiding the views stopped the lidar'


def test_connecting_the_real_arm_lets_a_hidden_twin_go(twin):
    from arm_station.power import arm_sequence
    sim_twin, views, spawned = twin
    views.set_tool('lidar')
    assert sim_twin.running
    views.arm_power_changed(arm_sequence.CONNECTING)     # on the way: no change
    assert sim_twin.running
    views.arm_power_changed(arm_sequence.ON)
    assert not sim_twin.running
    views.arm_power_changed(arm_sequence.ON_SCREEN)
    assert sim_twin.running


def test_without_the_lidar_a_hidden_twin_stays_off(twin):
    sim_twin, views, spawned = twin
    for tool in ('flexible_gripper', 'magnet', 'none'):
        views.set_tool(tool)
        assert spawned == [], tool
    views.tick()
    assert spawned == []


def test_a_dead_twin_the_lidar_needs_is_started_again(twin):
    sim_twin, views, spawned = twin
    views.set_tool('lidar')
    sim_twin._process.poll = lambda: 1                   # it died
    sim_twin._last_start = 100.0 - twin_mod.RESTART_AFTER_S - 1
    views.tick()
    assert len(spawned) == 2


# --- /station/sim_scene -------------------------------------------------------------------

def test_the_twin_listens_where_the_station_names_the_scene():
    text = TWIN_SCENE.read_text(encoding='utf-8')
    assert f"SCENE_TOPIC = '{SIM_SCENE_TOPIC}'" in text
    assert scene_mod.SIM_SCENE_TOPIC == '/station/sim_scene'


@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_the_scene_is_latched_for_a_twin_that_starts_later(qapp, ros_context):
    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import String
    from arm_station.ros.bridge import LATCHED, StationBridge

    bridge = StationBridge(node_name='station_gui_sim_scene_test')
    bridge.start()
    bridge.publish_sim_scene('block_stacking')
    received = []
    late_twin = Node('late_twin_scene_test')
    late_twin.create_subscription(String, SIM_SCENE_TOPIC, received.append, LATCHED)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not received:
        rclpy.spin_once(late_twin, timeout_sec=0.05)
        qapp.processEvents()
    late_twin.destroy_node()
    bridge.stop()
    assert received and received[0].data == 'block_stacking'
