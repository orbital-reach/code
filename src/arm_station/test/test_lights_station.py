"""Mission lighting in the station: the format, the editor, and when it shows.

D-030. The lights node's own rules are test_lights.py; this file is the
station's side: what a mission stores, what the editor saves, and which
lighting the room is asked for as missions open and close.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from arm_station.lights.director import LightingDirector
from arm_station.lights.node import requests_from, scene_from
from arm_station.lights.plan import StripRequest
from arm_station.lights.scene import default_requests, requests_for
from arm_station.lights.settings import LightSettings, Strip
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.ui.lighting_editor import PRESETS
from arm_station.ui.mission_editor import MissionEditor
from arm_station.ui.mission_panel import MissionPanel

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
