"""
The station's CONTROLS panel wearing its keys, in every mode (key_caps.py).
"""

from PyQt5.QtCore import Qt
import pytest
from PyQt5.QtWidgets import QApplication

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui.control_panel import ControlPanel
from station_lite import key_caps


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(qapp):
    contract = JoyContract.load()
    made = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    key_caps.keep_dressed(made, contract)
    made.resize(1300, 400)
    made.show()
    return made


def caps(panel, **match):
    """{where: text} for the one control whose attributes match, in the panel's mode."""
    found = [c for c in panel.lite_caps
             if all(getattr(c.widget, k, None) == v for k, v in match.items())]
    assert len(found) == 1, (match, len(found))
    return {where: label.text() for where, label in found[0].labels}


def by_label(panel, text):
    found = [c for c in panel.lite_caps if hasattr(c.widget, 'text') and c.widget.text() == text]
    assert len(found) == 1, (text, len(found))
    return {where: label.text() for where, label in found[0].labels}


def test_manual_modes_sticks_and_sliders_wear_the_keys_that_push_them(panel):
    panel.set_mode('HEAD')
    # keyboard_teleop's keys: A D left and right, Q E up and down, W S forward and back.
    assert caps(panel, semantics=('linear_y', 'linear_z')) == \
        {'left': 'A', 'right': 'D', 'top': 'Q', 'bottom': 'E'}
    assert caps(panel, semantics=('linear_x',)) == {'top': 'W', 'bottom': 'S'}
    assert caps(panel, semantics=('head_spin',)) == {'top': 'U', 'bottom': 'O'}
    assert by_label(panel, 'STOP') == {'top_right': 'SPACE'}
    assert by_label(panel, 'Open') == {'top_right': 'R'}
    assert by_label(panel, 'Close') == {'top_right': 'V'}
    assert [by_label(panel, t)['top_right'] for t in ('Slow', 'Normal', 'Fast', 'Fastest')] \
        == ['7', '8', '9', '-']


def test_each_mode_is_dressed_again_when_the_panel_lays_it_out(panel):
    panel.set_mode('ASSIST')
    assert caps(panel, semantics=('assist_along',)) == {'top': 'W', 'bottom': 'S'}
    assert by_label(panel, '◀ Previous') == {'top_right': 'Z'}
    assert by_label(panel, 'Next ▶') == {'top_right': 'X'}
    panel.set_mode('JOINT_EDIT')
    assert caps(panel, semantics=('joint_jog',)) == {'top': 'W', 'bottom': 'S'}
    picker = [c for c in panel.lite_caps
              if getattr(getattr(c.widget, 'control', None), 'kind', None) == sch.KIND_JOINT_PICKER]
    assert [label.text() for _w, label in picker[0].labels] == ['[ ]']


def test_a_cap_sits_at_its_edge_and_lets_the_mouse_through(panel, qapp):
    panel.set_mode('HEAD')
    qapp.processEvents()
    stick = next(c for c in panel.lite_caps if c.widget.semantics == ('linear_y', 'linear_z'))
    at = {where: label.geometry().center() for where, label in stick.labels}
    middle = stick.widget.rect().center()
    assert at['left'].x() < middle.x() < at['right'].x()
    assert at['top'].y() < middle.y() < at['bottom'].y()
    for _where, label in stick.labels:
        assert label.testAttribute(Qt.WA_TransparentForMouseEvents) and label.isVisible()
