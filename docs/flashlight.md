# The flashlight

> STATUS: MIXED, 2026-11-02. EMPIRICAL: the wiring lit the real flashlight
> from a test sketch (section 2); the firmware is on the board and answered
> the repo's relay on the OptiPlex (section 3); the relay, the driver and
> the GUI pass their tests, and the installed driver ran end to end against
> a fake board (section 8); the station's driver reached it through the
> Jetson (section 4). **NOT YET DONE: the real light seen following the
> slider, and the twin's spotlight seen dimming in a running Gazebo.**
> **2026-11-05: the board switches the magnet too (D-058)**: `MAGNET ON` and
> `MAGNET OFF` in the firmware (section 3), run on the real board through
> the drivers (`electromagnet.md` s10).
> **2026-11-06: and reads the enclosure door's switch (D-061)**: section 10.
> The door seen from the real board on the OptiPlex's USB, through the
> repo's relay and the installed driver; not yet seen in the GUI.
> **2026-11-07: a vibration sensor on D34 (D-065)**: section 11. Read on
> the bench; since D-065 the driver streams it to the ARM SHAKE camera
> tile, tested against a fake board, not yet seen in the station.
> Decision: D-056 in `station-decisions.md`.

## 0. Switching it on

It is off until this machine has `~/.config/arm_station/flashlight.toml`:

```toml
# Where the flashlight's ESP32 is plugged in (D-056):
# "local" for this machine's USB, "jetson" for the arm's (MYCOBOT_HOST, ros.env).
board = "local"
# The serial port. "auto" finds the one CP210x; with two, name it (section 7).
device = "auto"
```

Then restart the station. `run_station.sh --check` says whether it found the
file. **The station host has one since 2026-11-02, with `board = "jetson"`.** Without it, the slider is still there and still lights the screen
arm's spotlight (section 6), and nothing says the flashlight is missing.

## 1. What it is

A cheap three-AAA flashlight, its batteries out, wired to an ESP32 that dims
it, for a mount on the arm (the user: it will be part of the camera mount,
not yet in the GUI). The user asked for a slider in the GUI and "the usual
log that says whether the flashlight is connected", and said one of the
physical control panel's sliders will drive it too.

```
CONTROLS slider --/station/flashlight/level--> twin_scene's spotlight (either arm)
 (ui/flashlight.py)  Float32 0..1, latched
        |
     RealLight: the slider's level while the real arm is flown, else 0
        |
        +--/station/flashlight/real_level--> flashlight_driver --> flashlight_relay
                    Float32 0..1, latched           |              (here, or on the
                                                    |               Jetson over ssh)
   MISSION LOG <--/station/flashlight/state---------+                     |
                  String ONLINE / OFFLINE, latched                   USB serial
                                                                          |
                                                           ESP32 -> 2N3904 -> LED
```

**The real light follows only the real arm.** The user, 2026-11-02: "the
real flashlight should only be controlled when controlling the real arm (but
the sim flashlight should be controlled in both scenarios - real and sim)".
So the GUI sends the real light the slider's level only while arm_power says
the real arm is flown (`ON` or `ON_PARKED`, the `CONNECTED` the ARM POSES menu
uses), and dark otherwise: switching to the screen arm puts it out, and
switching back brings it to where the slider is. The screen arm's spotlight
follows the slider either way. Where there is no `arm_power` (no plug in
`ros.env`), nothing says which arm is flown, so the real light is never sent
a level.

## 2. Wiring - EMPIRICAL (the user, 2026-11-02)

The board is the ESP32 DevKit that was the magnet's (`88:57:21:b3:5c:84`,
`ESP32-D0WD-V3` rev 3.1, read by esptool 2026-11-02). Labels as printed on
the board (`docs/pinouts/README.md`): **D27**, **VIN** (the 5 V pin, not
printed "5V") and **GND**, all on the edge with D25 and D26.

| # | From | To |
|---|---|---|
| 1 | ESP32 **VIN** | flashlight + (centre contact) |
| 2 | flashlight - (spring/case) | 2N3904 **C** |
| 3 | 2N3904 **E** | ESP32 **GND** |
| 4 | ESP32 **D27** | 4.7 kOhm, then 2N3904 **B** |
| 5 | 10 kOhm | 2N3904 B to E (off while the board boots) |

2N3904 legs, flat face toward you, legs down: E, B, C. The flashlight's own
switch is left clicked on. Its - is **not** ground: if its case touches
anything grounded, the light stays on whatever the PWM says.

Why these: a low-side NPN switch; about 0.55 mA of base current from
3.3 V through 4.7 kOhm, for an LED the user measured at 4.9 mA. **That 4.9 mA
is suspect** - low for a flashlight, and a meter's mA range can hold an LED
with no resistor of its own down. If the real current is tens of mA or
more, the base resistor changes, and past about 150 mA the 2N3904 does too.
VIN is USB's 5 V, not the batteries' 4.5 V, so the current may be higher
than measured.

**Seen working:** a test sketch (20 kHz PWM on GPIO27: full, off, half,
dim, a fade) flashed 2026-11-02 and read on its serial port stepping
through the pattern; the user: "seems to be working". The board was
unplugged at 17:30:58 (kernel log), before the real firmware went on.

**On the arm's Jetson, the same evening** (the user moved it there; still
the test sketch). Over ssh, read only: a CP2102 at `/dev/ttyUSB0`, behind a
VIA USB hub (`1-2.2`), enumerated cleanly at boot with no USB error in that
boot's kernel log; `er` in `dialout`; ModemManager looked at it and left it
("not supported by any plugin"; `mmcli -L`: no modems). Read for 25 s with
DTR and RTS left alone, the port at 115200, raw: the sketch's lines came in
real time and clean. **But the first second after opening delivered a
backlog of 121,093 bytes**: 11,010 copies of `OFF (0)` and one 28-byte junk
block repeated. The sketch prints `OFF (0)` a few times a cycle and cannot
have sent that; nothing found explains it. The relay skips anything before
a `LIGHT` answer, so it should not matter; if the relay misses answers on
the Jetson, start here.

## 3. Firmware - `firmware/flashlight/`

A PlatformIO project; `platformio.ini` says how to flash it from the
OptiPlex, at 115200 as for the magnet. Serial at 115200, one line each way:

| In | Out |
|---|---|
| `LIGHT <0-255>` | `LIGHT <n> <ms>`, the PWM duty and the board's uptime |
| `MAGNET ON`, `MAGNET OFF` | `MAGNET ON <ms>` or `MAGNET OFF <ms>` (D-058, since 2026-11-05) |
| `MAGNET REVERSE <1-5000>` | `MAGNET REVERSE <ms>`, then at its end, by the board's own clock, `MAGNET OFF <ms>` (D-059; flashed 2026-11-06, no reverse sent to the board yet) |
| `STATE` | all three lines, `LIGHT`, `MAGNET` and `DOOR`, changing nothing |
| `DOOR` | `DOOR OPEN <ms>` or `DOOR CLOSED <ms>` (D-061, since 2026-11-06; section 10) |
| (the door moving) | the same line, unasked, once a new reading has held 50 ms |
| `VIB <1-60000>` | every 10 ms for that many ms, `VIB <min> <max> <mean> <n> <ms>` (mV, and the readings taken), then `VIB END <ms>`. The vibration sensor (D-065, section 11): the driver keeps one running |
| anything else | nothing: ModemManager may probe a new port with `AT` |
| (at start) | `FLASHLIGHT BOOT`, then `LIGHT 0 <ms>`, `MAGNET OFF <ms>` and the door's line |

20 kHz, 8 bits, on GPIO27. GPIO25 and 26 are the magnet's L298N inputs,
IN1 and IN2 (D-058, `electromagnet.md` s10): IN1 high is ON, and IN2 is
held low. Until 2026-11-05 both were held low. GPIO33 (D33) reads the
door's switch (D-061, section 10), and GPIO34 (D34) a vibration sensor on
trial (section 11).

**Flashed 2026-11-02, on the OptiPlex, on the second try** (the first:
section 9), all four regions' hashes verified. Then the repo's relay, run on
the OptiPlex against it: `RELAY READY`, then `LIGHT 255`, `LIGHT 64`,
`LIGHT 0` and `LIGHT 200` each answered at once with the board's uptime
(13607 ms at the first), `AT+CMEE=1` refused and never sent, and the relay
exiting 0 when its stdin closed. Whether the light did what the answers say
was the user's to see.

## 4. The driver and the relay

`arm_hardware`'s `flashlight_driver` is the only thing that talks to the
ESP32, through `flashlight_relay.py`, the same shape as the magnet's pair
(D-037) and reusing its `RelayLink` and ssh command. `run_station.sh` starts
it where `flashlight.toml` exists, with `-p config:=` that file, and
`kill_sim.sh` stops it by name (`lib_sim_procs.sh`).

- **ONLINE only once the ESP32 has answered, OFFLINE when a try fails or the
  link is lost, and nothing before the first try ends.** So the log does not
  say "no contact" at every start. A failure's reason goes to its log once,
  not every retry (5 s): `${TMPDIR:-/tmp}/arm_station_flashlight.log`.
- **The level is kept, unlike the magnet's command.** A magnet that switched
  on when its link came back would surprise what is under it; a light coming
  back to where its slider is surprises nobody. So after a lost link or a
  board restart, the last level is sent again.
- **Only the latest level goes**, at most every 50 ms: a dragged slider sends
  dozens a second, and the board needs only where it stopped.
- **The slider's level is not the duty.** duty = 255 x level^2.2, and
  anything above 0 is at least 1. The 2.2 is ESTIMATED: the usual display
  gamma, not measured on this LED.
- **When the relay ends, the light goes out**, whatever ended it: stdin
  closed (the driver stopping), its starter gone, or SIGTERM, SIGHUP or
  SIGINT. Section 9 has why the relay, not the driver.
- **The vibration sensor streams while the board answers** (D-065,
  section 11): the driver sends `VIB 20000` on each new link, every 10 s
  after, and after a restart, and publishes the windows that came on
  `/station/vibration` at each 50 ms tick. When the driver stops, the
  board's VIB runs out by itself within 20 s. With an `arm_interfaces`
  built before `Vibration`, nothing is asked or published, and the light,
  the magnet and the door work as before.
- **With `board = "jetson"`**, every try fails while the arm is off, so it is
  OFFLINE until the arm is on. Nothing is written on the Jetson: the relay
  runs from memory, as the magnet's does; `er` is in `dialout` already
  (`mycobot-hardware.md` undo row 21). **Ran there 2026-11-02**: the
  station's first start with `board = "jetson"` logged `RELAY READY
  /dev/serial/by-id/usb-Silicon_Labs_CP2102_..._0001-if00-port0` and
  ONLINE 1.1 s after the driver started (18:49:03). That session's twin
  could not start (section 9), so nothing else in it is evidence.

## 5. In the GUI

**The slider** is under the sticks in the CONTROLS panel, in every mode,
the full width of the stick column: "Flashlight", the bar, its level (OFF
or a percentage), and, where a driver runs, "on the screen only" while the
screen arm is flown, or "not connected" while the driver says OFFLINE.
Unlike every stick and slider there, **it holds its value**: theirs centre
because a stick left pushed leaves the arm moving, and a light left on
moves nothing. So it is not in the scheme and **sends nothing on /joy**. No
relayout, release, fold or hide changes it.

**The MISSION LOG** says FLASHLIGHT CONNECTED (OK) and NO CONTACT WITH THE
FLASHLIGHT (WARN), once per change (`health/codes.py`,
`resources/student_logs.yaml`).

**The physical control panel's slider**, when there is one: the seam is
`ControlPanel.flashlight.set_level(level)`, which is what the mouse calls.
Which of the panel's sliders is not decided (`control-panel.md`).

Measured offscreen at the station's size (1260 x 350), Fly the hand, Point
the head, One joint, Follow a path and Going home: the buttons stay beside
the sticks and nothing scrolls; the slider's box is 876 x 46.

## 6. The screen arm's spotlight

`twin_scene` follows the same topic: a level above 0 puts the twin's
spotlight up at that level, a change dims it in place, 0 takes it away. A
dragged slider is followed at most five times a second (`BEAM_EVERY_S`).
Block code's "turn the flashlight on/off" is full or dark, and **whichever
came last wins**; a new mission gives the spotlight back to the slider (it
used to switch the light off).

It is dimmed by its colour, as the twin's sun is, through Gazebo's
`light_config`, which replaces the whole light: so the light carries a name
of its own (`scene_flashlight_beam`), and its shape is one table
(`sim_scenes.FLASHLIGHT_SPOT`) that the SDF and the message both read. A
test holds the message against the SDF. **Not yet seen in a running
Gazebo**: whether `light_config` finds a light inside a model by its name.
If it does not, the spotlight shows the level it was put up at and ignores
changes until it is taken away and put up again.

## 7. Known consequences, and open

- **Two CP210x boards on one machine.** Both relays' `auto` take the one
  CP210x, and refuse when there are two. The two boards' `/dev/serial/by-id`
  names are the same (both `..._0001-if00-port0`), so `device` would have to
  be a `/dev/serial/by-path` name. Only matters if the magnet's new board
  shares a machine with this one.
  **It matters since 2026-11-06**: the lidar's own adapter, a CP2102N, is
  on the Jetson's hub beside this board (`lidar.md` s18), so `auto` would
  refuse. There the two by-id names differ (`..._CP2102N_..._a2621b78...`
  and `..._CP2102_..._0001`), and `flashlight.toml` on the station host
  names the ESP32's since 2026-11-07. Not yet run with the station. The
  ESP32 is now at `1-2.3.1`, port 1 of a Genesys hub (the strip), not
  section 2's `1-2.2`.
- **Superseded 2026-11-05 (D-058):** the board carries both now, through
  one relay (`electromagnet.md` s10). What this said:
  **The magnet and the flashlight on this board together:** not possible
  now. The magnet's firmware is not on it, and if Magnet is the TOOL while
  `flashlight.toml` says this board, both relays open one port and read
  each other's answers. The user: the magnet may get a board of its own,
  "we will deal with that later".
- The station closing puts the light out; SHUT DOWN does too (it closes the
  station). Chosen by the session; the operator can overturn it. Tried with
  the teardown's signals (section 8), not yet by closing a real station.

## 8. Evidence (2026-11-02, the station host)

```bash
# in src/arm_hardware, snap env stripped
python3 -m pytest -q test/          # -> 229 passed, 1 skipped
# in src/arm_station, offscreen
python3 -m pytest -v test/          # -> 2433 passed
# in src/arm_gazebo
python3 -m pytest -q test/          # -> 277 passed
```

The arm_station run came before the relay's going-dark change, which
touched only arm_hardware.

The installed `flashlight_driver`, started with `ros2 run ... -p config:=`
a `flashlight.toml` naming a fake board's pty, on domain 91, localhost
only: ONLINE heard; a published 0.5 reached the board as `LIGHT 55` within
0.05 s, 1.0 as `LIGHT 255`; and after SIGTERM, both to the whole session and
to the node alone (what `kill_sim.sh` sends), the board's last line was
`LIGHT 0`.

Negative controls, each a rule broken in a copy, its unbroken copy run
first: every level sent at once, no resend after a board restart, the
relay exiting without going dark (5 tests caught it), the dimmed light
missing a field, and a new mission keeping block code's light: all caught.
And `lib_sim_procs.sh` from HEAD misses a running `flashlight_driver`; the
new one finds it.

After the real light was tied to the real arm (`6c576f4`), from `src/`:
arm_station 2439 passed; arm_hardware 229 passed, 1 skipped. A copy of
`arm_station` whose `RealLight` ignores which arm is flown, its unbroken
copy run first (21 passed): 2 of `test_flashlight.py`'s 21 failed. The
lines in `station_app.py` that tell `RealLight` which arm is flown have no
test of their own.

## 9. Lessons

- **The end-to-end run found what the unit tests could not.** The driver put
  the light out on its way down, and its test passed. Then the installed
  node, stopped by SIGTERM to its whole session, left the light on: the
  relay was killed in the same instant and the driver's `LIGHT 0` had
  nowhere to go. A closed terminal's SIGHUP would reach both the same way
  (not tried). The rule moved into the relay, which goes dark however it
  ends. The first drafts said the SIGHUP as a finding, in the relay's
  docstring, a test's ("2026-11-02, end to end") and here; no terminal had
  been closed. Caught on re-reading before `7039ad9`.
- **Closing a pty's master does not end it while a thread is blocked
  reading it.** The fake board's reader thread kept the file open, so the
  relay never saw its port fail, and a "lost board" test waited for an
  OFFLINE that never came. A lost link is tested by killing the relay, which
  is what a dropped ssh looks like.
- **The first upload after the test sketch failed in esptool's stub, at
  115200**, and the same command a minute later wrote and verified all four
  regions. Not seen before on this board (its known failure is reading at
  460800, `electromagnet.md` s5):

  ```
  A fatal error occurred: Failed to write to target RAM (result was 0107: Checksum error)
  ```

  Retried once, unchanged, and it went. Cause not known.
- **A burst on the first open after flashing, again.** The relay's first
  read got about 70 `FLASHLIGHT BOOT` / `LIGHT 0 35` pairs within 0.1 s, all
  with the same 35 ms uptime, so not real restarts. `electromagnet.md` s5
  records the same after flashing the magnet firmware on this board (about
  110 pairs), and section 2 above a larger backlog on the Jetson. Harmless
  to the driver, which takes a BOOT as "send the level again"; it does log
  "the ESP32 restarted" for each.
- **The commit that added all this broke the screen arm, and the user
  felt it as the GUI lagging.** Its edit scripts wrote `twin_scene.py` and
  `sim_scenes.py` by rename (CLAUDE.md's recipe for shared files), and a
  file made new is 664: `7039ad9` carries `mode change 100755 => 100644`
  for both, unread. The twin's launch then failed every time:

  ```
  executable 'twin_scene.py' not found on the libexec directory '/home/orbitalreach/arm_ws/install/arm_gazebo/lib/arm_gazebo'
  ```

  The station retries the twin every 5 s, and each try started a Gazebo
  server before failing (24 `gzserver_*.log` in 3 minutes, some alive
  10-15 s). The load average reached 74.7, and the 100 Hz controller logged
  81 overrun lines, where the eleven sessions before had 0-2 each. The x
  bits were put back, a test now fails on any `arm_gazebo` program without
  one, and CLAUDE.md's recipe now keeps the mode.
- **An edit script's expectation was wrong three times, the files right
  every time**, each stopped before writing: `arm_hardware/mycobot_(state_)?bridge`
  is in two publisher patterns in `lib_sim_procs.sh`, not one; `_beam_wanted`
  was expected 7 times and is there 5, in a check whose other counts were
  off too; and, for the real-light change, the driver's docstring diagram
  was retyped into the script from memory and did not match the file.
  CLAUDE.md's rule held: suspect the expectation first. And copy a quoted
  block from the file, never retype it.
- **The real light was the first device for the real arm whose driver runs
  outside the real arm's stack, so "only on the real arm" did not come
  free.** The gripper's and the magnet's nodes are in `robot.launch.xml`,
  which runs only while the real arm is flown; on the screen arm nothing
  owns them (`electromagnet.md`, "OFF at the end"). `flashlight_driver` is
  started by `run_station.sh` beside the GUI, so that the MISSION LOG can
  say whether the board answers whichever arm is flown, and so it also
  followed the slider whichever arm was flown. The questions put to the
  user asked whether the screen arm's spotlight should follow the slider,
  and not the converse; the user raised it the same day. Until `6c576f4`,
  moving the slider while flying the screen arm would have lit the real
  light whenever the arm's computer was on (from the code; not seen). Ask
  "which arm?" of any new device whose driver lives outside the real arm's
  stack.
- **A failed launch's log is not the end of its processes.** The twin's
  launches logged their failure 0.7-1.8 s after starting (all but one),
  and from that the user was told the retries cost "about a quarter of one
  core, not a load of 74". The Gazebo servers' own logs said otherwise,
  read afterwards by their start stamps: the first twelve logged their last
  line 2.5-3.5 s after their launch had failed, and the last five 6.9-15.7
  s after, longer as the load grew. With a retry every 5 s, that is three
  at once by the end (from those times, not seen in `ps`). Count a
  failure's cost from the processes' own logs (`~/.ros/log/gzserver_*.log`),
  not from the launch's.
- **The same error line has two causes.** `not found on the libexec
  directory` is in `station-gui-testing.md` s4 as a node not yet built;
  here the program was installed and had lost its x bit. This session went
  from the error to `ls -l` without grepping the docs. The grep would have
  found that entry, and its answer, a rebuild, would not have fixed this:
  the installed `twin_scene.py` is a symlink into `src/`. `ls -lL` on the
  path in the error tells the two apart.
- **`grep -c "[g]zserver"` counted its own shell.** `ps -eo pid,args |
  grep -c "[g]zserver"` printed 1 in a call that had just `cat`ed
  `~/.ros/log/gzserver_28517_1793663445584.log`, a name on the call's own
  command line; `ps -C gzserver` straight after found none. CLAUDE.md's
  trap, read-only this time.
- **Two lines from one board restart can be drained on two ticks**
  (2026-11-05). `test_a_board_that_restarts_is_not_sent_the_magnet_again`
  waited for the light's level to come back, then read the magnet's last
  state, and failed once in a full run (1 failed, 254 passed): still ON.
  The fake board's `MAGNET OFF`, sent with its BOOT, had not yet been
  drained when the level, re-sent on that BOOT, arrived. Wait for every
  condition in one `run_until`; three runs after the fix, 25 passed each.

## 10. The enclosure door (D-061)

The user's magnetic door switch (a reed switch and its magnet) on the
enclosure's door, wired 2026-11-06 (the user: "i think esp32 is wired as
youve suggested"):

| # | From | To |
|---|---|---|
| 1 | the switch, one leg | ESP32 **D33** |
| 2 | the switch, other leg | ESP32 **GND** |

D33 has no activity at boot and has an internal pull-up
(`docs/pinouts/README.md`); it sits just above D25 on the same edge. The
firmware reads it with that pull-up. For a long run, 10 kOhm to **3V3** and
100 nF to GND at the board were suggested; whether they were fitted, and
how long the wire is, are not known.

**Which way round.** For a switch that is closed while its magnet is beside
it, a shut door reads LOW (`DOOR CLOSED`), and an open door and a cut wire
both read HIGH (`DOOR OPEN`): a broken wire shows as an open door, never as
a shut one. On 2026-11-06 the door the user had shut read `DOOR CLOSED`, so
the switch is that kind. The cut wire has not been tried.

**The firmware** says the door at start, in STATE's answer, to `DOOR`, and
at each change, unasked, once a new reading has held 50 ms
(`DOOR_SETTLE_MS`), so the contacts' bounce is not reported.

**The driver** (`flashlight_driver`) publishes `/station/door/state`,
`std_msgs/String`, latched: `OPEN`, `CLOSED` or `UNKNOWN`. It asks `DOOR`
every second as well as taking the unasked lines (why: below), and says
UNKNOWN when the link is lost, or when the board has not said the door for
3 s (firmware with no door does that). Nothing before the first try ends,
as for ONLINE. **With `board = "jetson"` the door is UNKNOWN whenever the
arm is off**: the board runs from the Jetson's hub, on the arm's plug.

**The GUI** logs THE DOOR IS OPEN (WARN) and THE DOOR IS SHUT (OK) in the
MISSION LOG, once per change. UNKNOWN logs nothing: the flashlight's NO
CONTACT line already says the board is not answering. After an UNKNOWN the
door is logged again when the board answers, moved or not.

**Not built: what the door does.** `control-panel.md` s3 has the plan (the
user, 2026-10-15): the real arm freezes while the door is open, the screen
arm keeps working, DOOR SENSOR OFF behind the PIN for a broken switch, and
L4 on the panel. Whether the board's silence (UNKNOWN) should freeze the
real arm as an open door does is the user's to say.

### Evidence (2026-11-06, the board on the OptiPlex's USB, the station closed)

`esptool read-mac` gave `88:57:21:b3:5c:84` before the first flash. The
door firmware was flashed twice, the second time with `DOOR`, all four
regions' hashes verified each time. Read with a scratch script that opens
the port leaving DTR and RTS alone (`electromagnet.md` s5) and drains
until quiet before asking:

- 01:33:50, STATE: `DOOR OPEN 21228`, the board 21 s up (no reset on opening).
- A reader from 01:34:01 (`DOOR OPEN 31797`) to a few seconds after
  01:36:39 logged no line after that. The user had shut the door before
  asking whether it read closed. STATE at 01:36:51: `DOOR CLOSED 201665`,
  the uptime unbroken.
- A second reader from 01:37:15 (`DOOR CLOSED 226145`): `DOOR OPEN` at
  01:38:34.076, `DOOR CLOSED` 01:38:39.489, `DOOR OPEN` 01:38:44.803,
  `DOOR CLOSED` 01:38:49.719, uptimes 304547 to 320218 ms. The user was
  asked for three cycles of open, count to 5, shut; two are in the log, and
  how many were made is not yet confirmed.
- The repo's relay (from `src/`), after the second flash: `RELAY READY`,
  then `LIGHT 0`, `MAGNET OFF` and `DOOR CLOSED` at 12941 ms; each `DOOR`
  answered 34-36 ms after it was sent (three times), STATE with three
  lines, and exit 0 when its stdin closed.
- The installed `flashlight_driver`, local backend, on a private domain
  (95, localhost only) with a listener, 8 s: ONLINE at 0.21 s,
  `/station/door/state` CLOSED at 0.31 s, and no UNKNOWN after, so the
  board answered its `DOOR`s.

Tests, from `src/`, snap env stripped: `arm_hardware` 266 passed, 1
skipped; `arm_station` 2578 passed (offscreen). Negative controls in a
copy, the unbroken copy run first (68 and 4 passed): the driver never
asking `DOOR` failed `test_a_change_the_board_never_said_is_found_by_asking`;
no UNKNOWN on a lost link failed 2; a relay dropping the door's lines
errored 31 relay tests at their fixture; and a log that forgets an UNKNOWN
failed `test_unknown_logs_nothing_and_the_door_is_said_again_after_it`.

### A change whose line never came (unexplained)

The door was shut while the first reader had the port open, and that
reader got no `DOOR CLOSED`; the board's STATE, 12 s after the reader was
found silent, said CLOSED, and the board had not restarted. Either the line
was lost between the board and the reader, or the switch closed later than
the door did, between the reader stopping and that STATE (a magnet at the
edge of its reach could do that); nothing seen tells the two apart. The
second reader got each of its four changes. So the driver asks every
second as well, and a lost line costs at most about a second. If it happens
again, send STATE at once, read the board's uptime, and ask whether anyone
touched the door.

## 11. A vibration sensor, on trial (2026-11-07)

A teammate's Phidgets 1104, a buffered piezo vibration sensor, for a view
of the arm's shake as it moves. The user asked whether this board could
read it. The bench trial below came first, with nothing in the station
asking for it. **Since D-065, the same day, the station reads it**: the
relay passes `VIB`, `flashlight_driver` keeps one running, and
`shake_view` draws it as the ARM SHAKE camera tile ("In the station",
below).

Wiring, as given to the user, who then said "i think sensor is wired
correctly". The resistor values fitted were not read back.

| # | From | To |
|---|---|---|
| 1 | sensor +5V | ESP32 **VIN** |
| 2 | sensor GND | ESP32 **GND** |
| 3 | sensor signal | 10 kOhm, then **D34** |
| 4 | **D34** | 15 kOhm, then **GND** |

Why: Phidgets' Analog Input Guide gives its sensor ports as +5 V, ground
and a data line, and the 1104's user guide says a voltage ratio of 0.5
"roughly corresponds to 0g", so it rests near half its supply and swings
both ways. The divider makes 5 V into 3.0 V (arithmetic). D34 is
input-only, so nothing can drive it. The 1104's guide does not give its
supply range, its part, or its frequency response. The wire colours given
to the user (red 5 V, black GND, white signal) were from memory, not found
on Phidgets' site.

**Firmware:** `VIB <ms>` reads D34 with `analogReadMilliVolts` at 11 dB,
every 500 us, and says each 10 ms window's lowest, highest and mean reading
(section 3). Summaries rather than every reading: 100 lines a second of
about 30 bytes is about a quarter of the 115200 link (arithmetic), which
the light, magnet and door share.

### Evidence (2026-11-07, the board on the OptiPlex's USB, the station closed)

Read with a scratch script that opens the port leaving DTR and RTS alone
and drains until quiet (section 10's way).

- Before flashing, STATE: `LIGHT 0 144061`, `MAGNET OFF 144062`,
  `DOOR OPEN 144062`.
- Flashed on the first try, all four regions' hashes verified, MAC
  `88:57:21:b3:5c:84`. The first open after flashing drained 0 bytes,
  unlike section 9's burst; STATE's uptime was 7151 ms.
- `VIB 3000`, the user not asked to keep still: 300 windows, 5,999
  readings, lowest 1540 mV, highest 1667 mV, mean of the window means
  1590 mV. Through 10k and 15k that is 2.65 V at the sensor (arithmetic;
  VIN not measured).
- Taps, a 120 s recording from 01:14:58: the user tapped "a bunch", not
  the sequence asked for, so which burst is which tap is not known. 12,001
  windows, 240,018 readings (20 a window, 19 in two). A window's spread
  (highest - lowest): median 71 mV, 99th percentile 658 mV. 18 bursts of
  windows spread 300 mV or more, all between 24.3 s and 73.0 s: nine
  0.5-1 s long, eight shorter, one 3.5 s. Lowest reading 142 mV, in 40
  windows and never below: the reading's floor, so hard taps clipped there. Highest
  3082 mV, not a repeated value, so whether the top clipped is not known.
- After, STATE: `LIGHT 0 186892`, the uptime unbroken since the flash.

**Not known:** whether the arm's jitter (`mycobot_bridge`'s default write
rate is 25 Hz) shows above the 71 mV resting spread;
whether that spread is the sensor's or the ESP32's ADC's; where on the arm
to mount it. The next test is the sensor on the arm while it moves, which
needs the user's go-ahead first (CLAUDE.md).

### In the station (D-065, 2026-11-07)

```
ESP32 D34 --VIB lines--> flashlight_relay --> flashlight_driver --/station/vibration--> shake_view --/cameras/shake/*--> the ARM SHAKE tile
 (10 ms windows,          (passes VIB both      (VIB 20000 on each new      (arm_interfaces/Vibration,      (draws while watched; live
  100 a second)            ways)                 link, every 10 s, after      the windows since the last,     while the windows arrive)
                                                 a restart)                   20 a second)
```

**To see it:** the board back on the Jetson's hub with the sensor wired,
the arm switched on (the board runs from its hub), the station opened, and
the ARM SHAKE tile, last among the CAMERAS and so in the strip below the
grid, dragged onto a grid tile. With the board silent the tile reads
STANDBY; with no sensor on D34 it says "No sensor plugged in".

**The picture** (`arm_station/shake/draw.py`): the last 10 s as a
seismograph, now at the right, round the sensor's resting level (the
median of the last 2 s of means); a meter; and one word, STEADY, SHAKING
or BIG SHAKE. The meter is the **swing**, the highest reading less the
lowest over the last 0.3 s, and each column of the trace is coloured by
the swing at that moment.

- **Why the swing, not each window's spread.** The first draft used the
  window's own spread. Drawn from this section's tap recording, the
  sensor's slow humps after a tap went far from the middle and stayed
  green. The arm's commands go at 25 Hz (`mycobot_bridge`'s default write
  rate), so a jitter at that pace takes 40 ms a wobble and a 10 ms window
  holds a quarter of one; over 0.3 s, anything faster than about three
  wobbles a second shows whole.
- **STEADY below 150 mV**: the swing of the sensor left alone on the
  bench, from the two recordings above, was at most 130 mV (median 104)
  in 209 spans of 0.3 s, 63 s in all. **BIG SHAKE from 600 mV, and the
  trace's half height 600 mV, are ESTIMATED**, to be set from the arm.
- **"No sensor plugged in"** below 500 mV of resting level: the sensor
  rested at 1590 mV here, and with it unplugged the 15k pulls D34 to GND.
  Not tried.

### Evidence (2026-11-07, the station host, the station closed)

- From `src/`, snap env stripped: `arm_hardware` 307 passed, 1 skipped
  (with its linters; `test_flashlight_driver.py` and
  `test_flashlight_relay.py` are 82); `arm_station` 2687 passed,
  offscreen (`test_shake.py` 19).
- Ten negative controls in a scratch copy of both packages, the unbroken
  copies first (82 and 19 passed), each caught: no new VIB after a
  restart; VIB asked only once; windows parsed and never kept; a
  publisher made with no message type (it errors); the relay not passing
  VIB lines back (2 tests); the relay passing a VIB above 60000; the meter
  from each window's spread; the newest column at the left; camera_info
  with no windows; a picture drawn with no one watching.
- The picture drawn from this section's tap recording, 10 s cuts: the
  taps, a quiet stretch (all green, STEADY), the 3.5 s burst, and no
  sensor. Looked at as PNGs; not yet seen in the station.
- Built: `arm_interfaces` (`log/build_2026-11-07_01-25-14`), then
  `arm_hardware arm_station` (`log/build_2026-11-07_01-41-23`); the
  installed driver, relay and `shake/` files the same as `src/`.
- **Not run:** the installed driver against the real board. Nothing from
  the station has read the sensor yet.

### Lessons

- **A picture of real data found what the tests did not.** Every test of
  the first draft passed; the PNG of the bench recording showed the slow
  humps green. Draw from a recording before trusting a threshold.
- **The fake board's new thread, very likely, wrote into the next test's
  pty.** `test_with_no_vibration_message_the_rest_still_works` failed in
  both full `arm_hardware` runs and passed when its two files ran alone.
  With `board.received` printed, the first line that fake "received" was
  `VIB 1560 1620 1590 20 2325`: a window, the fake's own output, not a
  command. The explanation, from that and the code, not traced: the
  previous fake's streamer outlived its `close()` by up to one 10 ms sleep
  and wrote to its master fd's NUMBER, which the next fake's `openpty` had
  just been given, and the pty echoed it. `close()` now joins the streamer
  before closing the pty, and the next full run passed (one run).
- **Text drawn with anti-aliasing has no pixel of its exact colour**: a
  test looking for the amber of "No sensor plugged in" failed on correct
  code; the words drawn are checked instead.
