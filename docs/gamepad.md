# The gamepad: a Logitech F310 on the station host

> **STATUS: MIXED.** Sections 2, 3 and 5 are EMPIRICAL, measured on the
> OptiPlex on 2026-10-12 with the F310's switch on X: what the gamepad sends,
> where each control arrives through the station's reader, and what the
> reader does when the gamepad is unplugged. Section 4's layout is the
> operator's, built and tested headless. **Not yet run with the station, on
> the simulator or on the arm.** Why it is built this way: D-027 in
> `station-decisions.md`.

## 1. How it reaches the arm

```
F310 --USB--> game_controller_node --/station/gamepad/joy--> station GUI
                                                               |  moves the on-screen controls
                                                               v
                                                        CONTROLS panel --/joy--> arm
```

The panel stays the station's only `/joy` publisher. A second one would
fight it, which is why the keyboard is off at the station (`arm_stack.sh`).
The reader is started by `scripts/run_station.sh` and reaped with the rest
by `kill_sim.sh` (`joy/game_controller_node` in `lib_sim_procs.sh`). Its log
is `${TMPDIR:-/tmp}/arm_station_gamepad.log`.

Where the code is:
- `src/arm_station/arm_station/resources/gamepads/f310.yaml`: the layout.
- `control/gamepad.py`: what each message means.
- `ui/gamepad_input.py`: hands that to the panel.
- `test/test_gamepad.py`: the layout written down as assertions.

## 2. What the F310 sends (EMPIRICAL, 2026-10-12)

`lsusb`: `046d:c21d Logitech, Inc. F310 Gamepad [XInput Mode]`. The kernel's
`xpad` driver gives `/dev/input/js0` (readable by the logged-in user) and an
`eventN`. On **D** the F310 becomes `046d:c216`, a different device with a
different layout, and its triggers become buttons. **Keep the switch on X.**

**The kernel joystick device**, read directly with a short script and every
control pressed in turn, two runs:

| Control | js0 | Reading |
|---|---|---|
| A B X Y | button 0 1 2 3 | the X-labelled button is `BTN_X`, the Y-labelled is `BTN_Y` |
| LB RB | button 4 5 | |
| BACK START, Logitech | button 6 7, 8 | |
| Left stick click, right stick click | button 9 10 | |
| Left stick | axis 0 (left -), 1 (up -) | analog, ±32767 |
| LT, RT | axis 2, 5 | -32767 released, +32767 squeezed |
| Right stick | axis 3 (left -), 4 (up -) | analog |
| D-pad | axis 6 (left -), 7 (up -) | only -32767, 0, +32767 |
| MODE | nothing | see below |

**MODE sends no event, and swaps the left stick with the D-pad inside the
gamepad.** With its light on, the left stick arrived on axes 6/7 as full on or
off, and the D-pad on 0/1. The software cannot undo it or even see the press.
This is why START switches modes. If the left stick suddenly moves the arm in
jerks, or the D-pad aims the head, MODE has been pressed: press it again. For
the exhibit, cover it.

**Stick drift:** at rest the sticks read 0 or -2 out of 32767, but after one
test the right stick came back to rest at -779 (2.4% of travel) and stayed
there. The reader's dead zone, 0.05, is above that.

**The station's reader** is `game_controller_node` from the joy package. It
publishes SDL's standard gamepad layout, not js0's: on this F310 it published
**6 axes and 21 buttons, all resting at 0** (triggers too). SDL lists it as
`Logitech F310 Gamepad (XInput)`, GUID `030005ff6d0400001dc2000014400000`,
mapped. At rest it re-sends its state at **14.4 Hz** (autorepeat_rate is set
to 20), longest gap **101 ms**, over 7.2 s. The station lets go of everything
after 0.5 s of silence. Started asking for a gamepad that is not there
(`device_id:=5`), it keeps running and waits rather than exiting.

## 3. Where each control arrives through the reader (EMPIRICAL, 2026-10-12)

Each control pressed in turn by the operator, logged through
`game_controller_node` on an isolated domain. It is SDL's documented order
exactly, and `f310.yaml` matches it:

| Control | Reader's index | Reading |
|---|---|---|
| A, B, X, Y | button 0, 1, 2, 3 | |
| BACK, Logitech, START | button 4, 5, 6 | |
| Left stick click, right stick click | button 7, 8 | |
| LB, RB | button 9, 10 | |
| D-pad up, down, left, right | button 11, 12, 13, 14 | |
| Left stick | axis 0 (left +), axis 1 (up +) | -1 to 1 |
| Right stick | axis 2 (left +), axis 3 (up +) | -1 to 1 |
| LT, RT | axis 4, axis 5 | **0 released, -1 squeezed** |

Up and left read positive, the `/joy` contract's way round, so `invert` is
empty. Buttons 15 to 20 are SDL's (paddles, touchpad); the F310 has none.

**Unplugged and plugged back in:** the reader logged
`Game controller Removed: Logitech F310 Gamepad (XInput).`, published
**nothing** for the 7.4 s the gamepad was out, then found and reopened it by
itself (`Controller Found`, `Opened game controller`), and the next press
arrived. So the station's 0.5 s silence timeout fires on an unplug, and the
station does not need restarting after a replug.

To repeat it, run the reader on an isolated domain, on a topic nothing
listens to. The ROS settings below are what keep it away from the arm:

```bash
env -u FASTRTPS_DEFAULT_PROFILES_FILE ROS_DOMAIN_ID=87 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST \
  ros2 run joy game_controller_node --ros-args -r joy:=/gamepad_probe/joy
```

Then press each control in turn and compare the indices with
`f310.yaml`'s `axes`, `buttons` and `invert`. Do not unset the profile and
leave the domain at 16: that publishes on the live graph.

**What it took: five runs.** Two got no presses at all, and both had been
started while the assistant carried on working in the same turn. The run
that worked was started, given its list, and then the turn ended. Two more
went wrong at the gamepad, one with the sticks moved in circles, which logs
every direction and says nothing about which was which. So ask for one
direction at a time, with a release between ("push up, let go").

## 4. The layout, in operator terms (the operator's, 2026-10-12)

**The Logitech button switches the gamepad on and off**, in every mode. It
starts **off**, and off it does nothing at all. Each change is a MISSION LOG
line: **GAME CONTROLLER ON**, **GAME CONTROLLER OFF**. If it goes quiet while
on (unplugged, usually), it switches itself off and the log says **GAME
CONTROLLER DISCONNECTED**. Plugged back in, it stays off until the Logitech
button is pressed, so a gamepad plugged in with a stick knocked over does
nothing by itself. Switching it on, any stick already held waits to be let
go first.

**Point the head** (HEAD):

| Gamepad | Does | On-screen control |
|---|---|---|
| Left stick | Aim | Aim |
| Right stick left/right | Swing | Swing |
| LT + left stick | Move left/right, up/down | Move |
| LT + right stick up/down | Forward and back | Forward and back |
| RT + left stick | Tilt and turn | Tilt and turn |
| LT and RT together | the sticks do nothing | |
| D-pad left / right | Spin, at full speed (the D-pad is on/off) | Spin |
| D-pad up / down | one speed faster / slower | Speed |
| LB / RB, held | open / close, gradually | Open and close |
| A / Y / X | Point down / Stay upright / Free aim: the head's three-way switch. A lock holds until X, or another lock, is pressed (2026-10-15; aiming used to release it) | Keep the head |
| B | STOP, and again to go on | STOP |
| BACK | Go home | Go home |
| START | switch to One joint | |

**One joint** (JOINT_EDIT): the left stick's up/down moves the joint, D-pad
left/right picks the previous/next joint (wrapping), D-pad up/down changes
speed, LB/RB work the gripper, B is STOP, BACK is Go home, and START goes to
Point the head.

**Fly the hand** (CARTESIAN): nothing, STOP included. The operator is not sure
that mode is staying. The arm starts in it (`default_mode`), so pick Point
the head on screen before the gamepad does anything.

**Going home**: B stops, BACK cancels. **Parking**: only B.

**Unmapped everywhere:** X outside Point the head (it is Free aim there, 2026-10-15), the stick
clicks, and MODE (section 2).

**Unconfirmed:** whether D-pad left really spins the gripper
counter-clockwise as the operator sees it. It follows the keyboard's u/o
(+ on the left key), and the YAML is the place to flip it.

**When the arm changes under a held input**, it waits. After a mode or joint
change, a stick or bumper already held does nothing until it has been let
go, so a held jog never carries on into the next joint.

## 5. Trap: a profile plus localhost-only discovery finds nothing

This shell's environment carries the station's Fast DDS profile
(`FASTRTPS_DEFAULT_PROFILES_FILE`, from `ros.env`'s `ARM_DDS_PROFILE`). The
profile allows only the wired address, 192.168.0.220, with the built-in
transports off. Add `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` to isolate a
test, and nothing finds anything. The wired address was up the whole time.
What it looked like, 2026-10-12:

```
WARNING: topic [/gamepad_probe/joy] does not appear to be published yet
```

```
Node not found
```

```
AssertionError: no list_parameters service
```

A subscriber also counted **0 messages in 10 s** from a reader that was
publishing. That reads exactly like "the node does not publish at rest",
which was the first wrong conclusion. Unset the profile for a localhost-only
test (`env -u FASTRTPS_DEFAULT_PROFILES_FILE`): the same subscriber then
counted 104.

## 6. When the gamepad does nothing (2026-10-12)

The first time the operator flew with it, this is what they saw:

```
the Logitech button switches the controller on and off and the log says so, but the sticks and buttons do not move the arm
```

Nothing was broken. Two things were each enough on their own:

- **The arm was in Fly the hand** (`CARTESIAN`), which the gamepad leaves
  unmapped on purpose. Only the Logitech button works there, which is
  exactly the symptom. **The arm starts in Fly the hand, and so does every
  new arm stack** - the icon's, TURN ARM ON's, and both swaps of FLY ON THE
  SCREEN / USE THE REAL ARM (D-028), because each starts a new
  `cartesian_teleop` at `default_mode`. So after every swap, pick Point the
  head again. **Superseded 2026-10-15 (D-041):** every new stack now starts
  in Point the head, and Fly the hand is retired: the arm refuses it, and
  the panel no longer offers it.
- **The station was on the screen arm** (`ON_SCREEN`): FLY ON THE SCREEN had
  been pressed, and the gamepad was moving the arm on the screen only.

Two read-only commands answered it, on the station host's own ROS settings
(domain 16 and the profile, as any terminal there has them). Neither can move
anything:

```bash
ros2 topic echo --once --qos-durability transient_local --qos-reliability reliable /arm_teleop/mode
ros2 topic echo --once --qos-durability transient_local --qos-reliability reliable /station/arm/power
```

Then, in order: is the controller ON (the log)? Is the mode `HEAD` or
`JOINT_EDIT`? Is the power `ON` or `ON_PARKED`, rather than `ON_SCREEN` or
`OFF`? Is the arm halted (`/arm_teleop/halted`)? An arm still resting after
the icon woke it wants Go home first. `${TMPDIR:-/tmp}/arm_station_arm_power.log`
says what the power node did and when.

**Open:** the operator was offered two fixes (2026-10-12): switching the
controller on in Fly the hand asks for Point the head, or a log line says the
controller does nothing there. Not chosen yet. **Overtaken 2026-10-15
(D-041):** the arm starts in Point the head and can no longer reach Fly the
hand, so neither is needed while D-041 stands.
