# LED strips: the 12-channel DMX decoder

> STATUS: MIXED. Transcribed from the vendor's manual, saved 2026-10-12.
> **EMPIRICAL, 2026-10-12, on output 4 only:** the built-in solid red, green
> and blue effects showed the right colours; then, in DMX mode at address 001
> (switch 1 down, 2-10 up), the ESP32's red-green-blue test cycled in that
> order and the green light flashed. Everything else is the manual's word.
> The firmware that drives it, and the whole wiring chain from the ESP32 to
> the strips, are in `firmware/led_strips/led-strips.yaml`.

The manual is a scan, so nothing in it can be searched. What matters is
written out as text below.

| File | What |
|---|---|
| `12ch-dmx512-decoder-manual.pdf` | "12CH-DMX512 Constant decoder Operation Instruction", 4 pages. Downloaded as `Manuel_controleur_DMX_4_sorties_RGB.pdf` |

## Ratings (page 1)

- Input DC 5-24 V. Up to 5 A per channel, 12 channels; 1440 W maximum at 24 V.
- 12 constant-voltage PWM outputs, 256 levels each. Four RGB strips per decoder.
- One decoder takes **12 DMX addresses**, starting at the one its switches set.

## DMX connection: RJ45 (page 1)

| RJ45 pin | Signal | MAX485 module |
|---|---|---|
| 1 | DATA+ | A |
| 2 | DATA- | B |
| 3-6 | empty | - |
| 7, 8 | GND | GND |

There are two jacks. In the manual's photo of the case, the **left is DMX512
OUT and the right is DMX512 IN**. Go by the label printed on the unit. A
patch cable from one decoder's OUT to the next one's IN chains them (page 4:
"the UTP wire is connected hand in hand"). The manual says nothing about a
termination resistor.

## Address: DIP switches 1-9, and FUN on switch 10 (pages 1-2)

A switch pushed **down is ON**, and counts. The start address is the sum of
the ON switches:

| Switch | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Value | 1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 | 256 | FUN |

**Switch 10 (FUN) must be UP for DMX.** Down, the decoder ignores DMX and
runs its own effects (next section).

| Decoder | Address | Switches DOWN | Its DMX channels | Outputs |
|---|---|---|---|---|
| 1 | 001 | 1 only | 1-12 | output 1 = 1-3, 2 = 4-6, 3 = 7-9, 4 = 10-12 |
| 2 | 013 | 1, 3, 4 | 13-24 | output 1 = 13-15 ... output 4 = 22-24 |

Within an output, the firmware assumes R, G, B in that order. Page 3's
diagram labels each output's four terminals, but the print is too small to
read with confidence. The firmware's "Test red-green-blue" effect checks it:
**on output 4 it showed red, green, blue in that order (2026-10-12).**

## Indicator lights (page 4)

The red light is power. The troubleshooting table reads "red indication light
is on, green indication light not flash" as "dip switch is not in correct", so
**green flashing should mean DMX is being received**. That was an inference
from one table row; **confirmed 2026-10-12**: it flashed while the ESP32 was
sending.

## Built-in effects: a test with no ESP32 (page 2)

With **switch 10 (FUN) down**, switches 1-4 pick an effect as a binary number
(1 = 1, 2 = 2, 3 = 4, 4 = 8) and switches 5-8 pick its speed. This lights the
strips from the decoder alone, which separates "is the strip wired right" from
"is the DMX arriving".

| Effect | Switches down | | Effect | Switches down |
|---|---|---|---|---|
| 1 Automatic cycling | 1 | | 9 Single colour left pile-up | 1, 4 |
| 2 Seven-colour gradual change | 2 | | 10 Single colour right pile-up | 2, 4 |
| 3 RGB fade in and out | 1, 2 | | 11 Single colour left and right scan | 1, 2, 4 |
| 4 Seven-colour jumping | 3 | | 12 Single colour left and right pile-up | 3, 4 |
| 5 RGB jumping | 1, 3 | | **13 Solid red** | **1, 3, 4** |
| 6 Single colour fade | 2, 3 | | **14 Solid green** | **2, 3, 4** |
| 7 Single colour left scan | 1, 2, 3 | | **15 Solid blue** | **1, 2, 3, 4** |
| 8 Single colour right scan | 4 | | | |

Speed: switch 5 = 0.5 s, 6 = 1 s, 7 = 1.5 s, 8 = 2 s.

These are the same switches as the address. **Going back to DMX, set them to
the address again: for decoder 1, switch 1 down and switches 2-10 up.**

## Where the manual is wrong

- **Example 2 (page 2)** says switches 2, 3, 6 and 8 give "4 + 128 + 256 =
  388". By its own table those switches are 2 + 4 + 32 + 128 = 166, and 388 is
  switches 3, 8 and 9. Example 1 agrees with the table (switches 2, 3, 6 →
  2 + 4 + 32 = 38). Trust the table.
- **Effect 14** reads "Push No.2 & 3 &", with the last switch missing. The
  binary pattern of the other fourteen makes it 2, 3 and 4.

## Not in the manual: measured on the bench, 2026-10-12

Three tests, on the bench in an ordinary room, with strips on outputs 3 and 4
and the firmware's brightness linear (brightness N sends DMX N). The
enclosure will look different; these are starting points, not the tune.

- **When the DMX signal stops, the decoder holds the last colours.** With the
  patch cable pulled out of DMX IN, strips 3 (green) and 4 (half white)
  stayed lit, and the decoder's green light stopped flashing. So an ESP32
  reboot or firmware update does not black out the room. It also means a
  dead ESP32 leaves the lights frozen as they were, not off: turning them off
  has to be done on purpose, or by cutting their power.
- **DMX value 1 out of 255 is visible.** Strip 4 in white stepped through
  1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 64, 128, 192, 255, four seconds each; it
  lit at the first step, and each of the last four looked brighter than the
  one before. The whole 1-255 range is usable for the station's curve.
- **No rolling bands on a phone camera** pointed at strip 4 during the
  staircase. The station's own cameras have not been checked; they may
  expose differently.

## Blinking and power-up (firmware, 2026-10-12)

Each strip has, besides its light (colour and brightness): **blink** on/off,
**blink interval** (one on-and-off cycle, 0.5-10 s) and **blink fade** (off:
a hard blink; on: a smooth pulse). `firmware/led_strips/strip.yaml` lists the
HTTP calls. The blinking is done on the ESP32, on every DMX frame, from one
clock shared by all strips, so strips with the same interval stay in step.

- **No interval below 0.5 s**, two flashes a second. Faster flashing can
  trigger seizures in people with photosensitive epilepsy, and these light a
  whole room for children. Both the setting and the DMX code refuse it; a
  request for 0.2 s left the interval at 1.5 s (2026-10-12).
- **At power-up every strip is white at DMX 38** (15%, linear), whatever it
  was before. After an OTA restart, strips 3 and 4 came on that way by
  themselves (2026-10-12). The station's own default replaces it once it runs.
- **Seen on the bench, 2026-10-12:** strip 3 red, hard blink at 1 s; strip 4
  blue, fade at 2 s; then both at 1.5 s, red on while blue peaked. It looked
  right. The fade's shape (`FADE_GAMMA` 2.2 in `dmx_output.h`) is ESTIMATED
  and looked even on the bench; tune it with the brightness curve.

## From the station: the `lights` node (D-030, 2026-10-12)

The station never talks to the ESP32 itself. The GUI publishes the lighting it
wants on `/station/lights/scene` (`arm_interfaces/LightScene`, latched), and
`arm_station`'s `lights` node sends it over HTTP, sending only what changed and
everything again after the ESP32 restarts. `docs/station-contracts.md` has the
topics; D-030 in `docs/station-decisions.md` the reasoning.

- **Per machine:** `~/.config/arm_station/lights.toml`, from
  `lights.example.toml` beside this file. The ESP32's address, the path to
  ESPHome's `secrets.yaml` (the node reads `web_password` from it), which
  strip is which, the brightness curve, and the station's dim white. Without
  the file the node reports `NOT_CONFIGURED` and does nothing.
- **Installed on the OptiPlex 2026-10-12** with the bench strips as
  `bench_3` and `bench_4`. **Since 2026-10-30** it lists strips 1-6 as
  `strip_1` to `strip_6`, labelled "Strip 1" to "Strip 6" until someone
  writes down which wall each one lights: decoder 1's four, and decoder 2's
  outputs 1 and 2 (firmware strips 5 and 6). The old file is beside it as
  `lights.toml.bak-2026-10-30`. `run_station.sh` starts the node wherever that
  file exists; by hand it is `ros2 run arm_station lights`.
- **The station's side** (2026-10-12): dim white when the GUI starts and
  whenever a mission closes, the mission's own lighting from the moment it is
  opened. In the mission editor, "Room lighting": tick "Give this mission its
  own lighting", then one setting for all strips or one per strip (colour
  swatches or "Custom...", brightness %, blink with interval and smooth fade),
  and TEST LIGHTS to see it on the strips before saving.
- **Between missions** (2026-10-30): the mission list's Options,
  "Lighting between missions...", sets what the room shows while no mission
  is open. It is the editor's lighting section in a window, behind the PIN,
  with TEST LIGHTS; CANCEL puts the room back. Kept in
  `~/.config/arm_station/idle_lighting.json`; the usual dim white until one
  is chosen. A mission with no lighting of its own shows the usual dim
  white, not this (D-030).
- **Brightness is 0-1 as the eye sees it**, mapped to DMX through the file's
  curve (min_level 1, gamma 2.2 to start: 0.4 is DMX 35, 0.6 is 84). **Colours
  are converted** from screen sRGB: `#FF8000` goes out as (255, 56, 0).
- **Run on the bench:** two scenes from `ros2 topic pub`, and the ESP32 read
  back exactly what the node computed (roadmap, "Mission lighting").

**The plug (2026-10-13).** The decoder's 24 V supply is on a third Linkind
Matter plug, **node 3**, paired with the same command as nodes 1 and 2
(`docs/remote-power.md` section 15) and set to stay off after a power cut
(`start-up-on-off` 0, read back as 0). Pairing state is backed up in
`~/.config/arm_station/chip-tool-backup/2026-10-13-node3/`. `lights.toml`'s
`plug_node = 3` lets the node switch it: on at the station's start if it
reads off, and off on `/station/lights/power_request`. The ESP32 can join it
later on its own USB brick; it reboots to dim white, and the node re-sends
the scene. **It has (the user, 2026-11-24: "led controller esp32 is on plug
that connects to lights plug")**, so a power cut takes the ESP32 too, and it
stays off with the plug until something switches the plug on: the station's
opening, or RESTART EVERYTHING (D-080). SHUT DOWN switches it off last, after the arm and the cameras,
and the station closes only once it reports `OFF` (2026-10-13).

**`ONLINE` does not mean a scene arrived.** It means the ESP32 answers and
holds what was last asked for, which is also true before anything has been
asked. The first live run reported `ONLINE` throughout and changed nothing,
because every publish had failed. Read the ESP32 back over HTTP to know.

**The blink field was first called `on`, and `ros2 topic pub` could not set
it.** YAML reads a bare `on` as true, so the field name became a boolean:

```
Failed to populate field: attribute name must be string, not 'bool'
```

It is `enabled` now (`Blink.msg`). A field named `on`, `off`, `yes`, `no`,
`true` or `false` would do the same: PyYAML, which the ros2 CLI uses, reads
each of those as a boolean (checked 2026-10-12; `y` and `n` stay strings).

**Hiding a tool's output hid that error, and the first diagnosis was wrong.**
The test script sent `ros2 topic pub`'s output to `/dev/null`, so the failure
above was invisible; it looked like the scene was lost in flight, and
`--keep-alive` was added on that theory. The next run, with the output shown,
printed the real cause in its first line. Never silence the tool whose
failure you are chasing. `--keep-alive` stayed, as a precaution, and the
scripts say so; it was not the fix.

**After the station switches the plug, it assumes nothing about the ESP32**
(2026-10-13). With the decoder's supply and the ESP32's brick on plug node 3,
switching it off and on restarts the ESP32. Measured through the lights node,
twice: it first answered **8 s after the plug reported on** (38:15 -> 38:23,
reporting an uptime of 4 s; 39:54 -> 40:02). The node checks every 5 s, so 8 s
is an upper bound, not the boot time; how much of it is the ESP32 starting
and how much the plug's relay and the brick is not known. The first
run showed a gap: the node's tolerance for one missed check, meant for a busy
ESP32, took the boot for a blip and reported `ONLINE` for 5 s while it was
still booting. `Lights.forget()` now runs after every switch, so the next
miss reads `OFFLINE`, and the whole scene is resent once it answers.

## Checking it from the OptiPlex (run 2026-10-12)

The board answers as `led-strips.local` (192.168.0.180 by DHCP, the address
the remote-power firmware also got). Without the password the web server
answers 401, which is the cheapest "is it up" check:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://led-strips.local/
```

With it, read a strip or drive one. The password goes to curl on stdin
(`-K -`), so it shows up in neither the output nor the process list:

```bash
S=firmware/led_strips/secrets.yaml
PW=$(sed -n -E "s/^web_password:[[:space:]]*[\"']?([^\"']*)[\"']?[[:space:]]*$/\1/p" $S)
printf 'user = "admin:%s"\n' "$PW" | curl -s -K - --digest 'http://led-strips.local/light/Strip%204'
printf 'user = "admin:%s"\n' "$PW" | curl -s -K - --digest -d '' 'http://led-strips.local/light/Strip%204/turn_on?effect=Test%20red-green-blue'
```

**A silent serial log is not a dead board.** `esphome logs` over USB, run
straight after `esphome run ... --no-logs`, printed nothing for 30 s on
2026-10-12: the board had finished booting before the logger attached, and
ESPHome logs events, not a heartbeat. The HTTP check above answered at once.

## `led-strips.local` stopped resolving: Wi-Fi power saving (2026-10-12)

A test run sent 14 commands by name; the first 8 got `HTTP 000` after 5.0 s
each, then the rest went through. The board was up the whole time. Once the
failures were checked one at a time:

```
curl exit 6 (could not resolve host) after 5.0 s, while curl http://192.168.0.180/ answered 401 in 0.14 s
```

```
getent hosts led-strips.local exited 2 after 5.1 s, three times in a row
```

The ESP32's default Wi-Fi power saving ("light") lets the radio doze and miss
multicast, and `.local` names are looked up by multicast. With
`power_save_mode: none` in `led-strips.yaml`, 8 lookups out of 8 answered in
80-237 ms, and a 45 s run of 14 commands all went through. That is one
sample, on one evening. **A script that must not miss should use the IP**,
192.168.0.180 by DHCP on 2026-10-12.

**The USB serial log was no help here, and may have hurt.** A 150 s
`esphome logs` capture printed one line fragment (`n, 0 failed`) 1.5 million
times. The board cannot send that much at 115200 baud, so the repetition is
the log program's. The board also restarted once during the capture, cause
unknown; opening the USB serial port can reset these boards. The firmware
now reports its own health on the web page instead: **Reset reason**,
**Uptime** (a drop means it restarted), **WiFi signal** and **DMX frame rate**
(about 30 when frames flow, 0 if the DMX task stalls).

## Replacing the lights board (2026-12-08, FORWARD-LOOKING)

> `scripts/new_board_setup.py`, rehearsed against stand-ins only
> (`src/arm_station/test/test_new_board_setup.py`); **never run with a
> board.** The teachers' steps: the manual's "Lights and Flashlight Board
> Replacement".

The user, 2026-12-08: the ESP32 boards are replaced by teachers. On the
station computer, the station closed, with the new board on its USB:
`esphome run firmware/led_strips/led-strips.yaml --device <port>
--no-logs` with the station's own tools (`~/.local/share/esp-tools/venv`,
as above), then `esphome logs` on the same cable for up to 45 s, whose
`IP Address:` line is the board's new address from the router. That goes
into `lights.toml`'s `host`, the only line changed, and the board must
then take the web password from `secrets.yaml` (digest login, as the
lights node uses). A new board keeps the old one's name, `led-strips`.

**The router gives the board its address.** It was `192.168.0.180` by DHCP
on 2026-10-12, with no reservation recorded; the manual's Router
Replacement asks for one, so a new router gives it the same address.

**`secrets.yaml` is git-ignored**, so the code's git bundle never carried
it: a station computer restored from its kit before 2026-12-08 would have
had no lights password. The kit now carries `firmware/*/secrets.yaml`
(D-087, `station-computer-replacement.md` s2), and the board can only be
built with it.

`scripts/install_board_tools.sh` installs the tools (esphome 2026.9.1,
esptool 5.3.1, as on the OptiPlex) and builds this program once, so its
toolchain is downloaded while there is internet; the station kit's restore
runs it.
