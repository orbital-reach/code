"""What one Scratch block does to the arm, a tick at a time (D-050).

No Qt, no rclpy and no sockets, like `control/gamepad.py`: this is the half
that decides what the program's feed should hold, which is the half worth
testing exhaustively. `blocks/node.py` gives it what the arm reports and
publishes what it answers.

**A block drives the arm the way a person does: through the CONTROLS.** The
runner's output is a gamepad-like feed - a level per axis and a few buttons -
which `block_bridge` publishes on /station/code/joy. The GUI moves its own
on-screen controls from it through `resources/gamepads/code.yaml`, exactly as
it does for the F310 (D-027) and the panel (D-047), and stays the one /joy
publisher. So the enclosure, STOP, the speed row and every lock apply to a
program with no code here.

**Directions are the room's, not the head's.** Point the head moves along
a frame carried by the gripper (`arm_teleop/control_frame.py`), so on its
own Move stick "up" is up only while the head is level. A block means the
base's axes, as CARTESIAN did: forward +x, left +y, up +z. The runner
reads teleop's `control_frame` from TF - its rotation is where each Move
axis goes (`_triad_rotation`) - and holds the mix of the three axes that
points the move that way. On the CONTROLS the Move stick then sits
off-centre, the way a person would push it.

**A distance is measured, never timed.** A move holds its axes until the
tool's own position, from TF, has gone that far along the direction - the
distance from where the block started, projected on it. It slows over the
last RAMP_M so the arm's lag does not carry it past. How close it comes is
measured on the mock stack in docs/block-coding.md, not promised.

**A block that cannot finish says why and stops.** STOP pressed, the arm
going somewhere else, the walls refusing or nothing moving at all each end
the block with a sentence a student can read. Nothing waits forever.

**Every move is a straight line**: a direction and how far ("move up 2 squares"),
or to a point ("move to", and "move above" a thing in the simulation, which
the node turns into a point from the scene, `blocks/scene.py`). "Move down
until it stops" is the same line, where stopping is what it is for. Pointing
the gripper presses the CONTROLS' head locks and waits for the arm to have
turned.
"""

from dataclasses import dataclass, field
import math

# The feed's names, which resources/gamepads/code.yaml maps to /joy
# semantics. Held here so the node and the layout agree on one list.
AXES = ('forward', 'left', 'up', 'gripper')
BUTTONS = ('running', 'home', 'head', 'lock_level', 'lock_down', 'lock_free',
           'speed_slow', 'speed_normal', 'speed_fast', 'speed_fastest', 'walls')

# direction -> a unit vector in base_link. The Move axes, in the control
# frame, are forward, left, up - x, y, z - in that order (control_frame.py).
DIRECTIONS = {
    'forward': (1.0, 0.0, 0.0), 'back': (-1.0, 0.0, 0.0),
    'left': (0.0, 1.0, 0.0), 'right': (0.0, -1.0, 0.0),
    'up': (0.0, 0.0, 1.0), 'down': (0.0, 0.0, -1.0),
}
MOVE_AXES = ('forward', 'left', 'up')
# As the blocks and the stage's corner name them: base_link's x, y and z.
AXIS_LETTERS = {'forward': 'x', 'left': 'y', 'up': 'z'}

# m. One square of the floor grid, which the blocks count in: "move up 2
# squares", "move to x 4 y 0 z 3" (the operator, 2026-10-29). arm_gazebo's
# sim_scenes.GRID_SQUARE_M is the same (test_blocks.py checks the two).
# x and y are from the arm's base; z is up from the FLOOR, which is not
# base_link's 0 since 2026-11-30 but the enclosure's, 70 mm up where joint 1
# begins (World.floor). Until then base_link's z was the height off the
# floor, so a program's numbers mean what they always did.
SQUARE_M = 0.05

# The longest single move a block may ask for, in squares. The enclosure
# stops the arm long before this; it is here so a typo of 500 is refused,
# not attempted.
MAX_MOVE_SQUARES = 6
# "Move to": how far from the base a point may be asked for, each way, in
# squares. The enclosure is 7.6 squares (38.1 cm) each side and 15.7 high
# (arm_description's enclosure.yaml: since 2026-11-10, and 78.7 cm high
# since 2026-11-18).
MAX_POINT_SQUARES = 12


def squares(metres) -> str:
    """A length as a student reads it: '1 square', '2.5 squares'."""
    n = round(metres / SQUARE_M, 1)
    n = 0.0 if n == 0 else n
    return f'{n:g} square' + ('' if n == 1 else 's')
# "Move down until it stops" goes at most this far.
MAX_DOWN_M = 0.30
# "Got there" within this of the point; further, it says how far it got.
THERE_M = 0.005

# Speeds a program may pick: the CONTROLS' speed row, as /arm_teleop/speed
# names each level, and the feed's button that asks for it. Not the stick's
# level: teleop caps each tick's joint motion by the row's level, and a stick
# at 0.35 hit that cap as a full one did - 4 cm took 4.6 s against 4.4 s on
# the mock stack (2026-10-28, docs/block-coding.md s9.5).
SPEEDS = {'slow': 'speed_slow', 'normal': 'speed_normal', 'fast': 'speed_fast',
          'fastest': 'speed_fastest'}
SPEED_START_S = 2.0

# Pointing the gripper: (the feed's button, what /arm_teleop/heading_lock
# then says), from arm_teleop's joy_contract.yaml buttons 0-2.
LOCKS = {'level': ('lock_level', 'ground-parallel'),
         'down': ('lock_down', 'ground-facing'),
         'free': ('lock_free', 'none')}
# How long the arm may take to take up a lock, and to say it has.
POINT_START_S = 2.0
POINT_TIMEOUT_S = 20.0
# Done once the tool has been still this long after the lock was taken.
POINT_STILL_S = 0.5
# Close enough to let go. The arm's lag carries it a little further, so a
# move then waits for the tool to come to rest - still to within SETTLED_M
# for SETTLED_S, or SETTLE_MAX_S at most - and answers with where it
# stopped, not where it let go.
DONE_M = 0.001
SETTLED_M = 0.0003
SETTLED_S = 0.2
SETTLE_MAX_S = 1.0
# The last stretch of a move, slowed in proportion to what is left, and the
# slowest it goes there: below that the arm crawls and the stall check fires.
RAMP_M = 0.015
MIN_LEVEL = 0.2

# No progress of STALL_M in STALL_S means the arm is not going there - the
# walls, a lock or a pose it cannot reach. Not counted for the first
# START_GRACE_S, while the command is still on its way.
STALL_M = 0.002
STALL_S = 1.5
START_GRACE_S = 1.0

# The gripper: done once its joint has moved less than GRIPPER_STILL_RAD in
# GRIPPER_STILL_S - at the end of its travel, or closed on something.
GRIPPER_STILL_RAD = 0.002
GRIPPER_STILL_S = 0.4
GRIPPER_TIMEOUT_S = 6.0
# The magnet (D-057): done once /magnet/state says what was asked. The real
# one answered in about 0.15 s (D-037), the screen arm's stand-in at once.
MAGNET_TIMEOUT_S = 3.0

# How long a button is held. /joy buttons are edge-triggered and the GUI's
# mapper presses on the edge; three ticks is what keyboard_teleop holds.
PRESS_TICKS = 3
# HOME: how long the arm may take to say it started, and to get there.
HOME_START_S = 2.0
HOME_TIMEOUT_S = 60.0
# The same for leaving One joint for Point the head before a move.
MODE_SWITCH_S = 2.0

# Arm modes, as /arm_teleop/mode says them.
HEAD = 'HEAD'
JOINT_EDIT = 'JOINT_EDIT'
HOME = 'HOME'

# What a block answers, in the student's words. One place, so the extension
# shows the same sentence the tests hold.
SAID_STOPPED = 'STOP is on. Press STOP again on the station to go on.'
SAID_STOP_PRESSED = 'Someone pressed STOP.'
SAID_NO_POSITION = "The station can't see where the arm is."
SAID_CANT_GO = "The arm can't go there."
SAID_WALLS = "The arm can't go there: it would hit the invisible walls."
SAID_BUSY_MODE = 'The arm is busy. Wait for it to finish.'
SAID_WALLS_OFF = ('The invisible walls are off. The arm can go anywhere it can '
                  'reach, even into the floor.')
SAID_WALLS_ON = 'The invisible walls are on.'
SAID_WALLS_UNKNOWN = "The station can't tell whether the invisible walls are on."
SAID_MODE_CHANGED = 'The arm was switched to something else.'
SAID_NO_GRIPPER = 'There is no gripper on the arm.'
SAID_NO_MAGNET = 'There is no magnet on the arm.'
SAID_MAGNET = {True: 'The magnet is on.', False: 'The magnet is off.'}
SAID_MAGNET_SILENT = "The magnet didn't answer."
SAID_HOME_DIDNT_START = "The arm didn't start going home."
SAID_TOO_SLOW = 'The arm took too long.'
SAID_CANCELLED = 'Stopped.'
SAID_CANT_POINT = ("The arm can't point the gripper that way here. "
                   'Move it somewhere with more room first.')
SAID_POINTED = {'level': 'The gripper is level.',
                'down': 'The gripper points down.',
                'free': 'The gripper can turn freely.'}


@dataclass
class World:
    """What the arm reports, as the node last heard it. None is not heard."""

    now: float = 0.0
    tool: tuple | None = None       # tcp position in base_link, metres
    # teleop's control_frame in base_link, as rows of its rotation matrix:
    # column i is where Move axis i goes. None until TF has it.
    move_basis: tuple | None = None
    mode: str | None = None
    halted: bool = False
    blocked: bool = False           # /arm_teleop/blocked
    gripper: float | None = None    # the gripper joint's position, rad
    # How many times teleop's mode has turned to HOME, counted as each mode
    # is heard. An arm already home is in HOME for a tick or two only, which
    # sampling the mode at 20 Hz missed: the starter project's first "go home"
    # failed with SAID_HOME_DIDNT_START (docs/block-coding.md s9.5).
    homes: int = 0
    heading_lock: str | None = None  # /arm_teleop/heading_lock
    speed: str | None = None         # /arm_teleop/speed
    walls: bool | None = None        # /arm_teleop/enclosure: the invisible walls hold
    # The tool the arm flies with now, power/tool.py's word, from
    # /station/arm/tool (D-057); the magnet's state, /magnet/state; and
    # what the simulation says is held, a thing's name.
    end_effector: str | None = None
    magnet: bool | None = None
    held: str | None = None
    # m, base_link: the enclosure's floor, which a program's z counts up
    # from (SQUARE_M). 0.070 since 2026-11-30; 0.0 is base_link's own.
    floor: float = 0.0


@dataclass
class Feed:
    """What /station/code/joy should hold this tick, running aside."""

    levels: dict = field(default_factory=lambda: {a: 0.0 for a in AXES})
    buttons: set = field(default_factory=set)


@dataclass(frozen=True)
class Result:
    """How a block ended: ok, and what to tell the student."""

    ok: bool
    said: str
    moved_cm: float | None = None


class CommandError(ValueError):
    """A request the runner will not start, with the student's sentence."""


def parse(request: dict, floor: float = 0.0):
    """A request from the extension, checked. Raises CommandError.

    Returns (kind, args): ('move', (direction, metres)), ('gripper', open?),
    ('home', None), ('to', (x, y, z) metres in base_link, the program's z
    counted up from `floor`, base_link's m), ('above', thing name),
    ('down_until', None), ('speed', name) or ('point', 'level' | 'down' |
    'free'). 'above' is the node's to turn into 'to', from the scene.
    """
    if not isinstance(request, dict):
        raise CommandError('That is not a block the arm knows.')
    kind = request.get('do')
    if kind == 'move':
        direction = request.get('direction')
        if direction not in DIRECTIONS:
            raise CommandError(f'The arm cannot move {direction!r}.')
        n = request.get('squares')
        if isinstance(n, bool) or not isinstance(n, (int, float)) \
                or not math.isfinite(n):
            raise CommandError('How far? Put a number of squares in the block.')
        if n < 0:
            raise CommandError('Use a positive number of squares, and pick '
                               'the direction from the list.')
        if n > MAX_MOVE_SQUARES:
            raise CommandError(f'That is too far for one block. '
                               f'Move at most {MAX_MOVE_SQUARES:g} squares at a time.')
        return 'move', (direction, n * SQUARE_M)
    if kind == 'gripper':
        to = request.get('to')
        if to not in ('open', 'close'):
            raise CommandError('The gripper can open or close.')
        return 'gripper', to == 'open'
    if kind == 'magnet':
        to = request.get('to')
        if to not in ('on', 'off'):
            raise CommandError('The magnet can be on or off.')
        return 'magnet', to == 'on'
    if kind == 'home':
        return 'home', None
    if kind == 'to':
        point = []
        for axis in MOVE_AXES:
            letter = AXIS_LETTERS[axis]
            n = request.get(letter)
            if isinstance(n, bool) or not isinstance(n, (int, float)) \
                    or not math.isfinite(n):
                raise CommandError(f'Where to? Put a number of squares in "{letter}".')
            if abs(n) > MAX_POINT_SQUARES:
                raise CommandError(f'{letter} {n:g} is outside where the arm can go. '
                                   f'Use {MAX_POINT_SQUARES:g} squares or less.')
            point.append(n * SQUARE_M + (floor if axis == 'up' else 0.0))
        return 'to', tuple(point)
    if kind == 'above':
        thing = request.get('thing')
        if not isinstance(thing, str) or not thing.strip():
            raise CommandError('Above what? Pick a thing from the list.')
        return 'above', thing.strip()
    if kind == 'down_until':
        return 'down_until', None
    if kind == 'speed':
        speed = request.get('to')
        if speed not in SPEEDS:
            raise CommandError('The speed can be slow, normal, fast or fastest.')
        return 'speed', speed
    if kind == 'walls':
        on = request.get('on')
        if not isinstance(on, bool):
            raise CommandError('The invisible walls can be on or off.')
        return 'walls', on
    if kind == 'point':
        lock = request.get('to')
        if lock not in LOCKS:
            raise CommandError('The gripper can point down, stay level, or turn freely.')
        return 'point', lock
    raise CommandError('That is not a block the arm knows.')


def _along(a, b, direction) -> float:
    """How far b is from a along a unit direction, in metres."""
    return sum((bi - ai) * di for ai, bi, di in zip(a, b, direction))


def axis_levels(basis, direction, level) -> dict:
    """The Move axes' levels that push the tool along a base direction.

    The control frame's rotation R takes a push on the axes to a move in
    base_link, so the push for a direction d is R^T d, scaled to `level`.
    R is a rotation, so no axis comes out past the level.
    """
    return {axis: level * sum(basis[row][col] * direction[row] for row in range(3))
            for col, axis in enumerate(MOVE_AXES)}


class BlockRunner:
    """One block at a time: started, stepped every tick, ended with a Result."""

    def __init__(self):
        self._job = None

    @property
    def busy(self) -> bool:
        return self._job is not None

    def start(self, kind, args, world: World):
        """Begin a block. Returns a Result at once if it cannot start, else None."""
        if self._job is not None:
            return Result(False, SAID_BUSY_MODE)
        if world.halted:
            return Result(False, SAID_STOPPED)
        if kind == 'move':
            direction, metres = args
            job = _Move((DIRECTIONS[direction], metres, False), world)
        elif kind == 'to':
            job = _MoveTo(args, world)
        elif kind == 'down_until':
            job = _Move((DIRECTIONS['down'], MAX_DOWN_M, True), world)
        elif kind == 'gripper' and world.end_effector == 'magnet':
            # The gripper's blocks work the magnet, as its controls do on the
            # station (D-037): close is on.
            job = _Magnet(not args, world)
        else:
            job = {'gripper': _Gripper, 'magnet': _Magnet, 'home': _Home,
                   'point': _Point, 'speed': _Speed, 'walls': _Walls}[kind](args, world)
        early = job.check_start(world)
        if early is not None:
            return early
        self._job = job
        return None

    def step(self, world: World):
        """(Feed, Result or None) for this tick. The Result ends the block."""
        if self._job is None:
            return Feed(), None
        if world.halted:
            return self._end(Result(False, SAID_STOP_PRESSED))
        feed, result = self._job.step(world)
        if result is not None:
            return self._end(result)
        return feed, None

    def cancel(self, said: str = SAID_CANCELLED):
        """Let go now. The Result to answer the running block with, or None."""
        if self._job is None:
            return None
        self._job = None
        return Result(False, said)

    def _end(self, result):
        self._job = None
        return Feed(), result


class _Job:
    def __init__(self, args, world):
        self.started = world.now
        self.press = None          # (button, ticks left)
        self.mode_asked = None

    def check_start(self, world):
        return None

    def _into_head(self, world, feed):
        """Get the arm into Point the head first, as a person would switch.

        (in HEAD now, Result or None): from One joint it presses the CONTROLS'
        Point the head and waits for the arm to say HEAD.
        """
        if world.mode == JOINT_EDIT:
            if self.mode_asked is None:
                self.mode_asked = world.now
                self.press = ('head', PRESS_TICKS)
                self._pressing(feed)
                return False, None
            if world.now - self.mode_asked > MODE_SWITCH_S:
                return False, Result(False, SAID_BUSY_MODE)
            return False, None
        if world.mode != HEAD:
            return False, Result(False, SAID_MODE_CHANGED)
        if self.mode_asked is not None:
            # The block's clock starts in HEAD, not when it was asked for.
            self.mode_asked = None
            self._restart(world)
        return True, None

    def _restart(self, world):
        self.started = world.now

    def _pressing(self, feed) -> bool:
        """Hold the current press for its ticks. True while it is held."""
        if self.press is None:
            return False
        button, ticks = self.press
        feed.buttons.add(button)
        self.press = (button, ticks - 1) if ticks > 1 else None
        return True


class _Move(_Job):
    """A straight line: (unit direction in base_link, metres, until_stopped).

    until_stopped: the move is "until it stops", so stopping is the answer
    it wanted, not a failure.
    """

    def __init__(self, args, world):
        super().__init__(args, world)
        self.direction, self.target, self.until_stopped = args
        self.origin = world.tool
        # Down until it stops, with the magnet on: catching something stops
        # it too (D-057), as the magnet would on a real block.
        self.catch = until_catch(args, world)
        self.caught = None
        self.best = 0.0
        self.best_at = world.now
        self.let_go = None          # (when, where) the axes were let go

    def _restart(self, world):
        self.started = self.best_at = world.now

    def check_start(self, world):
        if world.tool is None or world.move_basis is None:
            return Result(False, SAID_NO_POSITION)
        if world.mode not in (HEAD, JOINT_EDIT):
            return Result(False, SAID_BUSY_MODE)
        if self.target <= DONE_M:
            return Result(True, 'Moved 0 squares.', 0.0)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        in_head, failed = self._into_head(world, feed)
        if not in_head:
            return feed, failed
        if world.tool is None or world.move_basis is None:
            return feed, Result(False, SAID_NO_POSITION)

        moved = _along(self.origin, world.tool, self.direction)
        if self.let_go is not None:
            return feed, self._settle(world, moved)
        if self.catch and world.held:
            self.caught = world.held
            self.let_go = (world.now, world.tool, world.now)
            return feed, None
        left = self.target - moved
        if left <= DONE_M:
            self.let_go = (world.now, world.tool, world.now)
            return feed, None
        if moved > self.best + STALL_M:
            self.best, self.best_at = moved, world.now
        elif world.now - self.started > START_GRACE_S \
                and world.now - self.best_at > STALL_S:
            if self.until_stopped:
                return feed, Result(True, f'Stopped {squares(world.tool[2] - world.floor)} up.',
                                    moved * 100)
            said = SAID_WALLS if world.blocked else SAID_CANT_GO
            return feed, Result(False, f'{said} (moved {squares(moved)})', moved * 100)
        level = max(MIN_LEVEL, min(1.0, left / RAMP_M))
        feed.levels.update(axis_levels(world.move_basis, self.direction, level))
        return feed, None

    def _settle(self, world, moved):
        """Axes let go: the Result once the tool is still, else None."""
        since, where, still_since = self.let_go
        if math.dist(where, world.tool) > SETTLED_M:
            self.let_go = (since, world.tool, world.now)
            still_since = world.now
        if world.now - still_since >= SETTLED_S or world.now - since >= SETTLE_MAX_S:
            return self._done(world, moved)
        return None

    def _done(self, world, moved):
        if self.caught:
            return Result(True, f'Stopped: the magnet has the {self.caught.replace("_", " ")}.',
                          moved * 100)
        if self.until_stopped:
            return Result(True, f'Went down {squares(moved)} without stopping.',
                          moved * 100)
        return Result(True, f'Moved {squares(moved)}.', moved * 100)


def until_catch(args, world) -> bool:
    """Whether a move should stop when the magnet catches something: down
    until it stops, the magnet on, and nothing held yet."""
    _, _, until_stopped = args
    return (until_stopped and world.end_effector == 'magnet'
            and world.magnet is True and not world.held)


class _Magnet(_Job):
    """The magnet on (True) or off (D-057): the gripper's axis pushed the way
    magnet_teleop reads it, closing for on (D-037), until /magnet/state says
    so. Once per push: the axis is let go when the block ends."""

    def __init__(self, args, world):
        super().__init__(args, world)
        self.on = bool(args)

    def check_start(self, world):
        if world.end_effector != 'magnet':
            return Result(False, SAID_NO_MAGNET)
        return None

    def step(self, world):
        feed = Feed()
        if world.end_effector != 'magnet':
            return feed, Result(False, SAID_NO_MAGNET)
        if world.magnet is self.on:
            return feed, Result(True, SAID_MAGNET[self.on])
        if world.now - self.started > MAGNET_TIMEOUT_S:
            return feed, Result(False, SAID_MAGNET_SILENT)
        feed.levels['gripper'] = -1.0 if self.on else 1.0
        return feed, None


class _MoveTo(_Move):
    """A straight line to a point in base_link, metres."""

    def __init__(self, point, world):
        self.point = tuple(point)
        direction, distance = (1.0, 0.0, 0.0), 0.0
        if world.tool is not None:
            offset = [p - t for p, t in zip(self.point, world.tool)]
            distance = math.hypot(*offset)
            if distance > 1e-9:
                direction = tuple(v / distance for v in offset)
        super().__init__((direction, distance, False), world)

    def check_start(self, world):
        if world.tool is not None and self.target <= THERE_M \
                and world.move_basis is not None and world.mode in (HEAD, JOINT_EDIT):
            return Result(True, 'Already there.', 0.0)
        return super().check_start(world)

    def _done(self, world, moved):
        miss = math.dist(self.point, world.tool)
        if miss <= THERE_M:
            return Result(True, 'Got there.', moved * 100)
        return Result(True, f'Got within {squares(miss)}.', moved * 100)


class _Speed(_Job):
    """The CONTROLS' speed row: press the level, wait for the arm to say it."""

    def __init__(self, speed, world):
        super().__init__(speed, world)
        self.speed = speed
        self.press = (SPEEDS[speed], PRESS_TICKS)

    def check_start(self, world):
        if world.speed == self.speed:
            return Result(True, f'Speed: {self.speed}.')
        if world.mode not in (HEAD, JOINT_EDIT):
            return Result(False, SAID_BUSY_MODE)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        if world.speed == self.speed:
            return feed, Result(True, f'Speed: {self.speed}.')
        if world.now - self.started > SPEED_START_S:
            return feed, Result(False, "The arm didn't change its speed.")
        return feed, None


class _Walls(_Job):
    """The CONTROLS' Invisible walls button, a toggle: pressed only when the
    walls are not already as asked, then wait for teleop to say so."""

    def __init__(self, on, world):
        super().__init__(on, world)
        self.on = on
        self.press = ('walls', PRESS_TICKS)

    def _done(self):
        return Result(True, SAID_WALLS_ON if self.on else SAID_WALLS_OFF)

    def check_start(self, world):
        if world.walls is None:
            return Result(False, SAID_WALLS_UNKNOWN)
        if world.walls == self.on:
            return self._done()
        if world.mode not in (HEAD, JOINT_EDIT):
            return Result(False, SAID_BUSY_MODE)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        if world.walls == self.on:
            return feed, self._done()
        if world.now - self.started > SPEED_START_S:
            return feed, Result(False, "The invisible walls didn't change.")
        return feed, None


class _Point(_Job):
    """Point the gripper: the CONTROLS' head lock, then wait for the turn."""

    def __init__(self, lock, world):
        super().__init__(lock, world)
        self.lock = lock
        self.button, self.wanted = LOCKS[lock]
        self.pressed_at = None
        self.seen = False
        self.last = world.tool
        self.still_since = world.now

    def check_start(self, world):
        if world.tool is None:
            return Result(False, SAID_NO_POSITION)
        if world.mode not in (HEAD, JOINT_EDIT):
            return Result(False, SAID_BUSY_MODE)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        in_head, failed = self._into_head(world, feed)
        if not in_head:
            return feed, failed
        if self.pressed_at is None:
            self.pressed_at = world.now
            self.press = (self.button, PRESS_TICKS)
            self._pressing(feed)
            return feed, None
        if world.heading_lock == self.wanted:
            self.seen = True
        elif self.seen or world.now - self.pressed_at > POINT_START_S:
            # Taken and then let go: the arm stopped turning partway.
            return feed, Result(False, SAID_CANT_POINT)
        if world.tool is not None and (
                self.last is None or math.dist(self.last, world.tool) > SETTLED_M):
            self.last, self.still_since = world.tool, world.now
        if self.seen and world.now - self.still_since >= POINT_STILL_S \
                and world.now - self.pressed_at >= POINT_STILL_S:
            return feed, Result(True, SAID_POINTED[self.lock])
        if world.now - self.pressed_at > POINT_TIMEOUT_S:
            return feed, Result(False, SAID_TOO_SLOW)
        return feed, None


class _Gripper(_Job):
    def __init__(self, args, world):
        super().__init__(args, world)
        self.opening = args
        self.last = world.gripper
        self.still_since = world.now

    def check_start(self, world):
        if world.gripper is None:
            return Result(False, SAID_NO_GRIPPER)
        return None

    def step(self, world):
        feed = Feed()
        if world.gripper is None:
            return feed, Result(False, SAID_NO_GRIPPER)
        if abs(world.gripper - self.last) > GRIPPER_STILL_RAD:
            self.last, self.still_since = world.gripper, world.now
        elif world.now - self.started > START_GRACE_S \
                and world.now - self.still_since > GRIPPER_STILL_S:
            return feed, Result(True, 'Opened.' if self.opening else 'Closed.')
        if world.now - self.started > GRIPPER_TIMEOUT_S:
            return feed, Result(True, 'Opened.' if self.opening else 'Closed.')
        feed.levels['gripper'] = 1.0 if self.opening else -1.0
        return feed, None


class _Home(_Job):
    def __init__(self, args, world):
        super().__init__(args, world)
        # Already on its way home (GO HOME on the station): wait for it,
        # because a second press of the toggle would cancel it.
        self.seen_home = world.mode == HOME
        self.homes_before = world.homes
        if not self.seen_home:
            self.press = ('home', PRESS_TICKS)

    def check_start(self, world):
        if world.mode not in (HEAD, JOINT_EDIT, HOME):
            return Result(False, SAID_BUSY_MODE)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        if world.homes > self.homes_before:
            self.seen_home = True
        if world.mode == HOME:
            self.seen_home = True
            if world.now - self.started > HOME_TIMEOUT_S:
                return feed, Result(False, SAID_TOO_SLOW)
            return feed, None
        if self.seen_home:
            return feed, Result(True, 'Home.')
        if world.now - self.started > HOME_START_S:
            return feed, Result(False, SAID_HOME_DIDNT_START)
        return feed, None
