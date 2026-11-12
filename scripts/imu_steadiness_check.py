#!/usr/bin/env python3
"""
Compare how steady the head is while it pushes with while it flies.

A prototype (2026-11-11, docs/flashlight.md s12). For every 0.5 s window,
half-overlapping, in which ee_mount is commanded to move at 5 mm/s or more
throughout (forward kinematics of the commanded joints, averaged over 0.5 s),
the RMS of the acceleration and of the turn rate, each less its window mean,
summed up per labelled phase.

    imu_steadiness_check.py RUN [RUN ...]   (folders from imu_motion_record.py)
"""
import importlib.util
import pathlib
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fc', HERE / 'imu_fusion_check.py')
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)
DT = fc.DT
W = int(0.5 / DT)
MIN_MM_S = 5.0


def phase_key(label):
    """Group the scripted drive labels by axis, as imu_fusion_check does."""
    words = label.split()
    if len(words) > 2 and words[0] == 'drive' and words[1][-1:] in '+-':
        return 'drive ' + words[1][:-1]
    return label


def windows(run, model):
    """Return {phase: [(accel shake, gyro shake deg/s, commanded mm/s)]}."""
    d = fc.prepare(run, model)
    lab = fc.labels_at(d)
    _, P = model.frames(d['Qc'])
    v = np.linalg.norm(np.gradient(fc.smooth(P, 0.5), DT, axis=0), axis=1) * 1000
    acc, gyro = d['acc'], d['gyro']
    rows = {}
    for s in range(0, len(v) - W, W // 2):
        e = s + W
        labs = set(lab[s:e])
        if len(labs) != 1:
            continue
        label = labs.pop()
        if not label or v[s:e].min() < MIN_MM_S:
            continue
        a = acc[s:e] - acc[s:e].mean(axis=0)
        g = gyro[s:e] - gyro[s:e].mean(axis=0)
        rows.setdefault(phase_key(label), []).append(
            (np.sqrt((a ** 2).sum(axis=1).mean()),
             np.degrees(np.sqrt((g ** 2).sum(axis=1).mean())), v[s:e].mean()))
    return rows


def main():
    """Print each run's table."""
    model = fc.Model()
    for run in sys.argv[1:]:
        rows = windows(run, model)
        print('\n== %s: 0.5 s windows commanded to move >= %.0f mm/s throughout'
              % (run, MIN_MM_S))
        print('%-14s %4s  %-28s  %-28s  %s' % (
            'phase', 'n', 'accel shake m/s^2 min/p10/med',
            'gyro shake deg/s min/p10/med', 'speed med'))
        for k, r in rows.items():
            r = np.array(r)
            print('%-14s %4d  %7.3f %7.3f %7.3f            %6.2f %6.2f %6.2f'
                  '             %5.1f' % (
                      k, len(r), r[:, 0].min(), np.percentile(r[:, 0], 10),
                      np.median(r[:, 0]), r[:, 1].min(), np.percentile(r[:, 1], 10),
                      np.median(r[:, 1]), np.median(r[:, 2])))


if __name__ == '__main__':
    main()
