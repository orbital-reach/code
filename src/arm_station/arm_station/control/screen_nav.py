"""SCREEN MODE's decisions (D-079): no Qt and no ROS, like `gamepad.py`.

Panel switch 6 off (on until 2026-12-02: panel.yaml's wiring.flipped), the
arm is frozen and the panel drives the screen: one
stick moves a pointer, one jumps from box to box, one scrolls, Open gripper
presses and Close gripper goes back. `ui/screen_pointer.py` draws it and
does the presses; this is the half that decides, and the half a child meets:

- **which box a push lands on** (`jump`),
- **how fast the pointer goes** (`PointerMotion`),
- **how a held stick repeats** (`Repeater`),
- **when the arm is frozen and let go** (`ScreenFreeze`).

**Made for children (the user, 2026-11-21: "actually intuivite to use for
kids").** What that means here, each held by `test_screen_nav.py`:

- **One push, one box.** Held, the jump repeats, but only after a pause and
  then slowly (`JUMP_DELAY_S`, `JUMP_EVERY_S`), so a stick held a moment
  too long does not run away down the page. Never three a second or more,
  the panel's lights' rule for anything flashing at children.
- **"Right" is the next box in the same row**, not merely the nearest box
  to the right: a box level with this one wins over a nearer one a row
  down. Only when nothing is level does the nearest box that way win, with
  sideways distance counted heavily against it, and only a box within
  `CONE_DEG` of the push counts as "that way" at all: a box barely right
  of this one and far below it is "down", and pushing right does not go
  there (first written without the cone, and its test caught that).
- **A sloppy push is read as meant.** The panel's sticks are four switches
  each, so a push to the right often closes "up" as well. The direction is
  read `JUMP_SETTLE_S` after the first switch closes, and a diagonal goes
  to the nearest box that way, or, with none there, the nearer of its two
  straight neighbours. Once a push has a direction, brushing a second
  switch does not change it; only letting go does.
- **The pointer starts slow, so a small button can be hit, and speeds up
  while held, so the screen can be crossed** (`PointerMotion`).

Every time and speed below is ESTIMATED, chosen 2026-11-21 and not yet
tried by a child: watch a few and change them here.
"""

from dataclasses import dataclass
import math

# --- boxes, and where a jump lands ---------------------------------------------

# Sideways distance against distance ahead, for a box not level with this
# one: Android's focus search weights the distance ahead 13 to 1 squared,
# and that rule is the one children already know from tablets and TVs.
AHEAD_WEIGHT = 13.0
# A box not level with this one is "that way" only within this angle of the
# push, centre to centre. ESTIMATED.
CONE_DEG = 60.0


@dataclass(frozen=True)
class Box:
    """A rectangle in screen pixels, y down."""

    left: float
    top: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height

    @property
    def cx(self) -> float:
        return self.left + self.width / 2

    @property
    def cy(self) -> float:
        return self.top + self.height / 2

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def screen_direction(x: float, y: float) -> tuple:
    """A stick's (x right, y up) as a screen direction (dx, dy), y down."""
    return (_sign(round(x)), -_sign(round(y)))


def _ahead(src: Box, dst: Box, d: tuple) -> bool:
    """Whether dst lies the way d points from src (Android's isCandidate)."""
    dx, dy = d
    if dx > 0:
        return (src.left < dst.left or src.right <= dst.left) and src.right < dst.right
    if dx < 0:
        return (src.right > dst.right or src.left >= dst.right) and src.left > dst.left
    if dy > 0:
        return (src.top < dst.top or src.bottom <= dst.top) and src.bottom < dst.bottom
    return (src.bottom > dst.bottom or src.top >= dst.bottom) and src.top > dst.top


def _level(src: Box, dst: Box, d: tuple) -> bool:
    """Whether dst is level with src across d: their sides overlap, or, for
    the pointer (a box of no size), dst's side spans it."""
    if d[0]:
        if src.height == 0:
            return dst.top <= src.top < dst.bottom
        return min(src.bottom, dst.bottom) - max(src.top, dst.top) > 0
    if src.width == 0:
        return dst.left <= src.left < dst.right
    return min(src.right, dst.right) - max(src.left, dst.left) > 0


def _in_cone(src: Box, dst: Box, d: tuple) -> bool:
    ahead = (dst.cx - src.cx) * d[0] + (dst.cy - src.cy) * d[1]
    return ahead > 0 and _across(src, dst, d) <= ahead * math.tan(math.radians(CONE_DEG))


def _gap(src: Box, dst: Box, d: tuple) -> float:
    """How far ahead dst starts, from src's leading edge; 0 if they overlap."""
    dx, dy = d
    if dx > 0:
        return max(0.0, dst.left - src.right)
    if dx < 0:
        return max(0.0, src.left - dst.right)
    if dy > 0:
        return max(0.0, dst.top - src.bottom)
    return max(0.0, src.top - dst.bottom)


def _across(src: Box, dst: Box, d: tuple) -> float:
    return abs(dst.cy - src.cy) if d[0] else abs(dst.cx - src.cx)


def _straight(boxes, src, skip, d):
    level, other = [], []
    for i, box in enumerate(boxes):
        if i == skip or not _ahead(src, box, d):
            continue
        gap, across = _gap(src, box, d), _across(src, box, d)
        tie = (box.top, box.left)
        if _level(src, box, d):
            level.append(((gap, across, tie), i))
        elif _in_cone(src, box, d):
            other.append(((AHEAD_WEIGHT * gap * gap + across * across, tie), i))
    if level:
        return min(level)[1]
    if other:
        return min(other)[1]
    return None


def _diagonal(boxes, src, skip, d):
    dx, dy = d
    found = []
    for i, box in enumerate(boxes):
        if i == skip:
            continue
        ox, oy = box.cx - src.cx, box.cy - src.cy
        if _sign(round(ox)) == dx and _sign(round(oy)) == dy:
            found.append(((math.hypot(ox, oy), box.top, box.left), i))
    if found:
        return min(found)[1]
    # Nothing that way: the nearer of the two straight neighbours.
    best = None
    for straight in ((dx, 0), (0, dy)):
        i = _straight(boxes, src, skip, straight)
        if i is not None:
            far = math.hypot(boxes[i].cx - src.cx, boxes[i].cy - src.cy)
            if best is None or far < best[0]:
                best = (far, i)
    return None if best is None else best[1]


def jump(boxes, current, direction, point=(0.0, 0.0)):
    """The index of the box a push lands on, or None: nothing that way.

    `boxes` is every box that can be pressed, `current` the index of the one
    the ring is on, or None to start from `point` (the pointer). `direction`
    is (dx, dy), each -1, 0 or 1, y down.
    """
    dx, dy = direction
    if not (dx or dy):
        return None
    if current is not None:
        src = boxes[current]
    else:
        src = Box(point[0], point[1], 0.0, 0.0)
    if dx and dy:
        return _diagonal(boxes, src, current, (dx, dy))
    return _straight(boxes, src, current, (dx, dy))


def _distance(box: Box, x: float, y: float) -> float:
    """From a point to the nearest edge of a box; 0 inside it."""
    dx = max(box.left - x, 0.0, x - box.right)
    dy = max(box.top - y, 0.0, y - box.bottom)
    return math.hypot(dx, dy)


def first_box(boxes, preferred=(), near=None):
    """Where the ring starts on a page: a box the page marks as its main
    one; else the box nearest `near` (the pointer: where the child was
    looking, as the page changed); else the biggest. Top-left first among
    equals. None for no boxes.

    Not the biggest when there is a pointer: the cameras window's PATH tab
    is as tall as the window, and the ring started there, on its edge, in
    the first try of this on the station's own pages."""
    if not boxes:
        return None
    for i in preferred:
        if 0 <= i < len(boxes):
            return i
    if near is not None:
        return min(range(len(boxes)),
                   key=lambda i: (_distance(boxes[i], *near), boxes[i].top, boxes[i].left))
    return min(range(len(boxes)),
               key=lambda i: (-boxes[i].width * boxes[i].height,
                              boxes[i].top, boxes[i].left))


# --- the pointer --------------------------------------------------------------------

# Pixels a second: slow enough to stop on a small button, then faster while
# held, to cross the screen. ESTIMATED.
POINTER_START_PX_S = 160.0
POINTER_TOP_PX_S = 1200.0
POINTER_RAMP_AFTER_S = 0.3
POINTER_RAMP_S = 1.2


class PointerMotion:
    """The pointer stick as a move, step by step."""

    def __init__(self):
        self._held_for = 0.0

    def speed(self) -> float:
        """Pixels a second, for how long the stick has been held."""
        ramp = (self._held_for - POINTER_RAMP_AFTER_S) / POINTER_RAMP_S
        ramp = min(1.0, max(0.0, ramp))
        return POINTER_START_PX_S + (POINTER_TOP_PX_S - POINTER_START_PX_S) * ramp

    def step(self, x: float, y: float, dt: float) -> tuple:
        """The move for `dt` seconds of the stick at (x right, y up), in
        screen pixels (y down). Let go, it starts slow again."""
        length = math.hypot(x, y)
        if length < 0.5 or dt <= 0:
            if length < 0.5:
                self._held_for = 0.0
            return (0.0, 0.0)
        distance = self.speed() * dt
        self._held_for += dt
        return (distance * x / length, -distance * y / length)


# --- a held stick as steps -------------------------------------------------------------

# The jump: read the push this long after its first switch closes, so two
# switches closed together are a diagonal; then, held, repeat after a pause,
# slowly. Under 3 a second. ESTIMATED.
JUMP_SETTLE_S = 0.06
JUMP_DELAY_S = 0.6
JUMP_EVERY_S = 0.4
# Scrolling: at once, then quicker. ESTIMATED.
SCROLL_SETTLE_S = 0.0
SCROLL_DELAY_S = 0.35
SCROLL_EVERY_S = 0.1


class Repeater:
    """A held direction as steps: one for the push, then, still held, more.

    `feed` is called often with the stick's screen direction, and returns
    the direction to step this call, or None.
    """

    def __init__(self, settle_s: float, delay_s: float, every_s: float):
        self.settle_s = settle_s
        self.delay_s = delay_s
        self.every_s = every_s
        self._pushed_at = None
        self._locked = None
        self._next_at = None

    def feed(self, direction: tuple, now: float):
        dx, dy = direction
        if not (dx or dy):
            self._pushed_at = self._locked = self._next_at = None
            return None
        if self._locked is not None and not self._shares(direction):
            # Swung straight through the middle to another way, too fast
            # for a reading at rest: a new push.
            self._locked = None
            self._pushed_at = now
        if self._pushed_at is None:
            self._pushed_at = now
        if self._locked is None:
            if now - self._pushed_at < self.settle_s:
                return None
            self._locked = (dx, dy)
            self._next_at = now + self.delay_s
            return self._locked
        if now >= self._next_at:
            # From now, not from when it was due: a late call never bursts.
            self._next_at = now + self.every_s
            return self._locked
        return None

    def _shares(self, direction) -> bool:
        lx, ly = self._locked
        dx, dy = direction
        return bool((lx and lx == dx) or (ly and ly == dy))


# --- the arm's freeze ----------------------------------------------------------------

class ScreenFreeze:
    """When SCREEN MODE freezes the arm, and when it lets it go (D-079).

    Every call answers what to ask teleop for on `/arm_teleop/set_halted`:
    True to freeze, False to let go, None for nothing.

    - SCREEN MODE on freezes the arm, unless it was frozen already, by Help
      say: then SCREEN MODE leaves it as it is, frozen, when it goes off.
    - While it is on, the arm stays frozen: a teleop that reports itself
      let go (a new arm stack starts unfrozen, or STOP pressed on screen)
      is frozen again, and that freeze is SCREEN MODE's own, let go as it
      ends: whoever let go wanted the arm free.
    - Help pressed during it toggles Help's freeze, as Help does flying
      (the user, 2026-12-04: Help to "work regardless" of switch 6). The
      arm stays frozen while SCREEN MODE is on either way; each press
      changes whether SCREEN MODE lets it go as it ends. (Help's own press
      toggles teleop, so it is kept out of /joy here, or it would let go
      of SCREEN MODE's freeze.)
    - SCREEN MODE off lets go of a freeze it made. The panel lost while it
      was on leaves the arm frozen: STOP on screen lets go.

    `holds` says whether the freeze is SCREEN MODE's own, and `help_frozen`
    whether Help's is on, for Help's light, which leaves SCREEN MODE's out.
    """

    def __init__(self):
        self.screen = False
        self.froze = False
        # SCREEN MODE off has asked to let go, and teleop not yet said so.
        self.letting_go = False
        self.halted = None     # what teleop last said; None before it has

    @property
    def holds(self) -> bool:
        """The arm's freeze is SCREEN MODE's own: let go as it ends, or
        just ended and being let go."""
        return (self.screen and self.froze) or self.letting_go

    @property
    def help_frozen(self) -> bool:
        """Help's freeze on: teleop frozen, and not by SCREEN MODE alone.
        From this one copy of what teleop said, never half-updated."""
        return self.halted is True and not self.holds

    def screen_on(self):
        self.screen = True
        self.letting_go = False
        if self.halted is True:
            self.froze = False
            return None
        self.froze = True
        return True

    def screen_off(self):
        self.screen = False
        if self.froze:
            self.froze = False
            self.letting_go = True
            return False
        return None

    def panel_lost(self):
        self.screen = False
        self.froze = False
        self.letting_go = False
        return None

    def freeze_pressed(self):
        """Help, pressed while SCREEN MODE is on: Help's freeze on or off."""
        self.froze = not self.froze
        return None if self.halted is True else True

    def halted_reported(self, halted: bool):
        self.halted = bool(halted)
        if not self.halted:
            self.letting_go = False
            if self.screen:
                self.froze = True
                return True
        return None


# --- the game ----------------------------------------------------------------------

def game_controls(state) -> tuple:
    """Exploration Descent from the panel (D-079): (lean, rocket), from a
    gamepad.ScreenState. Any stick leans (-1 left, +1 right) and any stick
    pushed up fires the rocket, and so does the click button held: three
    sticks and one button, so no child has to find the right one."""
    sticks = (state.pointer, state.jump, state.scroll)
    lean = _sign(sum(_sign(round(x)) for x, _ in sticks))
    rocket = state.click or any(round(y) > 0 for _, y in sticks)
    return lean, bool(rocket)
