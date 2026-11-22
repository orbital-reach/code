"""The warning in the CONTROLS while the arm moves by itself.

The user, 2026-11-21: warn students "when they are homing to be careful
... make sure it is not gonna hit something as it automatically moves", and
while it goes to its rest pose the same (it goes home first), with no PIN.

It follows the mode the ARM reports, never a press: the physical panel's Go
home and the gamepad's Back reach teleop on /joy, and the station sees only
the HOME that comes back. It sits where the sticks are, beside STOP, because
above the controls it pushed STOP down while the arm went home.

All offscreen.
"""

import re
from pathlib import Path

import pytest
import yaml
from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QPalette

from arm_station.control import scheme as sch
from arm_station.control.contract import JoyContract
from arm_station.ui import control_panel as cp
from arm_station.ui.control_panel import ControlPanel
from arm_station.ui.theme import PALETTE, load_stylesheet

SRC = Path(__file__).resolve().parents[2]
TELEOP_CONTRACT = SRC / 'arm_teleop' / 'config' / 'joy_contract.yaml'
TELEOP = SRC / 'arm_teleop' / 'arm_teleop' / 'cartesian_teleop.py'

# The modes the student steers in: no warning in any of them.
STEERED = ('CARTESIAN', 'HEAD', 'JOINT_EDIT', 'ASSIST')
# test_control_panel.py's station size: the Operations window's 1280 less
# its margins, and the 350 views.py asks the splitter for.
STATION_WIDTH = 1260
STATION_HEIGHT = 350


@pytest.fixture(scope='module')
def contract():
    assert TELEOP_CONTRACT.is_file(), f'{TELEOP_CONTRACT} is missing'
    return JoyContract(yaml.safe_load(TELEOP_CONTRACT.read_text(encoding='utf-8')))


@pytest.fixture(scope='module')
def scheme(contract):
    return sch.load(sch.DEFAULT_SCHEME, contract=contract)


@pytest.fixture
def panel(contract, scheme, qapp):
    made = ControlPanel(contract, scheme)
    made.set_mode('HEAD')
    return made


def settle(qapp):
    """Three passes: one reads the OLD layout (test_control_panel.settle)."""
    for _ in range(3):
        qapp.processEvents()


@pytest.fixture
def on_screen(panel, qapp):
    """Shown at the station's size, in the station's theme."""
    panel.setStyleSheet(load_stylesheet())
    panel.resize(STATION_WIDTH, STATION_HEIGHT)
    panel.show()
    settle(qapp)
    yield panel
    panel.close()


def show_mode(panel, qapp, mode):
    panel.set_mode(mode)
    settle(qapp)


def stop_of(panel):
    stops = [w for w in panel.widgets
             if w.control.kind == sch.KIND_SWITCH and w.control.danger]
    assert len(stops) == 1, stops
    return stops[0]


# --- when it is said --------------------------------------------------------

@pytest.mark.parametrize('mode', STEERED)
def test_no_warning_while_the_student_steers(panel, mode):
    panel.set_mode(mode)
    assert panel.auto_move_label.isHidden()


@pytest.mark.parametrize('mode', ('HOME', 'PARK'))
def test_the_warning_shows_while_the_arm_goes_home_or_to_rest(panel, mode):
    assert panel.auto_move_label.isHidden()
    panel.set_mode(mode)
    assert not panel.auto_move_label.isHidden()
    assert panel.auto_move_label.text() == cp.AUTO_MOVE_WARNING


@pytest.mark.parametrize('mode', ('HOME', 'PARK'))
def test_it_goes_once_the_arm_is_back_in_the_students_hands(panel, mode):
    panel.set_mode(mode)
    panel.set_mode('HEAD')
    assert panel.auto_move_label.isHidden()


def test_a_press_alone_says_nothing_the_arms_home_does(panel):
    """GO HOME only asks; a refused or lost press moves nothing."""
    panel.press('go_home')
    assert panel.auto_move_label.isHidden()
    # And a HOME with no press here at all - the panel's or the gamepad's.
    panel.set_mode('HOME')
    assert not panel.auto_move_label.isHidden()


def test_a_panel_built_mid_home_says_it(contract, scheme, qapp):
    """A station opened while the arm goes home hears HOME first (latched)."""
    made = ControlPanel(contract, scheme)
    assert made.auto_move_label.isHidden()
    made.set_mode('HOME')
    assert not made.auto_move_label.isHidden()


# --- what it says -----------------------------------------------------------

def test_it_names_the_stop_button_the_panel_draws(scheme):
    halts = [c for c in scheme.always if c.semantic == 'halt']
    assert len(halts) == 1, halts
    assert halts[0].label in cp.AUTO_MOVE_WARNING, halts[0].label


def test_its_modes_are_the_arms_own_words_for_home_and_rest():
    """Read from teleop's source: arm_station does not import arm_teleop."""
    text = TELEOP.read_text(encoding='utf-8')
    words = {name: re.search(rf"^{name} = '(\w+)'$", text, re.M)
             for name in ('MODE_HOME', 'MODE_PARK')}
    assert all(words.values()), words
    assert set(cp.AUTO_MOVE_MODES) == {m.group(1) for m in words.values()}


# --- where it is ------------------------------------------------------------

@pytest.mark.parametrize('mode', ('HOME', 'PARK'))
def test_stop_does_not_move_while_it_shows(on_screen, qapp, mode):
    show_mode(on_screen, qapp, 'HEAD')
    stop = stop_of(on_screen)
    steering = (stop.mapTo(on_screen, QPoint(0, 0)), stop.size())
    show_mode(on_screen, qapp, mode)
    assert on_screen.auto_move_label.isVisible()
    stop = stop_of(on_screen)
    assert (stop.mapTo(on_screen, QPoint(0, 0)), stop.size()) == steering


@pytest.mark.parametrize('mode', ('HOME', 'PARK'))
def test_it_sits_beside_stop_and_nothing_scrolls(on_screen, qapp, mode):
    show_mode(on_screen, qapp, mode)
    label = on_screen.auto_move_label
    stop = stop_of(on_screen)
    top_left = label.mapTo(on_screen, QPoint(0, 0))
    stop_corner = stop.mapTo(on_screen, QPoint(0, 0))
    assert top_left.y() == stop_corner.y()
    assert top_left.x() + label.width() < stop_corner.x()
    assert not on_screen.scroll.verticalScrollBar().isVisible()
    assert not on_screen.scroll.horizontalScrollBar().isVisible()


@pytest.mark.parametrize('mode', ('HOME', 'PARK'))
def test_all_of_it_shows(on_screen, qapp, mode):
    """Its lines are all there: a height cap of 30 px cut it to one line."""
    show_mode(on_screen, qapp, mode)
    label = on_screen.auto_move_label
    assert label.heightForWidth(label.width()) <= label.height(), (
        label.heightForWidth(label.width()), label.height())


def test_folded_it_is_hidden_and_unfolded_it_is_back(on_screen, qapp):
    show_mode(on_screen, qapp, 'HOME')
    on_screen.set_collapsed(True)
    settle(qapp)
    assert not on_screen.auto_move_label.isVisible()
    on_screen.set_collapsed(False)
    settle(qapp)
    assert on_screen.auto_move_label.isVisible()


def test_it_wears_the_themes_warning_colour(on_screen, qapp):
    """The objectName and the stylesheet's rule agree, or it would be grey."""
    show_mode(on_screen, qapp, 'HOME')
    label = on_screen.auto_move_label
    assert label.objectName() == 'autoMoveWarning'
    colour = label.palette().color(QPalette.WindowText).name()
    assert colour == PALETTE['warn'].lower(), colour
