#!/usr/bin/env python3
"""
The control panel's half of D-047: read every input on the panel's Pi and
serve the readings, raw, over TCP to the station's panel_driver.

It knows nothing about what any control does, or even which control is on
which input. That is the station's resources/gamepads/panel.yaml (`wiring:`),
because the panel gets rewired and the map has to change with it
(docs/control-panel.md s9). Fifty times a second it sends:

    RAW seq=1234 bits=1111111101110000101011111001111100000000 adc=1956,1558,1620

`bits` is the 40 inputs in the order they leave the chain, IR5's H first;
1 is the pull-up's high, 0 pressed or switched on. `adc` is A0, A1, A2 in
millivolts, `-` for a read that failed. `seq` counts lines, wrapping at
65536, so the station can see lines lost.

**The knob (encoder) has to be counted here,** at the scan rate: its two
signals change faster than 50 lines a second can show, and a debounce would
wreck them. Which two bits it is on is still the station's to say: the
driver sends `ENCODER a=25 b=26` (bit positions in the line) when it
connects, and from then on every line ends `enc=<count> encmiss=<n>`: the
running count of quadrature steps since that line, and how many times both
signals changed between two scans, which is a step lost and not guessed.

It runs ON THE PANEL'S PI (a Raspberry Pi 1, Python 3.9: nothing newer in
here), piped in over SSH, and writes no file there:

    ssh pi@192.168.0.73 'python3 -u - --port 9200' < scripts/panel_sender.py

It stops soon after its SSH session ends: on 2026-10-24 it was gone at the
first check, 1.6 s after the session was stopped, most likely by the hang-up
(SIGHUP) it treats as a stop. A status line every 10 s, which fails on the
closed pipe, is the slower backstop. One client at a time, and a
new one replaces the old, so a panel_driver that restarts never finds its own
dead connection still holding the panel. It shares GPIO 23-25 with
panel_input_check.py and the teammate's scripts: run one at a time.

Each input is debounced here, 20 ms, because the station reads only the 50
lines a second and a bounce caught in one would be a second press. The
knob's count is taken from the raw bits, before the debounce.

**Startup switch 1, the lights, and the station computer's power (D-072).**
Each is off unless asked for, so the station's own start over SSH (D-048,
`--port` alone) runs it as before:

- `--wake-pin 3`: switch 1 is on GPIO 3, the pin that wakes a halted Pi,
  pulled up by the Pi itself, so on is LOW. Every line then carries
  `wake=0` (on) or `wake=1`. The ADC has moved off GPIO 3, to GPIO 20 and
  21 as I2C bus 3 (the teammate's `i2c-gpio` overlay, docs/control-panel.md
  s12), and `--i2c-bus` defaults to 3 since 2026-12-01: on bus 1 the
  sliders read 0 with no error (s12).
- `--outputs 24`: the lights, on 74HC595s chained from GPIO 17 (data), 27
  (clock) and 22 (latch), with their enable on GPIO 18; 8 outputs a chip.
  The station sends `LIGHTS out=1s0b...`, one character per output, OR1's
  QA first (`0` off, `1` on, `s` slow, `b` blink, `f` fast), and this
  blinks them, so a busy station never makes one stutter. With no LIGHTS
  line for STATION_QUIET_S, it shows its own: `--boot-light`'s output
  blinking, the rest dark. Dark from power-on until then: the enable's
  pull-up.
- `--displays 3`: the three 4-digit 7-segment displays, on MAX7219s
  chained from GPIO 10 (data), 11 (clock) and 8 (load), through a
  74HCT125 (docs/control-panel.md s10, s24). The station draws the digits
  and sends `DISPLAYS seg=<hex>`, one byte a digit in the chips' own
  segment order, MAX 1's leftmost digit first. With no DISPLAYS line for
  STATION_QUIET_S, dashes; dark on the way out. Only the digit rows that
  change are sent, and one register every DISP_REFRESH_STEP_S besides,
  every setting and digit in turn: a chip a spike has upset comes right
  within a second, and no write holds up the knob's scan for long. The
  STATUS line says the longest write.
- `--wake-mac 54:bf:...`: with switch 1 on and no station connected, a
  Wake-on-LAN packet every WOL_EVERY_S, for WOL_FOR_S.
- `--halt`: with switch 1 off, halt this Pi once the station computer has
  gone: its connection closed and two pings unanswered, or HALT_WAIT_S
  after the switch went off whatever it does. Found off with no station
  ever connected (the master switch on, switch 1 off), after
  HALT_GRACE_S. The station computer shuts itself down: it reads switch 1
  in these lines. Never while `--stay-file` exists, for working on the Pi.
  Never while a computer it woke may still connect (`Asked`, below).

**Switch 1 flipped at any moment** (docs/control-panel.md s15). The
station computer acts only on a turn to off it saw, so one started by its
own button with switch 1 off is left alone. A child who turns switch 1 on
and off again while it boots makes a turn to off it never saw: each line
then says `asked=1` after `wake=`, and the computer powers itself off.
`asked` is 1 from switch 1 being on with no computer connected, until a
connected computer sees it on, or one has been connected ASKED_SEEN_S and
goes, or ASKED_FOR_S pass with nobody connecting. Meanwhile, with switch 1
off and nobody connected, the Pi waits rather than halting.
"""
import argparse
import os
import re
import signal
import socket
import subprocess
import sys
from time import monotonic, sleep

import RPi.GPIO as GPIO
import smbus

LOAD, DATA, CLOCK = 23, 24, 25
INPUTS = 40
ADC_ADDR = 0x48
ADC_CHANNELS = 3

DEBOUNCE_S = 0.02      # a changed input counts once it has held this long
ADC_EVERY_S = 0.03     # one slider read this often, in turn; each holds the loop ~3 ms
STATUS_EVERY_S = 10.0

# The lights (D-072, docs/control-panel.md s10): 74HC595s, OR1 on the data pin.
OUT_DATA, OUT_CLOCK, OUT_LATCH, OUT_ENABLE = 17, 27, 22, 18
LIGHTS_RE = re.compile(r'^LIGHTS out=([01sbf]+)$')
# One on and one off, in seconds: the station's panel/startup.py
# BLINK_PERIOD_S, which the station's tests hold this to. Never faster than
# 0.4 s: flashing at three a second and more can trigger seizures.
BLINK_PERIOD_S = {'s': 2.0, 'b': 1.0, 'f': 0.4}
STATION_QUIET_S = 2.0  # no LIGHTS line for this long: show our own

# The displays (docs/control-panel.md s10, s24): MAX7219s chained from
# GPIO 10, through a 74HCT125 at 5 V, four digits each.
DISP_DATA, DISP_CLOCK, DISP_LOAD = 10, 11, 8
DISP_DIGITS = 4
DISPLAYS_RE = re.compile(r'^DISPLAYS seg=([0-9a-f]+)$')
DISP_DASH = 0x01              # segment G alone: no station
DISP_REFRESH_STEP_S = 0.1     # one register sent again this often, in turn
# MAX7219 registers (datasheet, Table 2).
MAX_DIGIT_0, MAX_DECODE, MAX_INTENSITY = 0x01, 0x09, 0x0A
MAX_SCAN_LIMIT, MAX_SHUTDOWN, MAX_TEST = 0x0B, 0x0C, 0x0F
WAKE_SETTLE_S = 0.5    # switch 1 counts once it has held this long
WOL_EVERY_S = 10.0
WOL_FOR_S = 600.0
PING_EVERY_S = 5.0
PINGS_GONE = 2         # this many unanswered in a row: the computer has gone
HALT_GRACE_S = 20.0    # switch 1 found off and nobody ever connected
HALT_WAIT_S = 900.0    # the longest wait for the station computer to go
HALT_COMMAND = ['sudo', '-n', '/sbin/shutdown', '-h', 'now']
# A computer this woke has this long to connect (docs/control-panel.md s15).
# The OptiPlex took 2 min 9 s from its first journal line to its keeper's
# connection on 2026-12-01, two minutes of it a wait since removed (28f271f).
ASKED_FOR_S = 300.0
ASKED_SEEN_S = 2.0     # a client connected this long has read switch 1


def read_inputs():
    """All 40 inputs, first out first. No sleeps: on a Pi 1 each call takes
    microseconds, far longer than the chips need (1261 scans/s, measured
    2026-10-23, against ~20 with the teammate's sleeps)."""
    GPIO.output(LOAD, 0)
    GPIO.output(LOAD, 1)
    bits = []
    for _ in range(INPUTS):
        bits.append(GPIO.input(DATA))
        GPIO.output(CLOCK, 1)
        GPIO.output(CLOCK, 0)
    return bits


def read_millivolts(bus, channel):
    # Single-shot, +/-4.096 V, 860 samples/s
    config = 0x8000 | ((4 + channel) << 12) | 0x0200 | 0x0100 | 0x00E0 | 0x0003
    bus.write_i2c_block_data(ADC_ADDR, 0x01, [(config >> 8) & 0xFF, config & 0xFF])
    sleep(0.002)
    hi, lo = bus.read_i2c_block_data(ADC_ADDR, 0x00, 2)
    raw = (hi << 8) | lo
    if raw >= 32768:
        raw -= 65536
    return int(round(raw * 4096 / 32768))


def format_line(seq, bits, adc_mv, encoder=None, wake=None, asked=None):
    """The one line format; the station's panel/wiring.py parse_line reads it.
    `wake` is the wake pin's level, where it is read (D-072), and `asked`
    whether switch 1 was on unseen (`Asked`)."""
    adc = ','.join('-' if v is None else str(v) for v in adc_mv)
    line = f'RAW seq={seq} bits={"".join(str(b) for b in bits)} adc={adc}'
    if wake is not None:
        line += f' wake={wake}'
    if asked is not None:
        line += f' asked={int(bool(asked))}'
    if encoder is not None:
        line += f' enc={encoder.count} encmiss={encoder.missed}'
    return line + '\n'


ENCODER_RE = re.compile(r'^ENCODER a=(\d+) b=(\d+)$')

# Quadrature, as (A, B) before and after. Gray code: one signal changes per
# step. Both at once means a step went by between two scans.
STEP = {(0b00, 0b01): 1, (0b01, 0b11): 1, (0b11, 0b10): 1, (0b10, 0b00): 1,
        (0b00, 0b10): -1, (0b10, 0b11): -1, (0b11, 0b01): -1, (0b01, 0b00): -1}


class Encoder:
    """A knob on two of the bits: a running count of steps, and steps missed."""

    def __init__(self, a, b, raw):
        self.a, self.b = a, b
        self.count = 0
        self.missed = 0
        self._ab = (raw[a] << 1) | raw[b]

    def update(self, raw):
        ab = (raw[self.a] << 1) | raw[self.b]
        if ab != self._ab:
            step = STEP.get((self._ab, ab))
            if step is None:
                self.missed += 1
            else:
                self.count += step
            self._ab = ab


def encoder_from(command, raw):
    """An Encoder for an `ENCODER a= b=` line, or None for anything else."""
    match = ENCODER_RE.match(command.strip())
    if match is None:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    if not (0 <= a < INPUTS and 0 <= b < INPUTS and a != b):
        return None
    return Encoder(a, b, raw)


class Debounced:
    """Each input's level, changed only once a new level has held DEBOUNCE_S."""

    def __init__(self, first):
        self.state = list(first)
        self._since = {}

    def update(self, raw, now):
        for i, level in enumerate(raw):
            if level == self.state[i]:
                self._since.pop(i, None)
            elif now - self._since.setdefault(i, now) >= DEBOUNCE_S:
                self.state[i] = level
                del self._since[i]


def lights_from(command, outputs):
    """The pattern of a `LIGHTS out=` line, or None: not one, or the wrong
    number of outputs for this panel."""
    match = LIGHTS_RE.match(command.strip())
    if match is None or len(match.group(1)) != outputs:
        return None
    return match.group(1)


def levels(pattern, t):
    """Each output on (1) or off (0) at `t` seconds, every blink on one clock."""
    out = []
    for c in pattern:
        period = BLINK_PERIOD_S.get(c)
        if period is not None:
            out.append(1 if (t % period) < period / 2 else 0)
        else:
            out.append(1 if c == '1' else 0)
    return out


def own_pattern(outputs, boot_light):
    """What this shows with no station: the boot light blinking, the rest dark."""
    chars = ['0'] * outputs
    if boot_light is not None and 0 <= boot_light < outputs:
        chars[boot_light] = 'b'
    return ''.join(chars)


def shift_order(bits):
    """The order to clock `bits` (OR1's QA first) into the chain: the first
    bit in ends at the far end, the last chip's QH."""
    return list(reversed(bits))


def write_outputs(bits):
    for bit in shift_order(bits):
        GPIO.output(OUT_DATA, bit)
        GPIO.output(OUT_CLOCK, 1)
        GPIO.output(OUT_CLOCK, 0)
    GPIO.output(OUT_LATCH, 1)
    GPIO.output(OUT_LATCH, 0)


def displays_from(command, chips):
    """The segments of a `DISPLAYS seg=` line, a list of DISP_DIGITS bytes
    a chip, MAX 1 first; or None: not one, or not this panel's chips."""
    match = DISPLAYS_RE.match(command.strip())
    if match is None or len(match.group(1)) != 2 * DISP_DIGITS * chips:
        return None
    raw = bytes.fromhex(match.group(1))
    return [list(raw[k * DISP_DIGITS:(k + 1) * DISP_DIGITS]) for k in range(chips)]


def own_displays(chips):
    """Dashes on every digit: the panel is up and no station is talking."""
    return [[DISP_DASH] * DISP_DIGITS for _ in range(chips)]


def write_chain(words):
    """One 16-bit word to each MAX7219, words[0] to MAX 1. The chain is one
    long shift register, so the last chip's word goes first, each most
    significant bit first, and LOAD's rising edge latches them all."""
    GPIO.output(DISP_LOAD, 0)
    for word in reversed(words):
        for bit in range(15, -1, -1):
            GPIO.output(DISP_DATA, (word >> bit) & 1)
            GPIO.output(DISP_CLOCK, 1)
            GPIO.output(DISP_CLOCK, 0)
    GPIO.output(DISP_LOAD, 1)


def display_rows(segments, intensity):
    """Every register, each as one write down the chain: the settings
    first, then the digits. A chip may wake with any settings (s12: one
    showed gibberish before anything had been sent), so all of them."""
    chips = len(segments)
    rows = [[(register << 8) | value] * chips
            for register, value in ((MAX_TEST, 0), (MAX_DECODE, 0),
                                    (MAX_SCAN_LIMIT, DISP_DIGITS - 1),
                                    (MAX_INTENSITY, intensity), (MAX_SHUTDOWN, 1))]
    rows += [[((MAX_DIGIT_0 + digit) << 8) | chip[digit] for chip in segments]
             for digit in range(DISP_DIGITS)]
    return rows


def write_displays(segments, intensity):
    for row in display_rows(segments, intensity):
        write_chain(row)


def write_changed_digits(segments, shown):
    """Only the digit rows that differ from `shown`."""
    for digit in range(DISP_DIGITS):
        row = [chip[digit] for chip in segments]
        if row != [chip[digit] for chip in shown]:
            write_chain([((MAX_DIGIT_0 + digit) << 8) | b for b in row])


def displays_dark(chips):
    """Blank and asleep, as a chip is at power-on."""
    write_chain([MAX_TEST << 8] * chips)
    for digit in range(DISP_DIGITS):
        write_chain([(MAX_DIGIT_0 + digit) << 8] * chips)
    write_chain([MAX_SHUTDOWN << 8] * chips)


class Displays:
    """What the displays show, and what to write to them on each scan.

    The station's digits while its DISPLAYS lines keep coming, dashes once
    it has been quiet STATION_QUIET_S. Everything on the first write; after
    that only the digit rows that change, and otherwise one register every
    DISP_REFRESH_STEP_S, in turn.
    """

    def __init__(self, chips, intensity):
        self.chips, self.intensity = chips, intensity
        self.station, self.station_at = None, None
        self.shown = None
        self.next_refresh, self.row = 0.0, 0

    def heard(self, segments, now):
        self.station, self.station_at = segments, now

    def step(self, now):
        """Write what is due now; True if anything was written."""
        fresh = self.station_at is not None and now - self.station_at < STATION_QUIET_S
        segments = self.station if fresh else own_displays(self.chips)
        wrote = True
        if self.shown is None:
            write_displays(segments, self.intensity)
        elif segments != self.shown:
            write_changed_digits(segments, self.shown)
        elif now >= self.next_refresh:
            rows = display_rows(segments, self.intensity)
            write_chain(rows[self.row % len(rows)])
            self.row += 1
            self.next_refresh = now + DISP_REFRESH_STEP_S
        else:
            wrote = False
        self.shown = segments
        return wrote


def magic_packet(mac):
    """Wake-on-LAN: six 0xFF, then the MAC sixteen times."""
    raw = bytes.fromhex(mac.replace(':', '').replace('-', ''))
    if len(raw) != 6:
        raise ValueError(f'not a MAC address: {mac!r}')
    return b'\xff' * 6 + raw * 16


def broadcast_addresses(ip_output=None):
    """Where a Wake-on-LAN packet goes: each IPv4 broadcast address this
    machine's interfaces have, then the limited broadcast. On the panel's
    direct cable the Pi has no default route, and 255.255.255.255 alone was
    `[Errno 101] Network is unreachable` (2026-12-01); the cable's own
    192.168.0.255 goes."""
    if ip_output is None:
        try:
            ip_output = subprocess.run(['ip', '-4', '-o', 'addr'], capture_output=True,
                                       text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            ip_output = ''
    found = re.findall(r'\bbrd (\d+\.\d+\.\d+\.\d+)', ip_output)
    return list(dict.fromkeys([*found, '255.255.255.255']))


def send_wake(mac, addresses=None):
    """The packet to every address that takes it: where it went. Raises
    only if none did."""
    packet = magic_packet(mac)
    went, error = [], None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for address in broadcast_addresses() if addresses is None else addresses:
            try:
                udp.sendto(packet, (address, 9))
                went.append(address)
            except OSError as failed:
                error = failed
    if not went:
        raise error or OSError('no broadcast address to send to')
    return went


def answers_ping(host):
    return subprocess.run(['ping', '-c', '1', '-W', '1', host],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


class Settled:
    """A level that counts once it has held `hold_s`."""

    def __init__(self, level, hold_s):
        self.level = level
        self._hold = hold_s
        self._since = None

    def update(self, level, now):
        if level == self.level:
            self._since = None
        elif self._since is None:
            self._since = now
        elif now - self._since >= self._hold:
            self.level, self._since = level, None
        return self.level


class Asked:
    """Whether switch 1 has been on with no computer to see it, and no
    computer has seen it on since: `asked=1` (the docstring's "Switch 1
    flipped at any moment")."""

    def __init__(self, for_s=ASKED_FOR_S, seen_s=ASKED_SEEN_S):
        self._for = for_s
        self._seen = seen_s
        self._at = None              # switch 1 last on with nobody connected
        self._client_since = None

    def update(self, now, switch_on, client):
        if client:
            if self._client_since is None:
                self._client_since = now
            if switch_on:
                self._at = None          # seen on: it will see the turn to off
        else:
            if self._client_since is not None and now - self._client_since >= self._seen:
                self._at = None          # it had the lines, and went
            self._client_since = None
            if switch_on:
                self._at = now
            elif self._at is not None and now - self._at >= self._for:
                self._at = None          # nothing came: nobody to tell
        return self._at is not None


class PowerDown:
    """When to halt this Pi, switch 1 being off (`--halt`).

    `step()` says True once it is time: the station computer gone (no
    client, and PINGS_GONE pings unanswered), or nobody connected at all
    within HALT_GRACE_S, or HALT_WAIT_S after the switch went off. Not
    while `expecting`: switch 1 asked, and nobody connected yet (`Asked`).
    """

    def __init__(self, grace_s=HALT_GRACE_S, wait_s=HALT_WAIT_S):
        self._grace = grace_s
        self._wait = wait_s
        self._off_since = None
        self.seen_client = False

    def step(self, now, switch_on, client, pings_failed, expecting=False):
        if client:
            self.seen_client = True
        if switch_on or (expecting and not client):
            self._off_since = None
            return False
        if self._off_since is None:
            self._off_since = now
        waited = now - self._off_since
        if not self.seen_client:
            return waited >= self._grace
        if client:
            return waited >= self._wait
        return pings_failed >= PINGS_GONE or waited >= self._wait


def stop(signum, frame):
    raise SystemExit(0)


def main():
    parser = argparse.ArgumentParser(description='Serve the control panel over TCP')
    parser.add_argument('--port', type=int, default=9200)
    parser.add_argument('--rate', type=float, default=50.0, help='lines a second')
    parser.add_argument('--i2c-bus', type=int, default=3, help="the ADC's I2C bus")
    parser.add_argument('--wake-pin', type=int, help='switch 1, on GPIO 3 (D-072)')
    parser.add_argument('--outputs', type=int, default=0,
                        help='light outputs: 8 per 74HC595 on GPIO 17, 27, 22, 18')
    parser.add_argument('--displays', type=int, default=0,
                        help='7-segment displays: MAX7219s chained on GPIO 10, 11, 8')
    parser.add_argument('--display-intensity', type=int, default=15,
                        choices=range(16), metavar='0-15',
                        help="the displays' brightness, the chips' 16 steps")
    parser.add_argument('--boot-light', type=int,
                        help='the output that blinks while no station is connected')
    parser.add_argument('--wake-mac', help="Wake-on-LAN to the station computer's MAC")
    parser.add_argument('--halt', action='store_true',
                        help='halt this Pi once switch 1 is off and the station has gone')
    parser.add_argument('--stay-file', default=os.path.expanduser('~/panel_stay_on'),
                        help='while this file exists, never halt')
    args = parser.parse_args()
    if args.halt and args.wake_pin is None:
        parser.error('--halt needs --wake-pin: it halts on switch 1')
    if args.wake_mac:
        magic_packet(args.wake_mac)     # a bad MAC fails here, not at the switch

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)

    # The port first, the pins only once it is ours. A second sender, started
    # while one runs (panel_driver starts one when the port does not answer,
    # D-048), must leave without touching the pins: its GPIO.cleanup() on the
    # way out would turn the running one's load and clock back into inputs.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(('', args.port))
    except OSError as error:
        listener.close()
        print(f'panel_sender: port {args.port} is taken ({error}); '
              'another sender is probably running', flush=True)
        sys.exit(1)
    listener.listen(1)
    listener.setblocking(False)

    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LOAD, GPIO.OUT, initial=GPIO.HIGH)
    GPIO.setup(CLOCK, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(DATA, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    if args.wake_pin is not None:
        # The Pi's own pull-up holds GPIO 3 high: none of ours.
        GPIO.setup(args.wake_pin, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
    if args.outputs:
        # Enable high (lights off) until a known pattern is latched.
        GPIO.setup(OUT_ENABLE, GPIO.OUT, initial=GPIO.HIGH)
        GPIO.setup(OUT_DATA, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(OUT_CLOCK, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(OUT_LATCH, GPIO.OUT, initial=GPIO.LOW)
    if args.displays:
        # LOAD high while idle: its rising edge latches.
        GPIO.setup(DISP_LOAD, GPIO.OUT, initial=GPIO.HIGH)
        GPIO.setup(DISP_DATA, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(DISP_CLOCK, GPIO.OUT, initial=GPIO.LOW)

    bus = None
    client = None
    try:
        try:
            bus = smbus.SMBus(args.i2c_bus)
        except OSError as error:
            print(f'no ADC ({error}): sliders will read -', flush=True)

        print(f'panel_sender: {INPUTS} inputs, {args.rate:g} lines/s, port {args.port}',
              flush=True)

        raw = read_inputs()
        inputs = Debounced(raw)
        encoder = None
        commands = b''
        adc = [None] * ADC_CHANNELS
        period = 1.0 / args.rate
        now = monotonic()
        next_send = next_adc = now
        next_status = now + STATUS_EVERY_S
        seq = scans = sent = 0
        adc_channel = 0

        # Switch 1, the lights, and the power (D-072).
        wake = None
        if args.wake_pin is not None:
            wake = Settled(GPIO.input(args.wake_pin), WAKE_SETTLE_S)
            print(f'switch 1 on GPIO {args.wake_pin}: '
                  f'{"on" if wake.level == 0 else "off"}', flush=True)
        switch_on = wake is None or wake.level == 0
        station_lights, lights_at = None, None
        shown = None
        displays = Displays(args.displays, args.display_intensity) if args.displays else None
        disp_writes, disp_longest = 0, 0.0
        wol_until = now + WOL_FOR_S if switch_on else 0.0
        next_wol = now
        power = PowerDown() if args.halt else None
        asked = Asked()
        asked_now = False
        host = None              # the last client's address
        pings_failed, next_ping = 0, now
        halting = False

        while True:
            raw = read_inputs()
            inputs.update(raw, monotonic())
            if encoder is not None:
                encoder.update(raw)
            scans += 1
            now = monotonic()

            if bus is not None and now >= next_adc:
                next_adc = now + ADC_EVERY_S
                try:
                    adc[adc_channel] = read_millivolts(bus, adc_channel)
                except OSError:
                    adc[adc_channel] = None
                adc_channel = (adc_channel + 1) % ADC_CHANNELS

            if wake is not None:
                was_on = switch_on
                switch_on = wake.update(GPIO.input(args.wake_pin), now) == 0
                if switch_on != was_on:
                    print(f'switch 1 {"on" if switch_on else "off"}', flush=True)
                    if switch_on:
                        wol_until, next_wol = now + WOL_FOR_S, now

            if args.wake_mac and switch_on and client is None and now < wol_until \
                    and now >= next_wol:
                next_wol = now + WOL_EVERY_S
                try:
                    went = send_wake(args.wake_mac)
                    print(f'wake-on-LAN sent to {args.wake_mac} by {", ".join(went)}',
                          flush=True)
                except OSError as error:
                    print(f'wake-on-LAN not sent: {error}', flush=True)

            if args.outputs:
                fresh = lights_at is not None and now - lights_at < STATION_QUIET_S
                pattern = station_lights if fresh else own_pattern(args.outputs,
                                                                   args.boot_light)
                bits = levels(pattern, now)
                if bits != shown:
                    write_outputs(bits)
                    if shown is None:
                        GPIO.output(OUT_ENABLE, GPIO.LOW)
                    shown = bits

            if displays is not None:
                began = monotonic()
                if displays.step(now):
                    disp_writes += 1
                    disp_longest = max(disp_longest, monotonic() - began)

            if wake is not None:
                was_asked = asked_now
                asked_now = asked.update(now, switch_on, client is not None)
                if asked_now != was_asked:
                    print(f'asked {int(asked_now)}', flush=True)

            if power is not None and not halting:
                if not switch_on and client is None and host is not None \
                        and now >= next_ping:
                    next_ping = now + PING_EVERY_S
                    pings_failed = 0 if answers_ping(host) else pings_failed + 1
                elif switch_on or client is not None:
                    pings_failed = 0
                if power.step(now, switch_on, client is not None, pings_failed,
                              expecting=asked_now):
                    if os.path.exists(args.stay_file):
                        print(f'would halt, but {args.stay_file} exists', flush=True)
                        power = None
                    else:
                        print('switch 1 is off and the station has gone: halting', flush=True)
                        halting = True
                        subprocess.run(HALT_COMMAND)

            if now >= next_send:
                next_send = max(next_send + period, now)
                try:
                    joined, address = listener.accept()
                except BlockingIOError:
                    pass
                else:
                    if client is not None:
                        client.close()
                    client = joined
                    host = address[0]
                    client.setblocking(False)
                    client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    # Each client says for itself where the knob is.
                    encoder = None
                    commands = b''
                    print(f'client {address[0]} connected', flush=True)
                if client is not None:
                    # What the station says: for now only where the knob is.
                    try:
                        commands += client.recv(1024)
                    except BlockingIOError:
                        pass
                    except OSError:
                        pass                 # the send below finds it gone
                    *lines, commands = commands.split(b'\n')
                    commands = commands[-1024:]
                    for command in lines:
                        text = command.decode('ascii', 'replace')
                        found = encoder_from(text, raw)
                        if found is not None:
                            encoder = found
                            print(f'knob on bits {found.a} and {found.b}', flush=True)
                        lit = lights_from(text, args.outputs) if args.outputs else None
                        if lit is not None:
                            station_lights, lights_at = lit, now
                        drawn = displays_from(text, args.displays) if args.displays else None
                        if drawn is not None:
                            displays.heard(drawn, now)
                    level = None if wake is None else wake.level
                    said = None if wake is None else asked_now
                    line = format_line(seq, inputs.state, adc, encoder, level,
                                       said).encode('ascii')
                    try:
                        whole = client.send(line) == len(line)
                    except OSError:
                        whole = False
                    if whole:
                        seq = (seq + 1) % 65536
                        sent += 1
                    else:
                        # Gone, or not reading: either way, not ours any more.
                        client.close()
                        client = None
                        print('client gone', flush=True)

            if now >= next_status:
                knob = ('' if encoder is None else
                        f', knob {encoder.count} steps, {encoder.missed} missed')
                shows = ('' if not args.displays else
                         f', displays {disp_writes} writes, longest {1000 * disp_longest:.1f} ms')
                print(f'STATUS {scans / STATUS_EVERY_S:.0f} scans/s, {sent} lines sent, '
                      f'client {"yes" if client is not None else "none"}{knob}{shows}',
                      flush=True)
                next_status = now + STATUS_EVERY_S
                scans = sent = 0
                disp_writes, disp_longest = 0, 0.0

            # Leaves the Pi 1's one core time for SSH and its desktop. The
            # scan rate that leaves is in the status line.
            sleep(0.001)
    finally:
        if client is not None:
            client.close()
        if listener is not None:
            listener.close()
        pins = [LOAD, DATA, CLOCK]
        if args.outputs:
            # Dark on the way out, and the enable let go to its pull-up.
            write_outputs([0] * args.outputs)
            GPIO.output(OUT_ENABLE, GPIO.HIGH)
            pins += [OUT_DATA, OUT_CLOCK, OUT_LATCH, OUT_ENABLE]
        if args.displays:
            displays_dark(args.displays)
            pins += [DISP_DATA, DISP_CLOCK, DISP_LOAD]
        if args.wake_pin is not None:
            pins.append(args.wake_pin)
        GPIO.cleanup(tuple(pins))
        if bus is not None:
            bus.close()


if __name__ == '__main__':
    main()
