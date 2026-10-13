"""Lunar Lander's rules (D-034): what a landing is, what a crash costs, a score.

No Qt. `Game.step` is the whole game, so these drive it directly, and the
autopilot at the bottom is the evidence that every world can be won: it flies
two laps of the five worlds on several grounds and lands every time, with
fuel to spare. A tuning change that made a world impossible fails there.
"""

import math

import pytest

from arm_station.lander import game as rules

DT = 1 / 60


def flying(seed=1):
    """A game whose lander has just started to fall."""
    game = rules.Game(seed=seed)
    game.step(rules.READY_S + 0.01)
    assert game.state == rules.FLYING
    return game


def over_pad(game, pad, height=2.0, vx=0.0, vy=0.0, angle=0.0):
    """Put the lander just above `pad`, its feet `height` above it."""
    lander = game.lander
    lander.x, lander.y = pad.centre, pad.y - rules.FOOT_Y - height
    lander.vx, lander.vy, lander.angle = vx, vy, angle
    return lander


def step_until_down(game, **controls):
    events = []
    for _ in range(600):
        events += game.step(DT, **controls)
        if game.state != rules.FLYING:
            break
    return events


# --- the ground ----------------------------------------------------------------

@pytest.mark.parametrize('level', range(1, 11))
def test_every_level_has_its_pads_flat_apart_and_inside(level):
    game = rules.Game(seed=level)
    for _ in range(level - 1):
        game.level += 1
        game._new_level()
    pads = game.pads
    assert sorted(p.multiplier for p in pads) == sorted(m for m, _ in rules.PADS)
    for pad in pads:
        assert rules.PAD_MARGIN <= pad.x0 < pad.x1 <= rules.WIDTH - rules.PAD_MARGIN
        assert pad.x1 - pad.x0 >= rules.MIN_PAD_WIDTH
        for x in (pad.x0, pad.centre, pad.x1):
            assert game.ground_y(x) == pytest.approx(pad.y)
    for left, right in zip(pads, pads[1:]):
        assert left.x1 < right.x0


def test_a_pad_is_never_at_the_bottom_of_a_hole():
    # The ground beside a pad falls away, so a foot over the edge cannot be
    # caught on a wall the child never saw coming.
    for seed in range(20):
        game = rules.Game(seed=seed)
        for pad in game.pads:
            for away in (1.0, 10.0, rules.PAD_SHOULDER - 1):
                assert game.ground_y(pad.x0 - away) >= pad.y
                assert game.ground_y(pad.x1 + away) >= pad.y


def test_the_same_seed_gives_the_same_ground():
    assert rules.Game(seed=7).ground == rules.Game(seed=7).ground
    assert rules.Game(seed=7).ground != rules.Game(seed=8).ground


def test_the_worlds_come_round_again_heavier_with_narrower_pads():
    first, again = rules.world_for(1), rules.world_for(1 + len(rules.WORLDS))
    assert again.name == first.name
    assert again.gravity > first.gravity
    assert again.fuel_s < first.fuel_s
    assert all(b < a for (_, a), (_, b) in zip(rules.pad_specs(1),
                                               rules.pad_specs(1 + len(rules.WORLDS))))


def test_no_world_is_heavier_than_the_rocket():
    for level in range(1, 60):
        assert rules.world_for(level).gravity < rules.THRUST * 0.7
        assert rules.world_for(level).fuel_s >= rules.MIN_FUEL_S


# --- flying --------------------------------------------------------------------

def test_the_lander_waits_while_the_level_is_announced():
    game = rules.Game(seed=1)
    start = (game.lander.x, game.lander.y)
    game.step(rules.READY_S / 2, thrust=True, tilt=1)
    assert game.state == rules.READY
    assert (game.lander.x, game.lander.y) == start
    assert game.lander.fuel == game.world.fuel_s


def test_it_falls_and_the_rocket_pushes_it_up():
    game = flying()
    y = game.lander.y
    game.step(0.5)
    assert game.lander.vy > 0 and game.lander.y > y
    falling = game.lander.vy
    game.step(0.5, thrust=True)
    assert game.lander.vy < falling


def test_leaning_right_and_firing_pushes_it_right():
    game = flying()
    game.lander.vx = 0.0
    game.step(0.6, thrust=True, tilt=1)
    assert game.lander.angle > 0
    assert game.lander.vx > 5


def test_it_never_leans_further_than_max_tilt():
    game = flying()
    game.step(3.0, tilt=-1, thrust=True)
    assert game.lander.angle == pytest.approx(-rules.MAX_TILT)


def test_let_go_and_it_stands_back_up():
    game = flying()
    game.lander.angle = rules.MAX_TILT
    game.step(rules.MAX_TILT / rules.RIGHTING_RATE + 0.05)
    assert game.lander.angle == 0.0


def test_the_rocket_burns_fuel_and_an_empty_tank_does_nothing():
    game = flying()
    game.lander.fuel = 0.5
    game.step(0.25, thrust=True)
    assert game.lander.fuel == pytest.approx(0.25)
    game.step(0.5, thrust=True)
    assert game.lander.fuel == 0.0
    vy = game.lander.vy
    game.step(0.2, thrust=True)
    assert not game.lander.thrusting
    assert game.lander.vy > vy


def test_it_bumps_off_the_sides_and_the_top():
    game = flying()
    game.lander.x, game.lander.vx = rules.EDGE + 1, -100.0
    game.step(0.1)
    assert game.lander.x >= rules.EDGE and game.lander.vx >= 0
    game.lander.y, game.lander.vy = rules.EDGE + 1, -100.0
    game.step(0.05)
    assert game.lander.y >= rules.EDGE and game.lander.vy >= 0


def test_the_answer_does_not_depend_on_the_frame_rate():
    fast, slow = flying(seed=4), flying(seed=4)
    for _ in range(60):
        fast.step(1 / 60, thrust=True, tilt=1)
    for _ in range(20):
        slow.step(1 / 20, thrust=True, tilt=1)
    assert fast.lander.x == pytest.approx(slow.lander.x, abs=1e-6)
    assert fast.lander.y == pytest.approx(slow.lander.y, abs=1e-6)


def test_wind_pushes_a_lander_that_does_nothing():
    game = flying()
    game.world = rules.World('TEST', 0.0, 3.0, 0.0, 100.0, 20.0, '')
    game.lander.vx = 0.0
    game.step(1.0)
    assert game.lander.vx == pytest.approx(3.0, rel=0.05)


# --- stars ---------------------------------------------------------------------

def test_each_level_has_its_stars_in_the_sky_away_from_the_start():
    for seed in range(10):
        game = rules.Game(seed=seed)
        assert len(game.stars) == rules.STARS_PER_LEVEL
        for x, y in game.stars:
            assert y < game.ground_y(x) - 80
            assert math.hypot(x - game.lander.x, y - game.lander.y) > 120


def test_flying_through_a_star_collects_it_for_points_and_fuel():
    game = flying()
    star = game.stars[0]
    game.lander.x, game.lander.y = star
    game.lander.vx = game.lander.vy = 0.0
    game.lander.fuel = game.world.fuel_s * 0.5
    events = game.step(DT)
    assert [e.kind for e in events] == [rules.STAR_EVENT]
    assert star not in game.stars
    assert game.score == rules.STAR_POINTS
    assert game.fuel_fraction == pytest.approx(0.5 + rules.STAR_FUEL, abs=0.01)


# --- landing and crashing --------------------------------------------------------

def test_a_gentle_upright_touchdown_on_a_pad_is_a_landing():
    game = flying()
    pad = game.pads[0]
    over_pad(game, pad, vy=20.0)
    events = step_until_down(game)
    assert game.state == rules.LANDED
    landed = [e for e in events if e.kind == rules.LANDED_EVENT]
    assert len(landed) == 1 and landed[0].multiplier == pad.multiplier
    assert game.lander.y == pytest.approx(pad.y - rules.FOOT_Y)
    assert game.lives == rules.LIVES


@pytest.mark.parametrize('change', [
    {'vy': rules.SAFE_DOWN_SPEED + 8},
    {'vy': 20.0, 'vx': rules.SAFE_SIDE_SPEED + 8},
    {'vy': 20.0, 'angle': rules.SAFE_TILT + 10},
])
def test_too_fast_or_too_tilted_is_a_crash(change):
    game = flying()
    over_pad(game, game.pads[0], **change)
    tilt = 1 if change.get('angle') else 0     # held, so it cannot right itself
    events = step_until_down(game, tilt=tilt)
    assert game.state == rules.CRASHED
    assert [e.kind for e in events][-1] == rules.CRASHED_EVENT
    assert game.lives == rules.LIVES - 1


def test_landing_with_a_foot_off_the_pad_is_a_crash():
    game = flying()
    pad = game.pads[0]
    lander = over_pad(game, pad, vy=10.0)
    lander.x = pad.x1          # half the lander hangs over the edge
    step_until_down(game)
    assert game.state == rules.CRASHED


def test_touching_the_ground_anywhere_but_a_pad_is_a_crash():
    game = flying()
    lander = game.lander
    x = next(x for x in range(30, int(rules.WIDTH) - 30, 5)
             if not any(p.x0 - 60 < x < p.x1 + 60 for p in game.pads))
    lander.x, lander.y, lander.vx, lander.vy = float(x), game.ground_y(x) - 30, 0.0, 5.0
    step_until_down(game)
    assert game.state == rules.CRASHED


def test_a_landing_scores_by_pad_softness_and_fuel():
    game = flying()
    pad = max(game.pads, key=lambda p: p.multiplier)
    over_pad(game, pad, height=0.05, vy=0.0)
    game.lander.fuel = game.world.fuel_s        # a full tank
    step_until_down(game)
    assert game.state == rules.LANDED
    # Feather-light (almost the whole gentle bonus) and a full tank's bonus.
    assert game.last_gentle >= rules.GENTLE_BONUS - 2
    expected = (pad.multiplier * (rules.LANDING_POINTS + game.last_gentle)
                + round(rules.FUEL_BONUS * game.fuel_fraction))
    assert game.last_points == game.score == expected


def test_a_harder_landing_scores_less():
    soft, hard = flying(), flying()
    for game, vy in ((soft, 5.0), (hard, rules.SAFE_DOWN_SPEED - 3)):
        over_pad(game, game.pads[0], height=0.2, vy=vy)
        step_until_down(game)
        assert game.state == rules.LANDED
    assert soft.last_points > hard.last_points


# --- a whole game -------------------------------------------------------------------

def test_a_landing_moves_on_to_the_next_world():
    game = flying()
    over_pad(game, game.pads[0], vy=10.0)
    step_until_down(game)
    ground = game.ground
    events = game.step(rules.LANDED_S + 0.01)
    assert [e.kind for e in events] == [rules.LEVEL_EVENT]
    assert game.level == 2 and game.world.name == rules.WORLDS[1].name
    assert game.ground != ground
    assert game.state == rules.READY
    assert game.lander.fuel == game.world.fuel_s


def test_a_crash_costs_one_lander_and_the_same_level_is_tried_again():
    game = flying()
    ground, stars = game.ground, list(game.stars)
    game.lander.vy = 400.0
    step_until_down(game)
    game.step(rules.CRASHED_S + 0.01)
    assert game.state == rules.READY
    assert game.level == 1 and game.ground == ground and game.stars == stars
    assert game.lives == rules.LIVES - 1
    assert game.lander.fuel == game.world.fuel_s


def test_losing_every_lander_ends_the_game_once():
    game = flying()
    events = []
    for _ in range(rules.LIVES):
        game.step(rules.READY_S + 0.01)
        game.lander.vy = 400.0
        events += step_until_down(game)
        events += game.step(rules.CRASHED_S + 0.01)
    assert game.over and game.lives == 0
    events += game.step(5.0)
    over = [e for e in events if e.kind == rules.OVER_EVENT]
    assert len(over) == 1 and over[0].points == game.score


# --- it can be won -------------------------------------------------------------------

class Autopilot:
    """Flies to a pad the way a careful pilot would. Test evidence, not AI.

    Works out the push it wants (towards the pad, holding a safe height
    until above it, then down slowly), leans to point the rocket that way,
    and pulses the rocket for as much of it as it needs.
    """

    def __init__(self, multiplier=None):
        self.multiplier = multiplier
        self.duty = 0.0

    def pad(self, game):
        pads = [p for p in game.pads if self.multiplier in (None, p.multiplier)]
        return min(pads, key=lambda p: abs(p.centre - game.lander.x))

    def __call__(self, game):
        lander, pad = game.lander, self.pad(game)
        dx = pad.centre - lander.x
        lo, hi = sorted((lander.x, pad.centre))
        highest = min([game.ground_y(x) for x in range(int(lo) - 60, int(hi) + 61, 10)]
                      + [pad.y])
        aligned = abs(dx) < (pad.x1 - pad.x0) / 2 - rules.FOOT_X - 6
        if aligned and abs(lander.vx) < 8:
            want_vy = max(10.0, min(38.0, (pad.y - lander.y - rules.FOOT_Y) * 0.35))
        else:
            want_vy = max(-40.0, min(40.0, (highest - 150 - lander.y) * 0.8))
        limit = 6.0 if aligned else 50.0
        want_vx = max(-limit, min(limit, dx * 0.5))
        tx = (want_vx - lander.vx) * 1.5 - game.wind_now()
        ty = (want_vy - lander.vy) * 1.5 - game.world.gravity
        if ty >= 0:
            want_angle, need = 0.0, 0.0
        else:
            want_angle = max(-rules.MAX_TILT,
                             min(rules.MAX_TILT, math.degrees(math.atan2(tx, -ty))))
            need = min(1.0, math.hypot(tx, ty) / rules.THRUST)
        diff = want_angle - lander.angle
        self.duty += need
        thrust = self.duty >= 1.0
        if thrust:
            self.duty -= 1.0
        return thrust, (diff > 1.5) - (diff < -1.5)


def autopilot_game(seed, landings, multiplier=None):
    game, pilot = rules.Game(seed=seed), Autopilot(multiplier)
    fuel_left = []
    for _ in range(int(landings * 60 / DT)):
        if game.over or game.landings >= landings:
            break
        thrust, tilt = pilot(game)
        for event in game.step(DT, thrust=thrust, tilt=tilt):
            if event.kind == rules.LANDED_EVENT:
                fuel_left.append(game.fuel_fraction)
    return game, fuel_left


@pytest.mark.parametrize('seed', range(6))
def test_every_world_can_be_won_twice_round_with_fuel_to_spare(seed):
    laps = 2 * len(rules.WORLDS)
    game, fuel_left = autopilot_game(seed, laps)
    assert game.landings == laps and game.lives == rules.LIVES, (game.level, game.lives)
    # A child flies less tidily than this; a quarter of the tank left for
    # that, at the nearest pad, on every world.
    assert min(fuel_left) > 0.25, fuel_left


def test_the_x5_pad_can_be_won_too():
    game, _ = autopilot_game(seed=4, landings=len(rules.WORLDS), multiplier=5)
    assert game.landings == len(rules.WORLDS)
