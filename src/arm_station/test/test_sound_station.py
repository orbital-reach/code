"""Sound in the station (D-033): a mission's songs, LISTEN, and Options' song.

The station's side only: what is saved, what is drawn, and what would be
sent to the sound node. test_sound.py has the node, the voice and the
player. Pickers are injected as everywhere else in the editor, and every
test points ~/.config at tmp_path, so none reads or writes the real choice.
"""

from dataclasses import replace
import json
from pathlib import Path
import re
import time

import pytest

from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.sound import library, state
from arm_station.ui import mission_view as view_module
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_panel import (LISTEN_TEXT, MissionPanel, PAGE_SELECT,
                                          STOP_LISTENING_TEXT)
from arm_station.ui.mission_view import (IDLE_MUSIC_TEXT, MissionView, NO_MUSIC_TEXT,
                                         song_title)

MP3_HEAD = b'ID3\x04\x00\x00\x00\x00\x00\x00\x00\x00'


def song(folder, name='Space Song.mp3', head=MP3_HEAD) -> Path:
    path = Path(folder) / name
    path.write_bytes(head + b'\x00' * 300)
    return path


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """Options' choice goes to tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


def draft(mission_id='alpha', name='Alpha Run', steps=('one', 'two'), music=None,
          complete_music=None):
    return model.Mission(id=mission_id, name=name, briefing_text='Fly the arm to the part.',
                         steps=tuple(model.Step(text=t) for t in steps), music=music,
                         complete_music=complete_music)


# --- the mission file ----------------------------------------------------------

def test_a_version_2_mission_has_no_music_and_saves_at_the_current_version():
    data = model.to_dict(draft())
    data['schema_version'] = 2
    del data['music']
    mission = model.from_dict(data, 'alpha')
    assert mission.music is None
    # Music came in at 3; a later version must carry it on, not pin it.
    assert model.to_dict(mission)['schema_version'] == model.SCHEMA_VERSION >= 3


def test_every_seed_is_at_the_current_version_with_no_music():
    seeds = Path(model.__file__).resolve().parent.parent / 'missions_seed'
    paths = sorted(seeds.glob('*/mission.json'))
    assert paths
    for path in paths:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data['schema_version'] == model.SCHEMA_VERSION, path
        assert data['music'] is None, path
        assert data['complete']['music'] is None, path


def test_music_survives_a_save_and_load():
    data = model.to_dict(draft(music='music/theme.mp3'))
    assert model.from_dict(data, 'alpha').music == 'music/theme.mp3'


# The finished page's song (D-033, amended 2026-11-11): schema 7.

def test_a_version_6_mission_has_no_finish_song_and_saves_at_the_current_version():
    data = model.to_dict(draft(music='music/theme.mp3'))
    data['schema_version'] = 6
    del data['complete']['music']
    mission = model.from_dict(data, 'alpha')
    assert mission.complete_music is None and mission.music == 'music/theme.mp3'
    # The finish song came in at 7; a later version must carry it on.
    assert model.to_dict(mission)['schema_version'] == model.SCHEMA_VERSION >= 7


def test_a_version_6_mission_with_no_complete_at_all_still_loads():
    data = model.to_dict(draft())
    data['schema_version'] = 6
    del data['complete']
    assert model.from_dict(data, 'alpha').complete_music is None


def test_a_version_6_complete_that_is_not_an_object_is_said_not_crashed_on():
    data = model.to_dict(draft())
    data['schema_version'] = 6
    data['complete'] = 'images/done.png'
    with pytest.raises(model.MissionError, match='complete must be an object'):
        model.from_dict(data, 'alpha')


def test_the_finish_song_is_kept_under_complete_and_survives_a_save_and_load():
    data = model.to_dict(draft(music='music/theme.mp3', complete_music='music/hooray.mp3'))
    assert data['complete'] == {'image': None, 'music': 'music/hooray.mp3'}
    mission = model.from_dict(data, 'alpha')
    assert mission.complete_music == 'music/hooray.mp3'
    assert mission.songs() == ['music/theme.mp3', 'music/hooray.mp3']


def test_one_file_for_both_songs_is_listed_once():
    assert draft(music='music/a.mp3', complete_music='music/a.mp3').songs() == ['music/a.mp3']
    assert draft().songs() == []


@pytest.mark.parametrize('bad', ['../hooray.mp3', '/home/x/hooray.mp3', 'music/hooray.txt',
                                 'music\\hooray.mp3', 'C:/hooray.mp3'])
def test_a_finish_song_outside_the_mission_or_not_a_song_is_refused(bad):
    data = model.to_dict(draft())
    data['complete']['music'] = bad
    with pytest.raises(model.MissionError,
                       match='complete music .* is not a sound file inside the mission folder'):
        model.from_dict(data, 'alpha')


@pytest.mark.parametrize('bad', ['../theme.mp3', '/home/x/theme.mp3', 'music/theme.txt',
                                 'music\\theme.mp3', 'C:/theme.mp3'])
def test_music_outside_the_mission_or_not_a_song_is_refused(bad):
    data = model.to_dict(draft())
    data['music'] = bad
    with pytest.raises(model.MissionError, match='not a sound file inside the mission folder'):
        model.from_dict(data, 'alpha')


def test_the_store_copies_a_song_into_music(store, tmp_path):
    source = song(tmp_path)
    store.save(draft(music='music/space_song.mp3'), new=True,
               new_music={'music/space_song.mp3': source})
    written = store.mission_dir('alpha') / 'music' / 'space_song.mp3'
    assert written.read_bytes() == source.read_bytes()
    assert store.music_file(store.load('alpha')) == written


def test_a_replaced_song_does_not_linger(store, tmp_path):
    store.save(draft(music='music/a.mp3'), new=True, new_music={'music/a.mp3': song(tmp_path)})
    store.save(draft(music='music/b.mp3'), new_music={'music/b.mp3': song(tmp_path)})
    assert [p.name for p in (store.mission_dir('alpha') / 'music').iterdir()] == ['b.mp3']


def test_removing_the_song_removes_the_file(store, tmp_path):
    store.save(draft(music='music/a.mp3'), new=True, new_music={'music/a.mp3': song(tmp_path)})
    store.save(draft(music=None))
    assert not (store.mission_dir('alpha') / 'music' / 'a.mp3').exists()
    assert store.music_file(store.load('alpha')) is None


def test_the_store_refuses_a_song_path_that_climbs_out(store, tmp_path):
    with pytest.raises(model.MissionError, match='music'):
        store.save(draft(), new=True, new_music={'../evil.mp3': song(tmp_path)})


def test_the_store_keeps_both_songs(store, tmp_path):
    store.save(draft(music='music/a.mp3', complete_music='music/b.mp3'), new=True,
               new_music={'music/a.mp3': song(tmp_path, 'a.mp3'),
                          'music/b.mp3': song(tmp_path, 'b.mp3')})
    mission = store.load('alpha')
    folder = store.mission_dir('alpha') / 'music'
    assert sorted(p.name for p in folder.iterdir()) == ['a.mp3', 'b.mp3']
    assert store.music_file(mission) == folder / 'a.mp3'
    assert store.complete_music_file(mission) == folder / 'b.mp3'


def test_removing_the_finish_song_removes_its_file_and_keeps_the_other(store, tmp_path):
    store.save(draft(music='music/a.mp3', complete_music='music/b.mp3'), new=True,
               new_music={'music/a.mp3': song(tmp_path, 'a.mp3'),
                          'music/b.mp3': song(tmp_path, 'b.mp3')})
    store.save(draft(music='music/a.mp3'))
    mission = store.load('alpha')
    assert [p.name for p in (store.mission_dir('alpha') / 'music').iterdir()] == ['a.mp3']
    assert store.complete_music_file(mission) is None


def test_removing_the_background_song_keeps_the_finish_song(store, tmp_path):
    store.save(draft(music='music/a.mp3', complete_music='music/b.mp3'), new=True,
               new_music={'music/a.mp3': song(tmp_path, 'a.mp3'),
                          'music/b.mp3': song(tmp_path, 'b.mp3')})
    store.save(draft(complete_music='music/b.mp3'))
    assert [p.name for p in (store.mission_dir('alpha') / 'music').iterdir()] == ['b.mp3']


def test_the_store_refuses_a_finish_song_that_climbs_out(store):
    with pytest.raises(model.MissionError, match='complete music'):
        store.save(draft(complete_music='../evil.mp3'), new=True)


def test_pictures_are_still_pruned_beside_music(store, tmp_path):
    from PyQt5.QtGui import QImage
    picture = tmp_path / 'p.png'
    QImage(4, 4, QImage.Format_RGB888).save(str(picture), 'PNG')
    store.save(replace(draft(), briefing_image='images/p.png'), new=True,
               new_images={'images/p.png': picture})
    store.save(draft())
    assert not (store.mission_dir('alpha') / 'images' / 'p.png').exists()


# --- the editor -----------------------------------------------------------------

@pytest.fixture
def editor(store, qapp):
    editor = MissionEditor(store)
    editor.pick_file = lambda _parent: None
    editor.pick_music = lambda _parent: None
    return editor


def fill(editor, name='Satellite Grab'):
    editor.name_edit.setText(name)
    editor.briefing_edit.setPlainText('Go and get it')
    editor.step_rows[0].text_edit.setPlainText('reach out')
    return editor


def test_a_chosen_song_is_saved_into_the_mission_under_its_own_name(editor, store, tmp_path):
    editor.pick_music = lambda _parent: str(song(tmp_path, 'Rocket Theme.mp3'))
    fill(editor)
    editor.music.choose_button.click()
    assert editor.save(), editor.problems
    mission = store.load('satellite_grab')
    assert mission.music == 'music/rocket_theme.mp3'
    assert store.music_file(mission).is_file()


def test_the_teachers_file_is_never_touched_or_referenced(editor, store, tmp_path):
    source = song(tmp_path, 'theme.mp3')
    before = source.read_bytes()
    editor.pick_music = lambda _parent: str(source)
    fill(editor)
    editor.music.choose_button.click()
    editor.save()
    assert source.read_bytes() == before
    assert str(tmp_path / 'theme.mp3') not in json.dumps(model.to_dict(store.load('satellite_grab')))


def test_a_file_that_is_not_a_song_is_said_not_staged(editor, tmp_path):
    editor.pick_music = lambda _parent: str(song(tmp_path, 'homework.mp3', head=b'%PDF-1.7 abc'))
    editor.music.choose_button.click()
    assert not editor.music.has_picture
    assert any('does not look like a music file' in p for p in editor.problems)


def test_an_edited_mission_shows_its_song_and_can_drop_it(editor, store, tmp_path):
    store.save(draft(music='music/a.mp3'), new=True, new_music={'music/a.mp3': song(tmp_path)})
    editor.load(store.load('alpha'))
    assert editor.music.name_label.text() == 'a.mp3'
    assert editor.music.choose_button.text() == 'Change music'
    editor.music.clear_button.click()
    assert editor.save(), editor.problems
    assert store.load('alpha').music is None


def test_cancelling_the_music_picker_changes_nothing(editor):
    editor.music.choose_button.click()
    assert not editor.music.has_picture and not editor.problems


def test_a_finish_song_is_saved_beside_the_background_music(editor, store, tmp_path):
    editor.pick_music = lambda _parent: str(song(tmp_path, 'Rocket Theme.mp3'))
    fill(editor)
    editor.music.choose_button.click()
    editor.pick_music = lambda _parent: str(song(tmp_path, 'Hooray.mp3'))
    editor.complete_music.choose_button.click()
    assert editor.save(), editor.problems
    mission = store.load('satellite_grab')
    assert mission.music == 'music/rocket_theme.mp3'
    assert mission.complete_music == 'music/hooray.mp3'
    assert store.complete_music_file(mission).is_file()


def test_a_finish_song_alone_leaves_the_mission_without_background_music(editor, store,
                                                                         tmp_path):
    editor.pick_music = lambda _parent: str(song(tmp_path, 'Hooray.mp3'))
    fill(editor)
    editor.complete_music.choose_button.click()
    assert editor.save(), editor.problems
    mission = store.load('satellite_grab')
    assert mission.music is None and mission.complete_music == 'music/hooray.mp3'


def test_two_songs_with_one_file_name_do_not_land_on_one_path(editor, store, tmp_path):
    (tmp_path / 'one').mkdir()
    (tmp_path / 'two').mkdir()
    first = song(tmp_path / 'one', 'theme.mp3', head=MP3_HEAD)
    second = song(tmp_path / 'two', 'theme.mp3', head=b'OggS' + b'\x00' * 8)
    fill(editor)
    editor.pick_music = lambda _parent: str(first)
    editor.music.choose_button.click()
    editor.pick_music = lambda _parent: str(second)
    editor.complete_music.choose_button.click()
    assert editor.save(), editor.problems
    mission = store.load('satellite_grab')
    assert {mission.music, mission.complete_music} == {'music/theme.mp3', 'music/theme_2.mp3'}
    assert store.music_file(mission).read_bytes() == first.read_bytes()
    assert store.complete_music_file(mission).read_bytes() == second.read_bytes()


def test_an_edited_mission_shows_its_finish_song_and_can_drop_it(editor, store, tmp_path):
    store.save(draft(music='music/a.mp3', complete_music='music/b.mp3'), new=True,
               new_music={'music/a.mp3': song(tmp_path, 'a.mp3'),
                          'music/b.mp3': song(tmp_path, 'b.mp3')})
    editor.load(store.load('alpha'))
    assert editor.complete_music.name_label.text() == 'b.mp3'
    assert editor.complete_music.choose_button.text() == 'Change music'
    editor.complete_music.clear_button.click()
    assert editor.save(), editor.problems
    mission = store.load('alpha')
    assert mission.complete_music is None and mission.music == 'music/a.mp3'


def test_a_new_mission_has_no_finish_song(editor, store, tmp_path):
    store.save(draft(complete_music='music/b.mp3'), new=True,
               new_music={'music/b.mp3': song(tmp_path, 'b.mp3')})
    editor.load(store.load('alpha'))
    editor.load(None)
    assert not editor.complete_music.has_picture


def test_a_bad_finish_song_is_said_not_staged(editor, tmp_path):
    editor.pick_music = lambda _parent: str(song(tmp_path, 'homework.mp3', head=b'%PDF-1.7 abc'))
    editor.complete_music.choose_button.click()
    assert not editor.complete_music.has_picture
    assert any('does not look like a music file' in p for p in editor.problems)


def test_the_music_picker_is_qts_own_on_the_top_level_window(editor, monkeypatch):
    """The native one can hide behind the station and freeze it (2026-10-12)."""
    from PyQt5.QtWidgets import QFileDialog
    from arm_station.ui.mission_editor import ask_for_music
    seen = {}

    def fake(parent, caption, directory, filter_, options=None):
        seen.update(parent=parent, options=options, filter=filter_)
        return '', ''
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', fake)
    assert ask_for_music(editor.music) is None
    assert seen['parent'] is editor.music.window() and seen['parent'].isWindow()
    assert seen['options'] & QFileDialog.DontUseNativeDialog
    assert '*.mp3' in seen['filter']


# --- LISTEN ------------------------------------------------------------------------

@pytest.fixture
def panel(store, qapp):
    store.save(draft(steps=('Reach out.', 'Grab it.')), new=True)
    panel = MissionPanel(store)
    panel.said, panel.stops = [], []
    panel.speak_requested.connect(panel.said.append)
    panel.stop_speaking_requested.connect(lambda: panel.stops.append(True))
    return panel


def open_mission(panel):
    panel.start_mission(panel.select_view.missions_shown[0])


def buttons(panel):
    return [page.speak_button for page in panel.flow_pages]


def test_listen_is_hidden_until_the_sound_node_has_a_voice(panel):
    assert all(b.isHidden() for b in buttons(panel))
    panel.set_sound_state(state.READY)
    assert not any(b.isHidden() for b in buttons(panel))
    panel.set_sound_state(state.NO_VOICE)
    assert all(b.isHidden() for b in buttons(panel))


def test_a_state_this_station_does_not_know_hides_listen(panel):
    panel.set_sound_state(state.READY)
    panel.set_sound_state('SINGING')
    assert all(b.isHidden() for b in buttons(panel))


def test_listen_becomes_stop_while_the_voice_reads(panel):
    panel.set_sound_state(state.SPEAKING)
    assert {b.text() for b in buttons(panel)} == {STOP_LISTENING_TEXT}
    panel.set_sound_state(state.READY)
    assert {b.text() for b in buttons(panel)} == {LISTEN_TEXT}


def test_listen_reads_the_briefing(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.briefing_page.speak_button.click()
    assert panel.said == ['Alpha Run.\nFly the arm to the part.']


def test_listen_reads_the_step_with_its_number(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.next_step()
    panel.step_page.speak_button.click()
    assert panel.said == ['Step 1 of 2.\nReach out.']


def test_listen_reads_the_finish(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    for _ in range(3):
        panel.next_step()
    panel.complete_page.speak_button.click()
    assert panel.said == ['Mission accomplished.\nAlpha Run']


def test_stop_stops_rather_than_reading_again(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.briefing_page.speak_button.click()
    panel.set_sound_state(state.SPEAKING)
    panel.briefing_page.speak_button.click()
    assert len(panel.said) == 1 and panel.stops == [True]


def test_next_stops_the_reading_even_before_the_node_says_speaking(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.briefing_page.speak_button.click()
    panel.next_step()
    assert panel.stops == [True]


def test_turning_pages_without_listen_sends_no_stop(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.next_step()
    panel.previous_step()
    panel.back_to_select()
    assert panel.stops == []


def test_back_to_the_list_stops_a_reading(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.briefing_page.speak_button.click()
    panel.set_sound_state(state.SPEAKING)
    panel.back_to_select()
    assert panel.page == PAGE_SELECT and panel.stops == [True]


def test_a_reading_that_finished_needs_no_stop(panel):
    panel.set_sound_state(state.READY)
    open_mission(panel)
    panel.briefing_page.speak_button.click()
    panel.set_sound_state(state.SPEAKING)
    panel.set_sound_state(state.READY)
    panel.next_step()
    assert panel.stops == []


def test_listen_keeps_its_width_as_it_becomes_stop(panel, qapp):
    from arm_station.ui.theme import load_stylesheet
    panel.setStyleSheet(load_stylesheet())
    panel.resize(640, 600)
    panel.show()
    panel.set_sound_state(state.READY)
    open_mission(panel)
    qapp.processEvents()
    back = panel.briefing_back.geometry()
    panel.set_sound_state(state.SPEAKING)
    qapp.processEvents()
    assert panel.briefing_back.geometry() == back, 'BACK moved when LISTEN became STOP'


# --- which song plays, flown through the panel -------------------------------------

def flown(store, qapp, mission, new_music):
    """A panel and a SoundDirector wired as station_app wires them."""
    from arm_station.sound.director import SoundDirector
    store.save(mission, new=True, new_music=new_music)
    panel = MissionPanel(store)
    sent = []
    sound = SoundDirector(sent.append, music_file=store.music_file,
                          idle_song=lambda: Path('/data/music/idle.mp3'),
                          complete_music_file=store.complete_music_file)
    panel.mission_started.connect(sound.mission_opened)
    panel.mission_completed.connect(sound.mission_completed)
    panel.mission_closed.connect(sound.mission_closed)
    # PyQt holds a bound method's object weakly: without this the director
    # is collected when this function returns, and the finish is never heard.
    panel.sound = sound
    open_mission(panel)
    return panel, sent


def finish(panel):
    """Briefing, step 1, step 2, then MISSION ACCOMPLISHED."""
    for _ in range(3):
        panel.next_step()
    assert panel.wants_attention, 'not on the finished page'


def test_the_finish_song_takes_over_at_mission_accomplished(store, qapp, tmp_path):
    panel, sent = flown(store, qapp,
                        draft(music='music/a.mp3', complete_music='music/b.mp3'),
                        {'music/a.mp3': song(tmp_path, 'a.mp3'),
                         'music/b.mp3': song(tmp_path, 'b.mp3')})
    folder = store.mission_dir('alpha') / 'music'
    panel.next_step()
    panel.next_step()
    assert sent == [str(folder / 'a.mp3')], 'the finish song played before the end'
    panel.next_step()
    assert sent[-1] == str(folder / 'b.mp3')
    panel.back_to_select()
    assert sent[-1] == '/data/music/idle.mp3'


def test_without_a_finish_song_the_missions_own_song_carries_on(store, qapp, tmp_path):
    panel, sent = flown(store, qapp, draft(music='music/a.mp3'),
                        {'music/a.mp3': song(tmp_path, 'a.mp3')})
    finish(panel)
    # Sent again, which the sound node ignores: the song does not start over.
    assert set(sent) == {str(store.mission_dir('alpha') / 'music' / 'a.mp3')}


def test_a_finish_song_plays_in_a_mission_that_was_silent(store, qapp, tmp_path):
    panel, sent = flown(store, qapp, draft(complete_music='music/b.mp3'),
                        {'music/b.mp3': song(tmp_path, 'b.mp3')})
    assert sent == ['']
    finish(panel)
    assert sent[-1] == str(store.mission_dir('alpha') / 'music' / 'b.mp3')


def test_the_station_connects_the_finished_page_to_the_sound():
    source = (Path(model.__file__).resolve().parent.parent / 'station_app.py').read_text(
        encoding='utf-8')
    wired = re.findall(r'^\s*missions\.mission_completed\.connect\(sound\.mission_completed\)$',
                       source, re.M)
    assert len(wired) == 1, wired
    assert len(re.findall(r'complete_music_file=lambda mission: \(store\.complete_music_file',
                          source)) == 1


# --- Options: the song between missions ------------------------------------------

@pytest.fixture
def view(store, qapp):
    view = MissionView(store)
    view.pick_music = lambda _parent: None
    view.changes = []
    view.idle_music_changed.connect(lambda: view.changes.append(True))
    return view


def entries(view):
    return [(a.text(), a.isChecked()) for a in view.music_menu.actions()
            if a.isCheckable()]


def test_the_options_menu_has_the_music_menu(view):
    assert IDLE_MUSIC_TEXT in [a.text() for a in view.options_menu.actions()]


def test_the_menu_lists_no_music_then_the_songs_a_to_z(view, store, tmp_path):
    library.add_song(song(tmp_path, 'zebra_march.mp3'), store.root)
    library.add_song(song(tmp_path, 'Asteroid Waltz.ogg', head=b'OggS' + b'\x00' * 8), store.root)
    view.fill_music_menu()
    assert entries(view) == [(NO_MUSIC_TEXT, True), ('Asteroid Waltz', False),
                             ('Zebra March', False)]


def test_the_menu_says_where_the_songs_are_kept(view, store):
    view.fill_music_menu()
    disabled = [a.text() for a in view.music_menu.actions() if not a.isEnabled()]
    assert disabled == [f'Songs are kept in {store.root / "music"}']


def test_choosing_a_song_saves_it_and_says_so(view, store, tmp_path, config_home):
    added = library.add_song(song(tmp_path), store.root)
    view.fill_music_menu()
    [action] = [a for a in view.music_menu.actions() if a.text() == 'Space Song']
    action.trigger()
    assert library.read_idle_choice() == added.name
    assert view.changes == [True]
    assert ('Space Song', True) in entries(view)
    assert 'Space Song' in view.undo_label.text()


def test_choosing_no_music_saves_none(view, store, tmp_path):
    library.save_idle_choice(library.add_song(song(tmp_path), store.root).name)
    view.fill_music_menu()
    [action] = [a for a in view.music_menu.actions() if a.text() == NO_MUSIC_TEXT]
    action.trigger()
    assert library.read_idle_choice() is None and view.changes == [True]


def test_a_wrong_pin_changes_nothing(view, store, tmp_path, monkeypatch):
    added = library.add_song(song(tmp_path), store.root)
    monkeypatch.setattr(view_module.pin_dialog, 'require', lambda parent, what: False)
    view.choose_idle_song(added.name)
    assert library.read_idle_choice() is None and view.changes == []
    assert entries(view)[0] == (NO_MUSIC_TEXT, True)


def test_adding_a_song_copies_it_in_and_plays_it(view, store, tmp_path):
    view.pick_music = lambda _parent: str(song(tmp_path, 'Moon Base.mp3'))
    view.add_idle_song()
    assert (store.root / 'music' / 'moon_base.mp3').is_file()
    assert library.read_idle_choice() == 'moon_base.mp3'
    assert view.changes == [True] and ('Moon Base', True) in entries(view)


def test_adding_a_bad_file_says_why_and_changes_nothing(view, store, tmp_path):
    view.pick_music = lambda _parent: str(song(tmp_path, 'x.mp3', head=b'plain words!'))
    view.add_idle_song()
    assert library.songs(store.root) == [] and view.changes == []
    assert 'does not look like a music file' in view.undo_label.text()


def test_adding_with_a_wrong_pin_never_opens_the_picker(view, monkeypatch):
    asked = []
    view.pick_music = lambda parent: asked.append(parent)
    monkeypatch.setattr(view_module.pin_dialog, 'require', lambda parent, what: False)
    view.add_idle_song()
    assert asked == []


def test_a_song_title_reads_like_words():
    assert song_title('space_song_2.mp3') == 'Space Song 2'
    assert song_title('NASA Countdown.ogg') == 'NASA Countdown'


# --- the bridge carries it ---------------------------------------------------------

@pytest.fixture
def ros_context():
    import rclpy
    rclpy.init(domain_id=196)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def pump(qapp, node, done, send, seconds=5.0):
    import rclpy
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        send()
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


def test_the_song_is_latched_for_a_sound_node_that_starts_later(qapp, ros_context):
    from rclpy.node import Node
    from std_msgs.msg import String
    from arm_station.ros.bridge import StationBridge
    from arm_station.sound.node import LATCHED, MUSIC_TOPIC

    bridge = StationBridge(node_name='station_gui_music_test')
    bridge.start()
    bridge.publish_music('/data/music/a.mp3')
    received = []
    late = Node('late_sound_node_test')
    late.create_subscription(String, MUSIC_TOPIC, received.append, LATCHED)
    arrived = pump(qapp, late, lambda: bool(received), send=lambda: None)
    late.destroy_node()
    bridge.stop()
    assert arrived and received[0].data == '/data/music/a.mp3'


def test_listen_and_stop_reach_the_sound_node_and_its_state_comes_back(qapp, ros_context):
    from rclpy.node import Node
    from std_msgs.msg import Empty, String
    from arm_station.ros.bridge import StationBridge
    from arm_station.sound.node import LATCHED, REQUEST, SAY_TOPIC, STATE_TOPIC, STOP_TOPIC

    states, said, stops = [], [], []
    bridge = StationBridge(node_name='station_gui_say_test')
    bridge.sound_state_changed.connect(states.append)
    bridge.start()
    fake = Node('fake_sound_node_test')
    fake.create_subscription(String, SAY_TOPIC, said.append, REQUEST)
    fake.create_subscription(Empty, STOP_TOPIC, stops.append, REQUEST)
    state_pub = fake.create_publisher(String, STATE_TOPIC, LATCHED)

    def send():
        bridge.request_speech('Step 1 of 2.')
        bridge.request_speech_stop()
        state_pub.publish(String(data=state.SPEAKING))
    arrived = pump(qapp, fake, lambda: said and stops and states, send=send)
    fake.destroy_node()
    bridge.stop()
    assert arrived, (said, stops, states)
    assert said[0].data == 'Step 1 of 2.' and states[0] == state.SPEAKING
