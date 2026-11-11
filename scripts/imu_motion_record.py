#!/usr/bin/env python3
"""
Record the BNO055 on the arm beside what the arm was told, for collision detection.

    python3 scripts/imu_motion_record.py OUT_DIR

LISTENS ONLY: it publishes nothing and moves nothing. Fly the real arm from
the station meanwhile, and type a label and Enter each time you start
something new; a label stands until the next:

    still        the arm left alone (sets the gyro's bias; start with it)
    drive        ordinary flying; any label not starting with the words below
    push ...     a hand on the head, a bump into something: any label starting
    bump ...     push, bump, hit, knock or touch is a contact phase

Ctrl-C ends it. Then:

    python3 scripts/imu_motion_analyze.py OUT_DIR --plot

OUT_DIR, which must not exist yet, gets:

    imu.csv              t, ax ay az (m/s^2, gravity out), gx gy gz (rad/s), and
                         the chip's calibration: /station/imu, each sample's time
                         from its message's stamp and the board's 10 ms step
    joints_sent.csv      t, one column a joint (rad): /joint_states, what the
                         bridge sent while the arm moves, read at rest (D-066)
    joints_measured.csv  the same from /mycobot/measured_joint_states: read from
                         the arm, at rest only
    contact.csv          t, level, joint, why, current, gap: /arm/contact
                         (D-036, D-066), at each change
    marks.csv            t, label: what you typed
    meta.json            when, the ROS domain, the counts

Run on the station host with ROS, install/ and scripts/station_env.sh
sourced, the station flying the real arm and the flashlight's board, with
the sensor, on the Jetson. docs/flashlight.md s12, "Collision detection".
"""
import argparse
import csv
import json
import os
import pathlib
import signal
import sys
import threading
import time

from imu_motion_analyze import (CONTACT_COLUMNS, CONTACT_FILE, IMU_COLUMNS,
                                IMU_FILE, MARK_COLUMNS, MARKS_FILE,
                                MEASURED_FILE, META_FILE, SENT_FILE)

IMU_TOPIC = '/station/imu'                       # flashlight_driver's
SENT_TOPIC = '/joint_states'
MEASURED_TOPIC = '/mycobot/measured_joint_states'   # mycobot_bridge's
CONTACT_TOPIC = '/arm/contact'                   # mycobot_bridge's
SAY_EVERY_S = 5.0


def stamp_s(stamp):
    """Return a ROS stamp in seconds."""
    return stamp.sec + stamp.nanosec * 1e-9


def imu_rows(msg):
    """Return one imu.csv row a sample: the message's stamp is its newest's time."""
    newest = stamp_s(msg.header.stamp)
    n = len(msg.accel_x)
    cal = (msg.calibration_system, msg.calibration_gyro, msg.calibration_accel)
    return [[newest - (n - 1 - i) * msg.sample_s,
             msg.accel_x[i], msg.accel_y[i], msg.accel_z[i],
             msg.turn_x[i], msg.turn_y[i], msg.turn_z[i], *cal]
            for i in range(n)]


def joint_row(msg, names):
    """Return a row of the message's positions in `names` order, NaN where missing."""
    have = dict(zip(msg.name, msg.position))
    return [stamp_s(msg.header.stamp)] + [have.get(n, float('nan')) for n in names]


class Table:
    """One CSV file, its header written with its first rows."""

    def __init__(self, path, columns=None):
        """Name the file; `columns` now, or with the first rows (a joint table's)."""
        self.path = path
        self.columns = columns
        self.f = None
        self.writer = None
        self.rows = 0

    def write(self, rows, columns=None):
        """Write rows, and the header first if this is the first time."""
        if self.f is None:
            self.columns = self.columns or columns
            self.f = open(self.path, 'w', newline='')
            self.writer = csv.writer(self.f)
            self.writer.writerow(self.columns)
        self.writer.writerows(rows)
        self.rows += len(rows)

    def close(self, columns=None):
        """Close the file, writing just the header if nothing came."""
        if self.f is None:              # nothing came: still write the header
            self.write([], columns)
        self.f.close()


def main(argv=None):
    """Record until Ctrl-C."""
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    p.add_argument('out', help='a new folder for the files')
    args = p.parse_args(argv)
    out = pathlib.Path(args.out).expanduser()
    if out.exists():
        print(f'REFUSED: {out} exists; give a new folder', file=sys.stderr)
        return 2

    import rclpy
    from rclpy.qos import (DurabilityPolicy, qos_profile_sensor_data, QoSProfile,
                           ReliabilityPolicy)
    from rclpy.signals import SignalHandlerOptions
    from sensor_msgs.msg import JointState
    try:
        from arm_interfaces.msg import ArmContact, ImuSamples
    except ImportError:
        print('ERROR: this arm_interfaces has no ImuSamples (D-067): build it',
              file=sys.stderr)
        return 3

    out.mkdir(parents=True)
    imu = Table(out / IMU_FILE, IMU_COLUMNS)
    sent = Table(out / SENT_FILE)
    measured = Table(out / MEASURED_FILE)
    contact = Table(out / CONTACT_FILE, CONTACT_COLUMNS)
    marks = Table(out / MARKS_FILE, MARK_COLUMNS)
    names = {}

    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node('imu_motion_record')
    lock = threading.Lock()

    def on_imu(msg):
        with lock:
            imu.write(imu_rows(msg))

    def joints(table, key):
        def on(msg):
            with lock:
                if key not in names:
                    names[key] = list(msg.name)
                table.write([joint_row(msg, names[key])], ['t'] + names[key])
        return on

    def on_contact(msg):
        with lock:
            contact.write([[time.time(), msg.level, msg.joint, msg.why,
                            msg.current, msg.gap]])

    node.create_subscription(ImuSamples, IMU_TOPIC, on_imu, 50)
    node.create_subscription(JointState, SENT_TOPIC, joints(sent, 'sent'),
                             qos_profile_sensor_data)
    node.create_subscription(JointState, MEASURED_TOPIC,
                             joints(measured, 'measured'), qos_profile_sensor_data)
    node.create_subscription(
        ArmContact, CONTACT_TOPIC, on_contact,
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                   reliability=ReliabilityPolicy.RELIABLE))

    stopping = []
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))

    def read_labels():
        for line in sys.stdin:
            label = line.strip().replace(',', ' ') or 'mark'
            with lock:
                marks.write([[time.time(), label]])
            print(f'  -> {label}', flush=True)

    threading.Thread(target=read_labels, daemon=True).start()
    started = time.time()
    print(f'recording into {out} on ROS domain {os.environ.get("ROS_DOMAIN_ID", "0")}; '
          'type a label and Enter (start with "still"); Ctrl-C to end', flush=True)
    next_say = time.monotonic() + SAY_EVERY_S
    try:
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
            if time.monotonic() >= next_say:
                next_say += SAY_EVERY_S
                with lock:
                    print(f'  imu {imu.rows}, sent {sent.rows}, measured '
                          f'{measured.rows}, contact {contact.rows}, marks '
                          f'{marks.rows}', flush=True)
                    if imu.rows == 0:
                        print('  NO IMU SAMPLES YET: is the station flying the real '
                              'arm, with the board and its sensor on the Jetson?',
                              flush=True)
    finally:
        with lock:
            for key, table in (('sent', sent), ('measured', measured)):
                table.close(['t'] + names.get(key, []))
            for table in (imu, contact, marks):
                table.close()
            meta = {'started': started, 'ended': time.time(),
                    'ros_domain_id': os.environ.get('ROS_DOMAIN_ID', '0'),
                    'topics': [IMU_TOPIC, SENT_TOPIC, MEASURED_TOPIC, CONTACT_TOPIC],
                    'rows': {'imu': imu.rows, 'sent': sent.rows,
                             'measured': measured.rows, 'contact': contact.rows,
                             'marks': marks.rows}}
            (out / META_FILE).write_text(json.dumps(meta, indent=1))
        node.destroy_node()
        rclpy.try_shutdown()
    print(f'saved {out}: {meta["rows"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
