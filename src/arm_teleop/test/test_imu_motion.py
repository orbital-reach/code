"""
scripts/imu_motion_record.py and imu_motion_analyze.py (D-067), with no arm.

The recorder only listens; the analysis turns the joints the arm was told
into the head's turn speed, through the same URDF chain teleop uses, and
compares it with the BNO055's. Here the sensor's readings are made from the
chain itself, mounted at an arbitrary angle, trailing its command and with
a push in them, so the analysis has to find each of those again.
"""
import importlib
import math
import pathlib
import sys

import numpy as np
import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
analyze = importlib.import_module('imu_motion_analyze')
record = importlib.import_module('imu_motion_record')

STEP = analyze.STEP_S


def test_the_scripts_are_the_repos():
    assert pathlib.Path(analyze.__file__).resolve() == SCRIPTS / 'imu_motion_analyze.py'
    assert pathlib.Path(record.__file__).resolve() == SCRIPTS / 'imu_motion_record.py'


@pytest.fixture(scope='module')
def chain():
    # Kept referenced for the module: a PyKDL solver outlives its chain badly.
    return analyze.load_chain('ee_mount')


def sent_from(t, q, names):
    return {'names': list(names), 'data': np.column_stack([t, q])}


def swing(t, joint, amp=0.5, hz=0.25, pose=(0.3, -0.4, 0.6, -0.2, 0.5, 0.1)):
    q = np.tile(np.array(pose), (len(t), 1))
    q[:, joint] = pose[joint] + amp * np.sin(2 * math.pi * hz * t)
    rate = amp * 2 * math.pi * hz * np.cos(2 * math.pi * hz * t)
    return q, rate


@pytest.mark.parametrize('joint', [0, 1, 4])
def test_one_joint_turns_the_head_exactly_as_fast_as_itself(chain, joint):
    """A single joint turning: every link past it turns at that joint's rate, whatever the pose."""
    c, names = chain
    t = np.arange(0.0, 4.0, STEP)
    q, rate = swing(t, joint)
    told = analyze.told_turn_speed(t, sent_from(t, q, names), c, names)
    inner = slice(5, -5)
    assert np.max(np.abs(told[inner] - np.abs(rate[inner]))) < 0.01, \
        np.max(np.abs(told[inner] - np.abs(rate[inner])))


def test_the_lag_by_which_the_head_trails_is_found():
    t = np.arange(0.0, 10.0, STEP)
    told = np.abs(np.sin(2 * math.pi * 0.3 * t))
    measured = np.concatenate([np.zeros(15), told[:-15]]) + 0.01 * np.cos(7 * t)
    lag, corr = analyze.best_lag(measured, told)
    assert lag == pytest.approx(0.15, abs=STEP / 2) and corr > 0.95


def test_phases_run_from_each_label_to_the_next():
    spans = analyze.phases([(12.0, 'drive'), (10.0, 'still'), (15.0, 'push head')], 8.0, 20.0)
    assert spans == [('unlabelled', 8.0, 10.0), ('still', 10.0, 12.0),
                     ('drive', 12.0, 15.0), ('push head', 15.0, 20.0)]
    assert analyze.is_contact('push head') and analyze.is_contact('Bump wall')
    assert not analyze.is_contact('drive fast') and not analyze.is_contact('still')


def make_run(path, chain, lag_s=0.15, bias=(0.02, -0.01, 0.015), push=True):
    """
    Write a recording as the recorder would: still, then joint 1 swinging, then a push.

    The sensor is turned by a fixed rotation on the link, its turn rates are
    the chain's own, lagged, with a bias and noise, and the push is a jolt of
    turn and acceleration with the arm told to stay put.
    """
    c, names = chain
    rng = np.random.default_rng(3)
    t = np.arange(0.0, 14.0, STEP) + 1000.0
    q, _ = swing(t - 1000.0, 0, amp=0.6, hz=0.3)
    q[t < 1002.0] = q[t >= 1002.0][0]          # still for the first 2 s
    q[t >= 1010.0] = q[t >= 1010.0][0]         # and still from 10 s
    R = analyze.rotations(c, q)
    body = analyze.relative_rotation_vectors(R) / STEP
    body = np.vstack([body, body[-1:]])
    k = int(round(lag_s / STEP))
    body = np.vstack([np.zeros((k, 3)), body[:-k]])
    angle = 0.7
    mount = np.array([[1, 0, 0], [0, math.cos(angle), -math.sin(angle)],
                      [0, math.sin(angle), math.cos(angle)]]) @ \
        np.array([[math.cos(1.1), 0, math.sin(1.1)], [0, 1, 0],
                  [-math.sin(1.1), 0, math.cos(1.1)]])
    gyro = body @ mount.T + np.array(bias) + rng.normal(0, 0.003, (len(t), 3))
    accel = rng.normal(0, 0.05, (len(t), 3))
    if push:
        jolt = (t >= 1011.0) & (t < 1011.2)
        gyro[jolt] += [0.0, 0.6, 0.0]
        accel[jolt] += [2.5, 0.0, 1.0]
    cal = np.tile([0, 3, 3], (len(t), 1))
    imu = record.Table(path / analyze.IMU_FILE, analyze.IMU_COLUMNS)
    imu.write(np.column_stack([t, accel, gyro, cal]).tolist())
    imu.close()
    sent = record.Table(path / analyze.SENT_FILE)
    sent.write(np.column_stack([t[::4], q[::4]]).tolist(), ['t'] + list(names))
    sent.close()
    measured = record.Table(path / analyze.MEASURED_FILE)
    measured.close(['t'] + list(names))
    contact = record.Table(path / analyze.CONTACT_FILE, analyze.CONTACT_COLUMNS)
    contact.write([[1011.05, 'CONTACT', 'joint2', 'rest', 0.0, 0.07]])
    contact.close()
    marks = record.Table(path / analyze.MARKS_FILE, analyze.MARK_COLUMNS)
    marks.write([[1000.0, 'still'], [1002.0, 'drive'], [1010.0, 'still again']]
                + ([[1010.9, 'push head']] if push else []))
    marks.close()
    return path


def by_label(result):
    return {r['label']: r for r in result['phases']}


def test_a_push_stands_out_from_driving_whichever_way_the_sensor_faces(tmp_path, chain):
    run = analyze.load_run(make_run(tmp_path, chain))
    result = analyze.analyse(run, *chain)
    assert result['lag'] == pytest.approx(0.15, abs=0.03)
    assert np.allclose(result['bias'], [0.02, -0.01, 0.015], atol=0.003)
    rows = by_label(result)
    # The bias is taken out: still, the head reads as still (it is 1.5 deg/s).
    assert rows['still']['turn_measured_max'] < math.radians(0.5)
    assert rows['push head']['contact'] and not rows['drive']['contact']
    assert rows['drive']['turn_told_max'] == pytest.approx(0.6 * 2 * math.pi * 0.3, rel=0.05)
    assert rows['push head']['mismatch_max'] > 3 * rows['drive']['mismatch_max']
    assert rows['push head']['accel_peak'] > 3 * rows['drive']['accel_peak']
    assert 'CONTACT joint2 rest' in rows['push head']['arm_contact']
    lines = analyze.report(result, 'ee_mount')
    assert any(line.startswith('shake (0.3 s peak): SEPARATES') for line in lines), lines
    assert any(line.startswith('turn mismatch: SEPARATES') for line in lines), lines


def test_with_no_contact_phase_it_says_what_is_missing(tmp_path, chain):
    result = analyze.analyse(analyze.load_run(make_run(tmp_path, chain, push=False)), *chain)
    lines = analyze.report(result, 'ee_mount')
    assert any('needs both ordinary and contact phases' in line for line in lines), lines


def test_the_plot_is_written(tmp_path, chain):
    run_dir = make_run(tmp_path, chain)
    result = analyze.analyse(analyze.load_run(run_dir), *chain)
    analyze.plot(result, run_dir / 'analysis.png', 'ee_mount')
    assert (run_dir / 'analysis.png').stat().st_size > 10000


def test_a_message_of_samples_is_spaced_back_from_its_stamp():
    from arm_interfaces.msg import ImuSamples
    msg = ImuSamples(sample_s=0.01, accel_x=[1.0, 2.0, 3.0], accel_y=[0.0] * 3,
                     accel_z=[0.0] * 3, turn_x=[0.1] * 3, turn_y=[0.0] * 3,
                     turn_z=[0.0] * 3, calibration_system=1, calibration_gyro=3,
                     calibration_accel=2)
    msg.header.stamp.sec, msg.header.stamp.nanosec = 100, 500_000_000
    rows = record.imu_rows(msg)
    assert [r[0] for r in rows] == pytest.approx([100.48, 100.49, 100.5])
    assert [r[1] for r in rows] == [1.0, 2.0, 3.0] and rows[0][-3:] == [1, 3, 2]


def test_a_joint_row_follows_the_first_messages_names():
    from sensor_msgs.msg import JointState
    msg = JointState(name=['joint2', 'joint1'], position=[0.2, 0.1])
    msg.header.stamp.sec = 7
    row = record.joint_row(msg, ['joint1', 'joint2', 'joint3'])
    assert row[:3] == [7.0, 0.1, 0.2] and math.isnan(row[3])


def test_the_recorder_only_listens():
    text = (SCRIPTS / 'imu_motion_record.py').read_text()
    assert 'create_publisher' not in text and '.publish(' not in text
    assert text.count('create_subscription(') == 4


def test_an_existing_folder_is_refused(tmp_path):
    assert record.main([str(tmp_path)]) == 2
