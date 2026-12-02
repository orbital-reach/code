"""
spawner_retry.py: the spawner run again when it fails (2026-12-02).

A TOOL change's stack lost the controller manager's reply to the load of
joint_state_broadcaster, and the spawner quit with the controller loaded
and never activated. These pin what the wrapper does about that, with the
spawner and the controller manager stood in for; the run against the real
ones is in docs/station-gui-testing.md s4.
"""

import importlib.util
from pathlib import Path
import re
import stat
import sys
import xml.dom.minidom

PKG = Path(__file__).resolve().parents[1]
SCRIPT = PKG / 'scripts' / 'spawner_retry.py'
LAUNCH = PKG / 'launch' / 'control.launch.xml'
SIM_PROCS = PKG.parents[1] / 'scripts' / 'lib_sim_procs.sh'

_spec = importlib.util.spec_from_file_location('spawner_retry', SCRIPT)
sr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sr)

JSB = 'joint_state_broadcaster'
ARGS = [JSB, '--switch-timeout', '30', '--service-call-timeout', '40',
        '--ros-args', '-r', '__node:=joint_state_broadcaster_spawner']


class Log:

    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append(('info', text))

    def warning(self, text):
        self.lines.append(('warning', text))

    def error(self, text):
        self.lines.append(('error', text))


class Spawner:
    """Exits with each status in turn, and keeps every command it was given."""

    def __init__(self, *codes):
        self.codes = list(codes)
        self.cmds = []

    def __call__(self, cmd):
        self.cmds.append(cmd)
        return self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]


def go(spawner, states=lambda args: None, stopping=lambda: False):
    log = Log()
    rc = sr.main(ARGS, run=spawner, states=states, log=log,
                 sleep=lambda s: None, stopping=stopping, spawner='/x/spawner')
    return rc, log


def test_a_spawner_that_works_runs_once():
    spawner = Spawner(0)
    asked = []
    rc, log = go(spawner, states=lambda args: asked.append(args))
    assert rc == 0
    assert len(spawner.cmds) == 1
    assert asked == []
    assert log.lines == []


def test_the_spawner_gets_the_launch_arguments_unchanged():
    spawner = Spawner(0)
    go(spawner)
    assert spawner.cmds == [[sys.executable, '/x/spawner', *ARGS]]


def test_last_nights_failure_loaded_and_never_activated_runs_it_again():
    spawner = Spawner(1, 0)
    rc, log = go(spawner, states=lambda args: {JSB: 'unconfigured'})
    assert rc == 0
    assert len(spawner.cmds) == 2
    assert spawner.cmds[0] == spawner.cmds[1]
    (level, text), = log.lines
    assert level == 'warning'
    assert 'joint_state_broadcaster unconfigured' in text
    assert '(2 of 3)' in text


def test_a_failed_run_with_the_controller_active_already_is_done():
    # Measured: a spawner run against an active controller exits 1,
    # "Failed to configure controller", and leaves it active.
    spawner = Spawner(1, 1, 1)
    rc, log = go(spawner, states=lambda args: {JSB: 'active'})
    assert rc == 0
    assert len(spawner.cmds) == 1
    assert log.lines == [('info', f'spawner for {JSB}: they are active already, done')]


def test_every_controller_named_must_be_up_before_it_stops():
    args = ['a', 'b', '--switch-timeout', '30']
    spawner = Spawner(1, 0)
    log = Log()
    rc = sr.main(args, run=spawner, states=lambda a: {'a': 'active', 'b': 'inactive'},
                 log=log, sleep=lambda s: None, spawner='/x/spawner')
    assert rc == 0
    assert len(spawner.cmds) == 2


def test_no_answer_from_the_controller_manager_runs_it_again():
    spawner = Spawner(1, 0)
    rc, log = go(spawner, states=lambda args: None)
    assert rc == 0
    assert len(spawner.cmds) == 2
    assert 'no answer from the controller manager' in log.lines[0][1]


def test_it_gives_up_after_three_runs_with_the_last_status():
    spawner = Spawner(1, 1, 2)
    rc, log = go(spawner, states=lambda args: {JSB: 'unconfigured'})
    assert rc == 2
    assert len(spawner.cmds) == sr.ATTEMPTS == 3
    assert [level for level, _ in log.lines] == ['warning', 'warning', 'error']
    assert 'failed 3 times (exit 2)' in log.lines[-1][1]


def test_a_launch_stopping_it_never_starts_another_spawner():
    spawner = Spawner(1, 0)
    rc, log = go(spawner, states=lambda args: {JSB: 'unconfigured'},
                 stopping=lambda: True)
    assert rc == 1
    assert len(spawner.cmds) == 1


def test_stopped_during_the_pause_it_starts_no_other():
    spawner = Spawner(1, 0)
    stops = iter([False, True])
    rc, _ = go(spawner, states=lambda args: {JSB: 'unconfigured'},
               stopping=lambda: next(stops))
    assert rc == 1
    assert len(spawner.cmds) == 1


def test_the_state_wanted_follows_the_spawners_own_flags():
    assert sr.wanted(ARGS) == ([JSB], 'active')
    assert sr.wanted(['a', 'b', '--inactive']) == (['a', 'b'], 'inactive')
    assert sr.wanted(['a', '--load-only']) == (['a'], 'unconfigured')
    assert sr.wanted(['--switch-timeout', '30']) == ([], None)


def test_with_no_controller_named_any_failure_runs_it_again():
    args = ['--switch-timeout', '30']
    spawner = Spawner(1, 0)
    asked = []
    log = Log()
    rc = sr.main(args, run=spawner, states=lambda a: asked.append(a) or {},
                 log=log, sleep=lambda s: None, spawner='/x/spawner')
    assert rc == 0
    assert len(spawner.cmds) == 2
    assert asked == []


def test_the_controller_manager_is_found_as_the_spawner_finds_it():
    assert sr.manager_name(ARGS) == '/controller_manager'
    assert sr.manager_name([JSB, '-c', 'cm']) == '/cm'
    assert sr.manager_name([JSB, '--controller-manager', '/x/cm']) == '/x/cm'
    assert sr.manager_name([JSB], '/arm') == '/arm/controller_manager'


def test_a_stop_signal_is_passed_on_to_the_spawner():
    class Child:
        sent = []

        def poll(self):
            return None

        def send_signal(self, signum):
            self.sent.append(signum)

    runner = sr.Runner()
    runner.child = Child()
    runner.on_signal(2, None)
    assert runner.stopping
    assert Child.sent == [2]


def test_its_log_has_the_three_levels_it_uses():
    # A plain `import rclpy` does not load rclpy.logging: the first version
    # died here, before running any spawner, and only a run of the script
    # itself showed it.
    log = sr.make_log([JSB])
    for level in ('info', 'warning', 'error'):
        assert callable(getattr(log, level))
    assert log.name == 'spawner_retry_joint_state_broadcaster'


def test_every_spawner_in_the_stack_runs_through_it():
    doc = xml.dom.minidom.parse(str(LAUNCH))
    spawners = [n for n in doc.getElementsByTagName('node')
                if 'spawner' in n.getAttribute('exec')]
    assert len(spawners) == 3
    for node in spawners:
        assert (node.getAttribute('pkg'), node.getAttribute('exec')) == \
            ('arm_bringup', 'spawner_retry.py'), node.toxml()


def test_it_is_installed_as_a_program():
    cmake = (PKG / 'CMakeLists.txt').read_text()
    assert re.search(r'install\(PROGRAMS scripts/spawner_retry\.py '
                     r'DESTINATION lib/\$\{PROJECT_NAME\}\)', cmake)
    assert SCRIPT.stat().st_mode & stat.S_IXUSR
    assert SCRIPT.read_text().startswith('#!/usr/bin/env python3\n')


def test_the_stack_teardown_finds_it_by_name():
    text = SIM_PROCS.read_text()
    pattern, = re.findall(r"^SIM_ALL_PY='(.*)'$", text, re.M)
    line = ('/usr/bin/python3 /home/u/arm_ws/install/arm_bringup/lib/arm_bringup/'
            'spawner_retry.py joint_state_broadcaster --switch-timeout 30')
    assert re.search(pattern, line)
    assert not re.search(pattern, '/usr/bin/python3 /home/u/probe/spawner_probe x')
