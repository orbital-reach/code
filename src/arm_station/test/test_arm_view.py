"""The ARM VIEW drawer: folding sideways, and keeping its handle.

The arm view is the one panel whose usefulness changes minute to minute -
half the screen while lining a grasp up, none while reading instructions - so
it retracts against the edge it lives on rather than being closed.

It folds SIDEWAYS rather than downwards, which is why this is not the control
panel's collapse: the controls own a row and give their height back
vertically, while the arm view shares a row and has to give its width to its
neighbour.
"""

import pytest

from arm_station.ui.arm_view import TAB_WIDTH, ArmViewDrawer
from arm_station.ui.views import OpsView


@pytest.fixture
def drawer(qapp):
    return ArmViewDrawer(side='left')


# --- folding ---------------------------------------------------------------

def test_a_drawer_starts_open(drawer):
    assert drawer.retracted is False
    assert not drawer.content.isHidden()


def test_retracting_hides_the_body(drawer):
    drawer.set_retracted(True)
    assert drawer.retracted is True
    assert drawer.content.isHidden()


def test_a_retracted_drawer_is_only_a_tab(drawer):
    drawer.set_retracted(True)
    assert drawer.width() == TAB_WIDTH


def test_the_tab_survives_retracting(drawer):
    """The handle has to stay, or there is no way to pull it back out."""
    drawer.set_retracted(True)
    assert not drawer.toggle_button.isHidden()


def test_the_tab_toggles(drawer):
    drawer.toggle_button.click()
    assert drawer.retracted is True
    drawer.toggle_button.click()
    assert drawer.retracted is False


def test_retracting_is_announced(drawer):
    seen = []
    drawer.retracted_changed.connect(seen.append)
    drawer.set_retracted(True)
    drawer.set_retracted(False)
    assert seen == [True, False]


def test_retracting_twice_changes_nothing(drawer):
    seen = []
    drawer.retracted_changed.connect(seen.append)
    drawer.set_retracted(True)
    drawer.set_retracted(True)
    assert seen == [True]


def test_the_body_comes_back_unchanged(drawer):
    """Hidden, not rebuilt - an RViz embed must not be torn down to fold it."""
    body = drawer.body
    drawer.set_retracted(True)
    drawer.set_retracted(False)
    assert drawer.body is body
    assert not drawer.content.isHidden()


# --- which way it points ---------------------------------------------------

@pytest.mark.parametrize('side', ['left', 'right'])
def test_the_arrow_points_the_way_it_will_go(qapp, side):
    made = ArmViewDrawer(side=side)
    out = made.toggle_button.text()
    made.set_retracted(True)
    assert made.toggle_button.text() != out, 'the arrow never turned round'


def test_an_unknown_side_falls_back_to_left(qapp):
    assert ArmViewDrawer(side='sideways').side == 'left'


def test_the_tooltip_says_what_will_happen(drawer):
    before = drawer.toggle_button.toolTip()
    drawer.set_retracted(True)
    assert drawer.toggle_button.toolTip() != before


# --- swapping what is inside ----------------------------------------------

def test_the_body_can_be_replaced(qapp):
    """D-012's placeholder becomes the RViz embed without touching the drawer."""
    from PyQt5.QtWidgets import QLabel
    made = ArmViewDrawer(QLabel('placeholder'), side='left')
    replacement = QLabel('the real thing')
    made.set_body(replacement)
    assert made.body is replacement


# --- in the Ops window -----------------------------------------------------

@pytest.mark.parametrize('side', ['left', 'right'])
def test_the_ops_window_puts_the_drawer_on_the_configured_side(qapp, side):
    ops = OpsView(arm_view_side=side)
    assert ops.arm_panel.side == side
    index = ops.split.indexOf(ops.arm_panel)
    assert index == (0 if side == 'left' else 1)


def test_retracting_gives_the_width_to_the_mission_panel(qapp):
    """Otherwise the splitter leaves a blank column where it used to be."""
    ops = OpsView(arm_view_side='left')
    ops.split.setSizes([500, 500])
    ops.arm_panel.set_retracted(True)
    arm, mission = ops.split.sizes()
    assert mission > arm, f'the mission panel did not grow: {ops.split.sizes()}'


def test_restoring_gives_the_arm_view_a_real_share_again(qapp):
    """Roughly even, not exactly - Qt honours each panel's minimum width.

    The property that matters is that the arm view comes back as a PANEL
    rather than as a sliver, and that neither side is left blank. Asserting
    an exact split would be asserting the mission panel's minimum size.
    """
    ops = OpsView(arm_view_side='left')
    ops.arm_panel.set_retracted(True)
    ops.arm_panel.set_retracted(False)
    arm, mission = ops.split.sizes()
    assert arm > TAB_WIDTH * 4, f'the arm view came back as a sliver: {arm}'
    assert mission > TAB_WIDTH * 4, ops.split.sizes()
    assert min(arm, mission) / max(arm, mission) > 0.6, ops.split.sizes()


def test_the_drawer_cannot_be_collapsed_by_dragging(qapp):
    """A retracted drawer must not also be draggable to zero."""
    ops = OpsView(arm_view_side='left')
    assert not ops.split.isCollapsible(0)
    assert not ops.split.isCollapsible(1)


def test_the_mission_panel_is_untouched_by_folding(qapp):
    ops = OpsView(arm_view_side='left')
    before = ops.mission_panel.page
    ops.arm_panel.set_retracted(True)
    assert ops.mission_panel.page == before
    assert not ops.mission_panel.isHidden()


# --- CLEAR SCAN, in the drawer's title row ------------------------------------

def test_the_drawer_takes_a_header_widget_beside_its_title(qapp):
    from PyQt5.QtWidgets import QPushButton
    drawer = ArmViewDrawer(side='left')
    button = QPushButton('X')
    drawer.add_header_widget(button)
    assert drawer._header.indexOf(button) > drawer._header.indexOf(
        drawer.title_label)


def test_clear_scan_is_hidden_until_there_is_a_cloud(qapp):
    # With no lidar it would be a button that does nothing.
    ops = OpsView()
    assert ops.lidar_clear_button.isHidden()


def test_clear_scan_comes_and_goes_with_the_cloud(qapp):
    ops = OpsView()
    ops.set_lidar_available(True)
    assert not ops.lidar_clear_button.isHidden()
    ops.set_lidar_available(False)
    assert ops.lidar_clear_button.isHidden()


def test_clear_scan_only_asks(qapp):
    ops = OpsView()
    ops.set_lidar_available(True)
    asked = []
    ops.lidar_clear_requested.connect(lambda: asked.append(True))
    ops.lidar_clear_button.click()
    assert asked == [True]


def test_clear_scan_lives_in_the_arm_view(qapp):
    from arm_station.ui.views import LIDAR_CLEAR_TEXT
    ops = OpsView()
    assert ops.lidar_clear_button.text() == LIDAR_CLEAR_TEXT
    assert ops.arm_panel.isAncestorOf(ops.lidar_clear_button)
