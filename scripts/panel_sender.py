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
"""
import argparse
import re
import signal
import socket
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


def format_line(seq, bits, adc_mv, encoder=None):
    """The one line format; the station's panel/wiring.py parse_line reads it."""
    adc = ','.join('-' if v is None else str(v) for v in adc_mv)
    line = f'RAW seq={seq} bits={"".join(str(b) for b in bits)} adc={adc}'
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


def stop(signum, frame):
    raise SystemExit(0)


def main():
    parser = argparse.ArgumentParser(description='Serve the control panel over TCP')
    parser.add_argument('--port', type=int, default=9200)
    parser.add_argument('--rate', type=float, default=50.0, help='lines a second')
    args = parser.parse_args()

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

    bus = None
    client = None
    try:
        try:
            bus = smbus.SMBus(1)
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
                        found = encoder_from(command.decode('ascii', 'replace'), raw)
                        if found is not None:
                            encoder = found
                            print(f'knob on bits {found.a} and {found.b}', flush=True)
                    line = format_line(seq, inputs.state, adc, encoder).encode('ascii')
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
                print(f'STATUS {scans / STATUS_EVERY_S:.0f} scans/s, {sent} lines sent, '
                      f'client {"yes" if client is not None else "none"}{knob}', flush=True)
                next_status = now + STATUS_EVERY_S
                scans = sent = 0

            # Leaves the Pi 1's one core time for SSH and its desktop. The
            # scan rate that leaves is in the status line.
            sleep(0.001)
    finally:
        if client is not None:
            client.close()
        if listener is not None:
            listener.close()
        GPIO.cleanup((LOAD, DATA, CLOCK))
        if bus is not None:
            bus.close()


if __name__ == '__main__':
    main()
