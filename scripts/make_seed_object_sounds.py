#!/usr/bin/env python3
"""Make the seed objects' sounds (D-062): three short loops, synthesized here.

    python3 scripts/make_seed_object_sounds.py

Writes `sound.wav` into each of arm_station's seed objects
(src/arm_station/arm_station/objects_seed/tag_<NNN>/), the things the Sound
Hunt mission's scene hides. Made from sine waves and noise by this file
alone, so they are ours to ship, and anyone can make them again or change
them. Mono, 22.05 kHz, 16-bit WAV, each a few seconds that loops with no
seam (every tone a whole number of cycles in its loop, or silent at both
ends), at a common loudness: TARGET_RMS_DBFS, about the -16 dBFS the
operator's songs measured (docs/sound.md s7), peaks held under PEAK.

Needs numpy only. Writes nothing else.
"""

from pathlib import Path
import sys
import wave

import numpy as np

RATE = 22050
TARGET_RMS_DBFS = -18.0
PEAK = 0.89
SEEDS = Path(__file__).resolve().parents[1] / 'src' / 'arm_station' / 'arm_station' / 'objects_seed'


def t_of(seconds):
    return np.arange(int(round(seconds * RATE))) / RATE


def envelope(n, attack_s=0.005, release_s=0.01):
    env = np.ones(n)
    a, r = int(attack_s * RATE), int(release_s * RATE)
    if a:
        env[:a] = np.linspace(0.0, 1.0, a)
    if r:
        env[-r:] = np.minimum(env[-r:], np.linspace(1.0, 0.0, r))
    return env


def beep(seconds, hz):
    t = t_of(seconds)
    tone = np.sin(2 * np.pi * hz * t) + 0.3 * np.sin(2 * np.pi * 3 * hz * t)
    return tone * envelope(len(t))


def silence(seconds):
    return np.zeros(len(t_of(seconds)))


def satellite():
    """A lost satellite's beacon: beep beep, boop, and quiet."""
    return np.concatenate([beep(0.11, 1320), silence(0.09), beep(0.11, 1320), silence(0.09),
                           beep(0.22, 990), silence(0.98)])


def pulsar():
    """A pulsar probe: a deep thump and a tick, six times in 2.4 s, like a lighthouse."""
    loop = 2.4
    t = t_of(loop)
    out = np.zeros(len(t))
    rng = np.random.default_rng(498)
    for start in np.arange(6) * 0.4:
        n = len(t_of(0.35))
        i = int(round(start * RATE))
        local = t_of(0.35)
        thump = np.sin(2 * np.pi * 70 * local) * np.exp(-local / 0.07)
        tick = rng.standard_normal(n) * np.exp(-local / 0.004) * 0.6
        out[i:i + n] += (thump + tick)[:len(out) - i]
    # A soft hum under it: 55 Hz, 132 whole cycles in the loop.
    out += 0.12 * np.sin(2 * np.pi * 55 * t)
    return out


def rover():
    """A moon rover: its motor's wobbly hum, and two chirps."""
    loop = 3.0
    t = t_of(loop)
    # 98 Hz is 294 whole cycles in 3 s; the 4 Hz wobble 12.
    phase = 2 * np.pi * 98 * t + 1.5 * np.sin(2 * np.pi * 4 * t)
    hum = sum(np.sin(k * phase) / k for k in range(1, 7)) * 0.35
    out = hum.copy()
    for start in (0.8, 2.1):
        local = t_of(0.12)
        sweep = 2 * np.pi * (1500 * local + (2500 - 1500) / (2 * 0.12) * local ** 2)
        chirp = np.sin(sweep) * envelope(len(local), 0.004, 0.02)
        i = int(round(start * RATE))
        out[i:i + len(local)] += chirp * 0.8
    return out


def level(signal):
    """Scale to TARGET_RMS_DBFS, peaks held under PEAK. Returns (signal, rms dBFS, peak)."""
    rms = np.sqrt(np.mean(signal ** 2))
    gain = 10 ** (TARGET_RMS_DBFS / 20) / rms
    gain = min(gain, PEAK / np.max(np.abs(signal)))
    out = signal * gain
    return out, 20 * np.log10(np.sqrt(np.mean(out ** 2))), float(np.max(np.abs(out)))


def write(path, signal):
    samples = np.round(np.clip(signal, -1.0, 1.0) * 32767).astype('<i2')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with wave.open(str(tmp), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    tmp.replace(path)


SOUNDS = {497: satellite, 498: pulsar, 499: rover}


def main():
    for tag, make in SOUNDS.items():
        signal, rms, peak = level(make())
        path = SEEDS / f'tag_{tag:03d}' / 'sound.wav'
        write(path, signal)
        print(f'{path.relative_to(SEEDS.parent)}: {len(signal) / RATE:.2f} s, '
              f'rms {rms:.1f} dBFS, peak {peak:.2f}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
