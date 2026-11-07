#!/usr/bin/env python3
"""
Pass the lidar's serial port through ssh, both ways, on the arm's Jetson.

Since 2026-11-06 the RPLIDAR C1 is plugged into the USB hub on the arm's
Jetson, beside the flashlight's ESP32 (docs/lidar.md s18). The Jetson has no
ROS, so the driver, rplidar_c1, runs on the station, and this carries its
bytes: the lidar's port to stdout, stdin to the lidar's port, nothing read
into or changed. arm_hardware's lidar_link starts it, the way the
flashlight's driver starts flashlight_relay:

    ssh er@$MYCOBOT_HOST "/usr/bin/python3 -u -c 'import base64,sys;\
exec(base64.b64decode(sys.argv.pop(1)))' <this file, base64> --device auto"

Nothing is copied onto the robot and nothing is written there - the rule in
docs/mycobot-hardware.md section 1. It runs on the Jetson's /usr/bin/python3,
which is 3.8, with the stdlib alone, and imports nothing from this package:
over ssh it is the whole program.

stdout carries the lidar's bytes and nothing else, so what this has to say
goes to stderr, one line each:

    LIDAR RELAY READY <device>      the port is open; bytes pass from now
    LIDAR RELAY ERROR <what>        then it exits 1

**When it ends, the lidar is sent STOP first**, whatever ended it: stdin
closed, stdout gone, the process that started it gone, or SIGTERM, SIGHUP or
SIGINT. A C1 keeps scanning after its port is closed (docs/lidar.md s2), so a
relay that only went away would leave it spinning until the arm's power went.
The driver sends STOP too, on its own way out; two do no harm.
"""
import argparse
import glob
import os
import select
import signal
import sys
import termios
import time

BAUD = 460800
# The lidar's USB adapter is a CP2102N. The flashlight's ESP32 on the same
# hub is a CP2102, whose /dev/serial/by-id name has no N, so this finds the
# lidar alone, in whichever socket it is (both read on the Jetson,
# 2026-11-06).
BY_ID_PATTERN = '/dev/serial/by-id/usb-Silicon_Labs_CP2102N_*'
STOP = b'\xa5\x25'
CHUNK = 4096
# How long the loop waits with nothing to pass before it looks again
# whether the process that started it is still there.
IDLE_S = 0.5
# After passing the lidar's bytes on, how long to let more gather before
# the next read. Without it the relay woke for every few bytes and took
# 3.0 s of one Jetson core in 20 s of scanning (2026-11-07). 20 ms is a
# fifth of a revolution, and about 500 bytes, well inside the port's 4 KB.
BATCH_S = 0.02


class Stopped(Exception):
    """A signal asked the relay to end."""


def say(text):
    """Write one line to stderr at once."""
    sys.stderr.write(text + '\n')
    sys.stderr.flush()


def find_device(device):
    """Return the port to open: `device` itself, or the one lidar found."""
    if device != 'auto':
        return device
    found = sorted(glob.glob(BY_ID_PATTERN))
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise RuntimeError('more than one CP2102N serial port (%s); pass '
                           '--device' % ', '.join(found))
    raise RuntimeError('no lidar found (%s) - is it plugged in?'
                       % BY_ID_PATTERN)


def open_port(path):
    """Open the lidar's port raw at 460800, as rplidar_c1 opens it."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[0] = attrs[1] = attrs[3] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[4] = attrs[5] = getattr(termios, 'B%d' % BAUD)
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except Exception:
        os.close(fd)
        raise
    return fd


def write_all(fd, data):
    """Write every byte of `data`, waiting while a non-blocking fd is full."""
    while data:
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            select.select([], [fd], [], 1.0)


def stop_lidar(port):
    """Send the lidar STOP and wait for it to leave. Never raises."""
    try:
        write_all(port, STOP)
        termios.tcdrain(port)
    except OSError:
        pass


def relay(port, stdin_fd=0, stdout_fd=1, starter=None, batch_s=BATCH_S):
    """
    Pass bytes until stdin closes, stdout goes or the starter dies.

    Returns why it ended. Raises RuntimeError if the lidar's port goes.
    """
    while True:
        ready, _, _ = select.select([port, stdin_fd], [], [], IDLE_S)
        if starter is not None and os.getppid() != starter:
            return 'the process that started it is gone'
        if port in ready:
            try:
                data = os.read(port, CHUNK)
            except BlockingIOError:
                data = None
            except OSError as e:
                raise RuntimeError('the lidar went away: %s' % e)
            if data == b'':
                raise RuntimeError('the lidar went away (its port hung up)')
            if data:
                try:
                    write_all(stdout_fd, data)
                except OSError:
                    return 'stdout is gone'
                if stdin_fd not in ready:
                    time.sleep(batch_s)
        if stdin_fd in ready:
            data = os.read(stdin_fd, CHUNK)
            if not data:
                return 'stdin closed'
            write_all(port, data)


def on_signal(signum, _frame):
    """Turn SIGTERM, SIGHUP and SIGINT into Stopped, so STOP is sent."""
    raise Stopped(signal.Signals(signum).name)


def main(argv=None):
    """Open the lidar, pass bytes, and send it STOP on every way out."""
    parser = argparse.ArgumentParser(
        description="Pass the lidar's serial port through stdin and stdout.")
    parser.add_argument('--device', default='auto',
                        help="the lidar's serial port, or auto (default)")
    args = parser.parse_args(argv)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, on_signal)
    starter = os.getppid()
    port = None
    try:
        device = find_device(args.device)
        port = open_port(device)
        say('LIDAR RELAY READY %s' % device)
        relay(port, starter=starter)
        return 0
    except Stopped:
        return 0
    except (RuntimeError, OSError) as e:
        say('LIDAR RELAY ERROR %s' % e)
        return 1
    finally:
        if port is not None:
            stop_lidar(port)
            os.close(port)


if __name__ == '__main__':
    sys.exit(main())
