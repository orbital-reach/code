# Pinout references

> STATUS: REFERENCE. The two images are third-party diagrams, saved 2026-09-29.
> The text tables below were transcribed from them. The J2 and ESP32 boot-pin notes
> come from published Raspberry Pi and Espressif material, **not from measuring
> our boards**. Check the silkscreen before you solder anything.

Images can't be grepped, so the pins this repo actually uses or plans to use are
written out as text below. `docs/remote-power.md` is the only current consumer.

| File | What | Source |
|---|---|---|
| `rpi4-gpio-header.png` | Raspberry Pi 40-pin header, physical pin number → GPIO | Raspberry Pi documentation (CC BY-SA 4.0) |
| `esp32-devkit-v1-30pin.jpg` | ESP32-WROOM-32D "DevKit V1", 30-pin, CP2102 USB | studiopieters.nl |

## Raspberry Pi 4B — the pins that matter here

| Physical pin | Name | Use in this repo |
|---|---|---|
| 1, 17 | 3V3 | — |
| 2, 4 | 5V | Wired straight to the USB-C input, so it is live whenever the PSU is |
| 5 | GPIO3 / I²C1 SCL | **Wake from halt** (short to GND). It has a fixed 1.8 kΩ pull-up on the board |
| 6, 9, 14, 20, 25, 30, 34, 39 | GND | Pin 6 is next to pin 5, which is what the jumper test uses |

**J2 is not on the 40-pin header** and not in the image. On the Pi 4B it is a
single unpopulated **3-pin** footprint below the Raspberry Pi logo: `RUN`, GND
(unlabelled), and `GLOBAL_EN`.

- `RUN` has a 10 kΩ pull-up to 3V3. On the Pi 4 it is the PMIC's power-good
  output (PG2), not a dedicated reset input. Shorting it to GND resets the SoC.
- `GLOBAL_EN` has a 100 kΩ pull-up to **5 V**. Pulling it low turns off the PMIC,
  and releasing it turns the PMIC back on. A *momentary* short therefore
  power-cycles every regulated rail. It also restarts a board that is halted.

Do not drive GLOBAL_EN from 3.3 V logic in push-pull mode, because it idles at 5 V.
Use open-drain or a transistor.

## ESP32 DevKit V1 — choosing output pins

**Ours, as measured 2026-09-29:** module `WROOM-32` (not the `-32D` in the
image's title), chip `ESP32-D0WD-V3` rev 3.1, CP2102 USB. The pin layout is the
same. **In use (since 2026-10-12):** TX2 (GPIO17) → MAX485 `DI`, the LED strips'
DMX output (`firmware/led_strips/`); VIN and GND power the MAX485 module.
**Until 2026-10-11:** GPIO26 → wake relay `S` (`docs/remote-power.md`
section 11), with GPIO25 or 27 reserved for a reset line.

**Use the board silkscreen `Dxx` number, which is the GPIO number.** The grey
numbers in the image are module pin numbers. Nothing in firmware uses them.

**Except five pins, which are printed by function:** GPIO17 and GPIO16 are
`TX2` and `RX2`, GPIO1 and GPIO3 are `TX0` and `RX0`, and the 5 V pin is
`VIN`. On 2026-10-12 "wire it to GPIO17" and "the 5V pin" sent the user
looking for a `D17` and a `5V` that are printed nowhere on the board. When
the board runs from USB, VIN carries the USB 5 V after the board's input
diode; it is also where 5 V goes in when there is no USB.

| GPIO | Verdict for driving a Pi line | Why |
|---|---|---|
| 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33 | **Good** | No boot-time activity |
| 4, 13 | Good | 4 is also a touch pad, which is harmless as an output |
| 2 | Avoid | Drives the on-board LED; also a strapping pin |
| 0, 5, 12, 15 | **Avoid** | Strapping pins. 5 and 15 toggle at boot; 12 high at boot breaks flash voltage |
| 14 | Avoid | Emits a signal at boot |
| 1, 3 | Avoid | UART0 (USB serial / flashing) |
| 34, 35, 36 (VP), 39 (VN) | **Cannot** | Input-only, and they have no internal pulls |

Why boot-time activity matters: a pin that glitches while the ESP32 reboots, is
reflashed or browns out will pulse whatever it is wired to. On the Pi's `RUN`
line, that glitch is an unrequested hard reset.
