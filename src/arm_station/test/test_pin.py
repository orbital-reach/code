"""
Hold up the station's PIN (D-032): what it guards, and that it guards it.

The PIN file lives in tmp_path for every test here (XDG_CONFIG_HOME), never
the operator's own. conftest.py lets the rest of the suite past the PIN; the
tests at the bottom put the refusal back, one protected action at a time, and
check that action then does nothing at all.
"""
from pathlib import Path
import re

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import pytest
import yaml

from arm_station import pin as pins
from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.power import arm_sequence as arm
from arm_station.ui import pin_dialog, theme
from arm_station.ui.pin_dialog import CHANGE, ENTER, PinDialog, SET

TELEOP_CONTRACT = (Path(__file__).resolve().parents[2]
                   / 'arm_teleop' / 'config' / 'joy_contract.yaml')


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Every PIN read and written here goes to tmp_path."""
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    return tmp_path


# --- the PIN itself -----------------------------------------------------------

def test_no_pin_until_one_is_set():
    assert not pins.has_pin() and not pins.check_pin('ABCD')


def test_a_set_pin_checks_and_a_wrong_one_does_not():
    pins.set_pin('7Q2K')
    assert pins.check_pin('7Q2K') and not pins.check_pin('7Q2L')


def test_case_does_not_matter():
    pins.set_pin('ab12')
    assert pins.check_pin('AB12') and pins.check_pin('aB12')


@pytest.mark.parametrize('bad', ['', 'abc', 'abcde', 'ab 1', 'ab-1', 'äb12'])
def test_only_four_letters_or_digits_make_a_pin(bad):
    with pytest.raises(ValueError):
        pins.set_pin(bad)
    assert not pins.has_pin()


def test_the_pin_itself_is_never_written(config_home):
    pins.set_pin('ZZ99')
    text = pins.pin_file().read_text()
    assert 'ZZ99' not in text.upper()
    assert text.startswith('pbkdf2_sha256$')


def test_only_its_owner_can_read_it():
    path = pins.set_pin('ZZ99')
    assert path.stat().st_mode & 0o077 == 0


def test_two_settings_of_one_pin_store_different_hashes():
    first = pins.set_pin('ZZ99').read_text()
    second = pins.set_pin('ZZ99').read_text()
    assert first != second and pins.check_pin('ZZ99')


def test_a_damaged_file_is_no_pin_not_a_crash(config_home):
    pins.pin_file().parent.mkdir(parents=True)
    pins.pin_file().write_text('nonsense\n')
    assert not pins.has_pin() and not pins.check_pin('ABCD')


# --- the dialog, driven without being shown -----------------------------------

def test_the_right_pin_lets_you_through(qapp):
    pins.set_pin('AB12')
    dialog = PinDialog(ENTER, 'turn the arm off')
    dialog.current.setText('ab12')
    dialog.submit()
    assert dialog.result() == dialog.Accepted


def test_a_wrong_pin_says_so_and_stays(qapp):
    pins.set_pin('AB12')
    dialog = PinDialog(ENTER, 'turn the arm off')
    dialog.current.setText('XXXX')
    dialog.submit()
    assert dialog.result() != dialog.Accepted
    assert dialog.message.text() == pin_dialog.WRONG
    assert dialog.current.text() == ''


def test_the_dialog_says_what_it_is_for(qapp):
    dialog = PinDialog(ENTER, 'shut the station down')
    assert 'shut the station down' in dialog.prompt.text()
    assert dialog.current.echoMode() == dialog.current.Password
    assert dialog.current.maxLength() == pins.PIN_LENGTH


def test_choosing_the_first_pin_needs_it_twice(qapp):
    dialog = PinDialog(SET, 'turn the arm off')
    dialog.new.setText('AB12')
    dialog.again.setText('AB13')
    dialog.submit()
    assert dialog.message.text() == pin_dialog.MISMATCH and not pins.has_pin()
    dialog.new.setText('AB12')
    dialog.again.setText('ab12')
    dialog.submit()
    assert dialog.result() == dialog.Accepted and pins.check_pin('AB12')


def test_a_short_new_pin_is_refused(qapp):
    dialog = PinDialog(SET)
    dialog.new.setText('AB1')
    dialog.again.setText('AB1')
    dialog.submit()
    assert dialog.message.text() == pin_dialog.INVALID and not pins.has_pin()


def test_changing_the_pin_needs_the_current_one(qapp):
    pins.set_pin('AB12')
    dialog = PinDialog(CHANGE)
    dialog.current.setText('XXXX')
    dialog.new.setText('CD34')
    dialog.again.setText('CD34')
    dialog.submit()
    assert pins.check_pin('AB12') and not pins.check_pin('CD34')
    dialog.current.setText('AB12')
    dialog.new.setText('CD34')
    dialog.again.setText('CD34')
    dialog.submit()
    assert dialog.result() == dialog.Accepted
    assert pins.check_pin('CD34') and not pins.check_pin('AB12')


def test_with_no_pin_set_the_first_protected_action_asks_to_choose_one():
    assert pin_dialog.require_mode() == SET
    pins.set_pin('AB12')
    assert pin_dialog.require_mode() == ENTER


# --- the dialog, typed into the way a person does (2026-11-09) ---------------
# The tests above call submit() and never press a key, so none of them saw a
# new PIN that could not be set from the keyboard, or by clicking OK.

@pytest.fixture
def shown(qapp):
    """Show a dialog with the cursor in its first box; close it afterwards."""
    dialogs = []

    def show(dialog):
        dialogs.append(dialog)
        dialog.show()
        dialog.activateWindow()
        QApplication.setActiveWindow(dialog)
        first = dialog.current if dialog.current is not None else dialog.new
        first.setFocus()
        qapp.processEvents()
        assert QApplication.focusWidget() is first
        return dialog
    yield show
    for dialog in dialogs:
        dialog.close()


def type_and_enter(qapp, text):
    """Type `text` wherever the cursor is, then press Enter."""
    QTest.keyClicks(QApplication.focusWidget(), text)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Return)
    qapp.processEvents()


def test_enter_after_each_box_chooses_the_first_pin(qapp, shown):
    dialog = shown(PinDialog(SET))
    type_and_enter(qapp, 'cd34')
    assert QApplication.focusWidget() is dialog.again and not pins.has_pin()
    type_and_enter(qapp, 'CD34')
    assert dialog.result() == dialog.Accepted and pins.check_pin('CD34')


def test_enter_after_each_box_changes_the_pin(qapp, shown):
    pins.set_pin('AB12')
    dialog = shown(PinDialog(CHANGE))
    for pin in ('AB12', 'CD34', 'CD34'):
        type_and_enter(qapp, pin)
    assert dialog.result() == dialog.Accepted
    assert pins.check_pin('CD34') and not pins.check_pin('AB12')


def test_one_enter_is_one_submit(qapp, shown, monkeypatch):
    submits = []
    monkeypatch.setattr(PinDialog, 'submit', lambda self: submits.append(1))
    dialog = shown(PinDialog(SET))
    dialog.new.setText('CD34')
    dialog.again.setText('CD34')
    dialog.again.setFocus()
    QTest.keyClick(dialog.again, Qt.Key_Return)
    assert submits == [1]


def test_ok_before_the_second_box_points_to_it_and_keeps_the_first(qapp, shown):
    dialog = shown(PinDialog(SET))
    QTest.keyClicks(dialog.new, 'CD34')
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.message.text() == pin_dialog.AGAIN and not pins.has_pin()
    assert dialog.new.text() == 'CD34'
    assert QApplication.focusWidget() is dialog.again
    QTest.keyClicks(QApplication.focusWidget(), 'CD34')
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.result() == dialog.Accepted and pins.check_pin('CD34')


def test_two_different_new_pins_start_both_boxes_over(qapp, shown):
    dialog = shown(PinDialog(SET))
    type_and_enter(qapp, 'CD34')
    type_and_enter(qapp, 'CD35')
    assert dialog.message.text() == pin_dialog.MISMATCH and not pins.has_pin()
    assert (dialog.new.text(), dialog.again.text()) == ('', '')
    assert QApplication.focusWidget() is dialog.new
    type_and_enter(qapp, 'CD34')
    type_and_enter(qapp, 'CD34')
    assert dialog.result() == dialog.Accepted and pins.check_pin('CD34')


def test_every_pin_box_has_a_border_with_or_without_the_cursor():
    qss = theme.load_stylesheet()
    rule = re.search(r'QLineEdit#pinField\s*\{([^}]*)\}', qss)
    assert rule is not None
    assert re.search(r'border:\s*1px solid', rule.group(1)), rule.group(1)


# --- every protected action stops at a refused PIN --------------------------

@pytest.fixture
def refused(monkeypatch):
    """The PIN asked for, and not given."""
    asked = []
    monkeypatch.setattr(pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or False)
    return asked


@pytest.fixture(scope='module')
def contract():
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


def test_turn_arm_off_needs_the_pin(qapp, contract, refused, monkeypatch):
    from arm_station.ui.control_panel import ControlPanel
    panel = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    panel.set_arm_power(arm.ON)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: pytest.fail('confirmed'))
    sent = []
    panel.arm_power_requested.connect(sent.append)
    assert panel.request_arm_power() is False
    assert refused == ['turn the arm off'] and sent == []


def test_turn_arm_on_does_not_need_the_pin(qapp, contract, refused, monkeypatch):
    from arm_station.ui.control_panel import ControlPanel
    panel = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    panel.set_arm_power(arm.OFF)
    monkeypatch.setattr(panel, '_confirm_arm_power', lambda on: True)
    assert panel.request_arm_power() is True
    assert refused == []


def test_shut_down_needs_the_pin(qapp, contract, refused, monkeypatch):
    from arm_station.ui.shell import ShellController
    shell = ShellController(contract=contract,
                            scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    shell.set_ready(True)
    monkeypatch.setattr(shell.shutdown, 'can_start', lambda: True)
    monkeypatch.setattr(shell, '_confirm_shutdown', lambda plan: pytest.fail('confirmed'))
    assert shell.request_shutdown() is False
    assert refused == ['shut the station down']


def test_switch_to_simulation_needs_the_pin(qapp, contract, refused):
    """It leaves the real arm where it is, not parked (D-045)."""
    from arm_station.ui.views import OpsView
    ops = OpsView(contract=contract,
                  scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    ops.set_arm_power(arm.ON)
    ops.confirm_screen = lambda to_screen: pytest.fail('confirmed')
    sent = []
    ops.control_panel.screen_requested.connect(sent.append)
    assert ops.request_screen() is False
    assert refused == ['switch to the simulation'] and sent == []


def test_switch_to_real_arm_does_not_need_the_pin(qapp, contract, refused):
    """Like TURN ARM ON: it is how every day reaches the real arm (D-039)."""
    from arm_station.ui.views import OpsView
    ops = OpsView(contract=contract,
                  scheme=sch.load(sch.DEFAULT_SCHEME, contract=contract))
    ops.set_arm_power(arm.ON_SCREEN)
    ops.confirm_screen = lambda to_screen: True
    sent = []
    ops.control_panel.screen_requested.connect(sent.append)
    assert ops.request_screen() is True
    assert refused == [] and sent == [False]


def test_changing_the_tool_needs_the_pin(qapp, refused):
    from arm_station.ui.views import OpsView
    ops = OpsView()
    ops.set_tool('flexible_gripper')
    ops.confirm_tool = lambda tool: pytest.fail('confirmed')
    sent = []
    ops.tool_requested.connect(sent.append)
    ops.tool_box.activated.emit(ops.tool_box.findData('lidar'))
    assert refused == ['change the tool on the arm'] and sent == []


def test_setting_the_rest_pose_needs_the_pin(qapp, refused):
    from arm_station.ui.views import OpsView
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_arm_connected(True)
    ops.confirm_rest = lambda name: pytest.fail('confirmed')
    sent = []
    ops.rest_set_requested.connect(lambda: sent.append(True))
    ops.rest_set_action.trigger()
    assert refused == ["set the arm's rest pose"] and sent == []


def test_setting_home_needs_the_pin(qapp, refused):
    from arm_station.ui.views import OpsView
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_arm_connected(True)
    ops.confirm_home = lambda name: pytest.fail('confirmed')
    sent = []
    ops.home_set_requested.connect(lambda: sent.append(True))
    ops.home_set_action.trigger()
    assert refused == ["set the arm's home"] and sent == []


@pytest.fixture
def missions(tmp_path):
    store = MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')
    store.save(model.Mission(id='alpha', name='Alpha', difficulty=1, visible=True,
                             steps=(model.Step(text='go'),)), new=True)
    from arm_station.ui.mission_view import MissionView
    view = MissionView(store)
    view.list_widget.setCurrentRow(0)
    return store, view


def test_a_new_mission_needs_the_pin(qapp, missions, refused):
    _, view = missions
    asked = []
    view.new_requested.connect(lambda: asked.append(True))
    view.new_action.trigger()
    assert refused == ['make a new mission'] and asked == []


def test_editing_a_mission_needs_the_pin(qapp, missions, refused):
    _, view = missions
    asked = []
    view.edit_requested.connect(asked.append)
    view.edit_action.trigger()
    assert refused == ['edit this mission'] and asked == []


def test_deleting_a_mission_needs_the_pin(qapp, missions, refused):
    store, view = missions
    view.delete_action.trigger()
    assert refused == ['delete this mission']
    assert store.load('alpha').id == 'alpha'          # still there


def test_the_options_menu_offers_to_change_the_pin(qapp, missions):
    _, view = missions
    assert view.pin_action.text() == 'Change the station PIN...'
    assert view.pin_action in view.options_menu.actions()
