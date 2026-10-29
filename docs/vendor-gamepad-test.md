# Elephant's own gamepad script on our arm: a smoothness comparison

> **STATUS: MIXED.** Sections 1-7 are the plan, written 2026-10-28 on the
> WSL2 dev machine. Section 8 is EMPIRICAL: everything in it was run on the
> OptiPlex and the arm the same evening, and the comparison's result is the
> operator's, by eye. Section 9 is how to show the vendor scheme again. What is
> EMPIRICAL is only what was read: the vendor script's source (fetched from
> GitHub 2026-10-28 and read in full) and our own notes on the arm. Every
> "expected" below is a guess until the OptiPlex checks it.

## 1. Why, and what the result can and cannot say

The group asked: does the arm jitter when driven by the control scheme that
comes with the myCobot? If it does not, the jitter is in how WE command it. If
it does, it is the arm.

The vendor's script is `demo/handle_control/myCobot280_handle_control.py` in
`https://github.com/elephantrobotics/pymycobot`. It moves the arm with the
firmware's own `jog_coord` and ends the move with `stop()`. It never streams
setpoints, which is what `mycobot_bridge` does. Our notes already name this
untried path (`mycobot-hardware.md` s10, "Paths this opens", item 3).

**The trap in the comparison: speed.** `docs/mycobot-teleop-investigation.md`
(2026-10-08) measured that roughness is set by each joint's speed: fast joints
are smooth, joints commanded below ~2 deg/s stall ~60% of the time. The
operator drove it and said faster looked smoother. The vendor script jogs at
speed 50 (ours: speed 20 at the station). **A smooth vendor run at 50 would
say little**, because a fast joint is smooth either way. So:

| Run | What it is | Answers |
|---|---|---|
| A | the script as shipped, speed 50 | what Elephant's own scheme looks like |
| B | the same script, the `50` in each `jog_coord` changed to `20` (see 5) | the nearest to ours; the number that bears on the group's question. **Not like-for-like (corrected 2026-10-28):** our 20 is the speed byte `mycobot_bridge` sends with every `send_angles` (about 30 deg/s per joint), and the station's Slow/Normal/Fast change the step per tick, not that byte; the vendor's 20 is `jog_coord`'s firmware jog rate, never measured. Equal numbers, not equal motion |
| C | our station, same moves, same pose, same eye | the thing being compared |

What the speed number means in deg/s for `jog_coord` is **not measured**. Do
not write one down until it is.

Whatever the outcome, it is a visual comparison unless someone records it.
A phone video of the arm, as the bench stage did, is enough to compare runs
side by side.

## 2. What was changed in their script, and why

The copy is `scripts/mycobot_vendor_handle_f310.py`. Every change is tagged
`ARM_WS EDIT n` in the file; the rest is byte for byte the vendor's. Check with
a fresh download and `diff` (section 3).

| # | Change | Why |
|---|---|---|
| 1 | the `RPi.GPIO` block removed; the pump buttons print instead | it drives a Raspberry Pi's header for a vacuum pump. The Jetson arm has neither, and the import fails |
| 2 | serial port `/dev/ttyTHS1` at 1000000, not the Pi's `/dev/ttyAMA0` | that is the port this arm has (`mycobot-hardware.md`). The `get_port_list` import is dropped with it |
| 3 | `RELEASE_AXIS` and `POWER_AXIS` set to -1 | on the F310 under Linux, axes 2 and 5 are the triggers. Squeezed fully, the vendor code calls `release_all_servos()`: **the arm goes limp** |
| 4 | `mc.stop()` in a `finally` at exit | their loop has no exit path. Ctrl-C mid-jog would leave the firmware jogging |
| 5 | `--speed N` (1-50, default 50) for every `jog_coord`; added 2026-10-28 after the runs | to show the scheme at other speeds (section 9). The pose buttons keep 50 |

**Not changed on purpose:** the jog and stop logic, the speed 50, the D-pad,
the gripper buttons, and their busy loop (no sleep, so it spins a core of the
Jetson; recorded, not fixed).

**The Linux axis map already suits the F310.** `AXIS_MAP` for Linux
(x=1, y=0, z=4, rz=3, triggers 2 and 5) is the kernel joystick order in
`docs/gamepad.md` s2: left stick 0/1, left trigger 2, right stick 3/4, right
trigger 5. An earlier note in this session called it the Elephant handle's;
that was wrong. It is a guess that pygame reports the same order here, and
step 4b below checks it.

## 3. On the OptiPlex, before the arm (nothing here touches it)

1. `git pull`, then confirm the script is the vendor's plus its marked edits (four then, five since section 9):
   ```bash
   curl -sSfL -o /tmp/orig.py https://raw.githubusercontent.com/elephantrobotics/pymycobot/main/demo/handle_control/myCobot280_handle_control.py
   diff /tmp/orig.py scripts/mycobot_vendor_handle_f310.py
   ```
   Every differing hunk should sit next to an `ARM_WS EDIT`. If upstream has
   changed since 2026-10-28, say so and re-diff before trusting section 2.
2. **Does the arm's pymycobot have what the script calls?** The arm runs
   4.0.4b5, a beta. The wheel is inside
   `~/mycobot-jn-irreplaceable-2026-09-30.tar.gz` on the OptiPlex
   (`mycobot-hardware.md` s1). Unpack it into a scratch folder and grep the
   wheel for `class MyCobot280`, `def jog_coord`, `def stop` and
   `def set_gripper_state`. A missing name changes the plan; read the result
   before going on.
3. **Build pygame without internet on the arm.** The arm has none by design
   (`mycobot-hardware.md` s1 bans `pip` and `apt` there). Download the wheel
   on the OptiPlex for the arm's interpreter (Python 3.8, aarch64) straight
   into a folder for a FAT32 stick (exFAT cannot be read there, s11):
   ```bash
   pip download --only-binary=:all: --no-deps --python-version 3.8 --implementation cp --abi cp38 --platform manylinux2014_aarch64 -d /tmp/pygame_wheel pygame==2.5.2
   pip install --only-binary=:all: --no-deps --python-version 3.8 --implementation cp --abi cp38 --platform manylinux2014_aarch64 --target /media/$USER/ARMTEST/pylib pygame==2.5.2
   ```
   Both are expectations: whether a wheel with those tags exists for this
   version is exactly what the first command finds out. If it does not, use the
   newest version that has one. Copy `scripts/mycobot_vendor_handle_f310.py`
   onto the same stick.

With the stick approach **nothing is installed on the arm at all**; pygame
lives on the stick and goes home with it. That is the reason for the choice,
not a doubt about the operator's permission to install.

## 4. On the arm

**Read-only checks first** (SSH as `er`; moves nothing, writes nothing):

```bash
ls -l /dev/input/                      # does a pad show up once it is plugged in?
zcat /proc/config.gz | grep -E 'XPAD|JOYDEV'
python3 --version                      # expected 3.8
ps -C jetson_relay,python3 -o pid,comm # is anything holding the port? names truncate at 15 chars
```

- **4a. Does the kernel know the F310?** The arm's kernel is `4.9.253-tegra`.
  Whether it has the `xpad` driver is **unknown**. With the F310's switch on
  **X** (`gamepad.md` s2) plug it into the arm and look for `js0` in
  `/dev/input`. If there is none, the switch on **D** makes it a generic HID
  joystick, but its layout changes (triggers become buttons): the axis map
  must be re-read with pygame before anything is run.
- **4b. Read the pad before commanding anything.** Run a ten-line pygame
  script that prints axes, buttons and the hat, move each control, and check
  the numbers against the script's `AXIS_MAP`. Its file stays on the stick.
  This needs no motion and no serial port.

**Then the run**, only after the operator's pasted approval (section 6):

1. Stop our relay (Ctrl-C in the session that started it) and the station
   stack (`scripts/kill_sim.sh`), because the script opens `/dev/ttyTHS1`
   itself and the relay takes one client.
2. The arm must be powered and its port ready: after a power-on the port is
   unusable for ~90 s (`mycobot-hardware.md` s13).
3. ```bash
   PYTHONPATH=/media/er/ARMTEST/pylib python3 -B /media/er/ARMTEST/mycobot_vendor_handle_f310.py
   ```
   `-B` keeps bytecode off the stick and the card. Over SSH with no display,
   prefix `SDL_VIDEODRIVER=dummy`. If the stick events never arrive, add
   `SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1`; both are guesses.
4. **Start with the vendor's own first step**: Right 1 on the Elephant handle
   goes to the initial pose. On this script the equivalent buttons are
   BUTTON_MAP 5 (to_init, joint angles `[0,0,-90,0,0,0]`) and 4 (to_home, all
   zeros). Both are slews at speed 50 to a fixed pose from wherever the arm
   is. **Do not press them unless the path is clear.** The first jog is the
   safer first move.
5. Quit with Ctrl-C. EDIT 4 sends `stop()`. If the arm is still moving, the
   power switch is the stop (the same sentence as the bench stage).

**Hazards worth knowing, all read from the code:**
- There is no workspace limit, no enclosure and no joint-limit check in this
  script. The firmware's own limits are all there is. Our enclosure bounds do
  not apply.
- Only an exact full-deflection reading (`== 1.00`) starts a jog, and the
  stick must fall back under 0.1 to stop it. Easing from 1.0 to 0.5 does not
  stop it.
- `stop()` is global: releasing one stick stops every jog.
- The D-pad diagonal does nothing, but leaves any running jog running.

## 5. Run B: matching our speed

For run B, copy the script to a second file and change each
`jog_coord(..., 50)` to `jog_coord(..., 20)`. That is 12 calls; count them
with `re.findall`, not by eye. Keep the original on the stick untouched for
run A. This is a change to what is compared, so write it down in the results.

## 6. The approval text (to be pasted by the operator, never a menu)

Write it fresh at the arm with the real numbers. It must say: what moves
(Cartesian jogs and, if pressed, the two pose buttons), how far (not limited
by the script: the operator's hand is the limit), speed 50 or 20, for how
long, that the arm is free and the operator is watching with a hand by the
power switch, that the relay and station are stopped, and what is excluded
(servo registers, the trigger release, the pump). Then wait for the paste.

## 7. What to write down afterwards

- The results of 3.2 (names present in 4.0.4b5), 4a (does `js0` appear), 4b
  (the axis numbers actually seen).
- Per run: speed, which controls, what was seen, and whether a video exists.
- Whether `jog_coord` with two sticks held does anything useful.
- If anything was installed on the arm after all (the plan avoids it), a row
  in the undo table of `mycobot-hardware.md` s1, **committed as PLANNED before
  the change** and its number quoted afterwards, with an undo (for a
  `--target` or `--user` install: remove the folder or `pip uninstall`).
- Update this file's STATUS banner from FORWARD-LOOKING to what happened.

## 8. Results so far

**Section 3, on the OptiPlex, 2026-10-28 (evening). Nothing touched the arm.**

- **3.1, the diff.** Upstream `main` fetched again: every differing hunk is
  the header comment or an `ARM_WS EDIT` (1 to 4). Section 2 holds. The
  triggers' `-1` is safe: `RELEASE_AXIS` and `POWER_AXIS` are only compared
  with `event.axis`, never passed to `get_axis`.
- **3.2, the arm's pymycobot.** The 4.0.4b5 wheel from the backup tarball,
  imported on its own path (`pymycobot.__version__` read `4.0.4b5`):
  `MyCobot280` has every method the script calls, namely `jog_coord`, `stop`,
  `send_angles`, `set_gripper_state`, `set_basic_output`, `power_on` and
  `release_all_servos`. They come from `CommandGenerator` (`generate.py`),
  where `jog_coord` takes speed 1 to 100.
- **3.3, pygame.** The OptiPlex has no `pip` (`/usr/bin/python3: No module
  named pip`), so the commands in 3.3 do not run here. PyPI does have
  `pygame-2.5.2-cp38-cp38-manylinux_2_17_aarch64.manylinux2014_aarch64.whl`
  (and 2.6.1). It was fetched with `curl`, checked against PyPI's sha256, and
  unzipped into a `pylib` folder, which is the same as `pip install --target`
  for a wheel. That folder is 42 MB. The wheel needs glibc 2.17; the arm is
  Ubuntu 20.04 (2.31). Whether it actually imports on the arm is **not yet
  known**.
- **Staged for the stick** (FAT32, label ARMTEST; it was not plugged in, so
  everything sits in a scratch folder on the OptiPlex, outside the repo):
  `pylib/`, the script, a run-B copy `mycobot_vendor_handle_f310_speed20.py`
  (all 12 `jog_coord` speeds 50 changed to 20, counted; the two
  `send_angles(..., 50)` pose buttons left at 50), and `pad_read.py` for 4b
  (prints axes, buttons and hat, opens no serial port).

**Section 4, read-only checks on the arm, 2026-10-28 (evening), over SSH
from the OptiPlex. Nothing was sent to the servo bus.**

- **4a.** The F310 (switch on X) is `046d:c21d Logitech, Inc. F310 Gamepad
  [XInput Mode]` in `lsusb`, and `/dev/input/js0` exists. The kernel
  (`4.9.253-tegra`) has `CONFIG_JOYSTICK_XPAD=y` and `CONFIG_INPUT_JOYDEV=y`.
  Python is 3.8.10. Nothing held `/dev/ttyTHS1` (`fuser` empty).
- **pygame runs from the stick:** `PYTHONPATH=/media/er/ARMTEST/pylib
  python3 -B` with `SDL_VIDEODRIVER=dummy`, run over SSH, imported
  `pygame 2.5.2 (SDL 2.28.3, Python 3.8.10)` and saw `Logitech Gamepad F310`,
  6 axes, 11 buttons, 1 hat. At rest, axes 2 and 5 read -1.0: the triggers.
  `SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS` was not needed.
- **4b.** A 120 s recorder (extremes only, rounded as the script rounds)
  while the operator worked every control: every axis 0 to 5 reached both
  -1.0 and 1.0, so the `== 1.00` full-deflection test can fire on each
  stick. Buttons 0 to 5 and all four hat directions arrived. **The triggers
  reach 1.0 too**, so on the vendor's unmodified Linux map a full squeeze
  WOULD have released every servo: EDIT 3 is needed. What was not recorded
  is which physical stick direction gave which axis; the order is the
  kernel's (`gamepad.md` s2), and the first jog of run A shows it.

**The runs, 2026-10-28 (evening), on the operator's pasted approvals.**

- **A** (speed 50) and **B** (speed 20): the vendor script, started from the
  OptiPlex over SSH with `timeout -s INT 180`, the F310 in the arm. Each ran
  its full 180 s and ended on the interrupt with no `stop on exit failed`
  line, and the port was free afterwards. The servo gains were then joint1
  P 40 / D 64 and joint2 D 64 (`mycobot-hardware.md` s1, rows 13-14).
- **C**: the station, SWITCH TO REAL ARM, the F310 on the OptiPlex, Point
  the head. Same gains.
- **The gains back to factory** (rows 13-14 undone; a full read of all six
  joints before and after differed in those three registers only), and the
  station driven again.
- **The result, the operator's words:** "the factory gains worked the best",
  and "with factory gains, [our control scheme] performs at similar jitter to
  the vendor control scheme". So, to the group's question: **on factory gains
  our scheme jitters about as much as Elephant's own; the jitter is not
  something our streaming adds.** By eye, not recorded per run: no
  per-run notes on A, B and C were taken, the vendor script was not re-run on
  factory gains, and which station speed level was used is not written down.
- **Kept:** the factory gains, "for now" (the operator, 2026-10-28).

## 9. Showing the vendor scheme again

```bash
scripts/vendor_gamepad_demo.sh               # jog speed 50, the vendor's
scripts/vendor_gamepad_demo.sh --speed 20    # any whole number 1-50
scripts/vendor_gamepad_demo.sh --check       # the checks only; nothing runs
```

Before it: the ARMTEST stick and the F310 (switch on X) in the **arm's**
USB, and the station closed or on SWITCH TO SIMULATION. It checks those over
SSH and says which is missing, copies this checkout's
`scripts/mycobot_vendor_handle_f310.py` onto the stick, and runs it there.
**Ctrl-C stops it**, and the script sends `stop()` as it exits. Driving: push
a stick all the way to start a jog, and let it back to centre to stop.
Section 4's hazards all apply: no enclosure, and LB/RB swing the arm at 50 to
a fixed pose from wherever it is.

`--speed` is `ARM_WS EDIT 5` in the script: every `jog_coord` uses it. It
stops at 50, the vendor's own, because what the numbers mean in mm/s or
deg/s has never been measured. The pose buttons stay at 50. The stick's
`mycobot_vendor_handle_f310_speed20.py` (run B) is superseded by
`--speed 20`.

Tested 2026-10-28: the argument checks (99, 0, `x`, a missing number, an
unknown flag: each refused, exit 2), and `--check` on the arm, which with
the F310 on the OptiPlex reported only the missing gamepad. **Not yet tried:**
a full run through this launcher, and the refusal for a busy serial port.

## 10. Lessons (2026-10-28)

- **The OptiPlex has no `pip`**, so section 3's `pip download` cannot run
  there (`/usr/bin/python3: No module named pip`). A wheel is a zip file:
  fetch it from PyPI's JSON API with `curl`, check its sha256 against the
  same JSON, and `unzip` it into the stick's `pylib/`. That is what
  `pip install --target` does for a wheel, and nothing touches the arm.
- **pygame over SSH needed only `SDL_VIDEODRIVER=dummy`.** The pad's events
  arrived with no window and without
  `SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS`.
- **Every run ends in a traceback, and that is the clean ending.** Under
  `timeout -s INT 180` both runs printed the line below and exit 124, and no
  `stop on exit failed` after it, which is EDIT 4's `stop()` succeeding:
  ```
  KeyboardInterrupt
  ```
- **Read the registers before writing them back.** The doc said joint1 was
  P 40 / D 64 and joint2 D 64 (rows 13-14), and the full read agreed. It
  also showed registers 13 and 38 off the factory table on joints 4-6, which
  neither hardware doc nor the investigation notebook mentioned (`mycobot-hardware.md` s12). Untouched; only a full
  read would have shown them.
- **Ask for the observations before the next change, not after.** The runs
  on the old gains have no per-run notes because the gains were changed
  before anyone wrote down what A, B and C looked like. Once the registers
  move, those runs cannot be repeated as they were.
- **Hold the pad and the stick to one machine per step.** The F310 has to be
  in the arm for A and B and in the OptiPlex for C. Say which at every
  step; `--check` (section 9) names a missing pad.
