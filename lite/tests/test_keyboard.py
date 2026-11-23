"""
Lite's keyboard: the station's keys, each meaning what the arm's mode makes it, and never typing.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLineEdit, QPushButton, QWidget

from station_lite import keyboard


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def contract():
    from arm_station.control.contract import JoyContract
    return JoyContract.load()


class Panel:
    """What KeyboardInput calls on the CONTROLS panel."""

    def __init__(self, mode):
        self.mode, self.driven, self.pressed = mode, [], []

    def drive_axes(self, values):
        self.driven.append(dict(values))

    def press(self, semantic):
        self.pressed.append(semantic)


def test_the_keys_are_the_stations():
    """arm_teleop's keyboard_teleop.py, the keys the mission texts name."""
    teleop = pytest.importorskip('arm_teleop.keyboard_teleop')
    assert keyboard.KEY_AXES == teleop.AXIS_KEYS
    assert keyboard.KEY_BUTTONS == teleop.BUTTON_KEYS
    assert not set(keyboard.LITE_BUTTONS) & (set(teleop.AXIS_KEYS) | set(teleop.BUTTON_KEYS))


def test_lites_own_keys_are_the_waypoint_buttons(contract):
    assert contract.button_index('assist_prev') == keyboard.LITE_BUTTONS['z']
    assert contract.button_index('assist_next') == keyboard.LITE_BUTTONS['x']


def test_every_key_has_a_qt_key():
    chars = set(keyboard.KEY_AXES) | set(keyboard.KEY_BUTTONS) | set(keyboard.LITE_BUTTONS)
    assert chars <= set(keyboard.QT_KEYS.values())


@pytest.mark.parametrize('mode, semantic', [('ASSIST', 'assist_along'), ('HEAD', 'linear_x'),
                                            ('JOINT_EDIT', 'joint_jog')])
def test_w_means_what_axis_0_means_in_the_mode(qapp, contract, mode, semantic):
    panel = Panel(mode)
    keys = keyboard.KeyboardInput(panel, contract, QWidget())
    keys.key_down('w')
    assert panel.driven[-1][semantic] == 1.0
    keys.key_up('w')
    assert panel.driven[-1][semantic] == 0.0
    keys.close()


def test_a_held_key_is_driven_every_tick_and_a_let_go_one_once(qapp, contract):
    panel = Panel('HEAD')
    keys = keyboard.KeyboardInput(panel, contract, QWidget())
    keys.key_down('q')
    for _ in range(3):
        keys.tick()
    assert [d.get('linear_z') for d in panel.driven[-3:]] == [1.0, 1.0, 1.0]
    keys.key_up('q')
    count = len(panel.driven)
    keys.tick()
    keys.tick()
    assert len(panel.driven) == count          # nothing left to say
    keys.close()


def test_a_button_key_presses_its_contract_button(qapp, contract):
    panel = Panel('ASSIST')
    keys = keyboard.KeyboardInput(panel, contract, QWidget())
    for char in ('x', ' ', 'h', '3'):
        keys.key_down(char)
    assert panel.pressed == ['assist_next', 'halt', 'go_home', 'assisted_toggle']
    keys.close()


def test_keys_into_a_text_box_type_and_fly_nothing(qapp, contract):
    window = QWidget()
    box, button = QLineEdit(window), QPushButton('go', window)
    button.move(0, 40)
    window.show()
    window.activateWindow()
    QApplication.setActiveWindow(window)
    panel = Panel('HEAD')
    keys = keyboard.KeyboardInput(panel, contract, window)
    try:
        box.setFocus()
        qapp.processEvents()
        QTest.keyPress(window.windowHandle(), Qt.Key_W)
        assert keys.held == set() and box.text() == 'w'
        QTest.keyRelease(window.windowHandle(), Qt.Key_W)
        button.setFocus()
        qapp.processEvents()
        QTest.keyPress(window.windowHandle(), Qt.Key_W)
        assert keys.held == {'w'}
        QTest.keyRelease(window.windowHandle(), Qt.Key_W)
        assert keys.held == set()
        # SPACE is STOP, and does not also click the focused button.
        clicked = []
        button.clicked.connect(lambda: clicked.append(1))
        QTest.keyPress(window.windowHandle(), Qt.Key_Space)
        QTest.keyRelease(window.windowHandle(), Qt.Key_Space)
        assert panel.pressed == ['halt'] and clicked == []
        # F1 shows the keys over the window, and hides them.
        QTest.keyPress(window.windowHandle(), Qt.Key_F1)
        assert keys.help.isVisible() and 'STOP' in keys.help.text()
        QTest.keyPress(window.windowHandle(), Qt.Key_F1)
        assert not keys.help.isVisible()
    finally:
        keys.close()
        window.close()


def test_letting_the_window_go_lets_every_key_go(qapp, contract):
    panel = Panel('HEAD')
    keys = keyboard.KeyboardInput(panel, contract, QWidget())
    keys.key_down('w')
    keys.key_down('a')
    keys.let_go()
    assert keys.held == set()
    assert panel.driven[-1]['linear_x'] == 0.0 and panel.driven[-1]['linear_y'] == 0.0
    keys.close()
