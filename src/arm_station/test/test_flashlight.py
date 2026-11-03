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
                                       NOT_CONNECTED_TEXT, SCREEN_ONLY_TEXT)
from arm_station.ui.shell import ShellController

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')
DRIVER = (Path(__file__).resolve().parents[2]
          / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py')
TWIN = (Path(__file__).resolve().parents[2]
        / 'arm_gazebo' / 'scripts' / 'twin_scene.py')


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

def constants(path):
    """The module-level string and number constants in a source file."""
    found = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                found[target.id] = node.value.value
    return found


def test_the_gui_names_the_drivers_topics_and_words():
    """arm_station imports nothing from arm_hardware, so it keeps its own
    copy; read from the driver's source, not an installed copy of it. The
    driver follows the REAL light's level."""
    driver = constants(DRIVER)
    assert fl.REAL_LEVEL_TOPIC == driver['LEVEL_TOPIC']
    for name in ('STATE_TOPIC', 'ONLINE', 'OFFLINE'):
        assert getattr(fl, name) == driver[name], name


def test_the_twins_spotlight_follows_the_sliders_own_level():
    assert fl.LEVEL_TOPIC == constants(TWIN)['FLASHLIGHT_LEVEL_TOPIC']
    assert fl.LEVEL_TOPIC != fl.REAL_LEVEL_TOPIC


# --- the real light follows only the real arm (the user, 2026-11-02) --------

def real_light():
    sent = []
    return fl.RealLight(sent.append), sent


def test_nothing_goes_to_the_real_light_until_the_arm_is_known():
    light, sent = real_light()
    light.set_level(0.5)
    assert sent == []


def test_the_real_light_follows_the_slider_while_the_real_arm_is_flown():
    light, sent = real_light()
    light.set_flown(True)
    light.set_level(0.5)
    light.set_level(0.8)
    assert sent == [0.0, 0.5, 0.8]


def test_the_real_light_is_dark_while_the_screen_arm_is_flown():
    light, sent = real_light()
    light.set_flown(False)
    light.set_level(0.5)
    light.set_level(0.9)
    assert sent == [0.0]


def test_switching_arms_puts_the_real_light_out_and_back():
    light, sent = real_light()
    light.set_flown(True)
    light.set_level(0.6)
    light.set_flown(False)          # SWITCH TO SIMULATION
    light.set_level(0.3)            # moved while on the screen
    light.set_flown(True)           # SWITCH TO REAL ARM
    assert sent == [0.0, 0.6, 0.0, 0.3]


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


def test_it_says_on_the_screen_only_while_the_screen_arm_is_flown(qapp):
    control = FlashlightControl()
    control.set_real_arm(False)
    assert control.status_label.isHidden()       # no real flashlight here
    control.set_state(fl.OFFLINE)
    assert control.status_label.text() == SCREEN_ONLY_TEXT
    control.set_state(fl.ONLINE)
    assert control.status_label.text() == SCREEN_ONLY_TEXT
    control.set_real_arm(True)
    assert control.status_label.isHidden()
    control.set_state(fl.OFFLINE)
    assert control.status_label.text() == NOT_CONNECTED_TEXT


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
