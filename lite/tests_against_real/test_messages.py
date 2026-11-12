"""
Station Lite's message classes against ROS's own: the same questions, the same answers.

The station's code fills in ROS messages and reads them back. In Lite the
classes come from station_lite/ros/messages.py, and what must hold is that
they behave as rclpy's do: what a field holds once set, what is refused and
how, and what a subscriber is handed. message_probes.py holds the questions;
the real classes answer them in a second process under a sourced ROS, since
the two sets of classes carry the same names and cannot share one.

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


@pytest.fixture(scope='module')
def real():
    """Return what the real classes answer, from a process with ROS sourced."""
    if not (ROS_SETUP.is_file() and OURS_SETUP.is_file()):
        pytest.skip('no ROS here to compare with')
    script = Path(__file__).with_name('dump_real_messages.py')
    run = subprocess.run(
        ['bash', '-c', f'source {ROS_SETUP} && source {OURS_SETUP} && python3 {script}'],
        capture_output=True, text=True, timeout=120,
        env={'HOME': os.environ.get('HOME', '/tmp'), 'PATH': '/usr/bin:/bin'})
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


@pytest.fixture(scope='module')
def ours():
    packages = sorted({package for package, _name, _c in message_probes.catalog()})
    modules = {package: importlib.import_module(f'{package}.msg') for package in packages}
    for package, module in modules.items():
        assert 'lite/standins' in module.__file__, (
            f'{package}.msg is not the stand-in ({module.__file__}): run this '
            'from a shell with no ROS in it, under env -i')
    # Through JSON and back, as the real answers went.
    return json.loads(json.dumps(message_probes.answers(
        modules, lambda message: message.received())))


def test_there_is_something_to_compare(real, ours):
    assert len(real['catalog']) == len(ours['catalog']) == len(message_probes.catalog())
    assert len(real['catalog']) > 50
    assert len(real['probes']) == len(ours['probes']) == len(message_probes.PROBES)
    refused = [p for p, answer in real['probes'].items()
               if isinstance(answer, dict) and 'raises' in answer]
    # The questions really do include refusals, and answers that are not.
    assert 15 < len(refused) < len(message_probes.PROBES) - 15, len(refused)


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
