#!/usr/bin/env python3
"""
Pass magnet commands to the electromagnet's ESP32, writing nothing (D-037).

magnet_driver runs this. On the real arm the ESP32 is plugged into the
Jetson's USB, so the driver sends this file's text over ssh as an argument
and talks to it through ssh's stdin and stdout:

    ssh er@$MYCOBOT_HOST "/usr/bin/python3 -u -c 'import base64,sys;\
exec(base64.b64decode(sys.argv.pop(1)))' <this file, base64> --device auto"

Nothing is copied onto the robot and nothing is written there - the rule in
docs/mycobot-hardware.md section 1, the same one scripts/jetson_relay.py
obeys. With the ESP32 on the station's own USB, the driver runs this file
directly instead, and nothing else changes.

It has to run on the Jetson's /usr/bin/python3, which is 3.8, with only
pyserial (3.4 there): no ROS, nothing newer.

The conversation, one line each way:

    stdin   ON | OFF | STATE              anything else is refused
    stdout  RELAY READY <device>          the ESP32 answered; commands go now
            MAGNET ON <ms> | MAGNET OFF <ms>   the ESP32's own answer
            RELAY ERROR <what went wrong>     then it exits, except for a
                                              refused command

The magnet keeps its state when this exits. Whether a lost station should
drop what the magnet holds was the operator's decision on 2026-10-13: no.
SHUT DOWN and TURN ARM OFF switch it off, by command and then by power.
"""
import argparse
import glob
import os
import sys
import threading
import time

COMMANDS = ('ON', 'OFF', 'STATE')
BAUD = 115200
# The board's USB bridge. /dev/serial/by-id names it, so the right port is
# found whatever ttyUSB number it lands on.
BY_ID_PATTERN = '/dev/serial/by-id/usb-Silicon_Labs_CP210*'
# Long enough for the ESP32 to boot if opening the port reset it, which an
# auto-reset circuit can do: about 0.3 s, read off its boot log, ESTIMATED.
ANSWER_TIMEOUT_S = 3.0

_out_lock = threading.Lock()


def say(text):
    """Write one line to stdout at once; two threads share it."""
    with _out_lock:
        sys.stdout.write(text + '\n')
        sys.stdout.flush()


def find_device(device):
    """Return the port to open: `device` itself, or the one ESP32 found."""
    if device != 'auto':
        return device
    found = sorted(glob.glob(BY_ID_PATTERN))
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise RuntimeError('more than one CP210x serial port (%s); pass '
                           '--device' % ', '.join(found))
    raise RuntimeError('no ESP32 found (%s) - is it plugged in?'
                       % BY_ID_PATTERN)


def open_port(device, serial_module):
    """
    Open the ESP32 without resetting it: leave DTR and RTS alone.

    Its dev board drives the chip's reset (EN) and boot pins from DTR and
    RTS through two crossed transistors, so that both asserted together, or
    both released, leaves the chip running, and RTS without DTR holds it in
    reset. Opening the port asserts both at once, and that is harmless.

    Clearing them is NOT. The first version of this function set both false
    before open(), meaning to avoid a reset, and pyserial then cleared DTR
    and RTS one after the other: for that instant RTS stood alone, and the
    board restarted with the magnet OFF on every open. Measured on the
    OptiPlex on 2026-10-13 against the real board, by the uptime it reports:
    lines cleared, "MAGNET BOOT" and 34 ms on every open; lines left alone,
    79975, 82483 and 84991 ms over three opens, and an ON that survived
    them. docs/electromagnet.md section 5 has the runs; the Jetson's older
    kernel has to be measured too.
    """
    port = serial_module.Serial()
    port.port = device
    port.baudrate = BAUD
    port.timeout = 0.1
    port.open()
    return port


def wait_for_answer(port, timeout=ANSWER_TIMEOUT_S):
    """Ask STATE about once a second until a MAGNET line comes back."""
    end = time.monotonic() + timeout
    next_ask = 0.0
    pending = b''
    while time.monotonic() < end:
        if time.monotonic() >= next_ask:
            port.write(b'STATE\n')
            next_ask = time.monotonic() + 1.0
        pending += port.read(64)
        while b'\n' in pending:
            raw, pending = pending.split(b'\n', 1)
            text = raw.decode('ascii', 'replace').strip()
            if text.startswith('MAGNET ') and text != 'MAGNET BOOT':
                return text
    return None


def die_with_session(poll=0.5):
    """
    Exit when the process that started this goes away.

    Stdin closing normally does it, but jetson_relay.py's die_with_session
    tells why that is not trusted alone: a relay once outlived its ssh for
    12 minutes on this arm.
    """
    parent = os.getppid()

    def watch():
        while True:
            time.sleep(poll)
            if os.getppid() != parent:
                os._exit(0)

    threading.Thread(target=watch, daemon=True, name='session-watch').start()


def pass_commands(port):
    """Copy commands from stdin to the ESP32 until stdin closes, then exit."""
    for raw in sys.stdin:
        command = raw.strip()
        if command in COMMANDS:
            port.write((command + '\n').encode('ascii'))
        elif command:
            say('RELAY ERROR refused %r: only %s' % (command[:20],
                                                     ' '.join(COMMANDS)))
    os._exit(0)


def pass_answers(port, device):
    """Copy the ESP32's MAGNET lines to stdout until the port fails."""
    pending = b''
    while True:
        try:
            pending += port.read(64)
        except Exception as exc:                   # noqa: BLE001 - unplugged
            say('RELAY ERROR lost %s: %s' % (device, exc))
            return 5
        while b'\n' in pending:
            raw, pending = pending.split(b'\n', 1)
            text = raw.decode('ascii', 'replace').strip()
            if text == 'MAGNET BOOT':
                say('RELAY ERROR the ESP32 restarted: the magnet is OFF')
            elif text.startswith('MAGNET '):
                say(text)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    p.add_argument('--device', default='auto',
                   help="the ESP32's serial port, or auto (default)")
    p.add_argument('--stay', action='store_true',
                   help='do not exit when the starting process goes away')
    p.add_argument('--answer-timeout', type=float, default=ANSWER_TIMEOUT_S,
                   help='seconds to wait for the ESP32 to answer STATE')
    args = p.parse_args(argv)

    try:
        import serial
    except ImportError:
        say('RELAY ERROR pyserial is not installed for %s' % sys.executable)
        return 2
    if not args.stay:
        die_with_session()

    try:
        device = find_device(args.device)
        port = open_port(device, serial)
    except Exception as exc:                       # noqa: BLE001 - say why
        hint = (' - is this user in the dialout group? docs/electromagnet.md'
                if 'ermission' in str(exc) else '')
        say('RELAY ERROR cannot open the ESP32: %s%s' % (exc, hint))
        return 3

    answer = wait_for_answer(port, args.answer_timeout)
    if answer is None:
        say('RELAY ERROR %s did not answer STATE - is the magnet firmware '
            '(firmware/magnet) on it?' % device)
        return 4
    say('RELAY READY %s' % device)
    say(answer)

    threading.Thread(target=pass_commands, args=(port,), daemon=True,
                     name='commands').start()
    return pass_answers(port, device)


if __name__ == '__main__':
    sys.exit(main())
