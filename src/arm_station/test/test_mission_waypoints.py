"""Missions that bring assisted-mode waypoints (D-053, stage 4).

The schema's `waypoints` (missions/model.py, version 6), the seeds' lists
against their scenes' things, the editor's section
(ui/mission_waypoints.py), and PATH taking a mission's list as it opens and
giving it back as it closes (CamerasView). Offscreen, no ROS graph.
"""

import json
import pathlib

import pytest

from arm_station.assist import waypoints as wp
from arm_station.missions import model
from arm_station.missions.store import MISSION_FILE, SEED_DIR, MissionStore

GAZEBO_SHARE = pathlib.Path(__file__).resolve().parents[2] / 'arm_gazebo'
# Block Tower Training's: go to each block, and to where it goes; the child
# picks up and puts down by hand (2026-10-30).
TOWER = [('red_block', 'move_to'), ('pad', 'move_to'), ('green_block', 'move_to'),
         ('red_block', 'move_to'), ('blue_block', 'move_to'), ('green_block', 'move_to')]


def minimal(**overrides) -> dict:
    data = {'schema_version': model.SCHEMA_VERSION, 'id': 'demo', 'name': 'Demo',
            'difficulty': 2, 'visible': True, 'created': '2026-09-19T00:00:00+00:00',
            'modified': '2026-09-19T00:00:00+00:00',
            'briefing': {'image': None, 'text': 'Go.'},
            'steps': [{'images': [], 'text': 'Do it.'}],
            'complete': {'image': None}, 'sim_scene': 'block_stacking'}
    data.update(overrides)
    return data


def as_json(waypoints):
    return [{'object': o, 'action': a} for o, a in waypoints]


# --- the schema ----------------------------------------------------------------

def test_waypoints_round_trip_in_order():
    mission = model.from_dict(minimal(waypoints=as_json(TOWER)))
    assert mission.waypoints == tuple(TOWER)
    assert model.from_dict(model.to_dict(mission)) == mission


def test_a_version_5_mission_brings_none():
    data = minimal(schema_version=5)
    data.pop('waypoints', None)
    mission = model.from_dict(data)
    assert mission.waypoints == () and not mission.read_only
    assert model.to_dict(mission)['waypoints'] == []


def test_a_mission_without_the_field_brings_none():
    assert model.from_dict(minimal()).waypoints == ()


def test_every_bad_waypoint_is_reported_by_its_number():
    with pytest.raises(model.MissionError) as caught:
        model.from_dict(minimal(waypoints=[
            {'object': 'red_block', 'action': 'pick_up'},
            {'object': 'Red Block', 'action': 'pick_up'},
            {'object': 'pad', 'action': 'throw'},
            'pad']))
    problems = caught.value.problems
    assert len(problems) == 3, problems
    assert [p.split(':')[0].split(' must')[0] for p in problems] == [
        'waypoint 2', 'waypoint 3', 'waypoint 4']


def test_waypoints_must_be_a_list_and_not_too_long():
    with pytest.raises(model.MissionError):
        model.from_dict(minimal(waypoints={'object': 'pad', 'action': 'move_to'}))
    with pytest.raises(model.MissionError) as caught:
        model.from_dict(minimal(waypoints=as_json([('pad', 'move_to')] * (model.MAX_WAYPOINTS + 1))))
    assert len(caught.value.problems) == 1, caught.value.problems


def test_the_schema_and_the_station_name_the_same_purposes():
    assert model.WAYPOINT_ACTIONS == wp.ACTIONS


# --- the seeds -----------------------------------------------------------------

def seeds_with_waypoints():
    out = []
    for folder in sorted(SEED_DIR.iterdir()):
        if (folder / MISSION_FILE).is_file():
            mission = model.from_dict(json.loads((folder / MISSION_FILE).read_text()), folder.name)
            if mission.waypoints:
                out.append(mission)
    return out


def seed_id(mission):
    # getattr: with no seed bringing any, pytest passes a placeholder here.
    return getattr(mission, 'id', 'none')


def test_block_tower_brings_the_tower_in_three_lifts_as_go_tos():
    (tower,) = [m for m in seeds_with_waypoints() if m.id == 'block_tower']
    assert tower.waypoints == tuple(TOWER)
    assert {action for _, action in tower.waypoints} == set(wp.OFFERED)


@pytest.mark.parametrize('mission', seeds_with_waypoints(), ids=seed_id)
def test_a_seeds_waypoints_name_things_in_its_own_scene(mission):
    things = dict(wp.scene_things(mission.sim_scene, share_dir=GAZEBO_SHARE))
    assert things, f'{mission.id}: scene {mission.sim_scene!r} has no things'
    for number, (obj, action) in enumerate(mission.waypoints, start=1):
        assert obj in things, f'{mission.id} waypoint {number}: no {obj!r} in its scene'
        if action == wp.PICK_UP:
            assert things[obj] == 'object', f'waypoint {number} picks up a {things[obj]}'


@pytest.mark.parametrize('mission', seeds_with_waypoints(), ids=seed_id)
def test_a_seeds_waypoints_are_what_path_would_offer(mission):
    # Each step one PATH's own menu would have offered at that point in the
    # list: nothing picked up while something is held, nothing put down
    # with empty jaws or onto the thing in them.
    things = dict(wp.scene_things(mission.sim_scene, share_dir=GAZEBO_SHARE))
    path = wp.WaypointList()
    for obj, action in mission.waypoints:
        assert action in path.actions_for(things[obj], obj), (obj, action, path.items)
        path.add(obj, action)


def test_scene_things_reads_blocks_and_platforms():
    things = wp.scene_things('block_stacking', share_dir=GAZEBO_SHARE)
    assert ('red_block', 'object') in things and ('pad', 'place') in things
    assert wp.scene_things('no_such_scene', share_dir=GAZEBO_SHARE) == ()
    assert wp.scene_things(None) == ()


# --- the editor ----------------------------------------------------------------

@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


@pytest.fixture
def editor(store, qapp, monkeypatch):
    from arm_station.ui.mission_editor import MissionEditor
    real = wp.scene_things
    monkeypatch.setattr(wp, 'scene_things',
                        lambda scene, share_dir=None: real(scene, share_dir=GAZEBO_SHARE))
    editor = MissionEditor(store)
    editor.pick_file = lambda _parent: None
    return editor


def saved_tower(store):
    return store.save(model.from_dict(minimal(id='tower', waypoints=as_json(TOWER[:2]))), new=True)


def test_the_editor_shows_a_missions_waypoints_and_keeps_them(editor, store):
    editor.load(saved_tower(store))
    rows = editor.waypoints.rows
    assert [r.thing_box.currentText() for r in rows] == ['Red block', 'Pad']
    offered = [rows[0].thing_box.itemData(i) for i in range(rows[0].thing_box.count())]
    assert 'blue_block' in offered and 'pad' in offered
    assert editor.save()
    assert store.load('tower').waypoints == tuple(TOWER[:2])


def test_a_waypoint_can_be_added_typed_and_removed(editor, store):
    editor.load(saved_tower(store))
    row = editor.waypoints.add_row()
    row.thing_box.setEditText('Tag 12')
    editor.waypoints.rows[0].remove_button.click()
    blank = editor.waypoints.add_row()
    assert blank.thing_box.currentData() == 'red_block'   # a new row starts on the scene's first
    blank.thing_box.setEditText('  ')                     # emptied: not saved
    assert editor.save()
    assert store.load('tower').waypoints == (('pad', 'move_to'), ('tag_12', 'move_to'))


def test_an_older_pick_up_is_saved_as_a_go_to(editor, store):
    older = store.save(model.from_dict(minimal(id='older', waypoints=as_json(
        [('red_block', 'pick_up'), ('pad', 'put_down')]))), new=True)
    editor.load(older)
    assert editor.save()
    assert store.load('older').waypoints == (('red_block', 'move_to'), ('pad', 'move_to'))


def test_a_new_mission_starts_with_none(editor):
    editor.load(None)
    assert editor.waypoints.rows == [] and editor.waypoints.value() == ()


# --- PATH, as the mission opens and closes ---------------------------------------

@pytest.fixture
def cameras(qapp):
    from arm_station.ui.views import CamerasView
    return CamerasView()


def tower_mission(mission_id='tower', waypoints=TOWER):
    return model.from_dict(minimal(id=mission_id, waypoints=as_json(waypoints)))


def listed(cameras):
    return [(w.object, w.action) for w in cameras.waypoints.list.items]


def test_opening_a_mission_fills_path_and_leaves_it_to_the_mode(cameras):
    """Filled, but shut outside Assisted mode (2026-11-12); open in it."""
    sent = []
    cameras.waypoints.plan_changed.connect(sent.append)
    cameras.mode_shown('HEAD')
    cameras.mission_opened(tower_mission())
    assert listed(cameras) == TOWER and cameras.waypoints.isHidden()
    assert [(w.object, w.action) for w in sent[-1]] == TOWER
    cameras.mode_shown('ASSIST')
    assert not cameras.waypoints.isHidden()
    cameras.mission_opened(tower_mission())
    assert not cameras.waypoints.isHidden(), 'a mission does not shut it either'


def test_a_missions_list_replaces_what_path_held(cameras):
    cameras.add_waypoint('blue_block', wp.MOVE_TO)
    cameras.mission_opened(tower_mission())
    assert listed(cameras) == TOWER


def test_each_opening_gets_new_ids(cameras):
    cameras.mission_opened(tower_mission())
    first = {w.id for w in cameras.waypoints.list.items}
    cameras.mission_closed()
    cameras.mission_opened(tower_mission())
    assert not first & {w.id for w in cameras.waypoints.list.items}


def test_closing_it_takes_them_away_edited_or_not(cameras):
    cameras.mission_opened(tower_mission())
    cameras.add_waypoint('blue_block', wp.MOVE_TO)
    cameras.mission_closed()
    assert listed(cameras) == []


def test_a_mission_with_none_leaves_the_childs_own_list(cameras):
    cameras.add_waypoint('red_block', wp.PICK_UP)
    cameras.mission_opened(tower_mission('plain', waypoints=()))
    cameras.mission_closed()
    assert listed(cameras) == [('red_block', 'pick_up')]
