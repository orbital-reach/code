# Remote wake and reset for the camera Pi, with an ESP32

> **2026-10-11: the ESP32 is no longer the waker.** The camera Pi's power brick
> is plugged into a Matter smart plug, and RESTART CAMERAS and
> `scripts/pi_wake.sh` power-cycle that plug after a clean halt. **Section 15
> is EMPIRICAL**: the plug was paired, switched, and drove two full restarts on
> 2026-10-11, one by hand and one through the station's node. The ESP32 is
> detached. Sections 4 to 14 describe it as it was built and stay as the
> record, and as the way back if it is reattached: its firmware in
> `firmware/remote_power/` is unchanged, and the station's ESP32 code is in
> git history (`09b0c03` and before).
>
> **2026-10-12: the board itself has a new job.** The same ESP32 (MAC
> `88:57:21:b1:99:a4`) was reflashed with `firmware/led_strips/` and now
> drives the LED strips over DMX, answering as `led-strips.local`
> (`docs/led-strips/`). Reattaching it as the waker means flashing
> `firmware/remote_power/` back over that.
>
> **Section 16 (2026-12-08): replacing a smart plug, `scripts/new_plug_setup.py`.
> FORWARD-LOOKING: tested against a pretend chip-tool only, never with a plug.**
>
> STATUS: MIXED. **Section 2 and the stage 1 result in section 7 are
> EMPIRICAL**, measured on the camera Pi on 2026-09-29. **The GPIO3 wake works on
> this board.** Section 11 (the ESP32, flashed and answering on the network) is
> also EMPIRICAL, and so is **stage 2: the ESP32 has woken a halted Pi over
> Wi-Fi.** **Stage 3 (J2) is ON HOLD** by decision, and stage 4 with it; J2 has
> not been touched. The Pi's built-in watchdog is noted as the cheaper option
> and is **deliberately not enabled** (section 12). Lessons are in section 13.
> **Section 14: the station's RESTART CAMERAS button** is built; its read-only
> half is verified on the hardware, the full restart waits on a sudoers line.
>
> **Corrected later on 2026-09-29.** The first version described J2 as "two
> 2-pin headers" and ruled out `GLOBAL_EN`. Both were wrong, and it missed that
> `GLOBAL_EN` sits at **5 V**. Section 4.3's J2 facts come from Raspberry Pi
> forum posts, some quoting a Raspberry Pi engineer. **They are sourced, not
> measured on this board.**

*Written 2026-09-29, to be picked up later. Nothing here is urgent, and nothing
here should be built before the power supply question in section 8 is settled.*

---

## 1. What this is for

The camera Pi lives in the trailer. Today, bringing it up means physically
touching it. The goal is to start it and recover it **over the network, with no
wired link to the operator and without switching its power.**

Two separate needs, which need different mechanisms and are easy to conflate:

| Need | State the Pi is in | Mechanism |
|---|---|---|
| **Wake** | cleanly halted, PSU still on | 40-pin header: GPIO3 (pin 5) → GND (pin 6) |
| **Reset** | hung, crashed, or browned out | J2: `GLOBAL_EN` or `RUN` → J2's middle GND pin |

**These are two different places on the board.** Pins 5 and 6 are on the
40-pin GPIO header. J2 is a separate 3-hole footprint. The stage 1 test uses
only the 40-pin header.

**A wake will not recover a hung board**, because nothing is running to be
woken. That distinction is the single most important thing on this page.

This pairs with `arm-cameras.service` (`docs/camera-pi-runbook.md` section 0):
once the Pi boots, the cameras come up on their own. So a successful wake is a
complete recovery, not the first of several steps.

## 2. What is already true on this board (measured 2026-09-29)

```
WAKE_ON_GPIO=1
POWER_OFF_ON_HALT=0
```

read with `rpi-eeprom-config` on the camera Pi. **This is exactly the
configuration the wake needs, so no EEPROM change is required.** Bootloader is
current as of 2026-01-09.

What those two settings mean, because they are easy to set to a combination
that silently disables all of this:

- `POWER_OFF_ON_HALT=0` — a halt leaves the PMIC alive rather than powering the
  board down fully. That residual power is what listens for the wake. According
  to the bootloader docs (not tested here), setting it to `1` only takes effect
  **together with `WAKE_ON_GPIO=0`**. Then the board really does turn off, and
  only `GLOBAL_EN` can bring it back. With **both** set to `1`, the docs say the
  first boot after power is applied waits for a button press. On a trailer that
  is switched on at the mains, that looks like "the Pi is dead".
- `WAKE_ON_GPIO=1` — the firmware watches GPIO3 while halted. Set it to `0` and
  the halt still leaves power on, but nothing is listening.

If a future Raspberry Pi OS update changes either, the symptom is "the jumper
stopped working" with no error anywhere. **Re-read them before debugging
anything else.**

Board: Raspberry Pi 4 Model B Rev 1.5.

Also read on 2026-09-29, over SSH from the OptiPlex:

- **I²C1 is enabled.** `/boot/firmware/config.txt` line 11 is
  `dtparam=i2c_arm=on`, and `/dev/i2c-1` exists. That muxes GPIO3 as I²C1 SCL
  **while the Pi is running**. It does not affect the wake: in halt, the
  bootloader owns GPIO3. It does matter for the `gpio-shutdown` option in
  section 4.2 and for open question 5 (9a).
- **No GPIO tools are installed.** `gpiod` (1.6.3) is available from apt but not
  installed.
- **`/dev/gpiochip0` is `root:dialout`**, and `orbitalreach` is not in `dialout`
  on the Pi. Reading GPIO without sudo needs `sudo usermod -aG dialout orbitalreach`.
- **Power at the time looked healthy:** up 2 h after dropping the desktop,
  `vcgencmd get_throttled` = `throttled=0x0`, and no `Undervoltage` lines in this
  boot's kernel log. Whether the supply itself was replaced is not recorded.

## 3. Why not the alternatives

Recorded so this is not re-litigated later.

- **Wake-on-LAN: not available.** `ethtool eth0` on the Pi reports no wake
  capability at all — no `Supports Wake-on` line. A halted Pi 4 has nothing
  listening on Ethernet. (The **OptiPlex** is the opposite case: `eno1` is Intel
  `e1000e` with `power/wakeup` = `enabled`, so WoL is available *there*.)
- **Switching mains with a relay:** works, and is what a commercial smart plug
  does, but it is mains wiring and it power-cycles rather than halts. Kept as a
  fallback, not the plan. **Superseded 2026-10-11:** a commercial Matter plug
  now does exactly this, with no mains wiring of our own, and it cycles only
  after a clean halt, so "power-cycles rather than halts" no longer applies
  (section 15).
- **Switching the Pi's 5 V line:** **rejected.** The board has logged
  `Undervoltage detected!` (see section 8), and relay contacts plus extra
  connectors add resistance exactly in the path that is already marginal. This
  would risk turning an intermittent fault into a constant one.
- **A USB relay on the OptiPlex:** rejected because it is wired, and the
  requirement is wireless.
- **Bluetooth:** no advantage. It still needs a host in range to issue the
  command, and that host is the OptiPlex, which already reaches the Archer.

## 4. The mechanism

### 4.1 Wake, from a clean halt

```bash
sudo shutdown -h now
```

Then short **GPIO3 (physical pin 5)** to **GND (physical pin 6)** briefly —
about 100 ms. The firmware boots the board.

**Finding them.** Pin 1 is at the end of the header *furthest from the
USB/Ethernet ports*, and its solder pad on the underside is square. Odd pins
(1, 3, 5 …) are the inner row and even pins (2, 4, 6 …) are the row along the
board edge. So pins 5 and 6 are **the third pair from the pin-1 end, directly
across from each other**, not side by side in one row.

| | inner row | edge row |
|---|---|---|
| pair 1 | 1 — 3V3 | 2 — **5 V** |
| pair 2 | 3 — GPIO2 | 4 — **5 V** |
| pair 3 | **5 — GPIO3** | **6 — GND** |

**Pin 4 is 5 V, and it is still live while the Pi is halted.** It sits next to
pin 6 along the edge row and diagonally from pin 5. A slip from 4 to 6 shorts
the power supply, and 5 V into GPIO3 can damage the SoC. Do not bridge the
pins with a screwdriver or tweezers. Push a female-to-female jumper onto
**pin 6 first**, then touch its other end to **pin 5**.

A short on pins 5 and 6 while the Pi is *running* is harmless as the board is
configured today. GPIO3 is idle I²C1 SCL with a pull-up, and there is no
`gpio-shutdown` overlay (see 4.2).

### 4.2 Optional: the same pin as a clean *shutdown* button

Adding `dtoverlay=gpio-shutdown` to `config.txt` (its default pin is GPIO3)
makes a low pulse on pin 5 **while running** trigger a clean shutdown. One wire
would then do both clean shutdown and wake, with no SSH needed to halt.

The catch: **the pin becomes a toggle.** A "wake" pulse sent to a board that is
already up would shut it down. So the ESP32 would have to ping first, and a
misfire costs a shutdown. Without the overlay, a stray pulse on a running Pi
does nothing. It also conflicts with `dtparam=i2c_arm=on`, which currently
claims GPIO3 (section 2). **Not decided. Leave it off until stage 2 works.**

### 4.3 Reset, from a hang: the J2 header

J2 is **one 3-pin footprint**, not two 2-pin headers. It sits below the
Raspberry Pi logo, and it is not on the 40-pin header or in the header image.
Pin details and sources: `docs/pinouts/README.md`.

| J2 pin | Signal | Idles at | Short to GND, then release |
|---|---|---|---|
| 1 (square pad) | `GLOBAL_EN` | **5 V**, 100 kΩ pull-up | PMIC turns off, every rail dies; on release the rails come back up and the board boots — a full power cycle |
| 2 (middle) | GND | — | — |
| 3 | `RUN` | 3.3 V, 10 kΩ pull-up | SoC held in reset; on release it boots from scratch. On the Pi 4 this net is really the PMIC's power-good output (PG2), not a dedicated reset input |

A Raspberry Pi engineer is quoted saying a momentary `GLOBAL_EN` short
restarts a Pi 4 **whether halted or running**. The first version of this page
called it "a hard off, not a reset — not this one". That was wrong. It is the
stronger of the two recoveries, because it also power-cycles the PMIC and
everything it feeds rather than only the SoC. `RUN` is the gentler one.
**Which one the ESP32 drives is undecided.**

Two hazards that the original plan missed:

- **`GLOBAL_EN` sits at 5 V.** Never wire it straight to an ESP32 pin, which
  takes 3.3 V at most. It needs a transistor or optocoupler (section 6).
- **Both pull-ups are weak** (under 1 mA available). Noise on a long wire can pull
  either one low and reset the board. A fan wired to these pins is a known way
  to cause random resets. Keep the leads short and away from motors.

**Look at this board before soldering.** Check that the silkscreen matches the
table above, and whether J2 has pins fitted or only bare holes.

Sources: [RPi forums: What is the J2 header for on the Model 4B?](https://forums.raspberrypi.com/viewtopic.php?t=243488),
[Zynthian: The Pi4 J2 header](https://discourse.zynthian.org/t/the-pi4-j2-header/4684),
[RPi forums: Reset button Pi4](https://forums.raspberrypi.com/viewtopic.php?t=243530).

A reset on a hung board still interrupts whatever the filesystem was doing, so
it carries some of the same risk as pulling power. It is a recovery path, not a
routine one: everything normal should go through `shutdown -h now` and a wake.

## 5. What the ESP32 does

The ESP32 joins the **Archer's Wi-Fi**, which has no WAN. That is fine and is
the whole reason this design works here: **nothing in the path needs internet.**
The OptiPlex reaches the ESP32 on `192.168.0.x` over plain HTTP.

The Archer is a complete LAN without a WAN. Its DHCP, its Wi-Fi and the bridge
between its wired and wireless ports all run locally, so the OptiPlex on the
cable and the ESP32 on Wi-Fi are on the same subnet.

> **Done 2026-09-29:** the Archer's 2.4 GHz radio is back on as `arm-wireless`
> (WPA2, 5 GHz still off), and the ESP32 is on it (section 11).

Four things to keep right on that network:

- **Use the 2.4 GHz band.** The ESP32 has no 5 GHz radio. If Smart Connect
  merges the bands under one SSID, the ESP32 can usually still join, because it
  simply only sees the 2.4 GHz side.
- **Use WPA2, or WPA2/WPA3 mixed. Do not use WPA3-only**, because not every
  ESP32 firmware build supports it.
- **Do not use the guest network.** Guest networks isolate clients from the
  LAN, so the OptiPlex could not reach the ESP32. Check the router's "AP
  isolation" setting for the same reason.
- **Add a DHCP reservation**, as the OptiPlex (`.220`) and the Pi (`.246`)
  already have (`docs/camera-pipeline.md` section 9). **Still to do** for the
  ESP32: `88:57:21:b1:99:a4` → `192.168.0.180`. `scripts/pi_wake.sh` uses the
  mDNS name, so this is a fallback.

Without internet the ESP32 has no NTP, so its log timestamps are
time-since-boot only. Nothing else in this plan depends on NTP. From off-site:
Tailscale into the OptiPlex, then run `scripts/pi_wake.sh`. The ESP32 itself is
not on the tailnet.

Three jobs, in increasing order of ambition:

1. **Wake on request** — an HTTP endpoint that pulses GPIO3.
2. **Reset on request** — a second endpoint that pulses J2 (`RUN` or
   `GLOBAL_EN`, section 4.3).
3. **Reset on its own** — ping the Pi, and if it stops answering for some
   generous interval, pulse that same J2 line.

Job 3 is the interesting one, and it is **the layer the software watchdog
cannot reach.** `scripts/camera_watchdog.py` catches a camera that stops
producing frames; it can do nothing about a board that has locked up or browned
out, because it is not running either. An ESP32 that can see the Pi is dark is
the only thing in the system that can act on that.

**Job 3 needs a guard against fighting a deliberate shutdown**, or it will reset
the board every time someone halts it on purpose. Decide that before building
it — see the open questions.

Firmware: ESPHome or Tasmota gives an HTTP endpoint with no code written. Plain
Arduino is fine too. **Prefer whichever is easier to re-flash a year from now**,
because this is exhibit infrastructure nobody will remember the details of.

## 6. Wiring

GPIO3 and `RUN` are 3.3 V, so an ESP32 pin could in principle connect to them
directly. **`GLOBAL_EN` is 5 V and cannot** (section 4.3). Whichever lines are
used, the drive style matters:

**Drive open-drain. Never push-pull.**

- To assert: ESP32 pin to **output, low**
- To release: ESP32 pin back to **input / high-Z** — *not* output-high

GPIO3 has a pull-up to the Pi's own 3.3 V rail. Driving it high from the ESP32
back-feeds a halted board through that pin, which is exactly the situation to
avoid when the Pi is meant to be off.

Tie the grounds together.

**Required, not just preferred: an optocoupler (e.g. PC817) or a small N-channel
MOSFET (e.g. 2N7000) on each line.** The drain or collector goes to the Pi pin
and the source or emitter to Pi GND, so the transistor can only ever pull the
pin low. That makes open-drain a property of the circuit rather than of firmware
that could be flashed wrong, and it is the only safe way to reach `GLOBAL_EN`'s
5 V. An optocoupler also means the two boards share no ground at all. About a
dollar a line.

**Put a pull-down (about 10 kΩ) on each MOSFET gate**, so the Pi line stays
released while the ESP32 is booting, resetting or unplugged.

**Pick ESP32 pins that stay quiet at boot.** GPIO 0, 1, 2, 3, 5, 12 and 15 are
strapping or UART pins, and some toggle during reset. The ESP32 also resets
whenever something opens its USB serial port. On the Pi's wake pin, a glitch
is only a spurious wake. On J2 it is a spurious power cycle. Use GPIO 25, 26,
27, 32 or 33. The full per-pin table is in `docs/pinouts/README.md`.

### 6.1 Parts on hand (2026-09-29)

**A 1-channel hobby relay module.** Its signal side is `S` / `+` / `-`. Its
contact side is three screw terminals: NO, NC and, between them, the common.
The contacts are rated 10 A / 28 VDC.
- **Its contacts are an ideal isolator.** They are a dry switch with no
  electrical connection to the ESP32 at all, so they can sit across pin 5–6 or
  across `GLOBAL_EN`–GND despite the 5 V. Wire **common → the Pi signal pin,
  NO → Pi GND**, never NC. NC would hold the line low whenever the relay is
  unpowered.
- **Check the coil voltage** printed on the relay cube. `SRD-05VDC-…` is common
  and means 5 V, fed to `+` from the ESP32 board's 5 V/VIN pin. Whether a
  3.3 V ESP32 signal drives `S` reliably depends on the module (most `S/+/-`
  modules have their own driver transistor and do). Test it before trusting it.
- **Known weakness:** a 10 A relay is made for switching real current. Switching
  the Pi's ~1 mA pull-up is "dry circuit" duty, and power-relay contacts are not
  guaranteed to make reliable contact there. It usually works, but the failure
  mode is an occasional wake that does not happen. It also clicks, and a floating
  `S` at ESP32 boot can click it, so use a boot-quiet pin.

**One S8050 (NPN) and one S8550 (PNP)**, small TO-92 transistors.
- **The S8050 is the right part** for an open-collector pull-down:
  collector → Pi pin, emitter → Pi GND *and* ESP32 GND, base ← ESP32 pin through
  about **1–4.7 kΩ**, plus about **10 kΩ base → emitter** so it stays off while the
  ESP32 boots. Its collector rating (~25 V) handles `GLOBAL_EN`'s 5 V. It is
  silent and has no contact-wear or dry-circuit issue, but the grounds are
  shared (not isolated).
- **The S8550 is not useful here.** It is a PNP high-side switch, and every line
  in this plan needs pulling *low*.
- **The resistors are not on hand yet.** Never drive the base straight from an
  ESP32 pin.
- **TO-92 leg order varies by maker** (E-B-C is common for S8050, but not
  universal). Confirm it with the part's datasheet or a meter's diode test
  before wiring.

**With only these parts, only one line can be built** (one relay, one useful
transistor). Two lines need a second relay or a second S8050, e.g. the relay
on one and the S8050 on the other.

## 7. Staged plan

Each stage is a gate: it proves one thing, and its failure is unambiguous.

**Stage 0 — find the right pin while it is harmless. Optional, cheap.**
On the Pi: `sudo apt install gpiod`. Then, with the Pi **running**:

```bash
sudo gpiomon --falling-edge gpiochip0 3     # gpiod 1.6 syntax; Ctrl-C to stop
```

Touch pin 5 to pin 6 as in section 4.1. Each touch should print a
`FALLING EDGE` line. This proves the wire is on GPIO3 before the one test where
it matters. It also lets stage 2's ESP32 pulses be watched later without
halting anything. Expected side effect: requesting the line takes GPIO3 away
from I²C1 until the next reboot. Nothing uses I²C1 today. *Not yet run.*

**Stage 1 — the jumper test. No electronics.**
Run `sudo shutdown -h now` on the Pi. Wait until the green activity LED has
stopped flashing; the red power LED stays on. Then touch pin 5 to pin 6 as in
section 4.1. If it boots, the whole mechanism is proven for the cost of a piece
of wire, and the rest is construction. Confirm from the OptiPlex that the
cameras came back with nothing typed: `arm-cameras.service` active, both feeds
publishing. **If it does not boot, stop** and re-read the EEPROM settings in
section 2 before building anything.

> **PASSED, 2026-09-29.** Halted by hand, pins 5 and 6 jumpered, board booted,
> and the station showed both camera feeds with nothing typed on the Pi. From
> the OptiPlex: the previous boot's journal ends in a clean `systemd-shutdown`
> (`Syncing filesystems and block devices.` at 16:40:51), the board was back up
> about two minutes later, `arm-cameras.service` is `active` with `NRestarts=0`,
> and `throttled=0x0`. Stage 0 was skipped. The Pi has no RTC, so early-boot
> timestamps such as `ActiveEnterTimestamp` read *before* the halt time until
> NTP corrects the clock. Compare against `uptime -s`, not the journal.

**Stage 2 — ESP32 wake only.**
One GPIO, one endpoint, one function. Verify: halt the Pi from the OptiPlex,
call the endpoint, and confirm the cameras come back on their own — which also
re-proves `arm-cameras.service` end to end.

> **PASSED, 2026-09-29.** Built with the relay module (section 6.1) and
> ESPHome (section 11); `scripts/pi_wake.sh` is the endpoint call. The endpoint
> accepts only the right password. Two pulses sent to the *running* Pi left it
> untouched (same `uptime -s`, cameras still `active`). Then the real test: the
> Pi was halted, woken by `scripts/pi_wake.sh`, and the station showed the feeds.
> From the OptiPlex: the previous boot's journal ends in a clean
> `systemd-shutdown` at 17:41:35, the new boot started 17:43:07, and
> `arm-cameras.service` came up `active` with `NRestarts=0`. The ESP32 was still
> powered from the OptiPlex's USB port at the time.
>
> **Same boot, a power warning:** `throttled=0x50000` (under-voltage and
> throttling *have occurred*), from one event:
> ```
> [   63.010575] orbitalreach kernel: hwmon hwmon1: Undervoltage detected!
> ```
> followed by `Voltage normalised` 4 s later, at about the time the cameras
> start. The 16:42 boot read `throttled=0x0`. This is not the ESP32, whose
> relay contacts have no electrical path to the Pi's supply. It is section 8's
> margin, still there with the desktop gone. The user's hypothesis, **not
> tested**: an SSH login from the dev machine too soon after boot, which is the
> same pattern as the original crashes. Set aside for now by the user's choice.

**Stage 3 — ESP32 reset.**

> **ON HOLD, 2026-09-29, by decision.** Everything planned is already covered
> without J2 (section 12): `sudo reboot` over SSH restarts the Pi, and
> `shutdown -h now` plus `scripts/pi_wake.sh` turns it off and on. J2 only
> matters when the Pi hangs so badly that SSH cannot get in, and there is not
> yet enough evidence of that to justify soldering. Reopen when a hang happens
> and needs a trip to the trailer, **and** the watchdog in section 12 either
> would not have caught it or has been enabled and did not. The design below
> stays valid for when that happens. Nothing has been soldered.

Only after stage 2 is reliable. First decide between `RUN` and `GLOBAL_EN`
(section 4.3). If J2 turns out to be bare holes, soldering a header into it is
the first irreversible step in this plan; everything before it is jumper wires.
**Jumper-test J2 on a *halted* Pi first.** Run `shutdown -h now`, then short
`GLOBAL_EN` (square pad) to J2's middle pin. It should boot exactly as stage 1
did. Everything is already synced, so this proves the J2 layout at no risk.
Only after that, if wanted: the same short on a *running* Pi should reboot it.
That is a hard reset, so do it only with nothing writing to the SD card.

**If `GLOBAL_EN` passes both tests, it alone covers wake *and* reset**, so one
line could replace two. The trade: a stray pulse on GPIO3 does nothing to a
running Pi, while a stray pulse on `GLOBAL_EN` cuts its power. See open
question 9 in 9a.

**Stage 4 — the automatic ping watchdog.**
On hold with stage 3, which it needs. Last, and only if stages 2 and 3 have
been stable for a while. An automatic
reset that misfires is worse than no automatic reset, because it can interrupt
a healthy board mid-write.

## 8. Do the power supply first

**This plan is worth less than a good PSU, and should not be built before one.**

Measured on 2026-09-29: the board logged `Undervoltage detected!` and hard-crashed
three times in five minutes, each time shortly after an SSH login, while running
a full GNOME desktop (`gnome-shell` at 62% CPU). Dropping to `multi-user.target`
removed the desktop and the undervoltage events went to **zero** on the next
boot — but that removed the *trigger*, not the *margin*. A supply that browns out
under load is still a supply that browns out under load.

**Borne out the same evening:** with no desktop, it hard-crashed again as VS Code
Remote-SSH started its server on the Pi, and less often with the cameras
switched off at the hub. Plain SSH logins did not crash it. Evidence in
`docs/camera-pi-runbook.md` section 5.

Remote wake is most valuable when the board is reliable once it is up. Built
first, it would mostly be a remote way to reboot something that should not need
rebooting. **Replace the PSU, run the board for a while, and see whether there is
still a problem to solve.**

## 9. Decisions (2026-09-29)

> Written by a parallel session **before** stage 2 was built, after the user
> delegated the choices ("go with what you think is best"), and merged in
> afterwards. Rows marked **Superseded** were overtaken by what was actually
> built or decided later that day. The reasoning is in 9a.

| Question | Decision |
|---|---|
| 1, 2: who resets, and how to avoid fighting a shutdown | A human first (stages 2–3). Automatic reset comes only at stage 4. To make it safe, **the Pi announces its own shutdown**: a systemd unit whose `ExecStop` calls an ESP32 "expect silence" endpoint, ordered `After=network-online.target` so that it runs while the network is still up. This catches every deliberate shutdown, including ones not started from the OptiPlex. A hung or browned-out board never sends it. The flag clears the next time the Pi answers a ping. Automatic resets **back off and stop after 3 attempts**, so a dead SD card does not cause a reset loop. **Stages 3–4 are on hold (section 12)**, so none of this is built. |
| 3: the health signal | Ping only. The ESP32 knows nothing about ROS. |
| 4: other uses for the ESP32 | None. It handles power only. |
| 5: GPIO3 vs. I²C | Accepted. If an I²C sensor is ever needed, use I²C on another bus overlay (for example `i2c-gpio`), not I²C1. |
| 6: ESP32 power | **Its own USB supply.** Powering it from the Pi's 5 V pin would add load to the rail that is already browning out. **Built:** a wall brick, verified (section 11). |
| 7: `RUN` or `GLOBAL_EN` | **GPIO3 for wake, `GLOBAL_EN` for reset.** Two lines, so the wake stays harmless. `GLOBAL_EN` because a power-cycle recovers more than an SoC reset. The reset line is on hold. |
| Isolation (section 6) | **One optocoupler per line (e.g. PC817).** The phototransistor goes line → Pi GND, and the ESP32 drives the LED through a resistor, so the boards share no ground. **Superseded for the wake line:** it was built with the relay module (section 6.1), which isolates just as completely. For the reset line, still preferred; no PC817 is on hand, and the S8050 in 6.1 is the fallback (shared ground). |
| Firmware (section 5) | **ESPHome**, config in this repo. **Built:** `firmware/remote_power/remote-power.yaml`. |
| Network | **The Archer's 2.4 GHz radio, with a new SSID**: WPA2-PSK (AES), visible, 5 GHz off, no guest network. The OptiPlex and the Pi **never join it**. They already have `192.168.0.x` on the cable, and a second address on the same subnet over Wi-Fi would let traffic take the slow path. A wired-Ethernet ESP32 (e.g. WT32-ETH01) is the fallback if a radio in the trailer is ever unwanted. **Done:** `arm-wireless`. |
| ESP32 pins | ~~GPIO25 → wake, GPIO26 → reset.~~ **Superseded: as built, GPIO26 → wake (relay `S`).** The reset line, when built, goes on GPIO25 or GPIO27. Both are quiet at boot. **Do not follow the original row**: it would put the reset line on the pin that is now the wake. |

## 9a. Open questions, and the reasoning behind section 9

1. **Who decides to reset?** A human calling an endpoint, or the ESP32 on its
   own? Stage 4 assumes the latter is wanted; it may not be.
2. **How does an automatic reset avoid fighting a deliberate shutdown?** A
   "quiet period" flag the OptiPlex sets before halting the Pi, an ESP32
   endpoint meaning *expect silence*, or simply no automatic reset at all.
3. **How does the ESP32 know the Pi is healthy?** Ping answers whether the
   kernel is alive. It says nothing about whether the cameras are publishing —
   that is the station's and the watchdog's job, and those are better signals.
   Resist making the ESP32 clever about ROS.
4. **Does anything else want the ESP32?** It has plenty of pins. Resisting
   scope creep here is probably right: a board that only does power is a board
   that can be reasoned about when everything else is broken.
5. **Is GPIO3 needed for anything else?** It is also **I²C1 SCL**, and I²C1
   *is enabled* (`dtparam=i2c_arm=on`, section 2) even though nothing on it is
   used. An I²C sensor added later would collide, and the symptom would be
   confusing in both directions. Commenting that line out makes GPIO3 plainly
   ours. It is also needed if 4.2's `gpio-shutdown` is adopted.
6. **Where does the ESP32 get power, and what happens when *it* dies?** It
   becomes part of the trailer's critical path the moment anyone relies on it.
   Not from the Pi's 5 V pins: that adds load to the supply section 8 is worried
   about. **Partly answered 2026-09-29:** its own USB wall brick. See section 11,
   "Running it from a USB brick".
7. **`RUN` or `GLOBAL_EN` for the reset line?** `GLOBAL_EN` power-cycles
   everything the PMIC feeds and is the stronger recovery. `RUN` only resets the
   SoC, and it is 3.3 V, so it is gentler to interface. Section 4.3.
8. **Adopt `gpio-shutdown`?** It gives a clean shutdown with no SSH, at the cost
   of turning the wake pin into a toggle. Section 4.2.
9. **One line or two?** `GLOBAL_EN` alone may do wake and reset (stage 3). Two
   lines (GPIO3 for the routine wake, J2 only for recovery) keep the everyday
   path unable to hurt a running board. The parts on hand build exactly one
   line (section 6.1), so this decides what to buy. Section 9 decided two
   lines: pulsing GPIO3 on a running Pi does nothing, so the "wake" endpoint is
   safe to press at any time, and a reset line never is.
10. **Never use `dtoverlay=gpio-poweroff` as a "halted on purpose" signal to the
    ESP32.** The overlay README says it "disables the ability to trigger a boot
    by driving GPIO3 low", so it would silently break the wake this plan depends on.

## 10. What would overturn this

- **The stage 1 jumper test fails** → the wake path does not exist on this
  board as configured, and the mains-relay fallback in section 3 comes back.
- **The PSU replacement does not stop the crashes** → the problem is not power
  delivery, and a reset line is treating a symptom.
- **The Pi stops needing manual intervention at all** → then none of this is
  worth building. That is the outcome to hope for.

## 11. The ESP32 on hand (measured 2026-09-29)

> **Reused 2026-10-12** as the LED strip controller (`firmware/led_strips/`,
> `led-strips.local`). The board facts below still hold; the firmware and the
> relay on GPIO26 do not.

**Board:** a WROOM-32 module, `ESP32-D0WD-V3` rev 3.1, 4 MB flash, MAC
`88:57:21:b1:99:a4`, on a dev board with a CP2102 USB bridge (`10c4:ea60`,
`/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0`).
It shipped with Espressif's **AT firmware 2.4.0**, which is why it broadcast an
open AP named `ESP_B199A5`.

**Not the only board with that by-id path.** The electromagnet's ESP32
(2026-10-13, `docs/electromagnet.md`) has the same CP2102 and the same
`..._0001-if00-port0` name. Tell them apart by MAC before flashing.

**Stock image backed up** before the first flash, outside the repo:
`~/.local/share/esp-tools/backup/esp32-wroom32-889a4-stock-AT2.4.0-2026-09-29.bin`
(full 4 MB). Restore with `esptool --port /dev/ttyUSB0 write-flash 0 <that file>`.

**Now running ESPHome** (2026.9.1), config in
`firmware/remote_power/remote-power.yaml`. It joins `arm-wireless`, got
**192.168.0.180** from DHCP, and answers as **`remote-power.local`** over mDNS
from the OptiPlex. One button, `Wake Pi`, pulses GPIO26 (relay `S`) for 150 ms.
The web server uses digest auth. Measured from the OptiPlex: no password → 401,
wrong password → 401, right password → 200. `scripts/pi_wake.sh` wraps that call.

**Relay wired to the ESP32:** `+` → 5V, `-` → GND, `S` → GPIO26. The relay
module has a 5 V coil.

**Secrets:** `firmware/remote_power/secrets.yaml`, mode 600, gitignored
(`firmware/**/secrets.yaml`). It holds the `arm-wireless` password (typed in by
the user with `read -s`, never shown in a chat) plus generated `ota_password`,
`web_password` and `fallback_ap_password`. **Lose this file and the only way
back in is USB.** If it cannot join `arm-wireless`, the board raises its own AP,
`remote-power-fallback`.

**Tooling on the OptiPlex:** a venv at `~/.local/share/esp-tools/venv`
(`esptool` 5.3.1, `esphome` 2026.9.1). It needed `sudo apt install
python3-venv` first, because the OptiPlex had no `pip` and no `venv`. Run the
tools with `env -u PYTHONPATH`, or ROS's Python path leaks into the venv.

Traps met on the way, each with the text it showed:

- **Serial port permission.** The OptiPlex account was not in `dialout`:
  ```
  serial.serialutil.SerialException: [Errno 13] could not open port /dev/ttyUSB0: [Errno 13] Permission denied: '/dev/ttyUSB0'
  ```
  `sudo usermod -aG dialout orbitalreach` fixes new logins only. A session
  already running (VS Code included) keeps its old groups, so wrap commands in
  `sg dialout -c "…"` until the next login.
- **esptool's crystal warning is a false alarm on this board:**
  ```
  Warning: Detected crystal freq 15.32 MHz is quite different to normalized freq 26 MHz. Unsupported crystal in use?
  ```
  The ROM banner (`ets Jul 29 2019 12:21:46`) is readable at 115200 baud, which
  only happens with a 40 MHz crystal, and ESPHome's `esp32dev` default of 40 MHz
  then worked. To check a board, reset it and read the serial port at 115200.
  The first read can land mid-stream and look like garbage, so read from the
  reset onwards.
- **A POST with no body is refused before the password is checked:** HTTP
  `411` (Length Required) from `curl -X POST`. Use `curl -d ''`.
- **`api:` is deliberately absent** from the config. With no Home Assistant to
  connect, its `reboot_timeout` would restart the board every 15 minutes.

The Archer's 2.4 GHz channel moved from 7 to 4 between scans. That is
auto-channel, and harmless.

### Running it from a USB brick

The firmware needs nothing from the OptiPlex. It boots, joins `arm-wireless`,
and serves the endpoint on its own, and firmware updates go over Wi-Fi
(`esphome run … --device remote-power.local`, using the OTA password). USB is
only needed if `secrets.yaml` is lost. So any **5 V USB wall brick of 1 A or
more** is enough: the ESP32 peaks at a few hundred mA on Wi-Fi, and the relay
coil draws about 70 mA.

- **A wall brick, not a battery pack.** Many power banks switch themselves off
  when the draw is low, and the ESP32 idles low.
- **Not a Pi USB port.** It would add load to the supply section 8 is worried
  about, and a later J2 power cycle would reset the ESP32 along with the Pi,
  which defeats stage 4.
- **The relay coil is fed from the dev board's 5 V pin**, which is USB power
  after the board's input diode, so a brick feeds it the same way the OptiPlex
  did.
- **If `arm-wireless` is down** (the Archer off), ESPHome reboots the ESP32
  after 15 minutes without Wi-Fi, and raises `remote-power-fallback` in the
  meantime. GPIO26 is not a strapping pin, so those reboots should not click the
  relay. **Unverified:** listen for a click when the brick is first plugged in.
  A click there would be a spurious wake, harmless to a running Pi.

**Verified 2026-09-29:** moved from the OptiPlex's USB port to a wall brick,
and `scripts/pi_wake.sh` still worked. No click at plug-in was reported, but
nobody was specifically listening for one.

## 12. Do we need a power-cycle line at all? (decided 2026-09-29)

The question: couldn't the Pi just be shut down over SSH and brought back with
the relay? **For anything planned, yes.** A power cycle is only for the case
where SSH itself is gone:

| Situation | What recovers it | Needs J2? |
|---|---|---|
| Restart the Pi | `ssh … sudo reboot` | No, not even the relay |
| Off overnight, back later | `ssh … sudo shutdown -h now`, later `scripts/pi_wake.sh` | No, this is stage 2 |
| Brown-out that resets the board | It reboots by itself (seen 3× on 2026-09-29) | No |
| **Hung**: kernel frozen, network dead, SD I/O stuck | SSH cannot connect, and GPIO3 does nothing because the Pi never halted | **Yes**, or a trip to the trailer |

Only the last row needs J2, and the evidence for it is thin. The Pi needed a
hand at the power switch once on 2026-09-29, while it was still running the
GNOME desktop.

**2026-10-11:** the Matter plug (section 15) can do the last row's job too: it
cuts the brick. The station does that only to a Pi that does not answer ping
at all, which covers halted, hung and unpowered alike. A Pi that answers is
never cut. J2 is still not built, and is not needed for this.

### The cheaper option, kept in mind and **not** enabled

The BCM2711 has a hardware watchdog timer. When systemd is told to use it, the
system must check in every few seconds; a board that freezes stops checking in,
and the SoC resets itself. It needs no ESP32, no wiring and no soldering. It
would be a drop-in file on the Pi plus a reboot:

```
# /etc/systemd/system.conf.d/watchdog.conf   (NOT installed)
[Manager]
RuntimeWatchdogSec=15
```

- **Catches:** a frozen kernel, or a system that has stopped responding.
- **Misses:** a kernel that is alive with the network dead (systemd keeps
  checking in, and SSH still fails), and a brown-out that leaves the PMIC
  itself wedged. Only J2 covers those.
- **Not checked on this board.** Whether `/dev/watchdog` exists under Ubuntu
  here, and what systemd's `RuntimeWatchdogUSec` is today. The check was
  blocked by a tooling outage and left for when this is picked up. Look before
  assuming.

**Decision (user, 2026-09-29):** do not enable it yet, keep it in mind, and put
J2 on hold. The order to reach for when a hang does happen: **watchdog first,
J2 second.**

## 13. Lessons from building this (2026-09-29)

- **Say which header before anyone touches a pin.** "Pins 5 and 6" (40-pin
  header, the wake) and "J2" (a separate 3-hole footprint, the reset) were easy
  to mix up. The operator stopped to ask before touching anything, and that was
  right. Section 4.1's table now says which pair and warns about the live 5 V
  on pin 4.
- **The first plan's hardware facts were from memory, and one was wrong.** J2
  was described as two 2-pin headers, and `GLOBAL_EN` was ruled out. A web
  check before any wire went near the board caught both, plus the 5 V on
  `GLOBAL_EN`. Look up anything the operator will physically act on; do not
  recall it.
- **"One pin that does everything" was GPIO3, and it does less than that.** It
  wakes a Pi that halted cleanly, and nothing else. With the `gpio-shutdown`
  overlay (4.2) it would also shut one down. It never recovers a hang.
- **Passwords never go through the chat.** Chat transcripts are saved as plain
  text on disk (`~/.claude/projects/…/*.jsonl`); this session searched them. The
  `arm-wireless` password went straight from `read -rs` into the gitignored
  `secrets.yaml`, and the generated keys were written without being printed.
  Before each commit, check that nothing named `secrets.yaml` is staged.
- **Back up the stock flash before the first write.** The WROOM-32 turned out to
  run Espressif's AT firmware, which is not worth keeping, but that was only
  known after reading it. The backup took two minutes.
- **The OptiPlex had no `pip` and no `venv`.** This is what trying showed:
  ```
  The virtual environment was not created successfully because ensurepip is not available.  On Debian/Ubuntu systems, you need to install the python3-venv package using the following command.
  ```
  Fix: `sudo apt install python3-venv`.
- **ROS's `PYTHONPATH` leaks into any venv** in a shell that has sourced ROS.
  pip then complains about ROS packages it did not install:
  ```
  launch-ros 0.26.12 requires setuptools, which is not installed.
  ```
  It is noise, but run ESP tools with `env -u PYTHONPATH` so ROS's packages
  stay out of it.
- The remaining traps (the `dialout` group needing a new login or `sg`,
  esptool's false crystal warning, and HTTP 411 on a bodiless POST) are in
  section 11, each with the text it showed.

## 14. RESTART CAMERAS, from the station (built 2026-09-29)

> **Superseded in part, 2026-10-11.** Steps 1 and 3 below were the ESP32's.
> The plug replaced it: step 1 now reads the plug's on/off state, and step 3
> waits 30 s after ping goes quiet and then switches the plug off for 5 s and
> on again, once. Section 15 has the new sequence and its measured timings.
> **The sudoers line below is installed** (`sudo -n -l` listed it on
> 2026-10-11), and a full restart has run through `camera_pi_power`. **The
> button itself has since been pressed from the icon, and it worked** (the
> operator, 2026-10-11). The steps are kept as they were built.

> **Status:** code built and tested against fakes (`test_camera_pi_power.py`).
> Against the real hardware, the read-only half is verified: the node reports
> `UP`, the ESP32 check succeeds with the right password and fails with a wrong
> one (HTTP 401), and a refused shutdown is caught as a refusal with the Pi left
> running. **A full restart from the button has not been run yet**, because it
> needs the sudoers line below, which only the user can install.
>
> **First real press, 2026-09-29 21:47:** the user reported "the button is not
> working". The node's log showed that it was: the click arrived, the ESP32 check
> passed, SSH got in, and sudo refused, exactly as designed without the sudoers
> line. The Pi stayed up. See "The button seems to do nothing", below.

The cameras window has a **RESTART CAMERAS** button (top left). It asks before
doing anything. Then `camera_pi_power`, a node started by `run_station.sh` beside
the supervisor, does what section 12 described by hand:

1. **Checks the ESP32 first**, with a read-only `GET /button/Wake%20Pi`, which
   answers 200 without pressing. If the ESP32 cannot be reached, nothing is shut
   down. Otherwise a restart would leave the Pi off with nothing able to turn it
   back on.
2. `ssh orbitalreach@192.168.0.246 sudo -n /usr/sbin/shutdown -h now`, then waits
   for ping to stop, and then waits 15 s more, because ping goes quiet before
   the Pi has actually halted.
3. Presses the wake relay, and waits up to 150 s for ping. If that fails, it
   presses once more, which is harmless on a running Pi.

A Pi that is already off skips step 2, and the button then reads **TURN CAMERAS
ON**. The reasoning, and every timeout, is in
`src/arm_station/arm_station/power/sequence.py`. The topics are
`/station/camera_pi/restart` (`std_msgs/Empty`, **never latched**, because a
latched request would restart the Pi every time the node restarts) and
`/station/camera_pi/power` (`std_msgs/String`, latched, one code from
`sequence.py`). The node's log is in `$TMPDIR/arm_station_camera_pi_power.log`.

### One-time setup on the Pi: let the SSH key shut it down

The OptiPlex already logs in to the Pi with a key, but `sudo` there wants a
password. Without the rule below, a restart ends at step 2 with
**FAILED_SHUTDOWN** and the node logs:

```
orbitalreach@192.168.0.246 refused the shutdown: sudo: a password is required - see docs/remote-power.md section 14
```

On the Pi, allow **exactly that one command** and nothing else. The rule is
checked with `visudo` before it is installed, because a broken file in
`/etc/sudoers.d/` breaks `sudo` altogether:

```bash
echo 'orbitalreach ALL=(root) NOPASSWD: /usr/sbin/shutdown -h now' > /tmp/arm-camera-power
sudo visudo -cf /tmp/arm-camera-power && sudo install -m 0440 -o root -g root /tmp/arm-camera-power /etc/sudoers.d/arm-camera-power
sudo -n -l /usr/sbin/shutdown -h now      # prints the command if allowed; runs nothing
```

The file name must not contain a `.`, because sudo skips such files in
`sudoers.d`. `SHUTDOWN_COMMAND` in `camera_pi_power.py` must match this line
word for word. Change one, change both.

### What a restart does not touch: the cameras' own power

**The cameras stay powered while the Pi is off.** Measured 2026-09-29: the
camera hub (Genesys `05e3:0610`, and the VIA `2109:3431` above it) reports
`bmAttributes 0xe0`, which means self-powered, and it runs from its own brick
(`camera-pipeline.md` section 8). So a Pi restart:

- **fixes** anything the Pi got wrong: a hung capture service, a stuck
  driver, the network.
- **does not reset a camera** that has wedged itself, because its power never
  drops.

Whether the hub can switch its ports off from software (`uhubctl`) is **not
known**. The descriptor that says so needs root to read, and `uhubctl` is not
installed on the Pi.

**Decision (2026-09-29):** leave it. There is no evidence of a camera wedging
itself yet. If one does, work down `camera-pipeline.md` section 7c: first
unbind and rebind the camera's driver, in software; then try `uhubctl`; then
use the hub's own switches, by hand. The remote version of that last step
would be a second relay on the hub's DC input. That is a new build and is not
planned.

**Closing the station mid-restart can leave the Pi off.** Teardown kills
`camera_pi_power` wherever it is. If that happens between steps 2 and 3,
`scripts/pi_wake.sh` wakes it, and the node logs `stopped mid-restart`.

### The button seems to do nothing

**Read the node's log before anything else**; it answered this in one line on
2026-09-29:

```bash
tail -20 ${TMPDIR:-/tmp}/arm_station_camera_pi_power.log
```

It looks like nothing happened because the failure is easy to miss. **RESTARTING...**
(**PLEASE WAIT...** since 2026-10-12, when the same button also shows the
station switching the Pi on or off) lasts about 3 s when the refusal comes at step 2, and the failure sentence under it
is replaced after `FAILURE_HOLD_S` (30 s), once monitoring sees the Pi `UP` again.
Look away and the button is simply back. **Open (offered, not decided):** keep the
failure sentence on screen until the next press.

To check the sudoers line from the OptiPlex without shutting anything down:

```bash
ssh -o BatchMode=yes orbitalreach@192.168.0.246 'sudo -n -l /usr/sbin/shutdown -h now; ls /etc/sudoers.d/'
```

To check the plug (2026-10-11) without switching it. Through a pipe, never
into a file: section 15 says why.

```bash
/snap/bin/chip-tool onoff read on-off 1 1 2>&1 | grep -a "Data ="     # Data = true, means ON
```

### The SSH-login crashes do not involve the button

On 2026-09-29 the Pi hard-crashed twice as VS Code Remote-SSH connected to it
(`camera-pi-runbook.md` section 5). The restart's step 2 logs in the way that
has never crashed it: one command, a key, over the wired switch. The same kind
of login ran at least seven times that evening without a crash. So the button
is not at risk from this, but the supply behind it is still marginal
(section 8).

### Lessons from building it (2026-09-29)

- **The Pi's login is `orbitalreach`, not `arm`.** The first SSH attempt, as
  `arm@`, was refused. The station host's account name does not carry over.
- **Build the safe half against the real hardware first.** Before any sudoers
  line existed, three things were run for real: the read-only `GET` on the
  ESP32, the same request with a deliberately wrong password (401), and the
  refused shutdown. Between them they exercised every real call except the
  press and the halt, with no way to leave the Pi off.
- **Try a new node on a private graph.** It ran on `ROS_DOMAIN_ID=77` so its
  latched `/station/camera_pi/power` could not reach the station on domain 16.
- **An event used to cut a wait short can start the work it waits for.**
  `stop()` sets `_requested` so the worker wakes at once, and the worker read
  that as a restart request. The worker now re-checks `_stop` after clearing
  the request, so quitting can never start a restart.
- **A state that clears itself reads as "it did nothing".** That is the symptom
  above. A failure has to stay on screen until someone has had a chance to read
  it.

## 15. The Matter plug: RESTART CAMERAS without the ESP32 (2026-10-11)

> **Status: EMPIRICAL**, measured on the OptiPlex and the camera Pi on
> 2026-10-11, except where a number is marked ESTIMATED. Why this plug and not
> another is D-023 in `station-decisions.md`.

The camera Pi's power brick is plugged into a **Linkind Matter smart plug**
(it reports itself as Leedarson `Smart Plug`, firmware `1.00.00`). The
OptiPlex controls it with the `chip-tool` snap (`v1.5.1.0+snap`, revision 315)
over `arm-wireless`. There is no cloud, account or phone app anywhere in the
path, which matters because the Archer has no WAN.

| Fact | Value |
|---|---|
| Matter node id, endpoint | **1**, **1** (the camera Pi). The station has three: **2** is the arm's (`ARM_PLUG_NODE` in ros.env), **3** the LED strips' (`plug_node` in lights.toml, paired 2026-10-13, start-up-on-off 0: stays off after a power cut) |
| Address | `192.168.0.247` by DHCP on 2026-10-11. chip-tool finds it by mDNS each time, so a new address is harmless |
| Clusters | Identify, Groups, OnOff, Descriptor. **No power metering** |
| After a power cut | `start-up-on-off` = 1 (ON), written and read back. It shipped as null, which means "restore previous" |
| One chip-tool command | 2.3 s, every time, for reads and switches alike |
| Pairing state | `~/snap/chip-tool/common/chip_tool_config.ini` and `chip_tool_config.alpha.ini`; backup in `~/.config/arm_station/chip-tool-backup/` (mode 700) |

### What a restart does now

`src/arm_station/arm_station/power/sequence.py` is the authority; in short:

1. **CHECKING:** read the plug. Unreadable: stop, `FAILED_NO_WAKER`. Reads
   OFF while the Pi answers ping: stop too, because then the plug is not what
   powers the Pi, and nothing could turn it back on after a shutdown. Unless
   the Pi started just after the plug did: then the plug is sent ON and read
   again (since 2026-11-30, D-082; "The camera plug said OFF with its power
   on", below).
2. **STOPPING:** `sudo -n /usr/sbin/shutdown -h now` over SSH, then wait up
   to 60 s for ping to stop, then **30 s more**, then check ping once again.
   A Pi that answers at any point here is never cut: `FAILED_SHUTDOWN`.
3. **WAKING:** plug off, 5 s, plug on. Each switch is tried up to 3 times,
   and counts only when the plug reports `status = 0x00 (SUCCESS)`.
4. **BOOTING:** wait up to 150 s for ping. One power cycle only: a second
   would cut a Pi that might be mid-boot.

A Pi that does not answer at all skips step 2 and is cycled at once (or, if
the plug is off, just switched on). **Power is never cut while the Pi answers
ping.** That is the difference from the ESP32: a GPIO3 pulse did nothing to a
running Pi and could be repeated freely, and a power cut on a Pi still writing
its SD card can corrupt it.

`scripts/pi_wake.sh` does steps 3 and 4 by hand, under the same rule: it
refuses while the Pi answers, and waits until the Pi has been silent for 30 s
before it cuts anything. On 2026-10-11 it refused on the running Pi, as it
should, without switching the plug.

**Two halves of the restart now also run alone (2026-10-12, D-025).** The
station's SHUT DOWN button asks `camera_pi_power` on `/station/camera_pi/shutdown`
for `shut_down`: steps 1 and 2 under the same rules (no CHECKING state, because
the station's log reads that as a restart), then plug OFF, and it is left off.
Opening the station runs `wake`, because `run_station.sh` starts the node with
`wake_on_start:=true`, first thing, before the arm and the stack (D-026): ping first, and only if the Pi is silent AND its plug
reads OFF, plug on and step 4. A silent Pi on a live plug is left alone (it may
be booting after an outage: the plug comes back on by itself); that one is
RESTART CAMERAS'. **Run on the real plug and Pi on 2026-10-12**: `wake` read
the plug OFF, switched it on, and the Pi answered 41 s later; `shut_down` cut
the plug 45 s after its request, with the Pi halted first (station-decisions.md
D-025 has the times).

### POWER SWITCHES: the plugs with the station closed (2026-10-31, D-055)

> **Status:** reading EMPIRICAL (the installed window read all three plugs
> on 2026-10-31); switching through it NOT YET TRIED on any plug.

If the station was force-quit or will not respond, its power nodes are gone
and every plug is left on. Double-click **Power Switches** on the desktop (or
find it in the menu). It reads each plug (REAL ARM node 2, CAMERAS node 1,
ROOM LIGHTS node 3) and pings the two computers, and offers:

- **TURN OFF** per plug. The arm and the camera Pi are shut down over SSH
  first, and their plug is cut once they have gone quiet and stayed quiet
  for 30 s: about 45 s each, as SHUT DOWN takes. The arm falls where it
  stands if it is not resting; the window warns before.
- **CUT POWER NOW**, offered only when a computer would not shut down, or
  its plug is on while it does not answer: one more shutdown request, then
  the plug, whatever the computer did.
- **TURN EVERYTHING OFF**: the arm, the cameras, then the lights, stopping
  at the first that fails.
- **TURN ON**: the plug on. The computer starts by itself; the station finds
  it on when it next opens.

It uses the station's chip-tool lock, so it can share the machine with a
running station, but the station is not told what changes; the window says
when the station is still running. Starting or closing the station does
not close it: `kill_sim.sh`'s list does not name it. Its log is appended to
`$TMPDIR/arm_station_power_switches.log` (`/tmp/...` on the station host).
Installed on a new machine with `scripts/run_power_switches.sh
--install-launcher`; `--check` lists the plugs it would show. Rules and
reasons: `arm_station/power/switches.py` and D-055.

### Measured

**By hand** (a throwaway script, the same steps), 2026-10-11 22:10, times from
the shutdown command:

| Step | Time |
|---|---|
| Pi's journal: `System is powering down` | 2.0 s |
| Pi's journal: `Syncing filesystems and block devices`, then `Journal stopped` | 6.5 s |
| Ping stops | 8.0 s |
| 30 s margin over; plug off | 41.4 s |
| Plug on, after 5 s | 48.7 s |
| Ping back | 89.3 s (40.6 s after plug on) |
| SSH back | 91.8 s |

**Through `camera_pi_power`**, 2026-10-11 22:53, the installed node started
the way the icon starts it (`env -i`, log to a file in `/tmp`), on
`ROS_DOMAIN_ID=77` so nothing reached a station:

| From the request | Report |
|---|---|
| 0.0 s | `CHECKING` |
| 2.3 s | the plug reads ON; `STOPPING` |
| 42.5 s | `WAKING` |
| 44.9 s | plug switched off |
| 52.2 s | plug switched on; `BOOTING` |
| **94.6 s** | **`UP`** |

The first boot from the plug, from plug on: ping 42.4 s, SSH 44.9 s. All three
boots from the plug (22:07, 22:11, 22:54): `throttled=0x0` and no
`Undervoltage detected!`. The boot before them, at 21:37 with the brick still
in the wall, had one `Undervoltage detected!` 13 s in and `throttled=0x50000`,
so the plug did not add a problem; three boots are too few to say it removed
one. Both clean halts end with `Syncing filesystems and block devices` before
`Journal stopped`.

**ESTIMATED, not measured:** the 30 s margin (`HALT_SETTLE_S`) and the 5 s
off time (`OFF_S`). What the Pi does after its journal stops (the final
unmount and sync) cannot be seen from the network, and this plug has no power
reading that would show the board going idle. 30 s was chosen to be generous;
it costs about 25 s a restart. A serial console on the Pi's UART, or a plug
with power metering, would measure it.

**Not caused by the plug:** the Pi's FAT boot partition logs this on every
boot, and did on the four boots before the plug existed:

```
There are differences between boot sector and its backup.
```

`fsck.fat` calls it "mostly harmless", and it is the same with clean and hard
power-offs alike.

### One-time setup on a station host

Bluetooth is needed only to pair. The OptiPlex has none built in
(`/sys/class/bluetooth` did not exist), so it has a TP-Link UB500 adapter.
It needed nothing installed: kernel 7.0 loads `rtl_bt/rtl8761bu_fw.bin`,
which `linux-firmware` already ships. Ignore guides that blacklist `btusb` and
build Realtek's driver; they are for kernels before 5.16. Then:

```bash
sudo snap install chip-tool          # connects bluez, network, avahi-observe by itself
```

A store-bought Matter device only pairs against the **production** root
certificates, and the snap ships only test ones. The snap is strictly confined
and can read nothing in your home except its own folder, so they go there:

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/project-chip/connectedhomeip.git
cd connectedhomeip && git sparse-checkout set credentials/production/paa-root-certs
mkdir -p ~/snap/chip-tool/common/paa-root-certs && cp credentials/production/paa-root-certs/* ~/snap/chip-tool/common/paa-root-certs/
```

That was 145 files on 2026-10-11 (repo `becff2b`). Then pair it with the
plug's 11-digit code, freshly plugged in (its pairing window closes after a
while; unplug it and plug it back in to reopen it). **Not under sudo:**

```bash
read -rs -p "arm-wireless password: " PW; echo
read -r -p "11-digit setup code: " CODE; CODE=${CODE//[^0-9]/}
chip-tool pairing code-wifi 1 arm-wireless "$PW" "$CODE" --paa-trust-store-path ~/snap/chip-tool/common/paa-root-certs 2>&1 | tee ~/snap/chip-tool/common/pair.log | tail -15
unset PW
chip-tool onoff write start-up-on-off 1 1 1      # come back ON after a power cut
```

It took 35 s and ended `Device commissioning completed with success`. The log
does not contain the Wi-Fi password; it says only `Setting wifi credentials
from parameters`. **Photograph the plug's QR code before anything else:** if
the code is lost, the plug can never be paired again.

### Traps hit while building it

- **chip-tool prints nothing, and exits 0, when its output is a file.** Any
  file, even one in its own folder. AppArmor denies the snap the inherited file
  handle, and the kernel log has one line per attempt:

  ```
  apparmor="DENIED" operation="file_inherit" class="file" profile="/snap/snapd/28254/usr/lib/snapd/snap-confine" name="/tmp/...
  ```

  It first looked like an `env -i` problem, because that was the run with a
  redirect. It is not. Pipes always work (`| tee` is fine, as above), and
  that is how the node and `pi_wake.sh` read it. Because the exit code is 0
  either way, both judge chip-tool only by its output: `Data = true,` /
  `Data = false,` for a read, `status = 0x00 (SUCCESS)` for a switch.
- **`sudo chip-tool` keeps its pairing in `/root`.** The snap stores state in
  `$SNAP_USER_COMMON`, which is the HOME of whoever runs it. Paired under sudo,
  the station (running as you) would find no plug. Upstream's docs use sudo;
  here nothing needs it, Bluetooth included.
- **`/snap/bin` is not on the PATH the icon's `env -i` launch gives.** The node
  calls `/snap/bin/chip-tool` by full path.
- **A `<placeholder>` pasted into bash is a redirect.** Copying a command that
  had `<11-digit-code>` in it ran nothing and said only:

  ```
  bash: 11-digit-code: No such file or directory
  ```

  Commands for someone else to paste should read their values with `read`, as
  above, never contain angle brackets.
- **The pairing files hold the fabric's private key.** Whoever has them
  controls the plug. Lose them and the plug must be factory reset and paired
  again. Back them up outside the repo; never commit them.
- **Following a log with `tail -f | awk` can print nothing.** `mawk`, Ubuntu's
  awk, buffers piped input, so a watcher waiting for `camera Pi: UP` sat out
  its whole timeout while the restart had already finished. The node's log had
  every line. Use `grep --line-buffered`, or `awk -W interactive`, or just read
  the log afterwards.
- **The Pi's brick was moved while the Pi was running** (2026-10-11 ~22:06),
  before it had been shut down. ~~It came back fine, with no filesystem repair,
  but that was luck.~~ **Not quite fine (found 2026-10-12).** The cut landed in
  an unattended security upgrade (the run started 22:05:06 and was installing
  libxml2), so dpkg's update
  journal was never merged, and every `apt install` on the Pi refused until it
  was, with:

  ```
  E: dpkg was interrupted, you must manually run 'sudo dpkg --configure -a' to correct the problem.
  ```

  The boot's journal stops at 22:05:49 with no shutdown lines, and the tail of
  `/var/log/unattended-upgrades/unattended-upgrades-dpkg.log` is NUL bytes:
  both are what a power cut leaves. `dpkg --verify` passed on the four packages
  left pending (libxml2, libxml2-utils, man-db, libc-bin) before the fix, and
  `sudo dpkg --configure -a` then cleared it (2026-10-12). Halt it first:
  `pi_wake.sh` and the node will not cut a running Pi, and a person unplugging
  it should not either.

### Lessons (2026-10-11)

- **A successful pairing log is full of red error lines.** The run that ended
  `Device commissioning completed with success` printed all four of these.
  Before diagnosing a failed pairing from its errors, check whether the same
  lines were in this one:

  ```
  Error, Long discriminator is required
  Failed to start commissionable node discovery over Wi-Fi PAF: src/controller/SetUpCodePairer.cpp:286: CHIP Error 0x0000002F: Invalid argument
  FAIL: ConnectDevice: GDBus.Error:org.bluez.Error.Failed: le-connection-abort-by-local (36)
  Failed to extract AKID from PAA: src/crypto/CHIPCryptoPALOpenSSL.cpp:1577: CHIP Error 0x000000D8: The item referenced in the function call was not found
  ```

  The Bluetooth one was a first connection attempt: `PASE establishment
  successful` followed 5 s later. Attestation passed after the AKID line.
  That the first two are chip-tool also trying Wi-Fi PAF, which needs the long
  discriminator the 11-digit code does not carry, is a reading of the log, not
  verified.
- **The end of the pairing log is teardown.** `tail -15` showed only shutdown
  lines, which say nothing about the result. The verdict is about 30 lines
  above the end:

  ```bash
  grep -a -E "commissioning completed|Run command failure" ~/snap/chip-tool/common/pair.log
  ```
- **The IPv6 worry did not come true.** The plug's listing says "IPv6 network
  only", and the OptiPlex reaches it on the cable while it is on the Archer's
  Wi-Fi. Discovery and the secure session both ran over IPv4 found by mDNS,
  `UDP:192.168.0.247%eno1:5540`. No router setting was needed.
- **Vary one thing at a time.** The silent chip-tool first looked like an
  `env -i` problem, because the run under `env -i` was also the run with a
  redirect. Four runs, file or pipe crossed with `env -i` or a full
  environment, showed the redirect was the whole cause. Adding variables to
  the launch, the first idea, would have changed nothing, and the next test
  would have "passed" only if it happened to use a pipe.
- **Reproduce the launch's redirects, not just its environment.** The node's
  end-to-end run sent its output to a file in `/tmp` exactly as
  `run_station.sh` does, because that is the condition the snap fails under.
  The node survives it only because it reads chip-tool through pipes.
- **When the operator is about to touch a running machine's power, the first
  line of the reply is "halt it first".** The operator said they were moving
  the plug to the Pi. The reply opened with checks, and the brick came out of
  the running Pi within the minute. Checking can wait; the warning cannot.
- **A summary word widened the sample.** The first draft of "Measured" said
  that every boot that evening was free of undervoltage, and that the cameras
  were missing on four boots. The 21:37 boot's undervoltage had been measured
  by the same session an hour earlier, and the cameras were checked on three
  boots. A re-read caught both before the commit. Hold every "every", "all"
  and "each" in a findings paragraph against the list of what was actually
  looked at.

### The arm's plug missed two reads (2026-10-12, EMPIRICAL)

SHUT DOWN was pressed twice, at 11:47:37 and 11:51:58, with the real arm on
(and the station on the screen arm, D-028). Both times `arm_power` got no
answer from the arm's plug, node 2, about 21.6 s after CHECKING, and stopped
there with FAILED_NO_PLUG: nothing was parked, stopped, shut down or cut.
From `${TMPDIR:-/tmp}/arm_station_arm_power.log`:

```
[ERROR] [1791820079.561362742] [arm_power]: the arm's plug (Matter node 2) did not answer
```

**The next read answered at once.** At 11:54:19 a read-only `chip-tool onoff
read on-off 2 1`, run by hand through a pipe and under the station's lock,
took 2.3 s and said `OnOff: TRUE`. The session went over IPv6 link-local,
`UDP:[fe80::229b:a9ff:fe06:7bf4%eno1]:5540`, not IPv4 as for node 1 on
2026-10-11 (Lessons, above). Whether that has anything to do with the misses
is not known.

**Why the reads missed is not known.** `plug.py` threw chip-tool's output
away and logged only "did not answer". Since then a read is **tried three
times** (`READ_TRIES`; a read changes nothing, so a retry costs only time),
and **every miss logs chip-tool's last lines**. So the next one says why:
search the power node's log for `no answer to read`. One miss used to cancel
SHUT DOWN, though a switch was already tried three times.

**Why, the first time it was seen: the plug was busy (2026-10-13).** A SHUT
DOWN switched the arm's plug off, then read the camera Pi's (node 1), and
every read failed with:

```
[TOO] Run command failure: src/protocols/secure_channel/CASESession.cpp:2345: CHIP Error 0x000000DB: The Resource is busy and cannot process the request
```

The first read hung 21.7 s before saying so; the next two, 0.4 s apart, were
refused at once, and SHUT DOWN stopped at FAILED_NO_WAKER, safely, with the
Pi up. A second SHUT DOWN 31 s later got the same at once. A read by hand
about 110 s after the first answered in 2.3 s (`OnOff: TRUE`, over IPv6
link-local on `eno1`). So the plug held a half-done secure-session handshake
for at least 32 s and less than ~113 s, and three tries inside one second
could never outlast it. `plug.py` now waits 10, 20 and 40 s between four
tries (`READ_WAITS_S`). What left the handshake half done is not known.

**Neither plug answers ping.** Between the second miss (11:52) and the read
that worked (11:54), `ping` got nothing from node 2 (`192.168.0.231`) or node 1
(`192.168.0.247`), while the router answered and node 2 answered ARP
(`REACHABLE`). Judge a plug by a `chip-tool` read, never by ping.

### The camera plug said OFF with its power on (2026-11-30)

> **Status:** the plug's behaviour EMPIRICAL, one evening, one plug. The
> station's answer to it (D-082) is tested against fakes only: not yet run
> through the station or Power Switches on a plug.

The station's SHUT DOWN at 22:04:59, in `camera_pi_power`'s log
(`~/.ros/log`), and Power Switches' TURN OFF two minutes later
(`/tmp/arm_station_power_switches.log`):

```
[INFO] [1796094302.213923114] [camera_pi_power]: the plug reads OFF
```

```
[INFO] [1796094302.216063077] [camera_pi_power]: camera Pi: FAILED_NO_WAKER
```

```
22:06:51 [ERROR] CAMERAS: Its plug is off, but its computer still answers: it is plugged in somewhere else. Nothing was switched.
```

The user: the plug was visibly on.

- **Every read of node 1 in the day's logs said `Data = false`**, nine
  before the fix: SHUT DOWN at 17:14:42, 17:25:45 and 22:05:02, the forced
  off at 17:15:51 and 17:26:14, Power Switches at 17:16:44, 22:06:26 and
  22:06:51, and one by hand at 22:12:44. The Pi was up through all of them:
  its uptime ran unbroken from about 14:52.
- **Nothing here had switched it on.** The last switch of node 1 in
  `camera_pi_power`'s logs is a SHUT DOWN's `the plug switched off`, on
  2026-11-23 at 15:21:45. (Power Switches' log from before this boot went
  with `/tmp`, and `pi_wake.sh` logs nowhere.)
- **The Pi started with the OptiPlex.** Up 7 h 20 min at 22:12
  (`uptime -p`), so about 14:52; `last -x` on the OptiPlex: `reboot system
  boot ... Mon Nov 30 14:52`.
- **So did the plug.** `chip-tool generaldiagnostics read up-time 1 0` gave
  26981 s (`reboot-count` 16; `boot-reason` is `UNSUPPORTED_ATTRIBUTE`),
  and the Pi's `/proc/uptime`, read in the same call about 10 s later
  (ESTIMATED: four more chip-tool runs, 2.3 s each, and an ssh came
  between), 26978 s. The Pi's kernel started about 13 s after the plug.
- **`start-up-on-off`** read 1 on node 1 (on after a cut, as the table
  above says it was set), and 0 on nodes 2 and 3. Node 2, the arm's, is the
  same model and firmware (`Smart Plug`, `1.00.00`).
- **Inferred, not seen:** a power cut at about 14:52 restarted the plug,
  which switched its power on as its start-up setting asks, and went on
  answering with the state it was last switched to, OFF, on 2026-11-23.
- **One ON put it right.** `chip-tool onoff on 1 1` at 22:18:41 gave
  `status = 0x00 (SUCCESS)`, `onoff read on-off 1 1` at 22:18:43 `Data =
  true`, and the Pi answered ping straight after; its uptime, read a few
  minutes later, ran on unbroken. Done once.
- **The arm's plug agreed with its switches all day:** each of the 23 reads
  in `arm_power`'s log from 14:58:04 to 22:04:11, and Power Switches' three,
  said what the switch before it had left. Whether its power did is not
  known; nobody looked.

By hand, through a pipe and under the station's lock, never with sudo:

```bash
flock -o ~/.cache/arm_station/chip-tool.lock /snap/bin/chip-tool onoff on 1 1 | grep 'status = '
```

**What the station does now (D-082, `sequence.read_plug`).** A plug that
reads OFF while its computer answers ping is checked: the plug's uptime as
above, and the computer's `/proc/uptime` over SSH. A computer that started
within 120 s after its plug (30 s of skew allowed the other way, both
ESTIMATED) came up on it, and the plug is sent ON and read again before
anything else happens. Anything else is refused as before. It runs in the
camera Pi's RESTART CAMERAS, SHUT DOWN and forced off, the arm's TURN ARM
OFF, forced off and late answer (`came_up`), and Power Switches' TURN OFF
and CUT POWER NOW. In the node's log it reads as two `has been up N s`
lines, then `switched on`, then `reads ON`. The station's opening does not
do it: `wake` reads no plug for a Pi that answers. With node 1 put right by
hand that night, the next power cut is the first that will show it on a
real plug.

What it cannot tell apart: a Pi moved to the same power strip as its plug,
when the trailer's power comes back. Both start together, the ON goes to a
plug powering nothing, SHUT DOWN halts the Pi on power nothing here can
cut, and the next opening ends FAILED_BOOT. The reverse, a plug that says
ON with its power off, has not been seen; the arm's and the lights' plugs
(`start-up-on-off` 0) would show it after a cut.

**Lessons (2026-11-30):**

- **A plug's answer is its claim about its power, not its power.** The
  rule "OFF while the Pi answers means it is plugged in somewhere else" was
  sound on a model in which the two are the same thing. The gripper's
  lesson again (CLAUDE.md, "a status flag is not the motion").
- **Said to the user, corrected the next turn, before any code:** that a
  plug still reading OFF after an ON would show the Pi powered from
  somewhere else. A plug that is really off switches on when told, and
  then reads ON too, so the re-read tells nothing apart. Work out what each
  case would read before offering a read as the check. The plug's own
  uptime was what could tell them apart, and it was there to read.
- **Twice an edit script's count stopped it before writing:** `read_plug(io)`
  expected 3 in `sequence.py` and there 4, and `_read(device, io)` 2 for 3
  in `switches.py`, each its own `def` line (CLAUDE.md's `rough_line`
  trap). The second was a bare `assert` and printed nothing to say which.
- **The negative control's unbroken copy failed first at collection,**
  `No module named 'rclpy'`: its `PYTHONPATH` named the copy alone and
  dropped ROS's. With `:$PYTHONPATH` kept, it failed 11 tests that read
  the workspace around the package, which a copy lacks (they pass in the
  worktree), and each broken copy failed exactly those 11
  and its own: 29 with the uptime check always yes (the 21 new refusal
  tests and 8 older "somewhere else" tests), 8 with the ON taken out (the
  new tests of a plug put right).

### Still open

- ~~**A press of RESTART CAMERAS from the icon.**~~ **Done 2026-10-11:** the
  operator pressed it from the icon and it worked.
- **The 30 s margin is ESTIMATED.** See "Measured" above.
- ~~**No USB camera enumerated on the Pi on 2026-10-11**~~ **Solved
  2026-10-12: the cameras were switched off at the hub** (the operator switched
  them on; ports 1 and 2 then read `configured` and the service went
  `active`; `camera-pi-runbook.md` section 5 has the lesson). Checked on each
  boot on 2026-10-11 (21:37, 22:07, 22:54). The hub enumerates; nothing is on it. The
  operator said the hub is on. Not investigated; not a power-path finding.
  **Re-checked 2026-10-12, 09:57, on a boot from the plug: still none, and
  the hub detects nothing on ANY port.** Every port a device could be plugged
  into, on both its chips and on the USB 2 and USB 3 sides alike, reads like
  this, with no over-current (port 4 of the first chip reads `suspended`: it is
  the internal link to the second chip, which hangs there):

  ```
  /sys/bus/usb/devices/1-1.1:1.0/1-1.1-port1 state=not attached connect_type=unknown over_current=0
  ```

  The cameras are configured on ports 1 and 2 (`usb-0:1.1.1` overhead,
  `usb-0:1.1.2` side_left, `cameras.yaml`). `not attached` is the port's own
  connect bit: no device is electrically present, so no driver, service or
  power sequence on the Pi can be the cause. The arm-cameras service waits at
  `activating`, as it should with no camera. The hub's second chip (`1-1.1.4`)
  dropped and re-enumerated 10.2 s into boot, every boot looked at; whether
  that matters is unknown; the boot with the cameras on was not read for it.
  What is left is physical: the camera cables, the
  hub's per-port switches, or the hub's own brick (a self-powered hub can still
  enumerate from the Pi with its brick off). **It was the switches.** Read without root:

  ```bash
  ssh orbitalreach@192.168.0.246 'for p in /sys/bus/usb/devices/1-1.1*:1.0/*-port*; do echo "$p $(cat $p/state)"; done'
  ```

## 16. Replacing a smart plug (2026-12-08, FORWARD-LOOKING)

> Written on the dev laptop. `scripts/new_plug_setup.py` was rehearsed
> against a pretend chip-tool only (`src/arm_station/test/test_new_plug_setup.py`,
> 17 tests; five breaks of the program, each failing 1 to 4). **Never run
> with a plug.** The teachers' steps are the manual's "Smart Plug
> Replacement".

The user, 2026-12-08: "smart plugs: walk teacher through". The program runs
on the station computer, the station closed, and pairs a new plug under the
old one's node number, so `ARM_PLUG_NODE`, `plug_node` and the camera
computer's node 1 stay as they are:

1. **Checks**: chip-tool (the station's own `switches.chip_tool_present`),
   a Bluetooth adapter (`/sys/class/bluetooth/hci*`), and section 15's
   `paa-root-certs` (the station kit carries them). The Wi-Fi name and
   password come from the first `secrets.yaml` holding both: `lights.toml`'s
   `secrets`, then `firmware/led_strips/`, then `firmware/remote_power/`
   (the led-strips yaml: a copy of the latter, "same Wi-Fi and passwords"),
   else they are asked for, from the exhibit's password sheet.
2. **Which plug**: the station's own list (`switches.devices`), so its
   titles and nodes are the station's.
3. **Pairing**: section 15's `chip-tool pairing code-wifi`, under the
   station's chip-tool lock (`flock` on `plug.py`'s `CHIP_TOOL_LOCK`, as
   `pi_wake.sh` takes it), read through a pipe; success is chip-tool's
   `Device commissioning completed with success`. The 11 or 21 digits of
   the code, dashes allowed. The Wi-Fi password is masked in anything
   kept, though section 15 found chip-tool's log does not print it.
4. **After a power cut**: `start-up-on-off` 1 for CAMERAS, 0 for REAL ARM
   and ROOM LIGHTS, as read on the plugs there (above, "The camera plug
   said OFF").
5. **A read** of the new plug as the station reads it
   (`MatterPlug.is_on(tries=1)`), and a reminder to make a new station kit:
   the old kit's pairing files do not know the new plug.

`--check` reads every plug and pairs nothing.

### Not known

- Whether chip-tool pairs a new device under a node id its storage already
  holds for a dead one without complaint. Not tried; the program does not
  `unpair` first, since the old plug is gone.
- How this plug model is factory reset, which a used plug, or every plug
  after a station disk lost without its kit, needs before pairing.
- Whether the three plugs' QR codes were photographed when they were
  paired, as above asked: without a code a plug can never be paired again.
