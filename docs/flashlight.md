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
> **2026-11-30: the door holds the real arm** (D-061, amended): section 10,
> "What the door does". Tested on live nodes and offscreen; NOT yet tried
> on the arm.
> **2026-11-07: a vibration sensor on D34 (D-065)**: section 11. Read on
> the bench; since D-065 the driver streams it to the ARM SHAKE camera
> tile, tested against a fake board, not yet seen in the station.
> **2026-11-10: on the arm**: section 11, "On the arm". The arm's motion
> does not show; firm taps do. Three ways on (a bump line in the MISSION
> LOG, recording the hum, a BNO055). **Recording the hum is built**
> (`VIBREC`, flashed 2026-11-10, `scripts/vib_record.py`; section 11,
> "Recording the hum"): run on the bench with no sensor, not yet on the arm.
> **2026-11-10: a BNO055 motion sensor (D-067)**: section 12. Firmware,
> relay, driver and the ARM SHAKE picture BUILT and tested against the
> fake board; the firmware flashed 2026-11-10, and the chip read on the
> bench the same night ("First readings"). Built into `install/`
> 2026-11-11 00:03. **Not yet seen in the station or on the arm.**
> Decision: D-056 in `station-decisions.md`.
> **Section 13 (2026-12-08): replacing the board, `scripts/new_board_setup.py`.
> FORWARD-LOOKING: tested against stand-ins only, never with a board.**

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
| `VIBREC <1-2000>` | a recording (2026-11-10): D34 read every 100 us for that many ms, then `VIBREC <n> <us> <late> <ms>` (the readings, the time from the first to the last, and how many came a whole step late), the readings as `VR <i> <hex>` lines of 32, three hex digits each, in mV, then `VIBREC END <ms>`. A VIB running meanwhile pauses; a VIBREC while one runs is ignored. Section 11, "Recording the hum" |
| `IMU <1-60000>` | the BNO055 (D-067, section 12; flashed and read 2026-11-10): every 10 ms for that many ms, `IMU <ax> <ay> <az> <gx> <gy> <gz> <ms>` (acceleration with gravity out, 1/100 m/s^2; turn rates, 1/16 deg/s; the chip's axes), after every tenth `IMUQ <w> <x> <y> <z> <sys> <gyro> <accel> <late> <us> <ms>` (orientation in 1/16384, calibration 0-3, late samples and the longest read in us since the last), then `IMU END <ms>`. No chip, or five failed reads in a row: `IMU NONE <ms>`. A VIBREC pauses it |
| `IMUCAL`, `IMUCAL SAVE`, `IMUCAL CLEAR` | the chip's calibration profile, kept in this board's flash (D-067, section 12, "Calibration"; flashed 2026-11-10): `IMUCAL STORED <44 hex> <ms>` or `IMUCAL EMPTY <ms>`; SAVE reads the chip's profile in CONFIG mode and keeps it, `IMUCAL SAVED <44 hex> <sys> <gyro> <accel> <ms>` (`IMUCAL FAILED <ms>` if the flash would not take it, `IMU NONE` with no chip); CLEAR forgets it, `IMUCAL CLEARED <ms>` |
| (the chip set up, at the first `IMU` or `IMUCAL SAVE` after a start) | `IMUCAL LOADED <ms>` if a kept profile was written into the chip, else `IMUCAL EMPTY <ms>` |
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

### What the door does (2026-11-30, D-061 amended)

`control-panel.md` s3 had the plan (the user, 2026-10-15), and on
2026-11-30 the user asked for it: the real arm's `cartesian_teleop` holds the arm, and `gripper_teleop` the
jaws, while `/station/door/state` is anything but `CLOSED`: `OPEN`,
`UNKNOWN` (the board silent, or still starting after TURN ARM ON) and
nothing heard yet alike (the user chose UNKNOWN to hold too, 2026-11-30).
HOME, PARK and a SCAN under way are cancelled as it holds, and refused
while it holds, so shutting the door never sets the arm off by itself: it
waits to be driven. The screen arm is never held. Only the real arm's
launch passes `door_freeze`, and `arm_stack.sh` only where
`flashlight.toml` exists (no board, nothing could say the door is shut).
Teleop says it on `/arm_teleop/door_frozen`, and the MISSION LOG shows THE
ARM WAITS FOR THE DOOR, then THE ARM CAN MOVE AGAIN. **DOOR SENSOR OFF**,
in the mission list's Options behind the PIN ("Don't stop the arm when the
door is open"), is for a broken sensor: kept in
`~/.config/arm_station/door_sensor` and sent latched on
`/arm_teleop/set_door_stop`, as the contact stop's switch is.

**To try it:** SWITCH TO REAL ARM with the door open: the MISSION LOG says
THE ARM WAITS FOR THE DOOR and the sticks do nothing. Shut it: THE DOOR IS
SHUT and THE ARM CAN MOVE AGAIN, and the arm stays where it is until it is
driven. L4 on the panel is still not built. Teleop's own log says:

```
DOOR OPEN: the arm is held still until the door is shut (D-061).
```

**Evidence (2026-11-30, the station host; nothing run on the arm).** Live
`cartesian_teleop` and `gripper_teleop` nodes driven by hand
(`arm_teleop/test/test_door_freeze.py`, `test_gripper_teleop.py`), and the
GUI offscreen (`arm_station/test/test_door_sensor.py`). From the branch's
worktree, its packages first on `PYTHONPATH`, domain 97, localhost, the
snap variables unset, after `main` (`4d4d050`) was merged in:

```bash
python3 -m pytest -q test/   # arm_teleop  -> 1076 passed, 1 skipped, 4 xfailed
python3 -m pytest -q test/   # arm_station -> 3456 passed, 20 failed, 1 skipped
python3 -m pytest -q test/   # arm_hardware -> 412 passed, 1 skipped
python3 -m pytest -q test/   # arm_bringup -> 89 passed
```

`arm_station`'s 20: the 19 in `test_station_launcher.py`, which run
`scripts/run_station.sh --check` and stop on `error: <worktree>/install is
missing` (a worktree has no build), and
`test_startup_switches.py::test_the_codes_are_the_messages_own`, which
fails on `main` too: `ImportError: cannot import name 'PanelLights' from 'arm_interfaces.msg'`, an `arm_interfaces` not rebuilt since.

Negative controls, each in a copy of the branch's three Python packages
(the unbroken copy first: 90 passed in the two teleop files), each
caught: UNKNOWN taken as shut failed 3; HOME and PARK let in while held
failed 2; `gripper_teleop` deaf to the door failed 4; and `_tick` without
its hold failed 1, `test_a_ring_drag_with_the_door_open_sends_nothing`,
added for it: until then it failed nothing, as the zeroed stick hid it.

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

### On the arm (2026-11-10, the station host) - EMPIRICAL

The user fitted the sensor to the arm and saw nothing in the tile while it
moved. Where on the arm it sits and how it is fixed were not recorded. The
board on the Jetson's hub.

**At rest, the station open on the real arm**: a listener on
`/station/vibration` (publishing nothing), 8 s and then 240 s from
17:06:07, the arm not moving: 100 windows a second, per-second swing 101 to 139 mV,
mean 1657 to 1663 mV.

**Driven, the station closed** (by the user, which frees `/joy`): the
real-arm stack from `scripts/arm_stack.sh real` (the walls on, speed
NORMAL), `flashlight_driver` started alone, and a scratch script that asks
for JOINT_EDIT on `/arm_teleop/select_joint` and jogs one joint at a time
on `/joy` axis 0 at 50 Hz, in closed loop on `/joint_states`, so the arm
stops 0.2 s after the script does. Each joint: out 10 deg, a wiggle there
(full stick, reversing every 0.8 s), back to its start, 2 s holds between.
Before moving, the script checks the walls are on, NORMAL, nothing halted,
the windows arriving, and every joint within 5 deg of the pose it expects;
its first check refused, the arm having been flown since that pose was
read. The plan's poses were checked by FK first (offsets of 4.2 and 10 deg
each way on all six joints; 4, 10 and 17 deg up on joints 1-3 for the FAST
run): joints 2-4 only raise the tool, joint 1 swings it level, joints 5
and 6 move it under 1 cm, and nothing goes past 0.283 m out, the walls at
0.381 m. The user watched, and gave the go-ahead typed.

"Swing" is the tile's meter: the highest reading less the lowest over
0.3 s, from the windows' lows and highs. "Means swing" is the same from the
windows' means, 20 readings each, which averages the converter's noise down
to about 4 mV (standard deviation). Each phase's first 0.15 s, and the tap
window at the end of each run, left out. Teleop's full stick is 10.6 deg/s
at NORMAL and 14.3 at FAST, by its settings, not measured.

| | NORMAL, all six joints, 18:27:42-18:29:19 | FAST, joints 1-3, eight reversals each, 18:37:27-18:38:40 |
|---|---|---|
| Swing, median of the phases' medians, still / moving | 99 / 101 mV | 98 / 101 mV |
| Swing, highest, still / moving | 155 / 155 mV | 133 / 190 mV (joint 1's wiggle) |
| Means swing, highest, still / moving | 30 / 24 mV | 25 / 24 mV |
| A window's spread, mean +- s.e., still / moving | 64.41 +- 0.17 / 65.25 +- 0.24 mV | 64.25 +- 0.21 / 65.46 +- 0.27 mV |
| Spread, 99th percentile, still / moving | 93 / 97 mV | 92 / 108 mV |

- **Only joint 1 at FAST shows at all.** Per phase, whole: its out and
  back put the swing's median at 126 and 119 mV, against 93 to 98 mV in
  the holds around them, and its wiggle peaked at 190. Joints 2 and 3 at
  FAST peaked at 146 and 124. STEADY is below 150.
- **What motion adds is faster than the windows.** It shows in the lows and
  highs and in the spread, not in the means. The means' spectrum (0-50 Hz,
  1.6 Hz bins, 0.64 s Hann segments) has no bin where moving exceeds still
  by more than both error bars, in either run: nothing at 25 Hz, the
  bridge's write rate. One rise, at 14-17 Hz (x1.2 to 1.4), in the NORMAL
  run (the FAST run's full spectrum was not printed), within about 2
  standard errors. So, very likely, motor or
  gearbox hum carried through the arm, not the shake a person sees. Very
  likely, because nothing faster than the 10 ms windows has been recorded.
- **A firm tap shows; the arm's motion does not.** Taps next to the
  sensor by the user, the arm still: 30 s from 18:30:03, per-second swing
  at most 141 mV (median 113); 45 s from 18:32:42, median 234 mV, the top
  five 391, 412, 455, 956 and 1346 mV, readings from 1157 to 2503 mV. Why
  the first session was faint (where, or how hard) is not known.
- Rest on the arm, in the listens above: means 1635 to 1663 mV (the
  bench's, 1590).

### Three ways on - FORWARD-LOOKING INTENT (2026-11-10; B and C since built, A not)

**A. Keep it as a bump sensor, and say a bump plainly.** The user: bumps
"need to be more obviously indicated, thorugh like text in the log". A
bump: the 0.3 s swing above `BUMP_MV`, ESTIMATED at 300 mV, above every
motion measured (190 at FAST; FASTEST has never been driven). It would
miss many taps: of the second tap session's 45 seconds, 11 went over
300 mV, 19 gave 170 to 300, and 15 stayed under 170. Lower, it nears motion's 190;
where to set it is for the arm to say, with harder moves. Then a MISSION LOG line ("BUMP! Something knocked the arm", with
how hard), the tile's word BUMP for a few seconds, and at most one line
every 2 s. `shake_view` already sees every window, so it would decide and
publish an event (`/station/vibration/bump`, the peak swing, never
latched), which the bridge takes in the way it takes `door.STATE_TOPIC`.
STEADY's 150 and BIG SHAKE's 600 lose their meaning on the arm; the words
would be STEADY and BUMP.

**B. Record the hum.** *Built 2026-11-10, with two changes: up to 2000 ms,
and the readings sent in mV ("Recording the hum", below). The plan as
written:* The board reads D34 every 500 us but says only each
10 ms window's low, high and mean. A new command, `VIBREC <ms>` (at most
1000), would stop any VIB, read D34 as raw counts at a fixed 10 kHz into
RAM (1 s is 20 KB), then send it as hex (`VR` lines, about 31 KB, about
3 s at 115200: arithmetic) with the rate it really kept, then
`VIBREC END`. The relay would pass it as it passes VIB. One capture with
the arm still and one during a FAST joint 1 move would give the hum's
pitch and size, and a 10 kHz WAV to listen to. 10 kHz is ESTIMATED to be
within `analogRead`'s speed on this core; the board would say what it got.
If the hum has a band, the live view could take a fourth number per
window, the power left after taking out the mean, which averages the
converter's noise instead of reporting its extremes: ESTIMATED at about
twice as sensitive as the swing, not measured.

**C. The backup: a BNO055 on the same board.** *Built 2026-11-10 (D-067,
section 12), with one change: its own batched message,
`arm_interfaces/ImuSamples`, in place of `sensor_msgs/Imu`. The plan as
written:* The user has one, Adafruit's
breakout, its back printed "VIN 3-5V" (the user, 2026-11-10). Bosch's 9-axis sensor, with its own fusion:
acceleration with gravity taken out, turn rates, and its orientation, at up
to 100 Hz (from memory of Bosch's and Adafruit's pages, not re-read). It
measures the motion itself, including the slow shake the piezo cannot, and
how the head is tilted.

- Wiring: VIN, GND, SDA to **D21**, SCL to **D22**, the ESP32's usual I2C
  pair. Both are free: the board uses 25, 26, 27, 33 and 34 (the
  firmware's pin constants, read). VIN from the ESP32's **3V3**
  pin, not its VIN: at 3.3 V nothing on the bus can be above what the
  ESP32's pins take, whatever the breakout's pull-ups are tied to (its
  schematic not read). Address 0x28 with ADR left open, 0x29 with it high.
- Firmware: `IMU <ms>`, kept running like VIB: every 10 ms
  `IMU <ax> <ay> <az> <gx> <gy> <gz>`, acceleration in mm/s^2 and turn
  rates in mdeg/s, the orientation less often. A known risk, from memory:
  the BNO055 stretches the I2C clock, which the ESP32 has had trouble with;
  100 kHz and a longer timeout are the usual answer.
- Link: VIB and IMU together, about 100 lines a second each at 30-40
  bytes, are over half of 115200 (arithmetic), shared with the light, the
  magnet and the door. If that is too much, IMU at 50 a second, or VIB down
  to bump reports.
- Driver: `sensor_msgs/Imu` on a new topic, a standard message, so no new
  interface. View: the ARM SHAKE tile drawing acceleration instead of mV.
  The piezo stays on D34 as the bump sensor (A).

**Collision detection from where the arm was sent against where it is**
(the user, 2026-11-10). That is D-036, built from the servos' own
readings, and switched off by the operator on 2026-10-13: it catches a firm
hit carried by joints 1 or 3, but joint 2 could not be read while the arm
moved (`mycobot-hardware.md` s14, where why is a hypothesis), so a push it
carries goes unseen. 9001 for `mycobot_bridge`'s `contact_port` and the relay's
`--bus-port` switches it back on; the open steps are that section's. A
BNO055 on the head would go round joint 2: the commanded joints give the
head's expected acceleration and turn rate (FK of teleop's points, and its
Jacobian), the IMU gives what the head did, and a hit is a jolt far above
anything commanded, or the head not turning while it is told to. Not
measured. The first thing to measure is whether a soft push stands out from
the arm's own stick-slip.

### Recording the hum (`VIBREC`, 2026-11-10) - EMPIRICAL on the bench, not yet on the arm

**What it is.** The board's `VIBREC <ms>` (section 3) reads D34 every
100 us, 10 kHz, for up to 2 s into memory (40 KB), then sends it, about
3 s for each second recorded at the link's 115200. The light, the magnet
and the door go on working, and a VIB running pauses and goes on after.
The relay passes it both ways. Nothing in the station asks for one:
`flashlight_driver` never sends it, and passes over its lines.

**To record:** close the station (its `flashlight_driver` has the board,
and the script refuses while one runs), with the arm on, so that the
board on its hub has power. Then:

```bash
source /opt/ros/jazzy/setup.bash; source install/setup.bash; source scripts/station_env.sh
python3 scripts/vib_record.py ~/vib/still --ms 2000 --count 3
```

Each recording gives `OUT_<k>.csv` and `OUT_<k>.wav`, 10 kHz, to listen
to (made as loud as it goes; the factor is in the CSV's first line), and
a summary: the level, the r.m.s. by band (0.5-50, 50-200, 200-1000 and
1000-5000 Hz) and the loudest bins, 9.8 Hz wide. It runs the repo's own
relay text, and takes `RelayLink` and `jetson_argv` from the installed
`arm_hardware`.

**Evidence: the board on the OptiPlex's USB with no sensor on D34**
(resting at 230-250 mV), the station open, its driver set to `jetson` and
so not on this port. Flashed three times, all four
regions' hashes verified each time. The rate each firmware reported, in a
1 s recording:

| Each reading | Readings a second | Late, of 10000 |
|---|---|---|
| `analogReadMilliVolts` | 4982 | 6775 |
| `analogReadRaw`, the calibration worked out once | 6439 | 5000 |
| `adc1_get_raw`, D34 set up once, mV worked out as sent | 10000.1 | 0 |

`esp32-hal-adc.c` (core 2.0.17, read) says why: `analogReadMilliVolts`
runs `esp_adc_cal_characterize` on every call, and `analogReadRaw` runs
`pinMode` and the attenuation's setup on every call before
`adc1_get_raw`. The third is what is on the board.

- A scratch bench script against it, 20 checks, all passed: 10000
  readings in 1 s and 20000 in 2 s, none late, the lines with no gap;
  STATE answered mid-recording (that recording 1 reading late); a second
  VIBREC ignored; six malformed or out-of-range ones answered with
  nothing; a VIB paused (no window stamped inside the recording) and
  going on after. A 2 s recording took 7.82 s from the command to its END.
- `scripts/vib_record.py` on the same board: 20000 readings at 10000.1 Hz,
  in 7.83 s, its CSV and a WAV of 20000 frames, 16 bits, 10 kHz. It refused
  while the station's `flashlight_driver` ran (PID 101150).
- The converter's own noise, with no sensor: s.d. 23.5 mV; by band 2.3,
  4.2, 9.3 and 20.9 mV r.m.s., which is the same 0.11 mV^2/Hz in each
  (arithmetic): flat. The loudest bin, 1.32 mV. A hum would show as a bin
  or a band above these.
- Tests, from `src/`, snap env stripped: `test_flashlight_relay.py` and
  `test_flashlight_driver.py` 91 passed, 9 of them new (a VIBREC out of
  range refused, 7; a recording comes back whole; a VIB pauses for one).
  Two negative controls in a scratch copy, the unbroken copy first (9
  passed), each caught: the relay not passing `VR` lines, and its limit
  raised to 9999.

**Not known:**

- Whether the two ways of reading agree. With no sensor, the recording's
  mean was below the VIB windows' read just before it: 230.5 against
  248.1 mV. At the sensor's resting level on the arm (1635-1663 mV) not
  yet compared: the first recording there should be checked against a VIB.
- Whether the sensor passes a hum at all, and to what frequency: the
  1104's guide gives no response.
- The light's 20 kHz PWM, with the light on, reaching D34: not tried.
  Record with the light off.

### Lessons (2026-11-10)

- **A pose check before moving cost one line and stopped a run.** The
  drive script refused: joint 1 was 165 deg from the pose read about an
  hour earlier. The station had been opened again in between (its logs in
  `/tmp` start at 17:46).
- **The arm's pose sinks a little with each stack.** After each run joint
  2 read about 1.5 deg lower than it had been sent and joint 3 about 1 deg
  (18:29: -37.6 and -48.1 after -36.0 and -47.0; 18:38: -39.0 and -49.2
  after -37.6 and -48.1), and the next stack seeds from that reading. Over
  two stacks the tool went from 8.0 to 6.7 cm above the base (teleop's
  seed line, FK). Whether it is sag under the arm's weight or the servos'
  reading is not known. A series of runs should lift the arm first.
- **The board's own count of late readings answered what the plan had
  marked ESTIMATED.** Plan B said 10 kHz was "ESTIMATED to be within
  `analogRead`'s speed on this core". Neither Arduino call was, and the
  first line of each recording said so (4982 and 6439 a second) before any
  analysis. When firmware must keep a rate, have it say whether it did.
  Exactly half late (5000 of 10000) is what a reading taking about 1.5
  steps gives: every other one falls a whole step behind.
- **A line read after a command was not made after it.** The bench
  check's first form took every `VIB` window read after `VIBREC` was sent
  as one made during the recording, and failed on one. By the board's own
  clock (the header's `ms` less its `us`), the window in each later run was
  stamped just before the recording began: 14607 ms against 14609.4, and
  19994 against 19995.1. It was already on the wire. Where the board stamps
  its lines, judge "during" by its stamps, not by when they arrive.

## 12. A BNO055 motion sensor (D-067) - BUILT, flashed and read on the bench 2026-11-10

The user, 2026-11-10: "if i was gonna wire up a bno055 imu to flashlight
esp -- is that doable?", then "could you prepare the relevant scripts?
like, esp32 flash and gui updates". This is plan C of section 11's "Three
ways on": the piezo did not show the arm's motion, and the BNO055 measures
the motion itself. The firmware is on the board and has read the chip on
the bench ("First readings", below); the driver and the picture are tested
against the fake board, and have not yet seen the chip.

### Wiring (the user's breakout)

Adafruit's BNO055 breakout. Its back, read by the user: "VIN 3-5V", "3V
logic", and "3V ok" beside SDA, SCL and RST.

| # | BNO055 breakout | ESP32 |
|---|---|---|
| 1 | VIN | **3V3** |
| 2 | GND | GND |
| 3 | SDA | **D21** |
| 4 | SCL | **D22** |
| - | ADR | not connected: address 0x28 (0x29 if pulled high) |

**3V3, not the ESP32's VIN (5 V).** "3V ok" says the board accepts 3 V
logic. It does not say what SDA and SCL rest at: if its pull-ups go to its
VIN, then at 5 V they rest at 5 V, more than an ESP32 pin takes. Its
schematic was not read. At 3V3 the question does not arise. To use 5 V
anyway, measure first: VIN at 5 V, SDA and SCL not connected to the ESP32,
SDA to GND on a meter. About 3.3 V is safe; about 5 V is not.

D21 and D22 were free: the firmware's pins are 25, 26, 27, 33 and 34.

### Flashing it

The station closed, and the board on the OptiPlex's USB, as for the
flashes in sections 3 and 11. Then `platformio.ini`'s command:

```bash
V=~/.local/share/esp-tools/venv
cd firmware/flashlight
env -u PYTHONPATH PLATFORMIO_CORE_DIR=~/.local/share/esp-tools/platformio \
    $V/bin/pio run -t upload --upload-port /dev/ttyUSB0
```

With another CP210x on the OptiPlex, name this board's port: two of
these ESP32s have the same `/dev/serial/by-id` name, so use its
`/dev/serial/by-path` name, or unplug the other (section 7). Then put the board back on the arm's hub.
The first open after a flash can bring a burst of old answers (section 9).

### Checking it, before the station

With the station closed (the script refuses while a `flashlight_driver`
runs) and the board where `flashlight.toml` says (on the Jetson, the arm
must be on):

```bash
source /opt/ros/jazzy/setup.bash; source install/setup.bash; source scripts/station_env.sh
python3 scripts/imu_check.py --ms 5000
```

It runs the repo's relay, asks for one `IMU`, and says one of:

- `NO CHIP`: the board said `IMU NONE`. The wiring above.
- `NOTHING CAME`: older firmware, which ignores `IMU`. Flash it.
- A summary: samples a second by the board's clock, the late samples and
  the longest read the board counted, each axis's mean and spread of
  acceleration and turn rate, the strongest acceleration, the chip's
  calibration, and its orientation.

**Hold it still for the first run.** Its strongest acceleration still is
what STEADY has to sit above (below).

### What the firmware does

Section 3's table has the lines. In short, `IMU <ms>` reads the chip every
10 ms (its fusion runs at 100 Hz) and sends `IMU <ax> <ay> <az> <gx> <gy>
<gz> <ms>` in the chip's own counts: acceleration with gravity taken out,
100 to the m/s^2, and turn rates, 16 to the deg/s. After every tenth sample
it sends `IMUQ`, with the orientation (16384 to 1), the calibration, the
late count and the longest read. Then `IMU END`. The registers and scales
are from Adafruit's `Adafruit_BNO055` library (`.h` and `.cpp`, read
2026-11-10). The chip is set up the way that library's `begin()` does it,
less its reset.

- **Its IMU mode: accelerometer and gyroscope, no magnetometer.** The
  electromagnet and the servos sit beside it and would pull a compass
  about (not measured). The cost is that its heading is measured from
  where it started, not from north.
- **I2C at 100 kHz.** The BNO055 holds the clock low while it works, and
  a slow bus is the usual answer on an ESP32 (from memory, not re-read).
  400 kHz was not tried.
- **A chip that does not answer is said, never waited on:** `IMU NONE`
  when it is first asked, or after five failed reads in a row. The next
  `IMU` tries again.
- **What it costs the board.** All of this is ESTIMATED or arithmetic; the
  board itself says the read time and the late count, so the first run
  will measure them:
  - The link: about 35 bytes a sample and 45 an `IMUQ`, so about 4 KB a
    second; with `VIB`'s 3 KB, about 60% of the 11.5 KB a second that
    115200 carries.
  - Each read is 26 bytes (0x14 to 0x2D), about 2.6 ms on a 100 kHz bus
    (29 bytes of 9 bits). The loop waits for it, so a `VIB` window takes
    fewer of its 20 readings (each window says how many).
  - Setting the chip up holds everything else for about 80 ms (its
    delays), once per start.
  - A `VIBREC` pauses it, as it pauses a `VIB`.

### In the station

```
BNO055 --I2C--> ESP32 --IMU lines--> flashlight_relay --> flashlight_driver --/station/imu--> shake_view --/cameras/shake/*--> the ARM SHAKE tile
                 D21/D22               (passes IMU both    (IMU 20000 on each new   (arm_interfaces/ImuSamples,     (the motion sensor's picture
                                        ways)               link, every 10 s, after   20 a second, SI units)          while its samples arrive)
                                                            a restart)
```

- **The driver** publishes the samples since the last message, the chip's
  latest orientation and its calibration. A board with no chip is logged
  once (`imu: no BNO055 answered on the board`, in
  `${TMPDIR:-/tmp}/arm_station_flashlight.log`) and asked again every 10 s,
  so a chip plugged in later is found. It also logs the first `IMUQ` after
  it starts or after a NONE, with its read time, and each change of
  calibration.
- **The tile** is the same ARM SHAKE camera. While the chip's samples
  arrive it draws them; otherwise it draws the piezo, as before. A caption
  at the bottom, "motion sensor, m/s2", says which you are looking at.
- **The picture:** each column is a band either side of the middle, as
  tall as the strongest sample in it (the length of the acceleration
  vector, gravity already out). The meter and the word come from the
  strongest over the last 0.3 s. **STEADY below 0.8 m/s^2**, above the
  chip held in a hand on the bench ("First readings"); first set at 0.5,
  ESTIMATED, which the hand-held chip reached 6% of the time. **BIG SHAKE
  from 3 and the band's half height 3 are ESTIMATED**, to be set on the
  arm.
- **Not yet in it:** the turn rates and the orientation, which are
  published but not drawn. Nothing else reads the topic yet; section 11's
  collision idea (the head's motion against what was commanded) would.

### Evidence (2026-11-10, the station host, the station closed, no chip)

- The firmware built (`pio run`, no upload): no warnings; RAM 19.0%,
  flash 23.2%.
- **Flashed 2026-11-10, about 23:28, on the OptiPlex's USB**
  (`/dev/ttyUSB0`, the user having moved the board there). Before
  flashing, the board was told from the LED strips' ESP32, which has the
  same by-id name, by its answer to the repo's relay: `LIGHT 0 27811`,
  `MAGNET OFF`, `DOOR OPEN`. esptool then read its MAC,
  `88:57:21:b3:5c:84`, section 11's; all four regions' hashes verified.
  After: `STATE` answered; `VIB 200` gave 20 windows and `VIB END`
  (216-249 mV, no piezo on D34); `LIGHT 0` answered; and `IMU 1000`,
  three times, and `imu_check.py` each got `IMU NONE`, which is what a
  board with no chip on D21/D22 says. Whether one was wired then was not
  asked.
- From `src/`, snap env stripped, after the last edit: `arm_hardware` 355
  passed, 1 skipped (with its linters); `arm_station` 2732 passed,
  offscreen. Of those, `test_flashlight_relay.py` and
  `test_flashlight_driver.py` are 111, 20 of them new, and `test_shake.py`
  33, 14 new.
- Eleven negative controls in a scratch copy of both packages, the
  unbroken copies first (111 and 33 passed, each importing the copy), each
  caught: the relay not passing IMU lines (2 tests); its limit raised to
  99999; no new IMU after a restart; IMU asked only once; 0.1 m/s^2 a
  count; turn rates left in deg/s; the no-chip warning on every NONE; an
  orientation kept over a restart; the view always drawing the piezo; the
  tile not live on the motion sensor alone; and the meter over the whole
  trace.
- `scripts/imu_check.py` against the fake board: with a chip, 59 samples
  in 0.59 s (the fake's clock, not a chip's) and the counts converted
  right; with none, `NO CHIP` and exit 5; with firmware that ignores
  `IMU`, `NOTHING CAME` and exit 6.
- `draw.py`'s frame and meter were moved into helpers for the second
  picture. The piezo's picture is pixel-identical to HEAD's in 5 cases
  (still, a burst, no sensor, nothing yet, half a second).
- The motion picture drawn from made-up samples (noise, a 25 Hz jitter of
  0.8 m/s^2, a tap) and looked at as PNGs: green, amber, red where meant.
- Built: `arm_interfaces` (`log/build_2026-11-10_23-08-23`); then, at
  the user's word ("go ahead and rebuld so gui matches current code"),
  with the station closed, `arm_hardware arm_station arm_teleop`
  (`log/build_2026-11-11_00-03-02`, copy-installed as found) and `arm_gazebo`
  (`--symlink-install`, as found). The three installed copies then
  differed from `src/` in no file. That build also installed D-066 and the
  assisted-mode commits that had not been.

### Not known

- How the arm's motion shows, and so BIG SHAKE.
- Where on the arm it goes, and how its axes line up with the arm's.
- The `VIB` readings a window beside reads of 3.4-7.2 ms (the piezo was
  not on the board).
- How long the chip's fusion takes to settle after its set-up: more than
  5 s, once (below).
- Whether the chip's calibration rises on the arm, and what that does to
  its level at rest.

### First readings (2026-11-10, the board on the OptiPlex's USB, the station closed)

The user: "sensor should be connected now", wired as above. Two runs, a
few minutes apart, the chip set up once, at the first `IMU`.

**The first, `imu_check.py --ms 5000` from 23:35:20, read nonsense:**
acceleration with gravity "taken out" at a median of 17.0 m/s^2, means
(+2.7, +6.1, -15.2), and turn rates with spreads of 11-22 deg/s;
calibration 0, 0, 0 throughout. A mean that size held for 5 s is not
motion, so the chip's own estimate of where gravity was must have been
wrong. Its orientation at the end, w 0.975, was about 120 deg from the
second run's, w 0.378 (arithmetic, from the quaternions). The user,
asked afterwards: "i was holding it the whole time, mostly steadily", in
both runs. So that 120 deg was very likely the chip's estimate moving, not
the sensor: its fusion was still settling through the first 5 s after its
set-up. How long it takes is not measured. **Until it is, the first
seconds after the board starts are suspect**: the driver sets the chip up
at its first `IMU` after each start of the board, and the tile could say
BIG SHAKE then.

**The second, 10 s, held in the user's hand, mostly steadily** (each of
the quaternion's four parts moved under 0.01 over the run):

| | |
|---|---|
| samples | 1000 in 10 s, 100.0 a second; steps 8-13 ms, none late by the board's count |
| longest read, each 100 ms | 3.4-7.1 ms, rising and falling in a repeating pattern (7.2 ms in the first run); the estimate was 2.6 ms |
| acceleration, mean x y z | +0.10, +0.10, -0.13 m/s^2; s.d. 0.09, 0.10, 0.07 |
| its strength | median 0.22, 99th percentile 0.46, highest 0.62 m/s^2 |
| the meter (strongest over 0.3 s) | median 0.39, highest 0.62 m/s^2: at or above 0.5 for 6% of the run |
| turn rate, mean x y z | +0.04, -0.17, +0.02 deg/s; s.d. 2.3, 1.0, 1.1 |
| calibration, system gyro accel | 0, 0, 1 throughout |

- **STEADY went from 0.5 to 0.8 m/s^2** on this: at 0.5 the tile would
  have flickered to SHAKING with the sensor at rest. Drawn from this run,
  the picture is green throughout and says STEADY.
- **The read is longer than estimated and still keeps time**: 3.4-7.2
  ms in the two runs against 2.6, and no sample late. The 100 kHz bus works with this
  chip; clock stretching very likely makes up the rest (not traced).

### Calibration (2026-11-10, BUILT, flashed; no profile saved yet)

The user asked whether there was a calibration routine; there was none. The
chip calibrates itself as it runs and forgets it all at every power-on,
which on the arm is every TURN ARM ON. Bosch's datasheet (section 3.10,
read 2026-11-10, Adafruit's copy, BST-BNO055-DS000-12) says what it needs:

- **Gyroscope** (3.10.2): one stable position for a few seconds.
- **Accelerometer** (3.10.1): six different stable positions, a few
  seconds each, moving slowly between them, lying square to each of x, y
  and z at least once.
- **A saved profile** (3.10.4), the offsets and radii read in CONFIG mode
  once fully calibrated and written back in CONFIG mode, "can be reused to
  get the correct orientation data immediately after 'Power of Reset'".
  The chip goes on calibrating, and overwrites what was written.

**What was built:** the board keeps one profile, the 22 bytes from 0x55 to
0x6A, in its own flash (NVS, namespace `imu`), and writes it into the chip
at every set-up, before its fusion starts. `scripts/imu_calibrate.py`
makes one: with the station closed, it streams the chip, says what to do
next from its calibration, and once the gyroscope and accelerometer both
read 3 for 0.3 s (what Adafruit's library calls fully calibrated in this
mode), asks the board to keep the chip's profile, then reads it back.

```bash
source /opt/ros/jazzy/setup.bash; source install/setup.bash; source scripts/station_env.sh
python3 scripts/imu_calibrate.py           # guided, then saved
python3 scripts/imu_calibrate.py --show    # what the board keeps
python3 scripts/imu_calibrate.py --clear   # forget it (the undo)
```

Add `--board local --device /dev/ttyUSB0` with the board on the OptiPlex's
USB. **Best done on the bench, before the sensor is fixed to the arm**: six
positions are easy by hand, and the profile is the chip's wherever it
sits. The station's driver logs the board's `IMUCAL LOADED` or `EMPTY` at
each set-up, and never saves or clears one. `imu_check.py` now says whether
the board keeps a profile.

**Evidence (2026-11-10/11, the station host, the station closed at the
end):**

- The firmware built with no warnings (RAM 19.0%, flash 24.1%) and was
  flashed about 23:57 on the OptiPlex's USB, after the board answered the
  relay as the flashlight's; MAC `88:57:21:b3:5c:84`, all four hashes
  verified. `imu_calibrate.py --show` then said the board keeps nothing.
- Its upload writes 0x1000, 0x8000, 0xE000 and 0x10000; the core's default
  partition table puts NVS at 0x9000, 0x5000 long. So a later flash should
  leave a kept profile alone: arithmetic, not tried.
- Against the fake board, its calibration rising over 4 s:
  `imu_calibrate.py` stepped through the gyroscope and accelerometer lines,
  saved, read back the same 44 digits; `--show` gave them, `imu_check.py`
  after a restart said the board wrote them in, `--clear` forgot them.
- Tests: `arm_hardware` 365 passed, 1 skipped (with its linters), from
  `src/`; `test_flashlight_relay.py` and `test_flashlight_driver.py` 121, 10
  new. Four negative controls in a scratch copy, the unbroken copy first
  (121 passed), each caught: the relay not passing IMUCAL answers; the relay
  letting any IMUCAL word through; the driver saving on each link; the
  driver silent on LOADED.

**A third reading, right after that flash** (`imu_check.py --ms 3000`,
23:57:46, the chip set up in that run; the sensor very likely lying
still, its gyroscope reaching calibration 3, which needs a stable
position): 300 samples, 100.0 a second, none late, longest read 7.0 ms;
acceleration median 0.054 m/s^2, strongest 0.17, s.d. 0.02-0.04 per axis;
turn rates s.d. 0.17-0.32 deg/s; calibration 0, 3, 0. **No start-up
nonsense this time**: sane from the first second after a set-up, unlike the
first run's 17 m/s^2. One run, still, against one run held.

**Not known:** whether a written-back profile does give sane readings at
once after a power-on, as the datasheet says, and fixes the first run's
start (try: save one, power the board off and on, `imu_check.py` at once);
how long the chip takes to reach 3 by the steps above; whether the system
calibration matters in this mode (Adafruit's rule leaves it out; it read 0
in every run).

### Collision detection: when the sensor is ready (2026-11-11, PREPARED, not run)

The user: "did you do the collision detection thing with imu yet (in case we
decide to keep the imu and use it for that?)", then "prepare for when i tell
you the sensor is ready". Nothing detects collisions from the sensor yet.
The first step is to measure whether a push or a bump stands out from the
arm's own motion at all, and two scripts are ready for it. **Neither moves
the arm**: the operator flies it from the station, and they only listen.

**The idea** (section 11's, refined): compare what the head did with what
it was told. While the arm moves, the only joint record is what the bridge
sent (`/joint_states`; reading the arm while it moves freezes the link,
D-036), so "told" is the commanded pose, and the analysis finds how far the
head trails it. Two signals:

- **Turn mismatch**: the head's turn speed from the gyro, against the turn
  speed the commanded joints give through the URDF chain. A turn speed is
  the same for every point of one link and whichever way the sensor faces,
  so only the link it is on matters. Comparing speeds, not vectors, gives a
  lower bound on the difference; with the mount's angle known, it could
  compare vectors.
- **Shake**: how hard the head accelerates, the ARM SHAKE meter's signal.

It would cover what D-066 cannot: joint 2, unreadable on the bus while the
arm moves, and a push while it moves, which D-066's rest check sees only
once the arm stops.

**On the day:**

1. Calibrate on the bench first (`imu_calibrate.py`, above).
2. Fix the sensor to the arm. Note which link: past joint 6 (the flange,
   the head) is `ee_mount`, the default; on another link, pass `--link`.
3. The board on the Jetson's hub, the station open, flying the real arm.
4. In a terminal on the station host:

   ```bash
   source /opt/ros/jazzy/setup.bash; source install/setup.bash; source scripts/station_env.sh
   python3 scripts/imu_motion_record.py ~/imu_runs/run1
   ```

   and type a label and Enter at each change. A label stands until the
   next. One run:

   | Label | What to do | About |
   |---|---|---|
   | `still` | hands off the arm and the controls | 10 s |
   | `drive` | fly normally: each joint, then the head about | 1 min |
   | `drive fast` | the same at FAST | 30 s |
   | `push head` | the arm still, push the head gently by hand, a few times | 20 s |
   | `push moving` | push gently while flying | 20 s |
   | `bump` | fly the head slowly into something soft and fixed | 3-4 bumps |
   | `still` | hands off again | 10 s |

   Labels starting push, bump, hit, knock or touch are contact phases;
   any other is ordinary. **D-066 is installed and on**: a firm bump may
   stop the arm (HARD), and teleop then waits for STOP, as it should.
5. Ctrl-C, then `python3 scripts/imu_motion_analyze.py ~/imu_runs/run1 --plot`.

**What it says:** the lag, the gyro's bias, one line per phase (shake's
median and 0.3 s peak, the measured and told turn speeds, the mismatch,
and any `/arm/contact` from D-066 in that phase), and for each signal
SEPARATES (every contact phase above every ordinary one) or OVERLAPS.
`analysis.png` has the timeline.

**Then:** if either separates, the threshold sits between the two, and the
detector, with its place beside D-066's watchers, comes from the numbers.
If both overlap, the sensor is not a collision detector here, and that is
the finding.

**Evidence (2026-11-11, the station host, the station closed, no arm):**

- `src/arm_teleop/test/test_imu_motion.py`, 13 tests. A single joint
  turning makes the head turn at exactly that joint's rate, for joints 1,
  2 and 5 from an arbitrary pose (within 0.01 rad/s). The lag is found
  again. A made-up run, its sensor turned by an arbitrary fixed rotation,
  0.15 s behind its command, with a gyro bias, noise and a push: the lag
  found as 0.15 s, the bias within 0.003 rad/s, and both signals SEPARATE.
  The recorder's sample times, its joint rows by name, and that it only
  subscribes.
- Seven negative controls in a scratch copy with its own `scripts/`, the
  unbroken copy first (13 passed): no lag searched; the bias left in; the
  lag not applied; a wrong time step; only "push" taken as contact;
  samples spaced forward; and the recorder made to publish. Each caught.
- `arm_teleop` from `src/`, with its linters: 910 passed, 1 skipped, and
  one lint finding in the new test, fixed; the new test and the linters
  then 15 passed.
- The recorder run for 7 s on a private domain with nothing publishing:
  it said NO IMU SAMPLES YET, took a label, and on SIGINT wrote all six
  files, which the analysis read and refused for having no samples.

### The first recording on the arm (2026-11-11, `~/imu_runs/run1`)

The user, after D-066's first day: "specifically, when going down it has a
hard time dtecting collisions... could the imu need calibrating?" The
sensor is on the head, behind the wrist camera (link6, the analysis's
default `ee_mount`). The operator recorded 21:56:28-22:03:39 (431 s:
41,861 IMU samples, 42,849 `/joint_states` rows), with the table's labels
plus `drive down` (down and up, touching nothing) and `bump down` (down
onto something soft and fixed; what was used was not recorded).

- **Calibration is not it.** Gyroscope and accelerometer read 3 in all
  41,861 samples. The chip had reached 3 by itself on the arm at 20:15
  (the driver's log); the board keeps no profile, so it is lost at the
  next power-off.
- **Both signals OVERLAP**, the script as committed: shake, ordinary
  phases up to 3.54 m/s^2 (`drive fast`, 0.3 s peak) against contact
  phases from 2.42 (`push moving`); `bump down` 2.93 against `drive down`
  2.82. Turn mismatch, ordinary up to 110.43 deg/s, a contact phase only
  38.86.
- **The told turn speed has an artifact at the script's 0.1 s average.**
  In `drive`, `/joint_states` (100 rows a second) changed in 946 of its
  13,039 rows, about 7 a second, by up to 2.67 deg a joint, so a 0.1 s
  average makes each step a burst: told peaks 102.7 and 113.4 deg/s in
  `drive` and `drive fast`, where the gyro measured 26.5 and 27.9. Run
  again with `SMOOTH_S` patched into a copy loaded by path (the script
  unchanged): 0.3, 0.5 and 1.0 s give lag correlations of 0.65, 0.72 and
  0.78, against 0.47, and both signals still OVERLAP at each (turn
  mismatch at 1.0 s: ordinary up to 11.50 deg/s, a contact phase only
  7.03). A real command stream needs an average longer than its steps.
- **Going down, the head is told to turn little**: at 1.0 s, told 5.6 deg/s
  in `drive down` and 5.5 in `bump down`, measured 6.3 and 7.9. A gyro on
  the head has little to compare when the head moves without turning.
  Inferred, not tried: on a link that turns as the arm goes down, the
  forearm, a stall would show as told turning with none measured
  (`imu_motion_analyze.py --link`).
- **D-066 reported nothing in any labelled phase.** The one `/arm/contact`
  row (HARD, joint1, current 18) is 3 s into the recording, before the
  first label.

Limits: one run; soft bumps, as the table asked; and phases are compared
by their peaks, so a short bump competes with the ordinary motion around
it in the same phase.

### Commands predicting the IMU: a contact-free baseline (2026-11-11, `~/imu_runs/base1`)

The user, not moving the sensor: "can we not do some sort of sensor fusion
between encoder and imu accelerometer/gyro to detect collision? you have my
permission to move the arm around". Approved as pasted text, the user
watching; the station restarted twice before the go, and the run waited
for its speed to read `fast` again.

**The run** (22:44:50-22:48:57): a one-off script, kept out of the repo,
published `/joy` as the on-screen controls do (axes only, every button 0,
20 Hz) into the station's teleop, HEAD mode at FAST, the head pointing
down: a check move up (the tool tip, from TF, rose 13.1 mm, so it went on),
full stick up for 1.6 s (meant as 80 mm), then twice each HEAD move axis out and back at 0.25, 0.5
and full stick, and head spin, tilt and yaw out and back at half and full;
`imu_motion_record.py` listened. Tool tip 100.9 mm above `base_link` at the
start, 108.3 at the end; no `/arm/contact` but its first latched NONE.
Folded near its base, the arm made big joint moves for small tool moves
(joint 3 by up to about 50 deg in one move), and the tool moved less than
planned: its whole height range over the run was about 44 mm, and no
sideways move went much past 25 mm of the 50 (both from the commanded
joints). Teleop's
joint speed caps at a folded pose very likely; not checked.

**The model** (`scripts/imu_fusion_check.py BASE TEST`): each joint follows
its command after a delay L through a first-order lag tau, fitted on the
contact-free run by the gyro's residual; the sensor's rotation in
`ee_mount` by Kabsch on angular velocities. Then, in the sensor's frame:
gyro residual, acceleration residual (against the second derivative of
`ee_mount`'s position), and a speed-change residual (their difference
integrated over 0.3 s, in the base frame).

- **Two fits, both at the edge of their grid.** L 0-0.4 s by tau
  0.05-0.3 s: L 0, tau 0.3, median gyro residual 3.23 deg/s. Tau widened
  to 0.8 s: L 0.4, tau 0.8, 2.28, and worse on the operator's flying
  (`drive fast` gyro residual peak 29.0 deg/s against 16.6).
- **`bump down` is below ordinary flying on every residual, in both
  fits**: second fit, gyro peak 11.2 deg/s against `drive` 21.9; acceleration
  0.31 against 0.69 m/s^2; speed change 94 against 207 mm/s (first fit:
  11.5 against 14.4, 0.33 against 0.70, 99 against 209).
- **The sideways `bump` is not robust**: the first fit's gyro peak, 19.4,
  topped every ordinary phase (16.6 at most); the second's, 21.3, did not
  (29.0). Its 99th percentiles are raised in both (first fit 17.1 deg/s
  against 9.7-11.3).
- **Not subtracted:** an acceleration offset. `still` reads 0.14 m/s^2 in
  this run (0.08 in `run1`), 42 mm/s of speed change over 0.3 s.

**So far:** a soft downward bump leaves nothing in the head's IMU that
ordinary flying does not, with or without the commands beside it. A firm
one is not tested.

### Steadier while pushing? (2026-11-11)

The user: "when the arm is moving, it jitters, but if it is pushing against
something, im sure it is a lot more steady... that is a difference that can
be detected right". `scripts/imu_steadiness_check.py RUN...`: 0.5 s windows,
half-overlapping, in which `ee_mount` is commanded to move at 5 mm/s or
more throughout (forward kinematics of the commands, averaged over 0.5 s);
in each, the RMS of the acceleration and of the turn rate, each less its
window's mean.

- **`push moving`** (the head held by hand while flying) had `run1`'s
  steadiest windows: acceleration shake down to 0.036 m/s^2 (p10 0.055),
  turn 0.19 deg/s, where ordinary flying's steadiest were 0.095 and 0.38
  (`drive`, 99 windows). The effect the user describes, in 14 windows.
- **`bump down`** did not: its steadiest, 0.226 (p10 0.310), is shakier than
  ordinary flying's; `drive down`'s was 0.308. Inferred, not checked: the
  soft object gave way and the arm kept moving.
- **A thin margin**: 0.036 against 0.095, from a handful of windows. And the
  0.5 s average counts the end of a move as "commanded to move" when the arm
  has stopped: `base1`'s four `rest` windows, min 0.023, median 0.062.
- **Shake depends on speed and pose**: `base1`'s slow, folded moves shook
  more (medians 0.84-0.94 m/s^2) than the operator's flying in `run1`
  (`drive`, `drive fast`, `drive down`: 0.46-0.66).

Next: a firm push, flown, with the recorder listening.

### Firm pushes, flown (2026-11-11, `~/imu_runs/run2`)

The operator, flying with the recorder listening (23:19:48-23:22:46,
17,442 IMU samples, calibration 3/3 throughout): down onto a book, and
sideways into their own arm ("my arm had some give"). One label was typed
`psuh push down`; the analysis read a copy with it corrected, the run's
own files unchanged.

- **The first downward pushes never pressed on the book.** Teleop held the
  arm: `holding: gripper_right_finger would go 1.02 mm into the floor`
  (23:20:53-23:21:00), until the operator switched the enclosure off at
  23:21:02 (`enclosure OFF`).
- **The two pushes after that were brief.** In each, the commands stopped
  within about 0.25 s of the head's turning slowing (gyro 9.6 to 6.4 deg/s,
  then 0.4; 23:21:05.25-05.75): most likely the stick let go (the bridge:
  0 clamped, 0 REFUSED; teleop logged nothing). So there was no stretch of
  "told to move, and still".
- **D-066 caught both, after the release**: the rest check, joint 2 4.5 deg
  short (23:21:06) and 3.5 deg (23:21:17), CONTACT. The sideways push was
  HARD on joint 1's current (23:22:10), and teleop stopped.
- **Seen in the data**: `/joint_states` carries the pose sent while the arm
  is driven and the pose read once it rests, so the "commanded" pose jumps
  by the shortfall when it stops (23:21:06.50: joint 2 from -39.42 to
  -34.89 deg). `imu_steadiness_check.py` counted those jumps as commanded
  motion: `push down`'s steadiest windows (0.021, 0.069 m/s^2) are rests.
- Steadiness otherwise: ordinary flying's steadiest window, 0.010 m/s^2 at
  23:21:40, was mid-move at about 50 mm/s, so smooth fast motion is as
  steady as a stall. The command comparison (`imu_fusion_check.py`, fit on
  `base1`): `push down` acceleration residual peak 0.34 against
  `drive down` 0.36.

- **But the head turned when it was not told to.**
  `scripts/imu_turn_excess_check.py RUN...`: per commanded move, the
  head's net rotation from the gyro (to 0.6 s after the move) less the
  rotation the commands gave, both as magnitudes. Over the three
  recordings' 103 ordinary moves, at most +4.4 deg (`run1` `drive`,
  21:58:44), and all but two at 2.3 or less. The firm pushes down: +11.3
  (23:21:04) and +8.8 (23:21:14), and the back-off after the second +8.5.
  `run1`'s soft bumps down: +6.8, +4.5, +1.3. Sideways contact, and the
  head held by hand: +2.8 at most. Inferred, not checked: the book pinned
  the tool's tip, the rest of the arm went on, and the head pivoted about
  it. Two firm pushes, a margin of about 2x, and measured after each move
  ends: a detector would sum the same over a sliding window as the arm
  moves.

**So far:** every push that reached something in this run was caught by
D-066, the downward ones once the stick was let go. The head's
unrequested turn set the two firm downward pushes apart from every
ordinary move; nothing detects from it yet. Untested: a push held after
contact.

### More pushes, and ordinary moves that tilt as much (2026-11-11, `~/imu_runs/run3`)

The operator, 23:34:50-23:38:58 (22,880 IMU samples, calibration 3/3
throughout): ordinary flying, then pushes down onto the book, some let go
at contact and some held. "i messed up the regular drive down one as in i
did push down instead": that phase was read as pushes, in a copy with its
label changed.

- **D-066**: the bridge logged one rest-check CONTACT (23:37:32, joint 2
  4.5 deg short), which never reached `/arm/contact`: the topic was stuck
  on HARD from 23:22:10 (`docs/mycobot-hardware.md` s14, "A HARD that
  never cleared", fixed in `5850a44`).
- **The pushes' unrequested turn** (`imu_turn_excess_check.py`): commanded
  0.0-4.3 deg, measured 6.0-14.6, excess +6.0 to +11.5 for the top four of
  each push phase.
- **But two ordinary moves turned as much.** 23:35:43: commanded 0.2 deg,
  measured 8.1, over a long move that took joint 2 through 25 deg and
  joint 3 through 42, the gyro reading 0.1-4.1 deg/s throughout. 23:36:54:
  commanded 18.0, measured 26.7, 13 s after teleop's `joint3 is at its
  lower limit`. Inferred, not checked: the joints' servos lag by
  different amounts, and the head tilts while big joint moves run.
- **The IMU stream had a gap**: no samples from 23:35:42.75 to 43.25.

**So far:** a firm push turns the head unasked, in the pushes read here,
but so can an ordinary move with big joint motion; the 2x margin from
three recordings is gone with the fourth. A detector would need the
turn each move should give, servo lag and all; it is not built.

## 13. Replacing the flashlight board (2026-12-08, FORWARD-LOOKING)

> `scripts/new_board_setup.py`, rehearsed against stand-ins only
> (`src/arm_station/test/test_new_board_setup.py`); **never run with a
> board.** The teachers' steps: the manual's "Lights and Flashlight Board
> Replacement".

The user, 2026-12-08: the ESP32 boards are replaced by teachers. The new
board comes off the arm's USB strip to the station computer's USB, the
station closed, and is flashed as section 3 says
(`PLATFORMIO_CORE_DIR=~/.local/share/esp-tools/platformio pio run -t upload
--upload-port <port>`), by its `/dev/serial/by-path` name, since two of
these ESP32s share a `by-id` name (section 7). Then the program opens the
port at 115200, waits out the restart the open causes, drops the boot
lines, sends `STATE`, and needs a `LIGHT`, a `MAGNET` and a `DOOR` line back
within 4 s (section 3's table: STATE changes nothing). Then the board goes
back on the arm's strip.

**What a new board cannot inherit:** the BNO055's calibration profile, kept
in the board's own flash (section 12, "Calibration"). The program says so.
The wiring to the flashlight, the magnet's L298N and the door switch moves
across by hand (sections 2 and 10).

The serial port needs `dialout`. A login older than the group
(`remote-power.md` s11's "Serial port permission") runs the tools through
`sg dialout`; a user outside it is added with `sudo usermod -aG dialout`.
