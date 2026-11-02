"""The flashlight's slider in the CONTROLS panel, and its lines in the log (D-056).

All offscreen. The slider is the one control in the panel that holds its
value, so most of these are about that: no relayout, release, fold or hide
puts the light out, and it never reaches /joy.
"""

import ast
from pathlib import Path

import pytest
import yaml

from arm_station import flashlight as fl
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.flashlight import (FlashlightControl, level_text,
                                       NOT_CONNECTED_TEXT)
from arm_station.ui.shell import ShellController

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')
DRIVER = (Path(__file__).resolve().parents[2]
          / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py')


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture
def panel(contract, qapp):
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    made.set_mode('CARTESIAN')
    return made


def sent(panel):
    payloads = []
    panel.joy_ready.connect(lambda axes, buttons: payloads.append((axes, buttons)))
    panel.tick()
    return payloads[-1]


# --- the two copies of the topics and words --------------------------------

def test_the_gui_names_the_drivers_topics_and_words():
    """arm_station imports nothing from arm_hardware, so it keeps its own
    copy; read from the driver's source, not an installed copy of it."""
    driver = {}
    for node in ast.parse(DRIVER.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                driver[target.id] = node.value.value
    for name in ('LEVEL_TOPIC', 'STATE_TOPIC', 'ONLINE', 'OFFLINE'):
        assert getattr(fl, name) == driver[name], name


# --- the slider -------------------------------------------------------------

def test_it_reads_off_or_a_percentage():
    assert level_text(0.0) == 'OFF'
    assert level_text(0.4) == '40%'
    assert level_text(1.0) == '100%'


def test_moving_it_asks_once_per_change_and_is_held_to_0_to_1(qapp):
    control = FlashlightControl()
    asked = []
    control.level_changed.connect(asked.append)
    control.set_level(0.5)
    control.set_level(0.5)
    control.set_level(3.0)
    control.set_level(-1.0)
    assert asked == [0.5, 1.0, 0.0]
    assert control.value_label.text() == 'OFF'


def test_it_says_not_connected_only_while_the_driver_says_so(qapp):
    control = FlashlightControl()
    assert control.status_label.isHidden()
    control.set_state(fl.OFFLINE)
    assert not control.status_label.isHidden()
    assert control.status_label.text() == NOT_CONNECTED_TEXT
    control.set_state(fl.ONLINE)
    assert control.status_label.isHidden()


# --- in the panel -----------------------------------------------------------

@pytest.mark.parametrize('mode', ['CARTESIAN', 'HEAD', 'JOINT_EDIT', 'ASSIST',
                                  'HOME', 'PARK'])
def test_it_is_in_the_panel_in_every_mode(panel, qapp, mode):
    """HOME and PARK have no sticks: the sticks zone hides, the slider stays."""
    panel.resize(1260, 350)
    panel.show()
    panel.set_mode(mode)
    qapp.processEvents()
    assert panel.flashlight.isVisible()
    panel.close()


def test_nothing_the_panel_does_to_its_sticks_puts_the_light_out(panel, qapp):
    panel.show()
    panel.flashlight.set_level(0.6)
    panel.set_mode('HEAD')
    panel.release_all()
    panel.set_collapsed(True)
    panel.set_collapsed(False)
    panel.hide()
    panel.show()
    qapp.processEvents()
    assert panel.flashlight.level == 0.6
    panel.close()


def test_it_sends_nothing_on_joy(panel):
    before = sent(panel)
    panel.flashlight.set_level(1.0)
    assert sent(panel) == before


# --- in the log -------------------------------------------------------------

def titles(strip):
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


@pytest.fixture
def shell(qapp):
    return ShellController()


def test_connected_and_not_are_logged_once_each_change(shell):
    shell.note_flashlight(fl.OFFLINE)
    shell.note_flashlight(fl.OFFLINE)        # a latched repeat
    shell.note_flashlight(fl.ONLINE)
    shell.note_flashlight(fl.ONLINE)
    shell.note_flashlight(fl.OFFLINE)
    assert titles(shell.ops_view.log_panel) == [
        'NO CONTACT WITH THE FLASHLIGHT', 'FLASHLIGHT CONNECTED',
        'NO CONTACT WITH THE FLASHLIGHT']


def test_the_slider_hears_the_driver_too(shell):
    shell.note_flashlight(fl.OFFLINE)
    assert shell.ops_view.control_panel.flashlight.state == fl.OFFLINE


def test_a_word_it_does_not_know_logs_nothing(shell):
    shell.note_flashlight('SOMETHING_ELSE')
    assert titles(shell.ops_view.log_panel) == []
