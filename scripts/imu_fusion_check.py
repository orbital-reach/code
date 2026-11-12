#!/usr/bin/env python3
"""
Predict the head IMU from the commanded joints, and compare contact with motion.

A prototype (2026-11-11, docs/flashlight.md s12): does contact stand out from
the prediction more than ordinary motion does?

    imu_fusion_check.py BASE_RUN TEST_RUN   (folders from imu_motion_record.py)

Model: each joint follows its command delayed by L and through a first-order
lag tau (fitted on a contact-free run). The sensor's mounting rotation in
ee_mount is fitted by Kabsch on angular velocities. Then, in the sensor frame:
  gyro residual  = |w_meas - w_pred|
  accel residual = |a_meas - a_pred|  (a_pred: 2nd derivative of ee_mount's position)
  dv residual    = |integral over W of (a_meas - a_pred), in base frame|
"""
import csv
import importlib.util
import pathlib
import sys

import PyKDL as kdl

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('ima', HERE / 'imu_motion_analyze.py')
ima = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ima)

DT = 0.01
CONTACT_WORDS = ('push', 'bump', 'hit', 'knock', 'touch')


def load(run):
    """Return (imu header, imu rows, sent header, sent rows, marks) of one run."""
    def rd(name):
        rows = list(csv.reader(open(f'{run}/{name}')))
        return rows[0], np.array([[float(x) for x in r] for r in rows[1:]])
    ih, imu = rd('imu.csv')
    sh, sent = rd('joints_sent.csv')
    marks = [(float(t), l) for t, l in list(csv.reader(open(f'{run}/marks.csv')))[1:]]
    return ih, imu, sh, sent, marks


class Model:
    """Forward kinematics from base_link to ee_mount."""

    def __init__(self):
        """Build the chain from the description, as imu_motion_analyze does."""
        self.chain, self.names = ima.load_chain('ee_mount')
        self.fk = kdl.ChainFkSolverPos_recursive(self.chain)

    def frames(self, Q):
        """Return (rotations, positions) of ee_mount for each row of joint angles."""
        n = len(self.names)
        R = np.empty((len(Q), 3, 3))
        P = np.empty((len(Q), 3))
        q = kdl.JntArray(n)
        f = kdl.Frame()
        for i, row in enumerate(Q):
            for k in range(n):
                q[k] = row[k]
            self.fk.JntToCart(q, f)
            for a in range(3):
                P[i, a] = f.p[a]
                for b in range(3):
                    R[i, a, b] = f.M[a, b]
        return R, P


def lowpass(x, tau):
    """First-order lag with time constant tau (s), sampled every DT."""
    if tau <= 0:
        return x.copy()
    k = DT / (tau + DT)
    y = np.empty_like(x)
    y[0] = x[0]
    for i in range(1, len(x)):
        y[i] = y[i - 1] + k * (x[i] - y[i - 1])
    return y


def smooth(x, s):
    """Centred moving average over s seconds, per column."""
    n = max(1, int(round(s / DT)))
    ker = np.ones(n) / n
    if x.ndim == 1:
        return np.convolve(x, ker, mode='same')
    return np.stack([np.convolve(x[:, j], ker, mode='same') for j in range(x.shape[1])], axis=1)


def body_omega(R):
    """Angular velocity in the body frame from successive rotations (rad/s)."""
    w = np.zeros((len(R), 3))
    for i in range(1, len(R)):
        dR = R[i - 1].T @ R[i]
        ang = np.arccos(np.clip((np.trace(dR) - 1) / 2, -1, 1))
        if ang < 1e-9:
            continue
        v = np.array([dR[2, 1] - dR[1, 2], dR[0, 2] - dR[2, 0], dR[1, 0] - dR[0, 1]])
        w[i] = v / (2 * np.sin(ang)) * ang / DT
    return w


def kabsch(A, B):
    """R minimising |R a - b| over rows: B ~ A @ R.T."""
    H = A.T @ B
    U, _, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1, 1, d])
    return Vt.T @ D @ U.T


def prepare(run, model):
    """Put one run's commands and IMU on a common DT grid."""
    ih, imu, sh, sent, marks = load(run)
    t0, t1 = max(imu[0, 0], sent[0, 0]), min(imu[-1, 0], sent[-1, 0])
    grid = np.arange(t0, t1, DT)
    J = [sh.index(n) for n in model.names]
    Qc = np.stack([np.interp(grid, sent[:, 0], sent[:, j]) for j in J], axis=1)

    def col(c):
        return np.interp(grid, imu[:, 0], imu[:, ih.index(c)])
    gyro = np.stack([col(c) for c in ('gx', 'gy', 'gz')], axis=1)
    acc = np.stack([col(c) for c in ('ax', 'ay', 'az')], axis=1)
    return {'grid': grid, 'Qc': Qc, 'gyro': gyro, 'acc': acc, 'marks': marks}


def predict(d, model, L, tau):
    """Return ee_mount's rotations, body angular velocity and body acceleration."""
    k = int(round(L / DT))
    Qc = d['Qc']
    Qd = np.concatenate([np.repeat(Qc[:1], k, axis=0), Qc[:len(Qc) - k]]) if k else Qc
    Qa = np.stack([lowpass(Qd[:, j], tau) for j in range(Qd.shape[1])], axis=1)
    R, P = model.frames(Qa)
    w = body_omega(R)
    v = np.gradient(P, DT, axis=0)
    a = np.gradient(v, DT, axis=0)
    a_body = np.einsum('nji,nj->ni', R, a)      # R^T a: base -> ee_mount frame
    return R, w, a_body


def labels_at(d):
    """Return the label in force at each grid time."""
    lab = np.array([''] * len(d['grid']), dtype=object)
    m = d['marks']
    for i, (t, label) in enumerate(m):
        tn = m[i + 1][0] if i + 1 < len(m) else d['grid'][-1] + 1
        lab[(d['grid'] >= t) & (d['grid'] < tn)] = label
    return lab


def main():
    """Fit on the first run (contact-free), report both."""
    base, test = sys.argv[1], sys.argv[2]
    model = Model()
    db, dt_ = prepare(base, model), prepare(test, model)
    # gyro bias from 'still'
    for d in (db, dt_):
        lab = labels_at(d)
        still = lab == 'still'
        d['bias'] = d['gyro'][still].mean(axis=0) if still.any() else np.zeros(3)
        d['lab'] = lab
    SM = 0.3
    best = None
    for L in (0.0, 0.1, 0.2, 0.3, 0.4):
        for tau in (0.05, 0.1, 0.2, 0.3, 0.45, 0.6, 0.8):
            _, w, _ = predict(db, model, L, tau)
            ws, gs = smooth(w, SM), smooth(db['gyro'] - db['bias'], SM)
            mv = np.linalg.norm(ws, axis=1) > np.radians(1.0)
            Rm = kabsch(ws[mv], gs[mv])
            res = np.linalg.norm(gs[mv] - ws[mv] @ Rm.T, axis=1)
            score = np.median(res)
            if best is None or score < best[0]:
                best = (score, L, tau, Rm)
            print('L %.1f tau %.2f: median gyro residual %.2f deg/s on %d moving samples' % (
                L, tau, np.degrees(score), mv.sum()), flush=True)
    score, L, tau, Rm = best
    print('BEST L %.1f s, tau %.2f s, median residual %.2f deg/s; mount rotation det %.3f' % (
        L, tau, np.degrees(score), np.linalg.det(Rm)))
    print('mount rotation (ee_mount -> sensor):\n', np.round(Rm, 2))

    for name, d in (('base', db), ('test', dt_)):
        R, w, a_body = predict(d, model, L, tau)
        g = smooth(d['gyro'] - d['bias'], SM)
        wp = smooth(w, SM) @ Rm.T
        ap = smooth(a_body, SM) @ Rm.T
        am = smooth(d['acc'], SM)
        d['gres'] = np.degrees(np.linalg.norm(g - wp, axis=1))
        d['ares'] = np.linalg.norm(am - ap, axis=1)
        d['amag'] = np.linalg.norm(am, axis=1)
        d['apmag'] = np.linalg.norm(ap, axis=1)
        # dv over 0.3 s windows, in base frame
        Rs = np.einsum('nij,jk->nik', R, Rm.T)           # sensor -> base
        diff_base = np.einsum('nij,nj->ni', Rs, d['acc'] - (smooth(a_body, 0.01) @ Rm.T))
        n = int(round(0.3 / DT))
        cs = np.cumsum(diff_base, axis=0) * DT
        dv = np.zeros_like(cs)
        dv[n:] = cs[n:] - cs[:-n]
        d['dv'] = np.linalg.norm(dv, axis=1) * 1000      # mm/s
        d['dvz'] = dv[:, 2] * 1000

    def table(d, title):
        print('\n%s' % title)
        print('%-18s %6s  %8s %8s  %8s %8s  %8s %8s  %8s' % (
            'phase', 'secs', 'gres p99', 'max', 'ares p99', 'max', 'dv p99', 'max', '|a| max'))
        seen = []
        for label in d['lab']:
            if label and label not in seen:
                seen.append(label)
        groups = {}
        for label in seen:
            words = label.split()
            key = label
            if len(words) > 2 and words[0] == 'drive' and words[1][-1:] in '+-':
                key = 'drive ' + words[1][:-1]
            groups.setdefault(key, []).append(label)
        for key, ls in groups.items():
            sel = np.isin(d['lab'], ls)
            if sel.sum() < 10:
                continue
            g, a, v = d['gres'][sel], d['ares'][sel], d['dv'][sel]
            print('%-18s %6.1f  %8.1f %8.1f  %8.2f %8.2f  %8.0f %8.0f  %8.2f' % (
                key, sel.sum() * DT, np.percentile(g, 99), g.max(), np.percentile(a, 99), a.max(),
                np.percentile(v, 99), v.max(), d['amag'][sel].max()))
    table(db, 'BASE (contact-free, scripted): %s' % base)
    table(dt_, 'TEST (operator, labelled): %s' % test)


if __name__ == '__main__':
    main()
