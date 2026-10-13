"""Authoring a mission: the form, its validation, and the pictures.

The file picker is a real modal dialog, which is the one thing a headless test
cannot drive - so `MissionEditor.pick_file` is injected and these tests hand in
a function that returns a path. That indirection is the only reason this file
can exist at all, which is why `test_the_picker_is_replaceable` pins it.
"""

from pathlib import Path

import pytest
from PyQt5.QtGui import QImage

from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.ui.mission_editor import MissionEditor, READ_ONLY_TEXT


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


@pytest.fixture
def picture(tmp_path):
    """A real decodable picture, since import_picture actually decodes."""
    path = tmp_path / 'rover.png'
    QImage(40, 30, QImage.Format_RGB888).save(str(path), 'PNG')
    return path


@pytest.fixture
def editor(store, qapp):
    editor = MissionEditor(store)
    editor.pick_file = lambda _parent: None
    return editor


def fill(editor, name='Satellite Grab', briefing='Go and get it', steps=('reach out',)):
    editor.name_edit.setText(name)
    editor.briefing_edit.setPlainText(briefing)
    while len(editor.step_rows) < len(steps):
        editor.add_step()
    for row, text in zip(editor.step_rows, steps):
        row.text_edit.setPlainText(text)
    return editor


# --- a new mission ---------------------------------------------------------

def test_a_blank_editor_starts_with_one_step(editor):
    assert editor.is_new
    assert len(editor.step_rows) == 1
    assert editor.title == 'NEW MISSION'


def test_saving_a_filled_form_writes_a_mission(editor, store):
    fill(editor)
    assert editor.save() is True
    written = store.load('satellite_grab')
    assert written.name == 'Satellite Grab'
    assert written.briefing_text == 'Go and get it'
    assert [s.text for s in written.steps] == ['reach out']


def test_saving_announces_the_mission(editor):
    saved = []
    editor.saved.connect(saved.append)
    fill(editor)
    editor.save()
    assert [m.id for m in saved] == ['satellite_grab']


def test_the_difficulty_dropdown_is_saved(editor, store):
    fill(editor)
    editor.difficulty_box.setCurrentIndex(3)      # 1-based level 4
    editor.save()
    assert store.load('satellite_grab').difficulty == 4


def test_two_missions_with_the_same_name_get_different_folders(editor, store):
    fill(editor)
    editor.save()
    editor.load(None)
    fill(editor)
    editor.save()
    assert sorted(m.id for m in store.load_all().missions) == [
        'satellite_grab', 'satellite_grab_2']


# --- validation, all of it at once -----------------------------------------

def test_a_nameless_mission_is_refused(editor, store):
    fill(editor, name='   ')
    assert editor.save() is False
    assert editor.problems and store.load_all().missions == ()


def test_a_blank_name_does_not_become_a_folder_called_mission(editor, store):
    """slugify('') is 'mission', so the name check has to come first."""
    fill(editor, name='')
    editor.save()
    assert not store.mission_dir('mission').exists()


def test_a_step_with_no_words_is_refused_and_says_which(editor):
    fill(editor, steps=('first', ''))
    assert editor.save() is False
    assert any('step 2' in problem for problem in editor.problems)


def test_every_problem_is_reported_at_once(editor):
    """A teacher should not save four times to find four mistakes."""
    fill(editor, steps=('', ''))
    editor.save()
    assert len(editor.problems) >= 2


def test_a_successful_save_clears_the_problems(editor):
    fill(editor, steps=('',))
    editor.save()
    assert editor.problems
    editor.step_rows[0].text_edit.setPlainText('now it says something')
    assert editor.save() is True
    assert editor.problems == []


# --- steps -----------------------------------------------------------------

def test_steps_can_be_added_and_removed(editor):
    editor.add_step()
    editor.add_step()
    assert len(editor.step_rows) == 3
    editor.remove_step(editor.step_rows[1])
    assert len(editor.step_rows) == 2


def test_the_last_step_cannot_be_removed(editor):
    """A mission needs at least one step, so the button goes away."""
    assert len(editor.step_rows) == 1
    editor.remove_step(editor.step_rows[0])
    assert len(editor.step_rows) == 1
    assert not editor.step_rows[0].remove_button.isVisible()


def test_removing_a_step_renumbers_the_rest(editor):
    editor.add_step()
    editor.add_step()
    editor.remove_step(editor.step_rows[0])
    assert [row.heading.text() for row in editor.step_rows] == ['STEP 1', 'STEP 2']


# --- pictures --------------------------------------------------------------

def test_the_picker_is_replaceable(editor, picture):
    """The whole headless story depends on this staying injectable."""
    asked = []
    editor.pick_file = lambda parent: asked.append(parent) or str(picture)
    editor.briefing_picture.choose_button.click()
    assert asked, 'the editor never called pick_file'
    assert editor.briefing_picture.has_picture


def test_a_chosen_picture_is_copied_into_the_mission(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    fill(editor)
    assert editor.save() is True

    written = store.load('satellite_grab')
    assert written.briefing_image is not None
    assert (store.mission_dir('satellite_grab') / written.briefing_image).is_file()


def test_the_original_file_is_never_referenced(editor, store, picture):
    """Missions travel on USB sticks; an absolute path would not survive."""
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    fill(editor)
    editor.save()
    image = store.load('satellite_grab').briefing_image
    assert not Path(image).is_absolute()
    assert model.is_safe_image_path(image)


def test_a_step_can_have_its_own_picture(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.step_rows[0].picture.choose_button.click()
    fill(editor)
    editor.save()
    steps = store.load('satellite_grab').steps
    assert len(steps[0].images) == 1


def test_two_pictures_do_not_land_on_the_same_path(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    editor.step_rows[0].picture.choose_button.click()
    editor.complete_picture.choose_button.click()
    fill(editor)
    assert editor.save() is True

    mission = store.load('satellite_grab')
    paths = mission.images()
    assert len(paths) == 3, f'pictures collided: {paths}'
    for relative in paths:
        assert (store.mission_dir(mission.id) / relative).is_file()


def test_a_file_that_is_not_a_picture_is_reported_not_crashed(editor, tmp_path):
    junk = tmp_path / 'notes.png'          # a PNG name over non-picture bytes
    junk.write_text('this is not a picture', encoding='utf-8')
    editor.pick_file = lambda _parent: str(junk)
    editor.briefing_picture.choose_button.click()
    assert editor.problems
    assert not editor.briefing_picture.has_picture


def test_cancelling_the_picker_changes_nothing(editor):
    editor.pick_file = lambda _parent: None
    editor.briefing_picture.choose_button.click()
    assert not editor.briefing_picture.has_picture
    assert editor.problems == []


def test_a_picture_can_be_taken_off_again(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    editor.briefing_picture.clear()
    fill(editor)
    editor.save()
    assert store.load('satellite_grab').briefing_image is None


# --- editing something that exists -----------------------------------------

def test_editing_loads_the_mission_into_the_form(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    fill(editor, name='First Draft', steps=('one', 'two'))
    editor.save()

    editor.load(store.load('first_draft'))
    assert editor.is_new is False
    assert editor.title == 'EDIT MISSION'
    assert editor.name_edit.text() == 'First Draft'
    assert len(editor.step_rows) == 2
    assert editor.briefing_picture.has_picture


def test_editing_keeps_the_same_folder(editor, store):
    fill(editor, name='First Draft')
    editor.save()
    editor.load(store.load('first_draft'))
    editor.name_edit.setText('Renamed Entirely')
    editor.save()

    assert [m.id for m in store.load_all().missions] == ['first_draft']
    assert store.load('first_draft').name == 'Renamed Entirely'


def test_editing_keeps_a_picture_nobody_touched(editor, store, picture):
    editor.pick_file = lambda _parent: str(picture)
    editor.briefing_picture.choose_button.click()
    fill(editor, name='Keeper')
    editor.save()
    before = store.load('keeper').briefing_image

    editor.load(store.load('keeper'))
    editor.briefing_edit.setPlainText('different words')
    editor.save()

    after = store.load('keeper')
    assert after.briefing_image == before
    assert (store.mission_dir('keeper') / after.briefing_image).is_file()


def test_editing_preserves_whether_it_was_hidden(editor, store):
    fill(editor, name='Quiet One')
    editor.save()
    store.set_visible('quiet_one', False)

    editor.load(store.load('quiet_one'))
    editor.save()
    assert store.load('quiet_one').visible is False


def test_a_read_only_mission_refuses_to_save_and_says_why(editor, store):
    fill(editor, name='From The Future')
    editor.save()
    from dataclasses import replace
    editor.load(replace(store.load('from_the_future'), read_only=True))

    assert READ_ONLY_TEXT in editor.problems
    assert editor.save() is False


# --- no store --------------------------------------------------------------

def test_an_editor_with_nowhere_to_save_says_so(qapp):
    editor = MissionEditor(None)
    editor.pick_file = lambda _parent: None
    fill(editor)
    assert editor.save() is False
    assert editor.problems


def test_the_picture_picker_is_qts_own_on_the_top_level_window(editor, monkeypatch):
    """The native one attaches to the inner panel that asked, and GNOME can
    stack it behind the station: the colour picker froze it that way on
    2026-10-12 (test_lights_station.py)."""
    from PyQt5.QtWidgets import QFileDialog
    from arm_station.ui.mission_editor import _ask_for_a_picture
    seen = {}

    def fake(parent, caption, directory, filter_, options=None):
        seen.update(parent=parent, options=options)
        return '', ''

    monkeypatch.setattr(QFileDialog, 'getOpenFileName', fake)
    assert _ask_for_a_picture(editor.briefing_picture) is None
    assert seen['parent'] is editor.briefing_picture.window() and seen['parent'].isWindow()
    assert seen['options'] & QFileDialog.DontUseNativeDialog
