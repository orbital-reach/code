#!/usr/bin/env python3
"""
Which control on the physical control panel lands on which input: run this,
work the controls one at a time, and read the log.

The panel (docs/control-panel.md section 9) is a teammate's Raspberry Pi 1
reading five chained 74HC165 shift registers and an ADS1115. **Rewiring the
panel moves controls between inputs, usually by accident,** so after any
rewiring run this again and compare with section 9's table before trusting
the station's wiring map (resources/gamepads/panel.yaml, `wiring:`).

It runs ON THE PANEL'S PI, piped in over SSH, and writes no file there:

    ssh pi@192.168.0.73 'python3 -u - 600' < scripts/panel_input_check.py | tee /tmp/panel_check.log

The argument is how many seconds to record (default 3600). It stops early
when the SSH session ends: a status line every 10 s fails on the closed pipe.
It reads only - it drives the input chips' load (GPIO 23) and clock (GPIO 25)
lines and never touches the LED chip's pins (17, 22, 27) - but it shares those
pins with the teammate's own test scripts and with panel_sender.py, so run
one at a time.

HOW THE 2026-10-23 TEST WAS RUN, which worked first time: start the recorder,
then one person works through the panel in a fixed order, about 2 s between
steps and 5 s between groups (each switch flipped and back; each 3-way knob
left, middle, right; each button held 1 s; each stick up, right, down, left;
each slider end to end). The pauses are what match each burst of log lines
to the step that caused it.

Every digital line names the input three ways, because three numberings
exist: the chip pin (`IR4.H`, physics: the 74HC165's own letters, chips
named as in the teammate's wiring diagram), the diagram's `IN` number, and
the number and name the teammate's input_test_1023.py prints. LOW means
pressed or switched on: every input has a pull-up and switches to ground.
"""
import signal
import sys
from time import monotonic, sleep

import RPi.GPIO as GPIO
import smbus

DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 3600.0

LOAD, DATA, CLOCK = 23, 24, 25

# The chain is IR1 -> IR2 -> IR3 -> IR4 -> IR5 -> Pi, so the first bit out is
# IR5's H, and each chip gives H first.
SERIAL = [f'IR{c}.{p}' for c in (5, 4, 3, 2, 1) for p in 'HGFEDCBA']

# The wiring diagram's IN number for each chip's A
FIRST_IN = {'IR4': 1, 'IR5': 9, 'IR3': 17, 'IR2': 25, 'IR1': 33}


def diagram_in(label):
    chip, pin = label.split('.')
    return FIRST_IN[chip] + 'ABCDEFGH'.index(pin)


def script_order(serial):
    """input_test_1023.py's read_inputs() reordering, applied to anything."""
    bits = list(serial)
    bits.reverse()
    ir1, ir2, ir3, ir4, ir5 = (bits[i:i + 8] for i in range(0, 40, 8))

    def reorder(reg):
        return reg[0:4] + reg[4:8][::-1]

    return reorder(ir4) + reorder(ir5) + reorder(ir3) + reorder(ir2) + reorder(ir1)


SCRIPT_INDEX = {label: i for i, label in enumerate(script_order(SERIAL))}

# input_test_1023.py's names, its "October 23 configuration"
NAMES = [
    'Red switch 5', 'Red switch 4', 'Red switch 3', 'Red switch 2', 'Red switch 1',
    'Joystick 1 L', 'Joystick 1 R', 'Joystick 1 D', 'Joystick 1 U',
    'Joystick 2 L', 'Joystick 2 R', 'Joystick 2 D', 'Joystick 2 U',
    'Joystick 3 L', 'Joystick 3 R', 'Joystick 3 D', 'Joystick 3 U',
    'Aux 1', 'Aux 2', 'Aux 3', 'Aux 4',
    'Selector 1', 'Selector 2', 'Selector 3', 'Selector 4',
    'LED button 1', 'LED button 2', 'LED button 3', 'Big red button',
    'Encoder CLK', 'Encoder DT', 'Encoder SW',
] + [f'Unused {i}' for i in range(32, 40)]


def describe(label):
    i = SCRIPT_INDEX[label]
    return f'{label} IN{diagram_in(label)} script#{i} "{NAMES[i]}"'


def read_serial():
    """All 40 inputs, first out first. No sleeps: on the Pi 1 a Python call
    takes microseconds, far longer than the chips need, and the teammate's
    sleeps plus gpiozero held it to ~20 scans/s against ~1260 without
    (measured 2026-10-23, identical bits both ways)."""
    GPIO.output(LOAD, 0)
    GPIO.output(LOAD, 1)
    bits = []
    for _ in range(40):
        bits.append(GPIO.input(DATA))
        GPIO.output(CLOCK, 1)
        GPIO.output(CLOCK, 0)
    return bits


ADC_ADDR = 0x48


def read_volts(bus, channel):
    # Single-shot, +/-4.096 V like input_test_1023.py, but 860 samples/s
    # instead of 128, so a slider read holds up the buttons ~2 ms, not ~10
    config = 0x8000 | ((4 + channel) << 12) | 0x0200 | 0x0100 | 0x00E0 | 0x0003
    bus.write_i2c_block_data(ADC_ADDR, 0x01, [(config >> 8) & 0xFF, config & 0xFF])
    sleep(0.002)
    hi, lo = bus.read_i2c_block_data(ADC_ADDR, 0x00, 2)
    raw = (hi << 8) | lo
    if raw >= 32768:
        raw -= 65536
    return raw * 4.096 / 32768


def stop(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LOAD, GPIO.OUT, initial=GPIO.HIGH)
    GPIO.setup(CLOCK, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(DATA, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    t0 = monotonic()

    def say(text):
        print(f'{monotonic() - t0:8.3f} {text}', flush=True)

    bus = None
    try:
        try:
            bus = smbus.SMBus(3)    # the ADC's i2c-gpio bus (control-panel.md s12)
        except OSError as e:
            say(f'ADC bus unavailable: {e}')

        last = read_serial()
        say('START idle state; LOW = pressed or switched on')
        for label, v in zip(SERIAL, last):
            say(f'  {"LOW " if v == 0 else "high"} {describe(label)}')

        printed = [None] * 3
        low = [None] * 3
        high = [None] * 3
        pot_at = 0.0
        pot_next = 0
        pot_error_at = -10.0
        scans = 0
        worst = 0.0
        prev = hb_at = monotonic()

        while monotonic() - t0 < DURATION:
            bits = read_serial()
            now = monotonic()
            worst = max(worst, now - prev)
            prev = now
            scans += 1
            for k, (a, b) in enumerate(zip(last, bits)):
                if a != b:
                    say(f'D {"LOW " if b == 0 else "high"} {describe(SERIAL[k])}')
            last = bits

            if bus is not None and now - pot_at >= 0.05:
                pot_at = now
                ch = pot_next
                pot_next = (pot_next + 1) % 3
                try:
                    v = read_volts(bus, ch)
                except OSError as e:
                    if now - pot_error_at >= 2:
                        say(f'P{ch + 1} read error: {e}')
                        pot_error_at = now
                else:
                    low[ch] = v if low[ch] is None else min(low[ch], v)
                    high[ch] = v if high[ch] is None else max(high[ch], v)
                    if printed[ch] is None or abs(v - printed[ch]) >= 0.1:
                        say(f'P ADC A{ch} {v:.3f} V')
                        printed[ch] = v

            if now - hb_at >= 10:
                pots = ' '.join(
                    f'A{c} {low[c]:.2f}-{high[c]:.2f}V' if low[c] is not None else f'A{c} -'
                    for c in range(3))
                say(f'HB {scans / (now - hb_at):.0f} scans/s, longest gap '
                    f'{worst * 1000:.1f} ms, {pots}')
                scans = 0
                worst = 0.0
                hb_at = now
                low = [None] * 3
                high = [None] * 3
        say('END time limit')
    finally:
        GPIO.cleanup((LOAD, DATA, CLOCK))
        if bus is not None:
            bus.close()


if __name__ == '__main__':
    main()
