#!/usr/bin/env python3
"""
Pass the flashlight's and the magnet's commands to their ESP32 (D-056, D-058).

It writes nothing. The board dims the flashlight and, since D-058, switches
the electromagnet too; one serial port, so one relay carries both.

flashlight_driver runs this, as magnet_driver runs magnet_relay, and the
two are the same shape on purpose. With the ESP32 on the arm's Jetson the
driver sends this file's text over ssh as an argument and talks to it
through ssh's stdin and stdout:

    ssh er@$MYCOBOT_HOST "/usr/bin/python3 -u -c 'import base64,sys;\
exec(base64.b64decode(sys.argv.pop(1)))' <this file, base64> --device auto"

Nothing is copied onto the robot and nothing is written there - the rule in
docs/mycobot-hardware.md section 1. With the ESP32 on the station's own
USB, the driver runs this file directly instead, and nothing else changes.

It has to run on the Jetson's /usr/bin/python3, which is 3.8, with only
pyserial (3.4 there): no ROS, nothing newer. And it imports nothing from
this package, because over ssh it is the whole program.

The conversation, one line each way:

    stdin   LIGHT <0-255> | MAGNET ON | MAGNET OFF | STATE | DOOR
            | MAGNET REVERSE <1-5000>
            | VIB <1-60000> | VIBREC <1-2000> | IMU <1-60000>
            | IMUCAL | IMUCAL SAVE | IMUCAL CLEAR
                                           anything else is refused
    stdout  RELAY READY <device>           the ESP32 answered; commands go now
            LIGHT <n> <ms>                 the ESP32's own answers; STATE
            MAGNET ON|OFF|REVERSE <ms>     gets all three lines. A reverse
            DOOR OPEN|CLOSED <ms>          ends by itself, said as MAGNET
                                           OFF; the door (D-061) is said
                                           at each change, and to DOOR
            VIB <lo> <hi> <mean> <n> <ms>  the vibration sensor (D-065), a
            VIB END <ms>                   10 ms window's readings in mV,
                                           a hundred a second while a VIB
                                           runs
            VIBREC <n> <us> <late> <ms>    a recording (2026-11-10): n
            VR <i> <hex>                   readings at 10 kHz over <us>,
            VIBREC END <ms>                then 32 a line from the i-th,
                                           three hex digits each, in mV
            IMU <a x3> <g x3> <ms>         the motion sensor (D-067), a
            IMUQ <q x4> <cal x3> <late> <us> <ms>
            IMU END|NONE <ms>              sample every 10 ms while an IMU
                                           runs, its orientation after
                                           every tenth; NONE: no chip
            IMUCAL SAVED <hex> <cal x3> <ms>
            IMUCAL STORED <hex> <ms>       the chip's calibration profile,
            IMUCAL EMPTY|LOADED|CLEARED|FAILED <ms>
                                           as the board keeps it (D-067)
            FLASHLIGHT BOOT                it restarted: dark, magnet off
            RELAY ERROR <what went wrong>  then it exits, except for a
                                           refused command

**When it ends, the light goes out first**: stdin closed, the process that
started it gone, or SIGTERM, SIGHUP or SIGINT. The light is the station's
and goes with it. Here because the station's teardown can signal this
before the driver has said anything: SIGTERM to the station's whole session
did, end to end (docs/flashlight.md section 9).

**The magnet is left as it is.** A magnet keeps what it holds: only SHUT
DOWN and TURN ARM OFF switch it off (D-037), and the power cut after them
is the backstop. A reverse (D-059) is the board's to end, by its own clock.
"""
import argparse
import glob
import os
import re
import signal
import sys
import threading
import time

COMMAND = re.compile(
    r'^(STATE|DOOR|LIGHT (\d{1,3})|MAGNET (ON|OFF)|MAGNET REVERSE (\d{1,4})'
    r'|VIB (\d{1,5})|VIBREC (\d{1,4})|IMU (\d{1,5})|IMUCAL(?: SAVE| CLEAR)?)$')
# The firmware's own limits on a reverse, a VIB, a VIBREC and an IMU, in ms
# (firmware/flashlight).
MAX_REVERSE_MS = 5000
MAX_VIB_MS = 60000
MAX_VIBREC_MS = 2000
MAX_IMU_MS = 60000
# The board's magnet and door answers; its LIGHT answer is told by its
# first word.
ANSWER_MAGNET = re.compile(r'^MAGNET (ON|OFF|REVERSE) \d+$')
ANSWER_DOOR = re.compile(r'^DOOR (OPEN|CLOSED) \d+$')
# The vibration sensor's windows, and the end of a VIB (D-065).
ANSWER_VIB = re.compile(r'^VIB (\d+ \d+ \d+ \d+|END) \d+$')
# A recording's header, its readings and its end (2026-11-10).
ANSWER_VIBREC = re.compile(
    r'^(VIBREC (\d+ \d+ \d+|END) \d+|VR \d+ [0-9A-F]+)$')
# The motion sensor's samples, its orientation lines, and its end or
# absence (D-067).
ANSWER_IMU = re.compile(
    r'^(IMU (-?\d+ ){6}\d+|IMUQ (-?\d+ ){4}(\d+ ){5}\d+|IMU (END|NONE) \d+)$')
# Its calibration profile, as the board keeps it: 22 bytes in hex.
ANSWER_IMUCAL = re.compile(
    r'^IMUCAL (SAVED [0-9A-F]{44} \d \d \d|STORED [0-9A-F]{44}'
    r'|EMPTY|LOADED|CLEARED|FAILED) \d+$')
BAUD = 115200
# The board's USB bridge. /dev/serial/by-id names it, so the right port is
# found whatever ttyUSB number it lands on. Other boards have a CP210x too
# (the lidar's adapter, docs/lidar.md, and the LED strips' ESP32): with two
# on one machine, pass --device (docs/flashlight.md section 7).
BY_ID_PATTERN = '/dev/serial/by-id/usb-Silicon_Labs_CP210*'
# The magnet relay's, for the same board: long enough for the ESP32 to boot
# if opening the port reset it. ESTIMATED there, and not measured here.
ANSWER_TIMEOUT_S = 3.0

_out_lock = threading.Lock()
# The ESP32's port once open, for go_dark on the way out.
_port = None


def say(text):
    """Write one line to stdout at once; two threads share it."""
    with _out_lock:
        sys.stdout.write(text + '\n')
        sys.stdout.flush()


def allowed(command):
    """Return True for STATE, DOOR, MAGNET, LIGHT, VIB, VIBREC, IMU and IMUCAL, in range."""
    match = COMMAND.match(command)
    if not match:
        return False
    if match.group(2) is not None:
        return int(match.group(2)) <= 255
    if match.group(4) is not None:
        return 1 <= int(match.group(4)) <= MAX_REVERSE_MS
    if match.group(5) is not None:
        return 1 <= int(match.group(5)) <= MAX_VIB_MS
    if match.group(6) is not None:
        return 1 <= int(match.group(6)) <= MAX_VIBREC_MS
    if match.group(7) is not None:
        return 1 <= int(match.group(7)) <= MAX_IMU_MS
    return True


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

    magnet_relay.open_port has the reason, measured on this same board on
    2026-10-13: clearing them one after the other let RTS stand alone for
    an instant, and the board restarted on every open.
    """
    port = serial_module.Serial()
    port.port = device
    port.baudrate = BAUD
    port.timeout = 0.1
    port.open()
    return port


def wait_for_answer(port, timeout=ANSWER_TIMEOUT_S):
    """
    Ask STATE about once a second until a LIGHT line comes back.

    Return that line and whatever was read after it, which holds the rest of
    the answer (its MAGNET and DOOR lines), or (None, b'') if none came.
    """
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
            if text.startswith('LIGHT '):
                return text, pending
    return None, b''


def go_dark_and_exit(*_signal):
    """Put the light out, if the port is open, and exit at once."""
    if _port is not None:
        try:
            _port.write(b'LIGHT 0\n')
            _port.flush()
        except Exception:                          # noqa: BLE001 - leaving
            pass
    os._exit(0)


def die_with_session(poll=0.5):
    """
    Exit when the process that started this goes away.

    Stdin closing normally does it; magnet_relay's die_with_session says why
    that is not trusted alone.
    """
    parent = os.getppid()

    def watch():
        while True:
            time.sleep(poll)
            if os.getppid() != parent:
                go_dark_and_exit()

    threading.Thread(target=watch, daemon=True, name='session-watch').start()


def pass_commands(port):
    """Copy commands from stdin to the ESP32 until stdin closes, then exit."""
    for raw in sys.stdin:
        command = raw.strip()
        if allowed(command):
            port.write((command + '\n').encode('ascii'))
        elif command:
            say('RELAY ERROR refused %r: only LIGHT <0-255>, MAGNET ON, '
                'MAGNET OFF, MAGNET REVERSE <1-5000>, STATE, DOOR, '
                'VIB <1-60000>, VIBREC <1-2000>, IMU <1-60000>, IMUCAL, '
                'IMUCAL SAVE and IMUCAL CLEAR' % command[:24])
    go_dark_and_exit()


def pass_answers(port, device, pending=b''):
    """Copy the ESP32's answers (LIGHT to IMUCAL, and BOOT) out until it fails."""
    while True:
        try:
            pending += port.read(64)
        except Exception as exc:                   # noqa: BLE001 - unplugged
            say('RELAY ERROR lost %s: %s' % (device, exc))
            return 5
        while b'\n' in pending:
            raw, pending = pending.split(b'\n', 1)
            text = raw.decode('ascii', 'replace').strip()
            if (text == 'FLASHLIGHT BOOT' or text.startswith('LIGHT ')
                    or ANSWER_MAGNET.match(text) or ANSWER_DOOR.match(text)
                    or ANSWER_VIB.match(text) or ANSWER_VIBREC.match(text)
                    or ANSWER_IMU.match(text) or ANSWER_IMUCAL.match(text)):
                say(text)


def main(argv=None):
    global _port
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
        hint = (' - is this user in the dialout group? docs/flashlight.md'
                if 'ermission' in str(exc) else '')
        say('RELAY ERROR cannot open the ESP32: %s%s' % (exc, hint))
        return 3

    answer, rest = wait_for_answer(port, args.answer_timeout)
    if answer is None:
        say('RELAY ERROR %s did not answer STATE - is the flashlight firmware '
            '(firmware/flashlight) on it?' % device)
        return 4
    _port = port
    for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(signum, go_dark_and_exit)
    say('RELAY READY %s' % device)
    say(answer)

    threading.Thread(target=pass_commands, args=(port,), daemon=True,
                     name='commands').start()
    return pass_answers(port, device, rest)


if __name__ == '__main__':
    sys.exit(main())
