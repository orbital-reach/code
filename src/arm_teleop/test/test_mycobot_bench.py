"""
Guard the safety rules of scripts/mycobot_bench.py.

The bench is run on the arm's own desktop with a hand near the arm, often
with a joint switched off, so its rules cannot be comments: never read while
commanding, start every jog from a fresh pose, refuse to jog while a joint is
limp, and make switching a joint off or on take two deliberate presses.

These drive the REAL classes against a faked arm, headless, with no
pymycobot, no tkinter display and no serial port - the idiom
test_mycobot_probe.py uses.
"""
import importlib.util
import pathlib
import re
import sys

import pytest

BENCH = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'mycobot_bench.py'

POSE = [0.0, -30.0, -90.0, 120.0, 15.0, 40.0]
COUNTS = [2048, 2389, 1024, 683, 1877, 1593]
LIMITS = [(-163.0, 163.0), (-130.0, 130.0), (-160.0, 160.0),
          (-150.0, 150.0), (-160.0, 160.0), (-170.0, 170.0)]


@pytest.fixture(scope='module')
def bench_mod():
    """Import the script by path, since it is a script and not a module."""
    spec = importlib.util.spec_from_file_location('mycobot_bench', BENCH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['mycobot_bench'] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeArm:
    """Records every call in order. Reads answer from `pose` and `counts`."""

    def __init__(self):
        self.calls = []
        self.pose = list(POSE)
        self.counts = list(COUNTS)
        self.error = 0
        self.fail_reads = False

    def get_angles(self):
        self.calls.append(('get_angles',))
        return -1 if self.fail_reads else list(self.pose)

    def get_encoders(self):
        self.calls.append(('get_encoders',))
        return -1 if self.fail_reads else list(self.counts)

    def get_error_information(self):
        self.calls.append(('get_error_information',))
        return self.error

    def send_angles(self, angles, speed):
        self.calls.append(('send_angles', list(angles), speed))

    def release_servo(self, j):
        self.calls.append(('release_servo', j))

    def focus_servo(self, j):
        self.calls.append(('focus_servo', j))

    def names(self):
        return [c[0] for c in self.calls]

    def sends(self):
        return [c for c in self.calls if c[0] == 'send_angles']


@pytest.fixture
def arm():
    return FakeArm()


@pytest.fixture
def bench(bench_mod, arm):
    return bench_mod.Bench(arm, [(lo + 5, hi - 5) for lo, hi in LIMITS])


def run(bench, t0, t1, joint=1, direction=0, step=0.01):
    """Tick the bench from t0 to t1 with a fixed intent."""
    t = t0
    while t < t1:
        bench.tick(t, joint, direction)
        t += step
    return t


# -- the one rule the investigation paid for ---------------------------------

def test_never_reads_while_commanding(bench, arm):
    """
    Between the first send_angles of a jog and its last, nothing is read.

    Reads stall ~530 ms while the arm moves; a read inside the jog loop would
    stall the commanding at exactly the moment the operator is steering.
    """
    run(bench, 0.0, 1.0)
    arm.calls.clear()
    run(bench, 1.0, 2.0, joint=1, direction=+1)
    names = arm.names()
    first = names.index('send_angles')
    last = len(names) - 1 - names[::-1].index('send_angles')
    between = set(names[first:last + 1]) - {'send_angles'}
    assert not between, 'read inside a jog: %s' % between
    assert len(arm.sends()) >= 15     # ~25 Hz for 1 s, less float slop


def test_every_jog_starts_from_a_fresh_pose(bench, arm):
    """
    A joint moved by a magnet or a hand between jogs is not snapped back.

    The command carries all six joints, so a remembered pose would drive
    every other joint back to where it was.
    """
    run(bench, 0.0, 0.5, direction=+1)
    run(bench, 0.5, 1.0)
    arm.pose[2] = -70.0           # joint3 pushed 20 deg while idle
    arm.calls.clear()
    run(bench, 1.0, 1.2, joint=1, direction=+1)
    assert arm.names()[0] == 'get_angles'
    assert all(s[1][2] == -70.0 for s in arm.sends())


def test_jog_moves_only_the_selected_joint_at_the_measured_speed(
        bench_mod, bench, arm):
    run(bench, 0.0, 1.0, joint=2, direction=-1)
    sends = arm.sends()
    assert all(s[2] == bench_mod.MEASURED_SPEED for s in sends)
    final = sends[-1][1]
    for j in range(6):
        if j != 1:
            assert final[j] == POSE[j]
    moved = POSE[1] - final[1]
    assert 0 < moved <= bench_mod.JOG_DEGPS * 1.0 + 0.5


def test_jog_rate_ceiling_is_the_bridges(bench_mod):
    """The operator chose today's speed; this tool may not exceed it."""
    assert bench_mod.MEASURED_SPEED == 20
    assert bench_mod.MEASURED_DEGPS == 21.0
    assert bench_mod.JOG_DEGPS <= bench_mod.MEASURED_DEGPS
    with pytest.raises(SystemExit):
        bench_mod.main(['--degps', '30'])


def test_clamp_never_jumps(bench_mod):
    """A joint already past the jog range may come back, not go further."""
    new, hit = bench_mod.clamp_step(-170.0, -1.0, -158.0, 158.0)
    assert (new, hit) == (-170.0, True)
    new, hit = bench_mod.clamp_step(-170.0, +1.0, -158.0, 158.0)
    assert (new, hit) == (-169.0, False)
    new, hit = bench_mod.clamp_step(157.5, +1.0, -158.0, 158.0)
    assert (new, hit) == (158.0, True)


# -- switching joints off ----------------------------------------------------

def test_jog_is_refused_while_any_joint_is_off(bench, arm):
    """send_angles carries all six; what it does to a limp one is unknown."""
    run(bench, 0.0, 0.2)
    bench.tick(0.2, 1, 0, [('release', 4)])
    arm.calls.clear()
    run(bench, 0.3, 1.0, joint=1, direction=+1)
    assert not arm.sends()
    assert 'OFF' in bench.jog_refusal()
    bench.tick(1.0, 1, 0, [('focus', 4)])
    run(bench, 1.1, 1.5, joint=1, direction=+1)
    assert arm.sends()


def test_a_failed_release_still_blocks_jogging(bench, arm):
    """If the call threw, the servo's state is unknown: assume limp."""
    def boom(j):
        raise RuntimeError('serial')
    arm.release_servo = boom
    bench.tick(0.0, 1, 0, [('release', 2)])
    assert 2 in bench.released
    assert bench.jog_refusal()


@pytest.mark.parametrize('joint', range(1, 7))
def test_off_needs_two_presses_for_every_joint(bench_mod, joint):
    """The operator allowed all six off (2026-10-02), each confirmed."""
    p = bench_mod.Panel()
    p.press(str(joint), 0.0)
    p.press('r', 0.1)
    assert not p.commands
    p.press('r', 0.5)
    assert p.commands == [('release', joint)]


def test_heavy_joints_warn_that_they_will_slump(bench_mod):
    p = bench_mod.Panel()
    p.press('3', 0.0)
    p.press('r', 0.1)
    assert 'SLUMP' in p.prompt
    p = bench_mod.Panel()
    p.press('1', 0.0)
    p.press('r', 0.1)
    assert 'SLUMP' not in p.prompt


def test_off_confirmation_expires(bench_mod):
    p = bench_mod.Panel()
    p.press('r', 0.0)
    p.expire(bench_mod.CONFIRM_S + 0.1)
    p.press('r', bench_mod.CONFIRM_S + 0.2)
    assert not p.commands


def test_changing_joint_cancels_the_confirmation(bench_mod):
    """R on joint 1, then 3, then R must not switch joint 3 off."""
    p = bench_mod.Panel()
    p.press('r', 0.0)
    p.press('3', 0.2)
    p.press('r', 0.4)
    assert not p.commands


def test_on_needs_two_presses(bench_mod):
    p = bench_mod.Panel()
    p.press('h', 0.0)
    assert not p.commands
    assert 'UNTESTED' in p.prompt
    p.press('h', 0.3)
    assert p.commands == [('focus', 1)]


def test_holding_r_cannot_confirm_itself(bench_mod):
    """
    X11 autorepeat sends release+press pairs; held R must stay one press.
    """
    keys, p = bench_mod.KeyFilter(), bench_mod.Panel()
    t = 0.0
    if keys.press('r', t):
        p.press('r', t)
    for _ in range(20):           # 20 autorepeat cycles, 30 ms apart
        t += 0.03
        keys.release('r', t)
        if keys.press('r', t + 0.001):
            p.press('r', t + 0.001)
        keys.poll(t + 0.002)
    assert not p.commands


def test_a_held_jog_key_survives_autorepeat_and_stops_on_release(bench_mod):
    keys, p = bench_mod.KeyFilter(), bench_mod.Panel()
    assert keys.press('Right', 0.0)
    p.press('Right', 0.0)
    for i in range(10):
        t = 0.03 * (i + 1)
        keys.release('Right', t)
        keys.press('Right', t + 0.001)
        for k in keys.poll(t + 0.002):
            p.release(k)
        assert p.direction() == +1
    keys.release('Right', 1.0)
    for k in keys.poll(1.0 + bench_mod.KEY_GAP_S):
        p.release(k)
    assert p.direction() == 0


def test_losing_focus_releases_every_key(bench_mod):
    p = bench_mod.Panel()
    p.press('Left', 0.0)
    assert p.direction() == -1
    p.lose_focus()
    assert p.direction() == 0


def test_quitting_with_a_joint_off_needs_q_twice(bench_mod):
    p = bench_mod.Panel()
    p.request_quit(0.0, {2})
    assert not p.quit
    assert 'still OFF' in p.prompt
    p.request_quit(0.5, {2})
    assert p.quit
    p = bench_mod.Panel()
    p.request_quit(0.0, set())
    assert p.quit


# -- reading ---------------------------------------------------------------

def test_failed_reads_are_counted_not_fatal(bench, arm):
    arm.fail_reads = True
    run(bench, 0.0, 1.0)
    assert bench.misses > 0
    assert bench.last is None
    arm.fail_reads = False
    run(bench, 1.0, 2.0)
    assert bench.last is not None


def test_a_failed_error_read_does_not_block_jogging(bench, arm):
    """pymycobot returns -1 for a failed read; that is not error code -1."""
    arm.error = -1
    run(bench, 0.0, 3.0)
    assert bench.jog_refusal() is None
    arm.error = 3
    run(bench, 3.0, 6.0)
    assert 'error 3' in bench.jog_refusal()


def test_change_and_spread_track_the_counts(bench, arm):
    run(bench, 0.0, 0.5)
    assert bench.baseline == COUNTS
    arm.counts[0] += 7
    run(bench, 0.5, 1.0)
    arm.counts[0] -= 9
    run(bench, 1.0, 1.5)
    assert bench.last[2][0] - bench.baseline[0] == -2
    assert bench.hi[0] - bench.lo[0] == 9


def test_rebaselines_after_motion_and_after_a_torque_change(bench_mod, bench,
                                                            arm):
    run(bench, 0.0, 0.5)
    arm.counts[1] += 100
    bench.tick(0.5, 2, 0, [('release', 2)])
    t = run(bench, 0.6, 0.6 + bench_mod.SETTLE_S + 0.2)
    assert bench.baseline[1] == COUNTS[1] + 100


def test_markers_are_logged_with_the_selected_joint(bench_mod, arm, tmp_path):
    log = bench_mod.Log(str(tmp_path / 'b.csv'), 0.0)
    b = bench_mod.Bench(arm, LIMITS, log=log)
    run(b, 0.0, 0.3, joint=3)
    b.tick(0.3, 3, 0, [('mark', 'magnet_on')])
    run(b, 0.31, 0.6, joint=3)
    log.close()
    rows = (tmp_path / 'b.csv').read_text().splitlines()
    assert rows[0].startswith('t_s,clock,event,joint,angle1')
    marks = [r for r in rows if ',magnet_on,' in r]
    assert len(marks) == 1 and marks[0].split(',')[3] == '3'
    samples = [r for r in rows[1:] if r.split(',')[2] == '']
    assert samples and samples[0].split(',')[10:16] == [str(c) for c in COUNTS]


def test_the_worker_stops_jogging_when_the_window_goes_quiet(bench_mod, arm,
                                                            monkeypatch):
    """A hung window must not leave a jog key held forever."""
    b = bench_mod.Bench(arm, LIMITS)
    link = bench_mod.Link()
    clock = {'t': 0.0}

    def tick_clock():
        clock['t'] += 0.01
        return clock['t']

    link.direction, link.stamp = +1, 0.0
    sleeps = {'n': 0}

    def fake_sleep(_):
        sleeps['n'] += 1
        if sleeps['n'] > 200:
            link.running = False
    monkeypatch.setattr(bench_mod.time, 'sleep', fake_sleep)
    bench_mod.worker(b, link, clock=tick_clock)
    send_times = [i for i, c in enumerate(arm.calls) if c[0] == 'send_angles']
    assert send_times, 'it jogged while the heartbeat was fresh'
    assert not b.jogging, 'still jogging after the heartbeat went stale'


# -- invariants against the text ---------------------------------------------

def test_only_these_calls_can_move_or_limp_the_arm():
    """
    No release_all_servos, power_off or anything else that drops the arm.

    Only send_angles (jog), release_servo/focus_servo (one joint, confirmed),
    set_fresh_mode (restored on exit) and set_color (the LED).
    """
    src = BENCH.read_text()
    called = set(re.findall(r'\bmc\.(\w+)\(', src))
    allowed_writes = {'send_angles', 'release_servo', 'focus_servo',
                      'set_fresh_mode', 'set_color'}
    reads = {c for c in called if c.startswith(('get_', 'is_'))}
    assert called - reads <= allowed_writes, called - reads - allowed_writes


def test_imports_without_pymycobot_or_a_display(bench_mod):
    """Both imports are lazy, so this file runs on any host, headless."""
    assert hasattr(bench_mod, 'main')
    assert 'pymycobot' not in sys.modules
    src = BENCH.read_text()
    assert not re.search(r'^(import|from) (tkinter|pymycobot)', src, re.M)


def test_python38_compatible_syntax():
    """It runs on the Jetson's Python 3.8: no 3.9+ annotations or merges."""
    src = BENCH.read_text()
    assert not re.search(r'\b(list|dict|tuple|set)\[', src)
    assert ' | {' not in src and '|=' not in src
