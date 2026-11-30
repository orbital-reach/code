"""
BLOCK CODE in Lite, in parts: the blocks (block_catalogue.py), the pane (block_pane.py),
and the engine (block_engine.py), with the scene player's changes (scene_player.py).

test_blocks_runs.py runs a program through the whole window.
"""

import ast
import json
from pathlib import Path
import time

import pytest
from PyQt5.QtWidgets import QApplication

from station_lite import block_catalogue as cat
from station_lite import block_engine, block_pane

NODE = Path(__file__).resolve().parents[2] / 'src/arm_station/arm_station/blocks/node.py'
TOOL = 'adaptive_gripper'


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


class FakeEngine:
    def __init__(self):
        self.ran, self.stopped = [], 0

    def run(self, program):
        self.ran.append(program)

    def stop(self):
        self.stopped += 1

    def report(self):
        return {'ready': True, 'gate': '', 'running': False, 'block': None, 'said': '',
                'ok': True, 'things': [('red_block', 'red block'), ('pad', 'pad')],
                'kinds': [('block', 'block')], 'phrases': ['Hello!'], 'variables': {},
                'generation': 0}


# --- the blocks ------------------------------------------------------------------

def test_every_section_has_blocks_and_the_general_ones_are_there():
    sections = [s for s, _c, _d in cat.SECTIONS]
    assert sections == ['Arm', 'Gripper', 'Things', 'World', 'Mission', 'Control',
                        'Operators', 'Variables']
    for section in sections:
        assert any(cat.section_of(k) == section for k in cat.BLOCKS), section
    for kind in ('if', 'if_else', 'while', 'repeat', 'repeat_until', 'forever', 'wait_until',
                 'and', 'or', 'not', 'more', 'equal', 'set_var', 'change_var', 'var',
                 'background', 'sky_colour', 'light', 'add_thing', 'say', 'goal_met'):
        assert kind in cat.BLOCKS, kind


def test_no_field_hides_a_blocks_own_keys():
    for kind, (_s, _shape, _words, fields) in cat.BLOCKS.items():
        assert not {'kind', 'body', 'else', 'id'} & set(fields), kind


def test_every_arm_block_is_a_request_the_stations_runner_takes():
    from arm_station.blocks import runner
    for kind, make in block_engine.ARM_STEPS.items():
        block = cat.new_block(kind)
        request = make(lambda name, b=block: b.get(name))
        if kind != 'above':
            runner.parse(request)
        assert request['do'], kind


def test_the_engine_runs_every_step_and_works_out_every_value():
    handled = set(block_engine.ARM_STEPS) | {
        'wait', 'wait_until', 'repeat', 'repeat_until', 'while', 'forever', 'if', 'if_else',
        'stop', 'set_var', 'change_var', 'say', 'reset_scene', 'restart_scene', 'add_thing',
        'move_thing', 'colour_thing', 'remove_thing', 'background', 'sky_colour', 'light',
        'light_colour', 'walls', 'grid'}
    steps = {k for k, (_s, shape, _w, _f) in cat.BLOCKS.items() if shape not in cat.VALUE_SHAPES}
    assert steps == handled, steps ^ handled
    source = Path(block_engine.__file__).read_text()
    for kind, (_s, shape, _w, _f) in cat.BLOCKS.items():
        if shape in cat.VALUE_SHAPES:
            assert f"'{kind}'" in source, kind


# --- the pane ---------------------------------------------------------------------

def test_the_palette_has_every_block_in_its_sections_order(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    kinds = [b.kind for b in pane.palette_blocks]
    assert sorted(kinds) == sorted(cat.BLOCKS)
    order = [s for s, _c, _d in cat.SECTIONS]
    assert [order.index(cat.section_of(k)) for k in kinds] == \
        sorted(order.index(cat.section_of(k)) for k in kinds)
    assert set(pane.section_buttons) == set(order)


def test_value_blocks_go_only_into_slots_that_take_them(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    pane.add('if', pane.script, 0)
    pane.add('move', pane.script, 1)
    if_block, move = pane.script.blocks()
    cond = if_block.fields[0]
    pane.fill(cond, 'plus')                  # a number is not a yes or no
    assert cond.value_block is None and pane.program[0]['cond'] is None
    pane.fill(cond, 'more')
    assert cond.value_block is not None and pane.program[0]['cond']['kind'] == 'more'
    squares = next(s for s in move.fields if s.name == 'squares')
    pane.fill(squares, 'plus')
    assert pane.program[1]['squares']['kind'] == 'plus'
    direction = next(s for s in move.fields if s.name == 'direction')
    pane.fill(direction, 'plus')             # a list of directions takes no value block
    assert direction.value_block is None


def test_a_value_block_moves_between_slots_and_its_x_takes_it_out(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    pane.add('to', pane.script, 0)
    to = pane.script.blocks()[0]
    x, y = to.fields[0], to.fields[1]
    pane.fill(x, 'random')
    random_block = x.value_block
    pane.move_value(random_block.ident, y)
    assert x.value_block is None and y.value_block is random_block
    assert pane.program[0]['x'] == 4 and pane.program[0]['y']['kind'] == 'random'
    pane.remove(random_block)
    assert y.value_block is None and pane.program[0]['y'] == 0


def test_steps_inside_an_if_and_its_else_carry_their_ids(qapp, tmp_path):
    engine = FakeEngine()
    pane = block_pane.BlockPane(engine, tmp_path)
    pane.add('if_else', pane.script, 0)
    branch = pane.script.blocks()[0]
    pane.add('home', branch.inner, 0)
    pane.add('wait', branch.otherwise, 0)
    pane.run()
    sent = engine.ran[-1][0]
    home, wait = branch.inner.blocks()[0], branch.otherwise.blocks()[0]
    assert sent['id'] == branch.ident
    assert sent['body'][0]['id'] == home.ident and sent['else'][0]['id'] == wait.ident
    assert 'id' not in pane.program[0]          # the program kept has none


def test_a_program_with_values_inside_reads_back_as_it_was(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    pane.add('while', pane.script, 0)
    loop = pane.script.blocks()[0]
    pane.fill(loop.fields[0], 'not')
    pane.fill(loop.fields[0].value_block.fields[0], 'goal_met')
    pane.add('change_var', loop.inner, 0)
    saved = json.loads((tmp_path / block_pane.PROGRAM_FILE).read_text())
    again = block_pane.BlockPane(FakeEngine(), tmp_path)
    assert again.program == saved
    cond = again.script.blocks()[0].fields[0].value_block
    assert cond.kind == 'not' and cond.fields[0].value_block.kind == 'goal_met'


def test_a_file_it_cannot_show_is_left_out(qapp, tmp_path):
    (tmp_path / block_pane.PROGRAM_FILE).write_text(json.dumps(
        [{'kind': 'home'}, {'kind': 'launch_rocket'}, 'nonsense', {'kind': 'plus'},
         {'kind': 'if', 'cond': {'kind': 'plus'}, 'body': [{'kind': 'nope'}, {'kind': 'move'}]}]))
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    assert [b['kind'] for b in pane.program] == ['home', 'if']
    assert pane.program[1]['cond'] is None                  # a number is no yes or no
    assert [b['kind'] for b in pane.program[1]['body']] == ['move']
    assert pane.program[1]['body'][0]['direction'] == 'up'  # its default filled in


def test_a_step_never_goes_into_itself(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    pane.add('repeat', pane.script, 0)
    pane.add('home', pane.script, 1)
    loop, home = pane.script.blocks()
    pane.move(home.ident, loop.inner, 0)
    assert [b['kind'] for b in pane.program[0]['body']] == ['home']
    pane.move(loop.ident, loop.inner, 0)
    assert [b['kind'] for b in pane.program] == ['repeat']


def test_the_lists_offer_what_the_scene_says(qapp, tmp_path):
    pane = block_pane.BlockPane(FakeEngine(), tmp_path)
    pane.add('above', pane.script, 0)
    pane.add('add_thing', pane.script, 1)
    above, add = pane.script.blocks()
    things = above.fields[0].widget
    assert [things.itemData(i) for i in range(things.count())] == ['red_block', 'pad']
    assert [things.itemText(i) for i in range(things.count())] == ['red block', 'pad']
    assert pane.program[0]['thing'] == 'red_block'
    what = next(s for s in add.fields if s.name == 'what').widget
    assert what.itemData(0) == 'block'


# --- the engine -------------------------------------------------------------------

def bridge_constants():
    """block_bridge's module-level literals, read from its source (it needs websockets)."""
    out = {}
    for node in ast.parse(NODE.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def test_the_engine_says_and_waits_as_block_bridge_does():
    theirs = bridge_constants()
    for name in ('TOPIC', 'ENABLED_TOPIC', 'TICK_HZ', 'SETTLE_S', 'CONTROL_FRAME',
                 'SCENE_STATE_TOPIC', 'SAY_TOPIC', 'SAID_READY', 'SAID_NO_CODE_MODE',
                 'SAID_NO_TELEOP', 'SAID_GATE_CLOSED', 'SAID_RESET', 'SAID_NO_RESET'):
        assert getattr(block_engine, name) == theirs[name], name


@pytest.fixture
def player(ros):
    from station_lite import stack
    from station_lite.scene_player import ScenePlayer
    made = ScenePlayer(stack.twin_description(TOOL), stack.park_tool(TOOL), stack.scene_dir())
    made.wanted = 'block_stacking'
    made.tick()
    return made


@pytest.fixture
def engine(ros, player):
    made = block_engine.BlockEngine(TOOL, player)
    made.published = []
    made._publish = lambda feed, running: made.published.append((feed, running))
    return made


def ready(engine):
    from std_msgs.msg import Bool, String
    engine._on_enabled(Bool(data=True))
    engine._on_mode(String(data='HEAD'))
    engine.ready_since = time.monotonic() - 1.0


def run(engine, program, ticks=400):
    ready(engine)
    engine.run(program)
    for _ in range(ticks):
        engine.tick()
        if engine.scene_player is not None:
            engine.scene_player.tick()
        if not engine.report()['running'] and engine._program is None:
            break
    return engine.report()


def step(kind, **fields):
    block = cat.new_block(kind)
    block.update(fields)
    return block


def test_nothing_drives_until_block_code_is_on_and_teleop_runs(engine):
    from std_msgs.msg import Bool, String
    assert engine.gate() == (False, block_engine.SAID_NO_CODE_MODE)
    engine._on_enabled(Bool(data=True))
    assert engine.gate() == (False, block_engine.SAID_NO_TELEOP)
    engine._on_mode(String(data='HEAD'))
    assert engine.gate() == (True, block_engine.SAID_READY)


def test_loops_ifs_and_variables(engine):
    count = {'kind': 'var', 'var': 'n'}
    report = run(engine, [
        step('set_var', var='n', value=0),
        step('repeat_until', cond={'kind': 'equal', 'a': count, 'b': 3},
             body=[step('change_var', var='n', value=1)]),
        step('if_else', cond={'kind': 'more', 'a': count, 'b': 2},
             body=[step('set_var', var='size', value='big')],
             **{'else': [step('set_var', var='size', value='small')]}),
        step('set_var', var='turns', value=0),
        step('while', cond={'kind': 'less', 'a': {'kind': 'var', 'var': 'turns'}, 'b': 4},
             body=[step('change_var', var='turns', value=2)]),
        step('if', cond={'kind': 'and', 'a': {'kind': 'not', 'a': None},
                         'b': {'kind': 'equal', 'a': 'Big', 'b': {'kind': 'var', 'var': 'size'}}},
             body=[step('set_var', var='checked', value='yes')]),
        step('if_else', cond={'kind': 'less', 'a': count, 'b': 1},
             body=[step('set_var', var='branch', value='then')],
             **{'else': [step('set_var', var='branch', value='else')]}),
    ])
    assert report['ok'] and report['said'] == block_engine.SAID_FINISHED, report
    assert report['variables'] == {'n': 3, 'size': 'big', 'turns': 4, 'checked': 'yes',
                                   'branch': 'else'}


def test_forever_runs_until_the_program_stops_itself(engine):
    report = run(engine, [step('forever', body=[
        step('change_var', var='n', value=1),
        step('if', cond={'kind': 'equal', 'a': {'kind': 'var', 'var': 'n'}, 'b': 5},
             body=[step('stop')])])])
    assert report['said'] == block_engine.SAID_STOPPED_BY_PROGRAM and report['ok']
    assert report['variables'] == {'n': 5}


def test_waiting_for_what_never_comes_holds_nothing_up_and_stop_ends_it(engine):
    report = run(engine, [step('wait_until', cond={'kind': 'goal_met'})], ticks=30)
    assert report['running']
    engine.stop()
    engine.tick()
    assert not engine.report()['running']


def test_operators_work_out_as_scratchs(engine):
    value = engine.value
    assert value({'kind': 'plus', 'a': 2, 'b': {'kind': 'times', 'a': '3', 'b': 4}}) == 14
    assert value({'kind': 'divide', 'a': 7, 'b': 2}) == 3.5
    assert value({'kind': 'round', 'a': 2.6}) == 3
    assert value({'kind': 'equal', 'a': '10', 'b': 10.0}) is True
    assert value({'kind': 'less', 'a': '9', 'b': '10'}) is True       # as numbers
    assert value({'kind': 'equal', 'a': 'Apple', 'b': 'apple'}) is True
    assert value({'kind': 'or', 'a': None, 'b': {'kind': 'not', 'a': None}}) is True
    for _ in range(20):
        assert 1 <= value({'kind': 'random', 'a': 1, 'b': 3}) <= 3


def test_a_block_that_fails_ends_the_program_and_says_why(engine):
    report = run(engine, [step('move', direction='sideways'), step('home')])
    assert not report['running'] and not report['ok'] and 'sideways' in report['said']


def test_the_world_and_things_blocks_change_the_scene(engine, player):
    report = run(engine, [
        step('background', to='moon'),
        step('light', to='night'),
        step('add_thing', colour='red', what='block', x=4, y=2, z=0),
        step('move_thing', thing={'kind': 'last_added'}, x=3, y=-2),
        step('sky_colour', which='sky', colour='green'),
        step('grid', show='show'),
    ])
    assert report['ok'] and report['said'] == block_engine.SAID_FINISHED, report
    world = player.world
    assert world.scene.light == 'night'
    added = engine.last_added
    assert added in world.blocks
    x, y = world.blocks[added].pose[:2, 3]
    assert (round(x / 0.05), round(y / 0.05)) == (3, -2)
    assert any(d.name == 'grid' for d in world.scene.decor)
    sky = next(d for d in world.scene.decor if d.name == 'sky')
    assert tuple(sky.parts[0].rgba[:3]) == tuple(cat.scene.COLOURS['green'][:3])
    assert getattr(world, 'lite_edits', 0) >= 6
    report = run(engine, [step('remove_thing', thing=added)])
    assert report['ok'] and added not in player.world.blocks


def test_putting_the_blocks_back_and_starting_the_scene_over(engine, player):
    run(engine, [step('add_thing', colour='normal', what='block', x=4, y=2, z=0)])
    added = engine.last_added
    report = run(engine, [step('reset_scene')])
    assert report['ok'] and added in player.world.blocks          # what was added stays
    before = player.world
    report = run(engine, [step('restart_scene')])
    assert report['ok'], report
    assert player.world is not before and added not in player.world.blocks


def test_a_thing_that_is_not_there_is_said(engine):
    report = run(engine, [step('remove_thing', thing='purple_elephant')])
    assert not report['ok'] and 'purple elephant' in report['said']
