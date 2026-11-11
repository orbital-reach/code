#!/usr/bin/env python3
"""
Record the vibration sensor at 10 kHz, and save it as a CSV and a WAV.

    python3 scripts/vib_record.py OUT [--ms 2000] [--count 1]

MOVES NOTHING. It runs flashlight_relay where flashlight.toml says the
flashlight's ESP32 is (this machine's USB, or the arm's Jetson over ssh,
writing nothing there, as flashlight_driver does) and asks the board for a
VIBREC (firmware/flashlight, 2026-11-10): D34 read every 100 us for <ms>,
up to 2000, then sent, about 3 s for each second recorded. Recording k is
written as

    OUT_<k>.csv    "s,mv", one line a reading, after a "#" line with the
                   board's own count, span and late readings
    OUT_<k>.wav    the same, 10 kHz, 16 bits, the mean taken out and made as
                   loud as it goes (the factor is in the csv's "#" line)

and summed up on stdout: the level, what is left once the mean is out, by
band, and the loudest frequencies. docs/flashlight.md section 11.

The board answers one relay at a time, so close the station first: its
flashlight_driver has it. This refuses while a flashlight_driver runs. Run
with ROS and scripts/station_env.sh sourced (MYCOBOT_HOST, for "jetson").

The relay it runs is the repo's own, beside this script
(src/arm_hardware/arm_hardware/flashlight_relay.py), not the installed
copy, which knows VIBREC only once arm_hardware is built.
"""
import argparse
import os
import pathlib
import queue
import subprocess
import sys
import time
import tomllib
import types
import wave

from arm_hardware.magnet_driver import jetson_argv, local_argv, RelayLink
import numpy as np

REPO = pathlib.Path(__file__).resolve().parents[1]
RELAY = types.SimpleNamespace(
    __file__=str(REPO / 'src' / 'arm_hardware' / 'arm_hardware'
                 / 'flashlight_relay.py'))
CONFIG = pathlib.Path.home() / '.config' / 'arm_station' / 'flashlight.toml'
RATE_HZ = 10000             # the firmware's VIBREC_SAMPLE_US, 100 us
MAX_MS = 2000               # its MAX_VIBREC_MS
READY_TIMEOUT_S = 25.0
BANDS_HZ = [(0.5, 50), (50, 200), (200, 1000), (1000, 5000)]


class RecordError(RuntimeError):
    pass


def driver_pids():
    """Return the PIDs of any flashlight_driver (15 characters: its name, cut)."""
    out = subprocess.run(['ps', '-C', 'flashlight_driv', '-o', 'pid='],
                         capture_output=True, text=True).stdout
    return [int(word) for word in out.split()]


def open_link(config=CONFIG, board=None, device=None, host=None, user='er'):
    """Start the relay where the config says, and wait for RELAY READY."""
    settings = tomllib.loads(pathlib.Path(config).read_text())
    board = board or settings.get('board', 'local')
    device = device or settings.get('device', 'auto')
    if board == 'jetson':
        host = host or os.environ.get('MYCOBOT_HOST', '')
        if not host:
            raise RecordError('board "jetson" needs MYCOBOT_HOST: source '
                              'scripts/station_env.sh')
        argv = jetson_argv(user, host, device, relay=RELAY)
    else:
        argv = local_argv(device, relay=RELAY)
    link = RelayLink(argv)
    end = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < end:
        try:
            tag, line = link.lines.get(timeout=0.2)
        except queue.Empty:
            if not link.alive():
                break
            continue
        if tag == 'err':
            if line.strip():
                print(f'ssh: {line.strip()}', file=sys.stderr)
        elif line.startswith('RELAY READY'):
            return link
        elif line.startswith('RELAY ERROR'):
            link.close()
            raise RecordError(line)
    link.close()
    raise RecordError(f'the relay ({board}, {device}) did not say RELAY READY')


class Recording:
    """One VIBREC: when it was asked, the board's header, and the readings in mV."""

    def __init__(self, ms, sent_at):
        self.ms = ms
        self.sent_at = sent_at  # time.time() when VIBREC was sent
        self.n = self.span_us = self.late = self.board_ms = None
        self.readings = []

    @property
    def rate_hz(self):
        return (self.n - 1) / (self.span_us / 1e6) if self.span_us else 0.0


class Recorder:
    """Ask one VIBREC at a time on a link and gather it; poll() without blocking."""

    def __init__(self, link):
        self.link = link
        self.current = None
        self.other = []         # anything else the relay said, in order

    def start(self, ms):
        if self.current is not None:
            raise RecordError('a recording is still coming')
        if not 1 <= ms <= MAX_MS:
            raise RecordError(f'--ms is 1 to {MAX_MS}')
        self.current = Recording(ms, time.time())
        if not self.link.send(f'VIBREC {ms}'):
            raise RecordError('the relay is gone')

    def poll(self):
        """Take what has come; return the finished Recording, else None."""
        while True:
            try:
                tag, line = self.link.lines.get_nowait()
            except queue.Empty:
                if not self.link.alive():
                    raise RecordError('the relay ended')
                return None
            if tag == 'err':
                if line.strip():
                    self.other.append(f'ssh: {line.strip()}')
                continue
            rec = self.current
            words = line.split()
            if line.startswith('RELAY ERROR'):
                raise RecordError(line)
            if rec is None or not words:
                self.other.append(line)
            elif words[0] == 'VIBREC' and words[1] == 'END':
                if rec.n is None or len(rec.readings) != rec.n:
                    raise RecordError(f'{line}: {len(rec.readings)} readings '
                                      f'of {rec.n}')
                self.current = None
                return rec
            elif words[0] == 'VIBREC':
                rec.n, rec.span_us, rec.late, rec.board_ms = map(int, words[1:])
            elif words[0] == 'VR':
                if int(words[1]) != len(rec.readings):
                    raise RecordError(f'a line lost: VR {words[1]} after '
                                      f'{len(rec.readings)} readings')
                text = words[2]
                rec.readings += [int(text[i:i + 3], 16)
                                 for i in range(0, len(text), 3)]
            else:
                self.other.append(line)

    def record(self, ms):
        """Ask one and wait for all of it."""
        self.start(ms)
        end = time.monotonic() + ms / 1000.0 * 4 + 15.0
        while time.monotonic() < end:
            rec = self.poll()
            if rec is not None:
                return rec
            time.sleep(0.01)
        raise RecordError(f'VIBREC {ms}: no END in time')


def spectrum(mv, rate=RATE_HZ, segment=1024):
    """Return (Hz, power in mV^2/Hz): Welch, Hann segments, half overlapping."""
    x = np.asarray(mv, float) - np.mean(mv)
    if len(x) < segment:
        segment = len(x)
    window = np.hanning(segment)
    scale = rate * np.sum(window ** 2)
    parts = [np.abs(np.fft.rfft(x[i:i + segment] * window)) ** 2 / scale
             for i in range(0, len(x) - segment + 1, segment // 2)]
    psd = np.mean(parts, axis=0)
    psd[1:-1] *= 2
    return np.fft.rfftfreq(segment, 1.0 / rate), psd


def summary(rec):
    """A few lines: the board's count, the level, the bands, the loudest peaks."""
    mv = np.asarray(rec.readings, float)
    hz, psd = spectrum(mv)
    df = hz[1] - hz[0]
    lines = [f'{rec.n} readings at {rec.rate_hz:.1f} Hz, {rec.late} late; '
             f'mean {mv.mean():.1f} mV, {mv.min():.0f} to {mv.max():.0f}, '
             f'shake (s.d.) {mv.std():.2f} mV']
    bands = []
    for low, high in BANDS_HZ:
        keep = (hz >= low) & (hz < high)
        bands.append(f'{low:g}-{high:g} Hz {np.sqrt(np.sum(psd[keep]) * df):.2f}')
    lines.append('  r.m.s. mV by band: ' + ', '.join(bands))
    peaks = [i for i in range(2, len(psd) - 1)
             if psd[i] >= psd[i - 1] and psd[i] >= psd[i + 1]]
    peaks.sort(key=lambda i: psd[i], reverse=True)
    lines.append('  loudest: ' + ', '.join(
        f'{hz[i]:.0f} Hz {np.sqrt(psd[i] * df):.2f}' for i in peaks[:6])
        + ' (Hz, r.m.s. mV in one bin)')
    return lines


def save(rec, stem):
    """Write <stem>.csv and <stem>.wav."""
    mv = np.asarray(rec.readings, float)
    x = mv - mv.mean()
    peak = np.max(np.abs(x))
    gain = 30000.0 / peak if peak > 0 else 1.0
    csv = pathlib.Path(f'{stem}.csv')
    with csv.open('w') as f:
        f.write(f'# VIBREC {rec.ms} sent_at={rec.sent_at:.3f} n={rec.n} '
                f'span_us={rec.span_us} late={rec.late} '
                f'board_ms={rec.board_ms} wav_gain={gain:.3f}\n')
        f.write('s,mv\n')
        step = rec.span_us / 1e6 / (rec.n - 1) if rec.n > 1 else 0.0
        for i, value in enumerate(rec.readings):
            f.write(f'{i * step:.6f},{value}\n')
    with wave.open(f'{stem}.wav', 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE_HZ)
        w.writeframes(np.round(x * gain).astype('<i2').tobytes())
    return csv


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    p.add_argument('out', help='files go to OUT_<k>.csv and OUT_<k>.wav')
    p.add_argument('--ms', type=int, default=MAX_MS,
                   help=f'each recording, 1 to {MAX_MS} ms (default {MAX_MS})')
    p.add_argument('--count', type=int, default=1, help='how many, one after another')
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
        link = open_link(args.config, args.board, args.device)
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 3
    recorder = Recorder(link)
    try:
        for k in range(1, args.count + 1):
            rec = recorder.record(args.ms)
            csv = save(rec, f'{args.out}_{k}')
            asked = time.strftime('%H:%M:%S', time.localtime(rec.sent_at))
            print(f'{k}: {csv} and .wav, asked at {asked}')
            for line in summary(rec):
                print('   ' + line)
    except RecordError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 4
    finally:
        link.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
