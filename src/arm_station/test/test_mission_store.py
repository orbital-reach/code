"""The mission library on disk: seeding, atomic saves, the trash, recovery.

Every test gets its own data root under tmp_path. Nothing here may touch the
real ~/.local/share/arm_station - or install/, which is the one rule the store
enforces by itself (station-contracts.md invariant 1).
"""

from dataclasses import replace
import json
import os

import pytest

from arm_station.missions import model
from arm_station.missions.store import (MISSION_FILE, OUTGOING_PREFIX, SEED_DIR,
                                        STAGING_PREFIX, MissionStore, data_root)

PNG = bytes.fromhex('89504e470d0a1a0a')     # enough of a PNG for a file copy


class Clock:
    """Stamps that advance on every call, so created/modified are checkable."""

    def __init__(self):
        self.tick = 0

    def __call__(self):
        self.tick += 1
        return f'2026-09-19T12:00:{self.tick:02d}+00:00'


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds', clock=Clock())


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / 'Rocket Photo.PNG'
    path.write_bytes(PNG)
    return path


def draft(mission_id='demo', **overrides):
    fields = dict(id=mission_id, name='Demo', difficulty=2, briefing_text='Go.',
                  steps=(model.Step(text='Do it.'),))
    fields.update(overrides)
    return model.Mission(**fields)


def write_seed(folder, mission_id, name='Seed', created=''):
    (folder / mission_id).mkdir(parents=True)
    data = model.to_dict(replace(draft(mission_id, name=name), created=created))
    (folder / mission_id / MISSION_FILE).write_text(json.dumps(data))


# --- where it lives ----------------------------------------------------------

def test_the_data_root_follows_the_contract(monkeypatch, tmp_path):
    monkeypatch.setenv('ARM_STATION_DATA', str(tmp_path / 'elsewhere'))
    assert data_root() == tmp_path / 'elsewhere'
    monkeypatch.delenv('ARM_STATION_DATA')
    monkeypatch.setenv('HOME', str(tmp_path))
    assert data_root() == tmp_path / '.local' / 'share' / 'arm_station'


def test_a_root_inside_a_colcon_install_tree_is_refused(tmp_path):
    # colcon marks install/, build/ and log/ with COLCON_IGNORE. A mission
    # library there would be deleted by the next colcon build.
    install = tmp_path / 'ws' / 'install'
    install.mkdir(parents=True)
    (install / 'COLCON_IGNORE').touch()
    with pytest.raises(ValueError, match='colcon'):
        MissionStore(install / 'arm_station' / 'share' / 'data')


# --- saving ------------------------------------------------------------------

def test_a_saved_mission_loads_back(store):
    written = store.save(draft(), new=True)
    assert store.load('demo') == written
    assert written.created and written.modified


def test_saving_stamps_modified_but_keeps_created(store):
    first = store.save(draft(), new=True)
    second = store.save(replace(first, name='Renamed'))
    assert second.created == first.created
    assert second.modified > first.modified


def test_a_new_mission_never_overwrites_one_with_the_same_id(store):
    store.save(draft(name='Original'), new=True)
    with pytest.raises(model.MissionError):
        store.save(draft(name='Impostor'), new=True)
    assert store.load('demo').name == 'Original'


def test_an_invalid_mission_is_refused_and_leaves_nothing_behind(store):
    with pytest.raises(model.MissionError):
        store.save(draft(steps=()), new=True)
    assert list(store.missions_dir.iterdir()) == []


def test_a_read_only_mission_is_never_saved(store):
    with pytest.raises(model.MissionError):
        store.save(replace(draft(), read_only=True), new=True)


def test_pictures_are_copied_in_with_the_save(store, picture):
    relative = store.new_image_path('demo', picture.name)
    assert relative == 'images/rocket_photo.png'
    mission = store.save(draft(briefing_image=relative), {relative: picture}, new=True)
    assert store.image_file(mission, relative).read_bytes() == PNG


def test_a_picture_name_is_never_reused(store, picture):
    first = store.new_image_path('demo', picture.name)
    store.save(draft(briefing_image=first), {first: picture}, new=True)
    second = store.new_image_path('demo', picture.name)
    third = store.new_image_path('demo', picture.name, taken={second})
    assert len({first, second, third}) == 3


def test_a_replaced_picture_does_not_linger(store, picture):
    old = 'images/old.png'
    mission = store.save(draft(briefing_image=old), {old: picture}, new=True)
    new = 'images/new.png'
    store.save(replace(mission, briefing_image=new), {new: picture})
    folder = store.mission_dir('demo') / 'images'
    assert sorted(p.name for p in folder.iterdir()) == ['new.png']


def test_a_failed_save_leaves_the_old_mission_intact(store, tmp_path):
    store.save(draft(name='Before'), new=True)
    with pytest.raises(OSError):
        store.save(replace(draft(), name='After', briefing_image='images/x.png'),
                   {'images/x.png': tmp_path / 'does_not_exist.png'})
    assert store.load('demo').name == 'Before'
    assert not any(p.name.startswith('.') for p in store.missions_dir.iterdir())


def test_visibility_is_saved(store):
    store.save(draft(), new=True)
    store.set_visible('demo', False)
    assert store.load('demo').visible is False


# --- deleting --------------------------------------------------------------

def test_delete_moves_the_mission_to_the_trash(store, picture):
    store.save(draft(briefing_image='images/a.png'), {'images/a.png': picture}, new=True)
    target = store.delete('demo')
    assert not store.mission_dir('demo').exists()
    assert target.parent == store.trash_dir
    assert (target / 'images' / 'a.png').is_file(), 'a grown-up must be able to restore it'


def test_deleting_twice_keeps_both_copies(store):
    for _ in range(2):
        store.save(draft(), new=True)
        store.delete('demo')
    assert len(list(store.trash_dir.iterdir())) == 2


# --- the library -------------------------------------------------------------

def test_one_broken_mission_costs_one_mission(store):
    store.save(draft('good'), new=True)
    (store.missions_dir / 'bad').mkdir()
    (store.missions_dir / 'bad' / MISSION_FILE).write_text('{not json')
    (store.missions_dir / 'empty').mkdir()
    library = store.load_all()
    assert [m.id for m in library.missions] == ['good']
    assert sorted(p.mission_id for p in library.problems) == ['bad', 'empty']


def test_a_newer_mission_is_listed_read_only(store):
    folder = store.missions_dir / 'future'
    folder.mkdir()
    data = model.to_dict(draft('future'))
    data['schema_version'] = model.SCHEMA_VERSION + 1
    (folder / MISSION_FILE).write_text(json.dumps(data))
    (mission,) = store.load_all().missions
    assert mission.read_only


def test_unique_ids_do_not_collide(store):
    store.save(draft('first_flight'), new=True)
    assert store.unique_id('First Flight') == 'first_flight_2'


# --- recovery ------------------------------------------------------------------

def test_a_swap_cut_off_between_its_renames_is_put_back(store, tmp_path):
    store.save(draft(name='Survivor'), new=True)
    os.rename(store.mission_dir('demo'), store.missions_dir / f'{OUTGOING_PREFIX}demo-abcd1234')
    recovered = MissionStore(store.root, seed_dir=tmp_path / 'no_seeds')
    assert recovered.load('demo').name == 'Survivor'


def test_leftover_scratch_folders_are_cleared(store, tmp_path):
    store.save(draft(name='Current'), new=True)
    (store.missions_dir / f'{STAGING_PREFIX}demo-00000000').mkdir()
    (store.missions_dir / f'{OUTGOING_PREFIX}demo-11111111').mkdir()
    MissionStore(store.root, seed_dir=tmp_path / 'no_seeds')
    assert [p.name for p in store.missions_dir.iterdir()] == ['demo']
    assert store.load('demo').name == 'Current'


# --- seeding -------------------------------------------------------------------

def test_the_real_seeds_are_copied_out_on_first_run(tmp_path):
    store = MissionStore(tmp_path / 'data')
    copied = store.ensure_seeded()
    shipped = sorted(p.name for p in SEED_DIR.iterdir() if (p / MISSION_FILE).is_file())
    # Without this, the assertion below passes when SEED_DIR is missing
    # entirely - both sides are empty. That is not hypothetical: setup.py
    # once shipped no seeds at all and this test stayed green. See
    # test_packaging.py, which holds up the install side.
    assert shipped, 'no seed missions found on disk'
    assert copied == shipped
    library = store.load_all()
    assert sorted(m.id for m in library.missions) == shipped
    assert library.problems == ()


def test_a_deleted_seed_stays_deleted(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds)
    store.ensure_seeded()
    store.delete('alpha')
    assert store.ensure_seeded() == []
    assert not store.mission_dir('alpha').exists()


def test_a_seed_added_by_a_later_build_still_arrives(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds)
    store.ensure_seeded()
    write_seed(seeds, 'bravo')
    assert store.ensure_seeded() == ['bravo']


def test_seeding_never_overwrites_a_teachers_mission(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha', name='From the seed')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds)
    store.save(draft('alpha', name='The teacher wrote this'), new=True)
    assert store.ensure_seeded() == []
    assert store.load('alpha').name == 'The teacher wrote this'


def test_premade_names_each_seed_by_id_and_created(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha')
    write_seed(seeds, 'bravo')
    (seeds / 'broken').mkdir()
    (seeds / 'broken' / MISSION_FILE).write_text('{not json')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds)
    created = json.loads((seeds / 'alpha' / MISSION_FILE).read_text())['created']
    assert store.premade() == {('alpha', created), ('bravo', created)}


def test_an_edited_seed_stays_premade_and_a_new_mission_does_not(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha', created='2026-09-19T00:00:00+00:00')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds, clock=Clock())
    store.ensure_seeded()
    edited = store.save(replace(store.load('alpha'), name='Edited'))
    made = store.save(draft('bravo'), new=True)
    assert (edited.id, edited.created) in store.premade()
    assert (made.id, made.created) not in store.premade()


def test_every_shipped_seed_has_its_created_stamp(tmp_path):
    """
    Keep the seeds' `created`, which the custom tab tells them apart by.

    Without one, `save` stamps it on the first edit, and the custom tab
    (search.in_group) would then take an edited seed for a teacher's own.
    """
    for folder in SEED_DIR.iterdir():
        if (folder / MISSION_FILE).is_file():
            data = json.loads((folder / MISSION_FILE).read_text(encoding='utf-8'))
            assert data.get('created'), folder.name


def test_no_seed_folder_means_nothing_is_premade(tmp_path):
    assert MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'none').premade() == set()


def test_seeds_are_copies_not_links(tmp_path):
    seeds = tmp_path / 'seeds'
    write_seed(seeds, 'alpha')
    store = MissionStore(tmp_path / 'data', seed_dir=seeds)
    store.ensure_seeded()
    store.save(replace(store.load('alpha'), name='Edited'))
    assert json.loads((seeds / 'alpha' / MISSION_FILE).read_text())['name'] == 'Seed'


# --- restoring from the trash --------------------------------------------------

def test_a_deleted_mission_can_be_put_back(store):
    store.save(draft('alpha', name='Alpha'), new=True)
    trashed = store.delete('alpha')
    assert not store.mission_dir('alpha').exists()

    restored = store.restore(trashed)
    assert restored.id == 'alpha'
    assert restored.name == 'Alpha'
    assert store.load('alpha').name == 'Alpha'
    assert not trashed.exists()


def test_restoring_keeps_the_pictures(store, tmp_path):
    source = tmp_path / 'pic.png'
    source.write_bytes(b'not really a png, but a file')
    store.save(replace(draft('alpha'), briefing_image='images/pic.png'),
               {'images/pic.png': source}, new=True)
    trashed = store.delete('alpha')
    store.restore(trashed)
    assert (store.mission_dir('alpha') / 'images' / 'pic.png').is_file()


def test_a_mission_cannot_be_restored_over_a_new_one_with_its_id(store):
    store.save(draft('alpha', name='The first one'), new=True)
    trashed = store.delete('alpha')
    store.save(draft('alpha', name='A different one'), new=True)

    with pytest.raises(model.MissionError):
        store.restore(trashed)
    assert store.load('alpha').name == 'A different one'
    assert (trashed / MISSION_FILE).is_file(), 'the trashed copy must survive'


def test_restoring_something_that_is_not_a_mission_is_refused(store, tmp_path):
    junk = tmp_path / 'junk-20260101T000000'
    junk.mkdir()
    with pytest.raises(model.MissionError):
        store.restore(junk)
