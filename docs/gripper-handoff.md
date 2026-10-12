# Gripper on the real arm — HANDOFF (2026-10-12)

> STATUS: MIXED. "Findings" are EMPIRICAL (measured 2026-10-12, sources named).
> **Plan steps 1-5 are BUILT and rehearsed against the fake relay (`bfd0ff7`,
> installed); step 6, the arm itself, is NOT done.** The PARK question is open.
> Key phrase for a new session: **GRIPPER-HANDOFF-2026-10-12**.

## What the user asked (2026-10-12)

1. **Build gripper control on the real arm** for the Elephant Robotics
   **flexible gripper** (fitted to the myCobot 280 JN's end). Approved: "yes,
   build gripper control on real arm".
2. **How should PARK (the resting pose, used by TURN ARM OFF / SHUT DOWN) deal
   with a fitted gripper?** The user removed the gripper before parking and
   homing today because they worried it would stick out. Answer not yet given;
   options below.
3. **HOME "stopped responding"** after fitting the gripper: deferred by the
   user ("we'll deal with the home responsiveness thing in a bit").

## Findings

**Why the gripper did nothing.** The real-arm stack runs a bare flange:
`scripts/arm_stack.sh` `select_arm` passes `end_effector:=none`. So the real
session started no `gripper_teleop` and no `gripper_controller`
(`~/.ros/log/2026-10-12-10-27-58-*/launch.log`: zero "grip" lines), and
`arm_hardware/mycobot_bridge.py` handles only the six arm joints. The GUI's
"Open and close" (`/joy` axis 9, button 14) had no listener. Not a fault: never
built.

**No official URDF exists online.** Checked 2026-10-12 through the GitHub API:
`elephantrobotics/mycobot_ros2` (only branch `humble`, 1545 files) and
`elephantrobotics/mycobot_ros` (`noetic`, 3368 files) have nothing named
flexible or soft; their gripper models are adaptive, pro adaptive and per-arm
parallel. **The sim already has the flexible gripper**, built from Elephant's
STEP (`src/arm_description/meshes/flexible_gripper/SOURCE.md`,
`config/end_effectors/flexible_gripper.yaml`, `urdf/end_effectors/flexible_gripper_macro.xacro`).
One driven joint, `gripper_joint`: 0 = closed, 0.785 rad = open; the other jaw
is `gripper_mirror_joint` (mimic). `arm.ros2_control.xacro` already has a
flexible-gripper branch.

**The vendor library supports it.** `pymycobot` 4.0.7 in `~/.venvs/mycobot`,
class `MyCobot280Socket` (what the bridge uses):
`set_gripper_value(value 0-100, speed 0-100, gripper_type=4)`,
`set_gripper_state(flag 0 open / 1 close / 254 release, speed, _type_1=4)`,
`get_gripper_value(gripper_type=4)`, `is_gripper_moving()`. Type 4 = flexible.
**UNVERIFIED on this arm:** whether its end (Atom) firmware answers type 4, and
which way the value runs (is 0 closed?). `set_gripper_value` waits for a reply
(`has_reply=True`); if the firmware never replies, every call costs the relay's
0.5 s timeout. Measure before relying on it.

**HOME was working** (relay log decoded with `scripts/mycobot_relay_log.py`'s
parser): the arm went home at 10:33:39 and joints 1-5 stayed within ~1-2 deg of
home; later presses logged "reached the home pose" in the same second because
there was nothing to move. Only an apparent problem, unless the arm LOOKED away
from home when pressed (ask the user; that would mean encoders disagree with
the arm). Diagnosis trap: the real session's `/tmp/arm_station_stack.log` was
overwritten when arm_power swapped to mock; `~/.ros/log/<launch dir>/launch.log`
and the per-node `python3_<pid>_*.log` kept it.

**Where a fitted gripper sits in the park pose** (`scripts/park_clearance.py`,
FK of collision-box corners). Control first: bare flange in park gives link5's
lowest corner -33.9 mm and the flange -6.8 mm, matching the documented "link5
5.4 cm under the floor bound (z = +20 mm), tool 7 mm below the base plane".
With the flexible gripper in park: **gripper_base's lowest corner is -44.0 mm**
(x 155, y -5 mm in base_link), 10 mm lower than link5; fingers -23 / -15 mm.
At HOME the gripper is clear (lowest 81 mm). So the gripper hangs BELOW the
arm's own mounting plane in park; whether that hits anything depends on what is
physically under that spot (the bare park pose already goes below z = 0, so the
arm must overhang there; check with the user).

## Options for PARK with a gripper (to put to the user)

1. **A second park pose for "gripper fitted"**, chosen so the gripper clears.
   Must be MEASURED on the arm: that it rests stable with power cut (the current
   pose "survived two power cuts unmoved" WITHOUT the +105 g at the tip), and
   that it clears. Needs arm motion → pasted approval.
2. **Keep the pose, if the space under it is clear.** FK says 44 mm below the
   base plane at (155, -5) mm. The user can look whether anything is there. Still
   needs the power-cut stability check with the gripper's weight.
3. **Ask for the gripper to be removed before shutdown** (a line in SHUT DOWN /
   TURN ARM OFF's confirmation when the station is configured with a gripper).
   Cheapest; relies on a person.

Either way the station must KNOW a gripper is fitted (see plan step 1): a
description without the gripper lets the body guard drive it into things, and
a description with one that is not fitted puts teleop's tip 105 mm off.

## Where it stands (2026-10-12, later)

Built in `bfd0ff7` and installed: `ARM_END_EFFECTOR` in `ros.env` (NOT yet
set on the station, so the arm still runs bare), the gripper controller on the
real-arm launch, and the bridge driving gripper type 4. Rehearsed against
`scripts/fake_mycobot_relay.py` with the real plugin and controllers: the
plugin sends 8 names and 7 positions with `gripper_joint` 7th; one startup read
and no send until asked; holding "close" sent 98 down to 1, a toggle 3 up to 99.

**Measured while building it:** pymycobot 4.0.7 answers a gripper call in
~9 ms when the board replies, and BLOCKS ~900 ms when it does not. The bridge is
single threaded, so it never commands a gripper that did not answer its startup
read, and switches the gripper off after any send slower than 0.5 s. Also: the
plugin accepts a state message WITHOUT the gripper's names (it holds the
gripper at its initial value, no crash); the `out_of_range` trap is about array
lengths, not missing names.

**Next, needing the user:**
1. Add `ARM_END_EFFECTOR=flexible_gripper` to `~/.config/arm_station/ros.env`
   (back it up first), with the gripper fitted and its cable in the arm's end.
2. Open the icon. The bridge's log line says either "the flexible_gripper reads
   N" or "did not answer a read ... will NOT be commanded". That read moves
   nothing.
3. First open/close on the arm: pasted approval (CLAUDE.md). Check which way
   0-100 runs; if 100 is closed, set the bridge's `gripper_open_value` to 0.
4. Decide PARK with a gripper (options above) BEFORE shutting down with the
   gripper on: the current park pose was never checked with it fitted.

## Seen on the arm (2026-10-12, afternoon)

- **The gripper answers its read with a non-position**: 251 at 12:12, 255 at
  15:37 (typed and untyped reads alike). The bridge now commands it anyway
  (`6c02d8b`): only pymycobot's -1 is "no answer".
- **Commands get through fast**: in the 15:42 session each release of the hold
  control was followed within ~250 ms by the last command at the arm, and the
  arm acknowledged each in ~4 ms (relay log).
- **But the operator saw a "decently large delay" before the gripper moved**,
  and value 1 ("closed") left it partly open. So the delay and the partial
  close are in the arm or the gripper. `scripts/mycobot_gripper_check.py`
  (`a6a09a4`) is the watched test that separates speed, single command vs
  stream, and value 0 vs Elephant's own close.
- **The real gripper is mounted 45 degrees CLOCKWISE of the model** (the
  operator, 15:52: its mounting holes only line up that way).
  `gripper_mount_joint` in `urdf/end_effectors/flexible_gripper_macro.xacro`
  has `rpy="0 0 0"`; the fix is a yaw of plus or minus pi/4 there. Which sign
  depends on which side "clockwise" was seen from: confirm with the operator
  (a render of both) before changing it. It moves the jaws' plane, so it
  changes where the fingertips are, which teleop steers.

## PARK with the gripper on (BUILT 2026-10-12, `e6b5014`; NOT run on the arm)

The operator: PARK must work with the gripper on; the station has to know it
is fitted and plan for it. It knows from `ARM_END_EFFECTOR` (ros.env), which
now reaches teleop and `arm_power` as `end_effector`.

**Why the bare pose cannot be used.** The base's collision box starts at z 0,
so the tabletop is z 0. In the proven resting pose the model puts the flange
6.8 mm below that: the folded wrist LIES ON THE TABLE, which is also why it
holds when power is cut. With the gripper fitted (mount +45 deg, below) the
same pose puts the gripper 73.5 mm into the table.

**The gripper's pose**, `park_positions_flexible_gripper` in
`arm_hardware/config/mycobot_teleop.yaml`: joints 1-3 as the proven pose
(-2.81, -79.89, -73.47 deg), joint4 10, joint5 150, joint6 155 deg. Found by
sweep (scratch FK): with joints 1-4 as proven no joint5/6 keeps the gripper
off the table (best -20 mm); sweeping 4/5/6 with the wrist still at table
level found 17, and of those only the joint4 ~ +10 family's straight line from
HOME stays clear (the -60 family dips under the table or into the base on the
way). By the guard's own hull, jaws swept across their stroke: the gripper is
>= 12.5 mm above the table all along the line from HOME, 17.8 mm at rest.
`test_flexible_gripper.py` holds the 10 mm floor; no gripper corner entered
the base or links 1-4 in the scratch check.

**Unknown until run on the arm:** the wrist sits ~10 mm higher than in the
proven pose, so it may not rest on the table and may drop when power is cut.
That is the approved run: TURN ARM OFF with the gripper on, watched; then the
pose read back at the next power-on, against the pose before the cut.

Teleop with a gripper and no pose of its own: PARK never starts, so
`arm_power` times out at PARKING and cuts nothing. `arm_power` with no pose of
its own: refuses to start.

**The mount (`mount_yaw`, +45 deg).** "45 deg clockwise from the sim view":
the station's RViz camera sits at (0.505, 0.475, 0.852) m looking down at
HOME, where the flange's +z points away from it (view . z = 0.75), so
clockwise on screen is +yaw.

## Plan (steps 1-5 built; kept for the reasoning)

1. `ros.env` gains `ARM_END_EFFECTOR` (default `none`); `arm_stack.sh`
   `select_arm` passes it instead of the hard-coded `none`.
   `arm_bringup/launch/robot.launch.xml` already starts `gripper_teleop` and the
   gripper controller whenever `end_effector != none`. `run_station.sh --check`
   should report it.
2. `mycobot_bridge.py`: parameters for the gripper (type 4, joint
   `gripper_joint`, open angle 0.785). `on_command` latches the gripper target
   (`match_by_name` already ignores unknown joints); the write timer sends
   `set_gripper_value` only when the target changes, rate-limited, in the SAME
   single-threaded timers (the socket is not thread safe). The state message
   must always carry the same names: add `gripper_joint` with the last COMMANDED
   value (like `publish_sent`), never a short message (`std::out_of_range`
   inside controller_manager). Read `get_gripper_value(4)` once at startup and
   log it: the read-only firmware check.
3. `scripts/fake_mycobot_relay.py`: answer the gripper opcodes (from
   pymycobot's `ProtocolCode`; mark them library-derived, not arm-measured).
4. Rehearse the whole real-arm stack with `end_effector:=flexible_gripper`
   against the fake relay (recipe in the fake relay's docstring), private domain.
5. Tests in `src/arm_hardware/test/` beside the bridge's; negative controls in a
   COPY with every sibling package symlinked and the unbroken copy run first
   (`station-gui-testing.md` s4, 2026-10-12).
6. On the arm: the startup read needs the arm ON (user's OK); opening/closing
   the gripper is arm motion → **approval as pasted text** (CLAUDE.md).

Also: another session (gamepad, D-027) works in this checkout; `git status`
before every commit, stage only your own files.
