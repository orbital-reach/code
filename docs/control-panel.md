# The physical control panel

> **STATUS: MIXED.** **Section 11 (2026-11-18, D-072) is the user's newest
> layout and overtakes sections 1 and 3 where they differ**: built and
> tested on the demo laptop, nothing on the panel. **Section 12 (2026-11-21)
> is EMPIRICAL: the panel as rewired, measured from the demo laptop. Its
> map overtakes section 9's.** **Section 14 (2026-12-01) is EMPIRICAL: the
> panel on a Pi 3 B+, measured again from the OptiPlex; its map overtakes
> section 12's and is in `panel.yaml`. A fault that blanks most inputs
> when the board flexes was not fixed that day.**
> **Section 16 (D-085, built 2026-12-02) is BUILT and tested offscreen:
> switch 1 has the screens and a standing loading screen, switch 2 only
> the GUI, overtaking section 11's switches 1 and 2 where they differ.
> Never run on the panel or the monitors.** **Section 17 (2026-12-02):
> the loading screen comes up over every window, and a click sends it
> behind, overtaking section 14's bottom layer.** **Section 18
> (2026-12-02): a logout left the old `panel_keeper` running beside the
> next login's (EMPIRICAL); the keeper now stops with its desktop session
> (BUILT, tested offscreen, never through a real logout).**
> **Section 19 (2026-12-02): a read no hand could make (every input
> pressed, a stick two opposite ways, a knob at both ends) is dropped
> by `panel_driver` and logged (BUILT, tested offscreen, never run
> against the panel).**
> **Section 20 (2026-12-02): switch 1's loading screen says STANDBY until
> switch 2's station starts, overtaking section 16's words (BUILT, tested
> offscreen, never on the monitors).**
> **Section 21 (2026-12-04) is EMPIRICAL: a teammate's solder repair
> rotated the wires of switches 2, 4 and 6; its three pins overtake
> section 14's for those switches, and are in `panel.yaml`.**
> **Section 22 (2026-12-04) is EMPIRICAL: every light's 595 output, lit
> one at a time and named by the user; its map overtakes the plan of
> 2026-11-18 in `panel.yaml`. The panel has no help light.**
> **Section 24 (2026-12-04): the three 7-segment displays. Which chip
> is which display is EMPIRICAL (a check run on the panel); the station
> drawing them, and the Pi's sender driving them, are BUILT and tested
> against a fake panel, not yet on the panel's Pi.**
> **Section 25 (2026-12-05): the faceplate's printed names, read from
> the user's picture of the panel's top and mapped to the station's. The
> knobs' small words are unconfirmed, and which job BIG MOVE and SMALL
> MOVE should do, light E's rule and the screen's names are left open.**
> **Section 26 (2026-12-08): replacing the panel's computer,
> `scripts/new_panel_pi_setup.py`. FORWARD-LOOKING: tested against a
> pretend Pi only, never run on the panel's.**
> **Section 13 (D-079, built 2026-11-22) is BUILT, tested offscreen, and
> in `main`, so live at the station's next start: switch 6 is SCREEN MODE,
> overtaking section 11's switch 6. Never run with the panel, and never
> tried by a child. With `panel.yaml`'s October wiring, SCREEN MODE
> follows the SCREENS switch (s13, "Not done"). Since 2026-12-02 SCREEN
> MODE is switch 6 OFF, and on flies the arm (s13, "Switch 6 flipped").**
> Section 9 is EMPIRICAL: the panel as a teammate built
> it, a Raspberry Pi 1 on the cable network, every input on it measured
> once on 2026-10-23, and how the station reads it (D-047), run in the GUI
> on the screen arm the same day. Section 10 is FORWARD-LOOKING INTENT: a
> wiring plan for the lights and displays (2026-10-24), nothing of it built
> or measured. Sections 1-8 are the plan of 2026-10-15, made before
> the hardware existed, and are still FORWARD-LOOKING INTENT: every topic
> marked "new" there is a proposal, not a contract. When a part is built,
> its evidence goes in the roadmap and its seams in `station-contracts.md`,
> and this banner says which sections became EMPIRICAL. The design: D-040 in
> `station-decisions.md`. What is next: the roadmap's "Physical control
> panel" section.

Section 6 is written for whoever wires the panel, and can be handed over on
its own.

## 1. What is on it (the user's layout, 2026-10-15)

| Part | Count | What it is for |
|---|---|---|
| Key switch | 1 | Master power: the panel and the station host on and off |
| Toggle switches | 5 | T1 monitors and GUI; T2 camera feed; T3 lights; T4 real arm or screen arm; T5 panel input on or off |
| Joysticks | 3 | Move; Aim; Tilt and turn |
| Buttons | 10 | Forward, Backward, Swing left, Swing right, Open gripper, Close gripper, Help, Go home, Go to rest, Switch joint |
| Encoder knob | 1 | Spins the gripper while it is being turned |
| 3-position switches | 2 | Head: Point down / Free aim / Stay upright (the screen's words since 87c2bc1). Mode: One joint / Point the head / Assisted |
| Slide pots | 3 | Volume; arm speed (still three steps); the third is undecided (perhaps a dimmable light on the gripper) |
| 7-segment displays | 3 | The time; the mission's running time (the last mission's when none is open); the gripper's speed |
| Indicator lights | 5 | L1 station host; L2 cameras; L3 arm; L4 door open; L5 help |

**Overtaken 2026-11-18 (section 11, D-072):** the key is now switch 1, a
toggle on the same wake pin; T1-T5 are switches 2-6; L1-L5 are lights A-E,
and switches 2-6 have lights F-J beside them.

The user is not wiring it. Section 6 is what the station needs from it.
(Overtaken 2026-10-24: the user wires additions now, the two new buttons
(section 9) and the lights and displays (section 10).)

## 2. How it reaches the station

```
panel MCU --USB serial or TCP, the same text lines--> panel_driver (station host; the only thing that opens the port)
   ^                                                    |  /station/panel/state   (arm_interfaces/PanelState, new)
   |  lights + displays                                 +--> GUI: arm-control half -> on-screen controls -> /joy   (as the gamepad, D-027)
   +-------- /station/panel/outputs (new) <-------------+--> panel node: station half -> existing requests; works out lights + displays
```

Why this shape, in short (the full reasoning and what was rejected are in
D-040):

- **The panel is dumb.** It sends raw readings and takes light and display
  commands. Every meaning is a YAML file on the station host. A changed
  layout is then not a reflash by someone else, and everything can be built
  and tested against a fake panel before the real one exists (the magnet's
  `fake_esp32.py` is the precedent, D-037).
- **The arm-control half goes through the on-screen controls, exactly as
  the F310 does** (`docs/gamepad.md`, `control/gamepad.py`). To the GUI the
  panel is a second gamepad layout, `resources/gamepads/panel.yaml`. So the
  screen shows what the student is doing, `/joy` keeps its one publisher,
  and the existing rules come free: let go of everything after 0.5 s of
  silence, and a held input waits to be released after the mode or joint
  changes.
- **The station half is a separate `panel` node, started at boot**, not in
  the GUI. It has to light L1 while the host boots, start the GUI when T1
  goes on, run SHUT DOWN when T1 goes off, and shut the host down when the
  key goes off.

**The one new piece in the gamepad engine is the absolute switch.** Today a
layout knows sticks, holds and presses. The panel's toggles, its
3-position switches and the speed pot's three bands are positions, not
presses. The panel re-asserts each one whenever the station reports
something else. That is "the switch wins", unless the GUI has been set
to give the screen precedence (section 4). The head switch is the
exception: re-sending a lock can loop or move the arm by itself, so it
has its own rules (section 3, its row). It also covers every new arm
stack, which starts in Point the head (D-041) whatever the mode switch
says: the switch puts its own mode back at once.

## 3. Each control, mapped

"Exists" names what the station already has; "New" is the work.

### Inputs

| Control | Does | Exists | New |
|---|---|---|---|
| Key switch | The machine (user, 2026-10-15; T1 is the station). On: the panel lights up and the host boots. Off: the host shuts down cleanly, then the panel goes dark | nothing | Key off while the station is running (T1 left on) runs SHUT DOWN first, so the arm parks before anything loses power (**overtaken 2026-10-20 by D-043**: SHUT DOWN switches the arm off where it is, with no park; what a key-off does with an arm not resting is open). D-025 stands: SHUT DOWN and T1 leave the host on, and only the key turns it off. Only a turn to off counts: a host started by its own power button with the key off is left alone, which is the maintenance route (user, 2026-10-15). Wiring: section 6 |
| T1 monitors + GUI | On: monitors on, and the station starts once the host is up. Off: SHUT DOWN (user, 2026-10-15) | The icon's command (`run_station.sh`); SHUT DOWN's order (`power/shutdown.py`, D-025) | A SHUT DOWN *request* the `panel` node can send: today only the GUI's button starts it. Monitors: a relay on the panel, or DPMS from the host |
| T2 camera feed | Shows or hides the feeds in the GUI. The cameras keep running | The camera tiles | A latched enable the GUI obeys, with a tile that says the feed is switched off |
| T3 lights | An enable (user, 2026-10-15): on, the lights do what the mission or the default white says; off, dark whatever the mission says. A fun control, not a power switch | The `lights` node and `/station/lights/scene` (D-030) | A latched enable. The node keeps the scene, sends dark while off, and re-sends the scene when on |
| T4 real arm | On: the real arm. Off: the screen arm, with the real arm left switched on where it is (not parked since D-045, 2026-10-22: the panel switch has no box to warn in, so what it does with an arm that is not resting is open, as for the key-off) | SWITCH TO SIMULATION / SWITCH TO REAL ARM in the ARM VIEW, `/station/arm/screen_request` (D-028); the station opens on the screen arm (D-039) | Asserted from the switch, **at start-up too**: found on, it connects the real arm, because the switch is a person asking (user, 2026-10-15; narrows D-039). D-028's way back to the real arm has not yet run on the arm |
| T5 panel input | Off: the sticks, the arm buttons, the encoder, and the mode, head and speed switches all do nothing (user, 2026-10-15). Help and the door are not stopped by it: assumed from their working even when the panel is ignored | The gamepad's `on_off` (the Logitech button) | A position instead of a press |
| Move joystick | Point the head: left/right, up/down (`linear_y`, `linear_z`) | Gamepad `sticks` | No trigger layers: each stick has one job |
| Aim joystick | Point the head: `head_turn`, `head_nod` | " | " |
| Tilt and turn joystick | Point the head: `head_yaw`, `head_tilt` | " | " |
| Any joystick's up/down in One joint | Moves the selected joint (`joint_jog`) | Gamepad JOINT_EDIT layout | All three sticks feed the same axis |
| Forward / Backward | Hold `linear_x` at +1 / -1 | Gamepad `hold` | None |
| Swing left / right | Hold `head_swing` at +1 / -1 | " | None |
| Open / Close gripper | Hold `gripper` at +1 / -1 | " | None |
| Encoder | Spins the gripper only while it turns (`head_spin`) | The D-pad spin | Each detent holds the spin for a short time |
| Help | First press: the arm freezes, L5 and the overhead teacher light come on. Second press, by anyone: the arm unfreezes and both lights go off (user, 2026-10-15) | `/joy` halt (button 6); `/station/attention` (D-034) | A help latch the station reports. Attention then has two causes; D-034 says a light that needs more than on and off gets an `arm_interfaces` message, not a second meaning for the Bool |
| Go home | `go_home` (button 10) | Gamepad press | None |
| Go to rest | `park` (button 18), to the tool's rest pose (D-035) | " | None |
| Switch joint | The next joint, wrapping | Gamepad `next_joint` | None |
| Head switch | Point down / Free aim / Stay upright, and **it holds** (user, 2026-10-15) | `/arm_teleop/set_heading_lock` (`ground-facing`, `none`, `ground-parallel`). Since 87c2bc1 a lock holds: under it nod, swing and tilt do nothing, while turn, spin and Move stay live. It drops to `none` only when the pose cannot take it, or when the arm leaves Point the head (Go home, Go to rest, One joint) | **Not re-asserted on every report**, unlike the other switches. A lock asked for outside Point the head, or before the first joint state, is refused, so send it only in Point the head. A refused lock reports its word and then `none` at once, and each try plans for up to about 120 ms inside teleop's `/joy` callback, so re-sending on every `none` loops. Send it when the switch moves, and perhaps when the arm comes back into Point the head (section 8, question 12), rate-limited. Taking a lock can be a big move by itself: from the real arm's HOME, Stay upright moves the tip about 12 cm back and 12 cm up and turns the base 27 deg (by FK, never run on the arm) |
| Mode switch | One joint / Point the head / Assisted | `/arm_teleop/set_mode` | Assisted does not exist: there the arm holds still and the log says so. Fly the hand is retired (D-041). **Overtaken 2026-12-01** (s14, "The mode knob's right"): right is Assisted mode, D-053's, asked for as the CONTROLS list asks |
| Pot 1 | The station's volume | The on-screen Volume slider in CONTROLS (2026-11-11, `sound.md` s11): `ControlPanel.volume.set_level`, the slider's own call, as the flashlight's slider below | None: `/station/sound/volume` exists. **Superseded 2026-11-11:** the plan here was a volume request the sound node applies to the output device (`wpctl set-volume @DEFAULT_AUDIO_SINK@`); D-033's amendment of that day says why a gain inside the station's own sound was chosen instead. **Built 2026-12-01** (s14, "Volume and Flashlight"): `levels: pot_1: volume`. **2026-12-04:** the sound node puts the computer's own volume at full as it starts, so the pot has the whole range (`sound.md` s11) |
| Pot 2 | Speed, in three bands with some hysteresis | Absolute buttons 15-17 (D-022) | Re-asserted after a restart, because every start is Normal. D-022 rejected a continuous slider; three bands that press absolute buttons is what it chose |
| Pot 3 | Undecided | none | Read and published, used by nothing yet. **Since 2026-12-01 the flashlight**, the row below (s14) |
| A slider (which: open) | The flashlight's brightness (the user, 2026-11-02: "there is gonna be a slider on the control panel that controls flashlight brightness") | `ControlPanel.flashlight.set_level`, the on-screen slider's own call (D-056) | Not on `/joy`: the on-screen slider holds its level and publishes `/station/flashlight/level`. Not built. **Built 2026-12-01 on pot 3** (s14, "Volume and Flashlight"): `levels: pot_3: flashlight` |
| Door sensor | L4 on, and the real arm freezes while the door is open (user, 2026-10-15); the screen arm keeps working. Works even when the panel is ignored | none | DOOR SENSOR OFF, a setting behind the PIN, switches its effect off when the sensor breaks (user, 2026-10-15). Wiring was a builder question; since D-061 (2026-11-06) the switch is on the flashlight's ESP32 instead, said on `/station/door/state` (`OPEN` / `CLOSED` / `UNKNOWN`) and shown in the MISSION LOG. The freeze and DOOR SENSOR OFF were built 2026-11-30 (D-061, amended), in teleop, so the panel's switches cannot reach them; anything but CLOSED holds the real arm, UNKNOWN included (the user), and L4 is not built. Call it `door`: "enclosure" already means the virtual walls (`/arm_teleop/enclosure`) |

### Outputs

| Output | Shows | Comes from | New |
|---|---|---|---|
| L1 station host | Blinks while the host boots; solid once it is up | The panel's own firmware: blink until the station's first line, solid while lines arrive | None on the station side beyond sending lines |
| L2 cameras | Blinks while the camera computer is waking or booting, or is up with a feed missing; solid when up and every feed is live | `/station/camera_pi/power` (`UP`, `WAKING`, `BOOTING`...) | Feed liveness on a topic: today only the GUI knows (`cameras/registry.py`) |
| L3 arm | Solid whenever an arm is on and ready to fly, **the screen arm included** (user, 2026-10-15): `ON`, `ON_PARKED`, `ON_SCREEN`. Blinks while starting, connecting, parking or swapping; off at `OFF` | `/station/arm/power` | None |
| L4 door | Door open | `/station/door/state` (D-061): UNKNOWN while the arm is off, since the switch's board runs from the arm's plug | None |
| L5 help | The help latch | The help latch | None |
| Display 1 | The time of day | The host's clock | None |
| Display 2 | Runs from the press of START MISSION; stops at MISSION ACCOMPLISHED or on going back to the mission list (user, 2026-10-15). Until the next START MISSION it shows that last time | Only inside the GUI today (`MissionPanel`'s `step_changed(0)`, `mission_completed`, `mission_closed`) | A mission start and stop on a typed topic: the long-planned `/station/mission_event`, never built. **Built 2026-12-04 as `/station/mission_clock`** (s24) |
| Display 3 | The gripper's speed, in mm/s (user, 2026-10-15) | Nothing publishes it. The TF `base_link` to `tcp` has it | The `panel` node works it out from TF and smooths it. On the real arm `/joint_states` is the commanded pose, not a measurement (`mycobot_bridge.py`), so this is the commanded speed. For scale, full stick on Normal is 0.037 m/s by `cartesian_teleop`'s `linear_scale`: from code, not measured. **Built 2026-12-04 in `panel_driver`** (s24) |

## 4. Who wins: the panel or the screen

The user, 2026-10-15, in three steps: the GUI may need to overrule what the
panel is saying, behind the password; the on-screen controls are **not**
greyed out while the panel is on; and a toggle on the GUI should give the
screen precedence, so that where a panel switch and the screen disagree,
the screen's choice takes effect.

**Decided (user):**
- **The on-screen controls stay live** while the panel is on.
- **Both moved at once: the physical controller wins.** A panel stick (or
  the gamepad's) held while a finger drags the on-screen one is the one the
  arm follows. Today the gamepad and the screen both move the same on-screen
  controls (D-027), so this rule is new for the gamepad too.
- **By default a panel switch wins over the screen.** If the screen changes
  something a switch owns (the mode, the head lock, the speed, real arm or
  screen arm, the lights, the camera feed), the panel puts its own position
  back, as section 2 says.
- **A GUI toggle turns that round**: the screen's choice takes effect over
  a panel switch that disagrees.

**Proposed: one setting with three positions**, in Options behind the PIN
(D-032), since the user asked for anything that overrules the panel to be
password-protected:

| Setting | Panel sticks and buttons | Panel switches | Screen |
|---|---|---|---|
| PANEL FIRST (the default) | fly the arm, and win when both are moved | win: re-asserted over the screen | live |
| SCREEN FIRST (the user's toggle) | fly the arm, and win when both are moved | ignored: the screen's settings hold | live |
| IGNORE THE PANEL (a stuck switch, a broken panel, a teacher taking over) | ignored, **except Help** | ignored | owns everything |

- **Help and the door freeze work in every position** (user, 2026-10-15).
  A broken door sensor is switched off on its own, with DOOR SENSOR OFF
  (section 3), not by ignoring the panel.
- In every position the panel's lights and displays go on showing the real
  state, and the GUI says plainly which position it is in.
- It is one setting, checked in both places that act on the panel: the
  GUI's panel input and the `panel` node.
- **Going back to PANEL FIRST never surprises.** The switches take over
  again only after a confirmation that lists what will change ("the real
  arm will park and the screen arm takes over"), or a T4 left on the screen
  arm would swap the arm the moment the setting changes.
- **It survives a restart**, kept under `~/.config/arm_station/`, never under
  `install/`: a stuck switch is still stuck after a restart.

## 5. What is already known to bite

These are written down elsewhere in the repo and apply here.

- **Two `/joy` publishers interleave** (D-027): the panel must never publish
  `/joy` itself.
- **Opening a serial port can reset the board.** The magnet's ESP32 reset on
  DTR and RTS; leaving pyserial's defaults alone fixed it
  (`electromagnet.md` s5). An Arduino Uno resets on DTR too (expected, not
  measured here).
- **ModemManager probes new serial ports with `AT`** (`electromagnet.md`):
  both ends ignore any line they do not recognise.
- **Sticks are levels and buttons are edges.** `cartesian_teleop` treats
  input older than 0.2 s as released (`JOY_STALE_TIMEOUT`); the gamepad
  input lets everything go after 0.5 s of silence (`STALE_AFTER_S`).
- **The supervisor's "controls unplugged" check cannot see a dead panel**,
  because the on-screen panel always publishes `/joy`. The panel needs its
  own liveness, as the gamepad has. `CONTROLS_DISCONNECTED` in
  `student_logs.yaml` already tells students to check the control panel's
  cable.
- **Every new arm stack starts in Point the head, at Normal speed** (D-041;
  before 2026-10-15 it was Fly the hand, `gamepad.md` s6). The mode switch
  and the speed pot re-assert after it.
- **A head lock re-sent on every `none` loops.** A lock that cannot be
  taken reports its word and then `none`, and each try plans for up to
  about 120 ms inside teleop's `/joy` callback (the head-lock session,
  2026-10-15, 87c2bc1). Re-send on a change, rate-limited, in Point the
  head only.
- **Measuring the panel takes care.** The F310's mapping took five runs
  (`gamepad.md` s3): ask for one direction at a time, with a release
  between, and end the turn while the person presses.
- **Tests on the live graph drive the arm.** Rehearse on a private domain:
  `env -u FASTRTPS_DEFAULT_PROFILES_FILE ROS_DOMAIN_ID=87 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`.
  Never test with `run_station.sh`: it switches the arm's plug on.

## 6. For whoever wires the panel (a draft to agree on)

The station needs the panel to do very little: report what every control is
doing, and show what it is told. All the meaning is worked out on the
station's computer, so the panel's code should not need to change when the
layout does.

**The connection.** Either works, and the messages are the same:

- **USB serial** to the station computer (an x86 desktop running Ubuntu).
  Please: a board that does not reset when the port is opened, or tell us it
  does; and a stable name under `/dev/serial/by-id/`.
- **TCP over the wired network**, if the panel is a Pi or has Ethernet. The
  panel listens on a fixed port (to agree on) and accepts one client. Its
  address gets a reservation on the network's router. The panel does not
  need ROS.

**Panel to station: one STATE line at least 20 times a second (50 is
better)**, sent from power-up whether or not anything is listening:

```
STATE seq=1234 key=1 tog=11010 sw1=M sw2=R js=512,498,503,511,520,509 btn=0000000000 enc=-12 pot=812,350,0 door=0
```

| Field | Meaning |
|---|---|
| `seq` | A counter, 0-65535, wrapping. Lets the station see lost lines |
| `key` | Key switch, 1 = on |
| `tog` | T1 to T5 in order, 1 = on |
| `sw1`, `sw2` | Head switch, mode switch: `L`, `M` or `R` |
| `js` | Move x, y; Aim x, y; Tilt and turn x, y. Raw ADC counts; the station calibrates. Digital sticks send `-1`, `0` or `1` |
| `btn` | One character per button, 1 = held: Forward, Backward, Swing left, Swing right, Open, Close, Help, Home, Rest, Switch joint |
| `enc` | The encoder's running count since power-up, signed. A count, not a change, so a lost line loses nothing |
| `pot` | The three slide pots, raw ADC counts |
| `door` | 1 = open, if the door sensor is wired to the panel. It is not: D-061 puts it on the flashlight's ESP32 |

At 115200 baud a line this long fits 50 a second with room to spare.

**Station to panel: a SHOW line at least twice a second, and on every
change:**

```
SHOW pc=1 cam=B arm=1 door=0 help=0 teacher=0 d1=12:34 d2=05:12 d3=37
```

| Field | Meaning |
|---|---|
| `pc`, `cam`, `arm`, `door`, `help` | L1 to L5: `0` off, `1` on, `B` blink. **The panel does the blinking**, at a steady rate, so it does not stutter when the computer is busy |
| `teacher` | The overhead light, if it is wired to the panel (`0` / `1`) |
| `d1`, `d2`, `d3` | Text for the three displays: digits, space, `-` and `:`. Right-aligned |

**If the station goes quiet** (no SHOW line for 1 s, which includes while
the computer boots): blink L1 and show dashes. The first SHOW line after
that turns L1 on. **With the key off, quiet means the computer has shut
down:** then the panel switches everything off, and waits for the key.
While it shuts down, the station sends `pc=B`. **If the panel goes quiet**, the station lets go of every
control after 0.5 s.

Both sides ignore any line they do not recognise.

**If it is easier**, a board that appears to the computer as a USB game
controller (an Arduino Leonardo or Pro Micro can) works for the inputs too.
The lights and displays would still need the SHOW lines, on a serial port
from the same board.

**Questions for you:**

1. **The key is a signal the panel reads, not a switch in the power
   line** (the user, 2026-10-15). Turning it off starts a shutdown that can take a couple
   of minutes: the arm parks and powers off, then the cameras, the lights
   and the computer. (Since D-043, 2026-10-20, SHUT DOWN no longer parks
   the arm: a key-off with the arm not resting would drop it. Open.) A power cut at the key would pull power from a
   running computer and leave the arm unparked with nothing to park it
   (and drop it, if the cut reaches the arm's own plug). So the panel needs
   standby power (to see the key turn on again), reports `key=0`, and
   goes dark once the station goes quiet. Only a turn to off counts: a
   key already off when the computer starts means nothing. Can your
   design give the panel standby power? **Proposed 2026-10-24
   (section 10): the panel's Pi halts while the key is off and the key,
   on GPIO 3, wakes it; a master switch cuts the 12 V once it is dark.**
2. How does the panel turn the station computer on: its power-button
   header, or the computer set to start when its power comes back?
   **Proposed 2026-10-24 (section 10): Wake-on-LAN from the panel's Pi;
   a relay on the power button if that fails.**
3. Who switches the monitors' power: a relay on the panel, or the computer?
4. Are the joysticks analog or digital (microswitch, 8-way)? Digital means
   full speed or nothing. **Answered 2026-10-23 (section 9): digital, four
   switches per stick.**
5. Is the door sensor wired to the panel? Is the overhead teacher light?
   **The door answered 2026-11-06 (D-061): no, to the flashlight's ESP32.**
6. How many digits does each display have, and is there a colon?
   **Answered 2026-10-24 (the user): four each, driven by MAX7219s, and
   no colon (section 10).**
7. How many steps per turn does the encoder have?
8. USB or Ethernet, and which board? **Answered 2026-10-23 (section 9):
   Ethernet, a Raspberry Pi 1 Model B+.**

## 7. Build order

The roadmap's "Physical control panel" section has the checklist. In short:

1. A panel without a panel: `arm_interfaces` messages, `panel_driver`
   with a fake panel on a pty, a desk window of switches, sliders and
   sticks to try it with, `panel.yaml` and the engine's absolute switches,
   and the who-wins setting (section 4).
2. The station features the panel needs, each useful on its own: the help
   latch, the lights enable, the feed enable, a SHUT DOWN request, the
   mission's clock, the gripper's speed, the output volume, the door
   freeze and DOOR SENSOR OFF, and camera feed liveness on a topic.
3. Boot and power: the `panel` node as a user service; T1 starting the
   station; the key switch, agreed with the builder; the monitors.
4. The real panel: every control measured as `gamepad.md` s2-3 did,
   latency, and what happens when it is unplugged.

Assisted mode is its own project later; `/joy` buttons 3-5 are already
reserved for it.

## 8. Open questions

For the user or the teachers. None blocks step 1.

1. ~~**T4 found on at start-up.**~~ **Decided 2026-10-15 (user):** a T4
   found on at start-up connects the real arm. The switch is a person
   asking for the real arm, which is what D-039 waits for.
2. ~~**Help, second press.**~~ **Decided 2026-10-15 (user):** it unfreezes
   the arm and puts both lights out, and anyone can press it.
3. ~~**L3 on the screen arm.**~~ **Decided 2026-10-15 (user):** solid
   whenever an arm is on and ready to fly, the screen arm included.
4. ~~**The mission clock.**~~ **Decided 2026-10-15 (user):** from the press
   of START MISSION to MISSION ACCOMPLISHED or back to the mission list.
5. ~~**The speed display's unit.**~~ **Decided 2026-10-15 (user):** mm/s.
6. ~~**The key switch and D-025.**~~ **Decided 2026-10-15 (user):** T1 is
   the station, the key is the machine: key off shuts the computer down
   and powers the panel off, and SHUT DOWN keeps leaving the host on
   (D-025). Key off with the station running runs SHUT DOWN first. Only
   a turn of the key to off counts: a computer started by its own power
   button while the key is off is left alone, which is the maintenance
   route. A setting behind the PIN that stops the key powering off was
   offered and not taken up; it is the next step if that route proves
   too little.
7. ~~**On-screen controls a switch owns, disabled?**~~ **Decided 2026-10-15
   (user):** no, they stay live; a physical controller wins when both are
   moved, and a GUI toggle can give the screen precedence (section 4).
   Still to confirm: the three-position setting proposed there, and that
   it sits behind the PIN.
8. ~~**T5 off.**~~ **Decided 2026-10-15 (user):** the mode, head and speed
   switches do nothing either. Assumed, to confirm: Help and the door
   still work with T5 off, as they do when the panel is ignored.
9. **Pot 3**: what is it for?
10. ~~**How fine is the override?**~~ **Decided 2026-10-15 (user):** the
    door sensor has its own off switch for when it breaks (DOOR SENSOR OFF,
    behind the PIN); SCREEN FIRST gives up the switches alone.
11. ~~**While the panel is ignored.**~~ **Decided 2026-10-15 (user):** Help
    and the door freeze still work.
12. **Re-taking the head lock by itself.** After Go home, Go to rest or One
    joint, the arm comes back into Point the head with no lock, while the
    switch still says Point down. Either the panel sends the lock again
    then, and the arm takes it with nobody touching a control (a move that
    can be large, section 3), or nothing happens until the switch is
    moved, and the switch and the arm disagree until then (the screen
    lights Free aim). Raised by the head-lock session, 2026-10-15.
13. **What the button and switch lights show.** Each has an output of its
    own (section 10), so it is the station's choice and changes without
    rewiring: a switch's light on with the switch, or blinking while the
    station acts on it; a button lit only in the modes where it does
    something; or simply all on. Raised 2026-10-24.

## 9. The panel as built (EMPIRICAL, 2026-10-23)

A teammate built it, outside this repo. Nothing in their setup is
documented anywhere else, and none of it is ours to change: what follows was
read off the Pi without changing anything, and measured with the user
working the controls.

### The board

- **A Raspberry Pi 1 Model B+** (`/proc/device-tree/model`: "Raspberry Pi
  Model B Plus Rev 1.2", armv6l, 512 MB). Raspberry Pi OS 11 (Bullseye)
  with the desktop, Python 3.9.2. It cannot run ROS 2, which D-040 never
  wanted it to.
- **On the trailer's cable network**, the TP-Link Archer: `192.168.0.73` by
  DHCP, with no reservation yet, so the address can change. SSH is on,
  VNC off. User `pi`, hostname `raspberrypi`, **the factory password**,
  which must change before it goes on any network with other people on it.
  It logs into its desktop by itself.
- **Its clock is wrong** (it read 28 January): a Pi 1 has no clock battery
  and the Archer has no internet. Its file times mean nothing.
- **Nothing starts at boot.** The teammate's scripts are in `~pi/` and run
  by hand: `input_test_1023.py` ("October 23 configuration") is the newest
  and reads every input; `button_led_test.py` and `led_test.py` light LEDs.
- **A monitor plugged in shows a black screen for a while after the
  "Welcome to Raspberry Pi Desktop" splash.** The desktop is slow to start
  on a Pi 1. It came up by itself (the user, 2026-10-23).

### How it reads the controls

From the teammate's wiring diagram (*Capstone Control Board*, a PDF the
user had; on the OptiPlex it is
`~/Downloads/Capstone Control Board.pdf_6177.pdf`, outside the repo) and
their scripts:

- **Five 74HC165 shift registers, chained,** read on three GPIO pins:
  GPIO 23 load, GPIO 25 clock, GPIO 24 data. The chain is IR1 -> IR2 -> IR3
  -> IR4 -> IR5 -> Pi, so IR5's H comes out first. 40 inputs.
- **Every input is a 10 kOhm pull-up with the switch to ground:** LOW is
  pressed or switched on.
- **An ADS1115 on I2C at 0x48** reads the three sliders (A0, A1, A2).
- **A 74HC595 for lights** on GPIO 17 data, 27 clock, 22 latch. The
  teammate's early tests lit LEDs through it; nothing reads it now.
- **How fast it reads, measured 2026-10-23 on the Pi:** the teammate's way
  (gpiozero, with sleeps between clock edges) manages 17-23 reads of all
  40 inputs a second, with gaps up to 145 ms. RPi.GPIO with no sleeps:
  1261 a second on its own, 511 with the sliders read in between, and the
  same 40 bits both ways. The chips need no sleeps at all: on a Pi 1 a
  Python call already takes microseconds. Even the fast way's longest gap
  in 10 s was 47 ms.

### Which control lands where

**Overtaken 2026-11-21: the panel was rewired, and section 12 has its
map.** What follows is the panel of October.

Measured 2026-10-23 with `scripts/panel_input_check.py`, the user working
each control in turn. "Chip pin" is the 74HC165's own letter, so it is
physics; "Diagram IN" is the teammate's diagram's numbering; the last column
is the number and name the teammate's `input_test_1023.py` prints, **bold**
where its name is wrong. Places are from the layout sketch on the diagram's
third page.

| Control | Chip pin | Diagram IN | Teammate's # and name |
|---|---|---|---|
| Switch 1, top of the left column | IR4.H | 8 | 4 Red switch 1 |
| Switch 2 | IR4.D | 4 | 3 Red switch 2 |
| Switch 3 | IR4.C | 3 | 2 Red switch 3 |
| Switch 4 | IR4.B | 2 | 1 Red switch 4 |
| Switch 5, bottom | IR4.A | 1 | 0 Red switch 5 |
| Left 3-way knob (S1), turned right | IR3.G | 23 | 21 Selector 1 |
| Left 3-way knob, turned left | IR3.F | 22 | 22 Selector 2 |
| Right 3-way knob (S2), turned right | IR3.E | 21 | 23 Selector 3 |
| Right 3-way knob, turned left | IR2.A | 25 | 24 Selector 4 |
| Square button 1 | IR2.B | 26 | 25 LED button 1 |
| Square button 2 | IR2.C | 27 | 26 LED button 2 |
| Square button 3 | IR2.D | 28 | 27 LED button 3 |
| Big round button (4) | IR2.H | 32 | 28 Big red button |
| A1, top left of the knob | IR3.C | 19 | 18 **Aux 2** |
| A2, top right | IR3.B | 18 | 17 **Aux 1** |
| A3, bottom left | IR3.H | 24 | 20 **Aux 4** |
| A4, bottom right | IR3.D | 20 | 19 **Aux 3** |
| Forward, a new button (2026-10-24) | IR1.E | 37 | 39, "Unused" in its script |
| Backward, a new button (2026-10-24) | IR1.F | 38 | 38, "Unused" in its script |
| The knob (E), turned | IR2.G, IR2.F | 31, 30 | 29 Encoder CLK, 30 Encoder DT |
| The knob, pushed | none: it has no push | 29 | 31 Encoder SW, never changes |
| J1 up, right, down, left | IR4.E, IR4.G, IR5.A, IR4.F | 5, 7, 9, 6 | **7 J1 D, 5 J1 L, 8 J1 U, 6 J1 R** |
| J2 up, right, down, left | IR5.D, IR5.B, IR5.H, IR5.C | 12, 10, 16, 11 | **11 J2 D, 9 J2 L, 12 J2 U, 10 J2 R** |
| J3 up, right, down, left | IR5.E, IR5.F, IR3.A, IR5.G | 13, 14, 17, 15 | **15 J3 D**, 14 J3 R, **16 J3 U**, 13 J3 L |
| Slider P1 | ADC A2 | - | **Potentiometer 3** |
| Slider P2 | ADC A1 | - | Potentiometer 2 |
| Slider P3 | ADC A0 | - | **Potentiometer 1** |
| Nothing (spare) | IR1.A-D, G, H | 33-36, 39, 40 | Unused 32-37 |

What that says:
- **Every control has its own input**, and nothing is dead or doubled.
- **The teammate's table is right about which control each input belongs
  to**, apart from three naming errors: A1-A4 are swapped in pairs, J1
  and J2 name every direction by its opposite, J3 only up and down, and
  the sliders are numbered the other way round. J3's left and right not
  being reversed like J1's and J2's means J3 is wired differently from
  them.
- **The diagram's joystick arrows on IR5 are out of date:** they put one
  stick on IN9-12, where IN9 is J1 and IN10-12 are J2.
- **The 3-way knobs read one input at each end and neither in the
  middle.** Two inputs per knob, three positions.
- **The spare chip's inputs read LOW**, that is pressed, with nothing
  wired to them. Anything that reads them has to expect that. The two new
  buttons read high at rest, so they came with pull-ups.
- **Three numberings, and the user counts in the teammate's.** On
  2026-10-24 the user wired the new buttons to "inputs 39 and 40". That is
  the teammate's script's number plus one, and those are chip pins F and
  E. The diagram's printed labels for pins E-H run the other way, which is
  why its column here says 37 and 38. The checker prints all three; the
  chip pin is the one that is physics.
- **Diagonals on the sticks were not tried.**

Taken on trust, not measured: A1-A4 and P1-P3 are named by the order the
user worked them in, which followed the sketch's labels; and which end of
each knob is "right" is the user's memory of where they pointed at the
start. If the panel's own labels differ from the sketch, check those rows
again.

### Not working yet, or not wired (the user, 2026-10-23)

- **Not wired:** the five indicator lights, the three 7-segment displays,
  and the key switch. The plan for the lights and displays: section 10.
- **The knob (encoder) has no push switch, and its count is not settled.**
  At the teammate's read rate it could not be read: while it was turned,
  26 of the 56 changes seen had both its signals flip between two reads,
  and then which way it turned is lost. Counted on the Pi by
  `panel_sender.py` at 267-288 reads a second (below), it did better:
  in the user's first session it counted 124 steps net one way, and
  missed 7 steps in all, 5 of them in the first turn. Which way is
  clockwise, and how many steps make a click, are still guesses. If it
  misses steps a student notices, wiring its two signals to two spare
  GPIO pins is the usual answer.
- **The sliders work, but their bottom end reads 0.38-0.46 V, not 0.** The
  top reads 3.27-3.30 V. At the bottom all three read the same and rose
  together as more inputs were closed: 0.33 V with one switch on, 0.40 V
  with five, 0.46 V while the sticks were pushed. A ground shared with the
  switches' current would do that (ESTIMATED, not traced). The teammate's
  six levels end level 1 at 0.55 V, so that is about 0.1 V of margin.
- **Ten buttons since 2026-10-24**, the plan's ten (section 1): Forward
  and Backward were added on the spare chip.

### Rewiring moves inputs: check again after any change

**Expect a rewired panel to have controls on different inputs**, usually
by accident (the user, 2026-10-23). Nothing on the station can tell: a
control on the wrong input still works, it just does something else. So
after any rewiring, before trusting the station's own map of the panel
(`resources/gamepads/panel.yaml`, its `wiring:` section), run the checker
again and compare with the table above. Where they differ, correct the
table, `wiring:`, and the `MEASURED_*` tables in `test_panel.py`, which
hold the two together, then rebuild `arm_station`. Stop `panel_sender.py`
first: the two share the chips' pins.

```bash
ssh pi@192.168.0.73 'python3 -u - 600' < scripts/panel_input_check.py | tee /tmp/panel_check.log
```

It writes nothing on the Pi and stops when the SSH session ends. Its
docstring says how the 2026-10-23 test was run: one control at a time,
about 2 s between steps, and the pauses tell the bursts apart. It shares
GPIO 23-25 with the teammate's scripts, so run one at a time.

### How the station reads it (built 2026-10-23, D-047)

```
panel's Pi: panel_sender.py --TCP 9200, RAW lines, 50/s--> panel_driver --/station/panel/joy--> GUI: panel.yaml layout -> on-screen controls -> /joy
                      ^------------- "ENCODER a=25 b=26" on connecting -------+
```

- **On the Pi, `scripts/panel_sender.py`**, piped over SSH, nothing
  installed there. It reads the chips 267-288 times a second (its status
  line, with and without a client), debounces
  each input 20 ms, counts the knob, and sends one line every 20 ms to
  one client (a new one replaces the old):

  ```
  RAW seq=1234 bits=1111111101110000101011111001111100000000 adc=1956,1558,1620 enc=-12 encmiss=0
  ```

  `bits` in chain order, IR5's H first; `adc` A0-A2 in mV; `enc` and
  `encmiss` only once the station has said where the knob is.
- **On the station, `panel_driver`** (`ros2 run arm_station panel_driver`;
  `run_station.sh` starts it where `~/.config/arm_station/panel.toml`
  exists, which on the OptiPlex says `host = "192.168.0.73"`, `port =
  9200`). It maps each line through `panel.yaml`'s `wiring:` and publishes
  `/station/panel/joy`. Its log is `/tmp/arm_station_panel.log`, and says
  when the link drops, how many lines arrived and were lost, and the knob's
  count after each turn.
- **In the GUI it is a second gamepad layout**, `panel.yaml`, on while
  switch 5 is on. The MISSION LOG says CONTROL PANEL ON, OFF and
  DISCONNECTED.

**Away from the trailer** (a laptop and the panel on one cable, for a demo
with the children): `docs/demo-laptop.md`.

**To start it today**, the Pi must be running the sender; **nothing starts
it at boot yet**:

```bash
ssh pi@192.168.0.73 'python3 -u - --port 9200' < scripts/panel_sender.py
```

It stops when that SSH session ends.

**What each control does**, from the plan's sections 1 and 3 and the
user's placing of 2026-10-24:

| Control | Point the head | One joint |
|---|---|---|
| Switch 5 | The panel on or off | same |
| Switches 1-4 | Nothing yet: the station half (section 2) is not built | same |
| J1, far left | Tilt and turn | Up and down move the selected joint |
| J2, middle | Aim | same |
| J3, far right | Move | same |
| Forward / Backward | Forward / backward, while held | nothing |
| Square 1 | nothing | Switch joint: the next one, wrapping |
| Square 2 | Go to rest: what GO TO REST POSE presses (D-035), nothing without a rest pose for the tool | same |
| Square 3 | Go home (again while going home cancels it) | Go home |
| Big round button | STOP, and again to go on | same |
| A1, top left of the knob | Swing right, while held | Next joint |
| A2, top right | Close the gripper, while held | same |
| A3, bottom left | Swing left, while held | Previous joint |
| A4, bottom right | Open the gripper, while held | same |
| The knob | Spins the gripper, for 0.15 s a click | nothing |
| Left 3-way knob | When turned: left Point down, middle Free aim, right Stay upright | nothing |
| Right 3-way knob | Left: One joint. Right (Assisted) does nothing (**since 2026-12-01 Assisted**, s14) | Middle: back to Point the head |
| Slider P2 | Speed, slow / normal / fast | same |
| Sliders P1, P3 | Nothing yet (the plan: P1 volume, P3 undecided) | same |

**Changed 2026-10-24 (the user):** Forward and Backward moved to two new
buttons, and squares 1 and 2 became Switch joint and Go to rest. The
checker found the new buttons on IR1.E and IR1.F, and every other control
where it was. Squares 1 and 2 and the big button seemed silent at first,
but they had not been pressed: which square is which (they count from the
bottom) was the question, not the wiring. Later the same day the user
swapped A1's and A4's jobs, in both modes, and J1's and J3's: Move went
to the far right stick. In `panel.yaml` the sticks are now named `j1`-`j3`
for where they are, like the buttons, so a swap is a change to the modes
alone.

**Not built yet:** anything starting the sender at boot; switches putting
their positions back when the panel comes on or the arm restarts (mode,
head and speed act only when moved; section 2's "the switch wins"); Help
as a latch with the teacher light, and Help working with switch 5 off (the
big button is plain STOP); switches 1-4, the lights and the displays (the
`panel` node); a way to keep the game controller and the panel from both
being on (D-040 assumes one at a time).

**Measured, 2026-10-23:** in the user's first session in the GUI, on the
screen arm, the station's `panel_driver` received 38,397 lines in 12.8
minutes, 50.0 a second, with none lost and none it could not read. The
user: "at first glance, it seems to be working so far". Latency from a
press to the arm has not been measured.

### The panel's speakers (D-060, 2026-11-05: built, never run on the Pi)

The station's music and voice can also play on USB speakers plugged into
this Pi: `panel_speaker` on the station host sends a copy of what its own
output plays, raw over TCP 9201, to `scripts/panel_player.py`, piped in
over SSH like `panel_sender.py` (it uses no pins, so the two can run side
by side) and writing no file. It plays through `aplay`. Switched on by a `[speaker]`
table in `panel.toml`; `sound.md` s8 has how, and what is measured. Two
things to know about this Pi first:

- **Power.** The user's speakers draw about 1 A. The Pi 1 B+'s USB ports
  share 600 mA by default (the Raspberry Pi documentation, not measured
  here): use a powered USB hub, or speakers with their own plug.
- **Its one core** also reads the panel. Whether playing sound slows
  `panel_sender.py`'s scans is to be measured: its STATUS line, with
  `panel_player.py` running and not.

### Lessons (2026-10-23 and 24)

What went wrong, or nearly did, bringing the panel up. Each was found on
the day; none reached the arm.

- **A silent button in a press test is first a question of which button.**
  On 2026-10-24 squares 1 and 2, then the big button, logged nothing, and
  a loose ground looked likely. They had not been pressed: the user asked
  which squares were 1 and 2 (they count from the bottom), and the big
  button logged at once when asked for as "the large round one at the top
  right". Before a press test, name every control by
  where it is ("the bottom of the three squares"), and when one is silent,
  ask whether it was pressed before suspecting the wiring.
- **A person's input number is in their numbering: translate it, do not
  correct it.** The user said the new buttons were on "inputs 39 and 40".
  The checker's diagram column said 37 and 38, and the user was told it
  was not 39 and 40. It was, in the teammate's numbering, which is what
  the user wires by. Three numberings exist (the "Three numberings" note
  above); only the chip pin is physics, and the checker prints all three.
- **The resting state is worth reading before anything is pressed.** The
  sliders' bottom reading rising with every switch closed pointed at a
  shared ground; the spare chip reading LOW pointed at missing pull-ups;
  and on 2026-10-24 two spare inputs reading high said where the new
  buttons were, with pull-ups, before either was pressed.
- **The slow read rate was the software, not the chips.** Measuring both
  ways on the Pi (21 reads a second with gpiozero and sleeps, 1261 with
  RPi.GPIO and none, the same bits) settled it in one run, and made the
  knob readable without rewiring it.
- **The press test worked first time,** and is the checker's docstring:
  one recorder, controls in named groups, about 2 s between steps and 5 s
  between groups, and the log split at the pauses afterwards. A turn per
  group ("done") kept a skipped step from shifting everything after it.
- **A layout change needs a rebuild AND a station restart.** The GUI reads
  `panel.yaml` once, at start. Twice on 2026-10-24 the station was already
  running when a swap was installed, and showed the old layout until
  restarted.
- **Building a package installs every commit not yet built, not only
  yours.** On 2026-10-23 the panel's build of `arm_station` also put D-046
  and the camera flip into the install for the first time. Compare
  `log/build_*` with `git log` before building, and say what else goes in.
- **A new node repeated a written-down trap.** `panel_driver` was written
  with rclpy's default signal handlers, and every station close ended its
  log in `publisher's context is invalid` and exit 1, the
  `mycobot_bridge` failure of `c667965`. Grepping the error found the
  write-up at once, and the fix is the same (`9115497`). A node that runs a
  loop of its own needs `SignalHandlerOptions.NO` from the start.
- **The `ros2` CLI saw nothing on a private domain** (`does not appear to
  be published yet`, `Could not determine the type`) while the driver was
  publishing. An rclpy listener that waits for discovery counted every
  message, which is the workaround `station-gui-testing.md` s4 already
  gives. It was not searched for first.
- **A listener with default QoS hears nothing from `/station/panel/joy`.**
  `panel_driver` publishes it best-effort (`qos_profile_sensor_data`), and
  a plain `create_subscription(Joy, ..., 10)` asks for reliable, so rclpy
  drops every message and says so once (2026-10-24, on the demo laptop):

  ```
  [WARN] [1792823602.453865683] [joywatch_tmp]: New publisher discovered on topic '/station/panel/joy', offering incompatible QoS. No messages will be received from it. Last incompatible policy: RELIABILITY
  ```

  Subscribe with `qos_profile_sensor_data`. `ros2 topic echo` matched it
  by itself there, on a domain where the station was already running.

## 10. Lights and displays: the wiring plan (FORWARD-LOOKING, 2026-10-24)

Nothing here is built or measured. It is a plan for the user, who is wiring
the panel's lights, made from the teammate's diagram (section 9) and the
parts on hand: more 74HC595N and 74HC165N, ULN2803s, 10 kOhm resistors.
What to buy is under "Parts", at the end. The decision, with what was
rejected: D-049. The printed board the user is drawing in KiCad, and what
they told that session: `control-panel-pcb.md`. Figures marked
(datasheet) are the makers' published limits; ESTIMATED ones are
arithmetic, to measure once built.

### What needs lighting (the user, 2026-10-24)

| Light | How many |
|---|---|
| Status lights across the top: L1 station host, L2 cameras, L3 arm, L4 door, L5 help (section 3, Outputs) | 5 |
| One beside each of switches 1-5 | 5 |
| A1-A4, the buttons round the knob | 4 |
| Squares 1-3 | 3 |
| The two 3-way knobs | 2 |
| Panel lighting | 1 or more, not yet known |
| The big round button, Forward, Backward: not yet said whether they are lit | 0-3 |
| **In all** | 19 known, up to 23 |

And three 4-digit 7-segment displays.

**Every light gets an output of its own**, the ones beside the switches
too, rather than being wired across its switch. What a light means is then
the station's choice, and can change without rewiring: a switch's light can
blink while the station acts on it, and a button can be lit only in the
modes where it does something (section 9's table). Which is section 8,
question 13.

### The shape

```
            3.3 V logic, like the rest of the board                       the lights' own supplies
Pi GPIO 17 data   --> OR1 --QH'--> OR2 --QH'--> OR3 --QH'--> (OR4 later)
Pi GPIO 27 clock  --> pin 11 of every OR
Pi GPIO 22 latch  --> pin 12 of every OR
Pi GPIO 18 enable --> pin 13 of every OR, 10 kOhm up to 3.3 V
                      each OR's 8 outputs --> its own ULN2803 --> the lights' minus sides
                                                                  the lights' plus sides <-- +12 V

Pi GPIO 10, 11, 8 --> 74AHCT125 at 5 V --> MAX7219 #1 --DOUT--> #2 --DOUT--> #3, one per display
```

- **The output chain mirrors the input chain.** One more 595 and ULN2803
  is eight more lights: the three shared lines, one wire on from the last
  chip's QH' (pin 9), and the supplies. Nothing on the Pi changes but a
  count in the code. Three pairs give 24 outputs for the 19-23 above.
- **The 595 gives the orders; the ULN2803 carries the current.** A
  74HC595's outputs are meant for a few mA (absolute maximum 35 mA a pin
  and 70 mA for the whole chip, datasheet), so eight LEDs straight off one
  are past what the chip may carry. A ULN2803 channel sinks up to 500 mA at
  up to 50 V (datasheet; far less with all eight on, as the chip heats).
  It only connects an LED's minus side to ground, so **one chip can switch
  5 V and 12 V lights side by side**: each light's plus side goes to the
  supply it is rated for.
- **The logic stays at 3.3 V, like the rest of the board**, so nothing
  wired to the Pi ever sees 5 V or 12 V. A ULN2803 input turns on from
  3.3 V: it needs at most 2.4 V for a channel carrying 200 mA (datasheet),
  and a light is 10-20 mA.
- **A 1 lights the light:** 595 output high, ULN2803 channel on.
- **The enable moves off ground, onto GPIO 18.** OR1's pin 13 is tied to
  ground today, so its outputs are live from power-up, in whatever state
  the chip happens to start in (a 595's power-up state is not defined).
  With the 10 kOhm pull-up, every light stays dark from power-on until the
  panel's program has shifted in a known pattern and pulls GPIO 18 low, and
  goes dark again when the program stops. That matters more if a relay
  ever goes on an output (the key switch, below): a random start could
  close it. GPIO 18 is also the Pi's hardware PWM pin, so all the lights
  can later be dimmed together; it shares that hardware with the Pi's
  headphone sound, which this Pi does not use. **The teammate's
  `led_test.py` and `button_led_test.py` were written with the enable on
  ground** (not re-read: the Pi was not on the network on 2026-10-24), so
  they will light nothing once it moves unless they drive GPIO 18 low.

### A 74HC595 and its ULN2803, pin by pin

Each output board is one of each. Pin 1 is beside the notch or dot.

```
          74HC595                               ULN2803
        +----U----+                           +----U----+
    QB  |1      16| VCC                   in1 |1      18| out1
    QC  |2      15| QA                    in2 |2      17| out2
    QD  |3      14| SER (data in)         in3 |3      16| out3
    QE  |4      13| OE (enable)           in4 |4      15| out4
    QF  |5      12| RCLK (latch)          in5 |5      14| out5
    QG  |6      11| SRCLK (clock)         in6 |6      13| out6
    QH  |7      10| SRCLR                 in7 |7      12| out7
   GND  |8       9| QH' (data out)        in8 |8      11| out8
        +---------+                       GND |9      10| COM
                                              +---------+
```

| 74HC595 pin | Goes to |
|---|---|
| 16 VCC | 3.3 V bus, with a 100 nF capacitor to GND beside the chip |
| 8 GND | GND bus |
| 14 SER | OR1: Pi GPIO 17, as now. OR2 and on: pin 9 of the 595 before |
| 9 QH' | Pin 14 of the next 595. On the last: nothing |
| 11 SRCLK | The out clock bus, GPIO 27, as now |
| 12 RCLK | The latch, GPIO 22, as now |
| 13 OE | The enable line, GPIO 18. **New: it was GND.** One 10 kOhm from this line to 3.3 V serves the whole chain |
| 10 SRCLR | 3.3 V bus, as now |
| 15, 1, 2, 3, 4, 5, 6, 7 (QA-QH, the diagram's outputs 1-8) | ULN2803 pins 1-8, in that order |

| ULN2803 pin | Goes to |
|---|---|
| 1-8, the inputs | The 595's QA-QH: 595 pin 15 to ULN2803 pin 1, then 595 pins 1-7 to ULN2803 pins 2-8 |
| 18 down to 11, the outputs | The lights' minus sides: input 1 switches pin 18, input 8 pin 11 |
| 9 GND | Ground, **by its own wire to the supply's ground point**, not along the logic's GND bus ("Power and grounds", below) |
| 10 COM | **Nothing**, for lights. It is the common side of the chip's built-in diodes for coils. If a relay goes on a channel, COM goes to the relay's supply, which must then be the highest voltage of anything on that chip: a 12 V light on a chip whose COM is at 5 V lights by itself, through the diode |

### One light

```
+5 V or +12 V ---[ R ]---(+ light -)--- ULN2803 output pin
```

| The light | Its plus side to | Resistor |
|---|---|---|
| Sold as 12 V (a lit button or switch sold as 12 V usually has its resistor inside) | +12 V | None |
| Sold as 5 V | +5 V | None |
| A bare LED (unmarked, or rated 2 V or 3 V) | +5 V | Red, yellow, older green: 220 Ohm. White, blue, bright green: 120 Ohm |

Those resistors give about 10 mA, plenty for an indicator: ESTIMATED, from
typical forward voltages of 2 V and 3 V and about 0.8 V across the
ULN2803. Measure one of each colour. On +12 V a bare LED needs about
1 kOhm, and the resistor turns the difference into heat, so 5 V suits
them better.

**Before wiring a lit button or switch, find out whether its light has two
terminals of its own.** Some join the light to the switch inside, or to a
ground terminal, so that it lights with the switch and cannot be switched
apart from it. A light whose minus side is fixed to ground cannot be
switched by a ULN2803 at all, since that works on the minus side; such a
light needs a different driver.

**The user's lights (2026-10-24):** "panel lights are individual 12v",
and the switches' and buttons' lights are sold as 12 V too; on some the
direction matters, on others it does not. So each light's plus side goes
to +12 V with no resistor. One that works either way round (most likely
it has a rectifier inside, not checked) works either way on a ULN2803 too.
**Every lit button and switch has its light on two terminals of its own**,
and there are no LED strips (the user, 2026-10-24, recorded in
`control-panel-pcb.md`), so every light takes a ULN2803 channel and none
needs a MOSFET.

### Which output is which

Any order works. The station will hold the map, as `panel.yaml`'s
`wiring:` does for the inputs, and once wired a check that lights one
output at a time, with the user naming it, records where each landed (the
inputs' way, section 9). Name outputs by board and pin (OR2.QC), like the
inputs (IR4.H): adding a board then moves nothing already named. A
suggestion that keeps each board near its lights:

| Board | QA | QB | QC | QD | QE | QF | QG | QH |
|---|---|---|---|---|---|---|---|---|
| OR1 | L1 | L2 | L3 | L4 | L5 | Left 3-way knob | Right 3-way knob | Spare |
| OR2 | Switch 1 | Switch 2 | Switch 3 | Switch 4 | Switch 5 | Square 1 | Square 2 | Square 3 |
| OR3 | A1 | A2 | A3 | A4 | Big round button | Forward | Backward | Panel lighting |

Each board can sit beside its lights on its own piece of stripboard.
Between boards run six wires (3.3 V, GND, data on, clock, latch, enable),
plus the lights' supplies.

### Building it, a board at a time

- **Sockets for the chips**, so a board can be tested without its 595, and
  a chip changed without desoldering.
- **Two grounds on each board, not joined there:** the 595's pin 8 to the
  logic GND bus, the ULN2803's pin 9 by its own wire to the ground point.
  They meet at the ground point. **While the Pi runs from its own USB
  supply, one wire must join its GND bus to the lights' supply ground**,
  or the ULN2803's inputs have nothing to be measured against and nothing
  lights. It can stay once the Pi runs from the buck.
- **Test the lights before the 595 goes in.** With the 595 out of its
  socket and the lights' supply on, touch a wire from 3.3 V to one
  ULN2803 input (pins 1-8): that channel's light comes on, and goes off
  when the wire comes away. The inputs take up to 30 V (datasheet), so
  3.3 V or 5 V are both safe. A light that never comes on is most often
  backwards; one lit with nothing touched has its minus side reaching
  ground some other way.
- **Check each light's + and - before it goes on 12 V.** A bare LED is
  typically rated for only 5 V backwards, and a light wired backwards has
  nearly the whole supply across it whenever its channel is on.
- **Then the 595 and the chain**, and a check from the Pi that lights one
  output at a time (not yet written: the input checker's twin for the
  lights). The teammate's LED tests do not drive the enable (above).
- **Testing the lights needs the 12 V supply**: they are all sold as 12 V,
  and on 5 V one glows dimly if at all (ESTIMATED).
- **Measure one light's current** with the meter in series, on 12 V: the
  12 V supply's size depends on it, and nothing here knows it yet.

### The displays: three MAX7219s

- **One MAX7219 per display**, chained: DOUT (pin 24) of one to DIN
  (pin 1) of the next, with CLK (pin 13) and LOAD (pin 12) to all three.
  A MAX7219 can drive 8 digits, so two would cover 12; one each puts every
  display on its own board and gives each its own brightness.
- **From the Pi's SPI pins, all free:** GPIO 10 (pin 19) to DIN, GPIO 11
  (pin 23) to CLK, GPIO 8 (pin 24) to LOAD. The code can drive them as it
  drives the shift registers, which changes nothing on the Pi, or through
  the Pi's SPI hardware, which has to be switched on in its settings (a
  change to the teammate's Pi).
- **Through a 74AHCT125 powered at 5 V.** A MAX7219 runs on 4.0-5.5 V and
  needs 3.5 V to see a high (datasheet); the Pi gives 3.3 V. Wired
  straight, it is outside its specification: it may work, and when it does
  not, the symptom is wrong digits that come and go. The '125 takes 3.3 V
  as a high (its threshold is 2.0 V, datasheet) and puts out 5 V. **It
  must be an HCT or AHCT part:** an HC chip, like the 595s and 165s on
  hand, has the same 3.5 V threshold at 5 V. Nothing goes from the
  displays back to the Pi, so one direction is enough. A small
  "bidirectional level shifter" board (BSS138 transistors) does the same
  job.
- **Why not a spare 74HC595 as the shifter** (the user asked): powered at
  5 V it needs 3.5 V for a high too, so the problem moves one chip back;
  powered at 3.3 V its outputs reach only 3.3 V; and it is a shift
  register, not a pass-through, so every edge the MAX7219 needs would cost
  a full 8-clock write and a latch.
- **A stopgap from parts on hand: a spare ULN2803.** GPIO 10, 11 and 8 to
  three of its inputs, a 10 kOhm from each of those outputs up to +5 V,
  and the outputs to DIN, CLK and LOAD. It inverts, which the code can
  undo because it drives the pins itself. The catch: a ULN2803 output never
  pulls quite to 0 V, perhaps 0.6-0.7 V at this tiny current (ESTIMATED,
  not a datasheet figure), against the MAX7219's 0.8 V limit for a low.
  Measure an output switched on before trusting it.

```
          MAX7219                                74AHCT125
        +----U----+                             +----U----+
   DIN  |1      24| DOUT                   1OE  |1      14| VCC
  DIG0  |2      23| SEG D                   1A  |2      13| 4OE
  DIG4  |3      22| SEG DP                  1Y  |3      12| 4A
   GND  |4      21| SEG E                  2OE  |4      11| 4Y
  DIG6  |5      20| SEG C                   2A  |5      10| 3OE
  DIG2  |6      19| V+                      2Y  |6       9| 3A
  DIG3  |7      18| ISET                   GND  |7       8| 3Y
  DIG7  |8      17| SEG G                       +---------+
   GND  |9      16| SEG B
  DIG5  |10     15| SEG F
  DIG1  |11     14| SEG A
  LOAD  |12     13| CLK
        +---------+
```

| 74AHCT125 pin | Goes to |
|---|---|
| 14 VCC | +5 V, with 100 nF to GND beside it |
| 7 GND | GND |
| 1, 4, 10, 13, the enables (active low) | GND |
| 2 in, 3 out | GPIO 10 in; MAX7219 #1's DIN out |
| 5 in, 6 out | GPIO 11 in; all three CLKs out |
| 9 in, 8 out | GPIO 8 in; all three LOADs out |
| 12, the unused input | GND |

| MAX7219 pin | Goes to |
|---|---|
| 19 V+ | +5 V |
| 4 and 9 GND | Both to ground; the datasheet requires both |
| 18 ISET | A resistor to V+, which sets the segments' current. 10 kOhm (about 40 mA peak) is the usual value on ready-made boards; higher gives less; never under 9.53 kOhm (datasheet). Brightness is also set in software, in 16 steps |
| Across V+ and GND | **10 uF electrolytic and 100 nF ceramic, as close to the chip as they fit** (datasheet). It draws its current in steep steps as it scans the digits; without them the digits flicker or the chip resets |
| 1 DIN, 13 CLK, 12 LOAD | As above |
| 24 DOUT | DIN of the next MAX7219; on the last, nothing |
| 2, 11, 6, 7 (DIG 0-3) | The display's four digit pins, its common cathodes, left to right |
| 14, 16, 20, 23, 21, 15, 17, 22 (SEG A, B, C, D, E, F, G, DP) | The display's segment pins with the same letters |
| 3, 10, 5, 8 (DIG 4-7) | Nothing |

**Choosing displays:**
- **Common cathode.** A MAX7219 drives common-cathode digits;
  common-anode ones do not work with it wired the usual way.
- **About 2 V per segment** in the listing. Digits of about an inch and up
  often have two or more LEDs in series per segment (4 V and up), which a
  MAX7219 on 5 V lights dimly or not at all.
- **No colon** (the user, 2026-10-24): the displays have none. The time
  (section 3, display 1) can light digit 2's decimal point between the
  hours and the minutes (`12.34`), a choice in software.
- A MAX7219 starts blank (datasheet), so the displays need nothing like
  the lights' enable line.

### Wiring a display

- **Each MAX7219 sits right behind its display**, so its twelve wires to
  the display stay short. Between display boards run five: +5 V, GND,
  CLK, LOAD, and the data on (DOUT to the next DIN).
- **Ready-made MAX7219 boards** carry the chip, its resistor, its
  capacitors and the display already: then only their five-pin header is
  wired, and each board's out header goes to the next one's in. **Not
  chosen:** the user uses bare MAX7219 chips (`control-panel-pcb.md`).
- **The display's pins go by segment letter:** MAX7219 SEG A-G and DP to
  the display's A-G and DP, DIG 0-3 to its digits, left to right. The
  common 12-pin 4-digit display (face up, decimal points at the bottom,
  pin 1 bottom left, counted anticlockwise) is usually laid out as below,
  **but check the datasheet of the one bought; the test below confirms
  it**:

| MAX7219 pin | 14 A | 16 B | 20 C | 23 D | 21 E | 15 F | 17 G | 22 DP | 2 DIG0 | 11 DIG1 | 6 DIG2 | 7 DIG3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Display pin, common 12-pin layout | 11 | 7 | 4 | 2 | 1 | 10 | 5 | 3 | 12 (left digit) | 9 | 8 | 6 (right digit) |

- **Test a display before wiring it**, from 5 V through a resistor
  (220 Ohm-1 kOhm; 10 kOhm works too, glowing faintly): plus on a segment
  pin and minus on a digit pin lights that segment of that digit. That
  maps an unknown display and proves it common cathode. If it lights only
  the other way round it is common anode, and will not work with a
  MAX7219.
- **A finished display shows nothing until the Pi sends it something**
  (it starts blank), so its check needs a program on the Pi, like the
  lights': `scripts/panel_display_check.sh` (2026-12-04), which shows
  each chip's number and two test patterns and asks what lit.
- **Before the 5 V buck arrives**, one display can run from the Pi's 5 V
  pin (pin 2) for a bench test. All three belong on the buck: each
  MAX7219 can draw up to about 330 mA (datasheet).

### Power and grounds

- **Two supplies, +12 V and +5 V**, the 5 V from a buck on the 12 V, as the
  user plans. The 3.3 V for the chips stays the Pi's own pin 1, as now:
  the logic draws a few tens of mA at most (ESTIMATED: under 1 mA per lit
  ULN2803 input, datasheet, and a third of a mA per closed switch through
  its 10 kOhm).
- **How big, ESTIMATED, to measure with a meter once built.** On 5 V: the
  Pi 1, a few hundred mA; the MAX7219s, up to about 330 mA each with every
  segment lit at full brightness (datasheet); the 74AHCT125, next to
  nothing. A buck rated 3 A or more covers that with room. On 12 V: the
  buck's own draw (about 1 A for 2 A out) and the lights, 19-23 times one
  light's current, not yet measured ("Building it", above).
- **The Pi from the buck through its micro-USB socket** (a buck with a USB
  output, or a short lead), not into the header's 5 V pin, which skips the
  protection on the Pi's power input.
- **One ground point, and the light current kept off the logic's wires.**
  Every ground joins at one point, the buck's or the supply's minus
  terminal: the Pi, the logic board's GND bus, each ULN2803's pin 9, each
  MAX7219's pins 4 and 9, the 74AHCT125. The ULN2803s and MAX7219s get
  their own wires to that point, so their current never runs along the
  logic board's GND bus or through the Pi. **Why:** the sliders' bottom
  end already reads 0.33-0.46 V, not 0, rising as more switches close
  (section 9). A closed switch passes a third of a mA; the lights and
  displays together can pass an amp. If they share the sliders' ground,
  the sliders will read the lights.
- **The check that settles it:** once the lights are wired, read the
  sliders at their bottom end (the `adc=` field of the RAW line, or the
  checker) with everything dark, then with every light and segment on. If
  the readings move, light current is in the sliders' ground.
- **A fuse after the 12 V supply**, sized once the load is known.
- **If the lights or digits go wrong now and then**, suspect the clock
  wires first: a long clock wire can ring, and a chip then counts one
  clock twice. A 100 Ohm resistor in series at the Pi's end of GPIO 27 (and
  GPIO 11 for the displays) is the usual cure; a missing 100 nF beside a
  chip looks the same.

### The Pi's pins, now and planned

| Pi pin | GPIO | Now (the teammate's diagram) | Planned |
|---|---|---|---|
| 1 | 3.3 V | 3.3 V bus | Same |
| 3 | 2 | ADS1115 SDA | Free: the ADC moves (the key switch, below) |
| 5 | 3 | ADS1115 SCL | **The key**, which also wakes the halted Pi |
| 38, 40 | 20, 21 | Nothing | **ADS1115 SDA, SCL**, on a software I2C bus |
| 6, 39 | GND | GND bus | Same, joined to the one ground point |
| 11 | 17 | OR1 data | Same: the start of the output chain |
| 12 | 18 | Nothing | **The outputs' enable** |
| 13 | 27 | Out clock | Every OR |
| 15 | 22 | Out latch | Every OR |
| 16 | 23 | IR load | Same |
| 18 | 24 | IR data | Same |
| 22 | 25 | IR clock | Same |
| 19 | 10 | Nothing | **Displays' data**, through the '125 |
| 23 | 11 | Nothing | **Displays' clock**, through the '125 |
| 24 | 8 | Nothing | **Displays' LOAD**, through the '125 |
| 29, 31, 36 | 5, 6, 16 | Labelled on the diagram, nothing wired | Left alone, in case the teammate has a use for them |

### More inputs, the same way

IR1's SER (pin 10) is tied to GND. A sixth 74HC165 goes there: its QH
(pin 9) to IR1's SER, its own SER to GND, and its LOAD, CLOCK and CLK INH
wired as the other five. Its eight bits then come out after IR1's, so
**every input already measured keeps its place**, and the RAW line grows
from 40 bits to 48. IR1 still has six spare inputs (A-D, G, H), each
needing a 10 kOhm pull-up like the others: they read LOW with nothing
wired (section 9).

### The key switch (proposed, 2026-10-24)

**What the user wants:** the key turned on wakes the panel, the panel
starts the OptiPlex over the Ethernet cable, and the station's GUI starts
once it is up. The first turn to off starts the shutdown, the OptiPlex's
included. A key left off does not hold the OptiPlex off (the maintenance
route, section 8, question 6). The user's first idea for the power: a
12 V supply, a buck to 5 V for the Pi, a second buck to 3.3 V, and the key
switching that 3.3 V onto the Pi's wake pin.

**Proposed: the Pi halts with the key off, the key wakes it, and a master
switch cuts the 12 V.** (First proposed the same day with the Pi always on
and the key on a spare input. Changed when the user asked what turns the
12 V off and allowed moving pins: a halted Pi makes cutting the power
safe, a running one does not.)

- **The wake pin works the other way round.** A halted Pi wakes when
  GPIO 3 is pulled to ground. It already sits at 3.3 V (the Pi's own
  pull-up on it), so 3.3 V from the key would do nothing.
- **While it is halted, the Pi's 3.3 V stays live.** Halting stops the
  processor, not the regulator, as long as 5 V reaches the Pi (not yet
  measured on this Pi: a meter on pin 1 after `sudo halt` settles it).
  The pull-up on GPIO 3, and the chips on pin 1, stay powered.
- **So the key goes on GPIO 3** (pin 5): one side to GND, the other to the
  pin, and no pull-up of ours. Key on is LOW: it wakes a halted Pi, and a
  running one reads it as on.
- **The ADC moves off GPIO 2 and 3**, its I2C pins today: SDA to GPIO 20
  (pin 38), SCL to GPIO 21 (pin 40), as a software I2C bus (the
  `i2c-gpio` overlay, a line in the Pi's `config.txt`, with the hardware
  I2C switched off so that GPIO 3 is free). GPIO 2 and 3 have the Pi's
  own pull-ups for I2C; 20 and 21 do not, so the ADS1115 board needs its
  own: most breakout boards carry two, and otherwise 4.7 kOhm from each
  line to 3.3 V. Every script that reads the ADC changes its bus number:
  `panel_sender.py` (`smbus.SMBus(1)`) and the teammate's.
- **No 3.3 V buck.** The logic's 3.3 V stays the Pi's own pin 1, as now:
  it draws a few tens of mA, and chips fed from the Pi go off when the Pi
  does. A second 3.3 V source wired to the Pi's pins can push current into
  a Pi that is off.

| Rail | From | Feeds |
|---|---|---|
| 12 V | The supply | The lights, through the ULN2803s; the 5 V buck |
| 5 V | A buck | The Pi (its micro-USB socket), the MAX7219s, the 74AHCT125 |
| 3.3 V | The Pi's pin 1 | The 165s, 595s, ADS1115, sliders and pull-ups, as now |

**The master switch.** Nothing turns the 12 V off in daily use: the key is
the everyday switch. For maintenance and long breaks, a switch between the
12 V supply and everything else, after the fuse, rated for DC at the
fuse's current; or the supply on a switched power strip, which needs no
mains wiring of one's own. Somewhere the students do not reach. **The
rule: key off, wait for the panel to go dark, then the master switch.**
Dark means the Pi has halted, and then a cut harms nothing, whether the
master switch, an unplugged panel, or the trailer's power at night. The
OptiPlex stays plugged in apart from it: Wake-on-LAN needs its standby
power.

**Who does what:**
- **Key turned on:** the halted Pi boots, and its program sees the key on
  and sends a Wake-on-LAN packet down the cable; the OptiPlex boots, and
  the station starts (with T1 on, section 3).
- **Key turned off:** the station host sees the key go off in the panel's
  line it already receives, runs SHUT DOWN, then powers itself off. It
  already reads every input 50 times a second and knows when SHUT DOWN
  has finished; for the Pi to tell it, the Pi would need a login on it.
  Meanwhile the Pi blinks L1, waits for the host to go, puts the lights
  and displays out, and halts. Only a turn to off counts, so an OptiPlex
  started by its own button with the key off stays on.
- **Power arriving with the key off** (the master switch, or the end of a
  power cut): a Pi always boots when its power comes. Its program finds
  the key off and halts again without touching the OptiPlex. With the key
  on, everything starts.
- **The relay** is the fallback, if Wake-on-LAN fails. It would go on an
  output, where the enable line keeps it from closing at power-up.

**What it needs, none of it built or tried:**
- The OptiPlex's BIOS: Wake on LAN on, and Dell's Deep Sleep Control off
  (it powers the network port down while the PC is off). Then check that
  it wakes after a power cut as well as after a shutdown.
- The Pi's program started at the Pi's own boot: when the key turns on,
  no station is running to start it over SSH. That is something of ours
  installed on the teammate's Pi, the roadmap item waiting for their OK.
- The Pi and the OptiPlex on one wired network.
- **The Pi's boot comes first in every start**, then the OptiPlex's. How
  long a Pi 1 takes to reach its program is not measured (section 9: it is
  slow).
- Waking on GPIO 3 has not been tried on this Pi, and what a halted Pi
  draws over days is not measured.
- **A two-minute check before rewiring anything**, on the Pi as it is:
  `sudo halt`, and wait for the green light to stop; a meter on pin 1
  should read 3.3 V; then touch pin 5 (GPIO 3) to pin 6 (GND) for a moment,
  and the Pi should boot. That settles both assumptions above on this Pi.
  Waking this way is what the pin is for, so nothing is at risk.
- A power cut while the Pi is running (the key on) can still harm its SD
  card; with the key off it is halted, and safe.

### What the wiring does not settle

- **`panel_sender.py` lights nothing today.** It would take one more line
  from the station saying which outputs are on and which blink, and blink
  them itself (section 6). Not built.
- **L1 is to blink while the station host boots** (section 3). The sender
  runs only while the station holds it over SSH (section 9), so until the
  host is up nothing on the Pi can light anything. That needs the sender
  started at the Pi's own boot: the roadmap item waiting for the
  teammate's OK.

### Questions for the user

1. ~~The lights in the buttons and switches: sold as 12 V, 5 V, or bare
   LEDs?~~ **Answered 2026-10-24: 12 V, and each on two terminals of its
   own** ("One light", above).
2. Are the big round button, Forward and Backward lit?
3. The panel lighting: what is it (a 12 V strip? how long, or how many
   amps), and should it dim? A ULN2803 channel is rated 500 mA, but near
   that it drops over a volt and heats (datasheet); a strip drawing more
   than a few hundred mA is better on a MOSFET, with a PWM pin of its own
   (GPIO 13, pin 33) to dim it apart from the rest. **Answered
   2026-10-24:** "panel lights are individual 12v", and no LED strips
   (`control-panel-pcb.md`), so no MOSFET. How many is open, and "don't
   worry about rest for now" (the user).
4. The five status lights: which parts, and what colours? Sold as 12 V,
   by the same answer, if "panel lights" means them.
5. ~~The displays, once chosen: their pin diagram, for the colon.~~
   **Answered 2026-10-24: no colon.** The bench test maps the pins.
6. Does switch 1 still decide whether the GUI starts once the key has
   started the OptiPlex (section 3)? The user said the GUI launches when
   the OptiPlex is on; with switch 1 on, that is the same thing.

### Parts

To buy, for the plan as it stands:

| Part | How many | For |
|---|---|---|
| MAX7219CNG (the DIP chip), with a 24-pin socket | 3 | The displays |
| 4-digit 7-segment display, **common cathode**, about 0.56 inch, about 2 V a segment | 3 | The displays |
| 74AHCT125 (or 74HCT125), with a 14-pin socket | 1 | The displays' level shifter |
| 10 uF electrolytic capacitor | 3 | One per MAX7219 |
| 100 nF ceramic capacitor (marked 104) | 10 | One per MAX7219, 595 and the '125, and spares |
| Sockets: 16-pin for the 595s, 18-pin for the ULN2803s | 3 each | The light boards |
| 12 V supply, its size from one light's measured current | 1 | Everything |
| 5 V buck, 3 A or more, a USB output is handy for the Pi | 1 | The Pi, the MAX7219s, the '125 |
| A fuse and holder for the 12 V | 1 | After the supply |
| A master switch rated for the 12 V's current as DC, or a switched power strip | 1 | Maintenance and long breaks |

On hand already: 74HC595N, 74HC165N, ULN2803, and 10 kOhm resistors,
which serve as the 595s' enable pull-up and the MAX7219s' ISET resistors.

## 11. Startup switches, status lights and lit buttons (D-072, 2026-11-18)

**Status: the station's software is BUILT and tested on the demo laptop,
none of it on the OptiPlex or the panel's Pi, and nothing here is wired.**
What was run is under "Evidence", at the end. The layout below is the
user's of 2026-11-18. **It overtakes sections 1 and 3 wherever they
differ**: the key switch is now switch 1, a toggle on the same wake pin
(s10, "The key switch"); T1-T5 are now switches 2-6; L1-L5 are now lights
A-E. The decision and what was rejected: D-072.

### What is on the panel (the user, 2026-11-18)

**A master switch on the side** supplies the panel and its Pi, and has
nothing to do with software. s10's rule stands: switch 1 off, wait for
the panel to go dark, then the master switch.

**Overtaken 2026-12-10 (the user): there is no master switch.** "any
master swtich that exists is likely the on off on the surge protector ...
cause there is no independent switch on the 12v power supply or pi
supply". The Pi's 5 V supply and the lights' 12 V supply both plug into
surge protector A, which feeds the OptiPlex through B as well, so the
rule is now: switch 1 off, wait for the panel to go dark, then surge
protector A. Switch 1 is the key ("ignition key is switch 1"): toward a
green dot is ON, toward a red dot OFF, in a teammate's notes the user
passed on. The manual says all this since manual `c41dd1b`, with a
Troubleshooting page of its own, Control Panel Problems; and
`new_panel_pi_setup.py`'s two messages that named the master switch now
name surge protector A. `panel_sender.py`'s docstring still says "the
master switch on, switch 1 off": left as it is, because the set-up
program compares that file's md5 with the Pi's copy (`set_up`, read, not
run), and after a comment alone its `--check` would say the sender `is
different from the code`.

**The 12 V cable (the user, 2026-12-11):** "12v is screw terminal to
board, then barrel jack connectors to 12v power supply". The builders'
KiCad schematic (rev 4) draws only the barrel jack, J2, "12V supply";
the manual's draws the screw terminal, J1, and since manual `ef662dd`
says the cable meets the supply at a barrel-jack connector. Control
Panel Problems' Panel Lights Dark checks both: the barrel jack pushed
together, and the teammate's "green connector" inside the panel, read
there as that screw terminal.

| Switch | The user's words | What the station does | Where |
|---|---|---|---|
| 1 POWER | Wired to the panel Pi's wake pin: on wakes the Pi, which wakes the OptiPlex; off shuts the OptiPlex down, confirms, then the Pi | The Pi sends Wake-on-LAN; off, the GUI runs SHUT DOWN (with the real arm standing, a box first: below), the OptiPlex powers off once the station has closed, and the Pi halts once the OptiPlex has gone. **Since 2026-12-02 (s16, D-085)** the screens are this switch's: on, the screens and then the loading screen once the OptiPlex is up; off, the screens off before the power-off | GPIO 3, not the chips: `wake=` on the RAW line. `panel_sender.py`, `panel_keeper` |
| 2 SCREENS | Turns the monitors on, and once they are on launches the GUI; off is a full shutdown (the user, 2026-11-18) | On: screens on, then `run_station.sh --splash` in a terminal window, as the icon's, its loading screen up at once (s14, "Switch 2's loading screen" and "The startup terminal back"). Off: SHUT DOWN (with the real arm standing, a box first), then the screens off. **Since 2026-12-02 (s16, D-085)** the GUI alone (the user: switch 2 "just 'turns on' the gui"): the station takes over the loading screen switch 1 put up, and off goes back to it, the screens left on | `panel_keeper`; the GUI |
| 3 CAMERA FEED | Toggles showing the camera feed in the GUI; the cameras start with the GUI anyway | Off: every tile in the cameras window says CAMERA FEED OFF: the real cameras, the SIMULATION and LIDAR sides, and the drawings (the user, 2026-12-01; until then the real cameras' tiles only). The cameras and the twin run on | the GUI |
| 4 LIGHTS | The lights to whatever the GUI has set; they start with the GUI anyway | Off: every strip sent dark, TEST LIGHTS too; on: what was asked for, again. The strips' plug stays on | the GUI's lighting director |
| 5 REAL ARM | Off: the sim arm and the GUI's simulation view; on: the real arm and the camera view | On: TURN ARM ON from off, SWITCH TO REAL ARM from the screen arm; off: SWITCH TO SIMULATION. The cameras window follows the arm flown, as it already did. Acted on once per move, never retried by itself | the GUI |
| 6 PANEL | Off: no input from the panel whatsoever, the GUI is master, and lit buttons do not light when pressed. On: the panel is master unless the GUI's master control box is checked. Freeze always works | Off: as T5 was (`on_while`), except the freeze. "Master" decides switches 3-5. **Overtaken 2026-11-21 (D-079, s13): SCREEN MODE**; the panel's off is THE SCREEN IS IN CHARGE | the GUI |

| Light | Where | The user's words, as `panel/startup.py` works them out |
|---|---|---|
| A | top | The OptiPlex: blinks while it boots, steady once up and ready to launch the GUI. Before the station runs the Pi blinks it itself; blinks again once switch 1 is off |
| B | top | The camera computer: off when off, slow blink while it boots, steady once up (`camera_pi_power`'s `UP`) |
| C | top | The arm's computer: off when off, slow blink while connecting, steady ready to drive (the screen arm with the real one on counts, as L3 did), fast blink while the real arm reports `CONTACT` or `HARD` |
| D | top | The door: off shut; open, fast with the real arm on and slow with it off. `UNKNOWN` is off |
| E | top | On while the arm is frozen (`/arm_teleop/halted`) |
| F | switch 2 | Off with the switch; blinks until the station is ready, then steady |
| G | switch 3 | Off with the switch; blinks until a real camera's picture is in its tile, then steady |
| H | switch 4 | Off with the switch; blinks until the lights' ESP32 answers (`ONLINE`), then steady |
| I | switch 5 | Off with the switch; blinks until the real arm is connected, then steady |
| J | switch 6 | On while the switch is on |
| help | not wired | "Another led that turns on when the help button is pressed": until the user says otherwise, as E |

**Lit buttons**, the user's numbering, by `panel.yaml`'s names: 7 open
(`a4`), 8 close (`a2`), 9 forward, 10 backward, 11 go home (`square_3`),
12 go to rest (`square_2`), 13 switch joint (`square_1`), 14 help and
freeze (`big`). Each is lit while it is held and the station acts on it:
with switch 6 off, only 14. Swing left and right (`a3`, `a1`) have no
light; nor do the sticks or the turning knob. **The two 3-way knobs'
lights** are on while switch 6 is on. Each light's own wires, as s10
said: the station decides what they show.

**Not built, the inventory only**: the three displays (the time; the
mission's running time, or the last mission's, or zero after a fresh boot;
the gripper's speed) and the three sliders (the flashlight's brightness,
the volume, the arm's speed in steps; only the speed works today, as P2).

**No light flashes three times a second or more.** The fast blink is
0.4 s a cycle, the middle 1.0 s, the slow 2.0 s, the Pi blinking from one
clock: these lights face children, and flashing at three a second and
more can trigger seizures in some, as `Blink.msg` already says for the
room's strips. `test_startup_switches.py` holds both ends to it.

### Who is in charge: the panel or the screen

The screen has switches 3, 4 and 5 of its own. **The panel's count while
it is connected, its switch 6 is on, and THE SCREEN IS IN CHARGE is not
checked** (overtaken by D-079, s13: switch 6 no longer counts, and the
box also turns off the panel's sticks and buttons); the screen's count
otherwise, so with no panel at all the
station behaves as it did before (feed on, lights on, the screen arm).
While the panel is in charge the screen's switches follow it, so a
handover changes nothing until somebody moves one. Checking the box asks
the PIN (the user, 2026-10-15: anything that overrules the panel);
unchecking it lists what will change and asks yes. The choice is kept in
`~/.config/arm_station/screen_in_charge`, since a stuck switch is still
stuck after a restart (s4).

The screen's switch 5 asks what the screen's own buttons ask: TURN ARM
ON's question, SWITCH TO REAL ARM's, or SWITCH TO SIMULATION's PIN and
warning (D-045). The panel's own switches ask nothing: a switch is a
person asking (s3). **Switches 1 and 2 are power**: they act whatever
switch 6 says, and only a turn to off counts (s8, question 6).

**With the real arm standing, a box first, not SHUT DOWN** (the user,
2026-11-18). SHUT DOWN switches the arm off where it is (D-043), and it
may fall. So switch 1 or 2 turned off with the real arm on and not known
to be resting puts up THE ARM IS STILL STANDING: turn the switch back on,
GO TO REST POSE, and turn it off again; or SHUT DOWN ANYWAY, behind the
PIN as SHUT DOWN is (D-032). The box does not hold the station up, so GO
TO REST POSE can be pressed with it showing; turning the switch back on
takes it away; and the arm coming to rest with the switch still off goes
on to SHUT DOWN, which is what the switch asked. "Resting" is arm_power's
own test, every joint within 3 deg of the rest pose for the tool, on the
real arm's joints while it is flown, remembered while the screen arm is,
since the real one stays where it was. **Not known is standing**: a real
arm the station has not seen since it opened, or a tool with no rest
pose. A panel gone quiet drops the waiting SHUT DOWN. Until 2026-11-18's
second message the two switches were held off by a `power_switches`
setting instead, for the same danger: gone, as the box answers it.

**Not built: the panel's knobs as "master"** over the mode, the head lock
and the speed (s2's "the switch wins"). They still act only when moved.
The head lock's traps in s3 and s5 are why that is its own step.

### On the screen: CONTROLS' Startup switches

The last item of CONTROLS' mode list, under a line. Not officially a mode
(the user: it is formatted like one): it asks the arm nothing and lets go
of the on-screen sticks, while a gamepad or the panel goes on flying the
arm. **Its switches do what the panel's do.** It shows switches 3, 4 and
5 with their lights G, H and I, lights A-E, and the box. **Switches 1, 2
and 6, and lights F and J, are on the panel only** (the user,
2026-11-18). Picking a mode brings the controls back. Seen offscreen at
the station's 1260x350: it fits with no scrolling.

### How the parts fit

```
switch 1 on  -> GPIO 3 low -> the Pi boots -> panel_sender (its service) -> Wake-on-LAN, every 10 s
             -> the OptiPlex boots -> the desktop session -> panel_keeper connects: A steady
switch 2 on  -> panel_keeper: xset dpms force on, then run_station.sh --splash in GNOME Terminal
             -> the loading screen at once -> the GUI's windows (it ends the loading screen) -> ready: F steady
switch 2 off -> the GUI: SHUT DOWN -> the station closes -> panel_keeper: screens off
switch 1 off -> the GUI: SHUT DOWN -> the station closes -> panel_keeper: systemctl poweroff
             -> the Pi: its link closed and two pings unanswered -> halts; dark
```

**Overtaken 2026-12-02 (D-085)**: the screens and a standing loading
screen are switch 1's, switch 2 only the GUI. s16 has the diagram as it
is now.

- **On the Pi**, `scripts/panel_sender.py` with flags that are all off by
  default, so the station's start over SSH (D-048) runs it as before:
  `--wake-pin`, `--outputs`, `--boot-light`, `--wake-mac`, `--halt`, and
  `--i2c-bus` for the ADC once it moves. Its docstring has each.
  `scripts/panel-sender.service` starts it at the Pi's boot: **not
  installed**, it needs the teammate's OK (D-048). **Installed 2026-12-01**
  with the user's OK, without the lights' flags (s14, "Switch 1").
- **On the OptiPlex**, `panel_keeper` (`panel/keeper.py`): `panel_driver`
  under a name the station's close does not sweep away, started with the
  desktop session by `scripts/run_panel_keeper.sh --install-autostart`.
  It lights the panel before the GUI is up, and does switches 1 and 2.
  It never starts the station again by itself. `run_station.sh` leaves the
  panel to it. Without it, everything but switches 1 and 2 still works.
- **In the GUI**, `panel/startup.py` decides and `ui/startup_link.py` does
  it, and the lights go out on `/station/panel/lights`.

### The panel's cable: to the OptiPlex, not the router (the user, 2026-11-18)

**One Ethernet cable leaves the control station, to the router.** The
panel's Pi plugs into the OptiPlex's own port, `eno1`, and the OptiPlex
reaches the Archer through a USB Ethernet adapter. Why that way round:

- **Wake-on-LAN has to arrive on `eno1`.** It is an Intel e1000e with
  `power/wakeup` enabled (`remote-power.md` s3), and should keep its link
  up while the OptiPlex is off, as a Wake-on-LAN port does (expected, not
  seen on this one: its link light, with the OptiPlex shut down, will
  say); a USB adapter generally cannot wake a PC
  that is fully off (general experience, not tried here). On a direct
  cable the Pi's broadcast reaches it with no router in between.
- **A USB link to the Pi is not possible with this Pi**: a Raspberry Pi 1
  B+'s USB sockets all sit behind its hub chip, so it can only be the
  host end, never the device a PC talks to.
- **It is the demo laptop's setup already** (`demo-laptop.md`): the Pi
  falls back to `192.168.0.73` on a cable with no DHCP, and `panel.toml`
  keeps `host = "192.168.0.73"`. Nothing on the Pi changes.

**The trap: both links are 192.168.0.x.** The Pi's fallback is on the
Archer's subnet, and the adapter will be too, and two interfaces claiming
one subnet send half the traffic the wrong way. So `eno1` gets a single
address and a single route, to the Pi alone, and everything else in
192.168.0.x goes by the adapter (the longer prefix wins):

```bash
nmcli connection add type ethernet ifname eno1 con-name panel-direct ipv4.method manual ipv4.addresses 192.168.0.221/32 ipv4.routes 192.168.0.73/32 ipv4.never-default yes ipv6.method link-local 802-3-ethernet.wake-on-lan magic connection.autoconnect-priority 10
```

And the adapter takes over what `eno1` did on the Archer (done
2026-11-30 with fixed addresses, not the reservation: below):
- **Its own connection**, as the old wired one was (camera-pipeline.md
  s9): `ipv4.never-default yes ipv4.ignore-auto-dns yes`.
- **The Archer's reservation for `192.168.0.220`** moved from `eno1`'s MAC
  (`54:bf:64:7e:ef:88`) to the adapter's, or `fastdds.xml`'s whitelist no
  longer matches and ROS falls back to every interface, Wi-Fi included
  (`run_station.sh --check` says which).
- **The Archer must not hand `.73` to anything else** now that the Pi is
  off it: a reservation for it, to the Pi's MAC, holds it.
- **Then check**: `ip route get 192.168.0.73` says `dev eno1`;
  `ip route get 192.168.0.246` (the camera Pi) says the adapter; the
  POWER SWITCHES icon reads all three plugs (Matter found them on `eno1`
  before, `remote-power.md` s15); the cameras stream.
- **A USB 3 gigabit adapter**: the cameras' streams cross it.

**Done 2026-11-30: the adapter's half** (`panel-direct` on `eno1` waits for
the Pi's cable). **`panel-direct` done 2026-12-01** (s14). The user moved the Archer's cable to a Realtek RTL8153
(`0bda:8153`, driver `r8152`), `enx00e06c0a2cbd`, on a USB 3 port, linked
at 1000 Mb/s. NetworkManager first gave it a new DHCP profile, `Wired
connection 2`, which got `192.168.0.117`: not `.220`, which the DDS
profile's gate needs (by its code; not run), and not the arm's
`192.168.50.220` either. That address
was on `eno1`'s own profile (`mycobot-hardware.md` s2), and the list above
had missed it: the real arm goes by it (`MYCOBOT_HOST` in `ros.env`).
So `Wired connection 1` moved to the adapter with both addresses fixed, and
the Archer's reservation, still on `eno1`'s MAC, keeps `.220` from anyone
else (the user's approval, pasted):

```bash
nmcli connection modify "Wired connection 1" connection.interface-name enx00e06c0a2cbd ipv4.method manual ipv4.addresses "192.168.0.220/24,192.168.50.220/24" ipv4.never-default yes ipv4.ignore-auto-dns yes
nmcli connection modify "Wired connection 2" connection.autoconnect no
nmcli connection down "Wired connection 2"; nmcli connection up "Wired connection 1"
```

Checked straight after: `ip route get` put the camera Pi (`.246`), the
arm's Jetson (`192.168.50.2`) and the Archer (`.1`) on the adapter, and
each answered two pings (0.3, 1.2 and 0.5 ms average); no default route
via the Archer; `run_station.sh --check` under `env -i` exited 0 with the
DDS profile applied and `mycobot at 192.168.50.2:9000`; `chip-tool onoff
read on-off` answered for plugs 1, 2 and 3. Then, the user asking whether
it had brought lag, with the station open and no `mycobot_bridge` in
`ps`: a read-only subscriber over 12 s read the four
corners at 17.4-18.1 fps, longest gap 108-115 ms, and the wrist and
overhead at 15.0 each; against `camera-pipeline.md` s9's figures on
`eno1` that afternoon, 16.7-18.0 fps and 112-218 ms. Over 5 s,
`IpReasmOKs 1446`, `IpReasmFails 32` (1424 and 35 there); the adapter
174 Mbit/s received, `rx_dropped` +0, no error or drop counter above 0; ping
under that load 0.26 ms to the camera Pi and 0.30 ms to the arm's
Jetson (20 each). No lag the network shows; the delay from a camera to
the screen is unmeasured, on either port. Undo: `nmcli connection modify "Wired
connection 1" connection.interface-name eno1 ipv4.method auto
ipv4.addresses 192.168.50.220/24`, and `Wired connection 2` back to
autoconnect. Tied by name, the profile follows this adapter only: another
gets a profile of its own and no `.220` (`demo-laptop.md`, the same trap).

**The Archer on `eno1` for a while, with the adapter away** (2026-11-30
and 2026-12-03, by hand; a script since 2026-12-03):
`scripts/archer_on_eno1.sh on` gives `eno1` the adapter's two addresses by
`archer-temp`, a profile kept in memory only, so a reboot forgets it and
`panel-direct` comes back by itself; `off` deletes it and brings
`panel-direct` up now; `status` says which profile `eno1` has and whether
the router, the camera Pi and the arm's Jetson answer. `on` changes
nothing while `Wired connection 1` is up (`.220` on two ports), while
`eno1` has no link, or while the panel Pi answers on it. No sudo. Run on
2026-12-03 for `status` and for `on` with `archer-temp` already up; its
other branches against a stub `nmcli`, not on the network. A station
already open when `on` runs started without `.220`, so without its DDS
profile: close and reopen it.

**The trap: a link drop gave `eno1` back to the panel Pi's profile**
(2026-12-03). The first `archer-temp` had `autoconnect no`. At 12:32:47
`eno1` lost its link for 1.5 min, and at 12:34:16 NetworkManager
auto-activated `panel-direct` on it (its journal: `policy: auto-activating
connection 'panel-direct'`). The station opened at 12:39:51 with no route
to the Archer and loaded without end: `jetson_cameras` said the Jetson
does not answer (`is the arm on?`), and the arm and the camera Pi each
ended in `FAILED_BOOT` (a state shown, not a plug switched: both answered
pings at 12:51). The user's `on` at 12:49:21 put `archer-temp` back.
Since then `archer-temp` has `autoconnect yes` and priority 20, over
`panel-direct`'s 10, and `on` gives an existing one the same with
`nmcli connection modify --temporary`; set on the live profile that day,
it still had no file in `/etc/netplan`. A link drop with it has not been
tried. So the panel Pi's cable goes back in `eno1` after `off`, or a
reboot, not before.

**Wake-on-LAN**: BIOS, Wake on LAN on and Dell's Deep Sleep Control off
(it cuts the port's standby power); `sudo ethtool eno1 | grep Wake-on`
says `Wake-on: g` once `panel-direct` is up (its `wake-on-lan magic`
arms it). Then try it: shut the OptiPlex down and send one packet from
the Pi (`panel_sender.py`'s `send_wake`); then cut its power at the wall
and try again: some PCs wake only after a clean shutdown. A Pi with no
address yet cannot send it: its fallback arrives about 50 s after boot
(`demo-laptop.md`), and the sender tries every 10 s.

### The user's other questions

**Can switch 2 switch the monitors off completely? Yes, by DDC/CI**, the
user's choice: `scripts/monitors.sh off`, which `panel_keeper` runs,
sends `ddcutil setvcp D6 04` to every monitor `ddcutil detect` finds, and
`on` sends `01`. 04 is "DPM off": dark, and still listening, so switch 2
can turn it back on. Not tried on the OptiPlex's monitors: `ddcutil
detect`, then `ddcutil getvcp D6`, then the script, by hand, first; it
needs the `ddcutil` package, the `i2c-dev` module, and the user in the
`i2c` group. `panel.toml`'s `[keeper]` table (`monitors_on`,
`monitors_off`) can name another command: DPMS, `xset dpms force off`,
only blanks them; a smart plug's command would cut them.

**Can the monitors still be turned on by their own power button? Yes.**
04 is what a monitor's own button does too. And the OptiPlex can still be
started by its own button: `panel_keeper` acts only on a switch being
moved, so a computer started with switch 1 off is left alone (s8,
question 6).

**The page's switches still do things?** Yes: 3, 4 and 5 on the screen do
exactly what the panel's do. Only the item in the list is "not a mode".

**Can the Pi confirm the OptiPlex is shutting down? Yes, without a login
on it**: the Pi watches its connection from `panel_keeper` close and then
pings the OptiPlex until two go unanswered, and halts. If the OptiPlex
never goes (SHUT DOWN failed, and its page waits for a grown-up), the Pi
halts after 15 minutes anyway and the OptiPlex stays on.

### When the panel is ready

0. **The cables**: the Pi to the OptiPlex's own port, the OptiPlex to the
   router by a USB adapter, and the OptiPlex's two connections as above.
1. **Wire switch 1 to GPIO 3 and GND, and move the ADC first** (s10, "The
   key switch"): `dtparam=i2c_arm=off` and
   `dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=20,i2c_gpio_scl=21` in the Pi's
   `/boot/config.txt`; the ADC's board on GPIO 20 and 21 with its
   pull-ups. Before that, never `--wake-pin 3`: GPIO 3 is the ADC's clock.
2. **Run `scripts/panel_input_check.py`** (s9) and correct `panel.yaml`:
   `switch_2`-`switch_6` are the five toggles measured on 2026-10-23, top
   first (the user confirmed it, 2026-11-18). Then the light outputs, one at a time, the user
   naming each (that checker is not yet written), and correct
   `wiring: outputs:`, which is s10's suggested order and nothing more.
3. **On the OptiPlex**: the Wake-on-LAN checks above; `ddcutil` and the
   monitors by hand (above); build
   `arm_interfaces` and `arm_station` (a new message, `PanelLights`);
   `scripts/run_panel_keeper.sh --install-autostart`; and check this
   session may power off with no password:
   `busctl call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager CanPowerOff`
   should answer `s "yes"`.
4. **On the Pi, with the teammate's OK**: `panel_sender.py` to
   `/home/pi/arm_panel/`, `scripts/panel-sender.service` to
   `/etc/systemd/system/`, `sudo systemctl enable --now panel-sender`.
   It halts the Pi when switch 1 is off, so check `sudo -n true` works for
   `pi` first, and `touch ~/panel_stay_on` to keep it up while working
   on it.
5. **Try it in this order**, watching: switch 1 on (the Pi boots, A
   blinks, the OptiPlex wakes, A steady); switch 2 on (screens, then the
   station, F steady); 3, 4, 5 and 6 each way, with the screen arm first;
   the freeze with switch 6 off; switch 2 off; switch 2 on; switch 1 off
   (everything goes, the Pi last). Then once with the real arm standing:
   the box, switch 2 back on, GO TO REST POSE, off again.

### Decided by the user, 2026-11-18 (the questions of the first pass)

1. ~~Switch 1 or 2 off with the real arm standing~~: a box, THE ARM IS
   STILL STANDING, with turn the switch back on and rest it first, or SHUT
   DOWN ANYWAY ("Who is in charge", above).
2. ~~Switch 2 off~~: a full shutdown.
3. ~~The help light~~: as E, for now.
4. ~~Which toggle is switch 1~~: a new one; the five wired today are
   switches 2-6.

### Evidence (the demo laptop, 2026-11-18)

Nothing ran on the OptiPlex, the panel's Pi, the arm or any light.
- `test_startup_switches.py`, from `src/arm_station` on a private domain,
  and the whole `arm_station` suite after the last commit: 3114 passed,
  23 failed, 1 skipped; the 23 are `test_blocks.py` and
  `test_block_words.py`, for want of a `websockets` module on this laptop,
  and fail the same on a copy of HEAD.
- **Negative controls**, on a copy with the sibling packages beside it,
  its unbroken run first: 17 breaks, each failing 1-19 tests (the commit
  messages list them).
- **The second pass, the same day** (the user's answers): the whole suite
  3128 passed, the same 23 failing. The standing-arm box, with the
  check skipped, an unseen arm counted as resting, or the real arm's rest
  forgotten on the screen arm: each caught. `monitors.sh` against a fake
  `ddcutil`: every monitor `detect` lists, 04 off and 01 on. The page
  with switches 3-5 only, offscreen at 1260x350: no scrolling.
- **`panel_driver` end to end** against a fake Pi on a local socket: with
  nothing publishing, A on, F blinking for switch 2, J on, two LIGHTS
  lines a second; a node publishing lights, then gone, and the driver
  following; exit 0 on SIGTERM.
- **The real `station_app`**, offscreen on a private domain, published
  its lights 3.6 s after starting: A on, F, G and H blinking, the rest
  off, as nothing was running beside it.
- **`panel_keeper` end to end**, with fake `systemctl` and `xset` first on
  its PATH (checked before switch 1 went off) and a stand-in station of
  6 s: screens on and the station started; switch 2 off, then screens off
  once the station had closed; switch 1 off, `systemctl poweroff`. Its
  first run found the station it had started left a zombie, holding the
  power-off back for ever: fixed, and tested both ways.

## 12. The rewired panel (EMPIRICAL, 2026-11-21)

Since section 9 the teammate rewired the panel and added its output side
(lights and displays), and drew it in *Capstone Control Board*: a copy as
the user received it on 2026-11-21 is
`docs/control-panel/capstone-control-board-2026-11-21.pdf` (pinouts on its
page 2, the power wiring on page 6). On 2026-11-21 the
user brought it up from the demo laptop on a direct cable, at the panel and
the soldering iron, while a session read it: `panel_input_check.py` (a
scratch copy reading the ADC on bus 3, below) and short read-only probes
over SSH. Nothing was installed on the Pi, and nothing drove the arm or a
light. Times are the laptop's clock; the Pi's is wrong (section 9).

**The station's own map, `panel.yaml`'s `wiring:`, is still October's.**
Until it is changed to the table below (and `test_panel.py`'s `MEASURED_*`
tables with it, section 9), most controls would do something else in the
GUI. **Overtaken 2026-12-01:** the panel moved again, and `panel.yaml`
holds section 14's map.

### How it is powered (the diagram, and what was measured)

- **The Pi, from its own micro-USB socket.** The diagram wires nothing to
  header pins 2 and 4 (5 V); the Pi's pin 1 (3.3 V) feeds the panel.
- **3.3 V for all the logic is the Pi's pin 1**, carried to the output
  board by a two-wire link (3.3 V and GND), as section 10 planned. A slider
  at its top read 3.30 V through the ADC.
- **12 V** comes in on the power cable to the output board, through a glass
  fuse, for the lights.
- **5 V** for the MAX7219s and the 74HCT125 enters at a terminal the
  diagram marks "+5.5V"; it does not say from where. Not measured. 5.5 V is
  the top of the MAX7219's range (section 10).
- **One display showed gibberish and two stayed dark.** Nothing has sent
  them anything: no program drives GPIO 8, 10 or 11, and `config.txt`
  does not switch SPI on. Why one lit is not known.

### The Pi's pins, as found

- **The ADC is on GPIO 20 and 21, as I2C bus 3**, from this line the
  teammate added to `/boot/config.txt`:

  ```
  dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=21,i2c_gpio_scl=20
  ```

  SDA is on 21 and SCL on 20: the reverse of the diagram's labels and of
  section 11's step 1. It works as configured (the ADS1115 answered at
  0x48 on bus 3 with its power-on settings, `0x8385` as `read_word_data`
  returns them), so the labels or the wires were swapped. Not traced.
- **`dtparam=i2c_arm=on` is still set, and the sleep/wake switch is on pin
  3 (GPIO 2, SDA1)** in the diagram. GPIO 2 read 0 both times it was read. With SDA held
  low, bus 1 answers every address with zeros: `read_word_data(0x48, 1)`
  on bus 1 returned 0, and the checker read all three sliders at exactly
  0.000 V. A halted Pi wakes only from pin 5, GPIO 3 (section 10), so as
  drawn this switch cannot wake it.
- **The station would read the sliders on the wrong bus.** It starts
  `panel_sender.py` with `--port` alone (`starter.py`, the `remote_args`
  default) and `--i2c-bus` defaults to 1, and `panel.toml` has no setting
  for it. Read from the code; the station was not run against this Pi.
  `panel_input_check.py` has bus 1 written in (`smbus.SMBus(1)`).
  **Both changed 2026-12-01** (s14): the sender's `--i2c-bus` defaults to
  3, and the checker reads bus 3.

### The map, by function

Each control was found by the order of a press test, and confirmed in two
or more of the day's sweeps, except where the last column says otherwise.
Chip pins are the 74HC165's letters (A is pin 11, E is pin 3).

| Control | `panel.yaml` name | Input | |
|---|---|---|---|
| Help / Freeze | `big` | IR3.B | |
| Forward | `forward` | IR2.G | missed in all four full sweeps; clean after its wiring was worked on |
| Backward | `backward` | IR2.E | |
| Open gripper | `a4` | IR2.F | |
| Close gripper | `a2` | IR2.H | |
| Swing left | `a3` | IR4.F | moved there from IR4.E (below) |
| Swing right | `a1` | IR4.H | |
| Go home | `square_3` | IR5.H | |
| Go to rest | `square_2` | IR3.D | |
| Switch joint | `square_1` | IR3.C | |
| SCREENS | `switch_2` | IR4.A | |
| CAMERA FEED | `switch_3` | IR4.B | |
| LIGHTS | `switch_4` | IR4.D | |
| REAL ARM | `switch_5` | IR3.A | chattered until its wiring was worked on |
| PANEL | `switch_6` | IR4.C | |
| Head knob, left / right | `head` | IR5.E / IR5.F | once, after rewiring; the middle reads neither |
| Mode knob, left / right | `mode` | IR4.G / IR5.G | once, after rewiring; the middle reads neither |
| Gripper-spin knob | `knob` | IR3.E and IR3.F | turning clockwise, IR3.E changes first (once); at rest both high or both low |
| Move stick, up / right / down / left | `j3` | IR1.D / A / C / B | |
| Aim stick, up / right / down / left | `j2` | IR1.F / G / E / H | |
| Tilt and turn, up / right / down / left | `j1` | IR2.D / A / C / B | four runs agree; a fifth had right and left swapped, very likely the order pushed |
| Sliders: Volume / Arm speed / Flashlight | | A1 / A0 / A2 | each read 0.00 V to about 3.3 V |

Free: IR3.G, IR3.H and IR5.A-D. **Leave IR4.E unused** (the lessons).
`pots:` today gives the speed bands channel 1, which is now Volume.

### Not fixed at the end of the day

1. **The load line is marginal.** Clean at 19:33; from 19:51, after the
   3-way knobs were rewired, most reads missed the load: of 500 reads with
   the readers' instant pulse, 424 read every input high, 7 patterns in
   all. Held low for 0.1 ms, 1 ms or 10 ms, 200 reads of 200 agreed; held
   not at all, 105. A high-resistance joint on the load line would do it
   (inferred). Both readers pulse load with no hold
   (`panel_input_check.py` and `panel_sender.py`, `read_serial`), so the
   station would see chatter. The knobs were mapped with a scratch copy
   holding it 0.2 ms: no change in 9 s at rest.
2. **The sleep/wake switch is on pin 3**, not pin 5 (above).
3. **IR1's SER (pin 10) reads high**, where the diagram ties it to ground:
   every 48-bit read once the chain worked ended in eight 1s. Harmless to
   the 40 inputs, but a sixth chip there would read wrong (section 10).
4. **Groups of inputs on several chips flickered together** while the panel
   was handled, at times through the afternoon. Not traced; IR4.E and the
   load wire (the lessons) very likely account for some of it.

### Lessons (2026-11-21)

Each starts with what the Pi saw, for a later search by symptom.

- **Every input high, presses invisible, a 48-bit read all 1s, and the data
  pin high even under the Pi's pull-down: clock inhibit was not at
  ground.** The user measured 0.38 V between pins 15 and 16 on every 165,
  so pin 15 sat near 3.3 V: a loose ground wire from the Pi to the pin-15
  bus. With clocking inhibited each 165's output shows its own input H, so
  the Pi reads IR5's H forty times, and whatever control is on it drops
  all 40 together (very likely the 1.15 s all-LOW at 12:57:52).
- **Every bit 0, and the data pin following whichever pull the Pi sets:
  the data wire (IR5 pin 9 to Pi pin 18) was open.** A chip's output
  overrides the Pi's weak pull; a pin that follows the pull is connected
  to nothing.
- **One chip's eight inputs moving as one: that chip was not loading.**
  IR1, all LOW from 15:32:14 (most back at 15:45:25), and again at
  15:57:50, 16:17:01 and 17:02:04, each during stick pushes or wire work
  near it. Its pin 1 (load) was loose.
- **The load line reading high under the Pi's pull-down: pin 1 shorted to
  pin 16 (3.3 V)**, opposite each other across the chip, after the pin 1
  repair. Every load pulse then pulled GPIO 23 against 3.3 V; driven low
  and high afterwards, its pad read 0 of 200 and 200 of 200, so it
  survived.
- **After clearing that, nothing registered while GPIO 23 drove its pad
  normally: the load wire was open past the pad.** Help registered at
  18:22:39, once the pin 1 to GPIO 23 connection was redone.
- **One input chattering whenever the panel is handled, and the inputs read
  after it disturbed less the further along: a flaky input.** In a tap
  test IR4.E changed 1,638 times, the inputs after it 282 down to 162, and
  those before it 0 to 50. Swing left, moved to IR4.F, was clean at once.
  Why its chatter spread along the chain was not measured.
- **Inputs held LOW at rest that nobody is pressing: the panel was upside
  down on the bench**, its own controls against it, from about 15:44 to
  15:53. Rest it on its back or its frame before reading it.
- **A continuity beep is not a connection that holds.** Forward and REAL
  ARM each passed the meter, and still read nothing or chattered until
  their wiring was worked on again.
- **The Pi did not come back from power disturbed with the board on it.**
  The power-on at 15:00:31, during the soldering, never answered in 9
  minutes and left nothing in the Pi's persistent journal; plugging the
  ribbon onto the running Pi at about 15:14 lost it again; plugged in
  first and then powered, at 15:24:46, it answered by 15:25:36. The board
  read 0.7 kOhm from 3.3 V to GND, so not a short. Why was not measured.
  **Connect the ribbon, then power the Pi; unplug the Pi before plugging
  the ribbon or soldering.** Repeated pulls also left the boot partition
  marked dirty (`Automatically removing dirty bit` at the next boot).
- **A "done" can come before the steps could have been done.** Twice a
  "done" came about 25 s after a list that needed 45 s (17:23, 18:23), so
  whether those steps fell in the window watched is not known.
  Mark the checker's time when asking, start with one control ("hold Help
  for 3 s") to prove the chain reads, and compare a silent window with the
  steps first. Name probe points as chip and pin ("IR2 pin 5"), never by
  the line's job alone.
- **The probes that found these**, all read-only and on the chain's own
  three pins: 48 bits instead of 40 (with SER grounded the extra 8 read 0
  only if the chain shifts, so on this panel it said less); the data pin
  under the Pi's pull-down and pull-up (driven or open); the load and clock
  lines under both pulls (a short to 3.3 V, or to each other); load held
  0, 0.1, 1 and 10 ms; and, in the checker's log, counting inputs that
  change within 20 ms of each other, which tells a board-wide glitch from a
  press. The scripts were scratch files, not in the repo.

## 13. SCREEN MODE: switch 6 drives the screen (D-079, BUILT 2026-11-22)

**Status: built and tested offscreen, and merged into `main` on
2026-11-22 (`6e7d171`): live at the station's next start, with no build
(`arm_station` is an egg-link to `src/`, Lessons). Run once, offscreen,
against a probe standing in for the panel and teleop. Never run with the
panel, and never tried by a child: every time and speed below is
ESTIMATED.** It overtakes s11's switch 6.

The user, 2026-11-21: things on the screen are "selectable in teh gui only
via mouse"; "the joysticks move the cursor around, and like open gripper
selects"; "i still want joystick controlled mouse... maybe one of the
joysticks is a mouse and another jumps between highlightable boxes"; "we
cant add any more buttons... lets change the functionality of the bottom
toggle switch, which initially froze panel input. lets make it instead
toggle screen mode (and when screen mode is on, maybe the arm is
frozen?)"; the jump "actually intuivite to use for kids"; and "i would
like the panel inputs to be able to cnotrol lunar lander as well". For
the panel's old off, the user picked THE SCREEN IS IN CHARGE.

### What each control does in SCREEN MODE

| Control | Does | `panel.yaml` |
|---|---|---|
| Switch 6 | Off: the arm frozen, and the panel on the screen. On: the panel flies the arm again (flipped 2026-12-02, below) | `screen_while: switch_6`, `wiring.flipped` |
| Far right stick | The pointer: slow at first, to stop on a small button, faster while held | `screen: pointer: j3` |
| Far left stick | Jump: the ring and the pointer to the next button that way | `jump: j1` |
| Middle stick | Scroll the list under the pointer, or else the page's | `scroll: j2` |
| Open gripper | Press what the ring is on; held, it drags (a slider) | `click: a4` |
| Close gripper | Back: shuts a box (its No or Cancel), else presses the page's BACK | `back: a2` |
| Help / Freeze | Help's freeze on or off, as always (since 2026-12-04, s23): the arm stays frozen while SCREEN MODE is on, and each press changes whether it stays frozen after | `always: big: halt` |
| Everything else | Nothing | |

The sticks are named as `panel.yaml` names them, and **its `wiring:` is
still October's (s12)**: until that is corrected, "far right" may be
another stick on the real panel. The MISSION LOG's SCREEN MODE ON names
the sticks by place, so correct the wiring before trying this.

### The arm while it is on

- **SCREEN MODE on freezes the arm**, through teleop's absolute
  `/arm_teleop/set_halted`, which the GUI publishes for the first time
  (`bridge.request_halted`); `/joy`'s STOP toggles, so it cannot say
  "frozen". Light E follows `/arm_teleop/halted`, so it comes on, and a Go
  home or a park under way stops as at a STOP (both from the code, not
  seen).
- **While it is on the arm stays frozen**: a teleop that reports itself
  let go (a new arm stack starts unfrozen; STOP pressed on screen with a
  mouse) is frozen again.
- **Off lets go of a freeze it made.** An arm already frozen as SCREEN
  MODE came on (by Help) stays frozen, and so does one Help froze during
  it: Help's own press toggles, so in SCREEN MODE it is kept out of
  `/joy` and the station decides (`ui/screen_mode.py`). Since 2026-12-04 a
  second Help there undoes the first, and a Help there lets go of a
  freeze from before it, as SCREEN MODE ends (s23).
- **A panel gone quiet in SCREEN MODE leaves the arm frozen**; STOP on
  the screen lets it go.
- **A stick held as SCREEN MODE goes off does nothing until it is let
  go**, as after any mode change (`gamepad.py`'s hold-off).

### The panel's off: THE SCREEN IS IN CHARGE

Switch 6 was the panel's off (s11). Its job went to the box on CONTROLS'
Startup switches page, behind the PIN and kept across restarts: checked,
the panel's switches 3-5 (as before), its sticks and buttons, and SCREEN
MODE are all ignored, its freeze never. Handing back lists SCREEN MODE
when the panel's is on, since the arm then freezes. Unchecked, the panel
counts whenever it is heard (`on_while: heard`).

### The lights

J is on in SCREEN MODE. The knobs' lights are on only while the panel
flies the arm. In SCREEN MODE a held button lights only if it does
something: Open, Close and Help. Help's light stays on while Help's
freeze is on, SCREEN MODE's own left out (s23, 2026-12-04).

### The ring, made for children

`control/screen_nav.py` decides, `ui/screen_pointer.py` draws and presses.
Each rule was found on the station's own pages offscreen, and a test holds
it:

- **One push, one button.** Held, the jump repeats after 0.6 s, then every
  0.4 s: 2.5 a second at most, under the 3 a second nothing here may flash
  at (s11).
- **"Right" is the next button in the same row**, not merely the nearest
  to the right. With nothing level, the nearest within 60 deg of the push:
  a button a little to the right and far below is "down" (the first try
  went there).
- **A push is read as meant.** A stick is four switches, and a push to
  the right often closes "up" as well: the direction is read 60 ms after
  the first switch closes, and brushing another once moving does not turn
  it.
- **The ring is on what OPEN will press**, the button under the pointer,
  whichever stick moved it: yellow with a dark edge, steady, never
  blinking.
- **Where it lands**, when SCREEN MODE comes on, a press or BACK changes
  the page, or a box opens or shuts: the page's main button (CHOOSE A
  MISSION, START MISSION, NEXT); on a page with a list, its chosen row or
  its first (it first landed on BACK, and a second press went straight
  back); else the button nearest the pointer that is not BACK, among those
  the new page brought where the old page was. On the splash it waits
  until there is something to press.
- **Something always answers**: a push with nowhere to go leans the ring
  that way and back, and so does BACK with nothing to go back to.
- **While a box is up**, only its buttons can be jumped to.
- **Never jumped to**: CONTROLS (its arm controls do nothing while the arm
  is frozen), Options and Hidden. The pointer still reaches them.
- **A banner**, "SCREEN MODE - the arm is frozen", sits at the bottom of
  each station window while it is on.

The walk a child takes, rendered offscreen with the seed missions: the
welcome page opens with the ring on CHOOSE A MISSION; OPEN, and the ring
is on the first mission; two pushes down, Build the Rocket; OPEN, and its
briefing opens with the ring on START MISSION.

### What it cannot reach

Only the station's own windows and the boxes they put up: it sends Qt
events to the station's own widgets. **Not RViz's 3D view** (another
program's window adopted into ours: our events do not reach it, and it is
drawn over our pointer), not other programs, and not a combo box's list.
The panel's pointer is drawn by the station; the desktop's mouse pointer
is a separate one. A real system mouse was weighed and left (D-079).

### The game

While Exploration Descent is open, SCREEN MODE gives it the panel and the
pointer waits: any stick leans, any stick pushed up fires, and OPEN held
fires too; on its start page OPEN is START and CLOSE is CLOSE GAME. The
station writes one line a panel message to the game's stdin and never
waits on it (`lander/launcher.py`'s `panel_line`). An OPEN already held as
the game takes over (the one that pressed PLAY) is not a press of START.
With SCREEN MODE off, the panel flies the arm and the game has only its
keys, mouse and fingers: D-034's reason for keeping the gamepad out.

### Evidence (2026-11-22, the OptiPlex, the branch's worktree)

- Tests: `test_screen_nav.py` 33, `test_screen_pointer.py` 22,
  `test_screen_mode.py` 14, `test_panel.py` 112, `test_startup_switches.py`
  171. The whole `arm_station` suite from the worktree: 3311 passed and 19
  failed, all 19 in `test_station_launcher.py`, `install is missing - run
  'colcon build' first` (the worktree was never built); that file run in
  the main checkout with the snap variables stripped: 92 passed. After
  `main` was merged into the branch (one conflict, `student_logs.yaml`),
  the suite again: 3339 passed, the same 19 failed.
- The station GUI from the branch, offscreen, on domain 97, its Gazebo
  twin switched off, with a probe in place of the panel and teleop, the
  two started together: the probe saw the station subscribe to
  `/station/panel/joy` 3.6 s later. Then, on the probe's clock from
  there: 3 s of the panel at rest sent nothing on `/arm_teleop/set_halted`;
  switch 6 on from 3.01 s, `true` heard at 3.03 s; switch 6 off from
  6.03 s, `false` heard at 6.04 s.
- A game started by the station's own launcher was sent 50 PANEL lines,
  each write accepted, and kept running with no traceback in its log.

### Not done, and not known

- Never run with the panel, or with teleop answering.
- **Correct `panel.yaml`'s `wiring:` first** (s12). Until then, worked
  out from its `wiring:` against s12's table, not run: switch 6 is read
  from IR4.A, which is SCREENS, so SCREEN MODE follows the SCREENS
  switch. The pointer moves with the head knob (IR5.E, IR5.F), the mode
  knob's right (IR5.G) and the REAL ARM switch (IR3.A); the ring with
  Swing left (IR4.F), the mode knob's left (IR4.G) and IR4.E, which s12
  says to leave unused; Go home (IR5.H) scrolls. A knob off its middle,
  or REAL ARM on, holds one of them moving. OPEN is Go to rest (IR3.D)
  and CLOSE is Help (IR3.B). The freeze, `big`, is read from IR2.H, which
  is Close gripper: Help does not freeze. Flying, out of SCREEN MODE, Help
  closes the jaws and Close gripper freezes.
- Every time and speed is ESTIMATED: watch children use it, and change
  them in `control/screen_nav.py`.
- The banner sits over the middle of the MISSION LOG's bottom line in the
  1600x1000 render: a long line goes under it.
- Not seen under X11 with RViz in the ARM VIEW, or across the trailer's
  two monitors.

### Lessons (2026-11-22)

Each starts with what was seen, for a later search by symptom.

- **A scroll that scrolls nothing, sent to a button in a list:** Qt 5 does
  not pass on a wheel event it did not make itself (`qapplication.cpp`,
  "Synthesized events shouldn't propagate"). Send it to the scroll area's
  viewport.
- **A viewport with `visibleRegion()` empty while it is plainly on
  screen:** its content covers it. "On screen" is the rectangle clipped by
  its parents (`screen_pointer.on_screen`).
- **BACK on a QMessageBox finishing with 0, not its No:**
  `escapeButton()` is only a button the code set; the box works out its
  own for ESC. Send ESC.
- **Offscreen, every window sits at the same place:** a press found by
  position went to the cameras window under the ops window. Press the
  ringed widget itself.
- **A ring restarted the moment its button vanished landed by chance** (a
  test that failed 5 of 6 combined runs): the press that hid it knew what
  the new page brought. Leave it to the page check.
- **Merged was live, and what it turned on was worked out after.** The
  fast-forward of `main` to `6e7d171` put SCREEN MODE into the desktop
  icon's next start with no build: every Python package here but
  `arm_interfaces` is an egg-link to `src/`
  (`install/arm_station/lib/python3.12/site-packages` holds
  `arm-station.egg-link`, written 2026-11-18 20:19 by a whole-workspace
  build with `symlink_install=True`). s12's table had been read early in
  the session; only after the merge was switch 6's pin in `panel.yaml`
  looked up in it, and found to be SCREENS ("Not done", above). Before
  merging into `main`, read what the change does on the station as it
  stands, wiring and all.
- **A stale map's effect told from one row.** Said to the user after the
  merge: a connected panel "would sit in SCREEN MODE with the arm frozen
  and the sticks driving the pointer". Switch 6's row had been read; the
  sticks' rows had not, and they put the pointer on the knobs and the
  REAL ARM switch (above). Read every row the change uses.
- **Evidence dated the day the session began.** This section first gave
  its build, evidence and lessons as 2026-11-21 (`901aa4b`). The session
  began before midnight, and every run in it was on 2026-11-22, by the
  transcript's and the commits' clocks. Date a finding by the clock that
  took it.

### Switch 6 flipped: SCREEN MODE is OFF (2026-12-02)

The user, 2026-12-02: "can we swtich swtich 6 from on to off funcitonarilty wise?". Switch 6 off is now SCREEN MODE, and on
flies the arm. **Built and tested offscreen; never run with the panel.**

- **One line does it**, `flipped: [switch_6]` in `panel.yaml`'s `wiring:`
  (`panel/wiring.py`): `panel_driver` says `switch_6` on in its message
  while the switch's input is open. Everything after the message is as it
  was, so what this section says of SCREEN MODE on holds with the switch
  now off: the freeze, the ring, light J, the MISSION LOG's SCREEN MODE ON
  and OFF, handing back. The MISSION LOG's words were turned round to match
  ("Turn the SCREEN MODE switch on to fly the arm again").
- **Nothing on the panel's Pi changed**: it sends raw bits, and switch 6's
  is the same bit, IR4.H.
- **A broken wire to switch 6 now reads SCREEN MODE**, its input open: the
  arm frozen, where before it read flying. And a panel heard with switch 6
  off freezes the arm at once, until the switch is turned on. (Both from
  the code and the tests, not seen.)
- **`wiring.flipped`** takes any button in `wiring.buttons` but switch 1
  (the Pi reads its wake pin itself). `test_panel.py` holds the flip
  (`test_switch_6_says_screen_mode_while_it_is_off`) and the refusals; its
  `joy()` helper holds switch 6 on unless a test passes `SCREEN`, so each
  test flies the arm unless it asks for SCREEN MODE. With the line taken
  out of a scratch copy, 73 of the file's 145 tests failed.
- **Live** at the station's next start: `arm_station` is a copy here, and
  that start builds it (D-081) before `run_station.sh` starts
  `panel_driver`. A `panel_keeper` still running old code ignores the new
  key; it reads only switches 1 and 2.

## 14. The panel on a Pi 3 B+, measured again (EMPIRICAL, 2026-12-01)

On 2026-12-01 the user brought the panel to the OptiPlex on its direct
cable (`eno1`), and a session read it over SSH while the user, at the
panel, worked each control. Read only: a scratch copy of
`scripts/panel_input_check.py` (the ADC on bus 3, the load line held
0.2 ms) and short probes, all piped in. Nothing was installed or changed
on the Pi, but for one `sudo halt` (the wake test, below). Times are the
OptiPlex's clock.

### The board and the cable

- **A Raspberry Pi 3 Model B+ Rev 1.4** (`/proc/device-tree/model`), MAC
  `b8:27:eb:a1:af:ae`, running the same SD card: the same SSH host key and
  hostname, `raspberrypi`. The Pi 1 B+ of sections 9 and 12 is no longer
  in the panel.
- It took its fallback address, `192.168.0.73`, on the direct cable.
  The OptiPlex's key login was refused; `pi`/`raspberry` works, through
  `demo-laptop.md` s7's askpass helper, and `pi` has passwordless sudo.
- The checker read the chain about 2,010 times a second (the Pi 1, 1,261).
- **`panel-direct` is up on the OptiPlex** (the user's approval, pasted),
  the command in "The panel's cable", s11. Before it, NetworkManager's own
  DHCP profile for `eno1` timed out every 45 s, and when it stopped
  trying it took the link-local address down too, so `demo-laptop.md`
  s5's `ff02::1` way in worked only while it was still trying. At 13:57
  the USB adapter that carries the Archer had no link.

### The map

In `panel.yaml` since this section, and held by `test_panel.py`. Found by
the order of one press test (thirteen groups, about 2 s between steps), and
the Tilt and turn stick again one direction at a time. Every control was
seen once; the gripper's two buttons came 72 s after the step before them.

| Control | `panel.yaml` name | Input |
|---|---|---|
| Help / Freeze | `big` | IR3.E |
| Forward / Backward | `forward` / `backward` | IR1.H / IR1.E |
| Open / Close gripper | `a4` / `a2` | IR1.F / IR1.G |
| Swing left / right | `a3` / `a1` | IR4.G / IR4.F |
| Go home / Go to rest / Switch joint | `square_3` / `square_2` / `square_1` | IR3.G / IR3.F / IR3.H |
| SCREENS, CAMERA FEED, LIGHTS, REAL ARM, SCREEN MODE | `switch_2` to `switch_6` | IR5.H, IR5.E, IR5.G, IR5.F, IR4.H; **since 2026-12-04 IR5.G, IR5.E, IR4.H, IR5.F, IR5.H** (s21) |
| Head knob left / right | `head` | IR5.B / IR5.C; the middle reads neither |
| Mode knob left / right | `mode` | IR5.A / IR5.D |
| Gripper-spin knob | `knob` | IR1.B and IR1.C (below) |
| Move stick up / right / down / left | `j3` | IR4.D / A / C / B |
| Aim stick up / right / down / left | `j2` | IR2.C / B / D / A |
| Tilt and turn up / right / down / left | `j1` | IR3.D / A / C / B |
| Sliders: Volume / Arm speed / Flashlight | `pot_1` / `pot_2` / `pot_3` | A2 / A0 / A1 |

Free: IR1.A, IR1.D, IR2.E-H, and IR4.E (s12 says to leave it unused). The
switches read LOW when on, like the buttons (the user, with all five on
and all five LOW). Every free input read high at rest; section 9's spare
chip read LOW.

**Tilt and turn's down did not show in the press test** and did when tried
alone, after its plug had been worked on (the fault, below).

### The sliders

- **Wired top to bottom.** Each read 2.75-2.79 V at its bottom and -0.26
  to -0.29 V at its top while being moved; with all three resting at the
  top, -0.13 to -0.21 V. `panel.yaml` gives each slider its ends (2700
  and -100 mV, a little inside those) and `panel/wiring.py` scales between
  them, so the slider's top is 1 whichever way round it is wired. **Since
  2026-12-01's "Volume and Flashlight", below: 2600 and 0 mV.**
- **Offset from the ADC's ground by about 0.28 V**, not traced: an input
  reading below 0 V is below the ADS1115's own ground. The check to make,
  Pi on, DC volts: black on the Pi's GND (pin 6), red on the ADC board's
  GND pin. Section 11's "ground check" is the same question.
- **Not connected at first.** Until 14:23 all three read 2.77 V together,
  flat whatever was moved, after rising together from 2.4-2.6 V in the
  first second of each run; the unused A3 read about 0.62 V. The user
  worked on their wiring, and from 14:23:30 each read its own.
- **The first ADC read failed in four of the day's six recordings**,
  `[Errno 6] No such device or address`, and the next read worked; the
  other two recordings and three short probes had no failure. The day's
  first probe made one read, which failed, and stopped there. Why is not
  known. The sender keeps a slider's last value over a failed read.

### The knob

Each click flips both of its inputs (at rest both high or both low), so
two steps a click. Turned clockwise, IR1.B changed before IR1.C at all 5
clicks; counter-clockwise, IR1.C first, 6 changes for the 5 clicks asked.
`panel.yaml` puts `a` on IR1.C and `b` on IR1.B with `clockwise: up`,
which `panel_sender.py`'s step table counts up: `test_panel.py` feeds the
sender's own counter the order seen.

### Switch 1 on the wake pin

- Wired by the user from pin 5 (GPIO 3, SCL) to GND. `raspi-gpio get 3`
  read 1 open and 0 closed, each way once.
- **Halt and wake work on this Pi.** `sudo -n halt` at 16:07:49; no answer
  to ping from 16:07:55; the user closed the switch once the green light
  had stopped. The kernel had been up 30.8 s at 16:08:52, so it started at
  about 16:08:21, and the Pi answered ping at 16:08:48. `dtparam=i2c_arm=on`
  is still in `config.txt` (GPIO 3 reads `func=SCL1`), and the wake works
  anyway.
- Not done: `panel_sender.py` reading it (`--wake-pin 3`) and the rest of
  switch 1's off (s11); its service is still not installed (D-048).

### The fault: the board flexing (NOT FIXED at the end of the day)

- **What it looks like:** every input from the ninth bit on reads pressed,
  all at once: IR5's own eight read right and nothing after them, which
  is IR5's serial input (pin 10) reading 0. 36 inputs LOW with the
  switches on.
- **When:** it held from 14:33:17 to about 15:16, but for a few seconds
  around 15:05:39 and 15:11:21-37 while the user worked on it; then it
  came and went: out at 15:17:20 when the Tilt and turn stick's plug was
  put back, in at 15:18:38 with it still in.
- **What sets it off**, with a recorder running: moving the Tilt and turn
  stick's connections (single reads out, 15:40:37-43), the Aim stick's
  (out over and over, 15:43:43-49), and flexing the board (out 15:46:30
  to 15:46:36). Moving the sticks themselves read only their own
  directions. **Wiggling the sticks' shared ground alone changed nothing.**
  A reboot of the Pi did not clear it.
- **Meter, Pi off:** 3.3 V to GND silent; IR5's pin 10 to GND, and many
  inputs to GND, a chirp (the meter charging the board through the
  pull-ups); IR1's pin 10 to GND a beep (the diagram grounds the chain's
  far end); IR1's pin 9 to GND a chirp. A beep from IR1's pin 9 to pin
  10, measured earlier, is not explained: with pin 10 on ground it would
  hold IR1's output low, and IR1's inputs read right.
- **Suspects, in order:** a chip lifting in its socket (IR4, IR5); the
  wire from IR4's pin 9 to IR5's pin 10 and its joints; IR4's pins 1
  (load), 2 (clock), 8 (GND), 15 (clock inhibit) and 16 (3.3 V).
- **Also seen: single garbled reads**, an input flipping for one read
  and back: 69 in the first recording's 30 minutes, 65 of them in its
  first 11 while the panel was being worked, 4 in the 18 after. Each is a
  one-read blip the station would take as a tap. Told to the user first
  as "about 12 in 650,000", from a 90 s stretch of the list counted by
  eye; counted from the whole log for this section.

### Turned over, with a recorder running (16:37)

The user turned the panel over with the checker recording (a scratch copy,
bus 3, about 2,000 reads a second). Before and after: the five switches
on, nothing else, the sliders at their top. Nothing stayed wrong; two
glitches on the way, on the recorder's clock:

- **48.654 s: all 40 inputs LOW**, IR5's own A to D as well. The reads
  stayed so until the loop stood still for 0.87 s (the heartbeat's
  longest gap, 866.7 ms), about 40 ms later, in a slider read that then
  failed, `[Errno 6] No such device or address`. The next read, 49.564 s,
  was right. So all LOW for at least 40 ms and at most about 0.9 s.
- **52.647 s: one garbled stretch of about 4 ms**, IR5.A to D and IR4.D
  LOW and IR4.H high, then right again. The sender's 20 ms debounce
  (`DEBOUNCE_S`) would have dropped it; the 40 ms above it would not.
- **Not the board-flex fault above**, where IR5's own eight read right.
  Here the ADC, on wires of its own (GPIO 20 and 21), dropped at the same
  read, and the logic and the ADC share only the Pi's 3.3 V and ground
  (s12, "How it is powered"): a loose 3.3 V or ground wire from the Pi is
  suspected. Inferred from the pattern; nothing was measured.
- **The station would take that read as every button pressed**, Go home,
  Go to rest and Help / Freeze among them, and any switch that was off as
  on: neither `panel_sender.py` nor `PanelReader.joy` (`panel/wiring.py`)
  sets aside a read with all 40 LOW (read from the code). The sticks,
  both directions of each down, read 0, and the 3-way knobs, both ends
  down, no position. **Since 2026-12-02** `panel_driver` drops such a
  read and logs it (s19).

### SCREEN MODE on the Operations window (2026-12-01)

The first time SCREEN MODE ran with the panel (s13 had run it offscreen
only): **on the Operations window the ring, the pointer and the banner did
not show, the panel's sticks seemed to do nothing, and the mouse could
click nothing**; on the cameras window the banner showed. With switch 6
off the mouse worked at once.

- **Why.** Each station window gets an overlay that draws the ring, the
  pointer and the banner (`ui/screen_pointer.py`'s `_Overlay`), a child
  widget the size of the window, with `WA_TranslucentBackground`. The
  Operations window holds RViz's window, so Qt builds it of native X
  windows, and the overlay laid over them is made native too:
  `xwininfo` found it, `0xa0004e`, a 32-bit X window the size of the
  page, mapped while SCREEN MODE was on. X gives every click inside a
  window to that window, so the page got none; Qt's
  `WA_TransparentForMouseEvents`, which every offscreen test relied on,
  acts only inside Qt. The cameras window has no X children (`xwininfo
  -children`: 0), so its overlay is a plain widget, and works.
- **The fix.** The overlay is no longer translucent, and is masked to
  where it draws: the ring's band, the pointer and the banner, with their
  edges (`_Overlay.shape()`, kept up to date as they move). Where a native
  window has no mask there is nothing of it, so X sends every other click
  to the page.
- **Seen on this display, not yet on the station.** A test window shown
  for 3 s on the OptiPlex's screen, two buttons, B made native first as
  RViz makes the page, with the station's `ScreenPointer` on it:
  `main`'s overlay was 32-bit with no shape, and `xwd` read the whole
  window as one colour, black; the fixed one is 24-bit with a shape
  (`Window shape extents: 580x260+0+28` in a 700x300 window), and `xwd`
  shows the yellow ring round A, the pointer, the banner, and B as it is.
  Clicks were not tried there: nothing here can click on this display.
- **The black window at the start.** The Operations window showed black
  for two to three minutes after the station opened with switch 6 on, and
  `xwd` read it as one colour, black (16:48), as it reads `main`'s overlay
  in the test window. Very likely the same overlay; not shown, as the
  page then showed through that overlay once the panel had dropped and
  come back.
- Held by `test_screen_pointer.py`: the mask holds the ring, the pointer
  and the banner and leaves out the ringed button's inside, another
  button and four fifths of the window, with a native child and without;
  and the overlay is not translucent. On a copy with `main`'s
  `screen_pointer.py` all three failed.

### Volume and Flashlight (2026-12-01)

The user, flying the screen arm from the panel: "can we deal with sliders
(like zeroing at stops and stuff)". Only Arm speed did anything, as its
three bands; Volume and Flashlight were read and published and used by
nothing (s2's table had them planned).

- **Each moves its on-screen slider in CONTROLS** (`panel.yaml`'s new
  `levels:`), by that slider's own `set_level`, as a finger on it does:
  so the Volume slider's level is kept across restarts as it always was,
  and the Flashlight's reaches the real light only while the real arm is
  flown (D-056).
- **Only a move counts.** A slider's level goes to the station once it has
  moved 2% (`LEVEL_STEP`, a choice) or reached an end, so a finger on the
  on-screen slider is not undone by the ADC's noise while the panel's sits
  still. When the panel is first heard, and heard again after going quiet,
  all its sliders say where they are.
- **Not in SCREEN MODE**, as s13's table has it ("Everything else:
  Nothing"), and not while THE SCREEN IS IN CHARGE.
- **The stops.** Each slider's ends in `panel.yaml` moved from 2700 and
  -100 mV to 2600 and 0 mV: at least 130 mV inside what was read at the stops
  this afternoon (above), where the old ends were 30-110 mV inside. Past an
  end the level is held at 0 or 1, so each stop is exactly off and full
  with that much drift in the ADC's ground offset. Arm speed's bands move
  with them. Not re-measured: the user was asked for a sweep of each
  slider stop to stop, and none came in that session.
- **A slider the Pi has not read yet is not at its bottom.** The reader
  used to fill a slider it had no reading for with 0, which would now turn
  the volume or the flashlight off; it is NaN on `/station/panel/joy` until
  the first reading, and nothing is sent for it. The first ADC read failed
  in 4 of this day's 6 recordings (above).

Held by `test_panel.py`; on a copy with `main`'s `gamepad.py`, `wiring.py`,
`gamepad_input.py` and `panel.yaml`, all 13 of the new and changed slider
tests chosen by `-k "slider or levels or small_move or each_stop"` that
need the change failed, and the 5 older ones passed. Not yet tried on the
panel.

### The mode knob's right: Assisted (2026-12-01)

The user, flying the screen arm from the panel: "knob does not turn on
assisted mode". It did nothing: `panel.yaml` mapped the right of the mode
knob in no mode. Now it asks for `ASSIST` (`mode ASSIST`, which the GUI
asks as its CONTROLS list does) from Point the head and from One joint,
and `panel.yaml` has an `ASSIST` mode, the on-screen controls' own
(`schemes/default.yaml`) as the F310's are:

| Control | In Assisted |
|---|---|
| Move stick, far right | Local move |
| Forward / Backward | Forward and back (`assist_along`), while held |
| Open / Close gripper | The jaws, while held |
| Swing left / right | The previous / next waypoint |
| Go home, Go to rest, Help / Freeze, the speed slider | As in the other modes |
| Mode knob | Middle: Point the head; left: One joint |
| Aim, Tilt and turn, Switch joint, the head knob, the gripper-spin knob | Nothing |

Held by `test_panel.py`: on a copy with the old `panel.yaml`, 12 of the 16
tests chosen by `-k "mode_knob or assisted or layout_loads"` failed. Not
yet tried on the panel.

### Switch 2 on the OptiPlex, through `panel_keeper` (2026-12-01)

The first run of s11's switch 2 on the station computer, the enclosure
unplugged (the user: expected, not a fault), so no plug answered.

- **Off, with the station opened from the icon.** The user turned SCREENS
  off and the SHUT DOWN page came up. The arm and the camera Pi read
  "Already off"; the lights' node asked its plug off from 19:40:31 and was
  never answered, so the page ended at COULD NOT SHUT DOWN with BACK TO THE
  STATION, FORCE SHUT DOWN and CLOSE ANYWAY. The station then closed. How
  CLOSE ANYWAY was pressed was not asked. With a plug that answers, SHUT
  DOWN closes by itself (D-025).
- **The user: "there is no way to accept the prompt from panel".** SCREEN
  MODE (switch 6) is the way, with nothing turned off on the shutdown page:
  it is a page of buttons in the station's own windows.
- **`panel_keeper`, run by hand** as a transient user service, so that it
  had the desktop's environment and not the VS Code shell's (s4's snap
  trap), and so that stopping it would not stop the station it started:
  `systemd-run --user --unit=arm-panel-keeper-test -p KillMode=process scripts/run_panel_keeper.sh`.
  Started 19:51:59; it waited out its two minutes for the Fast DDS
  profile's address (`192.168.0.220`, on the Archer's adapter, which was
  down) and connected at 19:54:01. It found switch 2 on, ran
  `monitors.sh on` (it failed: `ddcutil` is not installed here) and then
  `run_station.sh`, which printed `the control panel is panel_keeper's`
  and started no `panel_driver` of its own. The windows were up when a
  check began after that, 17 s into the check (the delay from the switch
  was not timed).
- **Off and on again**: switch 2 off, SHUT DOWN, the station closed, and
  `monitors_off` ran at 20:03:57 (failed the same way, the monitors left
  on); switch 2 on at 20:04:30, `monitors_on` and the station again, its
  windows up 22 s into a check begun after. The user: "station was off and
  on properly with switch 2".
- **The standing arm's box could not be reached from the panel.** The
  user turned SCREENS off "with the arm still coming on": "i couldnt high
  a certain force off box (the once generated because the arm is still
  booting on)". An arm switching on is not known to be resting, so switch
  2 put up "The arm is still standing" (D-072, `ui/startup_link.py`), and
  that box is the station's one that is **not modal**, so that GO TO REST
  POSE can still be pressed under it. SCREEN MODE looked only in the
  station's windows and in a modal box: the box's buttons were in reach,
  as children of the Operations window, but the ring was drawn on the page
  under the box, and Back could not shut it. **Fixed**
  (`ui/screen_pointer.py`): that box counts as a modal one while it is
  up, with an overlay of its own, the ring on its buttons, and Back
  pressing its WAIT. Held by two tests in `test_screen_pointer.py`; on a
  copy with the old rule both failed, the other 25 passing. Not yet tried
  on the panel. It was first taken for the PIN box, and the user said
  which it was.
- **SHUT DOWN ANYWAY, and FORCE SHUT DOWN, ask for the PIN** (D-072,
  D-051), which `pin_dialog.py` takes as typed text in a `QLineEdit`: no
  stick can fill it, so from the panel alone a standing arm's SHUT DOWN
  waits for the arm (an arm whose switching on fails goes OFF, and the
  station then shuts down by itself). Without FORCE, the switch's SHUT
  DOWN waits for whatever is busy and goes on by itself. A keypad the
  sticks can press is the user's to decide.

### Volume in SCREEN MODE (2026-12-01)

The user: "can we make volume slider on panel work regardless if panel is
toggled on or off at 6". `panel.yaml`'s new `screen_levels: [volume]`
names the `levels:` targets that move in SCREEN MODE too
(`control/gamepad.py`); the Flashlight's slider still waits until switch
6 is off, and catches up on the message after. Ignored (THE SCREEN IS IN
CHARGE), neither moves, as before. Held by `test_panel.py`: on a copy
without the `screen_levels` line, exactly the two new tests failed (the
copy's 8 errors were the same unbroken and broken). Not yet tried on the
panel.

### Switch 1: the sender at the Pi's boot (2026-12-01)

The user gave the OK to change the panel's Pi, and asked for switch 1 to
be set up. The teammate's own scripts in `~pi` are untouched.

- **On the Pi**: `scripts/panel_sender.py` copied to
  `/home/pi/arm_panel/`, `scripts/panel-sender.service` to
  `/etc/systemd/system/`, enabled and started (md5 of both checked against
  the repo). Its flags: `--port 9200 --wake-pin 3 --i2c-bus 3 --wake-mac
  54:bf:64:7e:ef:88 --halt`. **Not `--outputs 24 --boot-light 0`**: those
  name s11's planned 595 pins (GPIO 17, 27, 22, 18), not checked against
  the rewired board, so the Pi drives no light. `dtparam=i2c_arm=on` was
  left in `/boot/config.txt`: the sender sets GPIO 3 as an input itself,
  and the halt and wake test passed with it on (s14, "Switch 1 on the wake
  pin"). `~/panel_stay_on` is there, so the Pi never halts by itself
  until it is removed.
- **It read switch 1 as on** (`switch 1 on GPIO 3: on`, level 0) at its
  first start, as the switch stood.
- **Its first Wake-on-LAN failed**, on the direct cable, where the Pi has
  no default route (`ip route` holds only `192.168.0.0/24 dev eth0`):

  ```
  wake-on-LAN not sent: [Errno 101] Network is unreachable
  ```

  The packet went only to `255.255.255.255`. Now `send_wake` sends to
  every broadcast address `ip -4 -o addr` lists, then to
  `255.255.255.255`, and fails only if none takes it; the restarted
  service logged `wake-on-LAN sent to 54:bf:64:7e:ef:88 by 192.168.0.255`.
  That the OptiPlex wakes to it has not been tried.
- **On the OptiPlex**: `panel_keeper`'s autostart is installed
  (`~/.config/autostart/arm-panel-keeper.desktop`), so it starts at the
  next login. `CanPowerOff` answers `s "yes"`, from the session's shell
  and from a user service (`systemd-run --user --wait --pipe busctl call
  ... CanPowerOff`), which is where `panel_keeper` runs. NetworkManager's
  `panel-direct` connection on `eno1` already has `wake-on-lan` `magic`,
  and `eno1`'s `power/wakeup` is `enabled`; the user's `sudo ethtool
  eno1` printed `Supports Wake-on: pumbg` and `Wake-on: g`. Not read: the
  BIOS's Wake-on-LAN and deep sleep settings. **Automatic login was
  off** (`/etc/gdm3/custom.conf`, its two lines commented out), so woken
  by the Pi the OptiPlex would have stopped at the login screen. The
  user turned it on with `sudo` (`AutomaticLoginEnable = true`,
  `AutomaticLogin = orbitalreach`, lines 10 and 11); not yet seen at a
  boot.
- **Switch 1 end to end**: next section.

### Switch 1 end to end (2026-12-01, 20:53 to 21:02)

The user turned switch 1 off, then on. The Pi has no clock of its own (its
journal reads February 2022), so its times below are its uptime, mapped to
the OptiPlex's clock by `/proc/uptime` read over SSH (to within 0.7 s).

- **Off worked.** The OptiPlex powered off at 20:53:27
  (`systemd-logind: The system will power off now!`, and no power-key
  line). The keeper's own log was in `/tmp`, emptied at the next boot, so
  its `power_off` line was not read; its transient unit was stopped by the
  power-off at 20:53:28. How the station's SHUT DOWN ended was not asked.
  The Pi then halted itself: `switch 1 is off and the station has gone:
  halting`.
- **One more Pi boot, with switch 1 reading off** (`switch 1 on GPIO 3:
  off`), halted 20 s later by the rule for nobody connecting. What woke it
  was not asked.
- **On: the Pi booted at 20:57:27 with switch 1 on, and its cable had no
  link for 2 minutes**: `eth0: waiting for carrier` until 20:59:38. With
  no link it had no address, and every wake packet failed, 17 of them:

  ```
  wake-on-LAN not sent: [Errno 101] Network is unreachable
  ```

  The link came at 20:59:38 and dropped four times in the next 32 s
  (very likely the OptiPlex's firmware and then its kernel resetting the
  port, inferred). Each drop restarted dhcpcd's wait, so the fallback
  address was chosen three times and in use only at 21:00:21 (`using
  static address 192.168.0.73/24`), and the first packet went at
  21:00:29, `by 192.168.0.255`.
- **The OptiPlex woke before any packet went.** Its first journal line is
  21:00:02 and `eno1: NIC Link is Up` 21:00:10; the Pi's link at 20:59:38
  is very likely its firmware starting. So something else switched it on,
  its power button, as the instructions said after about two minutes
  (the user, asked afterwards).
- **So with the OptiPlex off, `eno1` had no power**: a port armed for
  Wake-on-LAN keeps its link. `Wake-on: g` and NetworkManager's `magic`
  are the operating system's half; whether the port is powered while off
  is the BIOS's (on a Dell, its Wake on LAN and Deep Sleep Control
  settings: not read here, inferred). The check after a change: the Pi's
  `dhcpcd ... eth0: carrier acquired` while the OptiPlex is off, or the
  port's light.
- **The BIOS, read and changed from Linux (21:12).** The OptiPlex's BIOS
  settings are files under
  `/sys/class/firmware-attributes/dell-wmi-sysman/attributes/`, each
  `current_value` readable by root only, and no BIOS admin password is
  set (`authentication/Admin/is_enabled` 0). The user, with `sudo`, read
  `WakeOnLan=Disabled`, `DeepSleepCtrl=S4AndS5` and `EmbNic1=Enabled`,
  then wrote `LanOnly` and `Disabled` into the first two;
  `pending_reboot` read 1, so they apply at the next boot. To read them:

  ```bash
  sudo sh -c 'cd /sys/class/firmware-attributes/dell-wmi-sysman/attributes; for a in WakeOnLan DeepSleepCtrl EmbNic1; do echo "$a=$(cat $a/current_value)"; done'
  ```

  **Then switch 1 worked both ways.** The OptiPlex was restarted (up at
  21:14:46; `pending_reboot`, which any user can read, said 0 after), and
  the user turned switch 1 off and on: `The system will power off now!`
  at 21:18:39, and the next boot's first journal line at 21:20:33. The
  user: "key (switch 1) was able to shut down and turn back on optiplex!"
  Not read: the settings after the restart, and the Pi's side (its link
  while the OptiPlex was off, and which wake packet went).
- **Automatic login worked**: 21:00:07, `gdm-autologin ... session opened
  for user orbitalreach`, with `gkr-pam: couldn't unlock the login
  keyring` (no password at an automatic login: anything that wants the
  keyring will ask for it).
- **The keeper, from its autostart, connected at 21:02:11**, two minutes
  after the login: its wait for the Fast DDS profile's address, with the
  Archer's adapter unplugged. It found switch 2 on, ran `monitors.sh on`
  (no `ddcutil`) and `run_station.sh`, which built the workspace first
  (`src/` had changed); the station's nodes started at 21:02:19 and RViz
  at 21:02:46.

### Switch 2 slow after a boot: the keeper's wait for the Archer (2026-12-01)

The user: "when i flip switch 2, it takes FOREVER to turn the station back
on". The boot of 21:20, on the OptiPlex's clock:

| Time | What |
|---|---|
| 21:20:38 | automatic login |
| 21:20:40 | `panel_keeper`'s autostart launched (its `ps` start time) |
| 21:22:43 | the keeper's first log lines: the panel connected, switch 2 on, `monitors_on` and `start_station` |
| 21:22:44 | `arm_power` started; `station` at 21:23:05, `rviz2` at 21:23:09 |

- **The two minutes are `run_panel_keeper.sh`'s wait** for the Fast DDS
  profile's address, `192.168.0.220`: 60 tries 2 s apart, then on
  regardless. That address is on the Archer's USB adapter,
  `enx00e06c0a2cbd`, which was there and `NO-CARRIER` (`ip -br link`, read
  once the station was up): no cable to a powered Archer. While it waits nothing reads the
  panel, so switch 2 does nothing. The 21:00 boot waited the same (the
  keeper connected at 21:02:11, above) and built the workspace after.
- Which flip the user timed was not asked; the keeper's log held no
  `monitors_off` from 21:22:43 to 21:24, when it was read.
- **Not tried with the Archer cabled**: the user cannot for a while.
- ~~**What was done instead (21:31):** `ARM_DDS_PROFILE` commented out in
  the OptiPlex's `ros.env`~~ **Undone before 21:37**: the user wanted
  nothing to test or put back later. `ros.env` is back as it was
  (`cmp`-identical to its backup, which is gone).
- **The fix: the wait stops once the address cannot come**
  (`run_panel_keeper.sh`). The address there: no wait, as before. Not
  there: it waits only while the boot is under 30 s old or an Ethernet
  device is still being set up (`nmcli -t -f TYPE,STATE device` says
  `ethernet:connecting`), two minutes at most as before; otherwise it goes
  on at once, without the profile. Why 30 s: in the six boots of
  2026-11-20 to 12-01 whose wired link came within a minute, all on the
  onboard port (`eno1`), its first `carrier: link connected` came 6.2 to
  7.5 s after the boot's first journal line, and 21.3 s once (2026-11-23). On tonight's
  boots the login came at 4.0 to 5.3 s, so with the Archer's cable out the
  keeper should start about 25 s after the login, not 2 minutes (expected,
  not yet seen). **NetworkManager's own
  `startup complete` is not enough**: on 2026-11-23 it came at 10:35:03
  and `eno1`'s link at 10:35:15.
- **Run with this machine's state** (the block cut from the script,
  `env -i`, the real `station_env.sh`, `nmcli` and `/proc/uptime`, uptime
  1340 s, the profile named and its address absent): it slept 0 times and
  ended in 0.06 s. Not yet seen at a boot.
- **Held by `test_startup_switches.py`**, which runs the script's own
  block with `station_env.sh`, `nmcli` and the uptime stood in for: 8
  cases. On a copy with the old script all 8 failed, but at the helper's
  own precondition (no `/proc/uptime` in the block), so that copy proved
  nothing; on a copy of the new script with its `*) break ;;` removed, the
  4 "does not wait" cases failed (`assert 60 == 0`) and the other 4
  passed; with `-ge 30` made `-ge 0`, or the `ethernet:connecting` line
  removed, exactly the one case each guards failed.
- **What it cannot know:** the USB adapter's link time at a boot (no boot
  since it came, 2026-11-30, began with it cabled), nor the Archer's when
  it powers on with the OptiPlex. If either is later than 30 s, that session
  runs without the profile: it works (below), and the camera Pi's traffic
  may use the Wi-Fi as well until the next start.

**A station started without the router.** Read from `station_env.sh` and
`camera-pipeline.md` s9, but for the mix, measured below.

- The profile is applied only if its address is on the machine when
  `station_env.sh` is sourced. Without it there is no profile: ROS uses
  every interface, Wi-Fi and Tailscale included, and the station's nodes
  hear each other as before (s9). The station of 21:22 ran so:
  `panel_keeper`, `station` and `rviz2` had no
  `FASTRTPS_DEFAULT_PROFILES_FILE` in their environment
  (`/proc/<pid>/environ`, 21:27).
- The camera Pi's DDS traffic may then come over the home Wi-Fi too: about
  a third of the bytes did in s9's test (2026-09-28, about 1 MB/s, no
  cameras). With the cameras on, not measured.
- The router coming up later changes nothing for nodes already running:
  each keeps what it started with. `run_station.sh` sources
  `station_env.sh` itself, so a station started after the address came
  (switch 2 off and on) would have the profile and the keeper, started
  before, none.
- **That mix works while the address is there** (measured on this
  OptiPlex, 21:37, domain 97, a talker at 10 Hz for 8 s and a listener
  started 2 s before it; the profile a copy of `fastdds.xml` with
  `192.168.0.221`, `panel-direct`'s address on `eno1`, in place of
  `.220`):

  | Listener | Talker | Heard of 80 |
  |---|---|---|
  | no profile | no profile | 79 |
  | profile | profile | 79 |
  | no profile | profile | 79 |
  | profile | no profile | 79 |
  | no profile | profile naming an absent address (`.220`) | 0, and `All whitelist interfaces were filtered out` |

  The last row is the control: the probe can fail. Not measured with
  `.220` itself on the USB adapter, nor with the camera Pi.
- The other way round, the router lost while a station with the profile
  runs, is D-080 (`camera-pipeline.md` s9): its nodes very likely stop
  hearing each other until the address is back.

### Switch 2's loading screen (2026-12-01)

**Since 2026-12-02 (s16, D-085)** the keeper puts this loading screen up
itself once switch 1 is on, and `run_station.sh --splash` takes that one
over rather than start its own. Started any other way, as below.

The user: "when i flip switch 2, it takes FOREVER ... could we at least
launch like the loading screen so there is some indication the switch
actually did what it was supposed to?" The station's windows show their
splash (ARM STATION, PLEASE WAIT, Loading Program...) from the moment they
open, but `run_station.sh` opens them last: after `install_sync.py` (a
build, whenever `src/` has changed), the power nodes, and the control stack
with its `sleep 20`. On the boot of 21:20 that was 22 s from the keeper's
`start_station` to the `station` process (the table above), and more with
a build. Until then the screens showed the desktop.

**What was built.** `panel_keeper` now starts `run_station.sh --splash`
(`keeper.station_command`). With `--splash` the script's first act, before
ROS is sourced or anything built, is `arm_station/ui/early_splash.py`, run
from `src/` by `PYTHONPATH`: the station's own `SplashScreen`, in a window
maximized on every monitor, as the station's are. It goes:

- **once the station's windows are up**: `station_app` ends it
  (`early_splash.hand_over`), by the PID in `ARM_STATION_SPLASH_PID`, 1 s
  after every station window is first on the screen, or 10 s after the
  first look, whichever is sooner. Both numbers CHOSEN, not measured. The
  PID is signalled only while its command line is still the splash's;
- **with `run_station.sh`**: `end_splash` is the first step of `cleanup()`
  and of `hold_window()` (so a failed start's reason is never under it),
  and the splash looks every 0.5 s whether the script that started it has
  gone (its parent PID changes), and ends itself if so;
- **15 s after a process named `station` appears**, whatever else
  happens. `arm_station` is installed here as a copy (the build of
  21:54:56, `log/build_2026-12-01_21-54-56`, had `symlink_install=False`
  for it, read in its `logger_all.log`), so a build that
  could not finish leaves a station from before `hand_over`, which would
  never end it, and it would stand over (or under) that station all
  session. 15 s is CHOSEN.

The desktop icon does not pass `--splash`: its terminal window is its sign.
`--check` never starts it.

**Evidence, all offscreen, none on the monitors yet.**

- `test_early_splash.py`, 23 tests: the window is the station's splash,
  one per monitor left to right; `hand_over`'s timing on a fake clock; the
  PID check against a fake `/proc` (an unset, empty or garbage variable, a
  shell whose arguments only mention the module, another program, no such
  process: none signalled); the keeper's command; and `run_station.sh`'s
  own block and `end_splash`, cut from the script and run as real
  processes: the splash comes up from `src/` and says so in its log,
  `end_splash` ends it, it ends itself once its script has exited, and
  `end_splash` leaves a `sleep` that holds the PID alone. And the whole
  script with no ROS (`die` before the trap is set): its log never says
  its script had gone, so `hold_window` took it down rather than its own
  watch.
- **Negative controls**, each on a scratch copy with the siblings linked,
  the unbroken copy run first (20, then 23 passed): `end_splash` taken out
  of `hold_window`; the parent check out of the watch (twice, once per
  version of the watch); `is_splash` always true; `end_splash`'s
  command-line check out; `--splash` out of the keeper's command; the
  hand-over out of `station_app`; the 1 s settle made 0; the 15 s
  fallback out; a zombie counted as a station. Each failed its own test
  and no other.
- `test_station_launcher.py`'s two harnesses that cut `cleanup()` and
  `hold_window()` out of the script now cut `end_splash` too: before that
  the reaping test failed (`the reaper was killed before it finished`), as
  `cleanup()` called a function its cut-down script did not have
  (inferred; cutting it too made it pass).
- The whole `arm_station` suite from the branch's worktree, `install/`
  linked from `~/arm_ws`, domain 97, on the code as committed: 3713
  passed.
- A `grab()` of the window, offscreen at 960x540: the station's splash,
  title, rule, PLEASE WAIT and Loading Program....

**When it is live.** `run_station.sh` and `early_splash.py` are read at
each start, but `panel_keeper` runs from the installed copy and was
started at 21:53 with its old command. So the next start of the station
builds `arm_station` (`install_sync.py`), and the keeper passes
`--splash` from its first start after that build (it starts with the
desktop session: switch 1 off and on). From then on every switch 2
start shows it.

**Not covered.** After a boot, the keeper reads nothing until its wait
for the Archer's address ends (above, "Switch 2 slow after a boot",
about 25 s after the login expected with the Archer's cable out), so
those seconds still show the desktop. Whether the station's windows open
above or below the splash on Mutter is not known; either way the station
ends it.

**Lessons.**

- **Read the install before saying when a change is live.** The plan
  was that a merge makes the keeper's change live at its next start,
  from the 2026-11-22 finding that every package here is linked to
  `src/`. `install/arm_station/lib/python3.12/site-packages/` held plain
  files: a build is needed first, and a failed one leaves an older
  station, which is why the 15 s fallback exists.
- **An edit and the check of it, sent side by side, run without the
  edit.** A test-file edit was refused (the file had changed on disk,
  by this session's own Bash edit), and three negative controls sent
  in the same batch ran against the file without the new tests: two
  breaks "passed". The count, 20 where 23 were due, showed it; they
  were run again after the edit, and each failed its test.
- **A test that starts a real process must not need a watch to end
  it.** The PID-reuse test started a splash it did not use and left it
  to its parent watch; with that watch broken in a copy, it stayed (an
  offscreen one, stopped by its PID). It now starts none.

### A keeper restarted under a running station (2026-12-01)

To make the loading screen live without a reboot, the user asked for the
keeper to be restarted. At 22:33:04 the old keeper (PID 1843) was stopped
by its PID and a new one started with the recipe below (`systemd-run
--user`), with the station of 22:31 open. The new keeper's first line:

```
start_station: /home/orbitalreach/arm_ws/scripts/run_station.sh --splash
```

**It started a second station beside the first.** Its check for a
running station was the lights topic's publishers, or a process named
`run_station.sh`. The topic was not yet discovered, 39 ms after it
connected to the panel, and no process has that name: the launcher
begins `#!/usr/bin/env bash`, so env execs bash last, and `ps` named the
station's own launcher (PID 62254) `bash`. Since the keeper was built
(2026-11-18) the name check has never found the real launcher; its tests
used fake `/proc` entries named `run_station.sh` and a real probe with
`#!/bin/sh`, which does keep its own name.

**Stopped, by PID only.** The second launcher (69297) was frozen with
SIGSTOP at 22:33:57, by when it had reached `starting the station...`.
Its two sessions, 69297 (the launcher, its nodes, a second `station` and
its RViz) and 70638 (that station's Gazebo twin), were then listed by
session ID: 49 processes. The launcher got SIGKILL, so its cleanup never
ran (`kill_sim.sh` sweeps by name and would have closed the first station
too); the rest SIGTERM, and two still there 10 s later (one a
`gzserver`) SIGKILL. No second control stack had started. The first
station's processes, all in session 62254 and its stack's, were there
after, and `/station/ready` read `true`. What the second one disturbed in
its 1.5 minutes is not known: it wrote the same log files from the start
(`/tmp/arm_station_arm_power.log` held 4 lines after), it ran a second
`jetson_cameras` and `flashlight_driver` beside the first's, and
`/station/arm/power` read `UNKNOWN` afterwards. The arm-power log's last
line, at 22:34:39, was `no answer to read 2 of 4`, from which of the two
nodes is not known, and nothing says what it read before.

**The fix** (`panel/node.py`; in `panel/keeper.py` since 2026-12-02,
s20): `station_here()`, read from `/proc`,
which answers at once: the launcher by its arguments (a shell whose first
argument is exactly a `run_station.sh`; `bash -c '... run_station.sh'`
has `-c` there and is not it), or by its name for a direct shebang, or the
GUI by its name, `station`; a zombie is none of them. The keeper's check
is the lights topic or `station_here()`.

- On this OptiPlex with the station open, from the branch's code
  (read-only): the old `script_running()` False, `launcher_running()`
  True, `station` True, `station_here()` True.
- `test_startup_switches.py`, 10 new: the launcher by its arguments; five
  command lines that only name it (`bash -c`, a `.orig`, `python3`, a
  bare `bash`, `vim`); a zombie launcher; the GUI alone; the keeper's call;
  and a real script in `tmp_path` whose first line is the launcher's own,
  read from `run_station.sh`: named `bash`, missed by the old check, found
  by the new one, and not found once killed.
- Negative controls on scratch copies, the unbroken copy first (one
  failure there, `test_the_pis_service_matches_the_light_map`, the same in
  every copy and passing in the worktree): `launcher_running` out of
  `station_here`; any argument containing the name; zombies counted; the
  GUI check out; the keeper back on `script_running()`. Each failed its
  own tests.
- The whole `arm_station` suite, worktree, domain 97: 3724 passed.

**Live** once `arm_station` is built and the keeper started after that,
as for the loading screen. Until then the keeper running now (22:33:04,
the install of 22:30) has the old check: restarting it again with a
station open would start a second station again.

**Lessons.**

- **Ask the program what it is called.** The check was written for a
  name, and tested on fakes and a probe given that name. `ps -p <pid> -o
  comm=` on the real launcher, once, would have shown `bash`.
- **Before restarting something that acts on the state it finds, work
  out what it will find.** "Switch 2 found on when this starts: the
  station, unless it is running" was in `keeper.py`'s own docstring; the
  restart was done without asking whether "unless it is running" would
  hold in its first 40 ms.
- **A launcher's cleanup can be the danger.** SIGTERM to the second
  launcher would have run `cleanup()`, whose `kill_sim.sh` sweeps every
  station process by name, the operator's included. SIGSTOP first, then
  SIGKILL for the launcher and PIDs by session for the rest.

### The startup terminal back (2026-12-01)

The user: "i also dont see teh little startup terminal anymore that i
always crl c at", and then "yes i want termal back". That terminal was
the desktop icon's (`Terminal=true`): the user journal has
`app-org.gnome.Terminal.slice` until the power-off of 20:53 and no
terminal since, every start after it having come from the switches,
which the keeper ran with no window. Ctrl-C there ends `run_station.sh`,
whose cleanup closes the station: not SHUT DOWN, as from the icon
(read from `cleanup()`: it stops processes and switches no plug).

**What was built.**

- `keeper.station_command(script, 'gnome-terminal')`: `gnome-terminal
  --working-directory=<workspace> -- env ARM_STATION_FROM_SWITCHES=1
  run_station.sh --splash`. GNOME Terminal by name: it is what the icon's
  window was, and `x-terminal-emulator` here is Terminator. The switch
  flag goes on the command line as well as in the environment, as the
  window's program is started by the terminal's server, not the keeper.
  In a terminal, `hold_window` holds a failed start's reason until Enter,
  as from the icon.
- `keeper.StationStarts`: the terminal first; if its client cannot be
  started, or exits non-zero (the window did not open), the station is
  started without one, as before, so switch 2 never does nothing for want
  of a terminal. No `gnome-terminal` on the machine: started without one.
- The loading screen is put in the desktop's bottom layer
  (`WindowStaysOnBottomHint`, `_NET_WM_STATE_BELOW`) and takes no
  keyboard (`WA_ShowWithoutActivating`): the terminal stays on top of it,
  and Ctrl-C reaches the terminal. **Asked of Mutter, not yet seen.** In
  the bottom layer it is also under any other window, VS Code on this
  OptiPlex included. **Overtaken 2026-12-02 (s17):** the user saw it
  behind apps; it now comes up over every window, and a click sends it
  behind.

**Evidence, offscreen.** `test_early_splash.py`, 11 new (34): the command
with and without a terminal; `StationStarts` with a client still asking,
one that exited 0, three non-zero codes, one that could not be started,
no terminal, and a second start after a first; the keeper's calls; the
window's flag and attribute; and a stand-in terminal that runs what
follows `--` with an EMPTY environment and returns: the stand-in launcher
(first line read from `run_station.sh`) printed `flag=1 args=--splash`,
and `launcher_running` found it. Negative controls on scratch copies,
the unbroken one first (34 passed): no fallback on a failed exit (4
failed), the flag only in the environment (3), the bottom hint out (1),
the keeper not checking its terminal (1), no fallback when the terminal
cannot start (1). The whole `arm_station` suite in the worktree: 3767
passed.

**Not tried:** a real GNOME Terminal opened by the keeper; whether Mutter
keeps the terminal above the loading screen; whether GNOME Terminal's
"When command exits" closes the window after a station closed, as it
does for the icon's.

### Not done

- The board-flex fault, above, and the sliders' offset.
- A loose 3.3 V or ground wire (turned over, above): not looked into.
  ~~A guard against a read with every input LOW~~ **Built 2026-12-02**:
  s19.
- ~~The station's start of the sender reads the ADC on bus 1~~ **Changed
  2026-12-01:** `panel_sender.py`'s `--i2c-bus` defaults to 3, so the
  station's start of it (`--port` alone) reads the sliders' bus, and
  `panel_input_check.py` reads bus 3. Read from the code: the station's
  own start was not tried, as this machine's `panel.toml` has no
  `ssh_user` and the Pi refuses its key.
- ~~Nothing of this has been run through the station, from the icon or
  otherwise: the map is tested offscreen only.~~ **Changed the same
  evening:** the user flew the screen arm from the panel through the
  station opened from the icon, and switch 2 opened and closed it (above).
- ~~Waking the OptiPlex from off~~ **Done 2026-12-01 21:20**, after the
  BIOS change (above, "Switch 1 end to end").
- The keeper's wait with the Archer cabled (above, "Switch 2 slow after a
  boot"): untried, and nothing has to change for it.
- The Pi's lights: the sender drives none until the 595 pins are checked.
- Switch 2's loading screen on the monitors (above): not yet seen.
- FORCE SHUT DOWN and SHUT DOWN ANYWAY from the panel: the PIN is typed.
  An on-screen keypad the sticks can press is waiting on the user's
  decision.

### Lessons (2026-12-01)

- **A name printed from an old map is a claim.** The checker names each
  input from the teammate's October script and this session's helpers from
  s12's map, so the panel upside down was first reported as "the big red
  button pressed"; it was the Tilt and turn stick, pushed by the table.
  The press test named it. Map first, then name.
- **A position read off a reading, not off the user.** Volume read 2.78
  V, the value it had reached at the end of its move, and was reported to
  the user as stuck at its top with its wire very likely loose. It was at
  its bottom, which on these sliders reads high; the user said so, and the
  next move showed all three reversed. Ask where the control is before
  naming a fault from where it reads.
- **A watcher that waits for a state to hold 1 s says nothing of shorter
  ones.** The live BROKEN/READING watcher stayed silent through the Tilt
  stick's wiggle; the log held single-read dropouts. Read the log as well.
- **Continuity mode on a powered board answers nothing.** With the Pi on,
  the meter beeped from 3.3 V to GND; off, silence. DC volts read 3.30 V.
- **An SSH session with no keepalive outlives the Pi it ran on.** The
  recorder's session sat for minutes after the Pi rebooted, and the next
  run, set to start once it ended, waited with it; stopped by its PID
  (`ps -C ssh`). `-o ServerAliveInterval=5` ended the later ones within
  15 s of the Pi going.
- **Read a blanked chain by position.** IR5's own eight bits read right
  and every bit after them read 0: the first wrong bit names the link
  (IR5's serial input), and it did before any meter came out. A cause
  shared by every chip, their ground or their 3.3 V, would very likely
  have taken IR5's eight too (reasoned, not tried).
- **For a fault that comes and goes: a live log, and one thing moved at a
  time.** With the recorder running, the user moved the Tilt and turn
  stick's connections, then the Aim stick's, then their shared ground,
  then flexed the board, and said each. In about six minutes (15:40 to
  15:46) that cleared the ground and found the flexing. The continuity tests before it, with
  the Pi off and nothing moving, had found nothing.
- **A count from part of a list.** "About 12" garbled reads "in about
  650,000" was said to the user, counted by eye from a 90 s stretch of the
  printed list; the whole log held 69 in 30 minutes. Two summary words in
  this section's draft were one sample each and went before the commit:
  the first ADC read failing "in every run" (4 of 6 recordings), and the
  Archer "not cabled that day" (one look, at 13:57). Count from the whole
  log, and say when a look was taken.
- **A Wake-on-LAN port that is off shows no link: read the far end.**
  `Wake-on: g` and `magic` were set, and the Pi's `waiting for carrier`
  for two minutes said the OptiPlex's port had no power at all. The
  operating system arms a port; whether it is powered while off is the
  BIOS's.
- **A wake packet needs an address, and the Pi's comes after the link.**
  With no link there is no broadcast address to send by, and the limited
  one is unreachable with no route: `Network is unreachable` both times,
  for different reasons. The first fix (send by every broadcast address)
  was right for the first and could not help the second.
- **Line two clocks up before ordering events.** The Pi's journal reads
  2022. Its uptime, read over SSH against the OptiPlex's clock, put the
  first wake packet 27 s after the OptiPlex had started booting, which is
  what showed the packet had not woken it.
- **In reach is not seen.** The standing arm's box had its buttons among
  SCREEN MODE's targets all along; the ring was drawn on the page under
  it. A test that the ring is on a button says nothing of where it is
  drawn: the new test asserts the box's own overlay too.
- **Name the box from the user's words.** "The one generated because the
  arm is still booting" was the standing arm's box, the one a booting arm
  causes; it was first told to the user as the PIN box, from the earlier
  "force shut down" in their message.
- **`xwd` of a freshly opened dialog showed what was behind it**, with
  SCREEN MODE on and with it off (the control run): no evidence either
  way. Qt's own `grab()` of the box showed the ring on Cancel.
- **A delay timed from a check that began later is not the delay.** "17
  seconds after SCREENS went on" was said to the user, from a loop started
  after the keeper's log line had been read; corrected the next message.
- **The keeper from an assistant's shell**:
  `systemd-run --user --unit=<name> -p KillMode=process scripts/run_panel_keeper.sh`
  gives it the desktop's environment rather than the VS Code shell's, and
  stopping it leaves the station it started. Asking `CanPowerOff` the
  same way (`systemd-run --user --wait --pipe busctl call ...`) says what
  it may do.

## 15. Switches flipped at any moment (D-084, BUILT 2026-12-01)

**Status: built and tested offscreen, on branch `switch-flips`. Nothing
here has been run on the panel, its Pi or the OptiPlex, and the Pi still
runs the sender from before it (s14).** What was run is under "Evidence".

The user asked whether switch 1 turned back on before the Pi had finished
shutting down was bad, then: "i dont think we can garantee that a kid wont
flick switches a bunch when they shouldnt, so we cant assumeth switch wont
be flipped multiple times at in opportune moments. we have to account for
all".

**The rule: where the switches end up decides, not how they got there.**
No switch cuts power partway: each path either finishes a clean shutdown
or calls it off. The master switch is the exception, below.

### Every window, before and now

"Before" was read from the code, not run.

| Window | Before | Now |
|---|---|---|
| Switch 1 or 2 off and back on within 2 s | SHUT DOWN at once, and it cannot be called back | Nothing. A turn to off counts once it has held `OFF_HOLD_S` (2 s, ESTIMATED as long enough for a flick), in `panel_keeper` and the GUI alike |
| Switch 1 or 2 off for 2 s, back on before SHUT DOWN ends | The station closed and stayed closed, the OptiPlex and the screens on | The GUI leaves `/run/user/<uid>/arm_station_closed_by_switch` as it closes, and `panel_keeper` starts the station again once it has closed, if both switches are on. Closed on the screen, or forced on the page, it leaves none and stays closed |
| Switch 1 or 2 off while the station is still starting | The GUI saw it off first and did nothing; the keeper waited for a close that never came, and the Pi halted after 15 minutes under a running station | `panel_keeper` starts the station with `ARM_STATION_FROM_SWITCHES=1`, and the GUI counts a switch it first sees off as turned off |
| Switch 1 back on after the OptiPlex began powering off, before the Pi halts | The Pi calls its halt off and sends a wake every 10 s for 10 minutes | The same. Not tried in this order |
| Switch 1 on, then off while the OptiPlex boots | The Pi halted on its pings or its 20 s grace; the OptiPlex came up, saw switch 1 off first, and stayed on with the panel dark | The Pi's lines say `asked=1`, and it waits up to 300 s for the computer it woke rather than halting. The keeper counts switch 1 found off with `asked=1` as turned off, and powers off |
| Switch 2 on with switch 1 off (the OptiPlex started by its own button), then switch 1 on | Nothing started | Both on: the screens, then the station |
| Switch 1 back on after the Pi has begun halting | The halt finishes, and the Pi stays dark with switch 1 on: measured 2026-12-01, over 15 minutes | The Pi reboots instead (`scripts/panel-halt-wake`, on the Pi since 2026-12-01): back by itself, its keeper connected 32 s after the halt |
| Switch 3 or 4 flicked | Every camera view (since `c9b829c`) or the room's lights flashed as fast as the switch was flicked | Each move counts once it has stayed put `SWITCH_SETTLE_S` (0.5 s), from the panel or the screen's page: at most two changes a second, one flash, under the three a second that can trigger seizures |
| Switch 5 flicked | While arm_power is busy, the last position is acted on once it settles. Not busy, each move is acted on: a flick on with the arm off turned it on | The same settle: a flick turns nothing on. Off has never cut the arm's power, before or now |
| Switch 6 flicked | The arm frozen and let go; nothing moves | The same |
| The master switch | Cuts the Pi's power: the one switch that can harm its card | The same. Open: guard or hide it, or a read-only card on the Pi (not decided). **There is none (the user, 2026-12-10, s14)**: surge protector A, or the Pi's supply unplugged, is this row now |

**Still left alone: the maintenance route** (s3, the user 2026-10-15). The
OptiPlex started by its own button with switch 1 off all along: the Pi
never saw switch 1 on, says `asked=0`, and the keeper powers nothing off.

### `asked`, on the Pi

`panel_sender.py`'s `Asked`: 1 from switch 1 being on with no computer
connected, until a connected computer has seen it on, or a computer has
been connected `ASKED_SEEN_S` (2 s) and gone, or `ASKED_FOR_S` (300 s)
pass with nobody connecting. A connection shorter than 2 s does not clear
it, for the OptiPlex's link dropping four times in 32 s as it booted
(s14). While it is 1 with switch 1 off and nobody connected, the Pi does
not halt. 300 s is ESTIMATED from one boot: 2 min 9 s from the OptiPlex's
first journal line to the keeper's connection (s14), about two minutes of
it the wait `28f271f` removed.

### Before it goes live: the order

A keeper on the code before this refuses a line with `asked=` in it, as
not a line its wiring understands; this keeper reads the old sender's
lines, with no `asked` read as 0. So:

1. Merged into `main` (`a19f01f`). It is live once built: the icon
   builds at its next start, `src/` having changed (D-081), and its build
   installs `arm_station` as a copy (`log/build_2026-12-01_22-30-48`:
   `symlink_install=False`), not the link to `src/` that s13's Lessons
   found. The station open at the merge, and the keeper, ran the 22:30
   copy.
2. Then restart `panel_keeper` on the OptiPlex: log out and in, or the
   `systemd-run` recipe at the end of s14. (**Superseded 2026-12-02:** a
   logout does not stop the old keeper, s18.) Until then it runs the code it
   started with. **With a station open, only a keeper that has
   `station_here` (`4be42e0`, in the same build) may be started**: an
   older one finds switch 2 on, does not see the station, and starts a
   second one beside it (s14, "A keeper restarted under a running
   station").
3. Then the sender: copy `scripts/panel_sender.py` to
   `/home/pi/arm_panel/` on the Pi, check its md5 against the repo, and
   `sudo systemctl restart panel-sender`. The Pi is the teammate's: with
   the user's OK, as on 2026-12-01.

### The halt with switch 1 on: measured, and fixed (2026-12-01)

- **Without a fix, the Pi stays dark.** `sudo -n shutdown -h now` at
  23:18:13 with switch 1 on (the sender had read it on at 23:17:50): the
  OptiPlex's `eno1` lost its link at 23:18:16.9, and nothing came back on
  it until 23:33:44, after the user flipped switch 1. Over 15 minutes.
- **The fix, `scripts/panel-halt-wake`**, installed on the Pi at 23:36
  with the user's OK, as `/lib/systemd/system-shutdown/panel-halt-wake`
  (root, mode 755, md5 `2da2433f...` as the repo's). `systemd-shutdown`
  runs it last, once every file system is read-only; at a halt or a
  poweroff with GPIO 3 low (switch 1 on), it reboots instead (`echo b >
  /proc/sysrq-trigger`). On this card `/lib` is `usr/lib`, and
  `systemd-shutdown` names `/lib/systemd/system-shutdown`; with switch 1
  on, `raspi-gpio get 3` printed `GPIO 3: level=0 fsel=0 func=INPUT`.
- **With it, the Pi came back by itself.** The same halt at 23:36:51.8:
  link down at 23:36:55.6, the Pi's kernel started at about 23:36:59 (its
  uptime read over SSH), link steady at 23:37:13.4, and the keeper
  connected at 23:37:24.1. The sender read switch 1 on, said `asked 1`
  alone, and `asked 0` as the keeper connected.
- **A side effect:** a halt by hand with switch 1 on is a reboot. Switch 1
  off first. To take it out: `sudo rm
  /lib/systemd/system-shutdown/panel-halt-wake` on the Pi.
- Not tried: switch 1 turned on during a halt the Pi chose itself (switch
  1 off and the station gone), the window this is for. The same hook
  reads GPIO 3 at the same moment.

### Live on the panel (2026-12-01)

- **The order above was kept.** The build at 23:05 (`log/build_2026-12-01_23-05-*`) had the change
  (`diff -rq` of `src/arm_station` against its install: no difference);
  `panel_keeper` started again at 23:11:34 and started the station with
  `ARM_STATION_FROM_SWITCHES=1`; the sender went onto the Pi at 23:17:49
  (md5 `9bcbd8dd...`, the old copy kept as
  `/home/pi/arm_panel/panel_sender.py.old`). Its first lines: `switch 1
  on GPIO 3: on`, `asked 1`, `client 192.168.0.221 connected`, `asked 0`.
  The keeper reconnected 2 s after the restart and refused no line (`0
  not understood`).
- **Waking the dark Pi was a turn to off, and SHUT DOWN ran.** Asked to
  turn switch 1 off and on to wake the Pi left dark above, the user did
  ("i flipped swtich 1"). The Pi started at about 23:33:33 and read
  switch 1 **off** 13 s later, and on at 23:34:36; which flip woke it was
  not seen. The station had seen switch 1 on before the halt, so off on
  the panel's return, held 2 s, was a turn to off, as this section's rule
  has it. The lights' node logged `POWERING_OFF` at 23:34:01, which only
  SHUT DOWN asks for (`station-contracts.md`), 2 s after the keeper
  reconnected at 23:33:59; the keeper's `monitors_on` at 23:34:37 is
  switch 1 coming back on, which also called its power-off off (read from the code). The arm
  and the camera Pi were already off: none of the three Matter plugs had
  answered a read since 23:12. The lights' plug did not confirm switching
  off, and at 23:35:01 the lights said `FAILED_OFF`, which stops SHUT DOWN
  on its failure page to wait for a grown-up (D-025; the page itself not
  seen from here). Nothing was powered off. With the hook, the Pi no
  longer halts with switch 1 on, so it no longer needs waking this way.

### What of ours is on the panel's Pi (read 2026-12-01, just before 23:51)

Read on the Pi itself, each file's md5 against the repo at `8ed4462`. The
Pi is the teammate's: change it only with the user's OK.

| On the Pi | What it is | To take it off |
|---|---|---|
| `/home/pi/arm_panel/panel_sender.py` | The sender, md5 `9bcbd8dd...`, as `scripts/panel_sender.py` (D-084, `asked=`) | `sudo systemctl disable --now panel-sender`, then delete the folder |
| `/home/pi/arm_panel/panel_sender.py.old` | The sender from before D-084, md5 `447c41db...` | To go back: copy it over `panel_sender.py` and `sudo systemctl restart panel-sender`. A keeper on D-084's code reads its lines (no `asked`, read as 0) |
| `/home/pi/arm_panel/__pycache__/` | Python's byte-code cache, from some import of the sender | Goes with the folder |
| `/etc/systemd/system/panel-sender.service`, and its link in `multi-user.target.wants/` | Starts the sender at boot with `--port 9200 --wake-pin 3 --i2c-bus 3 --wake-mac 54:bf:64:7e:ef:88 --halt`; md5 `c4551db1...`, as `scripts/panel-sender.service`. Enabled and running | `sudo systemctl disable --now panel-sender`, `sudo rm /etc/systemd/system/panel-sender.service`, `sudo systemctl daemon-reload` |
| `/lib/systemd/system-shutdown/panel-halt-wake` | Reboots instead of halting with switch 1 on (above); root, mode 755, md5 `2da2433f...`, as `scripts/panel-halt-wake` | `sudo rm` it |
| `/home/pi/panel_stay_on` | **Not there.** While it exists the sender never halts the Pi; s14's install had it | `touch` it again to work on the Pi without it halting under you |

**Not ours, left as found:** `dtparam=i2c_arm=on` and the teammate's
`dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=21,i2c_gpio_scl=20` in
`/boot/config.txt` (s12, s14); `/etc/sudoers.d/010_pi-nopasswd`, the
OS's own, which is why `sudo -n` works for `pi`; and the teammate's
scripts in `~pi/`.

**Getting in:** `pi`/`raspberry`. The OptiPlex's key is refused, so by
password through `demo-laptop.md` s7's askpass helper, made in the
session's scratchpad and deleted after each use. **The Pi's clock reads
February 2022** (no clock battery, no time server on the cable), so its
file dates mean nothing; every time in this section is the OptiPlex's.

### Evidence (2026-12-01, the OptiPlex, offscreen, the branch's worktree)

- `test_startup_switches.py`, `test_station_shutdown.py`, `test_panel.py`
  and `test_control_panel.py`: 540 passed. The whole `arm_station` suite,
  on the branch with `main` (`ea57c48`, the switch 2 loading screen)
  merged in and `~/arm_ws/install` linked into the worktree for
  `test_station_launcher.py`: 3746 passed.
- Thirteen breaks, each on a copy whose unbroken run passed (296, then 301
  with the settle's tests), each failed its own test: the hold at 0; no
  reopen; `asked` ignored by the keeper; a start on switch 2 alone;
  `from_switches` ignored; a run under way not counted; a forced run's
  file kept; the Pi halting while it waits; any connection clearing
  `asked`; `asked` never lapsing; the settle bypassed; the tick not acting
  on a settled switch; switch 5 not settled.

### Lessons (2026-12-01)

- **A settle of 0 is not off.** The first control for the settle set
  `SWITCH_SETTLE_S` to 0, and the panel flick test passed: a zero settle
  still waits for two equal readings, and the test changed position on
  every line, which no hand does. The control became the settle bypassed,
  and the test now holds each position a flick's length at the panel's 50
  lines a second (`_flick`). The 2026-11-10 lesson in CLAUDE.md's
  wrong-tool row, met again: an off must be a value the measure cannot
  reach.
- **Ten count assertions stopped edit scripts before they wrote**, every
  one the expectation's fault: plain miscounts, and a `def _flick(` line
  holding the text it was counting. `git diff --stat` was read after each.
- **Ping cannot watch the panel's Pi go down and come back.** On the
  direct cable, the Pi halting takes the link with it, the OptiPlex drops
  the route, and `ping -w 150` exited 5 s in, on `Destination Host
  Unreachable`. The kernel's link lines (`journalctl -k | grep eno1`) keep
  every change whether anyone is watching, and `ip -ts monitor link dev
  eno1` waits on the next.
- **A wait for a log line, started after the line, waits for nothing.**
  `tail -n0 -F` on the keeper's log began at 23:37:25, a second after its
  `connected`, and ran its 90 s out. Read a log back from a time instead.
- **Asking someone to flip a switch the station reads is asking the
  station to act.** The user was asked to turn switch 1 off and on to wake
  the Pi, with nothing said about what the station, having seen switch 1
  on, would do with it off for longer than the hold: SHUT DOWN (above,
  "Live on the panel"). Work out what the station does with an instruction
  before giving it, from this section's own table.

## 16. Switch 1 has the screens and the loading screen; switch 2 is the GUI (D-085, BUILT 2026-12-02)

**Status: built and tested offscreen, on branch `switch1-screens`.
Nothing here has been run on the panel, the monitors or the OptiPlex.**
What was run is under "Evidence"; when it is live, at the end.

The user, 2026-12-02: "can we make it so that when the key swithc 1 is
turned, after it boots stuff, it also automatically turns on monitors and
shows loading screen? then switch 2 just "turns on" the gui. that way,
when switch 2 is turned off, it just goes back to loading screen and
switch 1 turns everything including monitors off..."

### Each move, before and now

"Before" is s11 and s14, read from the code.

| Move | Before | Now |
|---|---|---|
| Switch 1 on: the OptiPlex boots, logs in, and `panel_keeper` connects | The panel lit; the screens left as they were, showing the desktop | The screens on (`monitors.sh on`), then the loading screen on every monitor |
| Switch 2 on, with switch 1 on | The screens on, then the station in its terminal, with a loading screen of its own at once | The screens asked on again, then the station in its terminal. It takes over the loading screen already up, and ends it once its windows are up |
| Switch 2 off | SHUT DOWN (with the real arm standing, its box first); once the station has closed, the screens off | SHUT DOWN as before; once the station has closed, the loading screen again, the screens left on |
| Switch 1 off | SHUT DOWN; once the station has closed, the OptiPlex powers off. The screens were never sent off | SHUT DOWN; once the station has closed (at once with none running), the loading screen goes, the screens off, and the power-off once `monitors.sh off` has finished, 20 s at most |
| The station closed on the screen, switch 2 still on | Stays closed, over the desktop | Stays closed, over the loading screen |
| A start that fails | Its terminal holds the reason until Enter, the loading screen ended first | The same; the loading screen comes back once Enter closes the window |
| No `switch_1` in `panel.yaml` at all | (no switch 1) | As before 2026-12-02: the screens are switch 2's. A Pi that does not read its wake pin is not this case: its lines read as switch 1 on (`station-contracts.md`) |

**Switch 2 off still runs SHUT DOWN**: the arm, the camera Pi and the
lights go off through their plugs, as D-072 has it. Only what the screens
show afterwards has changed. The user's message did not say which, so
the shutdown was kept. Leaving the hardware on until switch 1 would be a
bigger change: once the station has closed, nothing is left running to
switch it off, or to show the standing arm's box.

**The loading screen says PLEASE WAIT and Loading Program... for as long
as switch 2 is off**, as the user asked for "loading screen". If it should
say something else while it waits (turn on switch 2, say), that is a small
change.

**Superseded 2026-12-02 (s20):** switch 1's loading screen says STANDBY
and Waiting for program start until switch 2's station starts, then
PLEASE WAIT and Loading Program....

### How it works

```
switch 1 on  -> the Pi wakes the OptiPlex -> the desktop session -> panel_keeper connects
             -> monitors.sh on -> the loading screen (ui/early_splash.py, the keeper's child)
switch 2 on  -> monitors.sh on -> run_station.sh --splash in GNOME Terminal,
                ARM_STATION_SPLASH_PID=<the loading screen> on its command line
             -> run_station.sh takes it over -> the station's windows -> it ends it
switch 2 off -> the GUI: SHUT DOWN -> the station closes -> the loading screen again
switch 1 off -> the GUI: SHUT DOWN -> the station closes -> the loading screen ends
             -> monitors.sh off -> (when it has finished) systemctl poweroff
```

- **`panel/keeper.py`** has two new actions, `SHOW_SPLASH` and
  `END_SPLASH`. The loading screen is wanted whenever switch 1 is on, no
  station runs, and nothing is being powered off. `Keeper.step` is told
  whether the one it asked for is still up. One that died is asked for
  again `SPLASH_RETRY_S` (10 s, CHOSEN) later, not on every panel line.
  `MONITORS_ON` goes out when switch 1 comes on, and again at each start
  of the station: the panel's controls are not desktop input, so a
  desktop that blanks idle screens would otherwise leave them dark under
  a starting station. Whether GNOME blanks them here was not read.
- **The loading screen is the program `run_station.sh --splash` already
  starts**, `ui/early_splash.py`, run by the keeper from its install
  (`keeper.splash_command`) with `--parent` set to the keeper's PID, so a
  keeper that stops takes it along, and the next keeper puts up its own.
  It comes up over every other window, a click sends it behind them, and
  it never takes the keyboard (s17).
- **`panel/node.py`** gives the station the loading screen's PID on its
  command line, `ARM_STATION_SPLASH_PID=<pid>`, beside
  `ARM_STATION_FROM_SWITCHES=1` and for the same reason: GNOME Terminal's
  server starts the window's program with its own environment.
- **`run_station.sh --splash`** takes that loading screen over if the
  variable names a live one, read by its command line, as `end_splash`
  checks it. Otherwise it starts its own, as before. `end_splash` ends
  either, so a failed start's reason is never under it. The station's
  own hand-over (`early_splash.hand_over`) ends it by the same variable.
- **The power-off waits for the screens' command**
  (`keeper.power_off_after`, on a thread of its own): started beside it,
  `systemctl poweroff` stops the login session, and `ddcutil` with it,
  before the monitors have heard. It goes anyway after
  `SCREENS_OFF_WAIT_S` (20 s, ESTIMATED; not measured on the OptiPlex).

### Evidence (2026-12-02, the OptiPlex, offscreen, the branch's worktree)

- `test_early_splash.py`, `test_startup_switches.py` and `test_panel.py`:
  423 passed. The keeper's tests now model its loading screen as
  `node.py` runs it: up once asked for, gone once ended, and gone once a
  station runs.
- Real processes: the keeper's own command starts a loading screen that
  the station's `end()` recognises and ends (exit -15). `run_station.sh`'s
  block, cut from the script and run offscreen, takes over one the
  variable names: no second one starts (no `arm_station_splash.log`), and
  `end_splash` ends the keeper's. A variable naming another program, a
  PID that has gone, or `../1` gets a loading screen of its own, and the
  other program is left running.
- Ten breaks, each on a scratch copy whose unbroken run passed 423, each
  caught by its own tests: no `SHOW_SPLASH` at all (14 failed); the
  screens following switch 2 as before (7); no screens off before the
  power-off (5); no 10 s between asks (1); `splash_up` ignored (1); the
  power-off not waiting (2); the PID left off the command line (2);
  `run_station.sh` never taking one over (1), or taking over any PID (6);
  `node.py` not handing the PID over (2).
- A process check after the runs found no loading screen left behind.
- The whole `arm_station` suite, on the branch with `main` (`80075cc`) merged in (`c599eeb`), `~/arm_ws/install` linked into the worktree, domain 97: 3810 passed.

### Not done, and not known

- **Nothing of this on the panel or the monitors.**
- **Whether `monitors.sh` reaches both monitors.** At this morning's boot
  (08:42) the keeper's `monitors_on` left this in
  `/tmp/arm_station_keeper_runs.log`: `monitors.sh: display 2 did not take D6 01`,
  after `Setting value failed for feature d6, rc=DDCRC_RETRIES(-3007): maximum retries exceeded`.
  Display 1 left no error line. `ddcutil` is installed now (s14 had it
  missing). Before trusting switch 1 with the screens: `ddcutil detect`,
  then `ddcutil getvcp D6` for each display, by hand.
- How long the desktop shows between the station's windows closing and
  the loading screen: `run_station.sh`'s cleanup (the stack, `kill_sim.sh`,
  the relay) runs first. Not timed.
- Whether the loading screen stays under the station's terminal on Mutter
  (s14, "Not covered").
- Whether GNOME blanks the screens while the loading screen stands.

### When it is live

As s14's loading screen: `arm_station` is installed here as a copy, so
the icon's next start builds it (D-081), and `panel_keeper` takes the new
code at its next start after that build (switch 1 off and on; **not a
logout**, which leaves the old keeper running beside the new one, s18).
Until then the old keeper starts the station with `--splash` and
no PID, and `run_station.sh` puts up its own loading screen, as on
2026-12-01. A keeper restarted under a running station starts no second
one (`station_here`, s14).

### Lessons (2026-12-02)

- **A Pi that does not read its wake pin reports switch 1 on**, not
  missing (`wiring.py`; `station-contracts.md`). The first drafts of the
  keeper's docstring and of a test's said a sender without `--wake-pin`
  left the screens to switch 2. Caught on reading the contract before the
  commit. Read the reader before describing what a missing field means.
- **Offscreen Qt prints `This plugin does not support propagateSizeHints()` before a program's own first line.**
  A test that read one line from a piped loading screen for
  `early_splash: on` failed on it. The tests now read up to 20 lines.

## 17. The loading screen over every window; a click sends it behind (BUILT 2026-12-02)

**Status: built and tested offscreen, on branch `splash-on-top`, and its
stacking measured on the OptiPlex's own desktop with a small test window.
Not yet seen as a real loading screen from the switches.**

The user, 2026-12-02: "when the key switch 1 was toggled on, and then
swtich 2 on, the loading screen it would first pull up while it waited
for a connection would pull up fine, but it would be behind apps".

**Why it was behind.** s14 put the loading screen in the desktop's bottom
layer (`_NET_WM_STATE_BELOW`), so that switch 2's terminal would stay
above it. The bottom layer is under every window, so VS Code (an X11
window here, maximized) and any other app covered it. s14 said so, and
"asked of Mutter, not yet seen".

**Why the terminal cannot simply go on top as well.** The OptiPlex's
desktop is a Wayland session (`loginctl`: `Type=wayland`). The station
and its loading screen are X11 windows on it (Xwayland, `DISPLAY=:0`),
and GNOME Terminal is a Wayland window, which no other program can raise
or keep on top.

**What was built** (`ui/early_splash.py`):

- **The loading screen comes up in the top layer**
  (`WindowStaysOnTopHint`, `_NET_WM_STATE_ABOVE`), over every ordinary
  window. It still takes no keyboard.
- **A click anywhere on it sends every monitor's loading screen behind
  the other windows** (`send_behind`), into the bottom layer, still up
  and still maximized. The station still ends it as before. It is
  changed on the window itself (`QWindow.setFlags`), which tells the
  desktop at once; `QWidget.setWindowFlags` would hide it first. Its log
  says `early_splash: clicked, so sent behind the other windows`, once.
- So, **while it loads, switch 2's terminal is under the loading screen**:
  one click on the loading screen shows it, and VS Code. A start that
  fails ends the loading screen first, as before, and the terminal's
  reason shows. Once the station's windows are up the loading screen has
  gone, and the terminal is where it always was, under the station.
- **With D-085's standing loading screen** (switch 1 on, switch 2 off),
  a person at the computer clicks it once to get to the desktop. It
  stays behind until it ends. The next one, after a station closes,
  comes up on top again.

### Evidence (2026-12-02, the OptiPlex)

- **On the desktop itself**, with VS Code maximized over the station: a
  `SplashWindow` from the branch, 420 x 220 px, shown for about 2 s by a
  probe script (`xprop` on its window and on the root's
  `_NET_CLIENT_LIST_STACKING`). Shown: `_NET_WM_STATE_ABOVE`, and the
  stacking from the bottom read `station, station, code_code, PROBE`.
  After `send_behind()`: `_NET_WM_STATE_BELOW`, stacking `PROBE, station,
  station, code_code`, and the window still visible. The click itself
  was not made on the desktop; the probe called `send_behind()` directly.
- Both readings also had `_NET_WM_STATE_DEMANDS_ATTENTION`: Mutter's
  mark for a window it did not give the focus to. Whether GNOME shows an
  "is ready" notice for it on the monitors was not looked at.
- Offscreen, `test_early_splash.py` and the two panel files: 424 passed.
  A click on one monitor's label sends both monitors' windows into the
  bottom layer, on the widget and on its window, and says so once.
- Five breaks, each on a scratch copy whose unbroken run passed 424, each
  failing the new tests: the bottom layer again (2 failed), the window
  not told (1), the click not wired (1), no press handler (1), and no
  once-only guard (1).
- The whole `arm_station` suite, on the branch with `main` (`1504552`) merged in (`21e235c`), `~/arm_ws/install` linked into the worktree, domain 97: 3819 passed.

### Not done, and not known

- Not seen as a real loading screen from switch 1 or 2, nor a real click.
- Whether a child clicking the loading screen at the exhibit is a
  problem: it shows the desktop until the station's windows come up. A
  double-click instead is a small change.

### When it is live

`early_splash.py` runs from `src/` when `run_station.sh --splash` starts
it, so for that one at the next switch 2 after the merge. The keeper's
own standing one (D-085) runs from the install, so after the build and
the keeper's restart that D-085 needs anyway (s16, "When it is live").

## 18. A logout left the old keeper running; the keeper now stops with its session (BUILT 2026-12-02)

**Status: what the logout left is EMPIRICAL, from the OptiPlex's logs of
2026-12-02. The fix is built and tested offscreen on branch
`keeper-session-end`; it has never been through a real logout.**

The user, 2026-12-02, after logging out and in to restart `panel_keeper`
on an assistant's advice (s16's "When it is live" said so too): "when i
logged out and back in, all i see is loading screen". Two causes, below.

### Two keepers

The symptom, in `/tmp/arm_station_keeper.log`: this, and `connected`, in
turn every 2 s, from two keepers writing to the same file:

```
[INFO] [1796225549.747523137] [panel_keeper]: control panel at 192.168.0.73:9200: not reachable (101 lines, 0 lost, 0 not understood so far)
```

- gnome-session's service stopped at 10:32:18.96, and GNOME Terminal's
  server with it; logind logged session 1 out at 10:32:19.32.
- **The keeper of 08:42 (PID 1912) was not stopped.** Its parent,
  gnome-session (1631), went, and it was handed to the user's systemd
  (1359). logind's `KillUserProcesses` is `no` here (the default; the
  line is commented out in `logind.conf`), and gnome-session does not
  stop what its autostart entries started.
- The login started a new keeper (151862) at 10:32:26
  (`app-gnome-arm\x2dpanel\x2dkeeper-151862.scope`). The panel's Pi takes
  one client, and a new one replaces the old (`panel/link.py`), so each
  keeper, put off, connected again 2 s later (`RETRY_S`) and put the
  other off. Each kept its own count in the log: the new one's from 101
  lines, the old one's past 332,000.
- Two keepers would each act on a switch, and the old one had s16's
  "before": the screens off at switch 2 off. Not tried: the user was
  asked to leave switch 2 alone until the old one had gone.
- Stopped by its PID at 10:38:56, with the user's OK (the permission
  check had refused it twice without). From then to 10:39:10, when it
  was looked at, no `not reachable` in the log.

### The station not started again

- The logout closed switch 2's station (started 10:26:38), and its
  launcher was still in its cleanup when the new keeper read its first
  line: its terminal's scope ended at 10:32:28.107, and the keeper's
  first action, `monitors_on`, is logged at 10:32:27.752.
- So, inferred: `station_here()` found that launcher, and the keeper
  took switch 2, already on, for a station already running, and started
  none. Its next look (`STATION_CHECK_S`, 1 s) found none, and it put up
  the loading screen (`show_splash` at 10:32:28.808). A station that
  closes without a switch's marker stays closed (s15), so the loading
  screen stood. Read a few minutes after 10:35, switches 1 and 2 were on
  in every one of 448 `/station/panel/joy` messages over 12 s (buttons
  26 and 0).
- Two keepers do not explain it on their own: the new one read the
  panel about half the time, and would have started the station at its
  first line with switch 2 on and no station found.
- Switch 2 off for 2 s and on again should start it (`Keeper.step`;
  not yet seen).
- **Not fixed.** It needs a station closing as a keeper starts: a logout
  and login, or a keeper restarted by hand. Switch 1's power-off and the
  boot after it leave no station closing. Telling a station that is
  closing from one that runs, or a logout's close from a person's, is a
  question for the user.

### What was built

- **`keeper.ParentWatch`** notes the keeper's parent as it starts, and
  `gone()` says whether the parent is now another: the keeper has been
  handed on, its session gone. `panel/node.py` makes it at the top of
  `main()`, before rclpy, and the link's `keep_going()` asks it at each
  read from the panel and between the 0.1 s steps of a retry wait. When
  it says gone, the keeper logs this and stops as for a SIGTERM:

```
the desktop session that started this has ended (its parent, PID <n>, has gone): stopping, so the next login's keeper has the panel to itself
```

- Its loading screen goes with it (`early_splash --parent`, s16).
- Only `panel_keeper`. `panel_driver`, which run_station.sh starts, is
  unchanged.

### Not covered

- **A keeper started by `systemd-run --user`** (s14's recipe for an
  assistant) has the user's systemd for its parent, which stays: such a
  keeper still outlives a logout.
- **A logout while `run_panel_keeper.sh` waits for the wired address**
  (up to two minutes after a login, s14): the script would exec the
  keeper after its session had gone, with the user's systemd already its
  parent, and it would stay. Not tried.
- Never through a real logout.
- **The two stations the user saw "for a brief moment", before the logout.**
  The logs show every station that day one after another (08:42, 09:09,
  09:20, 10:24 from the icon, 10:26:38 from switch 2), each terminal's
  scope ended before the next began, and one station's two windows at
  10:27:49. What showed twice was not found.

### Evidence (2026-12-02, the OptiPlex, offscreen, the branch's worktree)

- `test_startup_switches.py`, 4 new: the watch with a parent that goes
  and with one that stays; the watch made before rclpy and handed to the
  link; and a real `panel_keeper` started by a stand-in session, against
  a fake panel that takes the connection and sends no line, so the keeper
  never steps, its commands `true` besides, domain 88. It runs while the
  stand-in lasts, is gone within the test's 10 s of the stand-in's exit,
  and has logged the line above and no traceback.
- Two breaks, each on a scratch copy whose unbroken run passed the 4:
  the link not asking the watch (1 failed: the real keeper ran on), and
  `gone()` never true (2 failed). No test keeper was left running after
  (read from `/proc`).
- The whole `arm_station` suite, on the branch from `main` (`b441733`),
  `~/arm_ws/install` linked into the worktree, domain 97: 3826 passed. A
  first run without the link failed 24, all in `test_station_launcher.py`
  (`install is missing`).

### When it is live

As s16: `arm_station` is a copy on the OptiPlex, so the icon's next
start builds it (D-081), and the keeper runs the new code from its next
start after that build. **The keeper running now (151862, started
10:32:26) has the old code, so a logout will leave it running too.**
After the build, restart the computer (switch 1 off and on) rather than
log out; or log out and in, and stop the old keeper by its PID.

### Lessons (2026-12-02)

- **"Log out and back in" was offered as a restart and never checked.**
  A program the session's autostart started outlives a logout on this
  computer. s14's
  lesson, "Before restarting something that acts on the state it finds,
  work out what it will find", has another side: work out what the old
  copy does through the restart.
- **A symptom can have two causes, and the first one found may not
  explain it.** Two keepers were found first; that the station never
  started needed the keeper's first action set against the closing
  station's last moment.

## 19. A read no hand could make: dropped, and logged (BUILT 2026-12-02)

The user, 2026-12-02: "do we need to write a catch in the software in case
the panel board drops briefly? should we write a log for that or
something?", and "yes" to the plan below.

**Two kinds of drop, and only one was caught.** A dropped link (the cable,
the network, the sender stopping) was already handled: no lines arrive,
the GUI lets go of everything after 0.5 s (`control/gamepad.py`,
`STALE_AFTER_S`), and `panel_driver` logs `not reachable` and connects
again. A drop on the panel's own board was not: the Pi keeps sending, and
what it sends is wrong. Turned over on 2026-12-01 the panel read all 40
inputs pressed for between 40 ms and 0.9 s (s14, "Turned over"), and
`panel_driver` would have published that as every button pressed, Go
home, Go to rest and Help / Freeze among them, and switches 2-6 on. The
sender's 20 ms debounce does not stop a read that long.

### What counts

`wiring.impossible()` names a read no hand on the panel could make:

- **every input pressed**;
- **a stick pushed two opposite ways at once** (up and down, or left and
  right; a diagonal is a hand's);
- **a 3-way knob at both ends.**

From `panel.yaml`'s map (s14), that catches all 40 pressed, the
board-flex fault of s14 (every input after IR5's own eight: the sticks on
IR2-IR4), and any one chip all pressed but IR1 (IR5 holds both knobs,
IR2-IR4 a stick each). **Not caught:** IR1 all pressed (s12's Lessons,
its load pin loose), which holds the gripper's two buttons, forward, backward and the
encoder, all of which a hand can press together; and every input
released, s12's clock-inhibit fault, which reads as nothing pressed and
switches 2-5 off, a state a hand can also make. A rewiring that moves a
stick or a knob moves what is caught; the tests below say which chip
catches what.

### What `panel_driver` does with one

The line is not published, the keeper's switches never see it, the
lights' echo of the buttons is not told, and the knob's count starts
again from the next good line (`PanelReader.skip`), so steps the Pi
counted through it are not a turn. It is counted with the lines, so
`not reachable (... so far)` says how many were ignored. To the GUI a run
of them is a gap like a dropped link: it keeps the last good message, and
lets go of everything once the gap passes 0.5 s (read from the code, not
tried with the GUI).

### The log

One line when a run ends, at WARNING, with when it began (this
computer's clock), how long it lasted from the first bad line to the
first good one, how many lines it held, and what was wrong. As
`BadReads` printed them, fed 15 all-pressed lines and then 60 of s14's
board-flex pattern, 20 ms apart (a script, 2026-12-02 11:32):

```
the panel read what no hand can make from 11:32:54.170 for 0.30 s (15 lines, none used), until it read right again: every input pressed
```

A run still going after 1 s (`STILL_BAD_S`, past the longest measured) is
logged then as well, so a fault that stays shows while it stays:

```
the panel has read what no hand can make since 11:32:54.170, 1.0 s: stick j1 up and down, left and right at once; stick j2 up and down, left and right at once; stick j3 up and down, left and right at once. Nothing from it is used until it reads right (a loose wire on the panel? control-panel.md s19)
```

and, when that run ended, a line like the first, `for 1.20 s (60
lines, none used)`.

A run cut short by the link dropping or the node stopping ends `until the
link dropped` or `until panel_keeper stopped`. Lines come 50 a second, so
a length is good to about 20 ms.

**Where to find it.** `panel_keeper` writes it to
`/tmp/arm_station_keeper.log`, which `run_panel_keeper.sh` empties at each
keeper start, and ROS writes the same lines to
`~/.ros/log/python3_<PID>_<ms>.log`, which stays (the keeper running on
2026-12-02, PID 1960: 1603 bytes in each, the same first lines). To list
every one, from a terminal:

```bash
find ~/.ros/log -maxdepth 1 -name 'python3_*.log' -mtime -7 -exec grep -H "no hand can make" {} +
```

(1.8 s over the 79,596 `python3_*` files there on 2026-12-02, tried with
another phrase.) The new driver test logs into its own temporary folder
(`ROS_LOG_DIR`), so anything found there is the panel's; four earlier
runs of it, before that, were removed from `~/.ros/log`.

### Evidence (2026-12-02, the OptiPlex, offscreen, the branch's worktree)

- `test_panel.py`, 22 new (167 in the file): what counts and what does not,
  with the board-flex pattern of s14 and each chip all pressed; a busy but
  possible panel (every button, every stick on a diagonal, each knob at an
  end) not refused; the knob's count restarted by a skip, against a reader
  not skipped; the log's lines, their length and count, the early line
  once, a run cut by the link; and a real `panel_driver` fed by a fake
  panel (good lines, 15 lines all LOW, good again), domain 89, with a
  listener on `/station/panel/joy` in a process of its own: no message
  holds Help / Freeze, the listener heard lines on both sides of the run,
  and the log says `(15 lines, none used)`.
- One break, on a scratch copy whose unbroken run passed: the driver's
  check switched off (`why = None`): 166 passed and the driver test
  failed, its listener having heard 15 messages with Help / Freeze held,
  as many as bad lines were sent. Run on the final code; the unbroken
  copy, 167 passed.
- `panel_driver` calling `PanelReader.skip()` is read from the code; the
  driver test sends no knob count.
- The whole `arm_station` suite, on the branch from `main` (`3281feb`),
  `~/arm_ws/install` linked into the worktree, domain 97: 3848 passed.
  A run before the link failed 24, all in `test_station_launcher.py`
  (`install is missing`), as s18's did.

### Not done, and not known

- **Never run against the panel.** Whether a flexed or turned-over board
  is caught is from the patterns s14 recorded, not from flexing it with
  this running.
- A glitch under 20 ms is the sender's debounce's to drop (s14, "Turned
  over"); this check sees only what gets past it. One whose pattern a
  hand could make (above) still goes through.
- Nothing on the screen says the panel's reads are being ignored, beyond
  what a dropped link shows after 0.5 s.

### When it is live

As s16 and s18: `arm_station` is a copy on the OptiPlex, so the icon's
next start builds it (D-081), and `panel_keeper` runs the new code from
its next start after that build: restart the computer (switch 1 off and
on), not a logout (s18).

## 20. Switch 1's loading screen says STANDBY until a station starts (BUILT 2026-12-02)

**Status: BUILT and tested offscreen on branch `standby-splash`, on the
OptiPlex, 2026-12-02. Never seen on the monitors.**

The user, 2026-12-02: "when loading screen is up but gui switch not turned
on, it should not say loading program. it should say like standby for
program start or something".

### What it says

| Started by | Until a station starts | Once one does |
|---|---|---|
| `panel_keeper`, for switch 1 (`--standby`) | ARM STATION, **STANDBY**, *Waiting for program start* | PLEASE WAIT, *Loading Program...*, on every monitor, said once in its log |
| `run_station.sh --splash` (the icon, a terminal) | PLEASE WAIT, *Loading Program...*, as before | the same |

"A station starts" is the keeper's own `station_here()` (s14): the
`run_station.sh` launcher by its arguments, or the GUI, `station`. The
loading screen asks it on its timer, every 0.5 s (`PARENT_CHECK_MS`, a
setting; the change was not timed on a monitor), so the words change as
switch 2's launcher appears, well before the station's windows take the
screen over (s16).

It never goes back to STANDBY by itself, and does not need to. A start
that fails ends the keeper's loading screen too (`run_station.sh`'s
`end_splash` ends the one named in `ARM_STATION_SPLASH_PID`), a station
that opens ends it at the hand-over, and either way the keeper then puts
up a fresh one, which says STANDBY, once no station runs (s16).

### What changed

- `ui/splash.py`: `SplashScreen` takes its headline (`headline=`, PLEASE
  WAIT unless told otherwise) and has `set_headline`. The station's own
  splash is unchanged.
- `ui/early_splash.py`: `--standby`; `SplashWindow(standby=)`,
  `to_loading()`, `Starting` and `follow`; and `say()`, below.
- `panel/keeper.py`: `splash_command` adds `--standby`. `station_here()`
  and the checks under it (`script_running`, `launcher_running`) moved here
  from `panel/node.py`, which imports them: `keeper.py` is the standard
  library alone, so the loading screen, which `run_station.sh` starts
  before ROS is sourced, asks the keeper's own question. Checked: imported
  under `env -i` with only `PYTHONPATH` set to `src/arm_station`, and
  `rclpy` not loaded.

### A loading screen nobody read stayed up for good

Found when a negative control (below) hung: the loading screen its test
had started, whose output was a pipe to the pytest the control's timeout
had killed, was still up minutes later, its `--parent` long gone. Probed
on a copy, with `--parent 1` so that its first look ends it:

| Its output | What it did |
|---|---|
| a pipe still read | exited 0 after 0.7 s, its last line `early_splash: its run_station.sh has gone` |
| the same pipe, closed after its first line | still running 5 s later, when the probe killed it |

Inferred, as its traceback went into that pipe: `look()` printed why
before `app.quit()`, the print raised `BrokenPipeError`, and the timer
fired on. That `look()` is `main`'s, unchanged; the new `follow()` printed
in the same timer before the parent check, so a print of its failing
would have stopped that check too. Every line now goes through `say()`,
which drops an `OSError`. Running for the keeper or `run_station.sh`, its
output is a file (`/tmp/arm_station_keeper_runs.log`, as the live one's
fd 1 showed; `arm_station_splash.log`), so there only a write that fails,
a full `/tmp` say, could have done it. Not seen.

### A crash once, not found again

The first run of `test_early_splash.py`, `test_startup_switches.py` and
`test_panel.py` together, at 11:05, ended in
`test_once_a_station_starts_every_monitor_says_loading_once`, at
`self.winId()`:

```
Fatal Python error: Segmentation fault
```

```
  File "/home/orbitalreach/arm_ws_branches/standby-splash/src/arm_station/arm_station/ui/early_splash.py", line 139 in show_maximized_on
```

Not again in 11 more runs of the same three files on the branch, 8 on
`main`, `test_early_splash.py` with Python's garbage collector at
threshold 1 on each checkout's own code, or the whole suite. The guess
was a reference cycle (each window's click handler holds the list of
windows) letting the collector free an old window inside a new one's
`winId()`; the stress run did not bear it out. Cause not found. One test
was found leaning on another, `test_the_loading_words_are_the_stations_own`
making a widget without the `qapp` fixture; it has it now. That it caused
the crash is not shown.

### Evidence (2026-12-02, the OptiPlex, offscreen, the branch's worktree)

- `test_early_splash.py`: 51 passed, `main`'s 43 and 8 new: STANDBY on
  switch 1's screen; the loading words the station's own; every monitor
  to the loading words once, never back; no STANDBY without `--standby`;
  `Starting` asking `station_here`; `main` following only when standing
  by; the keeper's command, run as a real process, saying it stands by;
  and its end with nobody reading its output. The keeper's command test
  now expects `--standby`.
- Eight breaks, each on a scratch copy with the sibling packages,
  `scripts`, `docs` and `install` linked beside it, whose unbroken run of
  `test_early_splash.py` and `test_startup_switches.py` passed 294, run on
  the final code: `to_loading` doing nothing (1 failed); the keeper's
  command without `--standby` (2); `Starting` never true (1); the window
  ignoring `standby` (2); `main` never calling `follow` (1, the source
  check alone: no real-process test sees a station start); `Starting`
  asking something else (1); `main` not saying it stands by (2); `say`
  letting the error through (1). Nothing of theirs was left running (read
  with `ps -C python3`).
- The whole `arm_station` suite, on the branch from `main` (`3281feb`),
  `~/arm_ws/install` linked into the worktree, domain 79 (another
  session's tests were on 97): 3834 passed.
- `ament_flake8` on the five changed files: no finding past `main`'s but
  the D codes, which `arm_station`'s docstrings do not follow anywhere.
  Two new E501s were fixed first.
- Drawn offscreen at 1920x1080 with `QWidget.grab()`: STANDBY and Waiting
  for program start in the places of PLEASE WAIT and Loading Program....

### When it is live

As s16 and s18: `arm_station` is a copy on the OptiPlex, so the next
start of the station (the icon, or switch 2) builds it (D-081), and the
keeper runs the new code from its next start after that build. The
keeper running when this was written (PID 1960) started at 10:55:55, 23 s
before the builds that installed `3281feb` (`log/build_2026-12-02_10-56-18`
to `-24`), so, inferred from those times, it runs neither `3281feb` nor
this: until it restarts, its loading screen says Loading Program..., as
before. After the build, switch 1 off and on.

### Lessons (2026-12-02)

- **A program that says why it quits, before quitting, can be kept up by
  the saying.** A print in a Qt timer, ahead of `app.quit()`, raised on a
  pipe nobody read, and the loading screen ticked on with its parent
  gone. Decide the quit first, or log through a call that cannot raise.
- **A test that reads a child's line with no deadline hangs where it
  should fail.** The keeper's command without `--standby` hung the
  controls' run for its whole 300 s and left that child running, found
  with `ps -C python3` and ended by its PID. `killed_after` now kills the
  child after 10 s, so the read returns nothing and the test fails.
- **A stress script in the scratchpad imported the installed
  `arm_station`** (CLAUDE.md's trap table, the `arm_station` row, once
  more): `TypeError: SplashWindow.__init__() got an unexpected keyword
  argument 'standby'` on the branch, and a pass for `main` that tested
  the install. Redone with the row's `sys.path.insert` and an assert on
  `__file__`.
- **A break written before an edit found its line gone.** One control's
  text was a `print` that `say()` had replaced; its count assert read 0
  and it stopped before writing. Write a break against the file as it is.
- **Three edit gates fired**, all stopped before writing (CLAUDE.md's
  list). The third renumbered this section from 19 to 20: another
  session's s19 (`5ff85db`) reached `main` while this was on its branch.

## 21. Switches 2, 4 and 6 after the solder repair (EMPIRICAL, 2026-12-04)

The panel came back from a teammate who had redone bad solder joints, and
switch 2 did not start the GUI (the user). Measured from the OptiPlex with
a listener on `/station/panel/joy`, the keeper's own publish, while the
user worked each control, 15:59 to 16:14. Three switches' wires had
rotated:

| Physical switch | Read as, on the old map | Pin |
|---|---|---|
| 2, SCREENS | `switch_4` | IR5.G |
| 4, LIGHTS | `switch_6` | IR4.H |
| 6, SCREEN MODE | `switch_2` | IR5.H |
| 3, CAMERA FEED; 5, REAL ARM | as before | IR5.E; IR5.F |

- **Switch 2** off, on, off: `switch_4` changed at 16:00:09, :11 and :13,
  and `switch_2` not at all. Switch 3 on and off just before, as a
  control: `switch_3` at 16:00:00 and :01.
- **Switches 6 and 4**, each off alone, about 2 s apart: `switch_2` at
  16:02:39, then `switch_6` at 16:02:41.
- **Switch 5** was read only in a run of three flips asked for in the
  order 4, 5, 6 (16:01:42 to :44), where `switch_5` changed in the
  middle: from that order and from 4 and 6 read alone, not flipped
  alone itself.
- **Every other control read where s14 puts it**, 16:11 to 16:14, in the
  order the user worked them: the big button, Forward and Backward, Open
  and Close, Swing left and right, Go home, Go to rest and Switch joint,
  both knobs left, middle, right, middle, each stick's four directions on
  its own axes, and Arm speed and Flashlight end to end. The gripper-spin
  knob read both ways (the keeper: `knob: count 4, 0 steps missed`); asked
  for 3 clicks one way and 3 back, the listener saw 4 `knob_ccw` presses
  and 1 `knob_cw`. Not looked into.
  Volume was not read: moved by accident before the listener logged axes.

`panel.yaml` now names IR5.G, IR4.H and IR5.H for switches 2, 4 and 6,
and `test_panel.py`'s `MEASURED_BUTTONS` with it. `flipped: [switch_6]`
names the switch, not the pin, so it follows switch 6 to IR5.H. Negative
control: `main`'s `test_panel.py`, run against the new `panel.yaml`,
failed 73 of 167, its pin test on exactly switches 2, 4 and 6 (the rest
follow from its rest line reading SCREEN MODE on).

### On the way (2026-12-04)

- **A wired connection disconnected from GNOME's network menu stays
  down when its cable goes back in.** At 15:37:14 NetworkManager logged
  `audit: op="device-disconnect" interface="eno1" ifindex=2 pid=1628 uid=1000 result="success"`,
  pid 1628 being `gnome-shell`, and `nmcli device show eno1` then said
  `GENERAL.AUTOCONNECT: no`: `panel-direct` did not come back, and the
  keeper logged `not reachable` from 15:37:15 to 15:57:22. `nmcli device
  set eno1 autoconnect yes`, with the cable in, brought it up by itself.
  A reboot puts the device's autoconnect back too.
- **The Wi-Fi dropping, which the user saw with the panel plugged in, is
  not a route.** `panel-direct` is never-default, a /32 with one /32
  route, and the hotspot is `172.20.10.0/28`. The journal has the USB
  Wi-Fi (`rtw88_8821cu`) disconnected 14 times, 15:33:51 to 15:51:22:
  five `CTRL-EVENT-DISCONNECTED ... reason=4 locally_generated=1`, each
  after `CTRL-EVENT-BEACON-LOSS` (15:38:22, 15:41:48, 15:46:15, 15:47:23,
  15:51:22), and nine `reason=3`, deauthenticating "by local choice".
  The 15:47:23 loss came with `eno1`'s link down (15:46:16 to 15:48:57),
  the other four with it up. After 15:57, all three cables in: one
  `BEACON-LOSS` (16:10:39) and no disconnect, to when this was written.
  The hotspot was on 2.4 GHz, channel 6, at 15:53. A first count here,
  "six", came from a journal search cut with `| tail -50`.
  Cause NOT FOUND. USB 3 noise from the Archer's
  RTL8153 adapter near the dongle is a guess, untested.
- **A mapping test can start the station, and on the real arm.** Switch
  6 flipped on (16:01:44) read as switch 2, and the keeper started the
  station at 16:01:45 with switch 5 already on, which a station starting
  takes as asking for the real arm (`panel/startup.py`): `mycobot_bridge`
  started at 16:02:19 and arm power read ON at 16:02:33. All 96 of the
  bridge's rate lines say `write 0.0 Hz`: nothing was sent to the arm.
  The screen arm was asked for at 16:10:28, and switch 5 read off at
  16:11:01 (inferred to be its turn off). Switch 6 off at 16:02:39,
  read as switch 2 off, did not close the station. Inferred: with the
  real arm standing the GUI asks first (`panel/startup.py`'s docstring:
  `ui/startup_link.py`), and whether its box showed nobody looked.
  Before working switches whose wires may have moved, turn switch 5
  off.

## 22. The lights, measured (EMPIRICAL, 2026-12-04)

`scripts/panel_output_check.sh`, run by the user from the OptiPlex with
the station open, lit each of the 24 outputs in turn from the panel's Pi,
and the user typed what lit (`/tmp/panel_output_check-20261204-164558.log`
on the OptiPlex). The middle column is as typed:

| Output | The user typed | `panel.yaml` |
|---|---|---|
| OR1.QA | F | `F` |
| OR1.QB | open gripper | `a4` |
| OR1.QC | close gripper | `a2` |
| OR1.QD | forward | `forward` |
| OR1.QE | backwared | `backward` |
| OR1.QF | go home | `square_3` |
| OR1.QG | C | `C` |
| OR1.QH | go rest | `square_2` |
| OR2.QA | A | `A` |
| OR2.QB | control mode toggle swtich | `mode`, the right 3-way knob |
| OR2.QC | help/freeze | `big`, the big button (read so: no help light lit) |
| OR2.QD | switch joint button | `square_1` |
| OR2.QE | 3 | `G` (read so: the one letter of A-J not otherwise named) |
| OR2.QF | light B | `B` |
| OR2.QG | D | `D` |
| OR2.QH | arm position head mode switch | `head`, the left 3-way knob |
| OR3.QA | (nothing) | free |
| OR3.QB | E | `E` |
| OR3.QC | J | `J` |
| OR3.QD | I | `I` |
| OR3.QE | H | `H` |
| OR3.QF, QG, QH | (nothing) | free |

All off: all dark. Asked at the end which light had never come on, the
user named none. 20 outputs lit, one light each, and every light name
the station has but `help` is among them.

- **The panel has no help light.** The plan's `help` (s11, the user's
  "another led that turns on when the help button is pressed") lit on no
  output, so `panel.yaml` leaves it out. `wiring.lights_line` leaves out
  a light the map does not place, so the GUI's `help` pattern goes
  nowhere; `test_startup_switches.py` now asserts it is unplaced. The big
  button's own light does its job since s23.
- **Two answers are read, not typed**: "3" as G and "help/freeze" as the
  big button's own light (the table). Neither was confirmed by the user
  before this was written.
- **`panel.yaml` and `test_startup_switches.py`'s `MEASURED_LIGHTS`** hold
  the map; the latter is written out, not read from the YAML.
- **The sender drives the lights only with `--outputs`**, which the Pi's
  service was installed without (s15, "Left out until the lights' wiring
  is checked"). `scripts/panel-sender.service` now has `--outputs 24
  --boot-light 8` (light A, OR2.QA, for `own_pattern` while no station
  is heard). On the Pi only once it is copied there: s15's table says
  how the unit is installed.

### On the way (2026-12-04)

- **A lights message on the OptiPlex lit nothing**, before this check:
  `/station/panel/lights` with A alone on, published beside the GUI's
  (the topic had two publishers). The Pi's sender, without `--outputs`,
  drives no light, and the 12 V was unplugged too (below): either
  would have done it, and the message's arrival at the keeper was not
  read.
- **The first run of the check lit nothing on any output**: the lights'
  own 12 V supply was not plugged in (the user, after the run). With
  every output dark, check the 12 V before the map.
- **The teammate had stopped our sender to run her own light test** (the
  user, relaying her: the Pi "couldnt share"). What clashed was not
  looked into. With `--outputs` the sender drives GPIO 17, 18, 22 and 27
  itself, so her `led_test.py` and `button_led_test.py`, and
  `panel_output_check.py`, run only with it stopped
  (`sudo systemctl stop panel-sender`, then `start`).

## 23. Help in either position of switch 6, and its light on while it holds (BUILT 2026-12-04)

The user, 2026-12-04: "can we make help button on panel work regardless of
if swtich 6 is flipped. and can you make it stay red when the estop is on".

"The estop" is read as Help / Freeze's own freeze, teleop's
`/arm_teleop/halted`, not the enclosure's emergency stop (`enclosure.md`),
which cuts the arm's power and which teleop does not report. Read so, not
asked.

### Before

- **Flying (switch 6 on)**, Help toggled teleop's freeze on `/joy`. The
  station open on the real arm that afternoon logged six `HALTED - press
  again to resume`, 17:09:14 to 17:15:49, each followed by `resuming`
  (`/tmp/arm_station_stack.log` on the OptiPlex). Which position switch 6
  was in for each, the log does not say.
- **In SCREEN MODE (switch 6 off)** the press never reached `/joy`, where
  it would let go of SCREEN MODE's freeze, and `ScreenFreeze` only marked
  the freeze as Help's: a second press did nothing. So Help could not let
  go from SCREEN MODE, and two presses there still left the arm frozen
  after it (from the code, and the new tests failing on it, below; not
  seen on the panel).
- **The big button's light** was lit only while held. The help light,
  which showed the freeze, is on no output (s22).

### Now

| Switch 6 | Help | The arm | The big button's light | E |
|---|---|---|---|---|
| On, flying | pressed | frozen | on | on |
| On | pressed again | let go | off | off |
| Off, SCREEN MODE (the arm free before) | not pressed | frozen, SCREEN MODE's own | off | on |
| Off | pressed | frozen | on | on |
| Off | pressed again | frozen | off | on |
| Turned on, after Help left on | | stays frozen | on | on |
| Turned on, after Help left off | | let go | off | off |

- **Help in SCREEN MODE toggles Help's freeze**, as it does flying
  (`control/screen_nav.py`, `ScreenFreeze.freeze_pressed`). The arm stays
  frozen while SCREEN MODE is on either way; each press changes whether
  SCREEN MODE lets it go as it ends. A freeze from before SCREEN MODE
  (Help, flying) is let go by a Help in it.
- **An arm let go while SCREEN MODE is on** (STOP on the screen, a new arm
  stack) is frozen again, as before, and that freeze is now SCREEN MODE's
  own, let go as it ends: whoever let go wanted the arm free. Before, it
  kept whoever had frozen it first.
- **The big button's light** is on while held, as before, and while Help's
  freeze is on (`panel/startup.py`, `help_on`): the arm frozen, SCREEN
  MODE's own freeze left out. Flying, that is every freeze, STOP on the
  screen's included, since one toggle on `/joy` is both. In SCREEN MODE,
  where the arm is always frozen, it shows each Help press. E still shows
  every freeze, and the station's `help` light follows `help_on` too.
- **Leaving SCREEN MODE does not flash it.** Between SCREEN MODE's let-go
  and teleop's answer the arm is still frozen, and without
  `ScreenFreeze.letting_go` the light would come on for that moment.
- `ui/screen_mode.py` tells the lights whether Help's freeze is on
  (`on_help`, the fact `help_frozen`), worked out from its own copy of
  teleop's word (Lessons, below).

### Evidence (2026-12-04, the OptiPlex, offscreen, the branch's worktree)

- `test_startup_switches.py`'s `HelpRig` puts `panel.yaml`'s own layout
  through the mapper, SCREEN MODE and the lights' controller, wired as
  `station_app.py` wires them, with teleop faked: it answers after each
  panel message, never inside the call that asked, and reaches SCREEN
  MODE before the lights, the station's order. Five tests: Help flying;
  Help three times in SCREEN MODE and back to flying; a freeze from flying
  let go in SCREEN MODE; no flash leaving SCREEN MODE, read at every
  redraw, each of which the station publishes to the panel; and Help with
  the screen in charge.
- 18 new tests in all, in `test_screen_nav.py`, `test_screen_mode.py` and
  `test_startup_switches.py`. Run against `main`'s code, the three files
  failed 16 of 309. The two that passed there could not fail on it: a Help
  while teleop has not answered, which asks for the freeze in both, and
  the flash, since `main` never kept the light on. On a copy of the branch
  whose `holds` left out `letting_go`, the flash test and two more failed
  (3 of 309); the unbroken copy passed 309.
- The whole `arm_station` suite: 3920 passed (offscreen, from the worktree with `~/arm_ws/install` linked in, on a private ROS domain).

### Lessons (2026-12-04)

- **Two facts from two slots on one signal are half-updated between
  them.** The first build told the lights whose freeze it was
  (`screen_holds`) and read teleop's `halted` beside it. `station_app.py`
  connects `/arm_teleop/halted` to SCREEN MODE before the lights, so as
  SCREEN MODE let go the lights saw "not SCREEN MODE's" with "frozen"
  still, and the big button's light came on for one redraw. The rig, made
  to record every redraw, read `['off', 'on', 'off']`; its first version
  read the light only once both had landed, and passed. Found on reading
  the diff, not on the panel. SCREEN MODE now works out the one fact the
  light needs from its own copy (`ScreenFreeze.help_frozen`).

### Not done, and not known

- **Not tried on the panel**, nor with the station's real teleop: the
  rig's teleop is faked.
- **Whether a child reads the light the same way.** In SCREEN MODE the arm
  is frozen with the big button dark; E says frozen.

### When it is live

`arm_station` is a copy install on the OptiPlex (2026-12-04), and
`run_station.sh` builds the workspace when `src/` has changed
(`install_sync.py`), so at the station's first start after the merge,
from switch 2 or the icon. A station already open keeps the old code.

## 24. The displays: checked, and drawn by the station (BUILT 2026-12-04)

The user, 2026-12-04: "can we do seven segment displays". The teammate had
built and wired them to section 10's plan (her diagram's page 5: three
MAX7219s on the output board, GPIO 10, 11 and 8 through a 74HCT125, each
display on its own 12 pins); nothing had ever sent them anything (s12).

### The check (EMPIRICAL, 2026-12-04)

`scripts/panel_display_check.sh`, started by the user on the OptiPlex at
17:28:20 (its log's name), showed each pattern from the panel's Pi, and
the user typed what they saw
(`/tmp/panel_display_check-20261204-172820.log` on the OptiPlex):

| Step | Shown | The user typed |
|---|---|---|
| all off | every chip blank | (Enter: as asked) |
| all on | display test, every segment | (Enter: as asked) |
| MAX 1 | 1111, the others blank | speed |
| MAX 2 | 2222, the others blank | period in mission |
| MAX 3 | 3333, the others blank | current time |
| 1234 | 1.2.3.4. on all three | period in mission missingdots. thats okay, just make a note for now. speed 4 is missing a segment, but thats okay. ignore for now, hjust make anote |
| 5678 | 5678 on all three | 7 on speed is missing a segment. make a note, ignore for now |

- **Each chip drives the display the panel's label names**: MAX 1 (first
  in the chain, its DIN the Pi's) the speed, MAX 2 the mission's time,
  MAX 3 the time of day. That is section 3's numbering backwards (its
  display 1 is the time). `panel.yaml`'s `display_chain:` and `displays:`
  hold it, and `test_panel_displays.py`'s `MEASURED_DISPLAYS`.
- **Noted, not looked into** (the user: "ignore for now"): the mission
  display's decimal points did not light in 1.2.3.4.; on the speed display
  one segment of the 4 (its rightmost digit there) and one of the 7 (its
  third digit in 5678) did not. Which segment, and whether every time,
  was not asked. At the display test step before, the user pressed
  Enter, which its prompt asked for when every segment was lit.
- Until the mission display's dots light, its time reads ` 512` for 5:12.

### What each shows, and how it gets there (BUILT, not yet on the Pi)

What each shows is section 3's, the user's of 2026-10-15:

| Display | Shows | From |
|---|---|---|
| time (MAX 3) | The time of day, 12-hour, the hours' last dot for the colon: ` 5.31` | The OptiPlex's clock, in `panel_driver` |
| mission (MAX 2) | The mission's time, minutes and seconds the same way (` 5.12`; 99.59 at most): from START MISSION to MISSION ACCOMPLISHED or the mission list, then held until the next START MISSION. Back to the briefing and START MISSION again does not start it over. 0.00 before any mission; blank while no GUI runs | The GUI's `MissionTimer` (`panel/displays.py`), from the mission panel's signals, on `/station/mission_clock` (`arm_interfaces/MissionClock`, latched): the time at a wall-clock stamp, and whether it still runs |
| speed (MAX 1) | The gripper tip's speed in mm/s, over the last 0.5 s; blank while no arm runs | TF, `base_link` to `tcp`, read by `panel_driver` 10 times a second. Both arms' `/joint_states` come from ros2_control at 100 Hz moving or not, so TF that stops is an arm that has gone. On the real arm TF is the commanded pose, so this is the commanded speed |

- **Chosen here, not asked**: the 12-hour clock; 99.59 as the most; 0.00
  before any mission; the speed's 10 reads a second, its 0.5 s window and
  a new number at most 4 times a second (ESTIMATED, first choices); full
  brightness (15 of the chips' 16 steps: the diagram's ISET resistors,
  "30/68 kOhm", already give less current than the usual 10 kOhm).
- **The panel stays dumb.** `panel_driver` (and `panel_keeper`, the same
  program) draws the digits and sends `DISPLAYS seg=` with one byte a
  digit in hex, in the chips' own segment order (DP A B C D E F G), MAX 1's
  leftmost digit first, on each change and twice a second, beside the
  LIGHTS line. `panel_sender.py --displays 3` shifts them into the chips.
  With no DISPLAYS line for 2 s it shows dashes; stopped, it leaves them
  dark.
- **The Pi writes only the digit rows that change, and one register every
  0.1 s besides, in turn**, so every setting and digit is sent again
  within 0.9 s. A MAX7219 a spike has upset comes right on its own, and no
  write holds up the scan that counts the knob for long. How long a write
  takes on the Pi 3 B+ is not measured: the sender's STATUS line now says
  the longest, every 10 s. Watch it, and the knob's missed steps
  (`encmiss`), once it runs there.
- **The check and the sender cannot run together any more** once the
  sender has `--displays`: both drive GPIO 8, 10 and 11. Stop the sender
  first (`sudo systemctl stop panel-sender`, then `start`).

### Making it live

1. **The OptiPlex builds `arm_interfaces` and `arm_station`**
   (`MissionClock` is new), with the station closed and before step 2:
   the keeper runs what is installed when it starts, and the icon's own
   build (D-081) comes only at the station's start, after the keeper's.
   From `~/arm_ws`, `colcon build --packages-select arm_interfaces
   arm_station`, with no `--symlink-install`: `arm_station` is a copy
   here (2026-12-04, plain files under `install/arm_station`).
   A GUI without the new `arm_interfaces` says so in its terminal and
   leaves the mission display blank; the rest runs.
2. **`panel_keeper` restarts**: it is `panel_driver`. Reboot; not a logout
   (s18).
3. **The panel's Pi gets the new sender and unit** (`scripts/panel-sender.service`
   now ends `--displays 3`). From the OptiPlex, the Pi's password at each
   prompt, keeping the old two beside them:

   ```bash
   scp ~/arm_ws/scripts/panel_sender.py ~/arm_ws/scripts/panel-sender.service pi@192.168.0.73:/tmp/
   ssh -t pi@192.168.0.73 'cp ~/arm_panel/panel_sender.py ~/arm_panel/panel_sender.py.pre-displays && cp /etc/systemd/system/panel-sender.service ~/arm_panel/panel-sender.service.pre-displays && cp /tmp/panel_sender.py ~/arm_panel/ && sudo cp /tmp/panel-sender.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl restart panel-sender && systemctl --no-pager status panel-sender | head -5'
   ```

   To undo: copy the two `.pre-displays` files back, `daemon-reload`, and
   restart. What it should show, not yet seen: dashes on all three as
   the sender starts, then the time once the station's driver connects.

### Evidence (2026-12-04, the OptiPlex, the branch's worktree)

- `test_panel_displays.py`: 58 passed, `arm_interfaces` built into the
  worktree. Among them a real `panel_driver` against a fake panel on a
  private domain, with the test publishing a stopped mission clock at
  5:12 and TF moving at 37 mm/s: its DISPLAYS line read ` 5.12`, `  37`
  and the time.
- Eight breaks, each on a copy, each failing its own test. Seven on a
  copy whose unbroken run passed 58: the chain shifted in the wrong order
  (4 failed); the sender's refresh never sent; the driver sending no
  DISPLAYS line; the driver with no TF; the speed not starting over on a
  stamp that went back; a running mission not counting on; `speed` and
  `time` swapped in `panel.yaml` (3 failed). The eighth, START MISSION
  again restarting the clock, after the guard in the lessons below was
  removed, against an unbroken run of the 57 tests other than the real
  driver's.
- The check script, before it was run, against a model of three chained
  MAX7219s (a fake `RPi.GPIO`): each step as asked, and a copy with the
  chain order flipped put 1111 on MAX 3.

### Lessons

- **A guard that can never decide is a claim.** The mission timer's
  START MISSION guard first read `not armed or already running`. Broken on
  a copy, the "already running" half changed nothing: starting clears
  `armed`, so it could never be what stopped a restart, and no test could
  tell it was gone. It was removed, and the break moved to the line that
  does the work (clearing `armed`), which its test catches.
- The display check put the displays' order on the record before any code
  depended on it: the chain runs opposite to section 3's numbering, which
  a map written from the plan would have had backwards.

## 25. The faceplate's printed names (from a picture, 2026-12-05)

The user sent a picture of the artwork printed on the panel's top
(`control-panel/faceplate-2026-12-05.jpg`, 684x540, their
`Downloads/control panel.jpg`) and asked for the manual's and the GUI's
labels to follow it. Every part has a printed name. This section maps
each to the station's names. The manual's Control Panel page and its
Mission Manual use the printed names since the manual repo's `0cfa4d4`,
with a copy of the picture carrying the page's own numbers and letters
(`docs/operate/images/control-panel-labelled.jpg` there). Nothing in this
repo's code changed: which of the screen's names should follow the panel
is the user's to decide, from the list below.

**Read from a small picture.** The knobs' position words are 3-4 rows of
the picture tall (rows reading above 70 of 255, over a background of
about 25-50: HAND 67-69, ASSEMBLY 75-78), where a switch's name is 7
(MONITORS, 113-119), and enlarging them adds nothing. LOOK DOWN / FREE / LOOK FORWARD and
DIRECT / HAND / ASSEMBLY are likely readings, **unconfirmed** (the user,
2026-12-05: "Not sure: mark unconfirmed"). Every other name reads
cleanly. No sharper copy was found in the user's Downloads. The preview
there of 2026-10-23
(`Read Orbital_Reach_Panel_preview_19x15_joysticks_rotated.png`: J1
Translate, J2 Lift/Yaw and J3 Wrist in one row, Task and Aux squares) is
an older layout and settles nothing.

### The map

The user, 2026-12-05: "assume for now the picture i sent you is
correct". Matched by name and by order (switches top to bottom, lights
left to right), not by anything worked on the panel. "Manual" is the
manual page's number or letter.

| Region | Printed | `panel.yaml` | The station's name (on screen, where it shows) | Manual |
|---|---|---|---|---|
| top left | OFF / ON | `switch_1` | POWER | 1 |
| SYSTEMS | MONITORS | `switch_2` | SCREENS | 2 |
| | CAMERA | `switch_3` | CAMERA FEED (Startup switches: `3  CAMERA FEED`) | 3 |
| | LIGHTS | `switch_4` | LIGHTS | 4 |
| | CONTROL ARM | `switch_5` | REAL ARM (`5  REAL ARM`) | 5 |
| | INPUT | `switch_6` | SCREEN MODE (its banner: `SCREEN MODE  -  the arm is frozen`) | 6 |
| | five lights, unnamed | F-J | F-J | F-J |
| STATUS & MODE | COMPUTER | light A | `A  STATION COMPUTER` | A |
| | CAMERA | light B | `B  CAMERA COMPUTER` | B |
| | ARM | light C | `C  ARM` | C |
| | ENCLOSURE | light D | `D  DOOR` | D |
| | HELP | light E | `E  FROZEN` | E |
| | ARM POSITION: LOOK DOWN / FREE / LOOK FORWARD | `head_left` / `_middle` / `_right` | Head mode: Downward / Free / Horizontal | 17 |
| | CONTROL MODE: DIRECT / HAND / ASSEMBLY | `mode_left` / `_middle` / `_right` | Single joint mode / Manual mode / Assisted mode | 18 |
| MISSION | CURRENT TIME | display `time` (MAX3) | none | K |
| | PERIOD IN MISSION | display `mission` (MAX2) | none | L |
| | SPEED (display) | display `speed` (MAX1) | none | M |
| | LIGHTS slider, DIM to BRIGHT | `pot_3` | Flashlight | 25 |
| | AUDIO slider, SOFT to LOUD | `pot_1` | Volume | 23 |
| | SPEED slider, SLOW to FAST | `pot_2`, `bands: speed` | Speed: Slow / Normal / Fast (the screen's Fastest the panel has not) | 24 |
| | SWITCH JOINT | `square_1` | none (Single joint mode's Pick a joint buttons) | 13 |
| | GO REST | `square_2` | GO TO REST POSE | 12 |
| | GO HOME | `square_3` | GO HOME | 11 |
| top right | HELP | `big` | STOP | 14 |
| ARM | TURN LEFT | `a3` | Swing (a slider) | 15 |
| | TURN RIGHT | `a1` | Swing | 16 |
| | TILT/TURN: TILT UP, TILT DOWN, TURN LEFT, TURN RIGHT | `j1` | Tilt and turn | 22 |
| FLIGHT | ROTATE, LEFT and RIGHT | `knob` | Spin (a slider) | 19 |
| | OPEN GRIPPER | `a4` | Open | 7 |
| | CLOSE GRIPPER | `a2` | Close | 8 |
| | BIG MOVE: FORWARD, BACK, LEFT, RIGHT | `j2` | Local move | 20 |
| | FORWARD | `forward` | Forward and back (a slider) | 9 |
| | BACK | `backward` | Forward and back | 10 |
| | SMALL MOVE: FORWARD, BACK, LEFT, RIGHT | `j3` | Global move | 21 |

### Left open (the user, 2026-12-05)

- **The screen's names.** Asked how far the screen should follow the
  printed words, the user asked for the differences to be listed first:
  "list the discrepancies out for me so i can see better and decide that
  way". The table above is that list.
- **BIG MOVE and SMALL MOVE.** In the picture BIG MOVE is FLIGHT's
  middle stick and SMALL MOVE its right-hand one. With `fc370bf`'s map
  (the user, 2026-12-04: Local move on the middle stick, Global move far
  right) that puts Local move, the gripper sliding, under BIG MOVE, and
  Global move, the whole arm turning on its base, under SMALL MOVE: the
  other way round from what the names suggest. And both sticks print
  FORWARD and BACK on their up and down, where Local move's up and down
  are the gripper's up and down and Global move's tip the wrist. The
  user: "ignore this for now but make a note. assume for now the picture
  i sent you is correct". `panel.yaml` is unchanged, and the manual says
  what each stick does now.
- **Where each wired stick sits.** `panel.yaml`'s comments call `j1`
  far left (2026-10-24), `j2` the middle and `j3` far right
  (2026-12-04). The faceplate has two sticks in FLIGHT and TILT/TURN up
  in ARM, at the right. The map above takes TILT/TURN as
  `j1` by its name, and BIG MOVE and SMALL MOVE as `j2` and `j3` by
  `fc370bf`'s "middle" and "far right". Nobody has looked on the panel.
- **Light E.** Section 22 named its output (`OR3.QB`) "E, frozen", the
  user's words, and section 23 says the panel has no help light. The
  faceplate prints that light HELP. `lights()` lights it whenever
  `/arm_teleop/halted` is set, and SCREEN MODE sets it (s13, from the
  code, not seen), so in SCREEN MODE the light printed HELP is on
  throughout. Whether it should show only Help's own freeze is the
  user's to decide. If so, that light is already worked out:
  `startup.HELP_LIGHT`, `help`, shows `help_on`, as the big button's own
  light does, and `wiring.outputs.lights` could name `help` on `OR3.QB`
  in place of `E` (not tried).
- **The sliders are printed sideways**, DIM, SOFT and SLOW at the left.
  Section 14 found them wired top to bottom; which end of the printed
  slot reads 0 has not been checked against the printing. The manual
  takes the printed ends as the ends the station reads.
- **LIGHTS twice.** Switch 4 is the room's lights; the LIGHTS slider is
  `pot_3`, the flashlight on the arm. The manual says so beside each.

## 26. Replacing the panel's computer (2026-12-08, FORWARD-LOOKING)

> Written on the dev laptop. `scripts/new_panel_pi_setup.py` was rehearsed
> against a pretend Pi (`src/arm_station/test/test_new_panel_pi_setup.py`,
> 16 tests; six breaks of the program on a scratch copy, each failing 2 to
> 6 of them). **Never run on the panel's Pi.** The teachers' steps are the
> manual's "Control Panel Computer Replacement".

The user, 2026-12-07, asked for a way to replace each computer in the
exhibit, "including what to plug in where".

**An old card in a new Pi needs nothing.** On 2026-12-01 the panel's card
moved from the Pi 1 B+ to a Pi 3 B+ and ran as it was: the same host key,
hostname and fallback address (s14). Nothing reaches the Pi by its board's
MAC: it is on the direct cable at `192.168.0.73`, taken from its card.
The program's `--check` confirms such a card.

**A new card** is written with Raspberry Pi Imager (the user `pi`, SSH on,
a password; the manual's steps), and then the program, on the station
computer, with the panel's cable in its built-in port:

1. **This computer**: the station closed, `192.168.0.221` up on the panel's
   port (else: `new_station_setup.py` first), and that port's MAC.
2. **Find it**: at `192.168.0.73`, else a Raspberry Pi MAC among the
   cable's IPv6 link-local neighbours (`ping -6 ff02::1%<port>`, then `ip -6
   neigh`), as `demo-laptop.md` reached the old Pi before its fallback.
3. **Log in** by password, always: the Pi refuses the station's key (s14),
   and this program does not add it, the Pi being the teammate's. A
   throwaway `known_hosts`, since a new card's host key is new.
4. **Set it up**, each only when missing, s15's table exactly: the sender
   (`~/arm_panel/panel_sender.py`), its service with `--wake-mac` set to
   THIS station computer's port (not the repo's copy, which names the
   OptiPlex's), enabled, and the halt hook, mode 755; config.txt's two I2C
   lines (`/boot/firmware/config.txt` where that exists, else
   `/boot/config.txt`); the fixed address, as `demo-laptop.md` s2's dhcpcd
   fallback on a card that runs dhcpcd, else a NetworkManager profile
   `panel-cable` with `192.168.0.73/24` (not brought up: the login may be on
   the link-local address it would change). Each changed file is backed up
   once, as `<name>.before-panel-setup`.
5. **Restart it**, when anything changed or the sender is not running, and
   wait for it at `192.168.0.73`.
6. **Check it**: the service active, and the sender's `RAW` lines read on
   port 9200 for 3 s (a `-` in `adc=` is a warning); then the Pi's host
   keys written into the station's `known_hosts` for `.73`, because
   `panel/starter.py`'s `StrictHostKeyChecking=accept-new` refuses a key
   that changed.

**The Python modules are the one thing it cannot add.** `panel_sender.py`
imports `RPi.GPIO` and `smbus`, and the Pi has no internet on its cable. A
card without them is named, with `sudo apt install -y python3-rpi.gpio
python3-smbus` to run where the Pi has internet. The card there now has
both, since the sender runs on it (s15).

### Not known

- Which Raspberry Pi OS a new card should carry. The card there now is
  Raspberry Pi OS 11 (Bullseye) with the desktop (s9); whether Imager still
  offers it, and whether a newer one ships `RPi.GPIO` and `smbus`, was not
  looked into.
- Whether a newer Raspberry Pi OS lets the first user, made by Imager, use
  `sudo -n` (the card there now has `/etc/sudoers.d/010_pi-nopasswd`, s15).
  Without it the program sends the password to `sudo -S`, tried only
  against the pretend Pi.
- How the panel's wires go onto a new Pi's header. They went from the Pi 1
  B+ to the Pi 3 B+, which have the same 40-pin header, by 2026-12-01
  (s14); who moved them, and how, is not recorded.
