"""Mission lighting in the station: the format, the editor, and when it shows.

D-030. The lights node's own rules are test_lights.py; this file is the
station's side: what a mission stores, what the editor saves, and which
lighting the room is asked for as missions open and close.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from arm_station.lights import idle
from arm_station.lights.director import LightingDirector
from arm_station.lights.node import requests_from, scene_from
from arm_station.lights.plan import StripRequest
from arm_station.lights.scene import default_requests, requests_for
from arm_station.lights.settings import LightSettings, Strip
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.ui import lighting_editor
from arm_station.ui.lighting_editor import (IDLE_DEFAULT_NOTE, IDLE_NO_STRIPS_NOTE,
                                          IDLE_OWN_TEXT, IdleLightingDialog, PRESETS)
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_panel import MissionPanel
from arm_station.ui.mission_view import (IDLE_LIGHTING_NONE_TEXT, IDLE_LIGHTING_SAVED_TEXT,
                                         IDLE_LIGHTING_TEXT, MissionView)

RED = model.StripLighting(color=(255, 0, 0), brightness=1.0)
BLUE_BLINK = model.StripLighting(color=(0, 0, 255), brightness=0.5,
                                 blink=model.Blink(enabled=True, interval_s=2.0, fade=True))


def settings() -> LightSettings:
    return LightSettings(host='h', secrets=Path('/none'),
                         strips=(Strip('ceiling', 'Ceiling', 1), Strip('floor', 'Floor', 3)))


def mission_dict(**overrides) -> dict:
    data = {'schema_version': model.SCHEMA_VERSION, 'id': 'lit', 'name': 'Lit',
            'steps': [{'text': 'go'}]}
    data.update(overrides)
    return data


DIM_WHITE = (255, 255, 255), 0.4


# --- the format ----------------------------------------------------------------

def test_a_version_1_mission_has_no_lighting_and_saves_at_the_current_version():
    mission = model.from_dict(mission_dict(schema_version=1))
    assert mission.lighting is None
    data = model.to_dict(mission)
    assert data['schema_version'] == model.SCHEMA_VERSION and data['lighting'] is None


def test_a_version_2_missions_lighting_survives_every_later_migration():
    """Lighting arrived in version 2; each later version (3 added music) must
    carry it through, or a teacher's lit mission goes dim white on upgrade."""
    lit = {'same_for_all': True,
           'all': {'color': '#FF8000', 'brightness': 0.6,
                   'blink': {'enabled': True, 'interval_s': 2.0, 'fade': True}},
           'strips': {'ceiling': {'color': '#0000FF', 'brightness': 0.4}}}
    mission = model.from_dict(mission_dict(schema_version=2, lighting=lit))
    assert model.to_dict(mission)['schema_version'] == model.SCHEMA_VERSION
    assert mission.lighting.all == model.StripLighting(
        (255, 128, 0), 0.6, model.Blink(enabled=True, interval_s=2.0, fade=True))
    assert dict(mission.lighting.strips)['ceiling'].color == (0, 0, 255)


def test_lighting_survives_a_save_and_load():
    lighting = model.Lighting(same_for_all=False, all=RED,
                              strips=(('ceiling', BLUE_BLINK), ('floor', RED)))
    mission = model.from_dict(mission_dict(), 'lit')
    saved = model.to_dict(replace(mission, lighting=lighting))
    assert saved['lighting']['strips']['ceiling'] == {
        'color': '#0000FF', 'brightness': 0.5,
        'blink': {'enabled': True, 'interval_s': 2.0, 'fade': True}}
    assert model.from_dict(saved, 'lit').lighting == lighting


@pytest.mark.parametrize('lit, problem', [
    ({'color': 'red'}, 'colour must be like #FF8000'),
    ({'brightness': 1.5}, 'brightness must be 0 to 1'),
    ({'blink': {'enabled': True, 'interval_s': 0.2}}, 'blink interval must be 0.5 to 10 seconds'),
    ({'blink': {'enabled': 'yes'}}, 'blink enabled and fade must be true or false'),
])
def test_bad_lighting_is_refused_with_its_reason(lit, problem):
    with pytest.raises(model.MissionError) as error:
        model.from_dict(mission_dict(lighting={'all': lit}))
    assert any(problem in p for p in error.value.problems)


def test_same_for_all_lights_every_strip_alike_and_keeps_the_per_strip_settings():
    lighting = model.Lighting(same_for_all=True, all=RED, strips=(('floor', BLUE_BLINK),))
    assert lighting.for_strip('floor') == RED
    assert model.Lighting(False, RED, (('floor', BLUE_BLINK),)).for_strip('floor') == BLUE_BLINK
    assert model.Lighting(False, RED, ()).for_strip('ceiling') is None


# --- lighting to strips --------------------------------------------------------

def test_no_lighting_is_the_stations_dim_white_everywhere():
    assert requests_for(None, settings()) == default_requests(settings())
    assert [(r.rgb, r.brightness) for r in default_requests(settings())] == [DIM_WHITE] * 2


def test_a_strip_the_mission_does_not_name_gets_dim_white():
    lighting = model.Lighting(same_for_all=False, all=RED, strips=(('floor', BLUE_BLINK),))
    ceiling, floor = requests_for(lighting, settings())
    assert (ceiling.rgb, ceiling.brightness) == DIM_WHITE
    assert floor == StripRequest('floor', (0, 0, 255), 0.5, True, 2.0, True)


def test_strips_this_station_lacks_are_not_asked_for():
    lighting = model.Lighting(same_for_all=False, strips=(('door_wall', RED),))
    assert [r.strip for r in requests_for(lighting, settings())] == ['ceiling', 'floor']


# --- when the room changes -------------------------------------------------------

class Published(list):
    def __call__(self, requests):
        self.append(requests)


def test_the_station_starts_dim_white_and_a_mission_brings_its_own():
    sent = Published()
    director = LightingDirector(settings(), sent)
    director.station_started()
    mission = model.Mission(id='m', name='M', steps=(model.Step('go'),),
                            lighting=model.Lighting(all=RED))
    director.mission_opened(mission)
    director.mission_closed()
    assert [r.rgb for r in sent[0]] == [(255, 255, 255)] * 2
    assert [r.rgb for r in sent[1]] == [(255, 0, 0)] * 2
    assert sent[2] == sent[0]


def test_test_lights_shows_what_is_being_edited():
    sent = Published()
    LightingDirector(settings(), sent).test(model.Lighting(all=BLUE_BLINK))
    assert all(r.blink and r.interval_s == 2.0 for r in sent[0])


def test_a_station_without_lights_sends_nothing():
    sent = Published()
    director = LightingDirector(None, sent)
    director.station_started()
    director.mission_closed()
    assert sent == [] and not director.available


def test_the_scene_message_round_trips():
    requests = [StripRequest('floor', (255, 128, 0), 0.25, True, 1.5, False),
                StripRequest('ceiling', (300, -4, 7), 1.0)]
    back = requests_from(scene_from(requests))
    assert back[0] == requests[0]
    assert back[1].rgb == (255, 0, 7)   # clamped to a byte, never an exception


# --- the panel says when a mission closes -----------------------------------------

@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


def test_every_way_back_to_the_list_closes_the_mission(store, qapp):
    panel = MissionPanel(store)
    closed = []
    panel.mission_closed.connect(lambda: closed.append(True))
    mission = model.Mission(id='m', name='M', steps=(model.Step('go'),))
    panel.start_mission(mission)
    panel.briefing_back.click()
    panel.start_mission(mission)
    panel.next_step()
    panel.next_step()           # the last step done: the complete page
    panel.done_button.click()
    panel.create_mission()
    panel.editor.cancel_button.click()
    assert len(closed) == 3


# --- the editor ----------------------------------------------------------------

@pytest.fixture
def editor(store, qapp):
    editor = MissionEditor(store)
    editor.pick_file = lambda _parent: None
    editor.set_light_strips([('ceiling', 'Ceiling'), ('floor', 'Floor')], can_test=True)
    editor.name_edit.setText('Lit Up')
    editor.step_rows[0].text_edit.setPlainText('go')
    return editor


def preset(row, name):
    dict(row.preset_buttons)[name].click()


def test_a_mission_has_no_lighting_until_the_teacher_asks(editor, store):
    assert editor.save()
    assert store.load('lit_up').lighting is None


def test_one_colour_for_every_strip(editor, store):
    section = editor.lighting
    section.own_box.setChecked(True)
    preset(section.all_row, 'Orange')
    section.all_row.brightness_box.setValue(60)
    assert editor.save()
    lighting = store.load('lit_up').lighting
    assert lighting.same_for_all
    assert lighting.all.color == dict(PRESETS)['Orange'] and lighting.all.brightness == 0.6


def test_each_strip_its_own_colour_and_blink(editor, store):
    section = editor.lighting
    section.own_box.setChecked(True)
    section.same_box.setChecked(False)
    assert section.all_row.isHidden() and not section.strip_rows['floor'].isHidden()
    ceiling, floor = section.strip_rows['ceiling'], section.strip_rows['floor']
    preset(ceiling, 'Blue')
    floor.blink_box.setChecked(True)
    floor.interval_box.setValue(2.5)
    floor.fade_box.setChecked(True)
    assert editor.save()
    lighting = store.load('lit_up').lighting
    assert not lighting.same_for_all
    strips = dict(lighting.strips)
    assert strips['ceiling'].color == (0, 0, 255)
    assert strips['floor'].blink == model.Blink(enabled=True, interval_s=2.5, fade=True)


def test_the_blink_interval_cannot_be_set_under_half_a_second(editor):
    row = editor.lighting.all_row
    row.blink_box.setChecked(True)
    row.interval_box.setValue(0.1)
    assert row.value().blink.interval_s == 0.5


def test_a_custom_colour_comes_from_the_picker(editor):
    editor.lighting.pick_color = lambda _parent, _current: (12, 34, 56)
    editor.lighting.all_row.custom_button.click()
    assert editor.lighting.all_row.color == (12, 34, 56)


def test_a_mission_reopens_as_it_was_saved(editor, store):
    section = editor.lighting
    section.own_box.setChecked(True)
    section.same_box.setChecked(False)
    preset(section.strip_rows['floor'], 'Green')
    assert editor.save()
    editor.load(store.load('lit_up'))
    assert section.own_box.isChecked() and not section.same_box.isChecked()
    assert section.strip_rows['floor'].color == dict(PRESETS)['Green']


def test_strips_this_station_lacks_are_kept_through_an_edit(editor, store):
    elsewhere = model.Lighting(same_for_all=False, strips=(('door_wall', RED),))
    editor.lighting.load(elsewhere)
    assert editor.save()
    assert dict(store.load('lit_up').lighting.strips)['door_wall'] == RED


def test_test_lights_sends_what_is_on_the_form(editor):
    shown = []
    editor.test_lights_requested.connect(shown.append)
    editor.lighting.own_box.setChecked(True)
    preset(editor.lighting.all_row, 'Red')
    editor.lighting.test_button.click()
    assert shown[-1].all.color == (255, 0, 0)


def test_no_test_lights_button_on_a_station_without_lights(store, qapp):
    editor = MissionEditor(store)
    editor.set_light_strips([], can_test=False)
    assert editor.lighting.test_button.isHidden()


def test_the_colour_picker_is_qts_own_on_the_top_level_window(editor, monkeypatch):
    """GNOME's native picker froze the station on 2026-10-12: attached to an
    inner panel, it was stacked behind the Operations window, unseen."""
    from PyQt5.QtGui import QColor
    from PyQt5.QtWidgets import QColorDialog
    from arm_station.ui.lighting_editor import _ask_for_a_color
    seen = {}

    def fake(color, parent, title, options):
        seen.update(parent=parent, options=options)
        return QColor(1, 2, 3)

    monkeypatch.setattr(QColorDialog, 'getColor', fake)
    row = editor.lighting.all_row
    assert _ask_for_a_color(row, (0, 0, 0)) == (1, 2, 3)
    assert seen['parent'] is row.window() and seen['parent'].isWindow()
    assert seen['options'] & QColorDialog.DontUseNativeDialog


# --- the lighting between missions (Options, 2026-10-30) ---------------------------

@pytest.fixture
def config_home(tmp_path, monkeypatch):
    """Options' choice goes to tmp_path, never the real ~/.config."""
    home = tmp_path / 'config'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    return home


def test_no_choice_is_the_usual_dim_white(config_home):
    assert not idle.idle_file().exists()
    assert idle.read_idle_lighting() is None


def test_the_lighting_between_missions_survives_a_save_and_load(config_home):
    lighting = model.Lighting(same_for_all=False, all=RED,
                              strips=(('ceiling', BLUE_BLINK), ('floor', RED)))
    path = idle.save_idle_lighting(lighting)
    assert path == config_home / 'arm_station' / 'idle_lighting.json'
    assert idle.read_idle_lighting() == lighting
    idle.save_idle_lighting(None)
    assert idle.read_idle_lighting() is None


@pytest.mark.parametrize('text', ['', 'not json', '[1, 2]', '{"lighting": 7}'])
def test_a_broken_choice_file_is_the_usual_dim_white(config_home, text):
    path = idle.idle_file()
    path.parent.mkdir(parents=True)
    path.write_text(text)
    assert idle.read_idle_lighting() is None


def test_a_bad_value_in_the_choice_is_read_as_a_missions_would_be(config_home):
    """The same checks as a mission's lighting: a bad colour becomes white,
    a too-fast blink the default interval, never an exception."""
    path = idle.idle_file()
    path.parent.mkdir(parents=True)
    path.write_text('{"lighting": {"same_for_all": true, "all": {"color": "red", '
                    '"brightness": 0.5, "blink": {"enabled": true, "interval_s": 0.1}}}}')
    lit = idle.read_idle_lighting().all
    assert lit.color == (255, 255, 255) and lit.brightness == 0.5
    assert lit.blink.enabled and lit.blink.interval_s == 1.0


def test_between_missions_shows_the_options_choice_and_a_plain_mission_dim_white():
    """The music's rule (D-033) for the lights: a mission with no lighting of
    its own gets the usual dim white, not the lighting between missions."""
    sent = Published()
    chosen = [model.Lighting(all=BLUE_BLINK)]
    director = LightingDirector(settings(), sent, idle_lighting=lambda: chosen[0])
    director.station_started()
    director.mission_opened(model.Mission(id='m', name='M', steps=(model.Step('go'),)))
    director.mission_opened(model.Mission(id='r', name='R', steps=(model.Step('go'),),
                                          lighting=model.Lighting(all=RED)))
    director.mission_closed()
    assert [(r.rgb, r.blink) for r in sent[0]] == [((0, 0, 255), True)] * 2
    assert [(r.rgb, r.brightness) for r in sent[1]] == [DIM_WHITE] * 2
    assert [r.rgb for r in sent[2]] == [(255, 0, 0)] * 2
    assert sent[3] == sent[0]


def test_a_new_choice_shows_at_once_but_never_over_an_open_mission():
    sent = Published()
    chosen = [None]
    director = LightingDirector(settings(), sent, idle_lighting=lambda: chosen[0])
    director.station_started()
    chosen[0] = model.Lighting(all=RED)
    director.idle_changed()
    assert [r.rgb for r in sent[-1]] == [(255, 0, 0)] * 2
    director.mission_opened(model.Mission(id='b', name='B', steps=(model.Step('go'),),
                                          lighting=model.Lighting(all=BLUE_BLINK)))
    count = len(sent)
    director.idle_changed()
    assert len(sent) == count
    director.mission_closed()
    assert [r.rgb for r in sent[-1]] == [(255, 0, 0)] * 2


def test_a_director_with_no_choice_given_starts_dim_white():
    sent = Published()
    LightingDirector(settings(), sent).station_started()
    assert [(r.rgb, r.brightness) for r in sent[0]] == [DIM_WHITE] * 2


@pytest.fixture
def view(store, qapp, config_home):
    view = MissionView(store)
    view.set_light_strips([('ceiling', 'Ceiling'), ('floor', 'Floor')], can_test=True)
    view.changes, view.tested = [], []
    view.idle_lighting_changed.connect(lambda: view.changes.append(True))
    view.idle_lighting_test_requested.connect(view.tested.append)
    return view


def answer(view, fill, save=True):
    """Stand in for the person at the lighting window: `fill` sets it, then
    SAVE or CANCEL. Keeps the window, for the test to look at."""
    def run(dialog):
        view.dialog = dialog
        fill(dialog)
        return save
    view.run_lighting_dialog = run


def test_options_has_lighting_between_missions(view):
    assert IDLE_LIGHTING_TEXT in [a.text() for a in view.options_menu.actions()]


def test_saving_a_lighting_keeps_it_and_shows_it(view):
    def fill(dialog):
        dialog.editor.own_box.setChecked(True)
        preset(dialog.editor.all_row, 'Red')
    answer(view, fill)
    view.lighting_action.trigger()
    assert idle.read_idle_lighting().all.color == (255, 0, 0)
    assert view.changes == [True]
    assert view.undo_label.text() == IDLE_LIGHTING_SAVED_TEXT


def test_each_strip_can_have_its_own_between_missions(view):
    def fill(dialog):
        dialog.editor.own_box.setChecked(True)
        dialog.editor.same_box.setChecked(False)
        preset(dialog.editor.strip_rows['ceiling'], 'Blue')
        preset(dialog.editor.strip_rows['floor'], 'Green')
    answer(view, fill)
    view.choose_idle_lighting()
    saved = idle.read_idle_lighting()
    assert not saved.same_for_all
    assert saved.for_strip('ceiling').color == (0, 0, 255)
    assert saved.for_strip('floor').color == (0, 200, 0)


def test_the_window_opens_on_what_is_saved(view):
    idle.save_idle_lighting(model.Lighting(all=BLUE_BLINK))
    answer(view, lambda dialog: None, save=False)
    view.choose_idle_lighting()
    assert view.dialog.editor.own_box.isChecked()
    assert view.dialog.editor.all_row.value() == BLUE_BLINK


def test_unticking_goes_back_to_the_usual_dim_white(view):
    idle.save_idle_lighting(model.Lighting(all=RED))
    answer(view, lambda dialog: dialog.editor.own_box.setChecked(False))
    view.choose_idle_lighting()
    assert idle.read_idle_lighting() is None
    assert view.undo_label.text() == IDLE_LIGHTING_NONE_TEXT


def test_cancel_keeps_the_old_choice_and_undoes_a_test(view):
    """CANCEL after TEST LIGHTS: nothing saved, and the room is asked to go
    back to what is (idle_lighting_changed), or the test would stay up."""
    idle.save_idle_lighting(model.Lighting(all=RED))

    def fill(dialog):
        preset(dialog.editor.all_row, 'Blue')
        dialog.editor.test_button.click()
    answer(view, fill, save=False)
    view.choose_idle_lighting()
    assert view.tested[-1].all.color == (0, 0, 255)
    assert idle.read_idle_lighting().all.color == (255, 0, 0)
    assert view.changes == [True]


def test_a_wrong_pin_opens_nothing_and_changes_nothing(view, monkeypatch):
    from arm_station.ui import pin_dialog
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: False)
    answer(view, lambda dialog: pytest.fail('the window opened'))
    view.choose_idle_lighting()
    assert idle.read_idle_lighting() is None and view.changes == []


def test_the_window_has_no_test_button_on_a_station_without_lights(store, qapp, config_home):
    view = MissionView(store)
    view.set_light_strips((), can_test=False)
    notes = []

    def fill(dialog):
        notes.append(dialog.editor.note.text())
        dialog.editor.own_box.setChecked(True)
        notes.append(dialog.editor.note.text())
    answer(view, fill, save=False)
    view.choose_idle_lighting()
    assert view.dialog.editor.test_button.isHidden()
    assert notes == [IDLE_DEFAULT_NOTE, IDLE_NO_STRIPS_NOTE]


def test_the_window_is_qts_own_on_the_top_level_window(view):
    """docs/station-gui-testing.md section 4: a dialog on an inner panel can
    hide behind the station and freeze it."""
    answer(view, lambda dialog: None, save=False)
    view.choose_idle_lighting()
    parent = view.dialog.parentWidget()
    assert parent is view.window() and parent.isWindow()
    assert view.dialog.editor.own_box.text() == IDLE_OWN_TEXT


def test_the_real_runner_waits_on_the_window(monkeypatch, qapp):
    """run_dialog is the one line tests replace; it must treat SAVE as True."""
    from PyQt5.QtWidgets import QDialog
    dialog = IdleLightingDialog((), False, None)
    monkeypatch.setattr(dialog, 'exec_', lambda: QDialog.Accepted)
    assert lighting_editor.run_dialog(dialog)
    monkeypatch.setattr(dialog, 'exec_', lambda: QDialog.Rejected)
    assert not lighting_editor.run_dialog(dialog)
