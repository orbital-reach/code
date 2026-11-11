#!/usr/bin/env python3
"""
Calibrate the BNO055 on the flashlight's ESP32, and have the board keep it.

    python3 scripts/imu_calibrate.py           guided: calibrate, then save
    python3 scripts/imu_calibrate.py --show    say what the board keeps
    python3 scripts/imu_calibrate.py --clear   have the board forget it

MOVES NOTHING on the arm. The chip calibrates itself as it runs, and
forgets it at every power-on (Bosch's datasheet, section 3.10). This
streams the chip, shows its gyroscope and accelerometer calibration, 0 to
3, and says what to do; once both read 3 (what Adafruit's library calls
fully calibrated in this mode) it asks the board to keep the chip's
profile in its own flash, and reads it back. From then on the board writes
it into the chip at each start (firmware/flashlight, D-067).

What to do, from the datasheet (3.10.1 and 3.10.2):

  1. Gyroscope: put the sensor down and leave it still for a few seconds.
     Held in a hand it may never get there.
  2. Accelerometer: six different still positions, a few seconds each,
     moving slowly between them, with each of its three axes straight up
     or down at least once. On a table: each face of the breakout down in
     turn.

Best done before the sensor is fixed to the arm: the profile is the chip's,
wherever it sits. Run it again to replace the profile.

The board answers one relay at a time, so close the station first: its
flashlight_driver has it. This refuses while a flashlight_driver runs. Run
with ROS and scripts/station_env.sh sourced (MYCOBOT_HOST, for "jetson").
It runs the repo's own relay and parser (src/arm_hardware), as
imu_check.py does. docs/flashlight.md s12.
"""
import argparse
import pathlib
import queue
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src' / 'arm_hardware'))
import arm_hardware  # noqa: E402 - the repo's, put first just above
assert '/src/arm_hardware/' in arm_hardware.__file__, arm_hardware.__file__
from arm_hardware.flashlight_driver import parse_imuq  # noqa: E402
from vib_record import CONFIG, driver_pids, open_link, RecordError  # noqa: E402

ASK_MS = 20000              # each IMU asked for, and asked again well before
ASK_EVERY_S = 10.0
ANSWER_S = 5.0              # how long an IMUCAL answer may take
SAY_EVERY_S = 5.0           # a progress line, even with nothing new
HOLD_IMUQ = 3               # both at 3 for this many IMUQ lines (0.3 s) first

GYRO_TEXT = ('GYROSCOPE {gyro}/3: put the sensor down and leave it still '
             'for a few seconds.')
ACCEL_TEXT = ('ACCELEROMETER {accel}/3: six still positions, a few seconds '
              'each, moving slowly between them; each face of the breakout '
              'down in turn.')


def stage(gyro, accel):
    """Return what to do now, for the chip's gyro and accel calibration."""
    if gyro < 3:
        return GYRO_TEXT.format(gyro=gyro)
    if accel < 3:
        return ACCEL_TEXT.format(accel=accel)
    return 'BOTH CALIBRATED: keeping it still while it is saved.'


class Link:
    """A relay link and the lines it says, one at a time."""

    def __init__(self, link):
        """Wrap a RelayLink."""
        self.link = link

    def send(self, text):
        """Send one line to the board, or raise if the relay is gone."""
        if not self.link.send(text):
            raise RecordError('the relay is gone')

    def read_line(self, timeout):
        """Return the next line from the board, or None after `timeout` s."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                tag, line = self.link.lines.get(timeout=0.1)
            except queue.Empty:
                if not self.link.alive():
                    raise RecordError('the relay ended')
                continue
            if tag == 'err':
                if line.strip():
                    print(f'ssh: {line.strip()}', file=sys.stderr)
                continue
            if line.startswith('RELAY ERROR'):
                raise RecordError(line)
            return line
        return None

    def ask(self, command, answers):
        """Send `command`; return the first line starting with one of `answers`."""
        self.send(command)
        end = time.monotonic() + ANSWER_S
        while time.monotonic() < end:
            line = self.read_line(end - time.monotonic())
            if line is None:
                break
            if line.startswith('IMU NONE '):
                raise RecordError('NO CHIP: the board said IMU NONE '
                                  '(docs/flashlight.md s12, the wiring)')
            if line.startswith(answers):
                return line
        raise RecordError(f'no answer to {command} within {ANSWER_S:.0f} s: is '
                          'the firmware with IMUCAL (D-067) on the board?')


def kept(link):
    """Return the profile the board keeps, as hex, or None."""
    line = link.ask('IMUCAL', ('IMUCAL STORED ', 'IMUCAL EMPTY '))
    return line.split()[2] if line.startswith('IMUCAL STORED ') else None


def calibrate(link, timeout_s):
    """Stream the chip until it is calibrated, then save and read back; return the hex."""
    asked = 0.0
    last_said = 0.0
    said = None
    held = 0
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        now = time.monotonic()
        if now - asked >= ASK_EVERY_S:
            link.send(f'IMU {ASK_MS}')
            asked = now
        line = link.read_line(0.5)
        if line is None:
            continue
        if line.startswith('IMU NONE '):
            raise RecordError('NO CHIP: the board said IMU NONE '
                              '(docs/flashlight.md s12, the wiring)')
        if line.startswith('IMUCAL LOADED '):
            print('(the board wrote its kept profile into the chip as it set '
                  'it up)')
        quick = parse_imuq(line)
        if quick is None:
            continue
        _, gyro, accel = quick['calibration']
        text = stage(gyro, accel)
        if text != said or now - last_said >= SAY_EVERY_S:
            print(f'{time.strftime("%H:%M:%S")}  {text}', flush=True)
            said, last_said = text, now
        held = held + 1 if gyro == 3 and accel == 3 else 0
        if held >= HOLD_IMUQ:
            return save(link)
    raise RecordError(f'not calibrated within {timeout_s:.0f} s; nothing saved')


def save(link):
    """Ask the board to keep the chip's profile, and check it reads back the same."""
    line = link.ask('IMUCAL SAVE', ('IMUCAL SAVED ', 'IMUCAL FAILED '))
    if line.startswith('IMUCAL FAILED '):
        raise RecordError('the board could not write its flash: nothing saved')
    words = line.split()
    profile, system, gyro, accel = words[2], words[3], words[4], words[5]
    if (gyro, accel) != ('3', '3'):
        print(f'WARNING: at the save the chip said gyro {gyro}, accel '
              f'{accel}; run this again to replace it')
    back = kept(link)
    if back != profile:
        raise RecordError(f'saved {profile} but the board reads back {back}')
    print(f'SAVED and read back: {profile} (system {system}, gyro {gyro}, '
          f'accel {accel}). The board writes it into the chip at each start.')
    return profile


def main(argv=None):
    """Calibrate, show or clear; the exit code says how it went."""
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    what = p.add_mutually_exclusive_group()
    what.add_argument('--show', action='store_true',
                      help='only say what the board keeps')
    what.add_argument('--clear', action='store_true',
                      help='have the board forget its profile')
    p.add_argument('--timeout', type=float, default=600.0,
                   help='seconds to wait for the chip to calibrate (600)')
    p.add_argument('--config', default=str(CONFIG))
    p.add_argument('--board', choices=('local', 'jetson'),
                   help="instead of the config's")
    p.add_argument('--device', help="instead of the config's")
    args = p.parse_args(argv)

    pids = driver_pids()
    if pids:
        print(f'REFUSED: flashlight_driver is running (PID {pids}) and has '
              'the board; close the station first', file=sys.stderr)
        return 2
    try:
        raw = open_link(args.config, args.board, args.device)
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 3
    link = Link(raw)
    try:
        if args.clear:
            link.ask('IMUCAL CLEAR', ('IMUCAL CLEARED ',))
            print('CLEARED: the board keeps no profile now. The chip keeps '
                  'what it has until the board next starts.')
            return 0
        before = kept(link)
        print(f'The board keeps: {before or "nothing"}')
        if args.show:
            return 0
        print('Watching the chip (Ctrl-C to stop; nothing is saved until '
              'both read 3):')
        calibrate(link, args.timeout)
        return 0
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 4
    except KeyboardInterrupt:
        print('\nstopped; nothing saved', file=sys.stderr)
        return 130
    finally:
        raw.close()


if __name__ == '__main__':
    sys.exit(main())
