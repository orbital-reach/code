"""Lunar Lander's rules: the ground, the lander, and a game of several landings.

No Qt and no clock. `Game.step(dt, thrust, tilt)` is the whole game, so every
rule here - what counts as a landing, what a crash costs, what a score is - is
tested by calling it, and app.py only draws what it says and passes keys in.

Screen coordinates throughout: x to the right, y DOWN, in a world WIDTH x
HEIGHT units big that the window scales to fit. Gravity is therefore +y, and
a positive angle leans the lander's top to the right (clockwise on screen,
which is also what QPainter.rotate means).

Made for children waiting for their teacher, which is where it differs from
the 1979 original (D-034):

- **The lander rights itself.** Left and right lean it, up to MAX_TILT, and
  letting go stands it back up. It can never tumble upside down, and steering
  is "lean the way you want to go, and fire the rocket".
- **Lives, not one tank for the whole game.** Three landers, and the tank is
  filled for each try. A crash costs a lander, never the game at once.
- **Stars to collect**, worth points and a little fuel, so there is something
  to aim for on the way down besides not crashing.
- **A new world after each landing**, each with its own gravity and wind, and
  after the fifth they come round again, heavier and with smaller pads.
"""

from dataclasses import dataclass, replace
import bisect
import math
import random

WIDTH = 1280.0
HEIGHT = 800.0

# The rocket's push, in world units/s^2. Every world's gravity is well under
# it, so a lander can always climb.
THRUST = 50.0
# Leaning: how far, how fast, and how fast it stands back up when let go.
MAX_TILT = 40.0          # degrees
TILT_RATE = 110.0        # degrees/s while held
RIGHTING_RATE = 80.0     # degrees/s once let go

# What a landing has to be under. Generous on purpose: these are children.
SAFE_DOWN_SPEED = 45.0   # units/s, falling
SAFE_SIDE_SPEED = 30.0   # units/s, sideways
SAFE_TILT = 20.0         # degrees from upright: leaning into a gust is still a landing

# The lander, in its own coordinates (y down, centred on its middle). The two
# feet are what may touch a pad; touching anything with the rest is a crash.
FOOT_X = 17.0
FOOT_Y = 20.0
FEET = ((-FOOT_X, FOOT_Y), (FOOT_X, FOOT_Y))
BODY = ((0.0, -22.0), (-15.0, 0.0), (15.0, 0.0), (-8.0, 13.0), (8.0, 13.0))
NOZZLE = (0.0, 13.0)

# Where a new lander appears, and how hard it is already drifting sideways.
START_Y = 80.0
START_DRIFT_FIRST = 10.0
START_DRIFT = 25.0
EDGE = 20.0              # the walls and ceiling: a lander bumps off them

# The ground.
GROUND_STEP = 20.0       # its points are this far apart
GROUND_TOP = HEIGHT - 330.0
GROUND_BOTTOM = HEIGHT - 50.0
PAD_MARGIN = 60.0        # no pad closer than this to a side
# (multiplier, width) for each pad. The x5 pad is narrow and the x1 wide,
# so a careful pilot gets more, and a new one always has somewhere to land.
PADS = ((1, 170.0), (2, 110.0), (5, 70.0))
MIN_PAD_WIDTH = 2 * FOOT_X + 18.0
# Beside a pad the ground falls away at least this steeply for this far, so a
# pad is never at the bottom of a hole with walls to catch a foot on.
PAD_SHOULDER = 40.0
PAD_SHOULDER_SLOPE = 0.5

# Collectable stars.
STARS_PER_LEVEL = 3
STAR_RADIUS = 18.0
COLLECT_DISTANCE = 34.0
STAR_POINTS = 50
STAR_FUEL = 0.15         # of a full tank

# Points for a landing: multiplier x (LANDING_POINTS + up to GENTLE_BONUS for
# a soft one), plus up to FUEL_BONUS for fuel left, which is not multiplied.
LANDING_POINTS = 100
GENTLE_BONUS = 50
FUEL_BONUS = 100

LIVES = 3

# How long each pause lasts, in seconds of game time.
READY_S = 1.8            # "LEVEL 2 - MARS" before the lander falls
LANDED_S = 2.5
CRASHED_S = 2.5

# Wind gusts swing back and forth over this many seconds.
GUST_PERIOD_S = 7.0

# Physics runs in steps no longer than this, so a fast lander cannot pass
# through a thin ridge between two frames.
MAX_SUBSTEP_S = 1.0 / 120.0

# The game's states.
READY = 'ready'
FLYING = 'flying'
LANDED = 'landed'
CRASHED = 'crashed'
OVER = 'over'

# What step() reports happened, for the window's sounds-and-sparks.
STAR_EVENT = 'star'
LANDED_EVENT = 'landed'
CRASHED_EVENT = 'crashed'
LEVEL_EVENT = 'level'
OVER_EVENT = 'over'


@dataclass(frozen=True)
class World:
    name: str
    gravity: float       # units/s^2, down
    wind: float          # units/s^2, steady; + blows to the right
    gust: float          # units/s^2, how far the wind swings either way
    roughness: float     # how jagged the ground is
    fuel_s: float        # seconds of rocket in a full tank
    tagline: str


WORLDS = (
    World('THE MOON', 16.0, 0.0, 0.0, 110.0, 25.0, 'Land gently on a glowing pad'),
    World('MARS', 20.0, 2.5, 0.0, 150.0, 23.0, 'The wind blows on Mars'),
    World('EUROPA', 18.0, 0.0, 4.0, 170.0, 22.0, 'An icy moon with gusty winds'),
    World('TITAN', 22.0, -2.5, 4.0, 190.0, 21.0, 'Thick air and strong winds'),
    World('IO', 25.0, 0.0, 6.0, 210.0, 20.0, 'A volcano moon - heavy gravity'),
)
# Each time round the worlds: this much more gravity, this much less fuel,
# and pads this much narrower - but never past the limits beside them.
LAP_GRAVITY = 0.10
LAP_FUEL = 0.08
LAP_PAD = 0.12
MAX_GRAVITY = 32.0
MIN_FUEL_S = 14.0


def world_for(level: int) -> World:
    """The world flown at `level` (from 1), harder each time round."""
    lap, index = divmod(max(1, level) - 1, len(WORLDS))
    base = WORLDS[index]
    return replace(base,
                   gravity=min(MAX_GRAVITY, base.gravity * (1 + LAP_GRAVITY * lap)),
                   fuel_s=max(MIN_FUEL_S, base.fuel_s * (1 - LAP_FUEL * lap)))


def pad_specs(level: int) -> tuple:
    """(multiplier, width) for each pad at `level`, narrower each lap."""
    lap = (max(1, level) - 1) // len(WORLDS)
    shrink = max(0.5, 1 - LAP_PAD * lap)
    return tuple((mult, max(MIN_PAD_WIDTH, width * shrink)) for mult, width in PADS)


@dataclass(frozen=True)
class Pad:
    x0: float
    x1: float
    y: float
    multiplier: int

    @property
    def centre(self) -> float:
        return (self.x0 + self.x1) / 2

    def holds(self, x: float) -> bool:
        return self.x0 <= x <= self.x1


@dataclass(frozen=True)
class Event:
    kind: str
    x: float = 0.0
    y: float = 0.0
    points: int = 0
    multiplier: int = 1


@dataclass
class Lander:
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    angle: float = 0.0   # degrees; + leans right
    fuel: float = 0.0    # seconds of rocket left
    thrusting: bool = False

    def point(self, local) -> tuple:
        """A point of the lander, from its own coordinates to the world's."""
        rad = math.radians(self.angle)
        c, s = math.cos(rad), math.sin(rad)
        lx, ly = local
        return (self.x + lx * c - ly * s, self.y + lx * s + ly * c)

    def feet(self) -> list:
        return [self.point(p) for p in FEET]

    def body(self) -> list:
        return [self.point(p) for p in BODY]


def _clamp(value, low, high):
    return max(low, min(high, value))


def _toward(value, target, step):
    if value < target:
        return min(target, value + step)
    return max(target, value - step)


def make_ground(rng: random.Random, world: World, specs) -> tuple:
    """(points, pads): the ground's outline, left to right, and its flat pads.

    A smoothed random walk; then a flat pad for each spec, as high as the
    highest ground beneath it, one to a slot across the width in shuffled
    order, so the x5 pad is not always in the same place. Beside each pad
    the ground falls away for PAD_SHOULDER, and pads sit far enough apart
    that no shoulder reaches the next one: a pad is never in a hole.
    """
    count = int(WIDTH // GROUND_STEP) + 1
    ys = []
    y = rng.uniform(GROUND_TOP + 80.0, GROUND_BOTTOM - 40.0)
    for _ in range(count):
        y = _clamp(y + rng.uniform(-1.0, 1.0) * world.roughness * 0.35,
                   GROUND_TOP, GROUND_BOTTOM)
        ys.append(y)
    for _ in range(2):
        ys = ([ys[0]]
              + [(ys[i - 1] + 2 * ys[i] + ys[i + 1]) / 4 for i in range(1, count - 1)]
              + [ys[-1]])
    walk = [(i * GROUND_STEP, ys[i]) for i in range(count)]

    specs = list(specs)
    rng.shuffle(specs)
    slot = (WIDTH - 2 * PAD_MARGIN) / len(specs)
    room = PAD_SHOULDER / 2 + 5.0       # either side, inside the slot
    pads = []
    for number, (multiplier, width) in enumerate(specs):
        left = PAD_MARGIN + number * slot
        x0 = rng.uniform(left + room, left + slot - width - room)
        x1 = x0 + width
        under = [py for px, py in walk if x0 <= px <= x1] or [_height_at(walk, x0)]
        pad_y = _clamp(min(under), GROUND_TOP + 40.0, GROUND_BOTTOM - 10.0)
        pads.append(Pad(x0=x0, x1=x1, y=pad_y, multiplier=multiplier))
    pads.sort(key=lambda pad: pad.x0)

    def lowered(x, y):
        """`y`, pushed down to below every pad whose shoulder `x` is on."""
        for pad in pads:
            away = pad.x0 - x if x < pad.x0 else x - pad.x1
            if 0 <= away <= PAD_SHOULDER:
                y = max(y, pad.y + away * PAD_SHOULDER_SLOPE)
        return y

    # Each shoulder gets a point where it ends, so the slope from there to
    # the next point of the walk starts outside it.
    xs = [x for x, _ in walk]
    for pad in pads:
        xs += [x for x in (pad.x0 - PAD_SHOULDER, pad.x1 + PAD_SHOULDER) if 0 <= x <= WIDTH]
    points = [(x, lowered(x, _height_at(walk, x))) for x in sorted(set(xs))
              if not any(pad.x0 <= x <= pad.x1 for pad in pads)]
    points += [(pad.x0, pad.y) for pad in pads] + [(pad.x1, pad.y) for pad in pads]
    points.sort()
    return tuple(points), tuple(pads)


def _height_at(points, x: float, xs=None) -> float:
    """The ground's y at `x`, between `points`; `xs` is their x's, if kept."""
    xs = [p[0] for p in points] if xs is None else xs
    i = bisect.bisect_right(xs, x)
    if i <= 0:
        return points[0][1]
    if i >= len(points):
        return points[-1][1]
    (x0, y0), (x1, y1) = points[i - 1], points[i]
    if x1 == x0:
        return min(y0, y1)
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


class Game:
    """One game: up to LIVES crashes, as many landings as the pilot can manage."""

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.score = 0
        self.lives = LIVES
        self.level = 1
        self.landings = 0
        self.time = 0.0
        self.last_points = 0
        self.last_multiplier = 1
        self.last_gentle = 0
        # Bumped for each new piece of ground, so the window knows when to
        # redraw the scenery it keeps cached.
        self.ground_id = 0
        self._new_level()

    # --- the shape of things -------------------------------------------

    def ground_y(self, x: float) -> float:
        """The height of the ground at `x` (a y, so larger is lower)."""
        return _height_at(self.ground, x, self._xs)

    def height_above_ground(self) -> float:
        return self.ground_y(self.lander.x) - (self.lander.y + FOOT_Y)

    def wind_now(self) -> float:
        return (self.world.wind
                + self.world.gust * math.sin(2 * math.pi * self.time / GUST_PERIOD_S))

    def down_speed_ok(self) -> bool:
        return self.lander.vy <= SAFE_DOWN_SPEED

    def side_speed_ok(self) -> bool:
        return abs(self.lander.vx) <= SAFE_SIDE_SPEED

    def tilt_ok(self) -> bool:
        return abs(self.lander.angle) <= SAFE_TILT

    def safe_to_land(self) -> bool:
        return self.down_speed_ok() and self.side_speed_ok() and self.tilt_ok()

    @property
    def over(self) -> bool:
        return self.state == OVER

    @property
    def fuel_fraction(self) -> float:
        return self.lander.fuel / self.world.fuel_s if self.world.fuel_s else 0.0

    # --- moving on -------------------------------------------------------

    def _new_level(self) -> None:
        self.world = world_for(self.level)
        self.ground, self.pads = make_ground(self.rng, self.world, pad_specs(self.level))
        self._xs = [p[0] for p in self.ground]
        self.ground_id += 1
        self._new_lander()
        self.stars = self._place_stars()

    def _new_lander(self) -> None:
        drift = START_DRIFT_FIRST if self.level == 1 else START_DRIFT
        self.lander = Lander(x=self.rng.uniform(220.0, WIDTH - 220.0), y=START_Y,
                             vx=self.rng.uniform(-drift, drift),
                             fuel=self.world.fuel_s)
        self._enter(READY)

    def _place_stars(self) -> list:
        stars = []
        for _ in range(STARS_PER_LEVEL * 30):
            if len(stars) == STARS_PER_LEVEL:
                break
            x = self.rng.uniform(100.0, WIDTH - 100.0)
            lowest = min(self.ground_y(x - 40), self.ground_y(x), self.ground_y(x + 40)) - 90.0
            if lowest <= 170.0:
                continue
            y = self.rng.uniform(170.0, lowest)
            near = [(self.lander.x, self.lander.y)] + stars
            if all(math.hypot(x - sx, y - sy) > 130.0 for sx, sy in near):
                stars.append((x, y))
        return stars

    def _enter(self, state: str) -> None:
        self.state = state
        self.state_time = 0.0

    # --- the clock -------------------------------------------------------

    def step(self, dt: float, thrust: bool = False, tilt: int = 0) -> list:
        """Run the game on by `dt` seconds. Returns what happened, as Events.

        `tilt` is -1 (lean left), 0 or +1 (lean right). Long steps are cut
        into short ones, so the answer does not depend on the frame rate.
        """
        events = []
        remaining = max(0.0, float(dt))
        tilt = (tilt > 0) - (tilt < 0)
        while remaining > 1e-9:
            chunk = min(MAX_SUBSTEP_S, remaining)
            remaining -= chunk
            self._tick(chunk, bool(thrust), tilt, events)
        return events

    def _tick(self, dt, thrust, tilt, events) -> None:
        self.time += dt
        self.state_time += dt
        if self.state == READY:
            if self.state_time >= READY_S:
                self._enter(FLYING)
        elif self.state == FLYING:
            self._fly(dt, thrust, tilt, events)
        elif self.state == LANDED:
            if self.state_time >= LANDED_S:
                self.level += 1
                self._new_level()
                events.append(Event(LEVEL_EVENT))
        elif self.state == CRASHED:
            if self.state_time >= CRASHED_S:
                if self.lives > 0:
                    self._new_lander()
                else:
                    self._enter(OVER)
                    events.append(Event(OVER_EVENT, points=self.score))

    def _fly(self, dt, thrust, tilt, events) -> None:
        lander = self.lander
        if tilt:
            lander.angle = _clamp(lander.angle + tilt * TILT_RATE * dt, -MAX_TILT, MAX_TILT)
        else:
            lander.angle = _toward(lander.angle, 0.0, RIGHTING_RATE * dt)

        lander.thrusting = thrust and lander.fuel > 0
        ax = self.wind_now()
        ay = self.world.gravity
        if lander.thrusting:
            rad = math.radians(lander.angle)
            ax += THRUST * math.sin(rad)
            ay -= THRUST * math.cos(rad)
            lander.fuel = max(0.0, lander.fuel - dt)
        lander.vx += ax * dt
        lander.vy += ay * dt
        lander.x += lander.vx * dt
        lander.y += lander.vy * dt

        if lander.x < EDGE:
            lander.x, lander.vx = EDGE, abs(lander.vx) * 0.3
        elif lander.x > WIDTH - EDGE:
            lander.x, lander.vx = WIDTH - EDGE, -abs(lander.vx) * 0.3
        if lander.y < EDGE:
            lander.y, lander.vy = EDGE, max(0.0, lander.vy)

        self._collect_stars(events)
        self._touch_down(events)

    def _collect_stars(self, events) -> None:
        lander = self.lander
        for star in list(self.stars):
            if math.hypot(lander.x - star[0], lander.y - star[1]) <= COLLECT_DISTANCE:
                self.stars.remove(star)
                self.score += STAR_POINTS
                lander.fuel = min(self.world.fuel_s,
                                  lander.fuel + STAR_FUEL * self.world.fuel_s)
                events.append(Event(STAR_EVENT, x=star[0], y=star[1], points=STAR_POINTS))

    def _touch_down(self, events) -> None:
        """Has any part of the lander reached the ground, and was it a landing?"""
        lander = self.lander
        feet = lander.feet()
        body = lander.body()
        feet_down = [y >= self.ground_y(x) for x, y in feet]
        body_down = any(y >= self.ground_y(x) for x, y in body)
        if not any(feet_down) and not body_down:
            return

        pad = next((p for p in self.pads if all(p.holds(x) for x, _ in feet)), None)
        if pad is not None and not body_down and self.safe_to_land():
            self._land(pad, events)
        else:
            self._crash(events)

    def _land(self, pad, events) -> None:
        lander = self.lander
        gentle = max(0, round(GENTLE_BONUS * (1 - max(0.0, lander.vy) / SAFE_DOWN_SPEED)))
        fuel_bonus = round(FUEL_BONUS * self.fuel_fraction)
        points = pad.multiplier * (LANDING_POINTS + gentle) + fuel_bonus
        self.score += points
        self.landings += 1
        self.last_points = points
        self.last_multiplier = pad.multiplier
        self.last_gentle = gentle
        lander.y = pad.y - FOOT_Y
        lander.vx = lander.vy = 0.0
        lander.angle = 0.0
        lander.thrusting = False
        self._enter(LANDED)
        events.append(Event(LANDED_EVENT, x=lander.x, y=pad.y, points=points,
                            multiplier=pad.multiplier))

    def _crash(self, events) -> None:
        lander = self.lander
        lander.thrusting = False
        self.lives -= 1
        self._enter(CRASHED)
        events.append(Event(CRASHED_EVENT, x=lander.x, y=lander.y))
