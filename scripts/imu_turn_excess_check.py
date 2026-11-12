#!/usr/bin/env python3
"""
Per commanded move: how much more did the head turn than it was told to.

A prototype (2026-11-11, docs/flashlight.md s12). A move is a run of changes
in the commanded joints, joined across pauses under 0.4 s and at least
0.3 s long. Told: the angle between ee_mount's commanded orientation at the
move's start and end. Measured: the gyro, less its mean in the run's
`still` phases, summed from the move's start to 0.6 s after its end, as a
net rotation. Excess: measured minus told. Both are magnitudes, so the
excess is a lower bound on the difference.

    imu_turn_excess_check.py RUN [RUN ...]   (folders from imu_motion_record.py)
"""
import importlib.util
import pathlib
import sys
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fc', HERE / 'imu_fusion_check.py')
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)
DT = fc.DT
TAIL = int(0.6 / DT)
JOIN = int(0.4 / DT)
SHORTEST = int(0.3 / DT)
CONTACT = ('push', 'bump', 'hit', 'knock', 'touch')


def phase_key(label):
    """Group the scripted drive labels by axis, as imu_fusion_check does."""
    words = label.split()
    if len(words) > 2 and words[0] == 'drive' and words[1][-1:] in '+-':
        return 'drive ' + words[1][:-1]
    return label


def moves(run, model):
    """Return {phase: [(excess deg, told deg, measured deg, start time)]}."""
    d = fc.prepare(run, model)
    lab = fc.labels_at(d)
    R, _ = model.frames(d['Qc'])
    g, grid = d['gyro'], d['grid']
    bias = g[lab == 'still'].mean(axis=0)
    changing = np.r_[False, np.abs(np.diff(d['Qc'], axis=0)).max(axis=1) > 1e-6]
    segs = []
    for i in np.where(changing)[0]:
        if segs and i - segs[-1][1] < JOIN:
            segs[-1][1] = i
        else:
            segs.append([i, i])
    out = {}
    for a, b in segs:
        if b - a < SHORTEST or not lab[a]:
            continue
        dR = R[a].T @ R[b]
        told = np.degrees(np.arccos(np.clip((np.trace(dR) - 1) / 2, -1, 1)))
        meas = np.degrees(np.linalg.norm((g[a:b + TAIL] - bias).sum(axis=0) * DT))
        out.setdefault(phase_key(lab[a]), []).append(
            (meas - told, told, meas, time.strftime('%H:%M:%S', time.localtime(grid[a]))))
    return out


def main():
    """Print each run's moves, most excess first, three per phase."""
    model = fc.Model()
    for run in sys.argv[1:]:
        print('\n==', run)
        for key, rows in moves(run, model).items():
            rows.sort(key=lambda r: -r[0])
            top = ', '.join('%+.1f@%s' % (r[0], r[3]) for r in rows[:3])
            print('  %-14s %3d moves  excess turn max %+5.1f deg  (top: %s)%s' % (
                key, len(rows), rows[0][0], top,
                '   CONTACT PHASE' if key.startswith(CONTACT) else ''))


if __name__ == '__main__':
    main()
