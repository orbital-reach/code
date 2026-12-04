"""Block code (D-050): the runner's blocks, the code layout, and the bridge's gate.

No ROS and no TurboWarp: the runner is fed a World by hand, the way
block_bridge builds one from TF and the arm's latched topics. The bridge's
end-to-end run against a mock stack is in docs/block-coding.md.
"""

import hashlib
import json
import math
from pathlib import Path
import re
import zipfile

import pytest
import yaml

from arm_station.blocks import runner as br
from arm_station.control import gamepad as gp
from arm_station.control.contract import JoyContract

WS = Path(__file__).resolve().parents[3]
TELEOP_CONTRACT = WS / 'src' / 'arm_teleop' / 'config' / 'joy_contract.yaml'
CODE_LAYOUT = gp.GAMEPAD_DIR / 'code.yaml'
DT = 1.0 / 20
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def rotation(yaw, pitch):
    """Rows of Rz(yaw) * Ry(pitch): a head turned and tilted."""
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    rz = ((cy, -sy, 0.0), (sy, cy, 0.0), (0.0, 0.0, 1.0))
    ry = ((cp, 0.0, sp), (0.0, 1.0, 0.0), (-sp, 0.0, cp))
    return tuple(tuple(sum(rz[i][k] * ry[k][j] for k in range(3)) for j in range(3))
                 for i in range(3))


@pytest.fixture
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding="utf-8")))


class Arm:
    """A pretend arm: moves its tool along whatever axis the feed holds."""

    def __init__(self, mode=br.HEAD, speed=0.05, gripper=0.0, basis=IDENTITY):
        self.world = br.World(now=0.0, tool=(0.2, 0.0, 0.2), move_basis=basis,
                              mode=mode, gripper=gripper)
        self.speed = speed          # m/s at a level of 1
        self.wall = None            # (axis index, limit) the tool cannot pass
        self.gripper_range = (-0.5, 0.5)

    def advance(self, feed):
        w = self.world
        w.now += DT
        if feed is None:
            return
        # As teleop does: a push on the Move axes goes through the control
        # frame's rotation into base_link.
        push = [feed.levels[a] for a in br.MOVE_AXES]
        r = w.move_basis
        tool = [w.tool[i] + sum(r[i][j] * push[j] for j in range(3)) * self.speed * DT
                for i in range(3)]
        if self.wall is not None:
            i, limit = self.wall
            tool[i] = min(tool[i], limit)
        w.tool = tuple(tool)
        if w.gripper is not None:
            lo, hi = self.gripper_range
            w.gripper = max(lo, min(hi, w.gripper + feed.levels['gripper'] * 0.5 * DT))


def run(runner, arm, limit_s=30.0, each=None):
    """Step until the block ends. (Result, feeds seen)."""
    feeds = []
    while arm.world.now < limit_s:
        feed, result = runner.step(arm.world)
        feeds.append(feed)
        if each is not None:
            each(arm, feed)
        if result is not None:
            return result, feeds
        arm.advance(feed)
    raise AssertionError('the block never ended')


# --- parsing ---------------------------------------------------------------

def test_parse_move_in_metres():
    """Moves count the floor grid's squares (2026-10-29): 1 square is 5 cm."""
    assert br.parse({'do': 'move', 'direction': 'up', 'squares': 1}) == ('move', ('up', 0.05))
    assert br.parse({'do': 'move', 'direction': 'up', 'squares': 2.5})[1][1] == \
        pytest.approx(0.125)


@pytest.mark.parametrize('request_, words', [
    ({'do': 'move', 'direction': 'sideways', 'squares': 1}, 'cannot move'),
    ({'do': 'move', 'direction': 'up', 'squares': 'five'}, 'number'),
    ({'do': 'move', 'direction': 'up', 'squares': True}, 'number'),
    ({'do': 'move', 'direction': 'up', 'squares': float('nan')}, 'number'),
    ({'do': 'move', 'direction': 'up', 'squares': -3}, 'positive'),
    ({'do': 'move', 'direction': 'up', 'squares': 7}, 'too far'),
    ({'do': 'move', 'direction': 'up', 'cm': 5}, 'number'),
    ({'do': 'gripper', 'to': 'half'}, 'open or close'),
    ({'do': 'dance'}, 'not a block'),
    ('move', 'not a block'),
])
def test_parse_refuses_with_a_sentence(request_, words):
    with pytest.raises(br.CommandError, match=words):
        br.parse(request_)


# --- moves -----------------------------------------------------------------

@pytest.mark.parametrize('basis', [IDENTITY, rotation(0.7, 0.9), rotation(-2.0, -0.4)],
                         ids=['level', 'turned-and-tilted-down', 'turned-and-tilted-up'])
@pytest.mark.parametrize('direction, axis, sign', [
    ('forward', 0, 1), ('back', 0, -1), ('left', 1, 1),
    ('right', 1, -1), ('up', 2, 1), ('down', 2, -1),
])
def test_a_move_goes_that_far_that_way_in_the_room(direction, axis, sign, basis):
    """Whatever way the head's frame is turned, up is up."""
    runner, arm = br.BlockRunner(), Arm(basis=basis)
    start = arm.world.tool
    assert runner.start('move', (direction, 0.05), arm.world) is None
    result, _ = run(runner, arm)
    assert result.ok, result
    moved = [b - a for a, b in zip(start, arm.world.tool)]
    assert moved[axis] * sign == pytest.approx(0.05, abs=br.DONE_M)
    assert math.dist(start, arm.world.tool) == pytest.approx(0.05, abs=br.DONE_M)
    assert result.moved_cm == pytest.approx(5.0, abs=0.2)


def test_axis_levels_never_pass_the_level():
    for basis in (IDENTITY, rotation(0.7, 0.9), rotation(-2.0, -0.4)):
        for direction in br.DIRECTIONS.values():
            levels = br.axis_levels(basis, direction, 1.0)
            assert max(abs(v) for v in levels.values()) <= 1.0 + 1e-9
            assert math.hypot(*levels.values()) == pytest.approx(1.0)


def test_no_control_frame_refuses():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.move_basis = None
    assert runner.start('move', ('up', 0.05), arm.world).said == br.SAID_NO_POSITION


def test_a_move_answers_with_where_the_arm_came_to_rest():
    """The arm coasts after the axes let go; the answer waits for it."""
    runner, arm = br.BlockRunner(), Arm()
    start = arm.world.tool
    pushes = []

    def laggy(arm, feed):
        pushes.append(feed)
    real = arm.advance
    arm.advance = lambda feed: real(pushes[-4] if len(pushes) >= 4 else None)
    runner.start('move', ('up', 0.05), arm.world)
    result, feeds = run(runner, arm, each=laggy)
    # Then let it coast out whatever was still on its way.
    for _ in range(10):
        pushes.append(br.Feed())
        arm.advance(None)
    assert result.ok
    assert result.moved_cm == pytest.approx((arm.world.tool[2] - start[2]) * 100, abs=0.03)


def test_a_move_slows_for_its_last_stretch():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', ('forward', 0.05), arm.world)
    _, feeds = run(runner, arm)
    levels = [f.levels['forward'] for f in feeds if f.levels['forward']]
    assert levels[0] == 1.0
    assert min(levels) >= br.MIN_LEVEL
    assert levels[-1] < 1.0


def test_a_move_against_a_wall_fails_and_says_so():
    runner, arm = br.BlockRunner(), Arm()
    arm.wall = (0, 0.22)        # 2 cm of room
    arm.world.blocked = True
    runner.start('move', ('forward', 0.10), arm.world)
    result, feeds = run(runner, arm)
    assert not result.ok
    assert result.said.startswith(br.SAID_WALLS)
    assert result.moved_cm == pytest.approx(2.0, abs=0.1)
    assert feeds[-1].levels['forward'] == 0.0


def test_a_stall_without_the_walls_says_cant_go_there():
    runner, arm = br.BlockRunner(), Arm()
    arm.wall = (0, 0.2)
    runner.start('move', ('forward', 0.05), arm.world)
    result, _ = run(runner, arm)
    assert result.said.startswith(br.SAID_CANT_GO)


def test_a_slow_start_is_not_a_stall():
    """The arm's lag: nothing moves for a moment after the axis goes on."""
    runner, arm = br.BlockRunner(), Arm()
    real = arm.advance

    def laggy(feed):
        if arm.world.now < 0.9:
            arm.world.now += DT
        else:
            real(feed)
    arm.advance = laggy
    runner.start('move', ('up', 0.03), arm.world)
    result, _ = run(runner, arm)
    assert result.ok, result


def test_stop_pressed_mid_move_ends_it():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', ('forward', 0.10), arm.world)

    def press_stop(arm, feed):
        if arm.world.now > 0.5:
            arm.world.halted = True
    result, feeds = run(runner, arm, each=press_stop)
    assert result == br.Result(False, br.SAID_STOP_PRESSED)
    assert feeds[-1].levels == {a: 0.0 for a in br.AXES}


def test_nothing_starts_while_stopped():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.halted = True
    assert runner.start('move', ('up', 0.05), arm.world) == br.Result(False, br.SAID_STOPPED)
    assert not runner.busy


def test_no_tool_position_refuses():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.tool = None
    assert runner.start('move', ('up', 0.05), arm.world).said == br.SAID_NO_POSITION


def test_one_block_at_a_time():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', ('up', 0.05), arm.world)
    assert runner.start('move', ('up', 0.05), arm.world).said == br.SAID_BUSY_MODE


def test_cancel_lets_go_and_answers_once():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', ('up', 0.05), arm.world)
    runner.step(arm.world)
    assert runner.cancel('bye') == br.Result(False, 'bye')
    assert runner.cancel() is None
    feed, result = runner.step(arm.world)
    assert result is None and feed.levels == {a: 0.0 for a in br.AXES}


def test_a_move_from_one_joint_switches_to_point_the_head_first():
    runner, arm = br.BlockRunner(), Arm(mode=br.JOINT_EDIT)
    runner.start('move', ('up', 0.02), arm.world)
    pressed = []

    def teleop(arm, feed):
        if 'head' in feed.buttons:
            pressed.append(arm.world.now)
            arm.world.mode = br.HEAD
        assert feed.levels['up'] == 0.0 or arm.world.mode == br.HEAD
    result, _ = run(runner, arm, each=teleop)
    assert result.ok, result
    assert len(pressed) == br.PRESS_TICKS


def test_a_move_gives_up_if_one_joint_will_not_switch():
    runner, arm = br.BlockRunner(), Arm(mode=br.JOINT_EDIT)
    runner.start('move', ('up', 0.02), arm.world)
    result, _ = run(runner, arm)
    assert result.said == br.SAID_BUSY_MODE


def test_a_move_refuses_while_going_home():
    runner, arm = br.BlockRunner(), Arm(mode=br.HOME)
    assert runner.start('move', ('up', 0.02), arm.world).said == br.SAID_BUSY_MODE


def test_a_mode_change_mid_move_ends_it():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', ('up', 0.10), arm.world)

    def go_home(arm, feed):
        if arm.world.now > 0.3:
            arm.world.mode = br.HOME
    result, _ = run(runner, arm, each=go_home)
    assert result.said == br.SAID_MODE_CHANGED


# --- the gripper -----------------------------------------------------------

@pytest.mark.parametrize('opening, end', [(True, 0.5), (False, -0.5)])
def test_the_gripper_goes_until_it_stops(opening, end):
    runner, arm = br.BlockRunner(), Arm()
    runner.start('gripper', opening, arm.world)
    result, feeds = run(runner, arm)
    assert result.ok and result.said == ('Opened.' if opening else 'Closed.')
    assert arm.world.gripper == pytest.approx(end)
    assert feeds[0].levels['gripper'] == (1.0 if opening else -1.0)


def test_the_gripper_closing_on_something_is_done():
    runner, arm = br.BlockRunner(), Arm()
    arm.gripper_range = (-0.1, 0.5)     # jaws stop on a block
    runner.start('gripper', False, arm.world)
    result, _ = run(runner, arm)
    assert result.ok and arm.world.gripper == pytest.approx(-0.1)


def test_no_gripper_refuses():
    runner, arm = br.BlockRunner(), Arm(gripper=None)
    assert runner.start('gripper', True, arm.world).said == br.SAID_NO_GRIPPER


# --- the magnet and the tool (D-057) -------------------------------------------

def magnet_arm(on=None):
    """A pretend arm with the magnet: the gripper's axis, pushed, switches it
    as magnet_teleop does (closing is on), and the stand-in driver echoes."""
    arm = Arm(gripper=None)
    arm.world.end_effector, arm.world.magnet = 'magnet', on
    return arm


def magnet_teleop(arm, feed):
    if feed.levels['gripper'] <= -0.5:
        arm.world.magnet = True
    elif feed.levels['gripper'] >= 0.5:
        arm.world.magnet = False


@pytest.mark.parametrize('on', [True, False])
def test_the_magnet_is_switched_by_the_grippers_axis_until_it_says_so(on):
    runner, arm = br.BlockRunner(), magnet_arm()
    runner.start('magnet', on, arm.world)
    result, feeds = run(runner, arm, each=magnet_teleop)
    assert result.ok and result.said == br.SAID_MAGNET[on]
    assert feeds[0].levels['gripper'] == (-1.0 if on else 1.0)
    # Let go once it answered: one push, as magnet_teleop counts them.
    assert feeds[-1].levels['gripper'] == 0.0


def test_a_magnet_already_as_asked_is_done_at_once():
    runner, arm = br.BlockRunner(), magnet_arm(on=True)
    runner.start('magnet', True, arm.world)
    result, feeds = run(runner, arm)
    assert result.ok and len(feeds) == 1 and feeds[0].levels['gripper'] == 0.0


def test_a_magnet_that_never_answers_fails():
    runner, arm = br.BlockRunner(), magnet_arm()
    runner.start('magnet', True, arm.world)
    result, _ = run(runner, arm)
    assert not result.ok and result.said == br.SAID_MAGNET_SILENT


def test_no_magnet_refuses():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.end_effector = 'flexible_gripper'
    assert runner.start('magnet', True, arm.world).said == br.SAID_NO_MAGNET


@pytest.mark.parametrize('opening', [False, True])
def test_the_gripper_blocks_work_the_magnet_as_the_controls_do(opening):
    """D-037: the gripper's controls drive the magnet, closing for on."""
    runner, arm = br.BlockRunner(), magnet_arm(on=opening)
    runner.start('gripper', opening, arm.world)
    result, _ = run(runner, arm, each=magnet_teleop)
    assert result.ok and result.said == br.SAID_MAGNET[not opening]


def test_down_until_it_stops_stops_when_the_magnet_catches_something():
    runner, arm = br.BlockRunner(), magnet_arm(on=True)

    def catch(arm, feed):
        if arm.world.tool[2] < 0.15:
            arm.world.held = 'red_block'
    runner.start('down_until', None, arm.world)
    result, _ = run(runner, arm, each=catch)
    assert result.ok and result.said == 'Stopped: the magnet has the red block.'
    assert arm.world.tool[2] == pytest.approx(0.15, abs=0.005)


def test_down_until_it_stops_with_the_magnet_off_goes_on_down():
    runner, arm = br.BlockRunner(), magnet_arm(on=False)

    def catch(arm, feed):
        if arm.world.tool[2] < 0.15:
            arm.world.held = 'red_block'
    runner.start('down_until', None, arm.world)
    result, _ = run(runner, arm, each=catch)
    # Its whole way down, past where the catch was.
    assert result.ok and 'magnet' not in result.said
    assert arm.world.tool[2] == pytest.approx(0.2 - br.MAX_DOWN_M, abs=0.005)


def test_changing_the_tool_says_so_and_closes_the_gate():
    from arm_station.blocks import node
    state = node.ArmState('gripper_joint')
    state.enabled, state.mode = True, br.HEAD
    msg = __import__('types').SimpleNamespace
    state.on_power(msg(data='ON_SCREEN'))
    assert node.gate(state, True, True) == (True, node.SAID_READY)
    state.on_power(msg(data='CHANGING_TOOL'))
    assert node.gate(state, True, True) == (False, node.SAID_CHANGING_TOOL)
    assert state.changings == 1
    state.on_power(msg(data='CHANGING_TOOL'))
    assert state.changings == 1


def test_a_new_tool_forgets_the_old_ones_answers():
    from arm_station.blocks import node
    msg = __import__('types').SimpleNamespace
    state = node.ArmState('gripper_joint')
    state.on_tool(msg(data='magnet'))
    state.magnet, state.gripper = True, 0.3
    state.on_tool(msg(data='magnet'))
    assert state.magnet is True
    state.on_tool(msg(data='flexible_gripper'))
    assert state.magnet is None and state.gripper is None
    # And joint states with the arm and no gripper in them take the gripper.
    state.gripper = 0.3
    state.on_joints(msg(name=['joint1', 'joint2'], position=[0.0, 0.0]))
    assert state.gripper is None


def _tool_bridge(monkeypatch, real_arm_possible=True):
    """A BlockBridge with no ROS: its state, and what it asked arm_power."""
    import types
    from arm_station.blocks import node
    bridge = node.BlockBridge.__new__(node.BlockBridge)
    bridge.state = node.ArmState('gripper_joint')
    bridge.real_arm_possible = real_arm_possible
    bridge.asked = []
    bridge.tool_pub = types.SimpleNamespace(publish=lambda m: bridge.asked.append(m.data))
    bridge.log = types.SimpleNamespace(info=lambda *a, **k: None)
    msg = types.SimpleNamespace
    bridge.state.on_power(msg(data='ON_SCREEN'))
    bridge.state.on_tool(msg(data='flexible_gripper'))
    return bridge, node, msg


def _arm_power(bridge, msg, tool, end='ON_SCREEN', scene_after=None):
    """arm_power, as the bridge hears it: CHANGING_TOOL, the tool, then `end`."""
    import asyncio
    import time

    async def answer():
        await asyncio.sleep(0.2)
        bridge.state.on_tool(msg(data=tool))
        bridge.state.on_power(msg(data='CHANGING_TOOL'))
        await asyncio.sleep(0.3)
        bridge.state.on_power(msg(data=end))
        if scene_after is not None:
            await asyncio.sleep(scene_after)
            from arm_station.blocks import scene
            bridge.state.scene = scene.View(scene='own', heard_at=time.monotonic())
    return answer()


def test_use_the_magnet_asks_arm_power_and_waits_for_it(monkeypatch):
    import asyncio
    bridge, node, msg = _tool_bridge(monkeypatch)

    async def both():
        return (await asyncio.gather(bridge._use_tool('magnet'),
                                     _arm_power(bridge, msg, 'magnet')))[0]
    ok, said = asyncio.run(both())
    assert bridge.asked == ['magnet']
    assert ok and said == node.SAID_TOOL['magnet']


def test_use_the_tool_already_on_asks_nothing(monkeypatch):
    import asyncio
    bridge, node, _ = _tool_bridge(monkeypatch)
    ok, said = asyncio.run(bridge._use_tool('digger'))
    assert ok and said == node.SAID_TOOL['flexible_gripper'] and bridge.asked == []
    assert 'digger' in said


def test_use_the_gripper_with_the_adaptive_one_flown_asks_nothing(monkeypatch):
    """D-063, amended 2026-12-04: "the gripper" is the adaptive gripper."""
    import asyncio
    bridge, node, msg = _tool_bridge(monkeypatch)
    bridge.state.on_tool(msg(data='adaptive_gripper'))
    ok, said = asyncio.run(bridge._use_tool('gripper'))
    assert ok and said == node.SAID_TOOL['adaptive_gripper'] and bridge.asked == []


def test_use_the_gripper_with_the_digger_flown_asks_for_the_adaptive_one(monkeypatch):
    """
    The digger is not "the gripper" since 2026-12-04.

    Until then either gripper was, and with the flexible one flown this
    asked nothing (D-063, amended).
    """
    import asyncio
    bridge, node, msg = _tool_bridge(monkeypatch)
    assert bridge.state.end_effector == 'flexible_gripper'

    async def both():
        return (await asyncio.gather(bridge._use_tool('gripper'),
                                     _arm_power(bridge, msg, 'adaptive_gripper')))[0]
    ok, said = asyncio.run(both())
    assert bridge.asked == ['adaptive_gripper']
    assert ok and said == node.SAID_TOOL['adaptive_gripper']


def test_use_the_digger_asks_for_the_flexible_gripper(monkeypatch):
    import asyncio
    bridge, node, msg = _tool_bridge(monkeypatch)
    bridge.state.on_tool(msg(data='adaptive_gripper'))

    async def both():
        return (await asyncio.gather(bridge._use_tool('digger'),
                                     _arm_power(bridge, msg, 'flexible_gripper')))[0]
    ok, said = asyncio.run(both())
    assert ok and bridge.asked == ['flexible_gripper']
    assert said == node.SAID_TOOL['flexible_gripper']


def test_the_blocks_say_the_bridges_word_for_each_tool():
    """
    The "use the" menu and "tool on the arm" (arm_blocks.js) use the bridge's words.

    The menu offers exactly the words the bridge takes, and the reporter
    names each tool by the word that asks for it: the digger and the
    gripper (D-063, amended 2026-12-04).
    """
    from arm_station.blocks import node
    text, _, menus = _extension_info()
    assert menus['tools'] == list(node.TOOL_WORDS), menus['tools']
    names = re.search(r"const TOOL_NAMES = \{([^}]*)\}", text)
    assert names is not None
    said = dict(re.findall(r"(\w+): '(\w+)'", names.group(1)))
    for word, tool in node.TOOL_WORDS.items():
        assert said[tool] == word, (tool, said[tool], word)
        assert word in node.SAID_TOOL[tool], (word, node.SAID_TOOL[tool])
        assert word in node.SAID_TOOL_WORDS, word


def test_every_gripper_has_words_and_jaws_its_description_has():
    """Each gripper tool: said by name, and its jaw frames real links of its URDF."""
    import subprocess
    from arm_station.blocks import node
    from arm_station.power import tool as tools
    assert set(node.GRIPPER_TOOLS) == {t for t in tools.TOOLS if t.endswith('_gripper')}
    xacro = WS / 'src' / 'arm_description' / 'urdf' / 'arm.urdf.xacro'
    for gripper in node.GRIPPER_TOOLS:
        assert gripper in node.SAID_TOOL
        try:
            text = subprocess.run(['xacro', str(xacro), f'end_effector:={gripper}'],
                                  check=True, capture_output=True, text=True).stdout
        except (OSError, subprocess.CalledProcessError):
            pytest.skip('xacro not available')
        jaws = [frame for frame in node.JAWS if f'<link name="{frame}">' in text]
        assert len(jaws) == 2, (gripper, jaws)


def test_use_a_tool_that_fails_to_come_up_says_so(monkeypatch):
    import asyncio
    bridge, node, msg = _tool_bridge(monkeypatch)

    async def both():
        return (await asyncio.gather(bridge._use_tool('nothing'),
                                     _arm_power(bridge, msg, 'none', end='FAILED_TOOL')))[0]
    assert asyncio.run(both()) == (False, node.SAID_TOOL_FAILED)


def test_use_a_tool_arm_power_never_starts_says_so(monkeypatch):
    import asyncio
    bridge, node, _ = _tool_bridge(monkeypatch)
    monkeypatch.setattr(node, 'TOOL_START_S', 0.3)
    assert asyncio.run(bridge._use_tool('magnet')) == (False, node.SAID_TOOL_REFUSED)


def test_use_a_tool_where_no_arm_power_runs_is_refused(monkeypatch):
    import asyncio
    bridge, node, _ = _tool_bridge(monkeypatch, real_arm_possible=False)
    assert asyncio.run(bridge._use_tool('magnet')) == (False, node.SAID_NO_TOOLS)
    assert asyncio.run(bridge._use_tool('chainsaw')) == (False, node.SAID_TOOL_WORDS)
    assert bridge.asked == []


def test_use_a_tool_with_the_simulation_showing_waits_for_it_again(monkeypatch):
    """The twin restarts with the new tool (D-038): its scene comes back from
    its file, so the block says so, once the twin is sending again."""
    import asyncio
    import time
    from arm_station.blocks import scene
    bridge, node, msg = _tool_bridge(monkeypatch)
    bridge.state.scene = scene.View(scene='own', heard_at=time.monotonic())

    async def both():
        return (await asyncio.gather(bridge._use_tool('magnet'),
                                     _arm_power(bridge, msg, 'magnet', scene_after=0.5)))[0]
    started = time.monotonic()
    ok, said = asyncio.run(both())
    assert ok and said == node.SAID_TOOL['magnet'] + node.SAID_SCENE_AGAIN
    assert time.monotonic() - started >= 0.9


# --- home ------------------------------------------------------------------

def test_home_presses_once_and_waits_for_the_arm():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('home', None, arm.world)
    presses = []

    def teleop(arm, feed):
        if 'home' in feed.buttons:
            presses.append(arm.world.now)
            arm.world.mode = br.HOME
            arm.home_until = arm.world.now + 2.0
        elif arm.world.mode == br.HOME and arm.world.now > arm.home_until:
            arm.world.mode = br.HEAD
    result, _ = run(runner, arm, each=teleop)
    assert result == br.Result(True, 'Home.')
    assert len(presses) == br.PRESS_TICKS
    assert arm.world.now > 2.0


def test_home_already_under_way_is_waited_for_not_pressed():
    runner, arm = br.BlockRunner(), Arm(mode=br.HOME)
    runner.start('home', None, arm.world)

    def teleop(arm, feed):
        assert 'home' not in feed.buttons
        if arm.world.now > 1.0:
            arm.world.mode = br.HEAD
    result, _ = run(runner, arm, each=teleop)
    assert result.ok


def test_home_from_home_is_done_though_home_was_too_short_to_see():
    # Teleop's HOME, with the arm already there, ends within a tick: the
    # runner never sees the mode, only the count of HOMEs heard.
    runner, arm = br.BlockRunner(), Arm()
    runner.start('home', None, arm.world)

    def teleop(arm, feed):
        if 'home' in feed.buttons and arm.world.homes == 0:
            arm.world.homes += 1        # HOME, then straight back to HEAD
    result, _ = run(runner, arm, each=teleop)
    assert result == br.Result(True, 'Home.')
    assert arm.world.now < 1.0


def test_home_counts_only_the_homes_after_the_block_started():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.homes = 3
    runner.start('home', None, arm.world)
    result, _ = run(runner, arm)
    assert result.said == br.SAID_HOME_DIDNT_START


def test_home_that_never_starts_fails():
    runner, arm = br.BlockRunner(), Arm()
    runner.start('home', None, arm.world)
    result, _ = run(runner, arm)
    assert result.said == br.SAID_HOME_DIDNT_START


# --- moves to a point, down until stopped, speed, pointing --------------------

def test_parse_the_new_blocks():
    point = br.parse({'do': 'to', 'x': 3.6, 'y': -0.6, 'z': 4.1})
    assert point[0] == 'to' and point[1] == pytest.approx((0.18, -0.03, 0.205))
    assert br.parse({'do': 'above', 'thing': ' red_block '}) == ('above', 'red_block')
    assert br.parse({'do': 'down_until'}) == ('down_until', None)
    assert br.parse({'do': 'speed', 'to': 'slow'}) == ('speed', 'slow')
    assert br.parse({'do': 'point', 'to': 'down'}) == ('point', 'down')
    for bad in ({'do': 'to', 'x': 4, 'y': 0},
                {'do': 'to', 'x': 13, 'y': 0, 'z': 2},
                {'do': 'to', 'x': True, 'y': 0, 'z': 2},
                {'do': 'above', 'thing': ''}, {'do': 'speed', 'to': 'ludicrous'},
                {'do': 'point', 'to': 'sideways'}):
        with pytest.raises(br.CommandError):
            br.parse(bad)


@pytest.mark.parametrize('basis', [IDENTITY, rotation(0.8, -0.6)])
def test_a_move_to_a_point_goes_there_in_a_straight_line(basis):
    runner, arm = br.BlockRunner(), Arm(basis=basis)
    target = (0.15, 0.04, 0.12)
    assert runner.start('to', target, arm.world) is None
    start = arm.world.tool
    worst = [0.0]

    def off_line(arm, feed):
        # Distance from the straight line start -> target.
        d = [t - s for t, s in zip(target, start)]
        n = math.hypot(*d)
        u = [v / n for v in d]
        rel = [p - s for p, s in zip(arm.world.tool, start)]
        along = sum(r * v for r, v in zip(rel, u))
        worst[0] = max(worst[0], math.dist(rel, [along * v for v in u]))
    result, _ = run(runner, arm, each=off_line)
    assert result.ok and result.said == 'Got there.', result
    assert math.dist(arm.world.tool, target) <= br.THERE_M
    assert worst[0] < 1e-6


def test_a_move_to_where_it_already_is_is_done_at_once():
    runner, arm = br.BlockRunner(), Arm()
    assert runner.start('to', arm.world.tool, arm.world) == br.Result(
        True, 'Already there.', 0.0)


def test_move_down_until_it_stops_is_done_when_it_stops():
    runner, arm = br.BlockRunner(), Arm()
    assert runner.start('down_until', None, arm.world) is None
    move = arm.advance

    def advance(feed):
        # The teleop floor: the tool goes no lower than 5 cm.
        move(feed)
        x, y, z = arm.world.tool
        arm.world.tool = (x, y, max(z, 0.05))
    arm.advance = advance
    result, _ = run(runner, arm)
    assert result.ok and result.said == 'Stopped 1 square up.', result
    assert result.moved_cm == pytest.approx(15.0, abs=0.2)


def test_speed_presses_the_speed_row_and_waits_for_the_arm():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.speed = 'normal'
    assert runner.start('speed', 'slow', arm.world) is None
    pressed = []

    def teleop(arm, feed):
        pressed.extend(b for b in feed.buttons if b.startswith('speed_'))
        if 'speed_slow' in feed.buttons:
            arm.world.speed = 'slow'
    result, feeds = run(runner, arm, each=teleop)
    assert result == br.Result(True, 'Speed: slow.')
    assert pressed and set(pressed) == {'speed_slow'}
    # Nothing else moved.
    assert all(not any(f.levels.values()) for f in feeds)


def test_speed_already_set_is_done_at_once_and_one_unheard_fails():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.speed = 'fast'
    assert runner.start('speed', 'fast', arm.world) == br.Result(True, 'Speed: fast.')
    assert runner.start('speed', 'fastest', arm.world) is None
    result, _ = run(runner, arm)
    assert not result.ok and arm.world.now <= br.SPEED_START_S + 0.2


def test_the_walls_block_presses_the_walls_button_and_waits_for_teleop():
    """Invisible walls is a toggle: pressed only when they are not as asked."""
    runner, arm = br.BlockRunner(), Arm()
    arm.world.walls = True
    assert runner.start('walls', False, arm.world) is None
    pressed = []

    def teleop(arm, feed):
        pressed.extend(feed.buttons)
        if 'walls' in feed.buttons:
            arm.world.walls = False
    result, feeds = run(runner, arm, each=teleop)
    assert result == br.Result(True, br.SAID_WALLS_OFF)
    assert set(pressed) == {'walls'} and len(pressed) == br.PRESS_TICKS
    assert all(not any(f.levels.values()) for f in feeds)
    # Already off: done at once, nothing pressed, or a second press would
    # turn them back on.
    assert runner.start('walls', False, arm.world) == br.Result(True, br.SAID_WALLS_OFF)
    # Not heard yet, or a teleop that never answers.
    arm.world.walls = None
    assert not runner.start('walls', True, arm.world).ok
    arm.world.walls = False
    assert runner.start('walls', True, arm.world) is None
    result, _ = run(runner, arm)
    assert not result.ok and arm.world.now <= br.SPEED_START_S + 0.2


def test_the_walls_block_wants_on_or_off():
    assert br.parse({'do': 'walls', 'on': False}) == ('walls', False)
    with pytest.raises(br.CommandError, match='on or off'):
        br.parse({'do': 'walls', 'on': 'off'})


def test_every_speed_is_a_button_in_the_feed():
    for word, button in br.SPEEDS.items():
        assert button in br.BUTTONS and button == f'speed_{word}'


class PointingArm(Arm):
    """An arm that takes a head lock when its button is pressed, turning for a while."""

    def __init__(self, turn_s=1.0, refuse_after=None, **kw):
        super().__init__(**kw)
        self.world.heading_lock = 'none'
        self.turn_until = None
        self.turn_s = turn_s
        self.refuse_after = refuse_after
        self.presses = []

    def teleop(self, arm, feed):
        w = self.world
        for button, wanted in br.LOCKS.values():
            if button in feed.buttons:
                self.presses.append(button)
                if w.heading_lock != wanted:
                    w.heading_lock = wanted
                    self.turn_until = w.now + self.turn_s
        if self.turn_until is not None and w.now < self.turn_until:
            x, y, z = w.tool
            w.tool = (x + 0.0005, y, z)      # the wrist turning moves the tool
            if self.refuse_after is not None and \
                    w.now > self.turn_until - self.turn_s + self.refuse_after:
                w.heading_lock = 'none'       # gave up partway
                self.turn_until = None


def test_point_down_presses_the_lock_and_waits_for_the_turn():
    runner, arm = br.BlockRunner(), PointingArm()
    runner.start('point', 'down', arm.world)
    result, _ = run(runner, arm, each=arm.teleop)
    assert result == br.Result(True, br.SAID_POINTED['down'])
    assert set(arm.presses) == {'lock_down'}
    assert len(arm.presses) == br.PRESS_TICKS
    assert arm.world.now >= 1.0 + br.POINT_STILL_S


def test_point_down_that_is_given_up_partway_says_so():
    runner, arm = br.BlockRunner(), PointingArm(turn_s=3.0, refuse_after=0.5)
    runner.start('point', 'down', arm.world)
    result, _ = run(runner, arm, each=arm.teleop)
    assert result == br.Result(False, br.SAID_CANT_POINT)


def test_point_that_the_arm_never_takes_fails():
    runner, arm = br.BlockRunner(), PointingArm()
    runner.start('point', 'level', arm.world)
    result, _ = run(runner, arm)            # nobody answers the press
    assert result == br.Result(False, br.SAID_CANT_POINT)
    assert arm.world.now <= br.POINT_START_S + 0.5


def test_point_from_one_joint_switches_to_point_the_head_first():
    runner, arm = br.BlockRunner(), PointingArm(mode=br.JOINT_EDIT)
    runner.start('point', 'down', arm.world)
    order = []

    def teleop(arm, feed):
        order.extend(sorted(feed.buttons))
        if 'head' in feed.buttons:
            arm.world.mode = br.HEAD
        arm.teleop(arm, feed)
    result, _ = run(runner, arm, each=teleop)
    assert result.ok
    assert order.index('head') < order.index('lock_down')


# --- the simulation scene ------------------------------------------------------

def _view(**kw):
    from arm_station.blocks import scene
    things = [
        scene.Thing('pad', 'platform', 'cylinder', (0.17, -0.11, 0.0175), 0.0,
                    (0.07, 0.07, 0.035), (1, 0.8, 0.2, 1)),
        scene.Thing('red_block', 'block', 'box', (0.17, -0.11, 0.05), 0.3,
                    (0.03, 0.03, 0.03), (1, 0, 0, 1)),
        scene.Thing('green_block', 'block', 'box', (0.15, 0.13, 0.05), 0.7,
                    (0.03, 0.03, 0.03), (0, 1, 0, 1)),
        scene.Thing('pedestal_green', 'platform', 'cylinder', (0.15, 0.13, 0.0175),
                    0.0, (0.044, 0.044, 0.035), (0.5, 0.5, 0.5, 1)),
    ]
    values = dict(scene='block_stacking', label='Block stacking', generation=1,
                  things=things, has_goal=True, goal_platform='pad', goal_count=3,
                  tower=['red_block'], heard_at=100.0)
    values.update(kw)
    return scene.View(**values)


def test_above_a_thing_clears_whatever_is_stacked_there():
    from arm_station.blocks import scene
    view = _view()
    # The pad has the red block on it: above the block's top, not the pad's.
    x, y, z = scene.above(view, 'pad')
    assert (x, y) == (0.17, -0.11)
    assert z == pytest.approx(0.065 + scene.CLEARANCE_M)
    assert scene.above(view, 'Green Block')[2] == pytest.approx(0.065 + scene.CLEARANCE_M)
    # A held block is not in the way of where it is being carried.
    held = _view(held='red_block')
    assert scene.above(held, 'pad')[2] == pytest.approx(0.035 + scene.CLEARANCE_M)
    with pytest.raises(scene.SceneError, match='holding the red block'):
        scene.above(held, 'red_block')
    with pytest.raises(scene.SceneError, match='no purple block'):
        scene.above(view, 'purple_block')


def test_the_scene_is_only_there_while_the_twin_sends_it():
    from arm_station.blocks import scene
    view = _view()
    assert scene.usable(view, 100.0 + scene.STALE_S - 0.1) is view
    with pytest.raises(scene.SceneError, match='SIMULATION views'):
        scene.usable(view, 100.0 + scene.STALE_S + 0.1)
    with pytest.raises(scene.SceneError, match='SIMULATION views'):
        scene.usable(None, 0.0)
    with pytest.raises(scene.SceneError, match='Block Tower Training'):
        scene.usable(_view(scene='', things=[]), 100.0)
    assert scene.message(view, 200.0)['scene'] is None
    body = scene.message(view, 100.0)['scene']
    assert [t['label'] for t in body['things']][:2] == ['pad', 'red block']
    assert body['goal_platform'] == 'pad' and body['tower'] == ['red_block']


def test_colours_are_names_or_the_colour_pickers_hex():
    from arm_station.blocks import scene
    assert scene.colour('Red') == (scene.COLOURS['red'], 'red')
    assert scene.colour('#ff8000') == ((1.0, 128 / 255, 0.0, 1.0), '')
    for bad in ('mauve', '#ff80', '#gg0000', 7):
        with pytest.raises(scene.SceneError, match='colours are'):
            scene.colour(bad)


def test_the_bridge_names_colours_as_the_simulation_does():
    import importlib.util
    path = WS / 'src' / 'arm_gazebo' / 'scripts' / 'sim_scenes.py'
    spec = importlib.util.spec_from_file_location('sim_scenes_for_test', path)
    sim = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sim)
    from arm_station.blocks import scene
    assert scene.COLOURS == sim.COLOURS
    _, _, menus = _extension_info()
    assert menus['colours'] == [scene.NORMAL] + list(sim.COLOURS)
    assert menus['backgrounds'] == list(sim.BACKGROUNDS)
    assert menus['lights'] == list(sim.LIGHTS)
    # The kinds the bridge reads are the simulation's catalogue, and its
    # fallback is the catalogue's everyday ones.
    catalogue = sim.load_catalogue(WS / 'src' / 'arm_gazebo' / 'config' / 'things.yaml')
    kinds = scene.read_kinds(WS / 'src' / 'arm_gazebo' / 'config' / 'things.yaml')
    assert [k[0] for k in kinds] == list(catalogue)
    assert scene.EVERYDAY == [(k.name, k.label) for k in catalogue.values() if not k.missions]
    for name in ('astronaut_rescue', 'mars_sample', 'rocket_launch', 'block_stacking', 'own'):
        assert [n for n, _ in scene.kinds_for(kinds, name)] == [
            k.name for k in sim.kinds_for(catalogue, name)]


def test_the_view_carries_how_the_scene_looks():
    from types import SimpleNamespace as N
    from arm_station.blocks import scene
    none = N(r=0.0, g=0.0, b=0.0, a=0.0)
    msg = N(scene='own', label='Your own scene', generation=2, names=[], kinds=[],
            shapes=[], centres=[], yaws=[], sizes=[], colors=[], visible=[], held='',
            has_goal=False, goal_met=False, goal_platform='', goal_count=0, tower=[],
            sky=N(r=0.0, g=0.0, b=0.01, a=1.0), ground=none, light='colour',
            light_colour=N(r=1.0, g=0.5, b=0.0, a=1.0), flashlight=True)
    view = scene.from_msg(msg, 1.0)
    assert view.sky == (0.0, 0.0, 0.01, 1.0) and view.ground is None
    assert view.light == 'colour' and view.light_colour == (1.0, 0.5, 0.0, 1.0)
    assert view.flashlight
    body = scene.message(view, 1.0)['scene']
    assert body['flashlight'] and body['sky'] == [0.0, 0.0, 0.01, 1.0]
    assert body['ground'] is None
    # A twin with no scene of its own still runs, and can be changed.
    assert scene.running(view, 1.0) is view
    with pytest.raises(scene.SceneError, match='SIMULATION views'):
        scene.running(view, 1.0 + scene.STALE_S + 1)


def test_a_scene_message_is_read_into_a_view():
    from types import SimpleNamespace as N
    from arm_station.blocks import scene
    none = N(r=0.0, g=0.0, b=0.0, a=0.0)
    msg = N(scene='block_stacking', label='Block stacking', generation=4,
            names=['pad'], kinds=['platform'], shapes=['cylinder'],
            centres=[N(x=0.17, y=-0.11, z=0.0175)], yaws=[0.0],
            sizes=[N(x=0.07, y=0.07, z=0.035)], colors=[N(r=1.0, g=0.8, b=0.2, a=1.0)],
            visible=[True], held='', has_goal=True, goal_met=False,
            goal_platform='pad', goal_count=3, tower=[], sky=none, ground=none,
            light='day', light_colour=none, flashlight=False)
    view = scene.from_msg(msg, 5.0)
    assert view.generation == 4 and view.heard_at == 5.0
    assert view.things[0].top == pytest.approx(0.035)
    assert view.things[0].label == 'pad'


def test_with_no_twin_the_whole_catalogue_is_still_offered():
    """A menu opened before the twin is up offered five things (2026-10-29)."""
    from arm_station.blocks import scene
    kinds = scene.read_kinds(Path(__file__).resolve().parents[2] / 'arm_gazebo'
                             / 'config' / 'things.yaml')
    body = scene.message(None, 1.0, kinds)
    assert body['scene'] is None
    names = [k['name'] for k in body['kinds']]
    assert len(names) == len(kinds) and {'spaceship', 'moon_rock', 'satellite'} <= set(names)


def test_the_look_message_carries_every_group_and_part():
    from types import SimpleNamespace as N
    from arm_station.blocks import scene
    part = N(owner='spaceship', shape='cylinder', size=N(x=0.05, y=0.05, z=0.1),
             xyz=N(x=0.0, y=0.0, z=0.012345), rpy=N(x=1.5708, y=0.0, z=0.0),
             rgba=N(r=0.2, g=0.6, b=1.0, a=1.0), glow=True)
    msg = N(background='moon', walls=False, groups=['sky', 'grid'],
            group_xyz=[N(x=0.0, y=0.0, z=0.0), N(x=0.0, y=0.0, z=0.001)],
            group_yaws=[0.0, 0.5], parts=[part])
    body = scene.look_message(msg)['look']
    assert body['background'] == 'moon' and body['walls'] is False
    assert body['groups'] == [{'name': 'sky', 'xyz': [0.0, 0.0, 0.0], 'yaw': 0.0},
                              {'name': 'grid', 'xyz': [0.0, 0.0, 0.001], 'yaw': 0.5}]
    assert body['parts'] == [{'owner': 'spaceship', 'shape': 'cylinder',
                              'size': [0.05, 0.05, 0.1], 'xyz': [0.0, 0.0, 0.0123],
                              'rpy': [1.5708, 0.0, 0.0], 'rgba': [0.2, 0.6, 1.0, 1.0],
                              'glow': True}]


def test_the_look_messages_fields_are_the_ones_both_sides_use():
    """SceneLook and ScenePart, as twin_scene fills them and scene.py reads them."""
    root = Path(__file__).resolve().parents[2] / 'arm_interfaces' / 'msg'

    def fields(name):
        out = []
        for line in (root / name).read_text().splitlines():
            line = line.split('#')[0].strip()
            if line:
                out.append(line.split()[1])
        return out
    assert fields('SceneLook.msg') == ['header', 'background', 'walls', 'groups',
                                       'group_xyz', 'group_yaws', 'parts']
    assert fields('ScenePart.msg') == ['owner', 'shape', 'size', 'xyz', 'rpy', 'rgba', 'glow']
    js = (Path(__file__).resolve().parents[1] / 'arm_station' / 'resources' / 'blocks'
          / 'arm_blocks.js').read_text()
    # The stage takes the look, and hangs a thing's parts on the thing.
    assert 'reply.look' in js and 'this.thingParts.get(thing.name)' in js


# --- the layout the GUI reads ----------------------------------------------

def test_the_code_layout_loads_against_the_contract(contract):
    layout = gp.load('code', contract=contract)
    assert layout.on_while == 'running'


def test_the_code_layout_names_the_bridges_feed_in_its_order():
    data = yaml.safe_load(CODE_LAYOUT.read_text())
    assert list(data['axes']) == list(br.AXES)
    assert list(data['axes'].values()) == list(range(len(br.AXES)))
    assert list(data['buttons']) == list(br.BUTTONS)
    assert list(data['buttons'].values()) == list(range(len(br.BUTTONS)))


def _feed_to_joy(feed, running=True):
    """What block_bridge publishes for a feed (node.publish, without ROS)."""
    axes = [feed.levels[a] if running else 0.0 for a in br.AXES]
    buttons = [int(running)] + [int(running and b in feed.buttons) for b in br.BUTTONS[1:]]
    return axes, buttons


@pytest.mark.parametrize('direction, semantic, value', [
    ('forward', 'linear_x', 1.0), ('back', 'linear_x', -1.0),
    ('left', 'linear_y', 1.0), ('right', 'linear_y', -1.0),
    ('up', 'linear_z', 1.0), ('down', 'linear_z', -1.0),
])
def test_a_move_reaches_the_controls_as_that_move(contract, direction, semantic, value):
    """The runner's feed, through the GUI's mapper, is the CONTROLS' Move."""
    mapper = gp.GamepadMapper(gp.load('code', contract=contract))
    mapper.set_mode(br.HEAD)
    mapper.feed(*_feed_to_joy(br.Feed()), now=0.0)      # switched on, at rest
    assert mapper.on
    runner, arm = br.BlockRunner(), Arm()
    runner.start('move', (direction, 0.05), arm.world)
    feed, _ = runner.step(arm.world)
    out = mapper.feed(*_feed_to_joy(feed), now=0.05)
    assert out.levels[semantic] == value
    assert all(v == 0.0 for s, v in out.levels.items() if s != semantic)


def test_running_off_lets_go_of_everything(contract):
    mapper = gp.GamepadMapper(gp.load('code', contract=contract))
    mapper.set_mode(br.HEAD)
    mapper.feed(*_feed_to_joy(br.Feed()), now=0.0)
    held = br.Feed()
    held.levels['up'] = 1.0
    assert mapper.feed(*_feed_to_joy(held), now=0.05).levels['linear_z'] == 1.0
    out = mapper.feed(*_feed_to_joy(held, running=False), now=0.1)
    assert out.event == gp.SWITCHED_OFF
    assert all(v == 0.0 for v in out.levels.values())


def test_home_and_point_the_head_reach_the_controls_as_presses(contract):
    mapper = gp.GamepadMapper(gp.load('code', contract=contract))
    mapper.set_mode(br.HEAD)
    mapper.feed(*_feed_to_joy(br.Feed()), now=0.0)
    home = br.Feed(buttons={'home'})
    assert mapper.feed(*_feed_to_joy(home), now=0.05).presses == ['go_home']
    mapper.set_mode(br.JOINT_EDIT)
    mapper.feed(*_feed_to_joy(br.Feed()), now=0.1)
    head = br.Feed(buttons={'head'})
    assert mapper.feed(*_feed_to_joy(head), now=0.15).mode == br.HEAD


@pytest.mark.parametrize('button,semantic', [
    ('lock_down', 'heading_lock_down'), ('lock_level', 'heading_lock_horizontal'),
    ('lock_free', 'heading_lock_free'), ('speed_slow', 'speed_slow'),
    ('speed_fastest', 'speed_fastest'), ('walls', 'enclosure')])
def test_locks_and_speeds_reach_the_controls_as_presses(contract, button, semantic):
    mapper = gp.GamepadMapper(gp.load('code', contract=contract))
    mapper.set_mode(br.HEAD)
    mapper.feed(*_feed_to_joy(br.Feed()), now=0.0)
    assert mapper.feed(*_feed_to_joy(br.Feed(buttons={button})), now=0.05).presses == [semantic]


# --- BLOCK CODE, the GUI's switch ------------------------------------------

class FakeLauncher:
    def __init__(self, installed=True):
        self.installed = installed
        self.starts = 0
        self.up = False

    def running(self):
        return self.up

    def start(self):
        # As TurboWarpLauncher: an open one is left alone.
        if self.up:
            return True
        if not self.installed:
            return False
        self.starts += 1
        self.up = True
        return True


def block_code(qapp, real_arm_possible=True, launcher=None):
    from arm_station.ui.block_code import BlockCode
    code = BlockCode(real_arm_possible, launcher if launcher is not None else FakeLauncher())
    told, emitted = [], []
    code.tell = told.append
    code.enabled_changed.connect(emitted.append)
    return code, told, emitted


def test_block_code_refuses_the_real_arm(qapp):
    from arm_station.ui import block_code as ui
    code, told, emitted = block_code(qapp)
    code.set_arm_power('ON')
    code.button.click()
    assert not code.on and emitted == [] and told == [ui.SAID_SCREEN_ONLY]
    assert code.launcher.starts == 0
    assert code.button.text() == ui.ON_TEXT


def test_block_code_on_the_screen_arm_starts_turbowarp_once(qapp):
    from arm_station.ui import block_code as ui
    code, told, emitted = block_code(qapp)
    code.set_arm_power('ON_SCREEN')
    code.button.click()
    assert code.on and code.accepts() and emitted == [True]
    assert code.button.text() == ui.OFF_TEXT
    # The starter project brings the blocks: nothing to tell anyone.
    assert code.launcher.starts == 1 and told == []
    code.button.click()
    assert not code.on and not code.accepts() and emitted == [True, False]
    code.button.click()
    # Still open: no second window.
    assert code.launcher.starts == 1 and told == []


def test_block_code_on_the_real_arm_switches_to_the_simulation_itself(qapp):
    """The operator, 2026-10-29: BLOCK CODE switches to the simulation, PIN
    and all, then comes on by itself and shows the SIMULATION views."""
    from arm_station.ui import block_code as ui
    code, told, emitted = block_code(qapp)
    asked, shown = [], []
    code.ask_screen = lambda: asked.append(1) or True
    code.show_simulation = lambda: shown.append(1)
    code.set_arm_power('ON')
    code.button.click()
    assert asked == [1] and not code.on and code.button.text() == ui.WAITING_TEXT
    code.button.click()                 # pressed again while it switches
    assert asked == [1]
    code.set_arm_power('TO_SCREEN')
    assert not code.on
    code.set_arm_power('ON_SCREEN')
    assert code.on and emitted == [True] and shown == [1]
    assert code.launcher.starts == 1 and told == []


def test_block_code_refused_the_switch_stays_off(qapp):
    from arm_station.ui import block_code as ui
    code, told, emitted = block_code(qapp)
    code.ask_screen = lambda: False      # the PIN or the warning said no
    code.set_arm_power('ON')
    code.button.click()
    assert not code.on and not code.waiting and code.button.text() == ui.ON_TEXT
    # A switch that went ahead and failed: back on the real arm, not waiting.
    code.ask_screen = lambda: True
    code.button.click()
    code.set_arm_power('TO_SCREEN')
    code.set_arm_power('ON')
    assert not code.waiting and not code.on and emitted == []
    # And with nothing to switch (the arm off), it says what to do.
    code.set_arm_power('OFF')
    code.button.click()
    assert told == [ui.SAID_SCREEN_ONLY]


def test_block_code_is_violet_and_filled_while_on(qapp):
    """Its own colour, not the quiet grey that read as greyed out (2026-10-29)."""
    from arm_station.ui.theme import PALETTE, load_stylesheet
    code, _, _ = block_code(qapp, real_arm_possible=False)
    assert code.button.property('running') is False
    code.button.click()
    assert code.button.property('running') is True
    code.button.click()
    assert code.button.property('running') is False
    qss = load_stylesheet()
    assert f'color: {PALETTE["code"]}' in qss
    assert 'QPushButton#blockCode[running="true"]' in qss
    assert 'QPushButton#armPoses, QPushButton#blockCode' not in qss


def test_block_code_is_drawn_filled_while_on(qapp):
    """The colour shown, not only the property: a stylesheet reads a dynamic
    property only when the widget is polished again (measured 2026-10-29:
    without it, on stayed #152238, the off face)."""
    from PyQt5.QtWidgets import QApplication
    from arm_station.ui.theme import PALETTE, load_stylesheet
    code, _, _ = block_code(qapp, real_arm_possible=False)
    button = code.button
    button.setStyleSheet(load_stylesheet())
    button.resize(160, 30)
    button.show()

    def face():
        for _ in range(3):
            QApplication.processEvents()
        image = button.grab().toImage()
        return image.pixelColor(6, image.height() // 2).name()
    assert face() == PALETTE['panel_light']
    button.click()
    assert face() == PALETTE['code']
    button.click()
    assert face() == PALETTE['panel_light']
    button.hide()


def test_leaving_the_screen_switches_block_code_off(qapp):
    code, told, emitted = block_code(qapp)
    code.set_arm_power('ON_SCREEN')
    code.button.click()
    code.set_arm_power('CONNECTING')
    assert not code.on and not code.accepts() and emitted == [True, False]


def test_a_tool_change_on_the_screen_arm_leaves_block_code_on(qapp):
    """D-057: arm_power says CHANGING_TOOL, not ON_SCREEN, while it restarts
    the screen arm with block code's tool; it ends ON_SCREEN again."""
    code, told, emitted = block_code(qapp)
    code.set_arm_power('ON_SCREEN')
    code.button.click()
    code.set_arm_power('CHANGING_TOOL')
    assert code.on and not code.accepts()
    code.set_arm_power('ON_SCREEN')
    assert code.on and code.accepts() and emitted == [True]


def test_a_tool_change_that_fails_switches_block_code_off(qapp):
    code, told, emitted = block_code(qapp)
    code.set_arm_power('ON_SCREEN')
    code.button.click()
    code.set_arm_power('CHANGING_TOOL')
    code.set_arm_power('FAILED_TOOL')
    assert not code.on and emitted == [True, False]


def test_a_mock_station_has_no_real_arm_to_refuse(qapp):
    code, told, emitted = block_code(qapp, real_arm_possible=False)
    code.button.click()
    assert code.on and emitted == [True]


def test_no_turbowarp_is_said_but_block_code_still_switches_on(qapp):
    from arm_station.ui import block_code as ui
    code, told, emitted = block_code(qapp, real_arm_possible=False,
                                     launcher=FakeLauncher(installed=False))
    code.button.click()
    assert code.on and told == [ui.SAID_NO_TURBOWARP]


class FakePopen:
    def __init__(self):
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        return self

    def poll(self):
        return None


def test_turbowarp_opens_on_the_project_it_is_given(tmp_path):
    from arm_station.blocks import launcher, starter
    popen = FakePopen()
    tw = launcher.TurboWarpLauncher(
        program='/opt/tw', popen=popen,
        project=lambda: starter.write_starter(tmp_path))
    assert tw.start() and tw.running()
    assert popen.commands == [['/opt/tw', str(tmp_path / starter.NAME)]]
    assert (tmp_path / starter.NAME).is_file()
    # Up already: not started again.
    assert tw.start() and len(popen.commands) == 1


def test_turbowarp_still_opens_where_the_project_cannot_be_written():
    from arm_station.blocks import launcher

    def cannot():
        raise PermissionError('read-only')
    popen = FakePopen()
    tw = launcher.TurboWarpLauncher(program='/opt/tw', popen=popen, project=cannot)
    assert tw.start()
    assert popen.commands == [['/opt/tw']]


# --- the starter project ----------------------------------------------------

def _extension_info():
    """The opcodes and menus arm_blocks.js declares, read from its text."""
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    opcodes = set(re.findall(r"opcode: '(\w+)'", text))
    menus = {}
    for name, items in re.findall(r"(\w+): \{\s*acceptReporters: \w+,\s*"
                                  r"items: \[([^\]]*)\]", text):
        # Plain words, or {text, value} pairs: the values.
        values = re.findall(r"value: '(\w+)'", items)
        menus[name] = values or re.findall(r"'(\w+)'", items)
    return text, opcodes, menus


def test_the_starter_project_is_a_whole_sb3(tmp_path):
    from arm_station.blocks import starter
    path = starter.write_starter(tmp_path)
    with zipfile.ZipFile(path) as sb3:
        names = set(sb3.namelist())
        project = json.loads(sb3.read('project.json'))
        for target in project['targets']:
            for costume in target['costumes']:
                data = sb3.read(costume['md5ext'])
                assert hashlib.md5(data).hexdigest() == costume['assetId']
    assert names == {'project.json'} | {
        c['md5ext'] for t in project['targets'] for c in t['costumes']}
    # The Stage alone, holding the programs: no sprite whose Motion blocks
    # could be mistaken for the arm's (2026-10-29).
    assert [t['isStage'] for t in project['targets']] == [True]
    assert project['targets'][0]['blocks']
    # Written over each time: the same bytes again.
    assert starter.write_starter(tmp_path).read_bytes() == path.read_bytes()


def test_the_starter_project_loads_the_blocks_from_the_bridge():
    from arm_station.blocks import node, starter
    project, _ = starter.build()
    # Every group of blocks, from the one file, which TurboWarp loads once.
    assert project['extensions'] == list(starter.GROUPS) and project['extensions'][0] == 'armblocks'
    # Each its own address (the same file): TurboWarp runs it once per address.
    assert project['extensionURLs'] == {
        group: f'http://localhost:{node.DEFAULT_PORT}{node.EXTENSION_PATH}?group={group}'
        for group in starter.GROUPS}
    assert len(set(project['extensionURLs'].values())) == len(starter.GROUPS)
    # TurboWarp's rule: this prefix, and only it, loads without asking.
    assert project['extensionURLs']['armblocks'].startswith('http://localhost:8000/')


def test_the_starter_programs_use_only_blocks_the_extension_has():
    from arm_station.blocks import scene as scene_mod
    from arm_station.blocks import starter
    _, opcodes, menus = _extension_info()
    scene_file = WS / 'src' / 'arm_gazebo' / 'config' / 'sim_scenes' / 'block_stacking.yaml'
    scene_data = yaml.safe_load(scene_file.read_text())['scene']
    in_scene = {t['name'] for t in scene_data['platforms'] + scene_data['blocks']}
    project, _ = starter.build()
    blocks = project['targets'][0]['blocks']
    for block in blocks.values():
        group = block['opcode'].split('_', 1)[0]
        if group not in starter.GROUPS:
            continue
        opcode = block['opcode'][len(group) + 1:]
        assert opcode.startswith('menu_') or starter.GROUP_OF[opcode] == group, opcode
        if opcode.startswith('menu_'):
            menu = opcode[len('menu_'):]
            value = block['fields'][menu][0]
            assert block['shadow'] and block['parent'] in blocks
            if menu == 'directions':
                assert value in menus[menu] and value in br.DIRECTIONS, value
            elif menu in ('colours', 'kinds'):
                assert menu == 'kinds' or value in menus[menu], value
            elif menu == 'phrases':
                # Said only if it is one of the station's phrases (D-068).
                from arm_station.blocks import words
                assert value in words.load().phrases, value
            else:
                assert menu == 'things', menu
                # The tower program names Block Tower Training's own things.
                assert value in in_scene, value
            continue
        assert opcode in opcodes, opcode
        if opcode == 'gripper':
            assert block['fields']['TO'][0] in menus['gripper']
        if opcode == 'point':
            assert block['fields']['TO'][0] in menus['pointing']
        if opcode == 'background':
            assert block['fields']['TO'][0] in menus['backgrounds']
        if opcode == 'light':
            assert block['fields']['TO'][0] in menus['lights']
        if opcode == 'flashlight':
            assert block['fields']['ON'][0] in menus['onOff']
        if opcode == 'addThing':
            assert blocks[block['inputs']['KIND'][1]]['fields']['kinds'][0] in (
                n for n, _ in scene_mod.EVERYDAY)
    # Each script, in order, from its hat.
    hats = [k for k, b in blocks.items() if b['topLevel']]
    assert len(hats) == len(starter.SCRIPTS)
    for hat_id, (hat, _, program, _) in zip(sorted(hats), starter.SCRIPTS):
        chain, at = [], hat_id
        while at is not None:
            chain.append(blocks[at]['opcode'])
            at = blocks[at]['next']
        assert chain == [hat] + [f'{starter.GROUP_OF[op]}_{op}' for op, _ in program]
    assert len(project['targets'][0]['comments']) == len(starter.SCRIPTS)
    # A Stage's hats only: a sprite's ("when this sprite clicked") would
    # never fire.
    assert {hat for hat, *_ in starter.SCRIPTS} <= {
        'event_whenflagclicked', 'event_whenstageclicked', 'event_whenkeypressed'}
    # And a block that fails on the Stage, which has no bubble, says why on
    # the picture.
    text, _, _ = _extension_info()
    assert 'util.target.isStage' in text and 'spoken = {text: reply.said' in text


def test_the_starters_groups_are_the_extensions():
    """starter.GROUPS and arm_blocks.js's GROUPS: the same blocks in each."""
    from arm_station.blocks import starter
    text, opcodes, _ = _extension_info()
    groups = {}
    for gid, items in re.findall(
            r"\{id: (EXTENSION_ID|'\w+'), name: '[^']+', colours: \[[^\]]*\],\s*"
            r"items: \[([^\]]*)\]\}", text):
        gid = 'armblocks' if gid == 'EXTENSION_ID' else gid.strip("'")
        groups[gid] = tuple(i for i in re.findall(r"'([^']+)'", items) if i in opcodes)
    assert groups == starter.GROUPS
    # Every block is in exactly one group.
    assert sorted(o for g in groups.values() for o in g) == sorted(opcodes)


def _js_function(text, name):
    """The body of a top-level function of arm_blocks.js, by its name."""
    start = text.index(f'  function {name}(')
    return text[start:text.index('\n  }\n', start)]


def test_a_thing_drawn_by_its_parts_alone_is_in_the_menus():
    """The rocket's engine, a satellite, a rock: their own box is not drawn,
    their parts are. Every thing menu left them out until 2026-11-02, so
    one added could not be removed, moved or picked. A thing with neither,
    like the stand a floating astronaut rests on, stays out. Measured in a
    headless TurboWarp the same day: Astronaut Rescue's menu read airlock
    and astronaut, and airlock alone with the old file."""
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    items = _js_function(text, 'thingItems')
    assert 'seen(t)' in items and 'visible' not in items
    seen = _js_function(text, 'seen')
    assert 'thing.visible !== false' in seen
    assert 'look.parts' in seen and 'p.owner === thing.name' in seen
    # The parts by owner are what the twin's look carries.
    from arm_station.blocks import scene
    assert "'owner': part.owner" in Path(scene.__file__).read_text()


def test_the_stage_has_no_looks_blocks():
    """The Stage's Looks change a backdrop the arm's picture covers, so they
    seemed to do nothing (the user, 2026-11-02): cut from the block list
    while the Stage is selected, as Motion already is there. Measured in a
    headless TurboWarp 1.17.0 the same day: the Stage listed no Looks, a
    sprite still did, and the starter project opened without them."""
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    pattern = re.search(r'const LOOKS_CATEGORY = /(.+)/;', text).group(1)
    toolbox = ('<xml><category name="Motion" id="motion"><label text="Stage selected"/>'
               '</category><category name="Looks" id="looks" colour="#9966FF">'
               '<block type="looks_switchbackdropto"></block><block type="looks_nextbackdrop">'
               '</block></category><category name="Sound" id="sound"><block type='
               '"sound_play"></block></category></xml>')
    cut = re.sub(pattern.replace('\\/', '/'), '', toolbox, count=1)
    assert 'looks' not in cut
    assert 'id="motion"' in cut and 'id="sound"' in cut and 'sound_play' in cut
    hide = _js_function(text, 'hideStageLooks')
    assert 'target && target.isStage ? withoutLooks(tree) : tree' in hide
    assert 'Scratch.gui.getBlockly().then(hideStageLooks)' in text


def test_a_square_is_the_same_everywhere():
    """The blocks, the stage and the twin's grid all count 5 cm squares."""
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    sim = (WS / 'src' / 'arm_gazebo' / 'scripts' / 'sim_scenes.py').read_text()
    js = float(re.search(r'const SQUARE_M = ([0-9.]+);', text).group(1))
    gz = float(re.search(r'^GRID_SQUARE_M = ([0-9.]+)$', sim, re.M).group(1))
    assert br.SQUARE_M == js == gz == 0.05
    assert br.squares(0.05) == '1 square' and br.squares(0.125) == '2.5 squares'
    assert br.squares(0.0) == '0 squares'


# --- the bridge serves the blocks -------------------------------------------

def test_the_bridge_serves_the_installed_blocks_and_nothing_else():
    from http import HTTPStatus
    from arm_station.blocks import launcher, node
    status, headers, body = node.serve_file('/arm_blocks.js', {})
    assert status == HTTPStatus.OK
    assert body == launcher.EXTENSION.read_bytes()
    assert ('Content-Type', 'application/javascript; charset=utf-8') in headers
    assert node.serve_file('/arm_blocks.js?x=1', {})[0] == HTTPStatus.OK
    for other in ('/', '/arm_blocks.jsx', '/../setup.py', '/index.html'):
        assert node.serve_file(other, {}) is None, other


def test_the_bridge_serves_three_js_as_vendored():
    from http import HTTPStatus
    from arm_station.blocks import node
    readme = (node.VENDOR_DIR / 'README.md').read_text()
    for name in node.VENDOR_FILES:
        status, _, body = node.serve_file('/vendor/' + name, {})
        assert status == HTTPStatus.OK, name
        # The README's checksum is the file's: nothing edited by hand.
        assert hashlib.sha256(body).hexdigest() in readme, name
    assert (node.VENDOR_DIR / 'LICENSE-three.js').is_file()
    for other in ('/vendor/README.md', '/vendor/../arm_blocks.js',
                  '/vendor/TGALoader.js'):
        assert node.serve_file(other, {}) is None, other


def test_the_bridge_serves_models_from_a_share_folder_only(tmp_path):
    from http import HTTPStatus
    from arm_station.blocks import node
    share = tmp_path / 'share' / 'arm_description'
    (share / 'meshes').mkdir(parents=True)
    (share / 'meshes' / 'link1.dae').write_text('<COLLADA/>')
    (share / 'meshes' / 'link1.png').write_bytes(b'png')
    (share / 'config.yaml').write_text('secret: 1')
    # colcon's --symlink-install: a link out of the share folder, into src/.
    outside = tmp_path / 'src' / 'base.dae'
    outside.parent.mkdir()
    outside.write_text('<COLLADA id="base"/>')
    (share / 'meshes' / 'base.dae').symlink_to(outside)
    (tmp_path / 'elsewhere.png').write_bytes(b'not yours')
    roots = {'arm_description': str(share)}

    def serve(path):
        return node.serve_file(path, {}, share=roots.get)
    status, headers, body = serve('/mesh/arm_description/meshes/link1.dae')
    assert status == HTTPStatus.OK and body == b'<COLLADA/>'
    assert ('Content-Type', 'model/vnd.collada+xml') in headers
    assert serve('/mesh/arm_description/meshes/link1.png')[2] == b'png'
    assert serve('/mesh/arm_description/meshes/base.dae')[2] == outside.read_bytes()
    for refused in ('/mesh/arm_description/config.yaml',
                    '/mesh/arm_description/../../elsewhere.png',
                    '/mesh/arm_description/meshes/../../../elsewhere.png',
                    '/mesh/arm_description//etc/x.png',
                    '/mesh/no_such_package/meshes/link1.dae',
                    '/mesh/arm_description/meshes/missing.dae',
                    '/mesh/arm_description'):
        assert serve(refused)[0] == HTTPStatus.NOT_FOUND, refused


def test_the_bridge_counts_every_home_it_hears():
    from types import SimpleNamespace
    from arm_station.blocks import node
    state = node.ArmState('gripper_joint')
    for mode in ('HEAD', 'HOME', 'HOME', 'HEAD', 'HOME', 'JOINT_EDIT'):
        state.on_mode(SimpleNamespace(data=mode))
    assert state.homes == 2 and state.mode == 'JOINT_EDIT'


# --- the picture on the stage -----------------------------------------------

TF_YAML = """
link1: {parent: 'base_link', broadcaster: 'default_authority'}
link2: {parent: 'link1', broadcaster: 'default_authority'}
gripper_base: {parent: 'link2', broadcaster: 'default_authority'}
gripper_finger_left: {parent: 'gripper_base', broadcaster: 'default_authority'}
gripper_finger_right: {parent: 'gripper_base', broadcaster: 'default_authority'}
tcp: {parent: 'gripper_base', broadcaster: 'default_authority'}
camera_link: {parent: 'link2', broadcaster: 'default_authority'}
"""


def test_the_picture_follows_the_chain_from_base_to_tool():
    from arm_station.blocks import picture
    parents = picture.parents_from_yaml(TF_YAML)
    chain = picture.chain_to(parents, 'base_link', 'tcp')
    assert chain == ['base_link', 'link1', 'link2', 'gripper_base', 'tcp']
    # With jaws, the line stops where they hang from; the tool is a dot.
    jaws = ['gripper_finger_left', 'gripper_finger_right']
    assert picture.drawn_chain(chain, parents, jaws) == chain[:-1]
    assert picture.drawn_chain(chain, parents, []) == chain
    assert picture.chain_to(parents, 'base_link', 'nowhere') is None
    assert picture.chain_to({'a': 'b', 'b': 'a'}, 'base_link', 'a') is None
    assert picture.parents_from_yaml(': not yaml : [') == {}


def test_the_picture_message_is_steady_for_a_still_arm():
    from arm_station.blocks import picture
    points = [[0, 0, 0], [0, 0, 0.001], [0, 0, 0.13], [0.1, 0, 0.2]]
    one = picture.message(points, [picture.jaw_line([0.1, 0, 0.2], [0, 0, -1], 0.1)],
                          [0.1, 0, 0.15], ([-0.3, -0.3, 0], [0.3, 0.3, 0.45]))
    jitter = [[v + 0.00001 for v in p] for p in points]
    two = picture.message(jitter, [picture.jaw_line([0.1, 0, 0.2], [0, 0, -1], 0.1)],
                          [0.1, 0, 0.15], ([-0.3, -0.3, 0], [0.3, 0.3, 0.45]))
    assert json.dumps(one) == json.dumps(two)
    body = one['picture']
    # The frame 1 mm above the base is the same point in the picture.
    assert body['chain'] == [[0, 0, 0], [0, 0, 0.13], [0.1, 0, 0.2]]
    assert body['jaws'] == [[[0.1, 0, 0.2], [0.1, 0, 0.1]]]
    assert picture.message(points, [], None, None)['picture']['box'] is None


URDF = """<robot name="arm">
  <material name="white"><color rgba="1 1 1 1"/></material>
  <link name="base_link">
    <visual><origin xyz="0 0 0" rpy="0 0 -1.5708"/>
      <geometry><mesh filename="package://arm_description/meshes/base.dae"/></geometry>
    </visual>
  </link>
  <link name="finger">
    <visual><geometry><mesh filename="package://arm_description/meshes/f.stl" scale="0.001 0.001 0.001"/></geometry>
      <material name="cyan"><color rgba="0.3 0.76 0.82 1"/></material></visual>
    <visual><origin xyz="0 0.002 0.07"/><geometry><box size="0.006 0.019 0.065"/></geometry>
      <material name="white"/></visual>
  </link>
  <link name="pole"><visual><geometry><cylinder radius="0.01" length="0.2"/></geometry></visual></link>
  <link name="ghost"><visual><geometry><mesh filename="file:///tmp/x.dae"/></geometry></visual></link>
  <link name="tcp"/>
</robot>"""


def test_the_picture_has_what_rviz_draws_from_the_description():
    from arm_station.blocks import picture
    visuals = picture.urdf_visuals(URDF)
    assert [(v['link'], v['shape']) for v in visuals] == [
        ('base_link', 'mesh'), ('finger', 'mesh'), ('finger', 'box'),
        ('pole', 'cylinder')]
    base, stl, box, pole = visuals
    assert base['url'] == '/mesh/arm_description/meshes/base.dae'
    assert base['rpy'] == [0, 0, -1.5708] and base['rgba'] is None
    assert stl['scale'] == [0.001] * 3 and stl['rgba'] == [0.3, 0.76, 0.82, 1]
    # A material named, not given: the robot's own colour by that name.
    assert box['rgba'] == [1, 1, 1, 1] and box['xyz'] == [0, 0.002, 0.07]
    assert box['size'] == [0.006, 0.019, 0.065]
    assert pole['size'] == [0.01, 0.2]
    assert picture.urdf_visuals('<robot') == []
    for bad in ('file:///x.dae', 'package://no_path', 'package://p/../x.dae'):
        assert picture.mesh_url(bad) is None, bad


def test_the_installed_description_has_models_the_bridge_can_serve():
    import subprocess
    from arm_station.blocks import node, picture
    xacro = WS / 'src' / 'arm_description' / 'urdf' / 'arm.urdf.xacro'
    try:
        text = subprocess.run(['xacro', str(xacro), 'end_effector:=flexible_gripper'],
                              check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('xacro not available')
    visuals = picture.urdf_visuals(text)
    meshes = [v for v in visuals if v['shape'] == 'mesh']
    assert len(meshes) >= 7, len(meshes)
    src = {'arm_description': str(WS / 'src' / 'arm_description')}
    for v in meshes:
        assert node.mesh_file(v['url'], share=src.get) is not None, v['url']


def test_the_picture_reads_the_enclosure_teleop_uses():
    from arm_station.blocks import picture
    path = WS / 'src' / 'arm_description' / 'config' / 'enclosure.yaml'
    box = picture.read_enclosure(path)
    # The file's own numbers, not copies: the box changed on 2026-11-10 and
    # will again once the real one is measured.
    params = yaml.safe_load(path.read_text())['enclosure']['ros__parameters']
    assert box == (params['interior_min'], params['interior_max'])
    # The floor, where joint 1 begins, since 2026-11-30 (base_link's 0 before).
    assert box[0][:2] == [-v for v in box[1][:2]] and box[0][2] == pytest.approx(0.070)
    assert picture.read_enclosure('/nonexistent/enclosure.yaml') is None


def test_the_extension_ships_and_uses_the_bridges_port():
    from arm_station.blocks import launcher, node
    text = launcher.EXTENSION.read_text()
    assert f"ws://localhost:{node.DEFAULT_PORT}" in text
    for key in ("reply.picture", "reply.model", "createBitmapSkin", "'video'",
                "http://localhost:8000"):
        assert key in text, key
    # It loads exactly the files the bridge serves, in that order.
    from arm_station.blocks import node as bridge
    assert f"const THREE_FILES = {list(bridge.VENDOR_FILES)!r}".replace('"', "'") in text
    for request in ("do: 'move'", "do: 'gripper'", "do: 'home'", "do: 'stop'",
                    "do: 'to'", "do: 'above'", "do: 'down_until'", "do: 'speed'",
                    "do: 'point'", "do: 'say'", "do: 'reset'", "request.do = 'sim'"):
        assert request in text, request
    _, _, menus = _extension_info()
    assert set(menus['speeds']) == set(br.SPEEDS)
    assert set(menus['pointing']) == set(br.LOCKS)
    assert set(br.DIRECTIONS) == set(
        ['forward', 'back', 'left', 'right', 'up', 'down'])
    for direction in br.DIRECTIONS:
        assert f"'{direction}'" in text, direction


# --- the floor a program counts up from (2026-11-30) -----------------------------
#
# The enclosure's floor is 0.070 m up in base_link, where joint 1 begins, not
# base_link's 0. A program's z is height over the floor, as base_link's z was
# over the old one: "move to ... z 2" is 2 squares over the floor, and
# "Stopped 1 square up" is one square over it.

FLOOR = yaml.safe_load((WS / 'src' / 'arm_description' / 'config' / 'enclosure.yaml')
                       .read_text())['enclosure']['ros__parameters']['interior_min'][2]


def test_a_programs_z_is_up_from_the_floor():
    assert FLOOR == pytest.approx(0.070)
    kind, point = br.parse({'do': 'to', 'x': 4, 'y': -1, 'z': 2}, FLOOR)
    assert kind == 'to' and point == pytest.approx((0.20, -0.05, FLOOR + 0.10))
    # x and y are from the base, as they were.
    assert br.parse({'do': 'to', 'x': 4, 'y': -1, 'z': 2})[1] == pytest.approx((0.20, -0.05, 0.10))


def test_stopped_says_how_far_up_from_the_floor():
    runner, arm = br.BlockRunner(), Arm()
    arm.world.floor = FLOOR
    arm.world.tool = (0.2, 0.0, FLOOR + 0.2)
    assert runner.start('down_until', None, arm.world) is None
    move = arm.advance

    def advance(feed):
        # The teleop floor: the tool goes no lower than 5 cm over the floor.
        move(feed)
        x, y, z = arm.world.tool
        arm.world.tool = (x, y, max(z, FLOOR + 0.05))
    arm.advance = advance
    result, _ = run(runner, arm)
    assert result.ok and result.said == 'Stopped 1 square up.', result


def test_the_picture_says_where_the_floor_is_walls_or_not():
    from arm_station.blocks import picture
    box = picture.read_enclosure(WS / 'src' / 'arm_description' / 'config' / 'enclosure.yaml')
    for shown in (box, None):
        body = picture.message([[0, 0, 0], [0.1, 0, 0.2]], [], [0.1, 0, 0.2], shown,
                               floor=box[0][2])['picture']
        assert body['floor'] == pytest.approx(FLOOR)
    # The bridge sends its enclosure's floor, and the runner's world has it.
    text = (WS / 'src' / 'arm_station' / 'arm_station' / 'blocks' / 'node.py').read_text()
    assert 'self.floor = self.box[0][2] if self.box is not None else 0.0' in text
    for call in ('br.parse(request, self.floor)', 'floor=self.floor)',
                 'links, axis, self.floor)'):
        assert call in text, call


def test_the_stage_counts_z_up_from_the_floor():
    """The extension's tool and thing reporters, its corner words and its floor."""
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    assert "typeof arm.floor === 'number' ? arm.floor : 0" in text
    assert 'z ${sq(tool[2] - floorZ())} squares' in text
    assert 'inSquares(arm.tool[i] - (i === 2 ? floorZ() : 0))' in text
    assert 'inSquares(thing.centre[i] - (i === 2 ? floorZ() : 0))' in text
    assert '[FLOOR[0][0], FLOOR[0][1], floorZ()]' in text
