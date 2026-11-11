#!/usr/bin/env python3
"""
Check the BNO055 motion sensor on the flashlight's ESP32, and sum up what it reads.

    python3 scripts/imu_check.py [--ms 5000]

MOVES NOTHING. It runs flashlight_relay where flashlight.toml says the
flashlight's ESP32 is (this machine's USB, or the arm's Jetson over ssh,
writing nothing there), as vib_record.py does, asks the board for one IMU
(firmware/flashlight, D-067) and says:

  - whether the chip answered: "IMU NONE" means it did not
  - samples a second by the board's own clock, and the late samples and
    longest read the board itself counted
  - the acceleration with gravity taken out, and the turn rates: the mean
    and the spread of each axis, and the strongest sample
  - the chip's calibration at the start and the end, and its last
    orientation
  - whether the board keeps a calibration profile for the chip
    (scripts/imu_calibrate.py makes one), and whether it wrote it in

Hold the sensor still for a reading of its resting level, which is what
the ARM SHAKE view's STEADY should sit above (docs/flashlight.md s12).

The board answers one relay at a time, so close the station first: its
flashlight_driver has it. This refuses while a flashlight_driver runs. Run
with ROS and scripts/station_env.sh sourced (MYCOBOT_HOST, for "jetson").

It runs the repo's own relay and parses with the repo's own driver
(src/arm_hardware), not the installed copies, which know IMU only once
arm_hardware is built.
"""
import argparse
import math
import pathlib
import queue
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src' / 'arm_hardware'))
import arm_hardware  # noqa: E402 - the repo's, put first just above
assert '/src/arm_hardware/' in arm_hardware.__file__, arm_hardware.__file__
from arm_hardware.flashlight_driver import parse_imu, parse_imuq  # noqa: E402
import numpy as np  # noqa: E402
from vib_record import CONFIG, driver_pids, open_link, RecordError  # noqa: E402

MAX_MS = 60000              # the firmware's MAX_IMU_MS


def gather(link, ms):
    """Ask one IMU of `ms`; return (samples, slow lines, how it ended: NONE, END or None)."""
    if not link.send('IMUCAL') or not link.send(f'IMU {ms}'):
        raise RecordError('the relay is gone')
    samples, slow = [], []
    answered = False
    deadline = time.monotonic() + ms / 1000.0 + 5.0
    while time.monotonic() < deadline:
        try:
            tag, line = link.lines.get(timeout=0.2)
        except queue.Empty:
            if not link.alive():
                raise RecordError('the relay ended')
            continue
        if tag == 'err':
            if line.strip():
                print(f'ssh: {line.strip()}', file=sys.stderr)
            continue
        if line.startswith('IMUCAL '):
            # The first is the answer to IMUCAL; a later EMPTY or LOADED is
            # the chip being set up, if this IMU is the first since a start.
            word = line.split()[1]
            if not answered and word in ('STORED', 'EMPTY'):
                answered = True
                print('the board keeps ' + ('a calibration profile'
                                            if word == 'STORED' else 'no calibration profile'))
            elif word == 'LOADED':
                print('(the board set the chip up and wrote its profile in)')
            elif word == 'EMPTY':
                print('(the board set the chip up, with no profile to write in)')
            continue
        if line.startswith('IMU NONE '):
            return samples, slow, 'NONE'
        if line.startswith('IMU END '):
            return samples, slow, 'END'
        sample = parse_imu(line)
        if sample is not None:
            samples.append(sample)
            continue
        quick = parse_imuq(line)
        if quick is not None:
            slow.append(quick)
    return samples, slow, None


def summary(samples, slow):
    """Return the lines to print about what came."""
    out = []
    first_ms, last_ms = samples[0][2], samples[-1][2]
    span = (last_ms - first_ms) / 1000.0
    rate = (len(samples) - 1) / span if span > 0 else 0.0
    out.append(f"{len(samples)} samples over {span:.2f} s by the board's clock: "
               f'{rate:.1f} a second (the chip makes 100)')
    if slow:
        late = sum(q['late'] for q in slow)
        longest = max(q['read_us'] for q in slow)
        out.append(f"late, by the board's own count: {late}; the longest read: "
                   f'{longest} us')
    accel = np.array([s[0] for s in samples])
    turn = np.degrees(np.array([s[1] for s in samples]))
    strength = np.linalg.norm(accel, axis=1)
    for name, values, unit in (('acceleration', accel, 'm/s^2'),
                               ('turn rate', turn, 'deg/s')):
        means = ', '.join(f'{v:+.3f}' for v in values.mean(axis=0))
        spreads = ', '.join(f'{v:.3f}' for v in values.std(axis=0))
        out.append(f'{name}, x y z, {unit}: mean {means}; s.d. {spreads}')
    out.append(f'strongest acceleration: {strength.max():.3f} m/s^2; '
               f'median {np.median(strength):.3f} (gravity is taken out)')
    if slow:
        first, last = slow[0]['calibration'], slow[-1]['calibration']
        out.append(f'calibration, system gyro accel (3 is calibrated): '
                   f'{first} at the start, {last} at the end')
        w, x, y, z = slow[-1]['orientation']
        length = math.sqrt(w * w + x * x + y * y + z * z)
        out.append(f'orientation, w x y z: {w:+.3f} {x:+.3f} {y:+.3f} {z:+.3f} '
                   f'(length {length:.3f}; 1 is a whole quaternion)')
    else:
        out.append('no IMUQ line came: no orientation or calibration')
    return out


def main(argv=None):
    """Ask for one IMU and say what came; the exit code says how it went."""
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    p.add_argument('--ms', type=int, default=5000,
                   help=f'how long, 1 to {MAX_MS} ms (default 5000)')
    p.add_argument('--config', default=str(CONFIG))
    p.add_argument('--board', choices=('local', 'jetson'),
                   help="instead of the config's")
    p.add_argument('--device', help="instead of the config's")
    args = p.parse_args(argv)
    if not 1 <= args.ms <= MAX_MS:
        print(f'ERROR: --ms is 1 to {MAX_MS}', file=sys.stderr)
        return 2

    pids = driver_pids()
    if pids:
        print(f'REFUSED: flashlight_driver is running (PID {pids}) and has '
              'the board; close the station first', file=sys.stderr)
        return 2
    try:
        link = open_link(args.config, args.board, args.device)
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 3
    try:
        asked = time.strftime('%H:%M:%S')
        samples, slow, ended = gather(link, args.ms)
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 4
    finally:
        link.close()
    if ended == 'NONE':
        print('NO CHIP: the board said IMU NONE. Check the wiring: BNO055 VIN '
              'to 3V3, GND to GND, SDA to D21, SCL to D22, ADR not connected '
              '(docs/flashlight.md s12).')
        return 5
    if not samples:
        print('NOTHING CAME, not even IMU NONE: is the firmware from D-067 on '
              'the board? Older firmware ignores IMU.')
        return 6
    print(f'IMU {args.ms}, asked at {asked}:')
    if ended is None:
        print('   (no IMU END came: the stream may have been cut short)')
    for line in summary(samples, slow):
        print('   ' + line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
