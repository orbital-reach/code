"""Flying a mission: briefing -> steps -> complete, and every way back.

All offscreen. The navigation rules are the point here, especially the ones
that stop a child getting stuck or being moved somewhere they did not ask to
go - `next_step` is what `/joy` button 4 will eventually call, so it has to be
safe to press at any moment, including while someone is still choosing.
"""

import pytest

from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.ui.mission_panel import (PAGE_BRIEFING, PAGE_COMPLETE,
                                          PAGE_SELECT, PAGE_STEP, FINISH_TEXT,
                                          NEXT_TEXT, MissionPanel, step_counter)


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

def test_a_panel_starts_on_the_select_page(panel):
    assert panel.page == PAGE_SELECT
    assert panel.mission is None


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

def test_next_step_does_nothing_while_still_choosing(panel):
    """/joy button 4 is held down while a child browses the list."""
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


def test_no_store_at_all_still_builds(qapp):
    panel = MissionPanel(None)
    assert panel.page == PAGE_SELECT
    panel.next_step()
    assert panel.page == PAGE_SELECT
