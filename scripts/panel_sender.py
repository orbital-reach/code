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

It runs ON THE PANEL'S PI (a Raspberry Pi 1, Python 3.9: nothing newer in
here), piped in over SSH, and writes no file there:

    ssh pi@192.168.0.73 'python3 -u - --port 9200' < scripts/panel_sender.py

It prints a status line every 10 s, which is also how it notices the SSH
session has gone: the print fails and it exits. One client at a time, and a
new one replaces the old, so a panel_driver that restarts never finds its own
dead connection still holding the panel. It shares GPIO 23-25 with
panel_input_check.py and the teammate's scripts: run one at a time.

Each input is debounced here, 20 ms, because the station reads only the 50
lines a second and a bounce caught in one would be a second press. That
would wreck the knob's quadrature, which is one reason the knob is not read
yet (control-panel.md s9).
"""
import argparse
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


def format_line(seq, bits, adc_mv):
    """The one line format; the station's panel/wiring.py parse_line reads it."""
    adc = ','.join('-' if v is None else str(v) for v in adc_mv)
    return f'RAW seq={seq} bits={"".join(str(b) for b in bits)} adc={adc}\n'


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
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(LOAD, GPIO.OUT, initial=GPIO.HIGH)
    GPIO.setup(CLOCK, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(DATA, GPIO.IN, pull_up_down=GPIO.PUD_OFF)

    bus = None
    listener = None
    client = None
    try:
        try:
            bus = smbus.SMBus(1)
        except OSError as error:
            print(f'no ADC ({error}): sliders will read -', flush=True)

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('', args.port))
        listener.listen(1)
        listener.setblocking(False)
        print(f'panel_sender: {INPUTS} inputs, {args.rate:g} lines/s, port {args.port}',
              flush=True)

        inputs = Debounced(read_inputs())
        adc = [None] * ADC_CHANNELS
        period = 1.0 / args.rate
        now = monotonic()
        next_send = next_adc = now
        next_status = now + STATUS_EVERY_S
        seq = scans = sent = 0
        adc_channel = 0

        while True:
            inputs.update(read_inputs(), monotonic())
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
                    print(f'client {address[0]} connected', flush=True)
                if client is not None:
                    line = format_line(seq, inputs.state, adc).encode('ascii')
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
                print(f'STATUS {scans / STATUS_EVERY_S:.0f} scans/s, {sent} lines sent, '
                      f'client {"yes" if client is not None else "none"}', flush=True)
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
