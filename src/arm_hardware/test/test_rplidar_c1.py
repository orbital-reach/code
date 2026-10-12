"""
Hold up the RPLIDAR C1 driver without the lidar.

Samples are built here from the protocol's bit layout by an encoder that
shares no code with the driver's decoder, so a bit-order mistake has to be
made twice, the same way, to get through.

The serial half runs for real against FakeC1, which answers on a
pseudo-terminal the way the C1 answered on 2026-10-12 (docs/lidar.md). The
driver opens the pty's path exactly as it opens /dev/ttyUSB0. Nothing here
starts a ROS node, so nothing lands on a live graph.
"""
import importlib
import math
import os
import pathlib
import select
import sys
import threading
import time

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]

STOP, RESET, SCAN, GET_INFO, GET_HEALTH = 0x25, 0x40, 0x20, 0x50, 0x52


@pytest.fixture
def mod():
    """Import the driver module. rclpy and sensor_msgs are real."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(importlib.import_module('arm_hardware.rplidar_c1'))


def sample(start, quality, angle_deg, distance_mm):
    """Five bytes laid out as the protocol's table says, by hand."""
    a = round(angle_deg * 64)
    d = round(distance_mm * 4)
    s = 1 if start else 0
    return bytes([quality << 2 | (s ^ 1) << 1 | s,
                  (a & 0x7F) << 1 | 1,
                  (a >> 7) & 0xFF,
                  d & 0xFF,
                  (d >> 8) & 0xFF])


def revolution(count=360, distance=lambda k: 1000.0 + k, quality=15):
    """One revolution: `count` samples at whole degrees, start flag first."""
    return b''.join(sample(k == 0, quality, k * 360.0 / count, distance(k))
                    for k in range(count))


class FakeC1:
    """Answers GET_HEALTH, GET_INFO, SCAN, STOP and RESET on a pty."""

    def __init__(self, health=0, revolutions=None, spinup=0.0):
        """
        Open the pty.

        `revolutions` caps how many are sent per SCAN, and `spinup` is how
        long after SCAN the first one comes (the real C1: ~2.1 s).
        """
        self.master, self.slave = os.openpty()
        os.set_blocking(self.master, False)
        self.path = os.ttyname(self.slave)
        self.health = health
        self.cap = revolutions
        self.spinup = spinup
        self.stream_at = 0.0
        self.commands = []
        self.scanning = False
        self.sent = 0
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def write(self, data):
        """Write all of `data`, waiting for the pty to drain if it must."""
        while data and not self.closed.is_set():
            _, ready, _ = select.select([], [self.master], [], 0.05)
            if ready:
                try:
                    data = data[os.write(self.master, data):]
                except BlockingIOError:
                    pass

    def answer(self, cmd):
        """Record a request and reply as the C1 does."""
        self.commands.append(cmd)
        if cmd == GET_HEALTH:
            self.write(bytes([0xA5, 0x5A, 3, 0, 0, 0, 0x06,
                              self.health, 0, 0]))
        elif cmd == GET_INFO:
            self.write(bytes([0xA5, 0x5A, 20, 0, 0, 0, 0x04,
                              0x41, 2, 1, 18]) + bytes(range(16)))
        elif cmd == SCAN:
            self.write(bytes([0xA5, 0x5A, 0x05, 0x00, 0x00, 0x40, 0x81]))
            self.scanning, self.sent = True, 0
            self.stream_at = time.monotonic() + self.spinup
        elif cmd == STOP:
            self.scanning = False

    def run(self):
        """Serve requests, and stream revolutions while scanning."""
        pending = bytearray()
        while not self.closed.is_set():
            ready, _, _ = select.select([self.master], [], [], 0.01)
            if ready:
                try:
                    pending += os.read(self.master, 256)
                except (BlockingIOError, OSError):
                    pass
            while len(pending) >= 2:
                if pending[0] != 0xA5:
                    del pending[0]
                    continue
                self.answer(pending[1])
                del pending[:2]
            if (self.scanning and time.monotonic() >= self.stream_at
                    and (self.cap is None or self.sent < self.cap)):
                self.write(revolution())
                self.sent += 1
                time.sleep(0.02)

    def close(self):
        """Stop serving and close both ends."""
        self.closed.set()
        self.thread.join(timeout=2.0)
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def fake():
    """Provide a healthy C1 that scans until told to stop."""
    f = FakeC1()
    yield f
    f.close()


def run_in_thread(mod, path, want=3, wait_s=5.0, **limits):
    """Run one session; return (revolutions, error or None)."""
    revs, errors, stopping = [], [], threading.Event()
    clock = iter(range(10 ** 6))

    def go():
        try:
            mod.run_session(path, stopping, revs.append,
                            lambda level, text: None,
                            lambda: next(clock), **limits)
        except OSError as e:
            errors.append(e)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    end = time.monotonic() + wait_s
    while len(revs) < want and t.is_alive() and time.monotonic() < end:
        t.join(timeout=0.02)
    stopping.set()
    t.join(timeout=3.0)
    assert not t.is_alive(), 'the session did not end when told to'
    return revs, (errors[0] if errors else None)


# --- decoding -------------------------------------------------------------

def test_a_sample_decodes_to_the_documented_fields(mod):
    got = mod.decode_sample(sample(True, 47, 123.4375, 2345.25))
    assert got == (True, 47, 123.4375, 2345.25)


def test_the_largest_angle_and_distance_survive(mod):
    # 359.98 deg uses every one of angle_q6's 15 bits; distance_q2's 16 too.
    got = mod.decode_sample(sample(False, 63, 32767 / 64, 65535 / 4))
    assert got == (False, 63, 32767 / 64, 65535 / 4)


@pytest.mark.parametrize('raw', [
    bytes([0b00000011, 0x01, 0, 0, 0]),   # S and not-S both set
    bytes([0b00000000, 0x01, 0, 0, 0]),   # neither set
    bytes([0b00000001, 0x00, 0, 0, 0]),   # check bit clear
])
def test_an_out_of_step_sample_is_refused(mod, raw):
    assert mod.decode_sample(raw) is None


def test_the_scan_descriptor_the_c1_sent_parses(mod):
    # Byte for byte what this C1 answered SCAN with on 2026-10-12.
    d = bytes.fromhex('a55a0500004081')
    assert mod.parse_descriptor(d) == (5, 1, 0x81)


def test_something_that_is_not_a_descriptor_is_an_error(mod):
    with pytest.raises(mod.LidarError):
        mod.parse_descriptor(bytes.fromhex('a55b0500004081'))


# --- cutting the stream into revolutions ----------------------------------

def test_a_revolution_ends_at_the_next_start_flag(mod):
    p = mod.ScanParser()
    done = p.feed(revolution(10) + revolution(10) + sample(True, 1, 0, 5), 7)
    assert [len(r.samples) for r in done] == [10, 10]
    assert done[0].samples[3] == (108.0, 1003.0, 15)


def test_a_revolution_is_stamped_when_its_first_sample_was_read(mod):
    p = mod.ScanParser()
    assert p.feed(revolution(10), 'first') == []
    done = p.feed(revolution(10), 'second')
    done += p.feed(sample(True, 1, 0, 5), 'third')
    assert [r.stamp for r in done] == ['first', 'second']


def test_samples_before_the_first_start_flag_are_dropped(mod):
    p = mod.ScanParser()
    tail = b''.join(sample(False, 9, 300 + k, 700) for k in range(5))
    done = p.feed(tail + revolution(10) + sample(True, 1, 0, 5), 0)
    assert len(done) == 1 and len(done[0].samples) == 10


def test_byte_at_a_time_gives_the_same_revolutions(mod):
    stream = revolution(36) + revolution(36) + sample(True, 1, 0, 5)
    whole = mod.ScanParser().feed(stream, 0)
    p = mod.ScanParser()
    trickled = []
    for b in stream:
        trickled += p.feed(bytes([b]), 0)
    assert trickled == whole


def test_garbage_is_skipped_counted_and_recovered_from(mod):
    # 0x00 can never start a sample (S == not-S), so each byte is one skip.
    clean = mod.ScanParser().feed(revolution(36) + sample(True, 1, 0, 5), 0)
    p = mod.ScanParser()
    dirty = p.feed(bytes(3) + revolution(36) + sample(True, 1, 0, 5), 0)
    assert dirty == clean
    assert p.resync_bytes == 3


# --- binning into a LaserScan ---------------------------------------------

def beam_at(ranges, ros_deg):
    """Return the beam pointing `ros_deg` counter-clockwise, at 1 deg bins."""
    return ranges[round(ros_deg + 180) % 360]


def test_clockwise_lidar_angles_are_published_counter_clockwise(mod):
    samples = [(0.0, 1000.0, 5), (90.0, 2000.0, 5), (270.0, 3000.0, 5)]
    ranges, _ = mod.bin_revolution(samples, 360)
    assert beam_at(ranges, 0) == 1.0
    assert beam_at(ranges, -90) == 2.0     # the lidar's 90 is ROS's right
    assert beam_at(ranges, 90) == 3.0


def test_beam_zero_is_minus_pi_and_angle_180_lands_there(mod):
    ranges, _ = mod.bin_revolution([(180.0, 1500.0, 5)], 360)
    assert ranges[0] == 1.5
    assert sum(math.isfinite(r) for r in ranges) == 1


def test_a_bin_keeps_the_sample_nearest_its_centre(mod):
    samples = [(10.4, 1000.0, 1), (9.9, 2000.0, 2), (10.3, 3000.0, 3)]
    ranges, intensities = mod.bin_revolution(samples, 360)
    assert beam_at(ranges, -10) == 2.0
    assert beam_at(intensities, -10) == 2.0


def test_no_return_never_hides_a_real_one_and_empty_bins_are_inf(mod):
    samples = [(20.0, 0.0, 0), (20.2, 1234.0, 9), (45.0, 0.0, 0)]
    ranges, _ = mod.bin_revolution(samples, 360)
    assert beam_at(ranges, -20) == 1.234
    assert math.isinf(beam_at(ranges, -45))
    assert sum(math.isfinite(r) for r in ranges) == 1


def test_angles_just_below_360_wrap_into_the_first_bins(mod):
    ranges, _ = mod.bin_revolution([(359.9, 1000.0, 1)], 360)
    assert beam_at(ranges, 0) == 1.0


# --- the serial session, against a fake C1 on a pty ------------------------

def test_the_driver_streams_revolutions_from_a_fake_c1(mod, fake):
    revs, error = run_in_thread(mod, fake.path)
    assert error is None
    assert len(revs) >= 3
    ranges, _ = mod.bin_revolution(revs[1].samples, 360)
    # FakeC1 puts lidar angle k at 1000 + k mm.
    assert beam_at(ranges, -10) == pytest.approx(1.010)
    assert beam_at(ranges, -350) == pytest.approx(1.350)


def test_the_session_asks_in_order_and_always_stops_the_lidar(mod, fake):
    run_in_thread(mod, fake.path)
    assert fake.commands[:4] == [STOP, GET_HEALTH, GET_INFO, SCAN]
    assert fake.commands[-1] == STOP
    assert not fake.scanning


def test_a_lidar_that_goes_quiet_ends_the_session_stopped(mod):
    fake = FakeC1(revolutions=3)
    try:
        revs, error = run_in_thread(mod, fake.path, stall_s=0.3, want=99)
    finally:
        fake.close()
    assert isinstance(error, mod.LidarError)
    assert 'no revolution' in str(error)
    assert fake.commands[-1] == STOP


def test_the_motor_spin_up_is_waited_out(mod):
    # The bug this pins: the first live run counted the 2 s stall limit from
    # SCAN, the real C1 needs ~2.1 s to spin up, and it never got a scan.
    fake = FakeC1(spinup=0.6)
    try:
        revs, error = run_in_thread(mod, fake.path, stall_s=0.3, spinup_s=3.0)
    finally:
        fake.close()
    assert error is None
    assert len(revs) >= 3


def test_a_lidar_that_never_spins_up_is_given_up_on_and_stopped(mod):
    fake = FakeC1(spinup=60.0)
    try:
        revs, error = run_in_thread(mod, fake.path, stall_s=0.3,
                                    spinup_s=0.5, want=1)
    finally:
        fake.close()
    assert isinstance(error, mod.LidarError)
    assert 'no first revolution' in str(error)
    assert fake.commands[-1] == STOP


def test_an_unhealthy_lidar_is_reset_and_never_scanned(mod):
    fake = FakeC1(health=2)
    try:
        revs, error = run_in_thread(mod, fake.path, want=1, wait_s=1.0)
    finally:
        fake.close()
    assert isinstance(error, mod.LidarError)
    assert RESET in fake.commands
    assert SCAN not in fake.commands
    assert revs == []


def test_a_missing_port_is_an_oserror_so_the_node_retries_it(mod):
    # RplidarC1.serve retries on OSError and nothing else.
    with pytest.raises(OSError):
        mod.run_session('/dev/no-such-lidar', threading.Event(),
                        None, None, None)
