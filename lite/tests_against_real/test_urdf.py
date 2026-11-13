"""
Station Lite's URDF reader against urdf_parser_py: every value the station reads.

The real parser answers from a second process under a sourced ROS (it is not
importable without one). Skipped where there is no ROS.
"""

import json
import os
from pathlib import Path
import subprocess

import pytest
from station_lite.urdf import URDF
import urdf_dump

ROS_SETUP = Path('/opt/ros/jazzy/setup.bash')


@pytest.fixture(scope='module')
def real():
    if not ROS_SETUP.is_file():
        pytest.skip('no ROS here to compare with')
    script = Path(urdf_dump.__file__)
    run = subprocess.run(
        ['bash', '-c', f'source {ROS_SETUP} && python3 {script}'],
        capture_output=True, text=True, timeout=120,
        env={'HOME': os.environ.get('HOME', '/tmp'), 'PATH': '/usr/bin:/bin'})
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


@pytest.mark.parametrize('tool', urdf_dump.TOOLS)
def test_every_value_the_station_reads_is_the_real_parsers(real, tool):
    ours = json.loads(json.dumps(urdf_dump.dump(URDF)))[tool]
    theirs = real[tool]
    assert ours['links'] == theirs['links']
    assert [j['name'] for j in ours['joints']] == [j['name'] for j in theirs['joints']]
    for mine, its in zip(ours['joints'], theirs['joints']):
        assert mine == its, mine['name']
    assert ours == theirs


def test_the_descriptions_hold_what_makes_the_comparison_worth_having(real):
    joints = [j for tool in urdf_dump.TOOLS for j in real[tool]['joints']]
    assert len(joints) == 63, len(joints)
    assert any(j['mimic'] for j in joints)
    assert any(j['limit'] for j in joints) and any(j['limit'] is None for j in joints)
    assert any(j['axis'] is None for j in joints)
    assert {j['type'] for j in joints} >= {'fixed', 'revolute'}
    shapes = [c for tool in urdf_dump.TOOLS
              for found in real[tool]['collisions'].values() for c in found]
    assert len(shapes) == 53, len(shapes)
    assert {c['shape'] for c in shapes} == {'Box'}, {c['shape'] for c in shapes}
