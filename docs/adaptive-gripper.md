# The adaptive gripper: ready for its arrival (D-063)

> STATUS: MIXED. **Since 2026-11-10 the gripper is FITTED and has been
> flown from the station** (7 real-arm launches that day, 16:38 to 23:49,
> by `~/.ros/log`; how it went is the operator's, not recorded here). Its
> torque settings were READ on 2026-11-11 (s7). The rest of this banner,
> and s1 to s6, were written before it arrived:
> **Built and tested before the gripper arrived (2026-11-06):
> nothing here has run on the real arm or touched the gripper.** What is
> EMPIRICAL: the mesh comparison, the forward-kinematics clearances and the
> offscreen GUI widths below, each with the command or file it came from;
> pymycobot's gripper types and the hardware plugin's mimic handling, read
> from their code. Everything marked ESTIMATED waits for the gripper.
> **Not run in Gazebo since this change** (no private twin was started
> beside the operator's running station); the gripper ran there as the
> simulator's default in September (its YAML's start_margin, measured
> 2026-09-15), turned 0 deg then.

The user, 2026-11-06: "we just bought elephant robotics Adaptive Gripper
(light) for myCobot 280/myPalletizer/myBuddy. can you go ahead and get
everything ready so when it arrives i can just plug it in and use it? like
model on sim arm, own option for control in end effectors, etc."

**Which part it is.** Elephant's myCobot Adaptive Gripper, the white
two-finger parallel gripper (SKU 4010700004 at retailers). No retailer
found on 2026-11-06 lists a "light" version, so "(light)" is taken to be
the colour; the station's model is the white one, from Elephant's own ROS
description (`meshes/adaptive_gripper/SOURCE.md`). If the part that
arrives has a different mounting face or fingers, this model is the wrong
one.

## 1. When it arrives, in order

1. **Rebuild first, if nobody has since 2026-11-06.** The station's own code
   (the TOOL dropdown, the bridge) is installed as a copy:
   `colcon build --packages-select arm_station arm_hardware`, with the
   station closed (the description is symlinked and already live).
2. **Swap the grippers with the arm switched off** (TURN ARM OFF). Its cable
   goes into the socket the flexible gripper's uses: both are servo 7 on the
   Atom's bus (below), so one at a time. A loose gripper wire
   once took the whole servo bus down (`mycobot-hardware.md` s13).
3. **Fit it the way the flexible gripper is fitted:** the hump on the
   housing on the same side, so the camera can see over it. The model
   assumes that (s3). Turned the other way, change the three numbers in
   s3's table before flying it.
4. **In the station: TOOL > Gripper** (named Adaptive gripper until
   2026-12-04, s8), the PIN, Yes. arm_power
   saves it and restarts the arm's controls with it, on whichever arm is
   flown (D-031). The screen arm carries it once they are back, and the
   twin once it has restarted too (4-20 s, D-057).
5. **The first time it moves on the real arm, with you watching**, under an
   approval you paste (CLAUDE.md: never through a menu). The safest first
   motion is the gripper check alone, the station closed:

   ```bash
   ssh er@192.168.50.2 '/usr/bin/python3 -' < scripts/jetson_relay.py   # the relay, in its own terminal
   ~/.venvs/mycobot/bin/python scripts/mycobot_gripper_check.py --host 192.168.50.2 --gripper adaptive
   ```

   It opens and closes the jaws only, eight steps of 5 s, and prints when
   each command went out and what the gripper's moving flag said
   (`test_mycobot_gripper_check.py` holds it to the gripper's calls alone).
   A text to paste for it:

   > I approve: Claude runs scripts/mycobot_gripper_check.py --gripper
   > adaptive on the myCobot through the relay. It moves ONLY the adaptive
   > gripper's jaws, open and closed at speeds 50 and 100, about 45 s; no
   > joint moves. The station is closed, nobody else is using the arm, and
   > I am watching it.

6. **Then from the station**, OPEN and CLOSE held in CONTROLS (D-059), as
   with the flexible gripper. The bridge logs what the gripper answered at
   start: `the adaptive_gripper reads N (answered ...; gripper_type 1 ...)`.
   "did not answer a read" means it will not be commanded that run.

## 2. What to look at the first time, and where each answer goes

| Question | Expected (source) | If different |
|---|---|---|
| Does it answer `gripper_type` 1, reads included? | yes: pymycobot 4.0.7's type 1, "Adaptive gripper". **Answered** in all 7 real-arm launches of 2026-11-10 (the bridge's start-up line, typed and untyped reads alike) | the bridge's start-up line says; `GRIPPERS` in `mycobot_bridge.py` |
| 0 closed, 100 open? | yes, by `adaptive_gripper.yaml`, which cites Elephant's `slider_control_adaptive_gripper.py` (not re-read for this) | `gripper_open_value` 0 flips it, in the bridge, not teleop |
| Closed at 0, or short of it? | unknown. The flexible one stopped ~4.4 deg of servo short and was recalibrated (`gripper-handoff.md`, row 18) | that recalibration is in the FLEXIBLE gripper's servo and leaves with it: this one has its own |
| The pads apart, closed and open | 3.57 and 43.45 mm (CAD); 20-45 mm clamping range (retailers) | `closed` / `open` in `adaptive_gripper.yaml`, then `test_mycobot_bridge.py` |
| Which way round it went on | +225 deg on link6, as the flexible gripper (ESTIMATED, s3) | s3's three numbers |
| A full stroke's time | ~1.1 s at the station's command speed (ESTIMATED: 1.0 rad/s in the YAML) | `velocity` in the YAML; the bridge's `GRIPPER_SETTLE_S` is the flexible gripper's 1.5 s |
| Weight | 110 g (Elephant's M5 page; 100 g elsewhere; 88 g at one retailer) | `mass` and the link masses in the YAML |
| A delay before the jaws move | maybe ~0.2 s: the flexible gripper had one from its servo's acceleration (`gripper-handoff.md`, "Raising the acceleration") | the bridge does NOT raise this gripper's acceleration yet (s4); after a watched check, `acceleration` 100 in its `GRIPPERS` entry |
| Its torque cap, servo 7 registers 16/17 | **200 (read 2026-11-11, s7)**, the same as the flexible's | read only, as `gripper-handoff.md` 2026-10-20 says; never `init_gripper()` without an undo row |

## 3. How it sits on the arm, and why

**Its mounting face is the flexible gripper's.** Measured 2026-11-06 off
the two `base.stl` / `gripper_base.stl` meshes, in their own gripper_base
frames: the same 7-hole LEGO pattern, hole for hole (0.00 mm apart), on a
face of the same size (54.6 x 24.3 mm), in a housing of the same bounds
(x +-29.0, y -35.85 to +15.05 mm; z to 62.23 against 62.16), with the same
hump on -y. The housings' surfaces overlay better unturned than turned half
a turn (51% against 41% of sample points within 1 mm). So the flange takes
it the two ways it takes the flexible one, +45 and +225 deg, and the
operator chose +225 for that one "so the camera can see over the hump".
`test_adaptive_gripper.py::test_the_mounting_face_is_the_flexible_grippers_hole_for_hole`
holds the holes.

Until 2026-11-06 the model had it at 0 deg (Elephant's own URDF), which the
same holes do not line up at, and on the twin's camera bracket it was
turned by the bracket's turn as well. Now, by FK on the generated URDF:

| | gripper_base on link6 | tcp on link6 |
|---|---|---|
| flexible gripper, real arm and twin | 225.0 deg | 45.0 deg |
| adaptive gripper, real arm and twin | 225.0 deg | 45.0 deg |

The tcp is turned half a turn on the housing (`tcp_yaw` pi, as the
flexible's), so HEAD's up, the tcp's -y, is the face away from the hump and
the stick moves the arm the same way with either gripper.
`test_it_sits_on_link6_as_the_flexible_gripper_does` holds both, on the
real arm's description and on the twin's bracket.

**PARK** (`park_positions_adaptive_gripper`, the real arm's
`mycobot_teleop.yaml`) is the flexible gripper's pose: the shared housing is
what comes lowest. By FK, the linkage swept as the guard sweeps it, 121
points along PARK's line from HOME:

| Fitted | PARK's joint 6 | Lowest point |
|---|---|---|
| +225 deg (the model) | -25 deg (the flexible's pose) | 17.8 mm above the table, at rest |
| +225 deg | the bare arm's pose | 51.9 mm INTO the table |
| +45 deg (copy of the description) | -25 deg | 0.0 mm: on the table |
| +45 deg (copy) | 155 deg | 17.8 mm |

`test_the_gripper_park_keeps_the_gripper_off_the_table_all_the_way` holds
the 10 mm floor, and it failed on a copy of the description before this
change (the 0 deg mount), which is how it was shown to catch a wrong
fitting. Not checked: the fingers against the arm's own links at rest,
which the flexible gripper's 155 deg pose once had by a scratch check. NOT
RUN ON THE ARM.

**Fitted the other way round**, change all three, then run
`test_adaptive_gripper.py`:

| | +225 deg (the model) | +45 deg |
|---|---|---|
| `mount_yaw` (`adaptive_gripper.yaml`) | 3.9270 | 0.7854 |
| `tcp_yaw` (same file) | 3.141592653589793 | 0.0 |
| `park_positions_adaptive_gripper`, joint 6 (`mycobot_teleop.yaml`) | -0.43633231299858233 | 2.705260340591211 |

The description is symlink-installed, so the YAML is live at once; the
teleop YAML needs `colcon build --packages-select arm_hardware`.

## 4. What drives it, and what was read to build it

- **The bridge** (`arm_hardware/mycobot_bridge.py`, `GRIPPERS`): pymycobot
  4.0.7's `set_gripper_value(0-100, speed, 1)` and `get_gripper_value(1)`,
  0-100 linear in `gripper_joint` from -0.74 (closed) to 0.15 rad (open).
  Type 1 is that library's "Adaptive gripper" in `mycobot280socket.py`,
  the class the bridge uses, and in `generate.py`. Servo id 7, for the
  acceleration writes, from Elephant's own example for this gripper,
  `mc.set_encoder(7, 2048)`
  (<https://discourse.openrobotics.org/t/how-to-control-adaptive-gripper-on-mycobot-280/25459>,
  2022). **No acceleration is written to it** until it has been watched:
  the bridge's `gripper_acceleration` defaults to -1, "the gripper's own",
  100 for the flexible gripper (measured) and 0 for this one.
- **Its five follower joints** are worked out by the hardware plugin, not
  the bridge: `JointStateTopicSystem` 1.1.0 skips a mimic joint's state in
  the message and sets it from `gripper_joint` times the URDF multiplier
  (its source at tag 1.1.0, `joint_state_topic_hardware_interface.cpp`,
  read 2026-11-06; the installed package says 1.1.0). The bridge reports
  them anyway, by the YAML's multipliers, and no longer names the flexible
  gripper's `gripper_mirror_joint` when this one is fitted.
- **gripper_teleop and CONTROLS** need nothing: both grippers command one
  `gripper_joint`, closed its lower limit. The real arm's `speed_share`
  0.8 applies to both (0.8 rad/s here, ESTIMATED).
- **The twin** (D-038) carries it (`cameras/twin.py`), and its grab
  between the jaws already knew this gripper (`sim_scenes.JAWS`, its
  parallelogram gap measured on the URDF by `test_sim_scenes.py`). Its
  wrist view, on the twin's camera bracket, turns with the gripper as the
  flexible gripper's has since 2026-10-15, so with either gripper the
  picture's horizon is rolled 54.9 deg at the start pose (-1.4 on the bare
  flange; FK, 2026-11-06). Until D-063 this gripper's view was upright,
  because the model had it unturned.
- **Block code** (D-057): "use the gripper" means the gripper the screen arm
  has, else the real arm's, else the flexible one; the stage draws this
  one's fingers (`blocks/node.py`, `JAWS`). **Superseded 2026-12-04** (s8):
  "the gripper" is this gripper alone, and "the digger" the flexible one.

## 5. The TOOL dropdown's width (offscreen, 2026-11-06)

The dropdown sits in the ARM VIEW's title row, which is how narrow the ARM
VIEW can be dragged (`station-gui-testing.md` s4, 2026-11-02). A QComboBox
is as wide as its widest item whatever its size policy (`AdjustToContents`
measured the same as the default), so naming both grippers would have cost
every tool 59 px. It is now as wide as the item it shows (`ToolBox` in
`views.py`, Qt 5's own size hint for that one item), and its list as wide
as its longest. `OpsView` alone at 1920x1080 in the theme, the drawer
open, the screen arm, Point the head, so ARM POSES shows; the lidar in
Automatic:

| Tool shown | Before (HEAD) | Both names, Qt's sizing | Now |
|---|---|---|---|
| a gripper | floor 605 px, 343 to shrink | 664, 284 | 656 (flexible) / 664 (adaptive), 292 / 284 |
| the lidar, Automatic | 891, 57 | 950, none: past the 948 px even split | 873, 75 |

The HEAD row reproduces the 891 and 57 of 2026-11-02. Without Automatic the
lidar row read 748: a probe not in the operator's state, the kind that
lesson warns about.

## 6. Lessons (2026-11-06)

- **A QComboBox sizes to its widest item whatever `sizeAdjustPolicy`
  says.** `AdjustToContents` measured the same as the default; only a
  `sizeHint` override changed it. In a splitter's title row every pixel of
  it is floor.
- **A width probe reproduced the old number before measuring the new.**
  The lidar row first read 748 against 2026-11-02's 891: Automatic, and so
  SCAN THE ROOM, had not been set. Matching the recorded number first is
  what showed the probe was in the operator's state.
- **The model's "0 is Elephant's own orientation" was true and still
  wrong for this arm**: in this description's link6, 0 deg is not a way
  those holes meet the flange. Whether Elephant's link6 differs from ours
  or their URDF is off was not looked into. The flexible gripper's
  measured fitting, on the same holes, settled it; the mesh comparison is
  what made that transferable.

## 7. Its torque settings, read on the arm (2026-11-11)

*EMPIRICAL, read only: nothing was written and nothing moved.* The user
asked "is there a torque limit on the new adaptive gripper", with it
fitted. The station sets none: the bridge sends only
`set_gripper_value(0-100, speed, 1)`, and nothing in `src/` or `scripts/`
calls a torque setter or `init_gripper()`. So the limit is whatever the
gripper's own servo holds, which this read found out.

Approved by the user's pasted text; the station closed, the arm up 2 h 44
min, port 9000 free. `scripts/jetson_relay.py` piped over SSH, then five
reads through `MyCobot280Socket` (pymycobot 4.0.7, `~/.venvs/mycobot`),
three rounds, every answer the same in all three, 8-13 ms each:

| Read | Answer | What it means |
|---|---|---|
| `get_servo_data(7, 1)` | 42 | pymycobot's `is_torque_gripper()` reads this register and lists 40 as "Force control", 9 as "Non-force control". 42 is neither; not looked into |
| `get_servo_data(7, 16)` | 200 | the maximum torque's low byte (the board returns one byte, `mycobot-hardware.md`) |
| `get_servo_data(7, 17)` | 0 | its high byte: so **200**, of 1000 on the usual Feetech scale, as the flexible gripper's read on 2026-10-13 |
| `get_HTS_gripper_torque()` | 200 | the firmware's own torque read (0x36), the same number; pymycobot gives its range as 150-980 |
| `get_gripper_protect_current()` | 1000 | 0x37; pymycobot's docstring says 1-500, so 1000 is outside its own range. Unit not stated |

So yes, it has a torque limit, and it is the flexible gripper's number,
200. That it is the same number in a different servo hints that 200 is
the factory's value for both, but nothing here shows who set it. Raising
it is `set_HTS_gripper_torque` (0x35) or `init_gripper()` (0x38, which
writes the servo's EEPROM, `gripper-handoff.md` 2026-10-20): either needs
an undo row in `mycobot-hardware.md` first, and neither has been tried.

The relay was stopped by the ssh's own PID, and `ss -ltn` on the arm then
showed nothing on 9000 or 9001.

**Lesson.** This doc said "nothing here has run on the real arm" a day
after the gripper had been flown seven times, and the first answer to the
user was given as if it had not arrived. `~/.ros/log` had the bridge's
start-up line for it in every launch. A banner says what was true when it
was written: before repeating a doc's "not yet", grep the logs for it.

## 8. Its name in the station: Gripper; the flexible one is the Digger (2026-12-04)

The user: "can we switch name of flexible gripper to digger and adaptive
gripper to gripper". Only the words a person sees changed:

| Where | The flexible gripper | The adaptive gripper |
|---|---|---|
| TOOL dropdown (`TOOL_CHOICES`, `views.py`) | Digger | Gripper |
| ARM POSES' SET boxes and their answers (`REST_TOOL_WORDS`) | the digger | the gripper |
| Block code's "use the [...]" menu (`TOOL_WORDS`, `blocks/node.py`; `arm_blocks.js`) | digger | gripper |
| Block code's "tool on the arm" (`TOOL_NAMES`, `arm_blocks.js`) | digger | gripper |
| Block code's answer once it is on | The arm has the digger now. | The arm has the gripper now. |

Everything else still says `flexible_gripper` and `adaptive_gripper`:
the saved tool (`~/.config/arm_station/tool`), the rest and home poses'
keys (`park_positions_flexible_gripper`, ...), the description's
`end_effector`, the launch files, the bridge's `GRIPPERS`, the sound
scheme and these docs. So nothing saved on a station has to change.

Block code's "use the gripper" now asks for this gripper whatever the
screen arm or the real arm has; until 2026-12-04 it kept the flexible
one if that was on either (s4). Block code's other words for "the
gripper" (its open and close block, its pointing answers) are unchanged,
so programs already written read as they did.

Tested offscreen on 2026-12-04, on the branch from `main` (`a0b2d1d`),
with `~/arm_ws/install` linked into the worktree, domain 97: the whole
`arm_station` suite, 3901 passed. In a copy, four breaks were each caught:
"gripper" asking for the flexible one again (3 failed), "digger" left out
of the blocks' menu (1), "tool on the arm" saying gripper for the digger
(1), and the dropdown's old names (2). Not yet seen on the station's
screen.
