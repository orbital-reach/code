# The physical control panel

> **STATUS: FORWARD-LOOKING INTENT.** Nothing here is built or measured. It
> is the plan of 2026-10-15, made before the panel's hardware exists and
> before anyone knows whether it will be a Pi or an Arduino, on USB or on the
> switch. Every topic marked "new" is a proposal, not a contract. When a part
> is built, its evidence goes in the roadmap and its seams in
> `station-contracts.md`, and this banner says which sections became
> EMPIRICAL. The design: D-040 in `station-decisions.md`. What is next: the
> roadmap's "Physical control panel" section.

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

The user is not wiring it. Section 6 is what the station needs from it.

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
| Mode switch | One joint / Point the head / Assisted | `/arm_teleop/set_mode` | Assisted does not exist: there the arm holds still and the log says so. Fly the hand is retired (D-041) |
| Pot 1 | The station host's output volume | The `sound` node owns the speakers (D-033) | A volume request the sound node applies to the output device (`wpctl set-volume @DEFAULT_AUDIO_SINK@`), never to its own streams: WirePlumber remembers stream volumes (`sound.md`) |
| Pot 2 | Speed, in three bands with some hysteresis | Absolute buttons 15-17 (D-022) | Re-asserted after a restart, because every start is Normal. D-022 rejected a continuous slider; three bands that press absolute buttons is what it chose |
| Pot 3 | Undecided | none | Read and published, used by nothing yet |
| Door sensor | L4 on, and the real arm freezes while the door is open (user, 2026-10-15); the screen arm keeps working. Works even when the panel is ignored | none | DOOR SENSOR OFF, a setting behind the PIN, switches its effect off when the sensor breaks (user, 2026-10-15). Wiring is a builder question. Call it `door`: "enclosure" already means the virtual walls (`/arm_teleop/enclosure`) |

### Outputs

| Output | Shows | Comes from | New |
|---|---|---|---|
| L1 station host | Blinks while the host boots; solid once it is up | The panel's own firmware: blink until the station's first line, solid while lines arrive | None on the station side beyond sending lines |
| L2 cameras | Blinks while the camera computer is waking or booting, or is up with a feed missing; solid when up and every feed is live | `/station/camera_pi/power` (`UP`, `WAKING`, `BOOTING`...) | Feed liveness on a topic: today only the GUI knows (`cameras/registry.py`) |
| L3 arm | Solid whenever an arm is on and ready to fly, **the screen arm included** (user, 2026-10-15): `ON`, `ON_PARKED`, `ON_SCREEN`. Blinks while starting, connecting, parking or swapping; off at `OFF` | `/station/arm/power` | None |
| L4 door | Door open | The door sensor | None |
| L5 help | The help latch | The help latch | None |
| Display 1 | The time of day | The host's clock | None |
| Display 2 | Runs from the press of START MISSION; stops at MISSION ACCOMPLISHED or on going back to the mission list (user, 2026-10-15). Until the next START MISSION it shows that last time | Only inside the GUI today (`MissionPanel`'s `step_changed(0)`, `mission_completed`, `mission_closed`) | A mission start and stop on a typed topic: the long-planned `/station/mission_event`, never built |
| Display 3 | The gripper's speed, in mm/s (user, 2026-10-15) | Nothing publishes it. The TF `base_link` to `tcp` has it | The `panel` node works it out from TF and smooths it. On the real arm `/joint_states` is the commanded pose, not a measurement (`mycobot_bridge.py`), so this is the commanded speed. For scale, full stick on Normal is 0.037 m/s by `cartesian_teleop`'s `linear_scale`: from code, not measured |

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
| `door` | 1 = open, if the door sensor is wired to the panel |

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
   design give the panel standby power?
2. How does the panel turn the station computer on: its power-button
   header, or the computer set to start when its power comes back?
3. Who switches the monitors' power: a relay on the panel, or the computer?
4. Are the joysticks analog or digital (microswitch, 8-way)? Digital means
   full speed or nothing.
5. Is the door sensor wired to the panel? Is the overhead teacher light?
6. How many digits does each display have, and is there a colon?
7. How many steps per turn does the encoder have?
8. USB or Ethernet, and which board?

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
