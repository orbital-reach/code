"""
Station Lite's message classes against ROS's own: the same questions, the same answers.

The station's code fills in ROS messages and reads them back. In Lite the
classes come from station_lite/ros/messages.py, and what must hold is that
they behave as rclpy's do: what a field holds once set, what is refused and
how, and what a subscriber is handed. message_probes.py holds the questions;
the real classes answer them in a second process under a sourced ROS, since
the two sets of classes carry the same names and cannot share one.

Everything is asked twice: as the station runs, where rclpy checks nothing
it is given, and with ROS_PYTHON_CHECK_FIELDS=1, where it does.

Needs ROS on disk, so it is skipped anywhere but the station host.
"""

import importlib
import json
import os
from pathlib import Path
import subprocess

import message_probes
import pytest
from station_lite.ros import messages

WORKSPACE = Path(__file__).resolve().parents[2]
ROS_SETUP = Path('/opt/ros/jazzy/setup.bash')
OURS_SETUP = WORKSPACE / 'install' / 'setup.bash'


@pytest.fixture(scope='module', params=['', '1'], ids=['unchecked', 'checked'])
def checking(request):
    """ROS_PYTHON_CHECK_FIELDS, for both sides: '' as the station runs, '1' checked."""
    return request.param


@pytest.fixture(scope='module')
def real(checking):
    """Return what the real classes answer, from a process with ROS sourced."""
    if not (ROS_SETUP.is_file() and OURS_SETUP.is_file()):
        pytest.skip('no ROS here to compare with')
    script = Path(__file__).with_name('dump_real_messages.py')
    run = subprocess.run(
        ['bash', '-c', f'source {ROS_SETUP} && source {OURS_SETUP} && python3 {script}'],
        capture_output=True, text=True, timeout=120,
        env={'HOME': os.environ.get('HOME', '/tmp'), 'PATH': '/usr/bin:/bin',
             'ROS_PYTHON_CHECK_FIELDS': checking})
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


@pytest.fixture(scope='module')
def ours(checking):
    packages = sorted({package for package, _name, _c in message_probes.catalog()})
    modules = {package: importlib.import_module(f'{package}.msg') for package in packages}
    for package, module in modules.items():
        assert 'lite/standins' in module.__file__, (
            f'{package}.msg is not the stand-in ({module.__file__}): run this '
            'from a shell with no ROS in it, under env -i')
    was = messages.CHECK_FIELDS
    messages.CHECK_FIELDS = checking == '1'
    try:
        # Through JSON and back, as the real answers went.
        return json.loads(json.dumps(message_probes.answers(
            modules, lambda message: message.received())))
    finally:
        messages.CHECK_FIELDS = was


def test_there_is_something_to_compare(real, ours, checking):
    assert len(real['catalog']) == len(ours['catalog']) == len(message_probes.catalog())
    assert len(real['catalog']) > 50
    assert len(real['probes']) == len(ours['probes']) == len(message_probes.PROBES)
    refused = [p for p, answer in real['probes'].items()
               if isinstance(answer, dict) and 'raises' in answer]
    # The questions really do include refusals, and answers that are not.
    # Unchecked, rclpy refuses only what `array` and `__slots__` refuse
    # (4, measured 2026-11-13); checked, most of the "refused" questions.
    least = 15 if checking == '1' else 3
    assert least < len(refused) < len(message_probes.PROBES) - 15, len(refused)


@pytest.mark.parametrize('probe', message_probes.PROBES)
def test_a_question_gets_ross_answer(real, ours, probe):
    assert ours['probes'][probe] == real['probes'][probe]


@pytest.mark.parametrize('what', ['default', 'wired', 'types', 'constants'])
def test_every_message_matches_ross(real, ours, what):
    different = [name for name in real['catalog']
                 if ours['catalog'][name][what] != real['catalog'][name][what]]
    assert not different, (
        f'{len(different)} of {len(real["catalog"])} differ in their {what}; the first, '
        f'{different[0]}: ours {ours["catalog"][different[0]][what]!r}, '
        f'ROS {real["catalog"][different[0]][what]!r}')


def test_our_messages_are_the_ones_the_station_builds():
    """arm_interfaces' definitions here are src/arm_interfaces' own, word for word."""
    for path in sorted((WORKSPACE / 'src' / 'arm_interfaces' / 'msg').glob('*.msg')):
        copy = messages.DEFINITIONS / 'arm_interfaces' / 'msg' / path.name
        assert copy.is_file(), f'{path.name}: run lite/tools/sync_interfaces.py'
        assert copy.read_text() == path.read_text(), (
            f'{path.name} has changed: run lite/tools/sync_interfaces.py')
