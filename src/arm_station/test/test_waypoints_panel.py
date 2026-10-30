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


def test_only_the_purposes_a_thing_can_have_are_offered():
    lst = wp.WaypointList()
    assert lst.actions_for('object', 'red_block') == [wp.MOVE_TO, wp.PICK_UP]
    assert lst.actions_for('place', 'pad') == [wp.MOVE_TO]
    lst.add('red_block', wp.PICK_UP)
    assert lst.actions_for('place', 'pad') == [wp.MOVE_TO, wp.PUT_DOWN]
    assert lst.actions_for('object', 'green_block') == [wp.MOVE_TO, wp.PUT_DOWN]  # a tower
    assert lst.actions_for('object', 'red_block') == [wp.MOVE_TO]   # not onto itself
    lst.add('pad', wp.PUT_DOWN)
    assert lst.actions_for('object', 'green_block') == [wp.MOVE_TO, wp.PICK_UP]
    assert lst.actions_for('place', 'pad', at=1) == [wp.MOVE_TO, wp.PUT_DOWN]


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
    panel.add('red_block', wp.PICK_UP)
    panel.add('pad', wp.PUT_DOWN)
    assert [(w.object, w.action) for w in panel.plans[-1]] == [
        ('red_block', wp.PICK_UP), ('pad', wp.PUT_DOWN)]
    assert [t for t, _, _ in panel.row_states()] == ['1. Pick up Red block', '2. Put down on Pad']
    assert panel.empty_label.isHidden()


def test_the_add_row_offers_what_is_seen_with_what_it_can_be(panel):
    names = [panel.object_box.itemText(i) for i in range(panel.object_box.count())]
    assert names == ['Green block', 'Pad', 'Red block']
    panel.object_box.setCurrentIndex(names.index('Pad'))
    actions = [panel.action_box.itemData(i) for i in range(panel.action_box.count())]
    assert actions == [wp.MOVE_TO]
    panel.object_box.setCurrentIndex(names.index('Red block'))
    panel.action_box.setCurrentIndex(1)
    assert panel.add_chosen()
    assert panel.plans[-1][-1].action == wp.PICK_UP
    panel.object_box.setCurrentIndex(names.index('Pad'))
    actions = [panel.action_box.itemData(i) for i in range(panel.action_box.count())]
    assert actions == [wp.MOVE_TO, wp.PUT_DOWN]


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
    assert [t for t, _, _ in rows] == ['✓ 1. Pick up Red block', '▶ 2. Move to Green block',
                                       '✗ 3. Move to Pad']
    assert panel.list_widget.item(2).toolTip() == 'the arm cannot reach pad pointing down'
    assert panel.status_label.text() == 'on the way to green_block'
    assert panel.progress.value() == 40 and not panel.progress.isHidden()


def test_the_four_buttons_are_joy_presses_drawn_from_teleop(panel):
    assert not panel.toggle_button.isEnabled()          # no waypoints
    panel.add('red_block', wp.MOVE_TO)
    panel.add('pad', wp.MOVE_TO)
    assert panel.toggle_button.isEnabled() and panel.toggle_button.text() == wpp.FOLLOW_TEXT
    assert not panel.reached_button.isEnabled()
    for button in (panel.toggle_button, panel.previous_button, panel.next_button):
        button.click()
    assert panel.presses == ['assisted_toggle', 'assist_prev', 'assist_next']
    panel.set_state(wp.PlanState(active=True, phase='arrived'))
    assert panel.toggle_button.text() == wpp.BY_HAND_TEXT and panel.reached_button.isEnabled()
    panel.reached_button.click()
    assert panel.presses[-1] == 'next_step'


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

def test_path_in_the_cameras_header_shows_and_hides_the_list(qapp):
    from arm_station.ui.views import CamerasView
    view = CamerasView()
    assert view.waypoints.isHidden()
    view.panel.path_button.click()
    assert not view.waypoints.isHidden() and view.panel.path_button.isChecked()
    view.show_path(False)
    assert view.waypoints.isHidden()


def test_the_scheme_has_an_assist_layout_reached_only_by_its_button():
    from arm_station.control import scheme
    s = scheme.load()
    assist = {c.semantic for c in s.modes['ASSIST'] if getattr(c, 'semantic', None)}
    assert {'assist_along', 'next_step', 'assisted_toggle'} <= assist
    assert 'gripper' in {getattr(c, 'semantic', None) for c in s.modes['ASSIST']}
    assert 'ASSIST' in s.hidden


def test_the_f310_drives_assisted_mode():
    from arm_station.control import gamepad
    layout = gamepad.load('f310')
    assist = layout.modes['ASSIST']
    assert assist.sticks['none']['left_y'] == 'assist_along'
    assert assist.press['a'] == 'next_step' and assist.press['b'] == 'halt'
    assert assist.press['dpad_left'] == 'assist_prev' and assist.press['dpad_right'] == 'assist_next'
