"""
Hold up lidar_remote: the driver on the Pi lives exactly as long as the link.

The remote script runs here, under bash, with a fake driver in place of the
real one: the same script, the same stdin, the same signals, no Pi and no
lidar. The one thing that must never happen is a lidar left spinning because
the station went away, so most of these are about stopping.
"""
import importlib
import pathlib
import re
import subprocess
import sys
import time

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]

# A stand-in driver: says it is up, and says which signal ended it.
FAKE = b"""
import signal, sys, time
def bye(sig, _):
    print('fake driver got', signal.Signals(sig).name, flush=True)
    sys.exit(0)
signal.signal(signal.SIGTERM, bye)
signal.signal(signal.SIGINT, bye)
print('fake driver up', sys.argv[1:4], flush=True)
while True:
    time.sleep(0.05)
"""
QUITTER = b'print("fake driver up and done", flush=True)\n'


@pytest.fixture
def lr():
    """Import the module under test."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(importlib.import_module('arm_lidar.lidar_remote'))


def start(lr, source, tmp_path, max_s=30):
    """Run the remote script locally; return the process."""
    script = lr.remote_script(source, 77, '/dev/fake-lidar', max_s=max_s)
    return subprocess.Popen(['bash', '-c', script], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, env={'TMPDIR': str(tmp_path),
                                            'PATH': '/usr/bin:/bin',
                                            'HOME': str(tmp_path)})


def wait_for(proc, text, timeout=10.0):
    """Read lines until one contains `text`; return everything read."""
    seen = []
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = proc.stdout.readline()
        if not line:
            break
        seen.append(line)
        if text in line:
            return ''.join(seen)
    raise AssertionError('never saw %r in:\n%s' % (text, ''.join(seen)))


def test_closing_the_link_stops_the_driver_with_sigterm(lr, tmp_path):
    proc = start(lr, FAKE, tmp_path)
    wait_for(proc, 'fake driver up')
    proc.stdin.close()                       # the station went away
    rest = proc.stdout.read()
    assert proc.wait(timeout=10) == 0
    assert 'fake driver got SIGTERM' in rest
    assert 'driver exited 0' in rest


def test_the_driver_gets_the_lidars_namespace_and_port(lr, tmp_path):
    proc = start(lr, FAKE, tmp_path)
    up = wait_for(proc, 'fake driver up')
    assert "'--ros-args', '-r', '__ns:=/lidar'" in up
    proc.stdin.close()
    proc.wait(timeout=10)


def test_a_driver_that_stops_by_itself_ends_the_script(lr, tmp_path):
    proc = start(lr, QUITTER, tmp_path)
    # The link stays open, as it would: the script must end by itself.
    out = proc.stdout.read()
    assert proc.wait(timeout=10) == 0
    assert 'fake driver up and done' in out and 'driver exited 0' in out
    proc.stdin.close()


def test_the_time_limit_stops_it_even_if_the_link_never_closes(lr, tmp_path):
    proc = start(lr, FAKE, tmp_path, max_s=1)
    rest = wait_for(proc, 'driver exited')
    assert 'fake driver got SIGINT' in rest     # timeout's own -s INT
    proc.stdin.close()
    proc.wait(timeout=10)


def test_nothing_is_written_on_the_pi(lr, tmp_path):
    proc = start(lr, FAKE, tmp_path)
    wait_for(proc, 'fake driver up')
    proc.stdin.close()
    proc.wait(timeout=10)
    assert list(tmp_path.iterdir()) == []


def test_the_ssh_command_never_prompts_and_quotes_the_script(lr):
    argv = lr.ssh_command('me', 'pi.local', "echo 'hi there'")
    assert argv[:3] == ['ssh', '-o', 'BatchMode=yes']
    assert 'me@pi.local' in argv
    assert argv[-1].startswith('bash -c ')
    assert "'\"'\"'" in argv[-1]               # shlex quoting survived


def test_the_real_driver_is_what_gets_piped(lr):
    source = lr.driver_source()
    assert b'class RplidarC1' in source and b'def run_session' in source


def test_the_runner_stops_cleanly_and_restarts_a_quitter(lr, tmp_path):
    logs = []
    script = lr.remote_script(QUITTER, 77, '/dev/fake-lidar')
    runner = lr.Runner(['bash', '-c', script], lambda lvl, txt: logs.append((lvl, txt)),
                       retry_s=0.2)
    runner.start()
    end = time.monotonic() + 10
    while time.monotonic() < end and sum('up and done' in t for _, t in logs) < 2:
        time.sleep(0.05)
    runner.stop()
    assert sum('up and done' in t for _, t in logs) >= 2   # started again
    assert any(lvl == 'warn' and 'stopped' in t for lvl, t in logs)


def test_the_runner_stop_ends_a_running_driver(lr, tmp_path):
    logs = []
    script = lr.remote_script(FAKE, 77, '/dev/fake-lidar')
    runner = lr.Runner(['bash', '-c', script], lambda lvl, txt: logs.append((lvl, txt)))
    runner.start()
    end = time.monotonic() + 10
    while time.monotonic() < end and not any('fake driver up' in t for _, t in logs):
        time.sleep(0.05)
    runner.stop()
    assert any('got SIGTERM' in t for _, t in logs)
    assert not runner.thread.is_alive()


# --- where the lidar is plugged in (docs/lidar.md s18) ----------------------

SRC = PKG.parent
ROBOT = SRC / 'arm_bringup' / 'launch' / 'robot.launch.xml'
VIEWS = PKG / 'launch' / 'lidar_views.launch.xml'


def launch_eval(quoted, **values):
    """Run a launch file's $(eval '...') text as Python, with its $(...) filled in."""
    assert quoted[0] == quoted[-1] == "'", quoted
    expression = quoted[1:-1].replace("\\'", "'")      # launch's own quoting off
    for name, value in values.items():
        expression = expression.replace(name, value)
    assert '$(' not in expression, expression
    return eval(expression)


def test_the_real_arm_takes_its_lidar_from_ARM_LIDAR_ON_and_jetson_unless_told():
    args = re.findall(r'<arg name="driver" value="\$\(eval (.*?)\)"/>', ROBOT.read_text())
    assert len(args) == 1, args
    for env, real, want in (('jetson', 'true', 'jetson'), ('pi', 'true', 'pi'),
                            ('jetson', 'false', 'sim'), ('pi', 'false', 'sim')):
        got = launch_eval(args[0], **{'$(env ARM_LIDAR_ON jetson)': env,
                                      '$(var real_arm)': real})
        assert got == want, (env, real, got)
    assert '$(env ARM_LIDAR_ON jetson)' in args[0]       # jetson when ros.env is silent


def test_lidar_remote_runs_for_jetson_and_pi_and_is_told_which():
    text = VIEWS.read_text()
    node = text[text.index('exec="lidar_remote"'):]
    node = node[:node.index('</node>')]
    cond = re.findall(r'if="\$\(eval (.*?)\)"', node)
    assert len(cond) == 1, node
    for driver, runs in (('jetson', True), ('pi', True), ('sim', False), ('none', False)):
        assert launch_eval(cond[0], **{'$(var driver)': driver}) is runs, driver
    assert '<param name="where" value="$(var driver)"/>' in node


def test_where_names_the_two_places(lr):
    assert lr.WHERE == ('jetson', 'pi')


def test_every_level_can_be_logged_in_any_order(lr, monkeypatch):
    # rclpy lets one call site log at one severity only. With one line for
    # all levels, the link's warning that no lidar was plugged in made the
    # relay's READY (an info) raise in its thread, and the driver never
    # started (2026-11-20, docs/lidar.md s19). Warn first, as that day.
    import rclpy.logging

    class Holder:
        logger = rclpy.logging.get_logger('test_lidar_remote_levels')

        def get_logger(self):
            return self.logger

    monkeypatch.setattr(lr.rclpy, 'ok', lambda: True)
    for level in ('warn', 'info', 'error', 'info', 'warn'):
        lr.LidarRemote.log(Holder(), level, 'a %s line' % level)


# Whether the lidar's scans arrive (docs/lidar.md s22). On 2026-12-04 its
# cord came out ten seconds into a scan, and the operator saw only a 3D view
# that stopped.


def test_nothing_is_said_before_the_first_scan_until_it_is_late(lr):
    watch = lr.ScanWatch(100.0)
    assert watch.news(100.0 + lr.FIRST_SCAN_S) is None
    assert watch.news(100.0 + lr.FIRST_SCAN_S + 0.1) == lr.OFFLINE


def test_scans_arriving_say_online_once(lr):
    watch = lr.ScanWatch(0.0)
    watch.seen(1.0)
    assert watch.news(1.2) == lr.ONLINE
    watch.seen(1.3)
    assert watch.news(1.5) is None


def test_scans_stopping_say_offline_and_starting_again_online(lr):
    watch = lr.ScanWatch(0.0)
    watch.seen(1.0)
    assert watch.news(1.0) == lr.ONLINE
    assert watch.news(1.0 + lr.QUIET_S) is None
    assert watch.news(1.0 + lr.QUIET_S + 0.1) == lr.OFFLINE
    assert watch.news(30.0) is None
    watch.seen(31.0)
    assert watch.news(31.0) == lr.ONLINE


def test_the_node_publishes_and_logs_each_change(lr, monkeypatch):
    import rclpy.logging

    class Holder:
        logger = rclpy.logging.get_logger('test_lidar_remote_watch')
        sent = []

        def get_logger(self):
            return self.logger

    class Pub:
        def publish(self, msg):
            Holder.sent.append(msg.data)

    holder = Holder()
    holder.state_pub = Pub()
    holder.log = lambda level, text: lr.LidarRemote.log(holder, level, text)
    holder.watch = lr.ScanWatch(0.0)
    clock = [0.5]
    monkeypatch.setattr(lr.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(lr.rclpy, 'ok', lambda: True)
    holder.watch.seen(0.5)
    for now in (0.5, 1.0, 0.5 + lr.QUIET_S + 0.5, 9.0):
        clock[0] = now
        lr.LidarRemote._watch_scans(holder)
    assert Holder.sent == [lr.ONLINE, lr.OFFLINE]
