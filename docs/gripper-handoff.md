# Gripper on the real arm — HANDOFF (2026-10-12)

> STATUS: MIXED. "Findings" are EMPIRICAL (measured 2026-10-12, sources named).
> **2026-10-13 section: EMPIRICAL, measured on the arm** - the gripper's
> position is readable (a signed byte), it does not lag, and it was
> recalibrated to close (kept; undo in `mycobot-hardware.md` s1 row 18). The
> bridge reads it (`f4388b5`), run on the arm 2026-10-13 evening. The lag:
> the station's share cut by ~0.05 s (`5dfd5c9`); the gripper's own ~0.2 s
> was its servo's acceleration, which the firmware resets to 20 every
> command - the station now writes 100 after each (`ee42145`) and leaves the
> board alone 20 ms after a command (`124961b`), all in install. The PARK
> question is open.
> **2026-10-16 section: EMPIRICAL from the station's logs, fix NOT yet run on
> the arm** - the gripper "randomly stopped responding" because one slow
> but ANSWERED command switched it off for the run; the bridge now judges a
> command by its reply, and waits 20 ms after the arm's command.
> **2026-10-20 section: READ FROM ELEPHANT'S CODE, nothing run on the arm** -
> only `init_gripper()` writes the gripper's torque cap, in the Atom firmware
> v6.5 disassembled here (the arm runs 7.3, unpublished), and nothing of
> Elephant's or ours sends it. Its values (140, 500, 980) are not our 200.
> Key phrase for a new session: **GRIPPER-HANDOFF-2026-10-12**.

## 2026-10-20: Who sets the gripper's torque cap - Elephant's code, read

*READ FROM CODE, not observed on the arm: pymycobot, the arm's own files
(the backup), and the Atom firmware v6.5, disassembled. Nothing talked to
the arm.*

**What the user asked.** "why is servo 7s max torque capped?", then "does
elephant robotics default code ever do anything to change the gripper
torque limits? take a little time to explore their code?"

**Answer: only `init_gripper()` does, and nothing sends it.** In the newest
Atom firmware there is a copy of, one routine writes the gripper servo's
maximum torque (registers 16/17), into its EEPROM, and it runs only when a
host sends command 0x38, pymycobot's `init_gripper()`. Not at boot, not on
a gripper move. Nothing of Elephant's on the arm sends it, and the station
never has. The values it writes are not the 200 this gripper holds, so who
set 200 is still unknown: Elephant's factory, or firmware 7.3 choosing
differently.

**The 200 is the whole number.** The 2026-10-13 read combined both bytes
(that session's script read `w(16)` as register 16 | register 17 << 8, and
printed `maxtorque16=200` every time), so register 17 read 0: 200 of 1000,
about 20%, on the usual Feetech scale.

### The host side: commands, and no callers

- pymycobot 4.0.7 (`~/.venvs/mycobot`) and the arm's 4.0.4b5 define, for
  the 280 (`common.py`, `mycobot280.py`, ranges checked in `error.py`):

  | call | code | range |
  |---|---|---|
  | `set_HTS_gripper_torque` / `get_HTS_gripper_torque` | 0x35 / 0x36 | 150-980 (Elephant's JN docs: 150-900, "adaptive gripper") |
  | `get_gripper_protect_current` | 0x37 | 1-500 |
  | `init_gripper` | 0x38 | replies 0 or 1 |
  | `set_gripper_protect_current` | 0x39 | 1-500 |

  plus an `is_torque` argument on `set_gripper_value` and
  `set_gripper_state` ("1: Force control"), and `is_torque_gripper()`,
  which reads servo 7's register 1: "40 - Force control, 9 - Non-force
  control". Ours is type 4, the flexible gripper; register 1 has never been
  read on it.
- **Nothing calls them.** Not `src/` or `scripts/`; and in the arm backup
  (`~/mycobot-jn-irreplaceable-2026-09-30.tar.gz`) not the factory test
  tool, not `pymycobot/demo` (its "torque" hits are the 400 server's table
  of command codes, and a README on switching torque output on and off),
  not `.bash_history`: every other hit is the library defining them. The
  test tool's servo-parameter check (`mycobottesttool/main.py`, ~2825)
  writes 22 addresses on joints 1-6 only - never servo 7, never 16 - and its
  gripper check only opens and closes (`set_gripper_value(..., 1)`).

### The firmware: one routine writes the cap

The arm reports `get_system_version()` 7.3 (`mycobot-hardware.md` s6),
which Elephant does not publish (searched 2026-10-20: their myCobot GitHub
has binaries only, and no release notes). The backup holds two older
images, `mycobottesttool/ino/MyCobot280_atom_v6.4_2020825.bin` and
`MyCobot280_atom_v6.5_20231228.bin`. v6.5, read with
`scripts/atom_firmware_scan.py`:

- **One fixed-address write to register 16 in the whole image**: a
  set-max-torque method at 0x400e1100 that unlocks the EEPROM (register
  55), writes 16/17 and locks it again, so it survives a power cut. Servo
  id and value are its arguments. Its callers, one each (`refs`): 0x400d24d8,
  a gripper method passing the gripper's own id; then 0x400d2e0c, the
  gripper init; then the command dispatcher (0x400d6914), behind the compare
  `movi a3, 0x38; bne` at 0x400d6e6a. Nothing else references the init but
  its `.eh_frame` record.
- **The init**, from its disassembly (0x400d2e0c):

  ```
  ping the gripper servo; reply 0 if it does not answer
  m = its register 4 (model minor):   4 -> reply 0;   7 -> torque 500;   else 140
  if its register 3 (model major) == 10:   torque 980
  write registers 16/17 = torque (EEPROM); read them back; reply 0 if different
  write registers 28/29 (protection current) = 300, by the method that holds "SetProtectCurrent %d"
  ```

  980 is the top of the HTS torque range, so model major 10 is presumably
  the force-control gripper. **None of 140, 500, 980 is 200.**
- **Every gripper move writes acceleration, never torque.** The firmware
  uses Feetech's SCServo library: `SMS_STS::WritePosEx` sends acceleration,
  position and speed as one 7-byte write from register 41 (0x400e2629).
  That is row 19's "the firmware writes 20 with every gripper command"
  (`mycobot-hardware.md` s1).
- The routine printing `GripperInit %d -- %d -- %d` and `GripperInit2 %d`
  is NOT this one: it writes bus id **10** (packet template
  `ff ff 0a 05 03 47 00 08`, registers 71 and 73), a value converted with
  the constants 7.23 and 1455 and clamped to 1455-2048. Some other end
  effector's, despite the name.
- **v6.4** has no gripper strings, and no call into its servo library with
  register 16, 17, 28 or 29 turned up. A rougher scan: its write wrappers
  were not pinned down as v6.5's were.

### What follows

- **Do not send `init_gripper()` to this arm without an undo row**
  (`mycobot-hardware.md` s1). It would rewrite servo 7's cap in EEPROM with
  whatever 7.3 picks - by v6.5's rule possibly 140, weaker than now.
- **Why a cap at all**, in Elephant's words, on the adaptive gripper
  (forum, 2022-05-06,
  https://discourse.openrobotics.org/t/how-to-control-adaptive-gripper-on-mycobot-280/25459):
  "If the gripper can not be closed normally, and the temperature of gripper increases, it is the parameter error on gripper." and "change the maximum temperature limit from 70 to 80, maximum torque from 1000 to 400."
  A position-controlled gripper holding something is stalled for as long as
  it holds: ~65 s at a time on 2026-10-16 (below).
- **Next, read only, nothing moves:** servo 7's registers 1, 3 and 4 (which
  branch the init would take) and 28/29. 300 there would mean an init has
  run on this gripper at some point, and the 200 came after. Needs the
  relay, so the station closed and the arm free. Not done.

### Redoing it, on 7.3 if a binary turns up

`scripts/atom_firmware_scan.py`, whose docstring has the traps: `writes`
lists every fixed-register servo access, `refs ADDR` finds what loads,
calls or lists an address, and `func` and `dis` read one function. Needs
capstone 6 in a venv outside the repo. The traps, short: linear
disassembly loses sync silently, so scan every byte offset; a function's
address found in data is its `.eh_frame` record, not a vtable; a constant
beside a register is not necessarily a servo id (the 7 beside 41 is a
length); and `memset(buf, 0, 16)` looks like a register-16 access.

## 2026-10-16: "randomly stops responding" - a retried command switched it off (read this first)

**What the user asked.** "the flexible gripper on the acutla arm will
randomly stop responding to control input"

**Found in the logs; nothing was moved.** Both station sessions that
morning (launched 10:45 and 10:53; the bridge's own logs are
`~/.ros/log/python3_5660_1792161930559.log` and
`python3_8759_1792162429992.log`) have this once each - in the second
while the arm was also being driven (the relay log, below); the first's
relay log is gone, and its 5-second lines span 24 s there, too long to say:

```
[mycobot_bridge]: a gripper command took 0.53 s - unanswered - so the gripper is no longer commanded this run, to keep the arm responsive
```

From then on `gripper_teleop` streamed and the bridge sent nothing: 13
sends, then none, in the first session; 58 in the second. The only trace on
the operator's side is a gripper that stops.

**The command HAD been answered.** The second session's relay log
(`/tmp/arm_station_relay.log`; the first's was overwritten by the restart),
on the relay's clock, 0x22 being the arm's command and 0x67 the gripper's:

```
16:32:49.318  get command  0x22                answered 49.323
16:32:49.326  get command  0x67, value 30      3 ms after that reply
16:32:49.846  return datas: []
16:32:49.849  get command  0x67, value 30      the same frame again
16:32:49.854  return datas  0x67  1
```

pymycobot 4.0.7 tries a call up to three times, its socket waiting 0.3 s
for each (`_res` in `mycobot280socket.py`, `read` in `common.py`), and the
single-threaded relay sat out its own 0.5 s wait before taking the second
try. So `set_gripper_value` returned 1, in 0.53 s. `GRIPPER_STALL_S`, 0.5 s,
had been set between the two cases measured on 2026-10-12, answered (~9 ms)
and never answered (~900 ms, three tries, -1). A command answered on its
second try lands just above the line, and nothing switches the gripper back
on until the station restarts.

**What the board drops** (`scripts/relay_log_drops.py`, the second
session's relay log; at 11:09, 16,094 requests, that one unanswered):

| reply before | request | answered of total, by ms after that reply |
|---|---|---|
| arm command (0x22) | gripper command | 0-4 ms: **0 of 1**; 4-6: 1 of 1; 20+: 4 of 4 |
| arm read (0x20) | gripper command | 0-4 ms: 19 of 19; 4-6: 1/1; 10-20: 8/8; 20+: 14/14 |
| gripper read (0x65) | arm read | 0-4 ms: 1565 of 1565; 4-10: 34/34 |
| acceleration write (0x52) | arm read; arm command | 0-4 ms: 16 of 16; 2 of 2 |
| gripper command | acceleration write | 20+ ms: 57 of 57 (the quiet window) |

So a gripper command just behind an arm COMMAND, the mirror image of
lesson 54 (requests just behind a gripper command). Only six such pairs in
the run, because the gripper and the arm were rarely driven at once: thin,
and said so in the code.

**Fixed** (`mycobot_bridge.py`; tests in `test_mycobot_bridge.py`):

1. `write_gripper` judges a command by its REPLY. Only pymycobot's -1, no
   answer to any of three tries, switches the gripper off for the run.
   Answered slowly, it logs a warning, which goes on one line:

   ```
   a gripper command was answered 1 only after 0.53 s (sent again by pymycobot): it got through, and the gripper is still commanded
   ```

   and the 5-second line counts "gripper commands answered on a retry" and
   says "gripper commanded" or "gripper NOT COMMANDED". Gripper reads and
   acceleration writes are still judged by time: losing them changes only
   what RViz shows and how snappy the jaws are, not whether they obey.
2. `wait_after_arm`: on a tick that commands both, the gripper's command
   waits `GRIPPER_QUIET_S` (20 ms) after the arm's reply. The tick is 40 ms
   at 25 Hz; arm ~5 ms, wait at most 20, gripper ~5. That this direction
   needs 20 ms is ESTIMATED, carried over from lesson 54's.
3. `scripts/fake_mycobot_relay.py`: `ARM_BUSY_S`, 4 ms (ESTIMATED): a
   gripper command that close behind an arm command's reply goes
   unanswered. Through pymycobot against it: sent at once, answered 1 in
   0.509 s, twice; 20 ms later, 0.009 s, twice.

The three tests fail against the old bridge (a copy with every sibling
package symlinked, the unbroken copy run first), and `arm_hardware`'s suite
passes (192).

**Not yet run on the arm.** After the next session with the gripper:
`python3 scripts/relay_log_drops.py /tmp/arm_station_relay.log` (before the
station is restarted - the next start overwrites it) should show no
gripper command unanswered after an arm command; the bridge's 5-second line
should still say "gripper commanded" at the end; and any "answered on a
retry" warning names a drop that still happens, to be read in the relay log
against what came before it.

**Seen in the next session (15:28 onward, `python3_73723_1792178910576.log`):**
875 gripper commands, 0 answered on a retry, "gripper commanded" at the end;
in its relay log one unanswered request of 85,856, an arm command 17 ms after
an arm command, no gripper command among them.

### "The grippers dont seem that strong" (2026-10-16, from the logs; nothing moved)

**The station is not easing off.** Through that session the bridge's
5-second line, while the jaws held something, read `sent 1, shown 9` (13
lines running, ~65 s), `sent 1, shown 21`, `sent 1, shown 19`, `sent 1, shown
17`, `sent 3, shown 12`: the command stays at closed and the jaws stop on the
object. Empty, closed reads 1-2. Nothing re-aims the command at where the
jaws stopped (`gripper_teleop` reseeds from the reading only when the next
motion starts), and `gripper_controller` sets no tolerances that would make
it hold the measured position. Closed is sent as 1, not 0
(`JOINT_LIMIT_MARGIN`, 0.005 rad): 1 unit of 100, negligible.

**So the squeeze is the servo's**, and what limits it is not known yet:

- servo 7's maximum torque, registers 16/17, read **200 of 1000** on
  2026-10-13 (the usual Feetech layout, not a datasheet); Elephant's
  setting, never written by the station (who sets it: the 2026-10-20
  section above);
- position control: the push comes from how far the jaws are held short of
  closed, and nothing can aim past closed (value 0; `set_encoder` past it
  releases the servo, above). Unless the torque cap is reached first, a thin
  object gets less squeeze than a thick one;
- the fingers are soft and bend, and since row 18 "closed" leaves ~1/4 inch
  at the tips, so a thinner object is not held at the tips at all.

**What would tell them apart, read only:** servo 7's present load (register
60) and runtime torque limit (48/49) while the jaws hold an object. Load at
the limit means the cap; load well under it means position error. Needs the
station closed (the relay takes one client) and the gripper closed on an
object: arm motion, so the operator's pasted go-ahead first.

## 2026-10-13: read the gripper, timed it, recalibrated it

All measured on the arm, each motion on the operator's pasted go-ahead with
the operator watching; the station was closed and the scripts talked
through `scripts/jetson_relay.py`. The run output is quoted, not
summarised, where a number matters.

**What the user asked.** "can you read the end effector position on the
flexible gripper? the rviz model does not quite match the physical gripper
position -- especially fully closed, the physical gripper does not fully
close, but the sim does. also, there is a wierd lag between the control of
the gripper and the physical one moving. can you fix?"

### The gripper's position CAN be read, and always could

`get_gripper_value(4)` answers in 10-14 ms: 2 before the test (closed),
98 after each open, 1 after each close. **The answer is ONE signed byte**,
and pymycobot hands it over unsigned: with the jaws limp and held shut by
hand it read **250, i.e. -6**, past the firmware's 0. So the 251 and 255 the
station saw at startup on 2026-10-12 and -13 were -5 and -1: **closed jaws**,
which the bridge drew OPEN (it called them "not a position" and showed 99).
Lesson 45 in `mycobot-teleop-investigation.md` had the first half of this.

The gripper is a bus servo, **id 7**, behind the Atom: `get_servo_data(7, 5)`
reads 7. Its registers, read one byte at a time (the two-byte mode of
`get_servo_data` returns only the LOW byte: register 56 read 184 while the
position was 1464 = 0x5B8; `get_encoder(7)` gives the whole number):

| Register | Read 2026-10-13 |
|---|---|
| 9/10, 11/12 angle limits | 0 and 4095: no limit |
| 16/17 max torque | 200 (of 1000) |
| 31/32 position offset | **1575** before the recalibration, 1531 after (`mycobot-hardware.md` s1, row 18) |
| 40 torque enable | 1 when commanded; 0 after the `set_encoder` below |

### Timing: the gripper does not lag

**Superseded the same evening: it DOES lag, ~0.2 s, inside the gripper.**
The 0.04 s below is when the moving FLAG rose; reading the jaws themselves
showed no motion for 0.13-0.2 s after every command ("The jaws, read while
they move", below). As written then:

`scripts/mycobot_gripper_check.py` (`bbb4200`), with its moving flag
(`is_gripper_moving()`) read every 0.1 s:

- every command started it moving within **0.04 s** (0.55 s on 2 of 8);
- a full stroke took **1.1-1.2 s at speed 50 and at speed 100 alike**: the
  speed argument changes nothing visible;
- Elephant's own `set_gripper_state` open/close reached the same ends as
  value 100/0;
- a close streamed as the station sends it (10 steps 0.25 s apart) was still
  moving when the stream ended and stopped **0.33 s** after the last step:
  it follows a stream.

With the 2026-10-12 relay-log result (each release reached the arm within
~250 ms), neither the station's send path nor the gripper explains a long
delay. **Superseded the same evening** - the station's log bore the
hypothesis out; see "The lag, measured and cut" below. As written then:
**The lag is NOT explained yet.** Hypothesis, untested: at every
start the station showed the gripper open while it sat closed, so the first
"close" streamed 97, 89, ... (which opens a closed gripper before closing
it) and "open" did nothing. The bridge fix below removes that. **Retest at
the station**; if the lag stays, timestamp one press against the relay log
(lesson 46's recipe).

### Why "closed" was not closed: the firmware aimed short

On the old calibration, `set_gripper_value(0, 50, 4)` aimed the servo at
**1455** (register 42/43) and it stopped at **1464**, under a light load
(register 60 read 36 of 1000). Limp and moved by hand: truly closed
**1414**, fully open **2049**, which is exactly value 100. So value 0 aimed
41 counts (~3.6 deg of servo) short of closed, with nothing in the way
(operator: "it is open all along -- there is nothing to prevent it from
closing further"). Not a weak servo: it was 9 counts from its aim.

**Trap: `set_encoder(7, ...)` past the firmware's closed does not move the
gripper and releases it.** `set_encoder(7, 1448, 20)` was acknowledged (1),
moved nothing, set register 40 (torque) to 0, left reads unanswered for ~2
s, and the jaws drifted open 1464 -> 1484, loose (operator: "i dont think i
saw it move. and it is loose now"). `set_gripper_value(0, 50, 4)` gave the
torque back. Do not drive this gripper with `set_encoder`.

**The fix, KEPT:** with the jaws at value 92 (position 2004), one
`set_gripper_calibration()`: the offset went 1575 -> 1531 and that pose
became 2048, sliding the whole 0-100 scale 44 counts toward closed. Value 0
now stops at 1463 on the new scale, 1419 on the old, against 1414 truly
closed. The operator: "the gripper end is almost fully closed, with about a
quarter of an inch gap at the end. this is acceptable, and does not need to
be changed." The cost: value 100 opens ~44 counts (~7%) short of fully
open, by the operator's choice not looked at. The undo is row 18 of
`mycobot-hardware.md` section 1.

### What the station does now (this commit; built into install, not yet run on the arm)

`arm_hardware/mycobot_bridge.py`: `gripper_reading()` decodes the signed
byte, so a startup read of 255 starts the gripper CLOSED; and once the jaws
have settled (`GRIPPER_SETTLE_S` 1.5 s after the last send, from the 1.1-1.2
s stroke above) it reads them every `GRIPPER_READ_S` 0.5 s and publishes
the reading, so RViz shows jaws that stopped short, on an object or
otherwise. While they move it still publishes what it sent:
`gripper_controller` plans each step from the reported position, and a
reading trailing a moving gripper would drag the commands back. No gripper
read while the arm settles (`SETTLE_S`), and none again in a run after one
goes unanswered.

**Still different from RViz:** the model's closed (0 rad, faces touching)
against the real ~1/4 inch at the tips. The mapping 0 = 0 rad is unchanged.

### The lag, measured and cut (2026-10-13 evening, `5dfd5c9`)

**What the user asked:** "open and close the gripper itself, watching its
position that is now visible to you, and help mitigate the lag in control
response".

**The "weird lag" of the morning was the misread position.** The station
log (`gripper_teleop`, 18:30 on the relay's clock) shows two presses of
OPEN that sent nothing - the station believed the gripper open while it
sat closed (startup read 255, fixed in `f4388b5`) - then CLOSE, whose first
command (97) opened the closed gripper before closing it.

**What was left was the station's own path**, timed stage by stage by
`scripts/gripper_lag_probe.py`, which drives ONLY `/joy` axis 9 and button
14. Rehearsed first against `scripts/fake_mycobot_relay.py`, whose jaws now
move as measured; then on the arm (operator's pasted go-ahead, watching):
the station closed, a real-arm stack from a scratch build on a private ROS
domain, two runs of eight presses, the settings switched with
`ros2 param set` between them. No arm command (opcode 0x22) went out.

Three changes, all in `5dfd5c9`:

1. `mycobot_bridge`: a streaming gripper command goes out at most every
   `gripper_send_gap` (0.07 s; was 5 Hz), and the moment it stops changing
   (the control released) its last target goes out at once, not at the next
   slot. At 5 Hz each step finished in ~0.14 s and the jaws then sat still
   until the next: stop-start motion.
2. `gripper_teleop`: `speed_share`, the share of the URDF velocity the
   command ramps at. Default 0.6 (Gazebo unchanged); the real arm's
   `mycobot_teleop.yaml` gives 0.8, 0.64 rad/s, just under the measured
   jaws (~0.7 rad/s). It was 0.48 rad/s, slower than the jaws.
3. Both are parameters read live, which is how the A/B ran.

On the arm (send times from the relay log, anchored on the bridge's startup
read; jaw motion replayed from the sends). **The jaw rows were first written
from a model with a 0.04 s response - the moving flag's.** Re-replayed with
the response measured below (0.2 s, from rest or mid-stroke), same data:

| | old rates (0.2 s, 0.6) | new (0.07 s, 0.8) |
|---|---|---|
| press -> first command at the arm | 0.05-0.20 s | 0.04-0.13 s |
| press -> jaws moving | 0.26-0.40 s | 0.24-0.33 s |
| 0.3 s tap: release -> jaws stopped | 0.42-0.47 s (first written 0.29-0.34) | 0.37-0.40 s (first written 0.24) |
| toggle: release -> jaws stopped | 1.77 s (first written 1.64) | 1.32 s (first written 1.14-1.31) |

The "old rates" run already had change 1's send-on-release, which cannot be
switched off live, so the table understates the whole change. In the
rehearsal of the truly old code the last command left 0.20-0.24 s after a
release; on the arm, new, 0.09-0.15 s.

**Where the jaws stopped** (the bridge's own reads, after each move): 1-3
units short of the last command, both runs - 99 -> 96, 76 -> 74, 56 -> 54;
closed reads 1-2. RViz now shows those. The startup read that evening: 23,
with the arm just powered on.

Traps re-hit this session: `ros2 param set` on a fresh private domain said
`Node not found`; `--no-daemon --spin-time 3` found it. A grep for the
arm-move opcode `'0x22'` in the relay log matched a gripper VALUE of 34;
count by the opcode's position, as the line above does. The station's own
start stopped a rehearsal stack running beside it on another domain, so
launch a rehearsal directly with `ros2 launch`, and stop only the children
whose environment carries its `ROS_DOMAIN_ID`.

### The jaws, read while they move (2026-10-13, 22:27-22:32)

The operator, after the changes above: "theres still a delay". In their own
station session at 22:12 (17 holds, logs kept) every release's last command
reached the arm within ~0.1 s, with no unanswered call and no repeated
command - so the station was not it. `scripts/mycobot_gripper_track.py`
(`4e90e48`) then read `get_gripper_value` between the sends, three runs,
the operator's pasted go-ahead, watching:

- **Every command takes ~0.2 s to reach the jaws.** No motion for
  0.13-0.2 s, then a ramp to ~170 units/s; ~0.23 s to a visible 3 units.
  Measured from the first command that should move them, a plain stream
  and a "kick" (first step 10 units further) were the same, 0.23-0.24 s.
- **The same mid-stroke.** "Stop at 34" sent while closing fast: the jaws
  ran on to 19 and came back to 32. "Far end at once, stop where read"
  overshot the same way (to 0, back to 8).
- **Speed 50 and 100 move the jaws identically**, start included.
- **The station's stream suits it best:** the jaws trail it by ~0.27 s and
  stop where told, no overshoot. Aimed 15 units ahead, they started
  ~0.15 s sooner but overshot ~15 units on every mid-stroke release.
- So of what the operator feels, ~0.2 s is the gripper (Elephant's
  firmware and servo) and ~0.05-0.1 s the station. Nothing tried in how it
  is commanded shortens the gripper's part.

**Trap: a read ~3 ms after a gripper command goes unanswered**, costing
0.5 s (twice in run 1), and reads during motion now and then return junk
(100, -115). The script now waits 20 ms after a send. The bridge never
reads that soon after a gripper send (0 of 229 sends had any request
within 8 ms), so the station is not exposed.

What could still shorten it, untried: the gripper servo's own settings
(acceleration, register 41; the gains) - a read first, then a servo write,
which needs an undo row (`mycobot-hardware.md` s1). Whether Elephant's
firmware feeds the servo its goal at once or gradually decides whether that
can help: reading servo 7's goal register (42/43) DURING a move would tell.

### The servo's motion profile (2026-10-13, 22:50, read only)

Servo 7's registers, still and during five moves (close, open, close, open,
to 80), on the operator's pasted go-ahead; `get_servo_data(7, ...)` and
`set_gripper_value` only, and the arm's log shows no servo write:

| register | read | meaning (the usual Feetech STS layout; not a datasheet) |
|---|---|---|
| 21 / 22 / 23 | 32 / 8 / 0 | P / D / I |
| 24, 26, 27 | 0, 0, 0 | minimum startup force; dead zones |
| 16/17 | 200 | maximum torque (of 1000) |
| 41 | **20** | acceleration, ~2000 steps/s^2 |
| 44/45 | 300 | goal time |
| 46/47 | **1000** | goal speed, steps/s |

**Elephant's firmware hands the servo its goal at once**: register 42/43
held the final goal within 0.03 s of every command (0 -> 1455, 100 ->
2048, 80 -> 1929). **The slowness is the servo's own profile:** it barely
moved for ~0.12 s, reached ~1000 steps/s after ~0.5 s, and a full stroke
(~580 steps) took ~1.1 s; an 18-unit step (2035 -> 1929) took ~0.6 s to
settle. Acceleration 20 alone predicts the measured ~0.2 s to a visible 3
units (17 steps). Registers 41, 44-47 read the same at every sample of every
move.

### Raising the acceleration (2026-10-13, 23:00, row 19)

On the operator's pasted go-ahead, register 41 only, six gripper moves:

- **Written once, it does not stick.** 50, read back 50; the next
  `set_gripper_value` put it back to 20. Elephant's firmware writes 20
  with every gripper command.
- **Written 20 ms AFTER each command, it holds for that move** (read back
  throughout), and the servo uses it at once:

| | acceleration 20 (firmware) | 50 | 100 |
|---|---|---|---|
| command -> jaws 3 units moved | 0.20 s | 0.16-0.17 s | 0.14 s |
| full close, command -> within 10 steps | ~0.95 s | 0.68 s | 0.48 s |
| a ~19 unit step, command -> settled | ~0.6 s | - | 0.24 s |

  The ~0.1 s before any motion stays, and acc 100 was only written at
  +0.04 s, so it is partly the firmware's 20.
- Restored: 20, read back 20.

**Trap: a two-byte register read in two calls can tear.** One position
read 1786 between 1490 and 1561: the jaws crossed 1536 (0x600) between the
low and high byte. Read the low byte again after the high one, or discard
a sample that jumps.

For the station this means a second relay call per gripper command,
`set_servo_data(7, 41, N)`, after each `set_gripper_value`. Not built: how
soon after the command it may go without the board dropping it (a read 3
ms after one was dropped; 20 ms worked), and whether the operator likes
the snappier jaws at 100, are both still open.

### In the station: acceleration 100, and 20 quiet ms (2026-10-13, 23:15-23:40)

The operator: "do what you think is best". Built (`ee42145`, `124961b`):

- `mycobot_bridge` writes register 41 = 100 after every gripper command,
  on whichever timer ticks first once `GRIPPER_QUIET_S` (20 ms) has passed
  since the command's reply; parameter `gripper_acceleration` (0 = off),
  read live. An unanswered write stops the writes for the run, never the
  gripper. Row 20 of `mycobot-hardware.md` s1.
- On the arm through the station's path (pasted go-ahead, watched; private
  ROS domain, `gripper_lag_probe.py`, 8 presses each): acceleration 0, then
  100. All 71 writes answered; the jaws ended 1-3 units short of each
  command at 100 as at 0. 20 restored and read back after.
- **Found in that run:** twice in 136 commands the bridge's own arm read
  went out 5-7 ms after a gripper command's reply and got no answer: ~0.5
  s with the whole bridge frozen. So after a gripper command's reply
  nothing is asked for `GRIPPER_QUIET_S`: the read is skipped, and the
  gripper command goes last in its tick, after the arm's. The fake relay
  now drops requests inside 10 ms of a gripper reply (ESTIMATED); against
  it the old bridge lost 8 requests in one probe sequence, the new none.
  **The quiet window has not yet run on the arm.**

### Next

1. Open the station with the gripper fitted and use it. The bridge's
   5-second line now counts acceleration writes and "reads skipped after a
   gripper command"; the relay log (`/tmp/arm_station_relay.log`) should
   show no `return datas: []`. Read both after the session.
2. If the jaws feel too abrupt: `ros2 param set /mycobot_bridge
   gripper_acceleration 50` (or 0), live.
3. Optional: give the model's closed the 1/4 inch tip gap.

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

- **Superseded 2026-10-13: these WERE positions** - one signed byte, so -5
  and -1, closed jaws (section above). As written then:
  **The gripper answers its read with a non-position**: 251 at 12:12, 255 at
  15:37 (typed and untyped reads alike). The bridge now commands it anyway
  (`6c02d8b`): only pymycobot's -1 is "no answer".
- **Commands get through fast**: in the 15:42 session each release of the hold
  control was followed within ~250 ms by the last command at the arm, and the
  arm acknowledged each in ~4 ms (relay log).
- **Superseded 2026-10-13** (section above): the partial close was the
  firmware's calibration, now fixed; the gripper itself was measured NOT to
  lag, so the delay is unexplained. As written then:
  **But the operator saw a "decently large delay" before the gripper moved**,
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

**Changed 2026-10-20: joint6 -25 deg, was 155.** The gripper is really
fitted half a turn from the +45 deg it was drawn at (the mount, below), and
with it drawn that way the 155 pose came within 9.8 mm of the table, under
the test's 10 mm floor. joint6 turns the flange about the same axis as the
mount, so 155 less 180 rests the gripper exactly where 155 rested the old
drawing: 17.8 mm at rest, and now >= 17.8 mm all along the line from HOME
(the wrist spins 25 deg on the way instead of 155). Measured by the guard's
hull, as above; the base and links 1-4 check was not repeated. On the
station this pose is the default only: the operator's own rest pose
(`rest_poses.yaml`, D-035) wins for the real arm, and with the gripper as
now drawn it clears the table by 29.8 mm at rest and >= 24.3 mm on the way.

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

**Superseded 2026-10-20: +225 deg.** The operator: "the flexible gripper is
actually mounted on the arm 180 degrees from what is shown in rviz (this was
done so the camera can see over the hump on the gripper)". The holes line up
every half turn, so the 45 deg above never settled which. `mount_yaw` is now
3.9270, a turn on `link6`. Three things went with it:

- **The stick did not change.** HEAD's up is the tcp's -y on every tool,
  and that was the face away from the real boss. Asked, the operator chose
  to keep the stick over "up out of the hump", so the tcp is turned half a
  turn back on the housing (`tcp_yaw`): its axes sit on `link6` exactly as
  before. The grasp point moved 5.2 mm across, the fins' own 2.6 mm offset
  turned round.
- **The twin was already right**, by accident: the wrist bracket it wears
  turned its gripper half a turn more than the station's. `arm.urdf.xacro`
  now fits the flexible gripper on the bracket by `mount_yaw` less the
  bracket's turn, so both show +225 and the twin's wrist view is unchanged.
- **PARK's default joint6 is -25 deg** (above).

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
