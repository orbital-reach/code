"""The mission schema, and the seed missions every new station starts with.

station-contracts.md section 7 names this file as what holds the seeds up:
every seed must validate at the current schema_version, and every picture it
names must exist, or the first mission a child ever opens is a broken one.
"""

import json

import pytest

from arm_station.missions import model
from arm_station.missions.store import MISSION_FILE, SEED_DIR

SEEDS = sorted(p for p in SEED_DIR.iterdir() if (p / MISSION_FILE).is_file())


def minimal(**overrides) -> dict:
    data = {'schema_version': 1, 'id': 'demo', 'name': 'Demo', 'difficulty': 2,
            'visible': True, 'created': '2026-09-19T00:00:00+00:00',
            'modified': '2026-09-19T00:00:00+00:00',
            'briefing': {'image': None, 'text': 'Go.'},
            'steps': [{'images': [], 'text': 'Do it.'}],
            'complete': {'image': None}}
    data.update(overrides)
    return data


# --- the seeds -------------------------------------------------------------

def test_there_are_seed_missions():
    assert len(SEEDS) >= 3


@pytest.mark.parametrize('seed', SEEDS, ids=lambda p: p.name)
def test_each_seed_validates_at_the_current_schema(seed):
    data = json.loads((seed / MISSION_FILE).read_text(encoding='utf-8'))
    assert data['schema_version'] == model.SCHEMA_VERSION
    mission = model.from_dict(data, seed.name)
    assert not mission.read_only
    assert data['id'] == seed.name, 'the file id and the folder name disagree'


@pytest.mark.parametrize('seed', SEEDS, ids=lambda p: p.name)
def test_every_picture_a_seed_names_is_shipped(seed):
    mission = model.from_dict(json.loads((seed / MISSION_FILE).read_text()), seed.name)
    for relative in mission.images():
        assert (seed / relative).is_file(), f'{seed.name} names a missing {relative}'


@pytest.mark.parametrize('seed', SEEDS, ids=lambda p: p.name)
def test_every_picture_a_seed_ships_is_used(seed):
    # The store prunes unreferenced pictures on the first save, so a spare
    # file here would vanish the first time a teacher touches the mission.
    mission = model.from_dict(json.loads((seed / MISSION_FILE).read_text()), seed.name)
    shipped = {str(p.relative_to(seed)) for p in (seed / 'images').rglob('*') if p.is_file()}
    assert shipped == set(mission.images())


# --- parsing ---------------------------------------------------------------

def test_a_minimal_mission_round_trips():
    mission = model.from_dict(minimal())
    assert model.from_dict(model.to_dict(mission)) == mission


def test_every_problem_is_reported_not_just_the_first():
    with pytest.raises(model.MissionError) as caught:
        model.from_dict(minimal(name='', difficulty=9, steps=[]))
    assert len(caught.value.problems) == 3


def test_a_missing_schema_version_is_refused():
    data = minimal()
    del data['schema_version']
    with pytest.raises(model.MissionError):
        model.from_dict(data)


@pytest.mark.parametrize('path', [
    '../other_mission/images/a.png',     # climbs out of the mission folder
    '/etc/passwd.png',                   # absolute
    'images\\a.png',                     # Windows separator from a USB stick
    'C:/a.png',
    'images/./a.png',
    'images/a.webp',                     # Qt5 on the Pi cannot draw it
    'images/notes.txt',
])
def test_a_picture_outside_the_mission_or_undrawable_is_refused(path):
    assert not model.is_safe_image_path(path)
    with pytest.raises(model.MissionError):
        model.from_dict(minimal(briefing={'image': path, 'text': 'x'}))


def test_ordinary_picture_paths_are_accepted():
    for path in ('images/briefing.png', 'images/steps/01_a.jpg', 'x.JPEG'):
        assert model.is_safe_image_path(path)


def test_the_folder_name_wins_over_the_id_in_the_file():
    # The folder is what a copy onto a USB stick, a rename or a delete acts
    # on, so it is the identity; the stale id is corrected on the next save.
    assert model.from_dict(minimal(id='old_name'), 'new_name').id == 'new_name'


def test_a_step_with_no_words_is_refused():
    with pytest.raises(model.MissionError):
        model.from_dict(minimal(steps=[{'images': [], 'text': '   '}]))


def test_true_is_not_a_difficulty():
    # bool is a subclass of int in Python; without care, true reads as 1.
    with pytest.raises(model.MissionError):
        model.from_dict(minimal(difficulty=True))


# --- versions ----------------------------------------------------------------

def test_a_mission_from_a_newer_station_loads_read_only():
    mission = model.from_dict(minimal(schema_version=model.SCHEMA_VERSION + 1,
                                      some_future_field={'x': 1}))
    assert mission.read_only
    assert mission.name == 'Demo'


def test_every_old_version_has_a_migration():
    for version in range(1, model.SCHEMA_VERSION):
        assert version in model.MIGRATIONS, f'no migration from {version}'


def test_migrations_run_in_order_up_to_the_current_version(monkeypatch):
    # Rehearses the first real schema change: v1 -> v2 renames a field.
    def v1_to_v2(data):
        data['name'] = data.pop('title')
        data['schema_version'] = 2
        return data

    monkeypatch.setattr(model, 'SCHEMA_VERSION', 2)
    monkeypatch.setattr(model, 'MIGRATIONS', {1: v1_to_v2})
    data = minimal(schema_version=1, title='Old Style')
    del data['name']
    mission = model.from_dict(data)
    assert mission.name == 'Old Style'
    assert not mission.read_only
    assert model.to_dict(mission)['schema_version'] == 2


def test_images_are_listed_once_in_reading_order():
    mission = model.from_dict(minimal(
        briefing={'image': 'images/a.png', 'text': ''},
        steps=[{'images': ['images/b.png', 'images/a.png'], 'text': 'x'}],
        complete={'image': 'images/c.png'}))
    assert mission.images() == ['images/a.png', 'images/b.png', 'images/c.png']


@pytest.mark.parametrize('name,slug', [
    ('Satellite Panel Pickup', 'satellite_panel_pickup'),
    ('  First   Flight! ', 'first_flight'),
    ('???', 'mission'),
    ('Ünïcode Wäll', 'unicode_wall'),
])
def test_slugify_makes_folder_safe_ids(name, slug):
    assert model.slugify(name) == slug
    assert model.ID_PATTERN.match(model.slugify(name))
