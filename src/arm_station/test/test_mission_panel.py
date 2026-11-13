"""Flying a mission: briefing -> steps -> complete, and every way back.

All offscreen. The navigation rules are the point here, especially the ones
that stop a child getting stuck or being moved somewhere they did not ask to
go - `next_step` is what `/joy` button 4 will eventually call, so it has to be
safe to press at any moment, including while someone is still choosing.
"""

from dataclasses import replace

import pytest

from arm_station.missions import model, search
from arm_station.missions.store import MissionStore
from arm_station.ui.mission_panel import (PAGE_BRIEFING, PAGE_COMPLETE,
                                          PAGE_EDIT, PAGE_SELECT, PAGE_STEP,
                                          PAGE_WELCOME, FINISH_TEXT, NEXT_TEXT,
                                          MissionPanel, step_counter)
from arm_station.ui.welcome_page import LOGO_TEXT, WelcomePage


def draft(mission_id='alpha', name='Alpha Run', steps=('one', 'two', 'three')):
    return model.Mission(id=mission_id, name=name,
                         briefing_text='Fly the arm to the part.',
                         steps=tuple(model.Step(text=t) for t in steps))


@pytest.fixture
def store(tmp_path):
    store = MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')
    store.save(draft(), new=True)
    return store


@pytest.fixture
def panel(store, qapp):
    return MissionPanel(store)


def fly_to_steps(panel):
    panel.start_mission(panel.select_view.missions_shown[0])
    panel.next_step()
    return panel


# --- the counter -----------------------------------------------------------

def test_steps_are_counted_from_one():
    assert step_counter(0, 4) == 'STEP 1 OF 4'
    assert step_counter(3, 4) == 'STEP 4 OF 4'


# --- forward ---------------------------------------------------------------

def test_a_panel_starts_on_the_welcome_page(panel):
    assert panel.page == PAGE_WELCOME
    assert panel.mission is None
    assert panel.title_label.text() == 'WELCOME'


def test_the_welcome_page_shows_the_logo(panel):
    """The PNG is in the package and decodes - not the name drawn as text."""
    assert panel.welcome_page.logo.has_picture


def test_a_missing_logo_draws_the_name_instead(tmp_path, qapp):
    page = WelcomePage(logo=tmp_path / 'no_logo.png')
    assert not page.logo.has_picture
    assert page.logo.text() == LOGO_TEXT


def test_choose_a_mission_shows_the_list(panel):
    panel.welcome_page.choose_button.click()
    assert panel.page == PAGE_SELECT
    assert panel.title_label.text() == 'MISSION'
    assert [m.id for m in panel.select_view.missions_shown] == ['alpha']


def test_back_on_the_list_shows_the_welcome_page(panel):
    panel.show_missions()
    panel.select_view.back_button.click()
    assert panel.page == PAGE_WELCOME
    assert panel.title_label.text() == 'WELCOME'


def test_the_welcome_page_and_the_list_change_nothing_else(panel):
    """Neither opens nor closes a mission, so the lights and the music
    between missions are left alone, and the teacher is not called."""
    heard = []
    for signal in (panel.mission_started, panel.mission_closed,
                   panel.attention_changed):
        signal.connect(lambda *args, signal=signal: heard.append(signal))
    for _ in range(2):
        panel.show_missions()
        panel.show_welcome()
    assert heard == []


def test_the_welcome_page_from_inside_a_mission_leaves_it(panel):
    closed = []
    panel.mission_closed.connect(lambda: closed.append(True))
    fly_to_steps(panel)
    panel.show_welcome()
    assert panel.page == PAGE_WELCOME and panel.mission is None
    assert closed == [True]


def test_choose_a_mission_from_inside_a_mission_is_back_to_the_list(panel):
    fly_to_steps(panel)
    panel.show_missions()
    assert panel.page == PAGE_SELECT and panel.mission is None


def test_choosing_a_mission_shows_its_briefing(panel):
    mission = panel.select_view.missions_shown[0]
    panel.select_view.mission_chosen.emit(mission)
    assert panel.page == PAGE_BRIEFING
    assert panel.mission.id == mission.id
    assert panel.briefing_page.body.text() == 'Fly the arm to the part.'


def test_the_title_becomes_the_mission_name(panel):
    panel.start_mission(panel.select_view.missions_shown[0])
    assert panel.title_label.text() == 'ALPHA RUN'


def test_starting_goes_to_the_first_step(panel):
    fly_to_steps(panel)
    assert panel.page == PAGE_STEP
    assert panel.step_index == 0
    assert panel.step_page.heading.text() == 'STEP 1 OF 3'


def test_each_next_advances_one_step(panel):
    fly_to_steps(panel)
    panel.next_step()
    assert panel.step_index == 1
    panel.next_step()
    assert panel.step_index == 2
    assert panel.page == PAGE_STEP


def test_the_last_step_says_finish_rather_than_next(panel):
    fly_to_steps(panel)
    assert panel.next_button.text() == NEXT_TEXT
    panel.next_step()
    panel.next_step()
    assert panel.next_button.text() == FINISH_TEXT


def test_past_the_last_step_is_the_completion_page(panel):
    fly_to_steps(panel)
    for _ in range(3):
        panel.next_step()
    assert panel.page == PAGE_COMPLETE
    assert 'ACCOMPLISHED' in panel.complete_page.heading.text()


# --- backward --------------------------------------------------------------

def test_back_from_the_first_step_is_the_briefing(panel):
    fly_to_steps(panel)
    panel.previous_step()
    assert panel.page == PAGE_BRIEFING


def test_back_from_a_later_step_is_the_step_before(panel):
    fly_to_steps(panel)
    panel.next_step()
    panel.previous_step()
    assert panel.step_index == 0


def test_the_completion_page_is_not_a_dead_end(panel):
    fly_to_steps(panel)
    for _ in range(3):
        panel.next_step()
    panel.done_button.click()
    assert panel.page == PAGE_SELECT
    assert panel.mission is None


def test_leaving_a_mission_restores_the_panel_title(panel):
    fly_to_steps(panel)
    panel.back_to_select()
    assert panel.title_label.text() == 'MISSION'


# --- the rules that stop a child being moved unexpectedly ------------------

def test_next_step_does_nothing_on_the_welcome_page(panel):
    panel.next_step()
    panel.previous_step()
    assert panel.page == PAGE_WELCOME
    assert panel.mission is None


def test_next_step_does_nothing_while_still_choosing(panel):
    """/joy button 4 is held down while a child browses the list."""
    panel.show_missions()
    panel.next_step()
    assert panel.page == PAGE_SELECT
    assert panel.mission is None


def test_next_step_does_nothing_on_the_completion_page(panel):
    fly_to_steps(panel)
    for _ in range(3):
        panel.next_step()
    panel.next_step()
    panel.next_step()
    assert panel.page == PAGE_COMPLETE


def test_previous_step_does_nothing_off_the_step_page(panel):
    panel.show_missions()
    panel.previous_step()
    assert panel.page == PAGE_SELECT
    panel.start_mission(panel.select_view.missions_shown[0])
    panel.previous_step()
    assert panel.page == PAGE_BRIEFING


def test_a_one_step_mission_finishes_in_one_press(store, qapp):
    store.save(draft('solo', name='Solo', steps=('the only step',)), new=True)
    panel = MissionPanel(store)
    solo = [m for m in panel.select_view.missions_shown if m.id == 'solo'][0]
    panel.start_mission(solo)
    panel.next_step()
    assert panel.page == PAGE_STEP and panel.next_button.text() == FINISH_TEXT
    panel.next_step()
    assert panel.page == PAGE_COMPLETE


# --- signals, which /station/mission_event will subscribe to ---------------

def test_the_flow_reports_itself(panel):
    started, steps, completed = [], [], []
    panel.mission_started.connect(started.append)
    panel.step_changed.connect(steps.append)
    panel.mission_completed.connect(completed.append)

    fly_to_steps(panel)
    for _ in range(3):
        panel.next_step()

    assert [m.id for m in started] == ['alpha']
    assert steps == [0, 1, 2]
    assert [m.id for m in completed] == ['alpha']


# --- missing pictures ------------------------------------------------------

def test_a_mission_with_no_pictures_still_flies(panel):
    """Seed missions have pictures; one from a USB stick may not."""
    fly_to_steps(panel)
    assert not panel.step_page.picture.has_picture
    for _ in range(3):
        panel.next_step()
    assert panel.page == PAGE_COMPLETE


def picture_shown(page) -> bool:
    """Whether `page` draws its picture box. The panel is never shown
    offscreen, so isVisible() is False for everything: ask relative to the page."""
    return page.picture.isVisibleTo(page)


def test_a_page_with_no_picture_has_no_picture_box(panel):
    """Asked for 2026-10-15: an empty frame reads as something broken."""
    panel.start_mission(panel.select_view.missions_shown[0])
    assert not picture_shown(panel.briefing_page)
    panel.next_step()
    assert not picture_shown(panel.step_page)
    for _ in range(3):
        panel.next_step()
    assert panel.page == PAGE_COMPLETE
    assert not picture_shown(panel.complete_page)


def test_only_the_pages_with_a_picture_show_one(tmp_path, qapp):
    from PyQt5.QtGui import QImage
    picture = tmp_path / 'p.png'
    QImage(4, 4, QImage.Format_RGB888).save(str(picture), 'PNG')
    store = MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')
    store.save(model.Mission(
        id='beta', name='Beta', briefing_text='Look first.',
        briefing_image='images/p.png',
        steps=(model.Step(text='one'),
               model.Step(text='two', images=('images/p.png',)),
               model.Step(text='three'))),
        new=True, new_images={'images/p.png': picture})
    panel = MissionPanel(store)
    panel.start_mission(panel.select_view.missions_shown[0])
    assert picture_shown(panel.briefing_page)
    shown = []
    for _ in range(3):
        panel.next_step()
        shown.append(picture_shown(panel.step_page))
    # The same page widget serves every step: a step with no picture must
    # hide the box the step before it showed, and the next must bring it back.
    assert shown == [False, True, False]
    panel.previous_step()
    assert picture_shown(panel.step_page)
    panel.next_step()
    panel.next_step()
    assert panel.page == PAGE_COMPLETE
    assert not picture_shown(panel.complete_page)


def test_a_picture_that_will_not_load_has_no_box_either(tmp_path, qapp):
    """A mission off a USB stick without its pictures folder."""
    store = MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')
    store.save(model.Mission(id='gamma', name='Gamma', briefing_text='x',
                             steps=(model.Step(text='one'),)), new=True)
    panel = MissionPanel(store)
    mission = panel.select_view.missions_shown[0]
    panel.start_mission(replace(mission, briefing_image='images/missing.png'))
    assert not picture_shown(panel.briefing_page)


def test_no_store_at_all_still_builds(qapp):
    panel = MissionPanel(None)
    assert panel.page == PAGE_WELCOME
    panel.show_missions()
    assert panel.page == PAGE_SELECT
    panel.next_step()
    assert panel.page == PAGE_SELECT


# --- the editor page -------------------------------------------------------

def test_options_new_opens_a_blank_editor(panel):
    panel.select_view.new_action.trigger()
    assert panel.page == PAGE_EDIT
    assert panel.editor.is_new
    assert panel.title_label.text() == 'NEW MISSION'


def test_options_edit_opens_the_selected_mission(panel):
    panel.select_view.select_row(0)
    panel.select_view.edit_action.trigger()
    assert panel.page == PAGE_EDIT
    assert panel.editor.name_edit.text() == 'Alpha Run'


def test_edit_does_nothing_with_nothing_selected(panel):
    panel.show_missions()
    panel.select_view.list_widget.setCurrentRow(-1)
    panel.select_view.edit_action.trigger()
    assert panel.page == PAGE_SELECT


def test_cancelling_the_editor_goes_back_to_the_list(panel):
    panel.select_view.new_action.trigger()
    panel.editor.cancel_button.click()
    assert panel.page == PAGE_SELECT
    assert panel.title_label.text() == 'MISSION'


def test_saving_returns_to_the_list_with_the_new_mission_picked(panel):
    panel.select_view.new_action.trigger()
    panel.editor.name_edit.setText('Brand New')
    panel.editor.briefing_edit.setPlainText('a briefing')
    panel.editor.step_rows[0].text_edit.setPlainText('do the thing')
    assert panel.editor.save() is True

    assert panel.page == PAGE_SELECT
    assert 'brand_new' in [m.id for m in panel.select_view.missions_shown]
    assert panel.select_view.selected_mission.id == 'brand_new'


def test_a_new_mission_saved_from_the_simulation_tab_is_shown(panel):
    """It has no scene, so the list turns to All missions to show it."""
    panel.show_missions()
    panel.select_view.set_group(search.GROUP_SIMULATION)
    panel.select_view.new_action.trigger()
    panel.editor.name_edit.setText('Brand New')
    panel.editor.step_rows[0].text_edit.setPlainText('do the thing')
    assert panel.editor.save() is True

    assert panel.select_view.group == search.GROUP_ALL
    assert panel.select_view.selected_mission.id == 'brand_new'


def test_a_new_mission_saved_from_the_custom_tab_stays_there(panel):
    """A mission made in Options is a custom one, so the tab keeps showing."""
    panel.show_missions()
    panel.select_view.set_group(search.GROUP_CUSTOM)
    panel.select_view.new_action.trigger()
    panel.editor.name_edit.setText('Brand New')
    panel.editor.step_rows[0].text_edit.setPlainText('do the thing')
    assert panel.editor.save() is True

    assert panel.select_view.group == search.GROUP_CUSTOM
    assert panel.select_view.selected_mission.id == 'brand_new'


def test_a_simulation_mission_saved_from_its_tab_stays_there(store, qapp):
    """The editor keeps a mission's scene, so it stays on the tab it was on."""
    store.save(replace(draft('tower', 'Block Tower Training'),
                       sim_scene='block_stacking'), new=True)
    panel = MissionPanel(store)
    panel.show_missions()
    panel.select_view.set_group(search.GROUP_SIMULATION)
    assert [m.id for m in panel.select_view.missions_shown] == ['tower']
    panel.select_view.select_row(0)
    panel.select_view.edit_action.trigger()
    panel.editor.name_edit.setText('Block Tower Practice')
    assert panel.editor.save() is True

    assert store.load('tower').sim_scene == 'block_stacking'
    assert panel.select_view.group == search.GROUP_SIMULATION
    assert panel.select_view.selected_mission.id == 'tower'


def test_a_mission_authored_here_can_then_be_flown(panel):
    """The P2 demo, end to end inside the panel."""
    panel.select_view.new_action.trigger()
    panel.editor.name_edit.setText('Flyable')
    panel.editor.step_rows[0].text_edit.setPlainText('step one')
    panel.editor.add_step().text_edit.setPlainText('step two')
    panel.editor.save()

    flyable = [m for m in panel.select_view.missions_shown if m.id == 'flyable'][0]
    panel.start_mission(flyable)
    panel.next_step()
    assert panel.step_page.heading.text() == 'STEP 1 OF 2'
    panel.next_step()
    panel.next_step()
    assert panel.page == PAGE_COMPLETE


def test_the_controller_cannot_push_a_teacher_out_of_the_editor(panel):
    """next_step is /joy button 4. Someone leaning on it must not navigate."""
    panel.select_view.select_row(0)
    panel.select_view.edit_action.trigger()
    panel.next_step()
    panel.next_step()
    panel.previous_step()
    assert panel.page == PAGE_EDIT


# --- the whole page scrolls, the buttons do not ---------------------------

def long_mission(store, steps=('short step',)):
    words = ' '.join(['A teacher wrote a great deal here.'] * 20)
    return store.save(model.Mission(
        id='wordy', name='Wordy', briefing_text=words,
        steps=tuple(model.Step(text=words) for _ in steps)), new=True)


def test_a_long_briefing_makes_the_page_scroll(store, qapp):
    """A widget that is never shown has no geometry, so this one is shown.

    Scroll range is a layout outcome, not a property readable off an
    unrealised widget - maximum() stays 0 until Qt has actually laid the page
    out. Offscreen still counts as shown, which is what keeps this testable
    with no display.
    """
    panel = MissionPanel(store)
    long_mission(store)
    panel.select_view.reload()
    wordy = [m for m in panel.select_view.missions_shown if m.id == "wordy"][0]
    panel.start_mission(wordy)

    panel.resize(420, 340)
    panel.show()
    qapp.processEvents()

    assert panel.briefing_page.scrolls, "a very long briefing did not scroll"


def test_a_short_briefing_does_not_scroll(panel, qapp):
    """The other direction: most missions are short and must not get a bar."""
    panel.start_mission(panel.select_view.missions_shown[0])
    panel.resize(420, 760)
    panel.show()
    qapp.processEvents()
    assert not panel.briefing_page.scrolls


def test_the_picture_is_inside_the_scrolling_part(panel):
    """The ask: the picture scrolls up and away, it is not a fixed header."""
    page = panel.briefing_page
    assert page.scroll.widget().isAncestorOf(page.picture)


def test_the_buttons_are_outside_the_scrolling_part(panel):
    """A child must never have to scroll to find NEXT."""
    page = panel.step_page
    assert not page.scroll.widget().isAncestorOf(panel.next_button)
    assert not page.scroll.widget().isAncestorOf(panel.step_back)


def test_each_page_starts_at_the_top(panel):
    """Arriving at step 3 where step 2 was left would hide its picture."""
    fly_to_steps(panel)
    panel.step_page.scroll.verticalScrollBar().setValue(50)
    panel.next_step()
    assert panel.step_page.scroll_position == 0
