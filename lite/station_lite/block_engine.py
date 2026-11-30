"""
Block code's engine in Station Lite: block_bridge's job, and TurboWarp's of running it. D-069.

On the station a block program runs in TurboWarp, which sends each arm
block to arm_station's `block_bridge` over a WebSocket on localhost; the
bridge turns it into a gamepad-like feed with `blocks/runner.py` and
publishes it on /station/code/joy, where the GUI moves its own CONTROLS
from it (resources/gamepads/code.yaml), only while its BLOCK CODE is on.
The bridge does the scene's blocks itself, through twin_scene. Lite's
program is made in Lite's own window (block_pane.py) and run here, in the
same process; nothing listens on a port (docs/station-lite.md s5).

    blocks/runner.py   each arm block, tick by tick, and what it says when
                       it ends: unchanged, as the bridge runs it
    blocks/scene.py    "move above", where a thing is, colours by name
    the scene's blocks the scene player's `edit` and `reset` (scene_player.py),
                       twin_scene's own changes to its SceneWorld
    the feed           /station/code/joy, built as the bridge's publish()
                       builds it; the GUI's BLOCK CODE gate and code layout
                       take it from there, unchanged

**A program** is a tree of blocks (block_catalogue.py), each step carrying
its `id` for the window to light. It runs as one generator (`_run`), which
pauses where a program waits: an arm block until the runner ends it, a
wait, and every turn of a loop, once a tick, as Scratch does, so that
"forever" never holds the robot side. A block that fails ends the program
and says why, as the station's blocks do (arm_blocks.js's finish). Values
(reporters and yes-or-no blocks) are worked out when the step that holds
them runs, from what the arm and the scene report and the program's
variables.

**The gate** is block_bridge's, less what Lite cannot have: a program may
drive only while BLOCK CODE is on (ENABLED_TOPIC, which the GUI latches)
and teleop is running (its mode heard). There is no real arm in Lite and
no connection to lose. As in the bridge, the feed rests SETTLE_S after the
gate opens.

What the runner is told (its World) comes from what Lite's robot side
publishes, as block_bridge reads it, except that the tool's place and
teleop's control frame are found from /joint_states, the description and
/tf (arm_view.Frames), where the bridge asks a TF listener Lite has not.

`run` and `stop` are called from the GUI's thread and `report` read
there; all else runs on the robot side, beside the scene player.
"""

import math
import random
import threading
import time

from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data, ReliabilityPolicy
from sensor_msgs.msg import JointState, Joy
from std_msgs.msg import Bool, String
from tf2_msgs.msg import TFMessage

from arm_station.blocks import runner as br
from arm_station.blocks import scene
from station_lite import block_catalogue as cat
from station_lite import robot_view
from station_lite.arm_view import _transform, Frames

# block_bridge's (arm_station/blocks/node.py), held equal by test_blocks.py.
TOPIC = '/station/code/joy'
ENABLED_TOPIC = '/station/code/enabled'
TICK_HZ = 20.0
SETTLE_S = 0.3
CONTROL_FRAME = 'control_frame'
TIP_FRAME = 'tcp'
SCENE_STATE_TOPIC = '/station/sim_scene/state'
SAY_TOPIC = '/station/sound/say'
SAID_READY = 'Ready.'
SAID_NO_CODE_MODE = 'Switch on BLOCK CODE on the station.'
SAID_NO_TELEOP = "The arm's controls are not running on the station."
SAID_GATE_CLOSED = 'Block code was switched off on the station.'
SAID_NO_RESET = "The simulation didn't put the blocks back."
SAID_RESET = 'The blocks are back where they started.'
# Lite's own.
SAID_FINISHED = 'The program finished.'
SAID_STOPPED_BY_PROGRAM = 'The program stopped itself.'
SAID_EMPTY = 'There are no blocks to run. Drag some in first.'
SAID_NO_SCENE = 'There is no simulation scene yet.'
MAX_WAIT_S = 600.0
RESTART_TIMEOUT_S = 5.0
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
REQUEST = QoSProfile(depth=1, durability=DurabilityPolicy.VOLATILE,
                     reliability=ReliabilityPolicy.RELIABLE)
AXIS_INDEX = {'forward': 0, 'left': 1, 'up': 2}

# The arm's steps: a block's kind -> block_bridge's request, from its values.
ARM_STEPS = {
    'move': lambda v: {'do': 'move', 'direction': str(v('direction')),
                       'squares': number(v('squares'))},
    'to': lambda v: {'do': 'to', 'x': number(v('x')), 'y': number(v('y')), 'z': number(v('z'))},
    'above': lambda v: {'do': 'above', 'thing': str(v('thing'))},
    'down_until': lambda v: {'do': 'down_until'},
    'point': lambda v: {'do': 'point', 'to': str(v('to'))},
    'home': lambda v: {'do': 'home'},
    'speed': lambda v: {'do': 'speed', 'to': str(v('to'))},
    'invisible_walls': lambda v: {'do': 'walls', 'on': str(v('on')) != 'off'},
    'gripper': lambda v: {'do': 'gripper', 'to': str(v('to'))},
}


class _Failed(Exception):
    """A block that cannot be done: the program ends, and says this."""


class _Stop(Exception):
    """The program's own "stop the program"."""


def _lite_words(said: str) -> str:
    """blocks/scene.py's sentence, but where it names the station's cameras window, Lite's."""
    return SAID_NO_SCENE if said == scene.SAID_NO_TWIN else said


def said_waited(seconds) -> str:
    return f'Waited {seconds:g} second{"" if seconds == 1 else "s"}.'


def number(value) -> float:
    """A value as a number, as Scratch casts one: yes 1, no 0, words that are no number 0."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else 0.0
    try:
        out = float(str(value).strip())
    except ValueError:
        return 0.0
    return out if math.isfinite(out) else 0.0


def is_number(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    try:
        float(str(value).strip())
    except ValueError:
        return False
    return bool(str(value).strip())


def truth(value) -> bool:
    """A value as yes or no, as Scratch casts one; an empty yes-or-no slot is no."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() not in ('', '0', 'false')


def compare(a, b) -> int:
    """-1, 0 or 1: as numbers where both are, else as words, any case (Scratch's compare)."""
    if is_number(a) and is_number(b):
        x, y = number(a), number(b)
    else:
        x, y = str(a).strip().lower(), str(b).strip().lower()
    return (x > y) - (x < y)


def shown(value):
    """A value as the program shows it: whole numbers without their .0."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def squares(metres) -> float:
    """arm_blocks.js's inSquares: metres in grid squares, to a tenth."""
    return round(metres / br.SQUARE_M, 1)


class BlockEngine(Node):
    """Runs a program of blocks: the arm through the station's runner, the scene through Lite's."""

    def __init__(self, tool: str, scene_player=None):
        super().__init__('block_bridge')
        self.tool = tool
        self.scene_player = scene_player
        self._lock = threading.Lock()
        self._enabled = False
        self._mode = None
        self._homes = 0
        self._flags = {'halted': False, 'blocked': False, 'walls': None}
        self._words = {'heading_lock': None, 'speed': None}
        self._positions = {}
        self._tf = {}
        self._description = None
        self._model = None
        self._scene = None
        self._asked = None          # ('run', program) or ('stop',), for the next tick
        self._program = None        # the running program's generator
        self.ready_since = None
        self.runner = br.BlockRunner()
        self.variables = {}
        self.message = ''
        self.last_added = ''
        self._ready = False
        from arm_station.blocks import words
        self.phrases = list(words.load(words.DEFAULT_FILE).phrases)
        self._kinds_for = (None, [])
        self._report = {'ready': False, 'gate': SAID_NO_CODE_MODE, 'running': False,
                        'block': None, 'said': '', 'ok': True, 'things': [], 'kinds': [],
                        'phrases': list(self.phrases), 'variables': {}, 'generation': 0}
        self.create_subscription(Bool, ENABLED_TOPIC, self._on_enabled, LATCHED)
        self.create_subscription(String, '/arm_teleop/mode', self._on_mode, LATCHED)
        for name in ('halted', 'blocked'):
            self.create_subscription(Bool, f'/arm_teleop/{name}',
                                     lambda msg, n=name: self._set_flag(n, msg.data), LATCHED)
        self.create_subscription(Bool, '/arm_teleop/enclosure',
                                 lambda msg: self._set_flag('walls', msg.data), LATCHED)
        for name in ('heading_lock', 'speed'):
            self.create_subscription(String, f'/arm_teleop/{name}',
                                     lambda msg, n=name: self._set_word(n, msg.data), LATCHED)
        self.create_subscription(String, '/robot_description', self._on_description, LATCHED)
        self.create_subscription(JointState, '/joint_states', self._on_joints,
                                 qos_profile_sensor_data)
        self.create_subscription(TFMessage, '/tf', self._on_tf, 100)
        try:
            from arm_interfaces.msg import SceneState
            self.create_subscription(SceneState, SCENE_STATE_TOPIC, self._on_scene, LATCHED)
        except ImportError:
            pass
        self.pub = self.create_publisher(Joy, TOPIC, qos_profile_sensor_data)
        self.say_pub = self.create_publisher(String, SAY_TOPIC, REQUEST)
        self.create_timer(1.0 / TICK_HZ, self.tick)

    # --- what the arm reports -------------------------------------------------

    def _on_enabled(self, msg):
        with self._lock:
            self._enabled = bool(msg.data)

    def _on_mode(self, msg):
        with self._lock:
            if msg.data == 'HOME' and self._mode != 'HOME':
                self._homes += 1
            self._mode = msg.data

    def _set_flag(self, name, value):
        with self._lock:
            self._flags[name] = bool(value)

    def _set_word(self, name, value):
        with self._lock:
            self._words[name] = value

    def _on_description(self, msg):
        with self._lock:
            if msg.data != self._description:
                self._description = msg.data
                self._model = None

    def _on_joints(self, msg):
        with self._lock:
            self._positions.update(zip(msg.name, msg.position))

    def _on_tf(self, msg):
        with self._lock:
            for t in msg.transforms:
                self._tf[t.child_frame_id] = (t.header.frame_id, _transform(t.transform))

    def _on_scene(self, msg):
        view = scene.from_msg(msg, time.monotonic())
        with self._lock:
            self._scene = view

    # --- the GUI's calls (its thread) ------------------------------------------

    def run(self, program) -> None:
        """Run `program` (a list of steps, block_catalogue's), stopping whatever runs now."""
        with self._lock:
            self._asked = ('run', program)

    def stop(self) -> None:
        with self._lock:
            self._asked = ('stop',)

    def report(self) -> dict:
        """ready, gate (its sentence), running, block (the step running), said, ok,
        things and kinds ([(name, label)]), phrases, variables."""
        with self._lock:
            return dict(self._report)

    # --- what the arm and the scene say now ---------------------------------------

    def gate(self):
        with self._lock:
            enabled, mode = self._enabled, self._mode
        if not enabled:
            return False, SAID_NO_CODE_MODE
        if mode is None:
            return False, SAID_NO_TELEOP
        return True, SAID_READY

    def world(self) -> br.World:
        with self._lock:
            description, positions = self._description, dict(self._positions)
            tf, view = dict(self._tf), self._scene
            if description and self._model is None:
                self._model = robot_view.RobotModel(description)
            model = self._model
            flags, words, mode, homes = dict(self._flags), dict(self._words), \
                self._mode, self._homes
        tool = basis = None
        if model is not None:
            frames = Frames(model.link_poses(positions), tf)
            tip, turn = frames.pose(TIP_FRAME), frames.pose(CONTROL_FRAME)
            if tip is not None:
                tool = tuple(float(v) for v in tip[:3, 3])
            if turn is not None:
                basis = tuple(tuple(float(v) for v in row) for row in turn[:3, :3])
        now = time.monotonic()
        current = scene.current(view, now)
        return br.World(now=now, tool=tool, move_basis=basis, mode=mode,
                        halted=flags['halted'], blocked=flags['blocked'],
                        gripper=positions.get('gripper_joint'), homes=homes,
                        heading_lock=words['heading_lock'], speed=words['speed'],
                        walls=flags['walls'], end_effector=self.tool, magnet=None,
                        held=current.held if current is not None and current.held else None)

    def view(self):
        """The scene as its state last said, or None."""
        with self._lock:
            return scene.current(self._scene, time.monotonic())

    def _kinds(self, view):
        """[(name, label)]: what the scene can add, its own first (sim_scenes.kinds_for)."""
        name = view.scene if view is not None else None
        if self._kinds_for[0] != name and self.scene_player is not None:
            import sim_scenes
            from pathlib import Path
            try:
                share = Path(self.scene_player._dir).parent.parent
                kinds = sim_scenes.load_catalogue(sim_scenes.catalogue_file(share))
                offered = [(k.name, k.label) for k in sim_scenes.kinds_for(kinds, name or '')]
            except (OSError, sim_scenes.SceneError):
                offered = []
            self._kinds_for = (name, offered)
        return self._kinds_for[1]

    # --- the tick (robot side) ----------------------------------------------------

    def tick(self):
        now = time.monotonic()
        with self._lock:
            asked, self._asked = self._asked, None
        if asked is not None:
            self._end_program()
            if asked[0] == 'run':
                if asked[1]:
                    self.variables, self.message, self.last_added = {}, '', ''
                    self._program = self._run(list(asked[1]))
                    self._tell(running=True, said='', ok=True, block=None)
                else:
                    self._tell(running=False, said=SAID_EMPTY, ok=False, block=None)
            else:
                self._tell(running=False, said=br.SAID_CANCELLED, ok=False, block=None)
        ready, said = self.gate()
        self._ready = ready
        feed = br.Feed()
        if not ready:
            self.ready_since = None
            if self._program is not None:
                self._end_program()
                self._tell(running=False, said=SAID_GATE_CLOSED, ok=False, block=None)
        elif self.ready_since is None or now - self.ready_since < SETTLE_S:
            if self.ready_since is None:
                self.ready_since = now
        elif self._program is not None:
            if self.runner.busy:
                feed, result = self.runner.step(self.world())
                if result is not None:
                    feed = self._advance(result)
            else:
                feed = self._advance(None)
        self._publish(feed, ready)
        view = self.view()
        self._tell(ready=ready, gate=said,
                   things=[(t.name, t.label) for t in view.things] if view is not None else [],
                   kinds=self._kinds(view),
                   variables={k: shown(v) for k, v in self.variables.items()})

    def _advance(self, value) -> br.Feed:
        """Run the program on to its next pause, handing it `value` (an arm block's Result)."""
        while True:
            try:
                wanted = self._program.send(value)
            except StopIteration:
                self._program = None
                self._tell(running=False, said=SAID_FINISHED, ok=True, block=None)
                return br.Feed()
            except _Stop:
                self._program = None
                self._tell(running=False, said=SAID_STOPPED_BY_PROGRAM, ok=True, block=None)
                return br.Feed()
            except _Failed as failed:
                self._program = None
                self.get_logger().info(f'block {self._report["block"]}: {failed}')
                self._tell(running=False, said=str(failed), ok=False)
                return br.Feed()
            if wanted[0] == 'tick':
                return br.Feed()
            early = self.runner.start(wanted[1], wanted[2], self.world())
            if early is None:
                return br.Feed()
            value = early

    def _end_program(self):
        self.runner.cancel()
        if self._program is not None:
            self._program.close()
        self._program = None

    # --- the program ----------------------------------------------------------------

    def _run(self, steps):
        for step in steps:
            yield from self._step(step)

    def _step(self, block):
        kind = block.get('kind')
        if kind not in cat.BLOCKS or cat.BLOCKS[kind][1] in cat.VALUE_SHAPES:
            raise _Failed('That is not a block the arm knows.')
        self._tell(block=block.get('id'))

        def value(name):
            return self.value(block.get(name))

        if kind in ARM_STEPS:
            yield from self._arm(ARM_STEPS[kind](value))
        elif kind == 'wait':
            seconds = number(value('seconds'))
            if not 0 <= seconds <= MAX_WAIT_S:
                raise _Failed(f'Wait 0 to {MAX_WAIT_S:g} seconds.')
            self._say(said_waited(shown(seconds)))
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                yield ('tick',)
        elif kind == 'wait_until':
            while not truth(value('cond')):
                yield ('tick',)
        elif kind == 'repeat':
            for _ in range(max(0, int(round(number(value('times')))))):
                yield from self._run(block.get('body', []))
                yield ('tick',)
        elif kind == 'repeat_until':
            while not truth(value('cond')):
                yield from self._run(block.get('body', []))
                yield ('tick',)
        elif kind == 'while':
            while truth(value('cond')):
                yield from self._run(block.get('body', []))
                yield ('tick',)
        elif kind == 'forever':
            while True:
                yield from self._run(block.get('body', []))
                yield ('tick',)
        elif kind == 'if':
            if truth(value('cond')):
                yield from self._run(block.get('body', []))
        elif kind == 'if_else':
            yield from self._run(block.get('body' if truth(value('cond')) else 'else', []))
        elif kind == 'stop':
            raise _Stop()
        elif kind == 'set_var':
            self.variables[str(block.get('var'))] = value('value')
        elif kind == 'change_var':
            name = str(block.get('var'))
            self.variables[name] = number(self.variables.get(name, 0)) + number(value('value'))
        elif kind == 'say':
            text = str(value('text')).strip()
            if text:
                self.say_pub.publish(String(data=text))
            self._say(f'"{text}"')
        elif kind == 'reset_scene':
            if self.scene_player is None or not self.scene_player.reset():
                raise _Failed(SAID_NO_RESET)
            self._say(SAID_RESET)
            yield ('tick',)
        elif kind == 'restart_scene':
            yield from self._sim('restart')
        else:
            yield from self._scene_step(kind, value)

    def _arm(self, request):
        """One of the arm's blocks, through the runner; the program waits for it."""
        try:
            kind, args = br.parse(request)
            if kind == 'above':
                kind, args = 'to', scene.above(
                    scene.usable(self._latest_view(), time.monotonic()), args)
        except br.CommandError as error:
            raise _Failed(str(error)) from None
        except scene.SceneError as error:
            raise _Failed(_lite_words(str(error))) from None
        result = yield ('arm', kind, args)
        self._say(result.said)
        if not result.ok:
            raise _Failed(result.said)

    def _scene_step(self, kind, value):
        """The Things and World blocks: block_bridge's _sim, on Lite's scene player."""
        if kind == 'add_thing':
            colour = str(value('colour')).strip().lower()
            rgba, word = (None, '') if colour == scene.NORMAL else self._colour(colour)
            yield from self._sim('add', name=str(value('what')), rgba=rgba, colour_name=word,
                                 x=self._metres(value('x'), 'x'),
                                 y=self._metres(value('y'), 'y'),
                                 z=self._metres(value('z'), 'height'))
        elif kind == 'move_thing':
            yield from self._sim('move', name=self._thing(value('thing')),
                                 x=self._metres(value('x'), 'x'), y=self._metres(value('y'), 'y'))
        elif kind == 'colour_thing':
            rgba, word = self._colour(value('colour'))
            yield from self._sim('colour', name=self._thing(value('thing')), rgba=rgba,
                                 colour_name=word)
        elif kind == 'remove_thing':
            yield from self._sim('remove', name=self._thing(value('thing')))
        elif kind == 'background':
            yield from self._sim('background', name=str(value('to')))
        elif kind == 'sky_colour':
            rgba, word = self._colour(value('colour'))
            yield from self._sim('ground' if value('which') == 'ground' else 'sky', rgba=rgba,
                                 colour_name=word)
        elif kind == 'light':
            yield from self._sim('light', name=str(value('to')))
        elif kind == 'light_colour':
            rgba, word = self._colour(value('colour'))
            yield from self._sim('light', name='colour', rgba=rgba, colour_name=word)
        elif kind in ('walls', 'grid'):
            yield from self._sim(kind, on=str(value('show')) != 'hide')
        else:
            raise _Failed('That is not a block the arm knows.')

    def _sim(self, action, **fields):
        if self.scene_player is None:
            raise _Failed(SAID_NO_SCENE)
        ok, said, name = self.scene_player.edit(action, **fields)
        self._say(said)
        if not ok:
            raise _Failed(said)
        if name:
            self.last_added = name
        if action == 'restart':
            started = time.monotonic()
            while self.scene_player.built != self.scene_player.wanted:
                if time.monotonic() - started > RESTART_TIMEOUT_S:
                    raise _Failed(SAID_NO_RESET)
                yield ('tick',)
            self._say('The scene is back as it began.')
        # A tick for the scene's state to say what changed, before the next
        # block looks for a thing by its name.
        yield ('tick',)

    def _colour(self, value):
        try:
            return scene.colour(value)
        except scene.SceneError as error:
            raise _Failed(str(error)) from None

    @staticmethod
    def _metres(value, axis):
        if not is_number(value) and not isinstance(value, bool):
            raise _Failed(f'Where? Put a number of squares in "{axis}".')
        return number(value) * br.SQUARE_M

    def _latest_view(self):
        with self._lock:
            return self._scene

    def _thing(self, wanted) -> str:
        """A thing's name, from its name or label: the scene player's world first,
        where a thing just added already is."""
        wanted = str(wanted).strip()
        world = self.scene_player.world if self.scene_player is not None else None
        if world is None:
            raise _Failed(SAID_NO_SCENE)
        names = list(world.blocks) + [p.name for p in world.scene.platforms]
        key = scene.label(wanted).lower()
        for name in names:
            if name.lower() == wanted.lower() or scene.label(name).lower() == key:
                return name
        # blocks/scene.py's own words for it (scene.find).
        raise _Failed(f'There is no {scene.label(wanted)} in this mission.')

    # --- values ----------------------------------------------------------------------

    def value(self, given):
        """A field's value: as typed or chosen, or what the value block in it says now."""
        if not isinstance(given, dict):
            return given
        kind = given.get('kind')

        def value(name):
            return self.value(given.get(name))
        if kind == 'tool_at':
            tool = self.world().tool
            return squares(tool[AXIS_INDEX.get(value('axis'), 2)]) if tool is not None else ''
        if kind == 'is_ready':
            return self._ready
        if kind == 'said':
            return self.message
        if kind in ('is_holding', 'holding', 'goal_met', 'tower_height'):
            view = self.view()
            if kind == 'is_holding':
                return bool(view is not None and view.held)
            if kind == 'holding':
                return scene.label(view.held) if view is not None and view.held else ''
            if kind == 'goal_met':
                return bool(view is not None and view.goal_met)
            return len(view.tower) if view is not None else 0
        if kind == 'last_added':
            return self.last_added
        if kind == 'thing_at':
            view = self.view()
            try:
                thing = scene.find(view, str(value('thing'))) if view is not None else None
            except scene.SceneError:
                thing = None
            return squares(thing.centre[AXIS_INDEX.get(value('axis'), 0)]) if thing else ''
        if kind in ('plus', 'minus', 'times', 'divide'):
            a, b = number(value('a')), number(value('b'))
            if kind == 'divide':
                return shown(a / b) if b else (math.inf if a > 0 else -math.inf if a < 0 else 0)
            return shown({'plus': a + b, 'minus': a - b, 'times': a * b}[kind])
        if kind == 'random':
            a, b = number(value('a')), number(value('b'))
            low, high = min(a, b), max(a, b)
            if low.is_integer() and high.is_integer():
                return random.randint(int(low), int(high))
            return random.uniform(low, high)
        if kind == 'round':
            return int(round(number(value('a'))))
        if kind in ('more', 'less', 'equal'):
            order = compare(value('a'), value('b'))
            return {'more': order > 0, 'less': order < 0, 'equal': order == 0}[kind]
        if kind == 'and':
            return truth(value('a')) and truth(value('b'))
        if kind == 'or':
            return truth(value('a')) or truth(value('b'))
        if kind == 'not':
            return not truth(value('a'))
        if kind == 'var':
            return shown(self.variables.get(str(given.get('var')), 0))
        return ''

    # --- what the window reads ----------------------------------------------------------

    def _say(self, text):
        self.message = text
        self._tell(said=text, ok=True)

    def _tell(self, **changed):
        with self._lock:
            before = dict(self._report)
            self._report.update(changed)
            if any(before.get(k) != v for k, v in changed.items()):
                self._report['generation'] += 1

    def _publish(self, feed: br.Feed, running: bool) -> None:
        """block_bridge's publish(), as it builds the feed."""
        msg = Joy()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'block_code'
        msg.axes = [float(feed.levels.get(a, 0.0)) if running else 0.0 for a in br.AXES]
        msg.buttons = [int(running)] + [int(running and b in feed.buttons)
                                        for b in br.BUTTONS[1:]]
        self.pub.publish(msg)
