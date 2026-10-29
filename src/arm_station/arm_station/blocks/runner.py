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
"""

from dataclasses import dataclass, field
import math

# The feed's names, which resources/gamepads/code.yaml maps to /joy
# semantics. Held here so the node and the layout agree on one list.
AXES = ('forward', 'left', 'up', 'gripper')
BUTTONS = ('running', 'home', 'head')

# direction -> a unit vector in base_link. The Move axes, in the control
# frame, are forward, left, up - x, y, z - in that order (control_frame.py).
DIRECTIONS = {
    'forward': (1.0, 0.0, 0.0), 'back': (-1.0, 0.0, 0.0),
    'left': (0.0, 1.0, 0.0), 'right': (0.0, -1.0, 0.0),
    'up': (0.0, 0.0, 1.0), 'down': (0.0, 0.0, -1.0),
}
MOVE_AXES = ('forward', 'left', 'up')

# The longest single move a block may ask for. The enclosure stops the arm
# long before this; it is here so a typo of 500 is refused, not attempted.
MAX_MOVE_CM = 30.0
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
SAID_MODE_CHANGED = 'The arm was switched to something else.'
SAID_NO_GRIPPER = 'There is no gripper on the arm.'
SAID_HOME_DIDNT_START = "The arm didn't start going home."
SAID_TOO_SLOW = 'The arm took too long.'
SAID_CANCELLED = 'Stopped.'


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


def parse(request: dict):
    """A request from the extension, checked. Raises CommandError.

    Returns (kind, args): ('move', (direction, metres)), ('gripper', open?)
    or ('home', None).
    """
    if not isinstance(request, dict):
        raise CommandError('That is not a block the arm knows.')
    kind = request.get('do')
    if kind == 'move':
        direction = request.get('direction')
        if direction not in DIRECTIONS:
            raise CommandError(f'The arm cannot move {direction!r}.')
        cm = request.get('cm')
        if isinstance(cm, bool) or not isinstance(cm, (int, float)) \
                or not math.isfinite(cm):
            raise CommandError('How far? Put a number of centimetres in the block.')
        if cm < 0:
            raise CommandError('Use a positive number of centimetres, and pick '
                               'the direction from the list.')
        if cm > MAX_MOVE_CM:
            raise CommandError(f'That is too far for one block. '
                               f'Move at most {MAX_MOVE_CM:g} cm at a time.')
        return 'move', (direction, cm / 100.0)
    if kind == 'gripper':
        to = request.get('to')
        if to not in ('open', 'close'):
            raise CommandError('The gripper can open or close.')
        return 'gripper', to == 'open'
    if kind == 'home':
        return 'home', None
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
        job = {'move': _Move, 'gripper': _Gripper, 'home': _Home}[kind](args, world)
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

    def check_start(self, world):
        return None

    def _pressing(self, feed) -> bool:
        """Hold the current press for its ticks. True while it is held."""
        if self.press is None:
            return False
        button, ticks = self.press
        feed.buttons.add(button)
        self.press = (button, ticks - 1) if ticks > 1 else None
        return True


class _Move(_Job):
    def __init__(self, args, world):
        super().__init__(args, world)
        direction, self.target = args
        self.direction = DIRECTIONS[direction]
        self.origin = world.tool
        self.best = 0.0
        self.best_at = world.now
        self.mode_asked = None
        self.let_go = None          # (when, where) the axes were let go

    def check_start(self, world):
        if world.tool is None or world.move_basis is None:
            return Result(False, SAID_NO_POSITION)
        if world.mode not in (HEAD, JOINT_EDIT):
            return Result(False, SAID_BUSY_MODE)
        if self.target <= DONE_M:
            return Result(True, 'Moved 0 cm.', 0.0)
        return None

    def step(self, world):
        feed = Feed()
        if self._pressing(feed):
            return feed, None
        if world.mode == JOINT_EDIT:
            # One joint first: the CONTROLS' Point the head, as a person
            # would switch, and the move starts once the arm says HEAD.
            if self.mode_asked is None:
                self.mode_asked = world.now
                self.press = ('head', PRESS_TICKS)
                self._pressing(feed)
                return feed, None
            if world.now - self.mode_asked > MODE_SWITCH_S:
                return feed, Result(False, SAID_BUSY_MODE)
            return feed, None
        if world.mode != HEAD:
            return feed, Result(False, SAID_MODE_CHANGED)
        if self.mode_asked is not None:
            # The move's clock starts in HEAD, not when it was asked for.
            self.mode_asked = None
            self.started = self.best_at = world.now
        if world.tool is None or world.move_basis is None:
            return feed, Result(False, SAID_NO_POSITION)

        moved = _along(self.origin, world.tool, self.direction)
        if self.let_go is not None:
            return feed, self._settle(world, moved)
        left = self.target - moved
        if left <= DONE_M:
            self.let_go = (world.now, world.tool, world.now)
            return feed, None
        if moved > self.best + STALL_M:
            self.best, self.best_at = moved, world.now
        elif world.now - self.started > START_GRACE_S \
                and world.now - self.best_at > STALL_S:
            said = SAID_WALLS if world.blocked else SAID_CANT_GO
            return feed, Result(False, f'{said} (moved {moved * 100:.1f} cm)', moved * 100)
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
            return Result(True, f'Moved {moved * 100:.1f} cm.', moved * 100)
        return None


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
