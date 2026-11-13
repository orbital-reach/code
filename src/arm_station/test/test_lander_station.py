"""The station's side of D-034: the teacher is called, and Lunar Lander is offered.

- Mission schema 4: `lander_game`, off for every older mission.
- The editor's tick box writes it; the finished page shows PLAY LUNAR LANDER
  only where it is ticked, and its press asks the station for the game.
- MISSION ACCOMPLISHED calls the teacher (`attention_changed`), and leaving
  it stops calling. `/station/attention` is latched, so a light that starts
  later still finds out.
- Options can wipe the high scores, behind the PIN.
"""

import json
from pathlib import Path
import time

import pytest

from arm_station.lander.scores import Board
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.ui import mission_view as mv
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_panel import GAME_TEXT, PAGE_COMPLETE, PAGE_SELECT, MissionPanel

TEST_DOMAIN = 199


def draft(mission_id='alpha', lander_game=False):
    return model.Mission(id=mission_id, name=mission_id.title(), briefing_text='Go.',
                         steps=(model.Step(text='Do it.'),), lander_game=lander_game)


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


def finish(panel, mission_id):
    mission = next(m for m in panel.select_view.missions_shown if m.id == mission_id)
    panel.start_mission(mission)
    panel.next_step()
    panel.next_step()
    assert panel.page == PAGE_COMPLETE
    return mission


# --- the mission file ----------------------------------------------------------

def test_a_version_3_mission_offers_no_game_and_saves_at_the_current_version():
    data = model.to_dict(draft())
    data['schema_version'] = 3
    del data['lander_game']
    mission = model.from_dict(data, 'alpha')
    assert mission.lander_game is False and not mission.read_only
    assert model.to_dict(mission)['schema_version'] == model.SCHEMA_VERSION >= 4


def test_the_game_tick_survives_a_save_and_load(store):
    store.save(draft(lander_game=True), new=True)
    on_disk = json.loads((store.root / 'missions' / 'alpha' / 'mission.json').read_text())
    assert on_disk['lander_game'] is True
    assert store.load_all().missions[0].lander_game is True


def test_lander_game_must_be_true_or_false():
    data = model.to_dict(draft())
    data['lander_game'] = 'yes'
    with pytest.raises(model.MissionError, match='lander_game'):
        model.from_dict(data, 'alpha')


def test_every_seed_is_at_the_current_version_with_no_game():
    seeds = Path(model.__file__).resolve().parent.parent / 'missions_seed'
    paths = list(seeds.glob('*/mission.json'))
    assert paths
    for path in paths:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data['schema_version'] == model.SCHEMA_VERSION, path
        assert data['lander_game'] is False, path


# --- the editor ------------------------------------------------------------------

def test_a_new_mission_starts_with_the_game_off(store, qapp):
    editor = MissionEditor(store)
    editor.load(None)
    assert not editor.lander_box.isChecked()


def test_ticking_the_box_saves_a_mission_that_offers_the_game(store, qapp):
    editor = MissionEditor(store)
    editor.load(None)
    editor.name_edit.setText('Moon Run')
    editor.step_rows[0].text_edit.setPlainText('Fly.')
    editor.lander_box.setChecked(True)
    assert editor.save(), editor.problems
    saved = store.load_all().missions[0]
    assert saved.lander_game is True
    editor.load(saved)
    assert editor.lander_box.isChecked()
    editor.lander_box.setChecked(False)
    assert editor.save()
    assert store.load_all().missions[0].lander_game is False


# --- the finished page -------------------------------------------------------------

@pytest.fixture
def panel(store, qapp):
    store.save(draft('plain'), new=True)
    store.save(draft('gamed', lander_game=True), new=True)
    return MissionPanel(store)


def test_the_button_is_offered_only_where_the_mission_ticks_it(panel):
    finish(panel, 'plain')
    assert panel.game_button.isHidden()
    panel.back_to_select()
    finish(panel, 'gamed')
    assert not panel.game_button.isHidden()
    assert panel.game_button.text() == GAME_TEXT


def test_pressing_it_asks_for_the_game(panel):
    asked = []
    panel.game_requested.connect(lambda: asked.append(True))
    finish(panel, 'gamed')
    panel.game_button.click()
    assert asked == [True]
    assert panel.page == PAGE_COMPLETE, 'the finished page stays up behind the game'


def test_a_finished_mission_calls_the_teacher_until_it_is_left(panel):
    calls = []
    panel.attention_changed.connect(calls.append)
    mission = next(m for m in panel.select_view.missions_shown if m.id == 'plain')
    panel.start_mission(mission)
    panel.next_step()
    assert calls == [] and not panel.wants_attention, 'not while flying'
    panel.next_step()
    assert calls == [True] and panel.wants_attention
    panel.done_button.click()
    assert panel.page == PAGE_SELECT
    assert calls == [True, False] and not panel.wants_attention


def test_the_call_is_told_only_when_it_changes(panel):
    calls = []
    panel.attention_changed.connect(calls.append)
    panel.back_to_select()
    panel.back_to_select()
    assert calls == []


def test_leaving_the_finished_page_closes_the_mission_which_closes_the_game(panel):
    # station_app closes the game on mission_closed; this is that signal's
    # promise from the finished page.
    closed = []
    panel.mission_closed.connect(lambda: closed.append(True))
    finish(panel, 'gamed')
    panel.done_button.click()
    assert closed == [True]


# --- Options: the high scores ------------------------------------------------------

def test_options_clears_the_high_scores_in_the_station_data_folder(store, qapp):
    board = Board(root=store.root)
    board.record('Rude Name', 500)
    view = mv.MissionView(store)
    view.clear_scores_action.trigger()
    assert board.top() == []
    assert view.undo_label.text() == mv.SCORES_CLEARED_TEXT


def test_clearing_the_high_scores_asks_for_the_pin(store, qapp, monkeypatch):
    asked = []
    monkeypatch.setattr(mv.pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or False)
    board = Board(root=store.root)
    board.record('Maya', 500)
    mv.MissionView(store).clear_scores_action.trigger()
    assert asked == ['clear the Exploration Descent high scores']
    assert [s.name for s in board.top()] == ['Maya']


# --- /station/attention -----------------------------------------------------------

@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def test_the_call_is_latched_for_a_light_that_starts_later(qapp, ros_context):
    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import Bool
    from arm_station.ros.bridge import ATTENTION_TOPIC, LATCHED, StationBridge

    bridge = StationBridge(node_name='station_gui_attention_test')
    bridge.start()
    bridge.publish_attention(True)
    received = []
    light = Node('late_teacher_light_test')
    light.create_subscription(Bool, ATTENTION_TOPIC, received.append, LATCHED)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not received:
        rclpy.spin_once(light, timeout_sec=0.05)
        qapp.processEvents()
    light.destroy_node()
    bridge.stop()
    assert ATTENTION_TOPIC == '/station/attention'
    assert received and received[0].data is True
