#!/usr/bin/env python3
"""
Sum up an imu_motion_record.py run: does a push or a bump stand out from the arm's own motion?

    python3 scripts/imu_motion_analyze.py RUN_DIR [--link ee_mount] [--plot]

The first step of collision detection from the BNO055 (D-067,
docs/flashlight.md s12, "Collision detection"). It compares what the head
did with what the arm was told:

  - the head's turn speed as the sensor measured it, |gyro|, its bias taken
    out (the median over phases labelled "still", or over the samples where
    the arm was told to stay put);
  - the head's turn speed the arm was told, from the joints on /joint_states
    (what the bridge sent while the arm moves) through the URDF chain to
    `--link`, the link the sensor is fixed to. A speed of turning is the same
    for every point of one link and whichever way the sensor faces, so only
    the link matters, not where on it or how it is turned;
  - the lag between the two, which this finds (the arm trails its commands);
  - the mismatch, | |measured| - |told| | after the lag: a lower bound on how
    far the head's turning differs from the command;
  - how hard the head is shaken, |acceleration| (the chip has taken gravity
    out), and its strongest over 0.3 s, as the ARM SHAKE meter has it.

Each labelled phase (the labels typed while recording) gets a line, and the
phases are split into ordinary ones and contact ones (labels starting push,
bump, hit, knock or touch). It then says whether a threshold on either
signal would part them: the highest over the ordinary phases against the
lowest peak among the contact phases. --plot writes RUN_DIR/analysis.png.

MOVES NOTHING and reads only RUN_DIR and the arm's description.
"""
import argparse
import csv
import json
import math
import pathlib
import sys

import numpy as np

REPO = pathlib.Path(__file__).resolve().parents[1]

# The recorder's files and columns (imu_motion_record.py writes them).
IMU_FILE = 'imu.csv'
SENT_FILE = 'joints_sent.csv'
MEASURED_FILE = 'joints_measured.csv'
CONTACT_FILE = 'contact.csv'
MARKS_FILE = 'marks.csv'
META_FILE = 'meta.json'
IMU_COLUMNS = ['t', 'ax', 'ay', 'az', 'gx', 'gy', 'gz',
               'cal_sys', 'cal_gyro', 'cal_accel']
CONTACT_COLUMNS = ['t', 'level', 'joint', 'why', 'current', 'gap']
MARK_COLUMNS = ['t', 'label']

STEP_S = 0.01               # the board's step; the common timeline
SMOOTH_S = 0.1              # both turn speeds are averaged over this
NOW_S = 0.3                 # the ARM SHAKE meter's look back
MAX_LAG_S = 1.0             # how far the head may trail its command
STILL_RAD_S = math.radians(0.5)   # told to turn slower than this: staying put
CONTACT_WORDS = ('push', 'bump', 'hit', 'knock', 'touch')


class RunError(RuntimeError):
    """A recording that cannot be read or summed up."""


# -- reading a run -----------------------------------------------------------

def _read_csv(path):
    with open(path, newline='') as f:
        rows = list(csv.reader(f))
    if not rows:
        raise RunError(f'{path} is empty')
    return rows[0], rows[1:]


def load_run(run):
    """Read a recording into arrays: imu, sent, measured, contact, marks, meta."""
    run = pathlib.Path(run)
    head, rows = _read_csv(run / IMU_FILE)
    if head != IMU_COLUMNS:
        raise RunError(f'{IMU_FILE}: columns {head}, not {IMU_COLUMNS}')
    imu = np.array([[float(x) for x in r] for r in rows]) if rows \
        else np.zeros((0, len(IMU_COLUMNS)))
    out = {'imu': imu}
    for key, name in (('sent', SENT_FILE), ('measured', MEASURED_FILE)):
        head, rows = _read_csv(run / name)
        out[key] = {'names': head[1:],
                    'data': (np.array([[float(x) for x in r] for r in rows])
                             if rows else np.zeros((0, len(head))))}
    head, rows = _read_csv(run / CONTACT_FILE)
    out['contact'] = [dict(zip(head, r)) for r in rows]
    head, rows = _read_csv(run / MARKS_FILE)
    out['marks'] = [(float(r[0]), r[1]) for r in rows]
    meta = run / META_FILE
    out['meta'] = json.loads(meta.read_text()) if meta.exists() else {}
    return out


def phases(marks, t_start, t_end):
    """Return (label, t0, t1) for each label, until the next; before the first, 'unlabelled'."""
    out = []
    marks = sorted(marks)
    if not marks or marks[0][0] > t_start:
        first = marks[0][0] if marks else t_end
        out.append(('unlabelled', t_start, min(first, t_end)))
    for i, (t0, label) in enumerate(marks):
        t1 = marks[i + 1][0] if i + 1 < len(marks) else t_end
        if t1 > t0:
            out.append((label, t0, t1))
    return [p for p in out if p[2] > p[1]]


def is_contact(label):
    """Return whether a phase's label makes it a contact phase."""
    return label.strip().lower().startswith(CONTACT_WORDS)


# -- the head, from the joints -----------------------------------------------

def load_chain(link, base='base_link'):
    """Return (chain, joint names) from the arm's description, base_link to `link`."""
    sys.path.insert(0, str(REPO / 'src' / 'arm_teleop'))
    from ament_index_python.packages import get_package_share_directory
    from arm_teleop.cartesian_teleop import build_chain
    from urdf_parser_py.urdf import URDF
    import xacro
    share = pathlib.Path(get_package_share_directory('arm_description'))
    doc = xacro.process_file(str(share / 'urdf' / 'arm.urdf.xacro'),
                             mappings={'robot_model': 'mycobot_280',
                                       'end_effector': 'none'})
    robot = URDF.from_xml_string(doc.toxml())
    chain, names, _, _ = build_chain(robot, base, link)
    return chain, names


def rotations(chain, q_rows):
    """Return the link's rotation matrix, base frame, for each row of joint angles."""
    import PyKDL as kdl
    # The solver is used while `chain` is still referenced: a PyKDL solver
    # outlives a chain that is gone, with wrong answers (station-gui-testing.md s4).
    solver = kdl.ChainFkSolverPos_recursive(chain)
    q = kdl.JntArray(chain.getNrOfJoints())
    frame = kdl.Frame()
    out = np.empty((len(q_rows), 3, 3))
    for k, row in enumerate(q_rows):
        for i, v in enumerate(row):
            q[i] = float(v)
        solver.JntToCart(q, frame)
        out[k] = [[frame.M[i, j] for j in range(3)] for i in range(3)]
    return out


def relative_rotation_vectors(R):
    """Return each step's rotation, as a vector in the earlier frame (rad): log(R_k^T R_k+1)."""
    rel = np.einsum('kji,kjl->kil', R[:-1], R[1:])
    vee = 0.5 * np.stack([rel[:, 2, 1] - rel[:, 1, 2],
                          rel[:, 0, 2] - rel[:, 2, 0],
                          rel[:, 1, 0] - rel[:, 0, 1]], axis=1)
    s = np.linalg.norm(vee, axis=1)
    c = (np.trace(rel, axis1=1, axis2=2) - 1.0) / 2.0
    angle = np.arctan2(s, c)
    scale = np.where(s > 1e-12, angle / np.maximum(s, 1e-12), 1.0)
    return vee * scale[:, None]


def joints_on(grid, sent, names):
    """Return the sent joint angles at each grid time (held at the ends), in `names` order."""
    data, have = sent['data'], sent['names']
    missing = [n for n in names if n not in have]
    if missing:
        raise RunError(f'{SENT_FILE} has no {missing}; it has {have}')
    if len(data) < 2:
        raise RunError(f'{SENT_FILE} has {len(data)} rows: was the arm on?')
    t = data[:, 0]
    return np.stack([np.interp(grid, t, data[:, 1 + have.index(n)]) for n in names],
                    axis=1)


def told_turn_speed(grid, sent, chain, names):
    """Return the link's turn speed (rad/s) the joints told, at each grid time."""
    R = rotations(chain, joints_on(grid, sent, names))
    step = np.linalg.norm(relative_rotation_vectors(R), axis=1) / np.diff(grid)
    return np.concatenate([step, step[-1:]])


def smooth(x, seconds, step=STEP_S):
    """Return `x` averaged over `seconds`, centred."""
    n = max(1, int(round(seconds / step)))
    return np.convolve(x, np.ones(n) / n, mode='same')


def peaks(x, seconds=NOW_S, step=STEP_S):
    """Return the highest over `seconds` to each sample, looking back only."""
    n = max(1, int(round(seconds / step)))
    padded = np.concatenate([np.full(n - 1, -np.inf), np.asarray(x, float)])
    return np.lib.stride_tricks.sliding_window_view(padded, n).max(axis=1)


def best_lag(measured, told, step=STEP_S, max_lag=MAX_LAG_S):
    """Return the lag (s, >= 0) by which `measured` best trails `told`, and that correlation."""
    m = measured - measured.mean()
    best = (0.0, -np.inf)
    for k in range(0, int(round(max_lag / step)) + 1):
        a, b = m[k:], told[:len(told) - k]
        if len(a) < 10 or b.std() == 0 or a.std() == 0:
            continue
        r = float(np.corrcoef(a, b)[0, 1])
        if r > best[1]:
            best = (k * step, r)
    return best


# -- the summary -------------------------------------------------------------

def analyse(run, chain, names):
    """Return the timeline and each phase's numbers."""
    imu = run['imu']
    if len(imu) < 10:
        raise RunError(f'{IMU_FILE} has {len(imu)} samples: was the sensor streaming?')
    t0, t1 = imu[0, 0], imu[-1, 0]
    grid = np.arange(t0, t1, STEP_S)
    accel = np.stack([np.interp(grid, imu[:, 0], imu[:, i]) for i in (1, 2, 3)], axis=1)
    gyro = np.stack([np.interp(grid, imu[:, 0], imu[:, i]) for i in (4, 5, 6)], axis=1)
    told = told_turn_speed(grid, run['sent'], chain, names)
    told_s = smooth(told, SMOOTH_S)

    spans = phases(run['marks'], t0, t1)
    still = np.zeros(len(grid), bool)
    for label, a, b in spans:
        if label.strip().lower().startswith('still'):
            still |= (grid >= a) & (grid < b)
    if not still.any():
        still = told_s < STILL_RAD_S
    bias = np.median(gyro[still], axis=0) if still.any() else np.zeros(3)
    measured = smooth(np.linalg.norm(gyro - bias, axis=1), SMOOTH_S)

    moving = told_s >= STILL_RAD_S
    lag, corr = (best_lag(measured, told_s) if moving.sum() > 50
                 else (0.0, float('nan')))
    k = int(round(lag / STEP_S))
    told_lagged = np.concatenate([np.full(k, told_s[0]), told_s[:len(told_s) - k]])
    mismatch = np.abs(measured - told_lagged)
    strength = np.linalg.norm(accel, axis=1)
    shake = peaks(strength)

    rows = []
    for label, a, b in spans:
        sel = (grid >= a) & (grid < b)
        if sel.sum() == 0:
            continue
        contacts = [c for c in run['contact']
                    if a <= float(c['t']) < b and c['level'] not in ('', 'NONE')]
        rows.append({
            'label': label, 'start_s': a - t0, 'seconds': b - a,
            'contact': is_contact(label),
            'accel_median': float(np.median(strength[sel])),
            'accel_peak': float(shake[sel].max()),
            'turn_measured_max': float(measured[sel].max()),
            'turn_told_max': float(told_lagged[sel].max()),
            'mismatch_p99': float(np.percentile(mismatch[sel], 99)),
            'mismatch_max': float(mismatch[sel].max()),
            'arm_contact': ', '.join(sorted({f"{c['level']} {c['joint']} {c['why']}"
                                             for c in contacts})),
        })
    return {'grid': grid - t0, 'strength': strength, 'shake': shake,
            'measured': measured, 'told': told_lagged, 'mismatch': mismatch,
            'bias': bias, 'lag': lag, 'corr': corr, 'phases': rows,
            'spans': [(label, a - t0, b - t0) for label, a, b in spans]}


def separation(rows, key):
    """Return (highest over ordinary phases, lowest contact-phase peak), None where none."""
    ordinary = [r[key] for r in rows if not r['contact']]
    contact = [r[key] for r in rows if r['contact']]
    return (max(ordinary) if ordinary else None, min(contact) if contact else None)


def report(result, link):
    """Return the lines to print."""
    out = [f"turn speed of {link}: the head trails its command by {result['lag']:.2f} s "
           f"(correlation {result['corr']:.2f}); gyro bias "
           + ' '.join(f'{math.degrees(b):+.2f}' for b in result['bias']) + ' deg/s',
           '',
           f"{'phase':<14}{'at s':>7}{'long':>7}  {'accel med':>9} {'peak':>6}  "
           f"{'turn meas':>9} {'told':>6}  {'mismatch p99':>12} {'max':>6}  arm_contact",
           f"{'':<14}{'':>7}{'s':>7}  {'m/s^2':>9} {'':>6}  {'deg/s':>9} {'':>6}  "
           f"{'deg/s':>12} {'':>6}"]
    for r in result['phases']:
        out.append(
            f"{r['label'][:13]:<14}{r['start_s']:>7.1f}{r['seconds']:>7.1f}  "
            f"{r['accel_median']:>9.2f} {r['accel_peak']:>6.2f}  "
            f"{math.degrees(r['turn_measured_max']):>9.1f} "
            f"{math.degrees(r['turn_told_max']):>6.1f}  "
            f"{math.degrees(r['mismatch_p99']):>12.1f} "
            f"{math.degrees(r['mismatch_max']):>6.1f}  {r['arm_contact'] or '-'}")
    out.append('')
    for key, name, unit, scale in (('accel_peak', 'shake (0.3 s peak)', 'm/s^2', 1.0),
                                   ('mismatch_max', 'turn mismatch', 'deg/s',
                                    math.degrees(1.0))):
        high, low = separation(result['phases'], key)
        if high is None or low is None:
            out.append(f'{name}: needs both ordinary and contact phases '
                       f'(labels starting {", ".join(CONTACT_WORDS)})')
        elif low > high:
            out.append(f'{name}: SEPARATES - ordinary at most {high * scale:.2f}, '
                       f'every contact phase reached {low * scale:.2f} {unit}')
        else:
            out.append(f'{name}: OVERLAPS - ordinary up to {high * scale:.2f}, a '
                       f'contact phase only {low * scale:.2f} {unit}')
    return out


def plot(result, path, link):
    """Write the timeline: shake, both turn speeds, and the mismatch, with the labels."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    t = result['grid']
    fig, ax = plt.subplots(3, 1, figsize=(12, 8), sharex=True)
    ax[0].plot(t, result['strength'], lw=0.6, label='|acceleration|')
    ax[0].plot(t, result['shake'], lw=1.0, label='0.3 s peak')
    ax[0].set_ylabel('m/s^2')
    ax[1].plot(t, np.degrees(result['measured']), lw=0.8, label='turn, measured')
    ax[1].plot(t, np.degrees(result['told']), lw=0.8,
               label=f"turn, told ({link}, +{result['lag']:.2f} s)")
    ax[1].set_ylabel('deg/s')
    ax[2].plot(t, np.degrees(result['mismatch']), lw=0.8, label='mismatch')
    ax[2].set_ylabel('deg/s')
    ax[2].set_xlabel('s')
    for a in ax:
        for label, t0, _ in result['spans']:
            a.axvline(t0, color='grey', lw=0.5)
        a.legend(loc='upper right', fontsize=8)
    for label, t0, _ in result['spans']:
        ax[0].text(t0, ax[0].get_ylim()[1], ' ' + label, fontsize=8, va='top')
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main(argv=None):
    """Read a run, print its phases, and say whether contact stands out."""
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    p.add_argument('run', help="imu_motion_record.py's folder")
    p.add_argument('--link', default='ee_mount',
                   help='the link the sensor is fixed to (default ee_mount, the flange)')
    p.add_argument('--plot', action='store_true', help='write RUN/analysis.png')
    args = p.parse_args(argv)
    try:
        run = load_run(args.run)
        chain, names = load_chain(args.link)
        result = analyse(run, chain, names)
    except (RunError, OSError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2
    for line in report(result, args.link):
        print(line)
    if args.plot:
        path = pathlib.Path(args.run) / 'analysis.png'
        plot(result, path, args.link)
        print(f'\nplot: {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
