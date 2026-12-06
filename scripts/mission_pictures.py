#!/usr/bin/env python3
r"""
Fly the simulated missions in a private twin and take each step's picture.

The station's simulated missions (a `sim_scene` in mission.json) show a
picture beside each step. This script makes them: it flies each mission the
way a student would - over the block, down until teleop's floor stops it,
close, lift, carry, open - in a twin of its own, and keeps a frame from
each of the six SIMULATION views at every step. `compose` then puts the
chosen view on the seeds' starry card with the step's caption.

    # 1. The flight, with no Gazebo: the same rules the twin plays
    #    (sim_scenes.SceneWorld), so a plan that cannot finish the mission
    #    stops here.
    python3 scripts/mission_pictures.py plan

    # 2. The flight in a private twin: its own Gazebo partition, its own ROS
    #    domain, on localhost only. Frames go under --frames.
    env -u FASTRTPS_DEFAULT_PROFILES_FILE ROS_DOMAIN_ID=77 \
        ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST \
        python3 scripts/mission_pictures.py fly --frames /tmp/frames moon_base

    # 3. The pictures, into the seeds; then mission.json names them.
    python3 scripts/mission_pictures.py compose --frames /tmp/frames moon_base

Run from the workspace with ROS and the workspace's install/ sourced. The
twin it starts is `arm_gazebo`'s twin.launch.xml from install/, with the
adaptive gripper, the station's default tool. The station's own twin is
untouched: another partition and another domain. Closing the station
reaps the twin's processes by name (lib_sim_procs.sh), so do not close or
start the station while this flies.
"""
import argparse
import contextlib
import io
import json
import math
import os
from pathlib import Path
import random
import signal
import subprocess
import sys
import threading
import time

import numpy as np

WS = Path(__file__).resolve().parents[1]
SRC = WS / 'src'
SCENES = SRC / 'arm_gazebo' / 'config' / 'sim_scenes'
SEEDS = SRC / 'arm_station' / 'arm_station' / 'missions_seed'
sys.path.insert(0, str(SRC / 'arm_gazebo' / 'scripts'))
import sim_scenes as ss  # noqa: E402
import twin_description as twin  # noqa: E402
assert str(SRC) in ss.__file__, ss.__file__

TOOL = 'adaptive_gripper'
JAWS = ss.JAWS[TOOL]
# The station's HOME (arm_hardware/config/mycobot_teleop.yaml), which the
# arm on the screen uses too.
HOME = [0.0, -0.3490658503988659, -0.8726646259971648, -0.3490658503988659, 0.0, 0.0]
# m. Teleop stops the tool point here (enclosure.yaml, ee_bounds_min z):
# "Lower the arm slowly. It stops by itself at the right height."
FLOOR_STOP = 0.090
VIEWS = ('sim_front_left', 'sim_front_right', 'sim_back_left', 'sim_back_right',
         'sim_overhead', 'sim_wrist')
RATE_HZ = 30.0
SPEED = 0.12                 # m/s along a straight line
JAW_TIME = 0.7               # s to open or close
# m. A lifted block's bottom over where it stood; a carried block's bottom
# over what it is let go onto; the tool point over a block's top before
# it is lowered onto ("right above").
LIFT = 0.035
CLEAR = 0.012
HOVER = 0.008
# A view is still when two frames STILL_GAP_S apart differ by under
# STILL_DIFF grey levels on average; a twin that is not still by
# STILL_TIMEOUT_S stops the flight.
STILL_GAP_S = 0.6
STILL_DIFF = 0.3
STILL_TIMEOUT_S = 40.0
# s held still before a picture: the twin's joints follow their
# controllers, and its cameras are 10 Hz
SETTLE_S = 1.0


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


# --- the arm ---------------------------------------------------------------------

class Arm:
    """IK and FK on the twin's own URDF, the tool pointing down."""

    def __init__(self):
        import PyKDL as kdl
        from urdf_parser_py.urdf import URDF
        from arm_teleop.cartesian_teleop import build_chain
        self.kdl = kdl
        self.urdf = quiet(twin.build_urdf, TOOL, 'none', wrist_camera='arducam_flange')
        robot = quiet(URDF.from_xml_string, self.urdf)
        # Held here for as long as the solvers: KDL keeps only a reference.
        self.chain, self.names, self.limits, _ = build_chain(robot, 'base_link', 'tcp')
        self.n = len(self.names)
        self.fk = kdl.ChainFkSolverPos_recursive(self.chain)
        self.ik = kdl.ChainIkSolverPos_LMA(self.chain, 1e-7, 1000)
        self.kin = ss.Kinematics(self.urdf)
        home = self.frame(HOME)
        self.home_p = np.array([home.p[0], home.p[1], home.p[2]])
        self.home_r = home.M
        self.home_angle = math.atan2(home.p[1], home.p[0])
        self._tops = {}

    def jnt(self, values):
        out = self.kdl.JntArray(self.n)
        for i, v in enumerate(values):
            out[i] = v
        return out

    def frame(self, q):
        out = self.kdl.Frame()
        self.fk.JntToCart(self.jnt(q), out)
        return out

    def rotation(self, p, turn=0.0):
        """Return HOME's tool rotation, swung with joint 1 to face `p`."""
        angle = math.atan2(p[1], p[0]) - self.home_angle + turn
        return self.kdl.Rotation.RotZ(angle) * self.home_r

    def solve(self, p, seed, turns=(0.0, 0.5, -0.5, 1.0, -1.0, 1.57, -1.57)):
        kdl = self.kdl
        for turn in turns:
            target = kdl.Frame(self.rotation(p, turn), kdl.Vector(*p))
            for start in (seed, HOME):
                q = kdl.JntArray(self.n)
                self.ik.CartToJnt(self.jnt(start), target, q)
                got = self.frame(list(q))
                if (got.p - target.p).Norm() < 1e-3 \
                        and (got.M.Inverse() * target.M).GetRotAngle()[0] < 0.01 and all(
                        lo - 1e-6 <= q[i] <= hi + 1e-6 for i, (lo, hi) in enumerate(self.limits)):
                    return [q[i] for i in range(self.n)]
        raise RuntimeError(f'no IK for the tool pointing down at {np.round(p, 3)}')

    def tcp(self, q):
        f = self.frame(q)
        return np.array([f.p[0], f.p[1], f.p[2]])

    def top_reach(self, x, y):
        """
        Return the highest the tool point goes at (x, y) pointing down, to 1 mm.

        Low on this arm, with the adaptive gripper and the plate: 0.140 to
        0.178 m over the 21 blocks of the ten missions, and 0.127 m over
        Planet Order's spot 1, the lowest of their 36 platforms (2026-12-05).
        """
        key = (round(x, 3), round(y, 3))
        if key not in self._tops:
            lo, hi = FLOOR_STOP, 0.30
            for _ in range(10):
                mid = 0.5 * (lo + hi)
                try:
                    self.solve((x, y, mid), HOME, turns=(0.0,))
                    lo = mid
                except RuntimeError:
                    hi = mid
            self._tops[key] = lo
        return self._tops[key]


# --- the pilot: the same flight, played offline or in the twin ---------------------

class Pilot:
    """Flies a mission. Keeps a SceneWorld of its own: the rules the twin plays."""

    def __init__(self, arm, scene_name):
        self.arm = arm
        self.scene = ss.load_scene(SCENES, scene_name)
        self.world = ss.SceneWorld(self.scene, 0.0)
        self.t = 0.0
        self.q = list(HOME)
        self.jaw = JAWS.opened
        self.shots = []

    # -- what the pilot does --

    def send(self):
        """One tick: the rules see the arm where it is told to be."""
        self.t += 1.0 / RATE_HZ
        positions = dict(zip(self.arm.names, self.q))
        positions[JAWS.joint] = self.jaw
        tcp = self.arm.kin.link_pose('tcp', positions)
        self.world.step(self.t, tcp, JAWS.gap(self.jaw))

    def wait(self, seconds):
        for _ in range(int(seconds * RATE_HZ) + 1):
            self.send()

    def move_to(self, x, y, z):
        """Round the base as joint 1 turns, and never over the arm's reach."""
        start = self.arm.tcp(self.q)
        r0, a0 = math.hypot(start[0], start[1]), math.atan2(start[1], start[0])
        r1, a1 = math.hypot(x, y), math.atan2(y, x)
        turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        length = math.hypot(math.hypot(r1 - r0, 0.5 * (r0 + r1) * turn), z - start[2])
        steps = max(1, int(length / (SPEED / RATE_HZ)))
        for i in range(1, steps + 1):
            f = i / steps
            r, a = r0 + (r1 - r0) * f, a0 + turn * f
            p = np.array([r * math.cos(a), r * math.sin(a), start[2] + (z - start[2]) * f])
            p[2] = min(p[2], self.arm.top_reach(p[0], p[1]) - 0.003)
            q = self.arm.solve(p, self.q)
            jump = max(abs(a - b) for a, b in zip(q, self.q))
            if jump > 0.35:
                raise RuntimeError(f'IK jumped {jump:.2f} rad at {np.round(p, 3)}')
            self.q = q
            self.send()

    def jaws(self, target):
        start = self.jaw
        steps = int(JAW_TIME * RATE_HZ)
        for i in range(1, steps + 1):
            self.jaw = start + (target - start) * i / steps
            self.send()

    def home(self):
        p = self.arm.home_p
        self.move_to(*p)
        start = list(self.q)
        for i in range(1, 16):
            self.q = [a + (b - a) * i / 15 for a, b in zip(start, HOME)]
            self.send()

    def shot(self, name):
        self.wait(0.6)
        w = self.world
        record = {'shot': name, 'held': w.held.thing.name if w.held else '',
                  'goal_met': bool(w.goal_met), 'tower': list(w.tower()),
                  'q': list(self.q), 'jaw': self.jaw}
        self.shots.append(record)
        return record

    # -- the scene, as the rules have it now --

    def block(self, name):
        return self.world.blocks[name]

    def platform(self, name):
        return next(p for p in self.scene.platforms if p.name == name)

    def top_of(self, platform):
        """Where a block let go over `platform` lands: its top, or its tower's."""
        pad = self.platform(platform)
        top = pad.z + pad.height
        for b in self.world.blocks.values():
            x, y, _ = b.pose[:3, 3]
            if b.state == ss.RESTING and math.hypot(x - pad.xy[0], y - pad.xy[1]) < 0.02:
                top = max(top, b.top)
        return top

    # -- a trip: one block from where it is to a platform --

    def trip(self, name, platform, shots=None, release=True):
        shots = shots or {}
        b = self.block(name)
        x, y, _ = b.pose[:3, 3]
        pad = self.platform(platform)
        px, py = pad.xy
        # Where teleop's floor stops the tool, and how far the block's
        # bottom then is above the tool point: it is carried that way.
        grasp = max(FLOOR_STOP, b.bottom - ss.GRAB_TOLERANCE_Z + 0.01)
        bottom_above_tcp = b.bottom - grasp
        # Lifted a little over where it stood, and high enough to be let go
        # of just over the platform's top, or its tower's.
        lift = max(b.bottom + LIFT, self.top_of(platform) + CLEAR) - bottom_above_tcp
        drop = self.top_of(platform) + CLEAR - bottom_above_tcp
        hover = b.top + HOVER
        self.move_to(x, y, max(lift, hover))
        self.move_to(x, y, hover)
        if 'above' in shots:
            self.shot(shots['above'])
        self.move_to(x, y, grasp)
        if 'lowered' in shots:
            self.shot(shots['lowered'])
        self.jaws(JAWS.closed)
        if self.world.held is None or self.world.held.thing.name != name:
            raise RuntimeError(f'closing on {name} picked up nothing')
        self.move_to(x, y, lift)
        if 'lifted' in shots:
            self.shot(shots['lifted'])
        self.move_to(px, py, lift)
        self.move_to(px, py, drop)
        if 'over_goal' in shots:
            self.shot(shots['over_goal'])
        if not release:
            return
        self.jaws(JAWS.opened)
        self.wait(0.8)
        self.move_to(px, py, drop + 0.02)
        if 'dropped' in shots:
            self.shot(shots['dropped'])


class TwinPilot(Pilot):
    """The same flight, sent to a private twin, with pictures at each shot."""

    def __init__(self, arm, scene_name, node, frames_dir):
        super().__init__(arm, scene_name)
        self.node = node
        self.frames_dir = frames_dir
        self.next_tick = time.monotonic()

    def send(self):
        super().send()
        self.node.send_joints(self.arm.names + [JAWS.joint], self.q + [self.jaw])
        self.next_tick += 1.0 / RATE_HZ
        delay = self.next_tick - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            self.next_tick = time.monotonic()

    def shot(self, name):
        self.wait(SETTLE_S)
        frames, waited = self.until_still()
        record = super().shot(name)
        record['still_after_s'] = round(SETTLE_S + waited, 2)
        state = self.node.state
        record['twin'] = None if state is None else {
            'held': state.held, 'goal_met': bool(state.goal_met), 'tower': list(state.tower)}
        # The tags each view sees, as the station outlines them (D-062).
        record['tags'] = self.node.tags_now()
        folder = self.frames_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        for view, image in frames.items():
            image.save(folder / f'{view}.png')
        (folder / 'shot.json').write_text(json.dumps(record, indent=1))
        print(f'  shot {name}: still after {record["still_after_s"]} s; '
              f'held={record["held"]!r} goal_met={record["goal_met"]} '
              f'twin={record["twin"]}', flush=True)
        return record

    def until_still(self):
        """
        Wait for every view to stop changing; give its frames and the wait.

        On 2026-12-05 a swing round the base was still on its way in a
        frame taken 1.65 s after the last command, while the commanded tool
        point was over the crate. Why the twin was that far behind was not
        measured: its controllers cap each joint at the URDF's velocity
        limit (twin_description.py), and the sim's pace against the wall
        clock with six views rendering was not read. A fixed wait cannot
        know either; still frames do.
        """
        start = time.monotonic()
        before = self.node.frames_after(time.monotonic(), timeout=10.0)
        while True:
            self.wait(STILL_GAP_S)
            after = self.node.frames_after(time.monotonic(), timeout=10.0)
            moved = max(float(np.abs(np.asarray(before[v], np.int16)
                                     - np.asarray(after[v], np.int16)).mean())
                        for v in VIEWS)
            if moved < STILL_DIFF:
                return after, time.monotonic() - start
            if time.monotonic() - start > STILL_TIMEOUT_S:
                raise RuntimeError(f'the views never stopped changing ({moved:.2f})')
            before = after


# --- the missions: what each step's picture shows ---------------------------------
#
# Each flight names its shots; SHOTS says which shot goes with which step, in
# which view, under what caption.

def tower_flight(p, blocks, platform, per_trip):
    """Blocks onto a platform in order; per_trip[i] is trip i's shots."""
    p.shot('scene')
    for i, name in enumerate(blocks):
        p.trip(name, platform, per_trip.get(i, {}))
    p.home()
    p.shot('home')


def fly_block_tower(p):
    tower_flight(p, ['red_block', 'green_block', 'blue_block'], 'pad', {
        0: {'above': 'above_1', 'lowered': 'lowered_1', 'lifted': 'lifted_1',
            'dropped': 'dropped_1'},
        1: {'dropped': 'dropped_2'}, 2: {'dropped': 'dropped_3'}})


def fly_rocket_launch(p):
    tower_flight(p, ['engine', 'fuel_tank', 'capsule'], 'launch_pad', {
        0: {'above': 'above_1', 'lifted': 'lifted_1', 'dropped': 'dropped_1'},
        1: {'dropped': 'dropped_2'}, 2: {'dropped': 'dropped_3'}})


def fly_moon_base(p):
    tower_flight(p, ['base_room', 'middle_room', 'glass_dome'], 'building_site', {
        0: {'above': 'above_1', 'lifted': 'lifted_1', 'dropped': 'dropped_1'},
        1: {'dropped': 'dropped_2'}, 2: {'dropped': 'dropped_3'}})


def fly_station_resupply(p):
    tower_flight(p, ['food_crate', 'water_crate', 'science_crate'], 'cargo_hatch', {
        0: {'above': 'above_1', 'lifted': 'lifted_1', 'dropped': 'dropped_1'},
        2: {'dropped': 'dropped_3'}})


def fly_comet_catcher(p):
    tower_flight(p, ['ice_chunk_1', 'ice_chunk_2'], 'freezer', {
        0: {'above': 'above_1', 'lifted': 'lifted_1', 'dropped': 'dropped_1'},
        1: {'dropped': 'dropped_2'}})


def one_trip_flight(p, block, platform):
    p.shot('scene')
    p.trip(block, platform, {'above': 'above_1', 'lifted': 'lifted_1',
                             'over_goal': 'over_goal_1'})
    p.home()
    p.shot('home')


def fly_astronaut_rescue(p):
    one_trip_flight(p, 'astronaut', 'airlock')


def fly_mars_sample(p):
    one_trip_flight(p, 'sample_rock', 'sample_box')


def fly_space_telescope(p):
    one_trip_flight(p, 'telescope', 'satellite')


def fly_planet_order(p):
    p.shot('scene')
    p.trip('mercury', 'orbit_1', {'lifted': 'lifted_1', 'dropped': 'dropped_1'})
    p.trip('venus', 'orbit_2')
    p.trip('earth', 'orbit_3', {'over_goal': 'over_goal_3'})
    p.trip('mars', 'orbit_4')
    p.home()
    p.shot('home')


def fly_sound_hunt(p):
    p.shot('scene')
    for i, name in enumerate(['lost_satellite', 'pulsar_probe', 'moon_rover'], 1):
        pad = p.platform(name)
        x, y = pad.xy
        top = pad.z + pad.height
        p.move_to(x * 0.8, y * 0.8, max(0.20, top + 0.08))
        p.move_to(x * 0.8, y * 0.8, top + 0.05)
        p.shot(f'near_{i}')
        p.move_to(x * 0.8, y * 0.8, max(0.20, top + 0.08))
    p.home()
    p.shot('home')


FLIGHTS = {
    'block_tower': fly_block_tower, 'rocket_launch': fly_rocket_launch,
    'moon_base': fly_moon_base, 'station_resupply': fly_station_resupply,
    'comet_catcher': fly_comet_catcher, 'astronaut_rescue': fly_astronaut_rescue,
    'mars_sample': fly_mars_sample, 'space_telescope': fly_space_telescope,
    'planet_order': fly_planet_order, 'sound_hunt': fly_sound_hunt,
}


# Each picture: (step number, or 'briefing' / 'complete'; the shot; the view,
# '+scan' to outline the tags it sees as a tile does; the caption).
FL, FR, BL, BR, TOP, WRIST = VIEWS
# A close-up's zoom: round the jaws, for the steps about the jaws.
ZOOM = 1.8
PICTURES = {
    'block_tower': [
        (1, 'scene', FL, 'FIND THE BLOCKS AND THE GOLD PAD'),
        (2, 'above_1', FR, 'OPEN THE GRIPPER OVER THE RED BLOCK', ZOOM),
        (3, 'lowered_1', FR, 'LOWER UNTIL THE ARM STOPS', ZOOM),
        (4, 'lifted_1', FR, 'CLOSE THE GRIPPER, THEN LIFT', ZOOM),
        (5, 'dropped_1', FR, 'OPEN IT OVER THE GOLD PAD'),
        (6, 'dropped_2', FR, 'GREEN GOES ON TOP OF RED'),
        (7, 'dropped_3', FR, 'BLUE ON TOP: THE TOWER IS BUILT!'),
        (8, 'home', FR, 'PRESS HOME'),
    ],
    'rocket_launch': [
        (1, 'scene', BR, 'FIND THE LAUNCH PAD AND THE CARTS'),
        (2, 'above_1', FL, 'OPEN THE GRIPPER OVER THE ENGINE', ZOOM),
        (3, 'lifted_1', FL, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'dropped_1', FR, 'OPEN IT OVER THE LAUNCH PAD'),
        (5, 'dropped_2', FR, 'THE FUEL TANK GOES ON THE ENGINE'),
        (6, 'dropped_3', FR, 'THE CAPSULE GOES ON TOP'),
        (7, 'home', FR, 'ROCKET READY! GO HOME'),
    ],
    'astronaut_rescue': [
        (1, 'scene', FL, 'FIND THE ASTRONAUT AND THE AIRLOCK'),
        (2, 'above_1', FL, 'OPEN THE GRIPPER OVER THE ASTRONAUT', ZOOM),
        (3, 'lifted_1', FL, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'over_goal_1', FL, 'LOWER ONTO THE HATCH, THEN OPEN', ZOOM),
        (5, 'home', FL, 'SAFE INSIDE! GO HOME'),
    ],
    'mars_sample': [
        (1, 'scene', FL, 'FIND THE ROCK AND THE SAMPLE BOX'),
        (2, 'above_1', FL, 'OPEN THE GRIPPER OVER THE ROCK', ZOOM),
        (3, 'lifted_1', FL, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'over_goal_1', FR, 'OPEN IT OVER THE SAMPLE BOX', ZOOM),
        (5, 'home', BR, 'SAMPLE SAFE! GO HOME'),
    ],
    'moon_base': [
        (1, 'scene', FL, 'FIND THE BUILDING SITE AND THE PALLETS'),
        (2, 'above_1', FR, 'OPEN THE GRIPPER OVER THE BOTTOM ROOM', ZOOM),
        (3, 'lifted_1', FR, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'dropped_1', FR, 'OPEN IT OVER THE BUILDING SITE'),
        (5, 'dropped_2', FR, 'THE MIDDLE ROOM GOES ON TOP'),
        (6, 'dropped_3', FR, 'THE GLASS DOME GOES ON TOP'),
        (7, 'home', FR, 'THE BASE IS BUILT! GO HOME'),
    ],
    'station_resupply': [
        (1, 'scene', FL, 'FIND THE CARGO SHIP AND THE HATCH'),
        (2, 'above_1', BL, 'OPEN THE GRIPPER OVER A CRATE', ZOOM),
        (3, 'lifted_1', BL, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'dropped_1', FR, 'OPEN IT OVER THE CARGO HATCH'),
        (5, 'dropped_3', FR, 'STACK ALL THREE CRATES'),
        (6, 'home', FR, 'SUPPLIES DELIVERED! GO HOME'),
    ],
    'comet_catcher': [
        (1, 'scene', FL, 'FIND THE ICE AND THE FREEZER'),
        # White ice by a white gripper: the wrist camera shows it best.
        (2, 'above_1', WRIST, 'OPEN THE GRIPPER OVER THE ICE', ZOOM),
        (3, 'lifted_1', WRIST, 'LOWER, CLOSE, THEN LIFT', ZOOM),
        (4, 'dropped_1', FR, 'OPEN IT OVER THE FREEZER'),
        (5, 'dropped_2', FR, 'THE SECOND CHUNK GOES ON TOP'),
        (6, 'home', FR, 'COMET ICE COLLECTED! GO HOME'),
    ],
    'space_telescope': [
        (1, 'scene', FL, 'FIND THE TELESCOPE AND THE SATELLITE'),
        (2, 'above_1', FL, 'OPEN THE GRIPPER OVER THE TELESCOPE', ZOOM),
        (3, 'lifted_1', FL, 'LOWER, CLOSE, THEN LIFT IT HIGH', ZOOM),
        (4, 'over_goal_1', FL, 'OPEN IT OVER THE SATELLITE', ZOOM),
        (5, 'home', FL, 'TELESCOPE READY! GO HOME'),
    ],
    'planet_order': [
        # The Sun shows only from the right; the overhead camera has all
        # four planets on their rocks.
        (1, 'scene', BR, 'FIND THE SUN AND THE ORBIT SPOTS'),
        (2, 'scene', TOP, 'FIND THE FOUR PLANETS'),
        (3, 'lifted_1', FR, 'GRAB MERCURY AND LIFT IT', ZOOM),
        (4, 'dropped_1', WRIST, 'OPEN IT OVER SPOT 1'),
        (5, 'over_goal_3', WRIST, 'THEN VENUS, EARTH AND MARS'),
        (6, 'home', FL, 'ALL IN ORDER! GO HOME'),
    ],
    'sound_hunt': [
        ('briefing', 'scene', FL, 'LOST SPACE MACHINES ARE CALLING'),
        (1, 'scene', TOP, 'FIND THE THREE MACHINES'),
        (2, 'near_1', FL, 'MOVE CLOSE AND LOWER SLOWLY', ZOOM),
        (3, 'near_1', WRIST + '+scan', 'TAP THE GREEN BOX TO SCAN IT'),
        # The arm starts at HOME, so its home shots would repeat the
        # first two: these are from other sides, or at the last machine.
        (4, 'near_2', FR, 'NOW FIND THE OTHER TWO'),
        (5, 'home', BL, 'PRESS HOME'),
        ('complete', 'near_3', FL, 'ALL THREE FOUND!'),
    ],
}


def mission(mission_id):
    return json.loads((SEEDS / mission_id / 'mission.json').read_text(encoding='utf-8'))


# --- the private twin ------------------------------------------------------------------

def check_private_domain():
    domain = os.environ.get('ROS_DOMAIN_ID', '')
    if not domain or domain == '0':
        sys.exit('set ROS_DOMAIN_ID to a private domain (not 0 or unset): the '
                 'station listens there')
    env_file = Path.home() / '.config' / 'arm_station' / 'ros.env'
    if env_file.exists() and f'ROS_DOMAIN_ID={domain}' in env_file.read_text():
        sys.exit(f"ROS_DOMAIN_ID={domain} is the station's own ({env_file})")
    if os.environ.get('ROS_AUTOMATIC_DISCOVERY_RANGE') != 'LOCALHOST':
        sys.exit('set ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST')
    if os.environ.get('FASTRTPS_DEFAULT_PROFILES_FILE'):
        sys.exit('unset FASTRTPS_DEFAULT_PROFILES_FILE: its profile stops '
                 'localhost processes finding each other')


class Twin:
    """twin.launch.xml in a session of its own, stopped by PID, all of it."""

    def __init__(self, log_path):
        self.partition = f'mission_pictures_{os.getpid()}'
        self.log = open(log_path, 'w')
        self.proc = subprocess.Popen(
            ['ros2', 'launch', 'arm_gazebo', 'twin.launch.xml',
             f'partition:={self.partition}', f'end_effector:={TOOL}'],
            stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        self.sid = self.proc.pid

    def members(self):
        out = subprocess.run(['ps', '-eo', 'pid=,sid='], capture_output=True, text=True).stdout
        return [int(pid) for pid, sid in (line.split() for line in out.splitlines())
                if int(sid) == self.sid]

    def stop(self):
        for sig, wait in ((signal.SIGINT, 15.0), (signal.SIGKILL, 5.0)):
            for pid in self.members():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, sig)
            end = time.monotonic() + wait
            while self.members() and time.monotonic() < end:
                time.sleep(0.2)
            if not self.members():
                break
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(timeout=2)
        self.log.close()
        left = self.members()
        if left:
            print(f'WARNING: twin processes still running: {left}', flush=True)
        return not left


class Camera:
    def __init__(self):
        self.lock = threading.Lock()
        self.image, self.at = None, 0.0


def make_node():
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
    from sensor_msgs.msg import Image, JointState
    from std_msgs.msg import String
    from arm_interfaces.msg import SceneState, TagDetections
    from PIL import Image as PILImage

    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         reliability=ReliabilityPolicy.RELIABLE)

    class Node_(Node):
        def __init__(self):
            super().__init__('mission_pictures')
            self.scene_pub = self.create_publisher(String, '/station/sim_scene', latched)
            self.joint_pub = self.create_publisher(JointState, '/joint_states', 10)
            self.cameras = {v: Camera() for v in VIEWS}
            for view in VIEWS:
                self.create_subscription(
                    Image, f'/cameras/{view}/image_raw',
                    lambda msg, v=view: self.on_image(v, msg), qos_profile_sensor_data)
            self.state = None
            self.create_subscription(SceneState, '/station/sim_scene/state',
                                     self.on_state, latched)
            self.tags = {}
            for view in VIEWS:
                self.create_subscription(
                    TagDetections, f'/cameras/{view}/tags',
                    lambda msg, v=view: self.tags.__setitem__(v, msg), 1)

        def tags_now(self):
            out = {}
            for view, msg in list(self.tags.items()):
                found = [{'id': int(d.id), 'x': [float(v) for v in d.corners_x],
                          'y': [float(v) for v in d.corners_y],
                          'distance_m': float(math.sqrt(d.pose.position.x ** 2
                                                        + d.pose.position.y ** 2
                                                        + d.pose.position.z ** 2))}
                         for d in msg.tags]
                if found:
                    out[view] = found
            return out

        def on_image(self, view, msg):
            if msg.encoding not in ('rgb8', 'bgr8'):
                return
            data = np.frombuffer(bytes(msg.data), np.uint8).reshape(msg.height, msg.step)
            data = data[:, :msg.width * 3].reshape(msg.height, msg.width, 3)
            if msg.encoding == 'bgr8':
                data = data[:, :, ::-1]
            image = PILImage.fromarray(np.ascontiguousarray(data))
            cam = self.cameras[view]
            with cam.lock:
                cam.image, cam.at = image, time.monotonic()

        def on_state(self, msg):
            self.state = msg

        def send_joints(self, names, positions):
            msg = JointState()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.name = list(names)
            msg.position = [float(v) for v in positions]
            self.joint_pub.publish(msg)

        def send_scene(self, name):
            self.scene_pub.publish(String(data=name))

        def frames_after(self, when, timeout):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                got = {}
                for view, cam in self.cameras.items():
                    with cam.lock:
                        if cam.image is not None and cam.at >= when:
                            got[view] = cam.image
                if len(got) == len(VIEWS):
                    return got
                time.sleep(0.05)
            missing = [v for v, c in self.cameras.items() if c.at < when]
            raise RuntimeError(f'no fresh frame from {missing}')

    from rclpy.signals import SignalHandlerOptions
    # rclpy's own SIGINT handler shuts the context down first, and the
    # cleanup's publish then raises before the twin is stopped (it left one
    # running on 2026-12-05). Python's KeyboardInterrupt does neither.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = Node_()
    from rclpy.executors import MultiThreadedExecutor
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    thread = threading.Thread(target=executor.spin, daemon=True)
    thread.start()
    return node, executor


def fly_in_twin(mission_ids, frames_root):
    check_private_domain()
    arm = Arm()
    node, executor = make_node()
    try:
        for mission_id in mission_ids:
            data = mission(mission_id)
            scene = data['sim_scene']
            out = frames_root / mission_id
            out.mkdir(parents=True, exist_ok=True)
            print(f'{mission_id}: starting a twin', flush=True)
            twin_proc = Twin(out / 'twin_launch.log')
            ok = False
            try:
                # The arm at HOME before anything renders, so no view ever
                # shows it at zero.
                pilot = TwinPilot(arm, scene, node, out)
                end = time.monotonic() + 90.0
                while time.monotonic() < end:
                    pilot.node.send_joints(arm.names + [JAWS.joint], HOME + [JAWS.opened])
                    if all(c.image is not None for c in node.cameras.values()):
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("the twin's views never sent a frame")
                print(f'{mission_id}: views up; scene {scene}', flush=True)
                node.state = None
                node.send_scene(scene)
                end = time.monotonic() + 30.0
                while time.monotonic() < end:
                    pilot.node.send_joints(arm.names + [JAWS.joint], HOME + [JAWS.opened])
                    st = node.state
                    if st is not None and st.scene == scene and len(st.names):
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError(f'the twin never built {scene}')
                pilot.next_tick = time.monotonic()
                pilot.wait(3.0)
                FLIGHTS[mission_id](pilot)
                ok = True
            finally:
                with contextlib.suppress(Exception):
                    node.send_scene('')
                    time.sleep(0.5)
                stopped = twin_proc.stop()
                print(f'{mission_id}: flight {"done" if ok else "FAILED"}; twin stopped: '
                      f'{stopped}', flush=True)
    finally:
        executor.shutdown()
        node.destroy_node()
        import rclpy
        rclpy.try_shutdown()


def plan(mission_ids):
    arm = Arm()
    ok = True
    for mission_id in mission_ids:
        scene = mission(mission_id)['sim_scene']
        pilot = Pilot(arm, scene)
        try:
            FLIGHTS[mission_id](pilot)
        except RuntimeError as error:
            ok = False
            print(f'{mission_id}: FAILED: {error}')
            continue
        last = pilot.shots[-1]
        done = pilot.world.scene.goal is None or last['goal_met']
        ok &= done
        print(f'{mission_id}: {len(pilot.shots)} shots, {pilot.t:.0f} s flown, goal '
              f'{"met" if done else "NOT MET"}')
        for s in pilot.shots:
            print(f'   {s["shot"]:12s} held={s["held"]!r:16s} '
                  f'goal_met={s["goal_met"]} tower={s["tower"]}')
    return ok


# --- the pictures ---------------------------------------------------------------------
#
# The seeds' card, measured on the pictures already there (2026-12-05): 800 x
# 450, the view at 480 x 360 in a 2 px light frame, a gold caption under it
# in DejaVu Sans Bold, on dark blue with stars.

CARD = (800, 450)
VIEW_AT = (160, 16)
VIEW_SIZE = (480, 360)
FRAME_RGB = (220, 225, 235)
BACK_RGB = (4, 8, 16)
GOLD = (255, 192, 32)
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
CAPTION_TOP = 391
CAPTION_PX = 30
# The station's scan box (ui/camera_view.py): its green, 3 px, and its words
# on the station's darkest blue, 13 px bold, over the outline.
SCAN_RGB = (0x4a, 0xde, 0x80)
SCAN_BACK = (0x05, 0x07, 0x0f)
SCAN_SUFFIX = '  -  TAP TO SCAN'


def starfield(seed):
    from PIL import Image, ImageDraw
    rng = random.Random(seed)
    card = Image.new('RGB', CARD, BACK_RGB)
    draw = ImageDraw.Draw(card)
    for _ in range(170):
        x, y = rng.uniform(0, CARD[0]), rng.uniform(0, CARD[1])
        r = rng.choice((0.6, 0.8, 1.0, 1.0, 1.3, 1.6))
        b = rng.uniform(0.35, 1.0)
        colour = tuple(int(c * b) for c in (205, 215, 240))
        draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)
    return card


def object_names():
    names = {}
    for folder in (SEEDS.parent / 'objects_seed').glob('tag_*'):
        with contextlib.suppress(OSError, ValueError, KeyError):
            names[int(folder.name[4:])] = json.loads(
                (folder / 'object.json').read_text(encoding='utf-8'))['name']
    return names


def draw_scan_box(view, tags, scale):
    """Draw the green outline and its words, as a SIMULATION tile shows them."""
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(view)
    small = ImageFont.truetype(FONT, 13)
    names = object_names()
    for tag in tags:
        points = [(x * scale, y * scale) for x, y in zip(tag['x'], tag['y'])]
        draw.line(points + points[:1], fill=SCAN_RGB, width=3, joint='curve')
        name = names.get(tag['id'], f'Tag {tag["id"]}').capitalize()
        text = f'{name}  {100 * tag["distance_m"]:.0f} cm{SCAN_SUFFIX}'
        left, top, right, bottom = draw.textbbox((0, 0), text, font=small)
        w, h = right - left + 8, bottom - top + 6
        xs, ys = [q[0] for q in points], [q[1] for q in points]
        x = min(max(sum(xs) / 4 - w / 2, 0), view.width - w)
        y = min(ys) - h - 4
        if y < 0:
            y = min(max(ys) + 4, view.height - h)
        draw.rectangle((x, y, x + w, y + h), fill=SCAN_BACK)
        draw.text((x + 4 - left, y + 3 - top), text, font=small, fill=SCAN_RGB)


def card(frame_path, caption, seed, scan_tags=None, focus=None, zoom=1.0):
    """Make the card. With `zoom`, a close-up of the frame round `focus` (pixels)."""
    from PIL import Image, ImageDraw, ImageFont
    out = starfield(seed)
    view = Image.open(frame_path).convert('RGB')
    left, top = 0.0, 0.0
    if zoom > 1.0:
        w, h = view.width / zoom, view.height / zoom
        left = min(max(focus[0] - w / 2, 0.0), view.width - w)
        top = min(max(focus[1] - h / 2, 0.0), view.height - h)
        view = view.crop((round(left), round(top), round(left + w), round(top + h)))
        left, top = round(left), round(top)
    scale = VIEW_SIZE[0] / view.width
    view = view.resize(VIEW_SIZE, Image.LANCZOS)
    if scan_tags:
        moved = [dict(tag, x=[x - left for x in tag['x']], y=[y - top for y in tag['y']])
                 for tag in scan_tags]
        draw_scan_box(view, moved, scale)
    x, y = VIEW_AT
    draw = ImageDraw.Draw(out)
    draw.rectangle((x - 2, y - 2, x + VIEW_SIZE[0] + 1, y + VIEW_SIZE[1] + 1), fill=FRAME_RGB)
    out.paste(view, VIEW_AT)
    size = CAPTION_PX
    while True:
        font = ImageFont.truetype(FONT, size)
        left, top, right, bottom = draw.textbbox((0, 0), caption, font=font)
        if right - left <= CARD[0] - 40 or size <= 18:
            break
        size -= 1
    if right - left > CARD[0] - 20:
        raise ValueError(f'caption too long for the card: {caption!r}')
    x = (CARD[0] - (right - left)) / 2 - left
    y = CAPTION_TOP + (30 - (bottom - top)) / 2 - top + 4
    draw.text((x, y), caption, font=font, fill=GOLD)
    return out


_ARM = []


def arm():
    if not _ARM:
        _ARM.append(Arm())
    return _ARM[0]


def shot_pose(record):
    """
    Return the joint positions a shot was taken at, from its shot.json.

    Not from the flight flown again offline: on 2026-12-05 that gave one
    pose of 59 up to 0.015 rad off the one flown (Space Telescope's first
    "above"); why was not looked into.
    """
    positions = dict(zip(arm().names, record['q']))
    positions[JAWS.joint] = record['jaw']
    return positions


def tool_in_view(positions, view):
    """Where the jaws are in `view`'s picture: a little above the tool point."""
    import sim_view_objects as svo
    camera = next(c for c in svo.cameras_from_urdf(arm().urdf) if c.id == view)
    pose = arm().kin.link_pose(camera.frame, positions)
    tcp = arm().kin.link_pose('tcp', positions)[:3, 3] + np.array([0.0, 0.0, 0.015])
    pixels, _ = svo.project(camera, pose, tcp.reshape(1, 3))
    if not pixels:
        raise RuntimeError(f'the tool is behind {view}')
    return pixels[0]


def compose(mission_ids, frames_root):
    """Write the pictures into each seed, and point mission.json at them."""
    for mission_id in mission_ids:
        folder = SEEDS / mission_id
        path = folder / 'mission.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        plan_ = PICTURES[mission_id]
        steps = [e for e in plan_ if isinstance(e[0], int)]
        assert sorted(e[0] for e in steps) == list(range(1, len(data['steps']) + 1)), \
            (mission_id, [e[0] for e in steps], len(data['steps']))
        written = []
        for where, shot, view, caption, *zoom in plan_:
            zoom = zoom[0] if zoom else 1.0
            shot_dir = frames_root / mission_id / shot
            record = json.loads((shot_dir / 'shot.json').read_text())
            scan = None
            if view.endswith('+scan'):
                view = view[:-len('+scan')]
                scan = record['tags'][view]
            focus = tool_in_view(shot_pose(record), view) if zoom > 1.0 else None
            name = f'step_{where}.png' if isinstance(where, int) else f'{where}.png'
            rel = f'images/steps/{name}' if isinstance(where, int) else f'images/{name}'
            target = folder / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            card(shot_dir / f'{view}.png', caption, f'{mission_id}/{where}', scan,
                 focus, zoom).save(target, optimize=True)
            written.append(rel)
            if isinstance(where, int):
                data['steps'][where - 1]['images'] = [rel]
            else:
                data[where]['image'] = rel
        # Pictures this mission no longer names: the step pictures replaced.
        named = {img for s in data['steps'] for img in s['images']}
        for old in (folder / 'images' / 'steps').glob('*.png'):
            if f'images/steps/{old.name}' not in named:
                old.unlink()
        text = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.chmod(tmp, path.stat().st_mode)
        os.replace(tmp, path)
        print(f'{mission_id}: {len(written)} pictures')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='what', required=True)
    for name in ('plan', 'fly', 'compose'):
        p = sub.add_parser(name)
        p.add_argument('missions', nargs='*', default=sorted(FLIGHTS))
        if name != 'plan':
            p.add_argument('--frames', type=Path, required=True)
    args = parser.parse_args(argv)
    unknown = [m for m in args.missions if m not in FLIGHTS]
    if unknown:
        parser.error(f'no flight for {unknown}; there are {sorted(FLIGHTS)}')
    if args.what == 'plan':
        return 0 if plan(args.missions) else 1
    if args.what == 'fly':
        fly_in_twin(args.missions, args.frames)
        return 0
    return compose(args.missions, args.frames)


if __name__ == '__main__':
    sys.exit(main())
