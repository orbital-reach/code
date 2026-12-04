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

from arm_station.power import arm_sequence as arm_power
from arm_station.ui.arm_view import TAB_WIDTH, ArmViewDrawer
from arm_station.ui.mission_panel import PAGE_SELECT, PAGE_WELCOME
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


def opened(ops):
    """The Ops window with its arm view out. It OPENS tucked away (below),
    so a test of what retracting does has to pull it out first, or its
    retract is a no-op and the test holds up nothing."""
    ops.arm_panel.set_retracted(False)
    assert not ops.arm_panel.retracted
    return ops


def test_retracting_gives_the_width_to_the_mission_panel(qapp):
    """Otherwise the splitter leaves a blank column where it used to be."""
    ops = opened(OpsView(arm_view_side='left'))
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
    ops = opened(OpsView(arm_view_side='left'))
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
    ops = opened(OpsView(arm_view_side='left'))
    before = ops.mission_panel.page
    ops.arm_panel.set_retracted(True)
    assert ops.mission_panel.page == before
    assert not ops.mission_panel.isHidden()


# --- the station opens with only the mission pane out (2026-10-15) --------

def test_the_ops_window_opens_with_only_the_mission_pane_out(qapp):
    """The operator's ask: on the welcome page, every other pane closed."""
    ops = OpsView(arm_view_side='left')
    assert ops.mission_panel.page == PAGE_WELCOME
    assert ops.arm_panel.retracted
    assert ops.arm_panel.content.isHidden()
    assert ops.control_panel.collapsed
    assert not ops.log_panel.expanded
    assert not ops.mission_panel.isHidden()


@pytest.mark.parametrize('side', ['left', 'right'])
def test_choose_a_mission_brings_the_arm_view_out(qapp, side):
    ops = OpsView(arm_view_side=side)
    ops.mission_panel.welcome_page.choose_button.click()
    assert ops.mission_panel.page == PAGE_SELECT
    assert not ops.arm_panel.retracted
    assert not ops.arm_panel.content.isHidden()
    arm, mission = (ops.split.sizes() if side == 'left'
                    else reversed(ops.split.sizes()))
    assert min(arm, mission) / max(arm, mission) > 0.6, ops.split.sizes()


def test_choose_a_mission_leaves_the_controls_folded(qapp):
    """Only the arm view was asked for; the controls open by hand."""
    ops = OpsView()
    ops.mission_panel.welcome_page.choose_button.click()
    assert ops.control_panel.collapsed
    assert not ops.log_panel.expanded


def test_choose_a_mission_does_not_close_an_arm_view_opened_by_hand(qapp):
    """It brings the arm view out; it is not the tab, so it never toggles."""
    ops = OpsView()
    ops.arm_panel.toggle_button.click()
    assert not ops.arm_panel.retracted
    ops.mission_panel.welcome_page.choose_button.click()
    assert not ops.arm_panel.retracted


def test_the_folded_controls_still_offer_arm_power(qapp):
    """TURN ARM ON / OFF is in the title row, which folding leaves."""
    ops = OpsView()
    ops.control_panel.set_arm_power(arm_power.OFF)
    assert ops.control_panel.collapsed
    assert not ops.control_panel.power_button.isHidden()


# --- CLEAR SCAN, in the drawer's title row ------------------------------------

def test_the_drawer_takes_a_header_widget_beside_its_title(qapp):
    from PyQt5.QtWidgets import QPushButton
    drawer = ArmViewDrawer(side='left')
    button = QPushButton('X')
    drawer.add_header_widget(button)
    assert drawer._header.indexOf(button) > drawer._header.indexOf(
        drawer.title_label)


def test_the_lidar_menu_is_hidden_with_no_lidar_and_no_cloud(qapp):
    # With no lidar it would be a menu that does nothing.
    ops = OpsView()
    assert ops.lidar_button.isHidden()
    ops.set_tool('flexible_gripper')
    assert ops.lidar_button.isHidden()


def test_clear_scan_comes_and_goes_with_the_cloud(qapp):
    """A lidar run by hand builds a cloud with no lidar tool: Clear scan only."""
    ops = OpsView()
    ops.set_lidar_available(True)
    assert not ops.lidar_button.isHidden()
    assert ops.lidar_clear_action.isEnabled()
    assert not any(a.isEnabled() for a in ops.scan_mode_actions.values())
    ops.set_lidar_available(False)
    assert ops.lidar_button.isHidden()


def test_clear_scan_only_asks(qapp):
    ops = OpsView()
    ops.set_lidar_available(True)
    asked = []
    ops.lidar_clear_requested.connect(lambda: asked.append(True))
    ops.lidar_clear_action.trigger()
    assert asked == [True]


def test_clear_scan_lives_in_the_arm_views_lidar_menu(qapp):
    from arm_station.ui.views import LIDAR_CLEAR_TEXT
    ops = OpsView()
    assert ops.lidar_clear_action.text() == LIDAR_CLEAR_TEXT
    assert ops.lidar_clear_action in ops.lidar_button.menu().actions()
    assert ops.arm_panel.isAncestorOf(ops.lidar_button)


def test_with_the_lidar_fitted_and_no_cloud_yet_clear_scan_waits(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    assert not ops.lidar_button.isHidden()
    assert not ops.lidar_clear_action.isEnabled()
    assert all(a.isEnabled() for a in ops.scan_mode_actions.values())


# --- the TOOL dropdown (D-031) and how the lidar scans (D-054) ---------------

def test_the_tool_dropdown_waits_for_arm_power(qapp):
    """With nobody to ask, there is no dropdown."""
    ops = OpsView()
    assert ops.tool_box.isHidden() and ops.tool_label.isHidden()


def test_arm_powers_report_draws_the_dropdown(qapp):
    ops = OpsView()
    ops.set_tool('flexible_gripper')
    assert not ops.tool_box.isHidden()
    assert ops.tool_box.currentData() == 'flexible_gripper'
    assert ops.lidar_button.isHidden()          # not the lidar


def test_the_scanning_choice_shows_only_with_the_lidar(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    assert not ops.lidar_button.isHidden()
    ops.set_tool('none')
    assert ops.lidar_button.isHidden()


def test_there_are_three_ways_to_scan_one_ticked_semi_auto_first(qapp):
    ops = OpsView()
    assert list(ops.scan_mode_actions) == ['manual', 'semi', 'auto']
    assert ops.scan_mode() == 'semi'       # Step & scan was on by default
    ops.set_scan_mode('auto')
    ticked = [m for m, a in ops.scan_mode_actions.items() if a.isChecked()]
    assert ticked == ['auto']


def test_picking_a_tool_asks_then_sends_and_snaps_back(qapp):
    ops = OpsView()
    ops.set_tool('flexible_gripper')
    asked, sent = [], []
    ops.confirm_tool = lambda tool: asked.append(tool) or True
    ops.tool_requested.connect(sent.append)
    index = ops.tool_box.findData('lidar')
    ops.tool_box.setCurrentIndex(index)
    ops.tool_box.activated.emit(index)
    assert asked == ['lidar'] and sent == ['lidar']
    # Still showing what is fitted until arm_power says otherwise.
    assert ops.tool_box.currentData() == 'flexible_gripper'


def test_saying_no_sends_nothing(qapp):
    ops = OpsView()
    ops.set_tool('flexible_gripper')
    sent = []
    ops.confirm_tool = lambda tool: False
    ops.tool_requested.connect(sent.append)
    index = ops.tool_box.findData('lidar')
    ops.tool_box.activated.emit(index)
    assert sent == []


def test_picking_what_is_fitted_asks_nothing(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.confirm_tool = lambda tool: pytest.fail('asked about the fitted tool')
    ops.tool_box.activated.emit(ops.tool_box.findData('lidar'))


def test_the_dropdown_shows_the_real_arms_tool_while_the_screen_has_another(qapp):
    """Block code may give the arm on the screen its own tool (D-057): the
    dropdown still says what the real arm has, and its tooltip says both."""
    from arm_station.ui.views import TOOL_SCREEN_TOOLTIP
    ops = OpsView()
    ops.set_fitted_tool('flexible_gripper')
    ops.set_tool('magnet')
    assert ops.tool_box.currentData() == 'flexible_gripper'
    assert ops.tool_box.toolTip() == TOOL_SCREEN_TOOLTIP.format(
        fitted='digger', flown='magnet')
    ops.set_tool('flexible_gripper')
    assert ops.tool_box.currentData() == 'flexible_gripper'
    assert ops.tool_box.toolTip() == ''


def test_picking_the_real_arms_tool_asks_nothing_while_the_screen_has_another(qapp):
    ops = OpsView()
    ops.set_fitted_tool('flexible_gripper')
    ops.set_tool('magnet')
    ops.confirm_tool = lambda tool: pytest.fail('asked about the fitted tool')
    ops.tool_box.activated.emit(ops.tool_box.findData('flexible_gripper'))
    assert ops.tool_box.currentData() == 'flexible_gripper'


def test_the_dropdown_offers_every_tool_and_names_both_grippers(qapp):
    """D-063: the adaptive gripper is a tool of its own. Since 2026-12-04
    it is the Gripper, and the flexible gripper the Digger (the user)."""
    from arm_station.power import tool as tools
    ops = OpsView()
    box = ops.tool_box
    names = {box.itemData(i): box.itemText(i) for i in range(box.count())}
    assert sorted(names) == sorted(tools.TOOLS)
    assert names['flexible_gripper'] == 'Digger'
    assert names['adaptive_gripper'] == 'Gripper'


def test_the_dropdown_is_as_wide_as_the_tool_it_shows(qapp):
    """
    Not as the longest name, which every tool would pay for.

    The box's width is the ARM VIEW title row's, and the row is how narrow
    the ARM VIEW can be dragged: with the lidar in Automatic it had 57 px to
    spare, and the longest name would have taken 59 (D-063). Shown whole,
    as wide as Qt makes a box holding that name alone.
    """
    from PyQt5.QtWidgets import QComboBox
    from arm_station.ui.views import TOOL_CHOICES
    names = {tool: name for name, tool in TOOL_CHOICES}
    # The longest name and the shortest: a box sized to the longest would
    # show both as wide.
    wide = max(names, key=lambda t: len(names[t]))
    narrow = min(names, key=lambda t: len(names[t]))
    assert len(names[wide]) > len(names[narrow]), names
    ops = OpsView()
    widths = {}
    for tool in (narrow, wide, narrow):
        ops.set_tool(tool)
        widths.setdefault(tool, []).append(ops.tool_box.minimumSizeHint().width())
    assert widths[narrow][0] == widths[narrow][1] < widths[wide][0], widths
    alone = QComboBox()
    alone.addItem(names[wide])
    assert widths[wide][0] == alone.sizeHint().width()


def test_the_dropdowns_list_shows_the_longest_name_whole(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.show()
    ops.tool_box.showPopup()
    try:
        view = ops.tool_box.view()
        assert view.width() >= view.sizeHintForColumn(0), \
            (view.width(), view.sizeHintForColumn(0))
    finally:
        ops.tool_box.hidePopup()
        ops.close()


def test_the_dropdown_waits_while_arm_power_is_busy(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_tool_busy(True)
    assert not ops.tool_box.isEnabled()
    ops.set_tool_busy(False)
    assert ops.tool_box.isEnabled()


def test_steps_only_with_the_lidar_in_semi_auto(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_scan_mode('semi')
    assert ops.step_active()
    for mode in ('manual', 'auto'):
        ops.set_scan_mode(mode)
        assert not ops.step_active(), mode
    ops.set_scan_mode('semi')
    ops.set_tool('flexible_gripper')
    assert not ops.step_active()


def test_showing_the_saved_choice_is_not_a_change(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    changed = []
    ops.scan_mode_changed.connect(changed.append)
    ops.set_scan_mode('auto')
    assert changed == []
    ops.scan_mode_actions['manual'].trigger()
    assert changed == ['manual']
    assert ops.scan_mode() == 'manual'


def test_the_menu_says_scan_options(qapp):
    """The operator, 2026-11-02: "scan mode or scan options", not LIDAR."""
    ops = OpsView()
    ops.set_tool('lidar')
    assert ops.lidar_button.text() == 'SCAN OPTIONS ▾'


def test_scan_the_room_shows_in_automatic_only(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    for mode, shown in (('manual', False), ('semi', False), ('auto', True)):
        ops.set_scan_mode(mode)
        assert ops.scan_room_button.isHidden() is not shown, mode
    ops.set_tool('flexible_gripper')
    assert ops.scan_room_button.isHidden()


def test_scan_the_room_only_asks(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_scan_mode('auto')
    asked = []
    ops.scan_room_requested.connect(lambda: asked.append(1))
    ops.scan_room_button.click()
    assert asked == [1]
    assert ops.scan_room_button.text() == 'SCAN THE ROOM'   # until teleop says


def test_while_scanning_the_button_stops_it_and_says_how_far(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    ops.set_scan_mode('auto')
    ops.set_scanning(True, 0.4)
    assert ops.scan_room_button.text() == 'STOP SCAN  40%'
    # Picking another mode mid-scan leaves the way to stop it.
    ops.set_scan_mode('manual')
    assert not ops.scan_room_button.isHidden()
    ops.set_scanning(False)
    assert ops.scan_room_button.isHidden()
    assert ops.scan_room_button.text() == 'SCAN THE ROOM'

