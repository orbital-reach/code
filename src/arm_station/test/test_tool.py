"""
Hold up the station's saved tool (D-030): one word, three readers.

arm_power writes it; scripts/station_env.sh reads it before ros.env; and
arm_stack.sh's tool_args turns it into description args. The three lists of
tools are held together here, so a fourth tool cannot reach one and not the
others.
"""
import re
from pathlib import Path

import pytest

from arm_station.power import tool as tools

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'


def test_a_saved_tool_reads_back(tmp_path):
    path = tools.save_tool('lidar', config_home=str(tmp_path))
    assert path == tmp_path / 'arm_station' / 'tool'
    assert tools.read_tool(config_home=str(tmp_path)) == 'lidar'
    assert path.read_text(encoding='utf-8') == 'lidar\n'


def test_saving_leaves_no_half_written_file(tmp_path):
    tools.save_tool('none', config_home=str(tmp_path))
    assert [p.name for p in (tmp_path / 'arm_station').iterdir()] == ['tool']


def test_a_tool_the_station_does_not_know_is_refused(tmp_path):
    with pytest.raises(ValueError):
        tools.save_tool('chainsaw', config_home=str(tmp_path))
    assert not tools.tool_file(str(tmp_path)).exists()


def test_a_word_on_disk_the_station_does_not_know_is_not_believed(tmp_path):
    path = tools.tool_file(str(tmp_path))
    path.parent.mkdir(parents=True)
    path.write_text('chainsaw\n', encoding='utf-8')
    assert tools.read_tool(config_home=str(tmp_path)) is None


def test_no_saved_tool_is_none(tmp_path):
    assert tools.read_tool(config_home=str(tmp_path)) is None


def test_station_env_believes_exactly_these_tools():
    text = (SCRIPTS / 'station_env.sh').read_text(encoding='utf-8')
    (case,) = re.findall(r'^\s*([a-z_|]+)\) export ARM_END_EFFECTOR=', text, re.M)
    assert set(case.split('|')) == set(tools.TOOLS)
    assert 'arm_station/tool"' in text


def test_arm_stack_builds_exactly_these_tools():
    text = (SCRIPTS / 'arm_stack.sh').read_text(encoding='utf-8')
    body = text[text.index('tool_args() {'):text.index('\n}\n', text.index('tool_args() {'))]
    words = set()
    for pattern in re.findall(r'^\s*([a-z_|]+)\) TOOL_ARGS=', body, re.M):
        words |= set(pattern.split('|'))
    assert words == set(tools.TOOLS)
