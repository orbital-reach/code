# The electromagnet end effector

> STATUS: MIXED, 2026-10-13. Sections 3 and 5 are EMPIRICAL: the circuit
> was proven on the bench with LEDs in place of the magnet, and the firmware
> and relay were run against the real ESP32 on the OptiPlex's USB. Section 6
> is EMPIRICAL: the relay ran on the Jetson against the real ESP32 with
> LEDs in place of the magnet. Section 7's station side is built into
> `install/` and was launched on the mock arm (EMPIRICAL there); **it has not
> been run from the icon on the real arm, and no magnet has been connected.**
> **2026-11-05: the magnet is on the flashlight's ESP32 now (D-058), and that
> board switched the real magnet on and off (section 10, EMPIRICAL); not yet
> from the icon on the real arm.**
> Its two buttons and 2 s reverse (D-059) are built and tested; the
> reverse's firmware is not yet on the board.
> Decision: D-037 in `station-decisions.md`, and D-058.

**2026-11-02: this board is the flashlight's now (D-056).** The ESP32
named in section 1 (`88:57:21:b3:5c:84`) was flashed with a flashlight test
sketch and is meant for `firmware/flashlight/`; the magnet firmware is not
on it. The user: the magnet may get a board of its own, "we will deal with
that later". `docs/flashlight.md`.

**2026-11-05: and it carries the magnet again (D-058).** The flashlight's
firmware switches the magnet too, on the same D25 and D26, and the real
arm's `magnet_driver` reaches it through `flashlight_driver`. Section 10.
Sections 4 to 7 describe the magnet's own board, kept for a magnet that
gets one again.

## 0. The ESP32 route is the BACKUP (2026-10-14)

> **ON HOLD, the same night** - the user: "lets hold off on this for now".
> The Atom route below is unbuilt and its three questions are open; the
> ESP32 route is what is built and in `install/`.

The user, the night it was finished: use the GPIO pins on the arm's own end
(the M5 Atom: a pin row with 5V and GND, a 4-pin and a 3-pin connector,
USB-C) instead of a separate ESP32, and **"keep/document the old stuff for
esp32 as backup"**. So everything below stays in the repo and keeps
working: `firmware/magnet/`, `arm_hardware/magnet_relay.py`, and
`magnet_driver`'s `jetson` backend, with undo row 21 left made because the
backup needs it.

What the Atom route would keep: the TOOL dropdown's Magnet, `magnet_teleop`,
`/magnet/command`, the arm model, PARK, and the OFF at TURN ARM OFF and SHUT
DOWN. What it would replace: only who carries the command to the pin -
`mycobot_bridge` instead of `magnet_driver`, because the arm's relay takes
one client and the bridge is it.

**Not known yet, and checked before anything is built:**

1. Which Atom pin numbers `set_pin_mode` / `set_digital_output`
   (pymycobot 4.0.7, protocol 0x60 / 0x61) actually drive. Neither
   Elephant's JN hardware page nor pymycobot's API document says (both read
   2026-10-14). A test with no joint command answers it.
2. Whether the Atom's 5V pin can carry the magnet's 0.22 A. If it can, a
   logic-level MOSFET at the arm's end replaces the L298N and the buck: the
   L298N cannot run from 5 V with 3.3 V logic (VS at least 5.8 V, section 2).
3. Whether a pin command fits between the bridge's arm commands, and whether
   the board answers it, which decides what `/magnet/state` can claim.

## 1. What it is

An end effector that is an electromagnet, switched on and off. The user's
group is designing the mount; its shape is not known yet.

| Part | What | Source |
|---|---|---|
| Magnet | Adafruit 3872, "5V Electromagnet - 2.5 Kg Holding Force - P20/15". 5 V (4-6 V "will work fine"), 0.22 A, 20 mm across, 15 mm tall, 22.7 g, 270 mm leads | adafruit.com/product/3872, read 2026-10-13 |
| Driver | an L298N module (the group's choice), channel A | ST's L298 datasheet, read 2026-10-13 |
| Supply | an adjustable buck converter into the L298N's VS, set so the magnet itself sees about 5 V | |
| Controller | an ESP32 DevKit: `ESP32-D0WD-V3` rev 3.1, CP2102 USB bridge, MAC `88:57:21:b3:5c:84` | esptool, 2026-10-13 |

Adafruit: holding force "is not how much weight they can pick up" -
divide by 5-10 for a rough lift, and only on flat bare steel. That is about
250-500 g at best, so the arm's own payload (Elephant list 250 g for the
280; never measured here) is the likelier limit.

## 2. Why these choices

- **An L298N loses voltage**, 1.8-3.2 V total at 1 A by its datasheet,
  with nothing tabulated below about 0.8 A. The buck makes up for it:
  measure at the magnet's own leads and turn the buck until they read 5 V.
- **Its supply has a floor**: VS at least VIH + 2.5 V (datasheet). With the
  ESP32's 3.3 V logic that is **5.8 V**; it would be 7.5 V with 5 V logic.
  Inputs read high from 2.3 V, so 3.3 V drives them directly.
- **10 kΩ pull-downs on IN1 and IN2.** Neither the chip nor the common
  module guide mentions any, and the ESP32's pins float while it boots.
- **GPIO25 and 26**: not strapping pins (0, 2, 5, 12, 15), not flash
  (6-11), not input-only (34-39), not the USB serial (1, 3).
- **On and off only, for now.** The L298N can reverse the magnet (a short
  pulse can free a part held by leftover magnetism) and can vary it on ENA;
  neither is used yet.

## 3. Wiring - EMPIRICAL (LED stand-ins, 2026-10-13)

5V-EN jumper: remove it if the board has one, and feed 5 V into "+5V" (row
6). The user's board had no jumper they could find; the test that decides
is the reading on "+5V" with only the buck connected: about 5 V means the
module makes its own and row 6 must be left out, about 0 V means row 6 is
needed. Whether it was done for the LED test is not recorded.

| # | From | To |
|---|---|---|
| 1 | supply + | buck IN+ |
| 2 | supply − | buck IN− |
| 3 | buck OUT+ (5.8 V to start) | L298N +12V (VS) |
| 4 | buck OUT− | L298N GND |
| 5 | ESP32 GND | L298N GND |
| 6 | ESP32 5V (VIN, never 3V3) | L298N +5V - only if "+5V" read about 0 V |
| 7 | ESP32 GPIO25 | IN1 |
| 8 | ESP32 GPIO26 | IN2 |
| 9 | 10 kΩ | GPIO25 to GND |
| 10 | 10 kΩ | GPIO26 to GND |
| 11 | OUT1 | magnet (either wire) |
| 12 | OUT2 | magnet (the other) |

ENA jumper on; ENB jumper off; OUT3, OUT4, IN3, IN4 empty.

**Proven on the bench**, with a green and a red LED back to back across
OUT1/OUT2 through 220 Ω: IN1 high lit green, IN2 high lit red, both low lit
neither. The user's report, and a serial check that OFF cancels a reverse
pulse within 50 ms. **Not yet done**: holding EN to prove the pull-downs;
setting the buck under a 22 Ω, 2 W stand-in (or ten 220 Ω in parallel);
anything with the magnet itself.

## 4. Firmware - `firmware/magnet/`

A PlatformIO project; `platformio.ini` says how to build and flash it from
the OptiPlex. Serial at 115200, one word per line: `ON`, `OFF`, `STATE`.
Each is answered `MAGNET ON <ms>` or `MAGNET OFF <ms>`, `<ms>` being its
uptime, so a reset shows as that number going back. It starts with
`MAGNET BOOT` and OFF. Anything else is ignored, because the Jetson runs
ModemManager, which may probe a new serial port with `AT` commands.

`arm_hardware/test/fake_esp32.py` models it for the tests, so a change to
the protocol is a change to both.

## 5. Opening the port reset the board - and how to open it so it does not

**EMPIRICAL, on the OptiPlex, 2026-10-13, against the real board.**

The dev board drives the ESP32's reset (EN) and boot pins from the USB
bridge's DTR and RTS through two crossed transistors: both asserted or both
released leaves the chip running; RTS without DTR resets it.

The relay's first `open_port` cleared both before `open()`, meant to avoid
a reset. It caused one, every time: pyserial clears them one after the
other, and for that instant RTS stood alone. Measured by the uptime the
board reports at the first answer after each open:

| How the port was opened | First answer after each open | ON across a reopen |
|---|---|---|
| DTR and RTS set false before `open()` | `MAGNET BOOT`, then `MAGNET OFF 34`, every time | lost |
| left alone (pyserial's default) | `MAGNET OFF 79975`, `MAGNET ON 82483`, `MAGNET ON 84991` | **kept** |

Then the fixed relay, three sessions, each ended by closing its stdin as
`magnet_driver` does: ON at 43745 ms, still ON at 45280 ms in the next
session, OFF at 48255 ms. A modem-style line (`AT+CMEE=1`) sent in the
first was refused by the relay and never reached the board.

**On the Jetson too**, kernel 4.9 and pyserial 3.4, through
`magnet_driver`'s own ssh command, 2026-10-13 (section 6): ON at 149091 ms,
still ON at 151442 ms in the next session. Leaving the lines alone works
there as well.

**Unexplained:** the first open after flashing the firmware read about 110
`MAGNET BOOT` / `MAGNET OFF 34` pairs in a burst, and one garbled line
(`MAGNET OFF6`), before the board settled. The ON that followed carried an
uptime from that session's own start, and later sessions showed no repeats.
Nothing was found to explain it.

**Reading the flash at 460800 failed**, twice (a backup of the factory
program, since dropped: the user said it was not needed):

```
A fatal error occurred: Packet content transfer stopped
```

The second time the USB link stayed up (no disconnect in the kernel log).
115200 then worked for every upload; `platformio.ini` sets it.

## 6. Through the Jetson's USB

The user: a USB cable from the OptiPlex does not reach the arm, so the ESP32
plugs into the Jetson in the arm's base. `magnet_driver` (backend `jetson`)
sends `arm_hardware/magnet_relay.py` over ssh as a base64 argument and talks
to it through ssh's stdin and stdout. Nothing is copied or written on the
Jetson, no port listens on the network, and `scripts/jetson_relay.py` is
untouched. The relay exits when stdin closes or its parent goes away.

**Read off the Jetson, read-only, 2026-10-13:**

| Check | Found |
|---|---|
| kernel, USB serial | `4.9.253-tegra`; `CONFIG_USB_SERIAL_CP210X=m`, `cp210x.ko` present |
| `er`'s groups | `tty`, `uucp`, `sudo` and others - **not `dialout`**, which owns `/dev/ttyUSB*` (`50-udev-default.rules`) |
| ModemManager | **active**, 1.18.6, run with no filter-policy flag |
| pyserial | 3.4 |
| `/dev/ttyUSB*` | none, before the ESP32 was moved there |

So one change was needed: undo row 21 in `mycobot-hardware.md` (`er` into
`dialout`), **made 2026-10-13** on the operator's pasted OK.

**Then, with the ESP32 on the Jetson's USB (EMPIRICAL, 2026-10-13):**

| Check | Found |
|---|---|
| plug-in | `cp210x converter now attached to ttyUSB0`, through a hub (`usb 1-2.4`); `/dev/ttyUSB0` is `root:dialout`, mode 660 |
| ModemManager | one line, and it left the port alone: `couldn't check support for device '/sys/devices/70090000.xusb/usb1/1-2/1-2.4': not supported by any plugin` |
| relay over ssh, three sessions | READY on the by-id path; `AT+CMEE=1` refused; ON, then still ON in the next session (no reset, section 5), then OFF |
| does it write anything | its open files while running: fds 0-2 pipes (ssh), 3 `/dev/ttyUSB0`, 4-7 two pipe pairs (pyserial's own). No regular file. After the runs nothing held the port, and no new file was in `~` |
| a run that died mid-session | the check script crashed after sending ON; the next session found the magnet still ON, uptime unbroken. A lost link keeps the state, as D-037 says |

The Jetson's clock is wrong (it read 2024-06-17), so its log times only
order events.

## 7. The control path

```
/joy --> magnet_teleop --/magnet/command--> magnet_driver --ssh--> magnet_relay --USB--> ESP32
              ^                                   |
              +---------/magnet/state------------+
```

| Node | Package | Does |
|---|---|---|
| `magnet_teleop` | `arm_teleop` | button 14 toggles what the ESP32 last reported; axis 9 to close is ON, to open is OFF, once per push, and at once when swung to the other side without letting go (2026-11-05, section 10); ignores presses while halted, and never switches off on a halt |
| `magnet_driver` | `arm_hardware` | the one owner of the ESP32. Backends `fake` (mock, Gazebo), `jetson`, `local` (the ESP32 on this machine). Publishes `/magnet/state` only from the board's answers; drops a command sent while the link is down |

Tests: `test_magnet_teleop.py`, `test_magnet_driver.py` and
`test_magnet_relay.py`, against `fake_esp32.py` on a pty.

**The whole path, run 2026-10-13** (EMPIRICAL): both nodes from `src/` in
one process on an isolated graph (domain 98, localhost, no DDS profile),
`magnet_driver` on backend `jetson`, the ESP32 on the Jetson with LEDs. The
relay was READY 0.78 s after start. Two presses of `/joy` button 14, held
three cycles as the keyboard holds them, each brought back the board's own
answer on `/magnet/state`: ON, then OFF, about 0.15 s after `magnet_teleop`
logged the press (log timestamps, a rough figure, not a latency
measurement). Afterwards nothing held the port on the Jetson.

### The station side (built 2026-10-14, into `install/`)

| Piece | What |
|---|---|
| TOOL dropdown | **Magnet** (word `magnet`) between Lidar and Nothing; `power/tool.py`, `station_env.sh` and `arm_stack.sh` agree on it (`test_tool.py` holds the three lists) |
| launch | `arm_stack.sh` turns `magnet` into `end_effector:=none magnet_mount:=adafruit_3872`, the lidar's pattern: every launch file reads "end_effector is not none" as "a gripper to drive". `robot.launch.xml` then starts `magnet_teleop` and `magnet_driver` (backend `jetson` on the real arm, `fake` on mock and Gazebo) instead of `gripper_teleop` |
| arm model | `magnet_mount:=adafruit_3872`: a box of the magnet's listed size on the flange, and the `tcp` at the middle of its face, turned 45 deg on link6 as every tool's is (`tool_tcp_yaw` in `arm.urdf.xacro`; oriented as link6 until 2026-11-16, which put HEAD's stick and the ARM VIEW's arrows 45 deg round from the grippers'). Refused beside a gripper or a lidar. `config/magnet_mounts/adafruit_3872.yaml`; the bracket's thickness is 0 until it exists |
| PARK | `park_positions_magnet` is the lidar's pose: the magnet's box lies inside the lidar's. By FK its lowest corner is 33.6 mm above the table at rest, the lowest point of PARK's line from HOME; the bare pose would put it 18.2 mm in. `test_magnet_mount_urdf.py` holds the 10 mm floor |
| OFF at the end | `arm_sequence.turn_off` calls `release_tool()` before the real stack stops (once the arm was parked, until D-043 on 2026-10-20; from the screen arm never, because no stack owns the magnet then) - so for TURN ARM OFF and SHUT DOWN both - and `arm_power` sends one OFF and waits up to 2 s for the board to say so. It never fails the sequence: the power cut unpowers the ESP32 next |

**Launched on the mock arm, 2026-10-14** (EMPIRICAL): `robot.launch.xml`
from `install/` with `magnet_mount:=adafruit_3872`, on an isolated graph.
`magnet_teleop` and `magnet_driver` (backend `fake`) came up and
`gripper_teleop` did not; `/robot_description` carried `magnet_body`; two
presses of button 14 read back ON, then OFF. The launch's whole process
group was stopped and nothing of it was left running.

**Not done:** the station showing the magnet's state; a run from the icon
on the real arm; the Gazebo launch (`sim_teleop.launch.xml`) knows nothing
of `magnet_mount`, so the simulator cannot show the magnet. **And one
consequence of the operator's choice that only SHUT DOWN and TURN ARM OFF
switch it off:** changing the TOOL away from Magnet while it is ON stops
`magnet_driver` and leaves the magnet ON, with nothing left that can switch
it off but the arm's power. Turn it off first.

## 8. Open questions

1. The buck's setting with the real magnet, and how warm the magnet gets
   held on for 10 minutes (Adafruit gives no duty cycle).
2. Whether a part drops when switched off, or needs the reverse pulse.
3. Whether the magnet's field disturbs joint 6's position sensor next to
   the flange. The 2026-10-02 magnet test (`mycobot-hardware.md` section
   11) never came back with results.

## 9. Lessons

- **A symlink-installed package makes an include live before the file it
  includes.** Adding the magnet's include to `arm.urdf.xacro` broke every
  expansion of the description for about a minute, until
  `arm_description` was built. `station-gui-testing.md` section 4 has the
  error text. Write the new file and build first; add the include after.
- **A substring check on a URDF reads its comments.** xacro keeps them, and
  this description's prose names `gripper_base`, so "gripper_base in the
  description" was true of a robot with no gripper. Parse the link names.
- **Clearing DTR and RTS to avoid a reset caused one** (section 5): the fix
  for an imagined problem made a real one. Measure the board's uptime before
  and after, rather than reasoning about the reset circuit.
- **A launch stopped by signalling its whole group sends its nodes two
  SIGINTs**, the group's and the launch's own. The second can land inside
  `destroy_node` and print a `KeyboardInterrupt` traceback on the way out.
  Ctrl-C in a terminal does the same, which is why existing nodes such as
  `joint_highlight` show it. Cosmetic: the nodes had already stopped.
- **A text search for a call counts the prose.** The relay's "writes nothing"
  test first searched its source for a bare `open(` and failed on the
  docstring's "BEFORE open()". It now walks the parsed code (`ast`) for
  calls to the builtin, and was shown to catch a copy with an `open()` added.
  CLAUDE.md's count rules, re-hit in a test rather than an edit script.
- **Two ESP32 dev boards can have the same USB name.** The magnet's board
  and the LED strips' both appear as
  `/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0`:
  cheap CP2102 bridges all report serial `0001`. The by-id path cannot tell
  them apart; the MAC can (`esptool read-mac`, or the upload log's `MAC:`
  line). The magnet's is `88:57:21:b3:5c:84`, the LED strips'
  `88:57:21:b1:99:a4`. Check it before every flash.
- **Counting a process group from `/proc` counts your own zombie.** The
  launch smoke test reported "1 process left" after stopping the launch's
  group; it was the script's own `ros2 launch` child, never `wait()`ed.
  A scan by name found nothing of the launch running. Reap the child before
  counting what is left.
- **`Popen.communicate()` after closing stdin raises** `ValueError: I/O
  operation on closed file`: it flushes stdin first. A check script crashed
  that way after sending ON, which turned out useful - the next session
  found the magnet still ON with its uptime unbroken (section 6).
- **An undo-table row number is taken by committing it, like a D-number.**
  The first approval text for the Jetson change quoted row 20, and a peer
  session committed its own row 20 minutes later; the approval had to be
  pasted again as row 21. Commit the PLANNED row, then quote its number.
- **The burst after a flash took a test's first answers, with section 5
  read the same day.** 2026-11-05: the first open after flashing
  `firmware/magnet` delivered 82,852 bytes of old `MAGNET BOOT` and
  `MAGNET OFF 35` lines (section 5's "Unexplained", again), and a hold
  script that took the first `MAGNET` line after each command as its
  answer printed `sent ON -> MAGNET OFF 35`. Nothing showed whether ON had
  landed; the run was stopped and redone. Drain until the port is quiet,
  match the answer to the command (`MAGNET ON` for ON), and read the uptime.

- **Two end-to-end runs passed on the board's word, and could not have
  failed for a loose wire.** 2026-11-05: the shared board's run on the OptiPlex (17:23) and the
  one through the Jetson (18:04) read `MAGNET ON` back 0.053 s and 0.102 s
  after the command, and were written up as the board's answers, not the magnet moving. The
  user was told each would switch the magnet on, but not asked to watch,
  and neither run waited. The first presses from the station, at 18:12:50,
  did nothing. One command found the dividing line: a read-only listener on
  `/magnet/board/state` and `/magnet/state`, and one ON and, 2 s later, one
  OFF on the station's own `/magnet/command` (about 18:16:17 and 18:16:19,
  from the script's clock and the time it ended). The board
  answered both, so the fault was past D25, and the user found a loose
  wire; when it came loose is not known. The board says `MAGNET ON` with
  the magnet's wire out, and so does the lit Magnet on in CONTROLS (D-059):
  both report the pin, not the magnet. Ask the person at the bench to watch,
  and say when.
- **A swing across can jump a re-arm band.** `magnet_teleop` re-armed its
  axis only after a reading within 0.2 of the middle. The user, holding the
  control and moving it from one side to the other, got one change and no
  second until letting go. The tests pushed, released and pushed again, and
  never swung. Fixed in `a40fd23`: past 0.5 on the other side acts at once;
  `axis_push.py` since D-059.
- **A handshake that waits for one line drops what came with it.** The
  relay's READY waited for STATE's first line (`LIGHT`) and threw away the
  rest of what it had read, which held the second (`MAGNET`). Nothing
  failed until a test expected the second line; a copy without the
  hand-on errored 21 of the relay's 27 tests (section 10).

## 10. On the flashlight's board (D-058, 2026-11-05)

The user's group wired the magnet for an STM32 (the same Adafruit 3872,
L298N and buck); the user asked for the flashlight's ESP32 to drive it
instead, so the STM32 is not used. The board is the one in section 1,
`88:57:21:b3:5c:84`, its MAC printed by esptool at each flash that day.

### Wiring (the user: "everything should be wired as youve suggested")

Section 3's table with this board: ESP32 GND to the L298N's GND terminal,
D25 to IN1, D26 to IN2, a 10 kOhm resistor from each of IN1 and IN2 to GND,
OUT1 and OUT2 to the magnet, ENA jumpered. The group's own wiring had STM32
D8 to IN1, no IN2 in the list, and the STM32's GND on the buck's IN-; the
changes were IN2 (never left floating), the two pull-downs, and the ground
at the L298N. The buck is set to 5 V (the user); where that was measured,
and the voltage at the magnet's own leads, are not known. The L298N wants
at least 5.8 V on its +12V terminal with 3.3 V logic (section 2), and what
its "+5V" terminal reads was not reported.

### The first test: the magnet firmware (EMPIRICAL)

`firmware/magnet`, flashed for the test over the OptiPlex's USB. A script
held it ON for at most 3 minutes and then sent OFF: the board answered
`MAGNET ON` at an uptime of 58932 ms (16:56:36) and `MAGNET OFF` at
238462 ms (16:59:36), its uptime unbroken between. The user: "magnet was
on, and then it just turned off". The first try's answers were the
post-flash burst (section 9), not answers.

### The combined firmware and the path

`firmware/flashlight` answers `MAGNET ON` and `MAGNET OFF` beside `LIGHT`
(`flashlight.md` s3), and was flashed onto the board the same afternoon.
One serial port, so one owner, `flashlight_driver`:

    magnet_teleop --/magnet/command--> magnet_driver (backend board)
        --/magnet/board/command--> flashlight_driver --> flashlight_relay --> ESP32
    /magnet/state <-- magnet_driver <--/magnet/board/state (what the ESP32 said)

`magnet_driver` is still in `robot.launch.xml`, on backend `board` for the
real arm now; the screen arm keeps the stand-in. So only the real arm's
stack, with Magnet the TOOL, lets a command through, and nothing on the
screen arm reaches the real magnet. D-037's rules hold: the state is only
what the board said; a command sent while the link is down is dropped and
never sent again; the relay's end puts the light out and leaves the magnet
as it is; only SHUT DOWN and TURN ARM OFF switch it off (`arm_power`'s OFF
goes through `magnet_driver` as before). The controls are the gripper's
(the user: "just tie magnet button to claw open/close").

The board answers STATE with two lines, and the relay waited for the first
only, dropping the rest of what it had read with it: the magnet's line.
It now hands that on.

**The magnet needs `flashlight.toml`** (`flashlight.md` s0): with no
`flashlight_driver`, `magnet_driver` drops every command and says so in
its log, nothing more.

**Run on the real board, 2026-11-05** (EMPIRICAL), the ESP32 on the
OptiPlex's USB: the installed `flashlight_driver` (backend local) and
`magnet_driver` (backend board) in one process on domain 96, localhost
only, the station closed. ONLINE 0.21 s after the start; `/magnet/state`
false at 0.31 s, the board's first answer; `/magnet/command` true was
answered ON 0.053 s later, and false, five seconds after, OFF 0.083 s
later; a level of 0.3 went as `LIGHT 18`. These are the board's answers
read through the drivers, not the magnet seen moving. Afterwards the port
alone read `LIGHT 0` and `MAGNET OFF` at an uptime of 45949 ms: no reset.

Tests (snap env stripped, from `src/`): `arm_hardware` 243 passed, 1
skipped; `arm_bringup` 77 passed. A copy of `arm_hardware` without the
relay's hand-on, its unbroken copy run first (27 passed): 21 of
`test_flashlight_relay.py`'s 27 errored, the magnet's half of the first
answer never arriving.

**Then through the Jetson, the same evening** (EMPIRICAL): the board on a
powered USB hub on the Jetson, the hub's own supply on the outlet of the
arm's plug (the user), so the hub and the arm switch on and off together,
and a hub feeding power back into a Jetson that is off cannot happen. Read
over ssh first: one CP2102 at `/dev/ttyUSB0`, `usb 1-2.3.1`, by-path
`platform-70090000.xusb-usb-0:2.3.1:1.0-port0`, no USB error in the kernel
log, nothing holding the port. The same run with `flashlight_driver` on
backend jetson (`192.168.50.2`, device auto), as the station's
`flashlight.toml` has it: ONLINE 0.86 s after the start, `/magnet/state`
false at 0.96 s, ON answered 0.102 s after `/magnet/command` and OFF
0.132 s, five seconds apart, and the light at `LIGHT 18`. Afterwards no
`python3` on the Jetson, the port free, no new kernel line.

**A loose wire, then held and swung (2026-11-05).** From the station the
magnet did not switch, though the board answered every command; the user
found a loose wire. Then: holding the gripper control and moving it one
way and then the other changed the magnet once, and not again until let go. The
axis re-armed only after a reading within 0.2 of the middle, and a swing
across can land none there. A push past 0.5 on the other side now acts at
once; held on one side it still acts once. `test_magnet_teleop.py` has the
case, and failed on the old rule in a copy (its unbroken copy run first).
In `install/` since that evening; a running arm stack keeps the old rule
until its controls restart.

**Not done:** the voltage at the magnet's leads while ON; whether a part
drops cleanly at OFF; how warm it gets; the station from the icon with
Magnet the TOOL on the real arm. With the lidar's CP2102N on the same
Jetson, `device = "auto"` refuses (`flashlight.md` s7): name the port.

### Two buttons, a reverse, and OFF at the start (D-059, 2026-11-05)

The user asked for the gripper's slider in CONTROLS to become two buttons,
OPEN and CLOSE, and for the magnet: pressed once for ON, once for OFF, and
CLOSE double-clicked to "send a repelling pulse for.. 2 seconds". Told that
a reversed magnet holds plain steel just as ON does and pushes away only a
magnet, the user kept 2 s. And: "when station boots up, magnet should always
start in off state".

- **The buttons** hold the gripper axis while pressed, so for the magnet a
  press is a click: CLOSE is ON, OPEN is OFF. With the magnet fitted they
  say Magnet on and Magnet off, and Magnet on is lit from `/magnet/state`.
- **The reverse**: two pushes to close within 0.4 s, no open between, and
  `magnet_teleop` asks on `/magnet/reverse` for 2 s. `magnet_driver` (board)
  passes it to `flashlight_driver` on `/magnet/board/reverse`, which sends
  `MAGNET REVERSE 2000`; the firmware sets IN1 low and IN2 high, answers
  `MAGNET REVERSE <ms>`, and after 2 s by its own clock goes off and answers
  `MAGNET OFF <ms>`. `/magnet/state` is true while reversed: it is powered,
  and holds steel. At most 5000 ms, refused above by the relay and the
  firmware both.
- **OFF at the start**: `flashlight_driver` sends MAGNET OFF the first time
  it reaches the board (D-058, amended), never on a later reconnect.

**Not run on the real board:** the firmware with REVERSE is built (compiles
cleanly) and not flashed; the board still has the one from earlier that day,
which ignores `MAGNET REVERSE`, so until it is flashed a double-click leaves
the magnet ON. Flashing needs the ESP32 on the OptiPlex's USB. **Flashed
2026-11-06**, with the door's firmware (D-061, `flashlight.md` s10); no
reverse has been sent to the board yet. Tests, from
`src/`, snap env stripped: `arm_hardware` 255 passed, 1 skipped;
`arm_teleop` 888 passed, 1 skipped; `arm_lidar` 121 passed, 1 skipped;
`arm_station` 2519 passed (offscreen); `arm_bringup` 77 passed. Negative
controls in a copy, each unbroken copy run first: without the start's OFF,
without the double-click, without the cloud's pause, and with a hold button
that does not let go when the panel folds, each failed its test.

## 11. The printed post (2026-11-28)

The magnet is fitted at the tip of the operator's printed post, 90 mm long,
on a plate over the intermediate mount the LEGO pins hold: its face is
111.4 mm out along link6 +z, where the description had the bare magnet at
16.7 (`adafruit_3872.yaml`, from their CAD). The tcp moves with it, so
Cartesian jogging turns about the magnet's real face. PARK keeps the post,
its foot and the stack 29.9 mm off the table at rest by FK; not run on the
arm. `docs/arm-end.md` has the rest.
