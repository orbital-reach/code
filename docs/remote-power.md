# Remote wake and reset for the camera Pi, with an ESP32

> STATUS: MIXED, and mostly a PLAN. **Section 2 is EMPIRICAL** — those readings
> were taken off the camera Pi on 2026-09-29. Everything from section 4 onward
> is FORWARD-LOOKING INTENT: no ESP32 has been wired to anything, and the
> jumper-wire test in stage 1 has **not** been run. Do not treat the wake as
> working until that stage passes.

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
| **Wake** | cleanly halted, PSU still on | GPIO3 (pin 5) → GND |
| **Reset** | hung, crashed, or browned out | `RUN` pads → GND |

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
  board down fully. That residual power is what listens for the wake. Set it to
  `1` and the board really does turn off, and nothing on the GPIO header can
  bring it back.
- `WAKE_ON_GPIO=1` — the firmware watches GPIO3 while halted. Set it to `0` and
  the halt still leaves power on, but nothing is listening.

If a future Raspberry Pi OS update changes either, the symptom is "the jumper
stopped working" with no error anywhere. **Re-read them before debugging
anything else.**

Board: Raspberry Pi 4 Model B Rev 1.5.

## 3. Why not the alternatives

Recorded so this is not re-litigated later.

- **Wake-on-LAN: not available.** `ethtool eth0` on the Pi reports no wake
  capability at all — no `Supports Wake-on` line. A halted Pi 4 has nothing
  listening on Ethernet. (The **OptiPlex** is the opposite case: `eno1` is Intel
  `e1000e` with `power/wakeup` = `enabled`, so WoL is available *there*.)
- **Switching mains with a relay:** works, and is what a commercial smart plug
  does, but it is mains wiring and it power-cycles rather than halts. Kept as a
  fallback, not the plan.
- **Switching the Pi's 5 V line:** **rejected.** The board has logged
  `Undervoltage detected!` (see section 8), and relay contacts plus extra
  connectors add resistance exactly in the path that is already marginal. This
  would risk turning an intermittent fault into a constant one.
- **A USB relay on the OptiPlex:** rejected because it is wired, and the
  requirement is wireless.
- **Bluetooth:** no advantage. It still needs a host in range to issue the
  command, and that host is the OptiPlex, which already reaches the Archer.

## 4. The mechanism

### Wake, from a clean halt

```bash
sudo shutdown -h now
```

Then short **GPIO3 (physical pin 5)** to **GND (physical pin 6)** briefly —
about 100 ms. The firmware boots the board.

Pins 5 and 6 are adjacent on the 40-pin header, which is what makes the
jumper-wire test in stage 1 trivial.

### Reset, from a hang

The Pi 4B carries two unpopulated 2-pin headers. **Check the silkscreen on the
actual board before soldering** — they do different things and one of them is
not what you want:

- **`RUN`** — a momentary short to GND resets the SoC. This is the reset button
  the board never shipped with, and it is the one to use.
- **`GLOBAL_EN`** — shorting this disables the PMIC. That is a hard off, not a
  reset. **Not this one.**

A reset on a hung board still interrupts whatever the filesystem was doing, so
it carries some of the same risk as pulling power. It is a recovery path, not a
routine one: everything normal should go through `shutdown -h now` and a wake.

## 5. What the ESP32 does

The ESP32 joins the **Archer's Wi-Fi**, which has no WAN. That is fine and is
the whole reason this design works here: **nothing in the path needs internet.**
The OptiPlex reaches the ESP32 on `192.168.0.x` over plain HTTP.

Three jobs, in increasing order of ambition:

1. **Wake on request** — an HTTP endpoint that pulses GPIO3.
2. **Reset on request** — a second endpoint that pulses `RUN`.
3. **Reset on its own** — ping the Pi, and if it stops answering for some
   generous interval, pulse `RUN`.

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

Both the ESP32 and the Pi header are 3.3 V, so they can be connected directly —
but the drive style matters:

**Drive open-drain. Never push-pull.**

- To assert: ESP32 pin to **output, low**
- To release: ESP32 pin back to **input / high-Z** — *not* output-high

GPIO3 has a pull-up to the Pi's own 3.3 V rail. Driving it high from the ESP32
back-feeds a halted board through that pin, which is exactly the situation to
avoid when the Pi is meant to be off.

Tie the grounds together.

**Preferred: an optocoupler or a small N-channel MOSFET on each line.** That
keeps the two boards sharing only ground, costs about a dollar, and makes the
open-drain behaviour a property of the circuit rather than of firmware that
could be reflashed wrong. Given the ESP32 will be on its own supply, this is
worth doing.

## 7. Staged plan

Each stage is a gate: it proves one thing, and its failure is unambiguous.

**Stage 1 — the jumper test. No electronics.**
Halt the Pi, then touch pins 5 and 6 together with a wire. If it boots, the
whole mechanism is proven for the cost of a piece of wire, and the rest is
construction. **If it does not boot, stop** and re-read the EEPROM settings in
section 2 before building anything.

**Stage 2 — ESP32 wake only.**
One GPIO, one endpoint, one function. Verify: halt the Pi from the OptiPlex,
call the endpoint, and confirm the cameras come back on their own — which also
re-proves `arm-cameras.service` end to end.

**Stage 3 — ESP32 reset.**
Only after stage 2 is reliable. Soldering to the `RUN` pads is the first
irreversible step in this plan; everything before it is jumper wires.

**Stage 4 — the automatic ping watchdog.**
Last, and only if stages 2 and 3 have been stable for a while. An automatic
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

Remote wake is most valuable when the board is reliable once it is up. Built
first, it would mostly be a remote way to reboot something that should not need
rebooting. **Replace the PSU, run the board for a while, and see whether there is
still a problem to solve.**

## 9. Open questions, for the discussion this belongs to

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
5. **Is GPIO3 needed for anything else?** It is also **I²C1 SCL**. Nothing uses
   I²C on this Pi today, but an I²C sensor later would collide, and the symptom
   would be confusing in both directions.
6. **Where does the ESP32 get power, and what happens when *it* dies?** It
   becomes part of the trailer's critical path the moment anyone relies on it.

## 10. What would overturn this

- **The stage 1 jumper test fails** → the wake path does not exist on this
  board as configured, and the mains-relay fallback in section 3 comes back.
- **The PSU replacement does not stop the crashes** → the problem is not power
  delivery, and a reset line is treating a symptom.
- **The Pi stops needing manual intervention at all** → then none of this is
  worth building. That is the outcome to hope for.
