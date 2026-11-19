"""PATH, assisted mode's waypoints in the station (D-053, stage 2).

The list (assist/waypoints.py), the panel beside the cameras
(ui/waypoints_panel.py), its button in the cameras header, the control
scheme's ASSIST layout and the F310's. Offscreen and with no ROS graph: the
bridge's plan is checked with its publisher stubbed, since a real latched
plan on the station's own domain would land in a running station's teleop.
"""

import pytest

from arm_station.assist import waypoints as wp
from arm_station.ui import waypoints_panel as wpp

SCENE = (('red_block', 'object'), ('green_block', 'object'), ('pad', 'place'))


# --- the list ------------------------------------------------------------------

def test_ids_are_never_given_out_twice_not_even_after_clear_all():
    lst = wp.WaypointList()
    a = lst.add('red_block', wp.MOVE_TO)
    b = lst.add('pad', wp.MOVE_TO)
    lst.clear()
    c = lst.add('red_block', wp.MOVE_TO)
    assert len({a.id, b.id, c.id}) == 3


def test_a_new_number_moves_a_waypoint_and_the_rest_close_up():
    lst = wp.WaypointList()
    a, b, c = (lst.add(o, wp.MOVE_TO) for o in ('a', 'b', 'c'))
    assert lst.move_to(c.id, 0)
    assert [w.id for w in lst.items] == [c.id, a.id, b.id]
    assert lst.move(c.id, +1) and [w.object for w in lst.items] == ['a', 'c', 'b']
    assert not lst.move(b.id, +1)                      # already last
    assert not lst.move_to(999, 0)


def test_only_go_to_is_offered():
    """Picking up is by hand since 2026-10-30; a list may still hold the others."""
    lst = wp.WaypointList()
    assert lst.actions_for('object', 'red_block') == [wp.MOVE_TO]
    assert lst.actions_for('place', 'pad') == [wp.MOVE_TO]
    lst.add('red_block', wp.PICK_UP)
    assert lst.actions_for('place', 'pad') == [wp.MOVE_TO]
    assert wp.ACTION_WORDS[wp.MOVE_TO] == 'Go to'


def test_a_row_is_a_step_along_the_path():
    assert wp.step_text(2, wp.Waypoint(7, 'pad', wp.MOVE_TO)) == 'Step 2: Pad'
    assert wp.step_text(1, wp.Waypoint(3, 'red_block', wp.PICK_UP)) == 'Step 1: pick up Red block'


def test_teleops_state_is_read_by_id():
    state = wp.PlanState(ids=(5, 7), status=(wp.REACHED, wp.UNREACHABLE), reasons=('', 'far'))
    assert state.status_of(7) == (wp.UNREACHABLE, 'far')
    assert state.status_of(99) == (None, '')


def test_the_state_message_becomes_plain_data():
    from arm_interfaces.msg import AssistState
    msg = AssistState(active=True, target=1, phase='arrived', progress=1.0, message='at pad',
                      ids=[3, 4], status=['reached', 'current'], reasons=['', ''], held='')
    state = wp.state_from_msg(msg)
    assert (state.active, state.target, state.ids, state.status) == (
        True, 1, (3, 4), ('reached', 'current'))


# --- the panel --------------------------------------------------------------------

@pytest.fixture
def panel(qapp):
    p = wpp.WaypointsPanel()
    p.plans, p.presses = [], []
    p.plan_changed.connect(p.plans.append)
    p.press_requested.connect(p.presses.append)
    p.set_objects(SCENE)
    return p


def test_adding_sends_the_whole_list(panel):
    panel.add('red_block')
    panel.add('pad')
    assert [(w.object, w.action) for w in panel.plans[-1]] == [
        ('red_block', wp.MOVE_TO), ('pad', wp.MOVE_TO)]
    assert [t for t, _, _ in panel.row_states()] == ['Step 1: Red block', 'Step 2: Pad']
    assert panel.empty_label.isHidden()


def test_the_add_row_offers_what_is_seen_to_go_to(panel):
    names = [panel.object_box.itemText(i) for i in range(panel.object_box.count())]
    assert names == ['Green block', 'Pad', 'Red block']
    panel.object_box.setCurrentIndex(names.index('Red block'))
    assert panel.add_chosen()
    assert (panel.plans[-1][-1].object, panel.plans[-1][-1].action) == ('red_block', wp.MOVE_TO)


def test_with_nothing_seen_nothing_can_be_added(panel):
    panel.set_objects(())
    assert not panel.add_button.isEnabled() and not panel.nothing_label.isHidden()
    assert not panel.add_chosen()


def test_rows_show_what_teleop_says(panel):
    a = panel.add('red_block', wp.PICK_UP)
    b = panel.add('green_block', wp.MOVE_TO)
    c = panel.add('pad', wp.MOVE_TO)
    panel.set_state(wp.PlanState(active=True, target=1, phase='travelling', progress=0.4,
                                 message='on the way to green_block', ids=(a.id, b.id, c.id),
                                 status=(wp.REACHED, wp.CURRENT, wp.UNREACHABLE),
                                 reasons=('', '', 'the arm cannot reach pad pointing down')))
    rows = panel.row_states()
    assert [t for t, _, _ in rows] == ['Step 1: pick up Red block', 'Step 2: Green block',
                                       'Step 3: Pad']
    assert panel.row_markers() == ['✓', 'GO TO ➜', '✗']
    assert panel.list_widget.item(2).toolTip() == 'the arm cannot reach pad pointing down'
    assert panel.status_label.text() == 'on the way to green_block'
    assert panel.progress.value() == 40 and not panel.progress.isHidden()


def test_go_to_moves_down_the_list_with_the_step_gone_to_next(panel):
    a, b, c = (panel.add(o) for o in ('red_block', 'pad', 'green_block'))
    ids = (a.id, b.id, c.id)

    def state(*status):
        panel.set_state(wp.PlanState(ids=ids, status=status, reasons=('', '', '')))
        return panel.row_markers()

    assert state(wp.CURRENT, wp.PENDING, wp.PENDING) == ['GO TO ➜', '', '']
    assert state(wp.REACHED, wp.CURRENT, wp.PENDING) == ['✓', 'GO TO ➜', '']
    assert state(wp.CURRENT, wp.REACHED, wp.PENDING) == ['GO TO ➜', '✓', '']   # PREVIOUS
    # Drawn: one width on every row, so the words line up, and blank where none.
    assert panel.list_widget.iconSize() == wpp.MARKER_SIZE

    def inked(status):
        image = wpp.marker_icon(status).pixmap(wpp.MARKER_SIZE).toImage()
        return any(image.pixelColor(x, y).alpha() for x in range(image.width())
                   for y in range(image.height()))
    assert inked(wp.CURRENT) and not inked(wp.PENDING)


def test_the_buttons_are_joy_presses_drawn_from_teleop(panel):
    assert not panel.toggle_button.isEnabled()          # no waypoints
    panel.add('red_block', wp.MOVE_TO)
    panel.add('pad', wp.MOVE_TO)
    assert panel.toggle_button.isEnabled() and panel.toggle_button.text() == wpp.FOLLOW_TEXT
    for button in (panel.toggle_button, panel.previous_button, panel.next_button):
        button.click()
    assert panel.presses == ['assisted_toggle', 'assist_prev', 'assist_next']
    panel.set_state(wp.PlanState(active=True, phase='arrived'))
    # No FLY BY HAND (2026-10-30): following, the mode list is the way out.
    # No REACHED either: NEXT at a step reached marks it done.
    assert panel.toggle_button.isHidden() and not hasattr(panel, 'reached_button')


def test_look_around_and_fly_it_yourself_come_up_only_when_a_thing_was_not_found(panel):
    """D-075, the operator 2026-11-18: an alert, LOOK AROUND or FLY IT YOURSELF."""
    panel.add('red_block', wp.MOVE_TO)
    panel.show()
    for phase in ('looking', 'travelling', 'arrived'):
        panel.set_state(wp.PlanState(active=True, phase=phase))
        assert panel.look_button.isHidden() and panel.fly_button.isHidden(), phase
    said = 'red_block was not where the arm looked: LOOK AROUND, or FLY IT YOURSELF'
    panel.set_state(wp.PlanState(active=True, phase=wpp.NOT_FOUND, message=said))
    assert not panel.look_button.isHidden() and not panel.fly_button.isHidden()
    assert panel.status_label.text() == said
    assert (panel.look_button.text(), panel.fly_button.text()) == ('LOOK AROUND', 'FLY IT YOURSELF')
    panel.look_button.click()
    panel.fly_button.click()
    assert panel.presses == ['assist_look', 'assisted_toggle']
    # Given the arm back, the alert goes.
    panel.set_state(wp.PlanState(active=False, paused=True, phase='idle'))
    assert panel.look_button.isHidden() and panel.fly_button.isHidden()


def test_it_says_which_step_the_arm_is_going_to(panel):
    said = []
    panel.target_changed.connect(said.append)
    assert panel.target_text() == wpp.NO_STEPS_TARGET
    a, b = panel.add('red_block'), panel.add('pad')
    panel.set_state(wp.PlanState(ids=(a.id, b.id), status=(wp.REACHED, wp.CURRENT),
                                 reasons=('', '')))
    assert panel.target_text() == 'Step 2 of 2: Pad' and said[-1] == 'Step 2 of 2: Pad'
    panel.set_state(wp.PlanState(ids=(a.id, b.id), status=(wp.REACHED, wp.REACHED),
                                 reasons=('', '')))
    assert said[-1] == wpp.ALL_DONE_TARGET
    count = len(said)
    panel.set_state(wp.PlanState(ids=(a.id, b.id), status=(wp.REACHED, wp.REACHED),
                                 reasons=('', ''), message='again'))
    assert len(said) == count                          # only when it changes


def test_exit_path_clears_the_steps_and_asks_to_go(panel):
    exits = []
    panel.exit_requested.connect(lambda: exits.append(True))
    panel.load((('red_block', wp.MOVE_TO), ('pad', wp.MOVE_TO)), source='tower')
    panel.exit_button.click()
    assert panel.list.items == () and panel.plans[-1] == () and exits == [True]
    assert panel.source is None and not panel.unload('tower')
    panel.exit_button.click()                          # empty: still shuts it
    assert exits == [True, True]


def wanted(panel):
    """Return the modes the panel asks for, from now on."""
    out = []
    panel.mode_wanted.connect(out.append)
    return out


def test_a_paths_first_step_asks_for_follow_a_path_once(panel):
    """2026-11-10: the first step switches it on; one picked by hand after stays."""
    asked = wanted(panel)
    panel.set_mode('HEAD')
    panel.add('red_block')
    assert asked == ['ASSIST']
    panel.add('pad')                                   # not the first: no more
    assert asked == ['ASSIST']
    panel.set_mode('ASSIST')
    panel.set_mode('HEAD')                             # switched off by hand
    panel.add('green_block')
    assert asked == ['ASSIST']
    assert panel.clear()
    panel.add('pad')                                   # a new path's first step
    assert asked == ['ASSIST', 'ASSIST']


def test_the_plan_goes_before_the_mode(panel):
    """Teleop has the steps when ASSIST comes (it starts a leg either way)."""
    order = []
    panel.plan_changed.connect(lambda items: order.append(('plan', len(items))))
    panel.mode_wanted.connect(lambda mode: order.append(('mode', mode)))
    panel.set_mode('CARTESIAN')
    panel.add('red_block')
    assert order == [('plan', 1), ('mode', 'ASSIST')]


@pytest.mark.parametrize('mode', ['HEAD', 'CARTESIAN', 'JOINT_EDIT'])
def test_every_mode_flown_by_hand_goes_to_follow_a_path(panel, mode):
    asked = wanted(panel)
    panel.set_mode(mode)
    panel.add('red_block')
    assert asked == ['ASSIST']


@pytest.mark.parametrize('mode', [None, 'HOME', 'PARK', 'SCAN', 'ASSIST'])
def test_no_switch_while_the_arm_moves_itself_or_is_unknown(panel, mode):
    """Going home, Parking and a scan finish; in ASSIST there is nothing to ask."""
    asked = wanted(panel)
    panel.set_mode(mode)
    panel.add('red_block')
    assert asked == []
    panel.set_mode('HEAD')                             # its first step has gone in
    panel.add('pad')
    assert asked == []


def test_a_missions_steps_are_a_first_step_too(panel):
    asked = wanted(panel)
    panel.set_mode('HEAD')
    panel.load((('red_block', wp.MOVE_TO), ('pad', wp.MOVE_TO)), source='tower')
    assert asked == ['ASSIST']
    panel.load((('pad', wp.MOVE_TO),), source='tower')  # a list replaced, never empty
    assert asked == ['ASSIST']
    assert panel.unload('tower')
    panel.load((('pad', wp.MOVE_TO),), source='tower')
    assert asked == ['ASSIST', 'ASSIST']


def test_a_right_click_go_to_asks_the_control_panel(qapp):
    """Wired as station_app does it, with the real CONTROLS: Go to Red block asks for ASSIST."""
    from pathlib import Path

    import yaml

    from arm_station.control import scheme as sch
    from arm_station.control.contract import JoyContract
    from arm_station.ui.control_panel import ControlPanel
    from arm_station.ui.views import CamerasView
    contract = JoyContract(yaml.safe_load(
        (Path(__file__).resolve().parents[2] / 'arm_teleop' / 'config'
         / 'joy_contract.yaml').read_text(encoding='utf-8')))
    controls = ControlPanel(contract, sch.load(sch.DEFAULT_SCHEME, contract=contract))
    view = CamerasView()
    path = view.waypoints
    controls.set_mode('HEAD')
    controls.mode_shown.connect(path.set_mode)
    path.set_mode(controls.mode)
    path.mode_wanted.connect(controls.request_mode)
    requested = []
    controls.mode_requested.connect(requested.append)
    path.set_objects(SCENE)
    (go_to,) = [do for text, do in view.menu_entries('red_block', 'object')
                if text == 'Go to Red block']
    go_to()
    assert requested == ['ASSIST'] and not path.isHidden()
    assert controls.mode == 'HEAD'                     # drawn when the arm says so
    controls.set_mode('ASSIST')
    controls.set_mode('HEAD')                          # the operator picks it off
    go_to()
    assert requested == ['ASSIST'] and len(path.list) == 2


def test_up_down_delete_and_clear(panel):
    a = panel.add('red_block', wp.MOVE_TO)
    b = panel.add('green_block', wp.MOVE_TO)
    panel.select(b.id)
    assert panel.move_selected(-1)
    assert [w.id for w in panel.plans[-1]] == [b.id, a.id] and panel.selected_id() == b.id
    assert panel.renumber(b.id, 2) and [w.id for w in panel.list.items] == [a.id, b.id]
    panel.select(a.id)
    assert panel.delete_selected() and [w.id for w in panel.plans[-1]] == [b.id]
    assert panel.clear() and panel.plans[-1] == () and not panel.empty_label.isHidden()
    assert not panel.clear()


def test_the_bridge_sends_the_list_as_a_plan(qapp):
    from arm_station.ros.bridge import StationBridge

    class Stub:
        def __init__(self):
            self.sent = []

        def publish(self, msg):
            self.sent.append(msg)

    class Clock:
        def now(self):
            class T:
                def to_msg(self):
                    from builtin_interfaces.msg import Time
                    return Time()
            return T()

    class Node:
        def get_clock(self):
            return Clock()

    bridge = StationBridge(node_name='never_started')
    bridge._node, bridge._assist_plan_pub = Node(), Stub()
    lst = wp.WaypointList()
    lst.add('red_block', wp.PICK_UP)
    lst.add('pad', wp.PUT_DOWN)
    bridge.publish_assist_plan(lst.items)
    (msg,) = bridge._assist_plan_pub.sent
    assert [(w.id, w.object, w.action) for w in msg.waypoints] == [
        (1, 'red_block', 'pick_up'), (2, 'pad', 'put_down')]


# --- where it lives, and the controls --------------------------------------------

def test_the_path_tab_shows_and_hides_the_list(qapp):
    from arm_station.ui.views import CamerasView
    view = CamerasView()
    assert view.waypoints.isHidden()
    view.path_tab.click()
    assert not view.waypoints.isHidden() and view.path_tab.isChecked()
    view.show_path(False)
    assert view.waypoints.isHidden()


def test_the_path_tab_is_a_labelled_arrow_down_the_right_edge(qapp):
    """The operator, 2026-11-11: "a labeled arrow on the right side of the screen"."""
    from PyQt5.QtCore import QPoint
    from arm_station.ui.theme import load_stylesheet
    from arm_station.ui.views import (CamerasView, PATH_TAB_OPEN_TEXT,
                                      PATH_TAB_SHUT_TEXT)
    view = CamerasView()
    view.setStyleSheet(load_stylesheet())
    view.resize(1600, 900)
    view.show()
    for _ in range(3):
        qapp.processEvents()
    tab = view.path_tab
    try:
        # Shut: the tab is the window's right edge, as tall as the window,
        # and its arrow points out, to the left.
        corner = tab.mapTo(view, QPoint(0, 0))
        assert corner.x() + tab.width() == view.width(), (corner.x(), tab.width())
        assert (corner.y(), tab.height()) == (0, view.height())
        assert tab.text() == PATH_TAB_OPEN_TEXT and tab.text().startswith('\u25c0')
        assert tab.text().split('\n')[-4:] == ['P', 'A', 'T', 'H']
        # Not in the cameras' title row any more.
        from PyQt5.QtWidgets import QPushButton
        assert 'PATH' not in [b.text() for b in view.panel.findChildren(QPushButton)]
        # Open: PATH beside it on the right, the arrow pointing back.
        tab.click()
        for _ in range(3):
            qapp.processEvents()
        corner = tab.mapTo(view, QPoint(0, 0))
        pane = view.waypoints.mapTo(view, QPoint(0, 0))
        assert corner.x() + tab.width() == pane.x()
        assert pane.x() + view.waypoints.width() == view.width()
        assert tab.text() == PATH_TAB_SHUT_TEXT and tab.text().startswith('\u25b6')
        assert tab.toolTip() == 'Hide the path'
    finally:
        view.close()


def test_assisted_mode_picked_opens_path_and_exit_shuts_it(qapp):
    from arm_station.ui.views import CamerasView
    view = CamerasView()
    view.mode_chosen('HEAD')                           # picking another mode: no change
    assert view.waypoints.isHidden()
    view.mode_chosen('ASSIST')
    assert not view.waypoints.isHidden() and view.path_tab.isChecked()
    view.waypoints.add('red_block')
    view.mode_chosen('HEAD')                           # asked for, not yet the arm's
    assert not view.waypoints.isHidden() and len(view.waypoints.list) == 1
    view.waypoints.exit_button.click()
    assert view.waypoints.isHidden() and not view.path_tab.isChecked()
    assert len(view.waypoints.list) == 0


def test_path_follows_the_arms_mode_and_can_still_be_opened_by_hand(qapp):
    """The operator, 2026-11-12: "closed by default unless assisted mode is
    on, then it opens by default, and closes again when at a different mode
    (obviously it can be opend and closed manually)"."""
    from arm_station.ui.views import CamerasView
    view = CamerasView()
    shut = lambda: view.waypoints.isHidden() and not view.path_tab.isChecked()  # noqa: E731
    assert shut(), 'PATH starts shut'
    view.mode_shown('HEAD')
    assert shut()
    view.path_tab.click()                              # opened by hand in Manual mode
    assert not shut()
    view.mode_shown('JOINT_EDIT')                      # a change of mode shuts it
    assert shut()
    view.mode_shown('ASSIST')
    assert not shut(), 'Assisted mode opens it'
    view.waypoints.add('red_block')
    view.path_tab.click()                              # shut by hand in Assisted mode
    assert shut()
    view.path_tab.click()
    view.mode_shown('HOME')                            # leaving Assisted mode shuts it
    assert shut() and len(view.waypoints.list) == 1, 'the list is kept'
    view.mode_shown('ASSIST')
    assert not shut() and len(view.waypoints.list) == 1


def test_the_scheme_has_an_assist_layout_offered_in_the_mode_list():
    """2026-10-30: Previous, Next and Going to; no Reached, no Fly by hand. 2026-11-11: Move."""
    from arm_station.control import scheme
    s = scheme.load()
    assist = {sem for c in s.modes['ASSIST'] for sem in c.semantics}
    assert assist == {'linear_y', 'linear_z', 'assist_along', 'gripper', 'assist_prev',
                      'assist_next'}
    # Point the head's own Move, and one Forward and back (docs/assisted-mode.md s17).
    (move,) = [c for c in s.modes['ASSIST'] if c.kind == scheme.KIND_JOYSTICK]
    # Local move since 2026-11-11 (the operator), Move before.
    (head_move,) = [c for c in s.modes['HEAD'] if c.label == 'Local move']
    assert (move.label, move.semantics) == ('Local move', head_move.semantics)
    (along,) = [c for c in s.modes['ASSIST'] if c.semantics == ('assist_along',)]
    assert along.label == 'Forward and back'
    (going,) = [c for c in s.modes['ASSIST'] if c.kind == scheme.KIND_READOUT]
    assert going.shows == 'assist_target' and going.label == 'Going to'
    assert 'ASSIST' in s.offered and 'ASSIST' not in s.hidden


def test_the_f310_drives_assisted_mode():
    from arm_station.control import gamepad
    layout = gamepad.load('f310')
    assist = layout.modes['ASSIST']
    assert assist.sticks['none']['right_y'] == 'assist_along'
    assert assist.press['a'] == 'next_step' and assist.press['b'] == 'halt'
    assert assist.press['dpad_left'] == 'assist_prev' and assist.press['dpad_right'] == 'assist_next'
