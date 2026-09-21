"""The MISSION panel: what is listed, in what order, and what it emits.

Everything here runs offscreen. The panel decides nothing about filtering or
ordering - `test_mission_search.py` owns those rules - so these tests are
about the seam: that the widget asks the right question, draws the answer, and
stays usable when the library is empty, broken or missing entirely.
"""

from dataclasses import replace

import pytest
from PyQt5.QtCore import Qt

from arm_station.missions import model, search
from arm_station.missions.store import MissionStore
from arm_station.ui.mission_view import (EMPTY_TEXT, HIDDEN_MARK, NO_MATCH_TEXT,
                                         NO_STORE_TEXT, MissionView,
                                         difficulty_stars, mission_line)


def draft(mission_id, name='A Mission', difficulty=1, visible=True, text='step one'):
    return model.Mission(id=mission_id, name=name, difficulty=difficulty,
                         visible=visible, steps=(model.Step(text=text),))


@pytest.fixture
def store(tmp_path):
    return MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')


@pytest.fixture
def library(store):
    store.save(draft('alpha', name='Alpha Run', difficulty=1,
                     text='fly forward'), new=True)
    store.save(draft('bravo', name='Bravo Lift', difficulty=5,
                     text='lift the panel'), new=True)
    store.save(draft('charlie', name='Charlie Grab', difficulty=3,
                     visible=False, text='grab the part'), new=True)
    return store


# --- the row text ----------------------------------------------------------

def test_difficulty_is_always_five_stars_wide():
    assert len(difficulty_stars(1)) == len(difficulty_stars(5)) == 5
    assert difficulty_stars(3).count('★') == 3


def test_a_difficulty_outside_the_range_still_draws():
    """The model refuses these, but a newer schema might not. Never crash."""
    assert len(difficulty_stars(0)) == len(difficulty_stars(99)) == 5


def test_a_hidden_mission_says_so(library, qapp):
    view = MissionView(library)
    view.hidden_box.setChecked(True)
    hidden = [m for m in view.missions_shown if not m.visible][0]
    assert HIDDEN_MARK in mission_line(hidden)


# --- listing ---------------------------------------------------------------

def test_visible_missions_are_listed(library, qapp):
    view = MissionView(library)
    assert [m.id for m in view.missions_shown] == ['alpha', 'bravo']
    assert view.list_widget.count() == 2


def test_hidden_missions_appear_only_when_asked_for(library, qapp):
    view = MissionView(library)
    assert 'charlie' not in [m.id for m in view.missions_shown]
    view.hidden_box.setChecked(True)
    assert 'charlie' in [m.id for m in view.missions_shown]


def test_typing_filters_the_list(library, qapp):
    view = MissionView(library)
    view.search_box.setText('lift')
    assert [m.id for m in view.missions_shown] == ['bravo']


def test_search_looks_inside_the_steps_not_just_the_name(library, qapp):
    view = MissionView(library)
    view.search_box.setText('forward')
    assert [m.id for m in view.missions_shown] == ['alpha']


def test_the_sort_dropdown_reorders(library, qapp):
    view = MissionView(library)
    view.sort_box.setCurrentIndex(list(search.SORTS).index(search.SORT_HARDEST))
    assert [m.id for m in view.missions_shown] == ['bravo', 'alpha']


def test_every_sort_the_model_offers_is_in_the_dropdown(qapp):
    view = MissionView(None)
    offered = [view.sort_box.itemData(i) for i in range(view.sort_box.count())]
    assert offered == list(search.SORTS), 'the dropdown and search.SORTS drifted'


# --- selection -------------------------------------------------------------

def test_choosing_a_mission_emits_it(library, qapp):
    view = MissionView(library)
    seen = []
    view.mission_chosen.connect(seen.append)
    view.list_widget.itemClicked.emit(view.list_widget.item(0))
    assert [m.id for m in seen] == ['alpha']


def test_the_selection_survives_typing_another_letter(library, qapp):
    """A child half-way through choosing must not lose their place."""
    view = MissionView(library)
    view.select_row(1)
    assert view.selected_mission.id == 'bravo'
    view.search_box.setText('b')
    assert view.selected_mission.id == 'bravo'


def test_a_selection_filtered_away_never_jumps_to_another_mission(library, qapp):
    """Nothing is selected, rather than the surviving row being picked for them.

    Auto-selecting whatever is left would mean a child who typed a search and
    pressed Return started a mission they never chose. An empty selection is
    the safe answer: the only way into a mission stays a deliberate click.
    """
    view = MissionView(library)
    view.select_row(1)
    assert view.selected_mission.id == 'bravo'
    view.search_box.setText('forward')       # matches alpha only
    assert view.missions_shown[0].id == 'alpha'
    assert view.selected_mission is None


# --- the empty and broken cases -------------------------------------------

def test_an_empty_library_says_so_rather_than_showing_nothing(store, qapp):
    view = MissionView(store)
    assert view.missions_shown == []
    assert view.status_label.text() == EMPTY_TEXT


def test_a_search_matching_nothing_reads_differently_from_an_empty_library(library, qapp):
    view = MissionView(library)
    view.search_box.setText('zzzz')
    assert view.status_label.text() == NO_MATCH_TEXT


def test_no_store_at_all_still_builds(qapp):
    """station_app hands None when the data directory is unusable."""
    view = MissionView(None)
    assert view.missions_shown == []
    assert NO_STORE_TEXT in view.status_label.text()


def test_one_unreadable_mission_does_not_cost_the_others(library, qapp):
    """The store guarantees this; the panel must not undo it."""
    broken = library.missions_dir / 'broken'
    broken.mkdir()
    (broken / 'mission.json').write_text('{ not json', encoding='utf-8')

    view = MissionView(library)
    assert [m.id for m in view.missions_shown] == ['alpha', 'bravo']
    assert len(view.problems) == 1
    assert 'could not be read' in view.status_label.text()


def test_reload_picks_up_a_mission_added_since(library, qapp):
    view = MissionView(library)
    library.save(draft('delta', name='Delta Drop'), new=True)
    assert 'delta' not in [m.id for m in view.missions_shown]
    view.reload()
    assert 'delta' in [m.id for m in view.missions_shown]


def test_a_read_only_mission_is_listed_and_flagged(library, qapp):
    """A mission from a newer station loads read-only. It must still show."""
    view = MissionView(library)
    view._missions = tuple(replace(m, read_only=True) for m in view._missions)
    view.refresh()
    assert view.list_widget.count() == 2
    assert 'newer station' in view.list_widget.item(0).toolTip()


# --- wiring ----------------------------------------------------------------

def test_the_ops_window_shows_the_panel(library, qapp):
    """The seam this step exists to close: OpsView builds a real mission panel."""
    from arm_station.ui.mission_panel import MissionPanel
    from arm_station.ui.views import OpsView
    ops = OpsView(mission_store=library)
    assert isinstance(ops.mission_panel, MissionPanel)
    listed = ops.mission_panel.select_view.missions_shown
    assert [m.id for m in listed] == ['alpha', 'bravo']


def test_the_shell_passes_the_store_down(library, qapp):
    from arm_station.ui.shell import ShellController
    shell = ShellController(mission_store=library)
    assert shell.ops_view.mission_panel.select_view.missions_shown != []


# --- changing the library: visibility --------------------------------------

def test_unticking_a_row_hides_that_mission(library, qapp):
    view = MissionView(library)
    view.list_widget.item(0).setCheckState(Qt.Unchecked)
    assert library.load('alpha').visible is False
    assert 'alpha' not in [m.id for m in view.missions_shown]


def test_ticking_a_hidden_mission_shows_it_again(library, qapp):
    view = MissionView(library)
    view.hidden_box.setChecked(True)
    row = [m.id for m in view.missions_shown].index('charlie')
    view.list_widget.item(row).setCheckState(Qt.Checked)
    assert library.load('charlie').visible is True


def test_redrawing_the_list_writes_nothing(library, qapp):
    """setCheckState fires itemChanged exactly as a click does."""
    view = MissionView(library)
    before = {m.id: library.load(m.id).modified for m in view.missions_shown}
    view.search_box.setText('a')
    view.search_box.setText('')
    view.sort_box.setCurrentIndex(1)
    view.reload()
    after = {mid: library.load(mid).modified for mid in before}
    assert after == before, 'a redraw rewrote missions to disk'


def test_a_read_only_mission_cannot_be_ticked(library, qapp):
    view = MissionView(library)
    view._missions = tuple(replace(m, read_only=True) for m in view._missions)
    view.refresh()
    assert not (view.list_widget.item(0).flags() & Qt.ItemIsUserCheckable)


# --- changing the library: delete and undo ---------------------------------

def test_deleting_the_selected_mission_removes_it_from_the_list(library, qapp):
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    assert 'alpha' not in [m.id for m in view.missions_shown]
    assert not library.mission_dir('alpha').exists()


def test_a_delete_offers_undo_and_the_undo_works(library, qapp):
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    assert view.undo_offered
    assert 'Alpha Run' in view.undo_label.text()

    view.undo_delete()
    assert 'alpha' in [m.id for m in view.missions_shown]
    assert library.load('alpha').name == 'Alpha Run'
    assert not view.undo_offered


def test_a_deleted_mission_goes_to_the_trash_not_away(library, qapp):
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    trashed = list(library.trash_dir.iterdir())
    assert len(trashed) == 1 and (trashed[0] / 'mission.json').is_file()


def test_delete_does_nothing_with_nothing_selected(library, qapp):
    view = MissionView(library)
    view.list_widget.setCurrentRow(-1)
    view.delete_selected()
    assert len(view.missions_shown) == 2


def test_the_delete_action_is_disabled_until_something_is_picked(library, qapp):
    view = MissionView(library)
    view.list_widget.setCurrentRow(-1)
    assert not view.delete_action.isEnabled()
    view.select_row(0)
    assert view.delete_action.isEnabled()


def test_an_undo_blocked_by_a_new_mission_says_so_instead_of_crashing(library, qapp):
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    library.save(draft('alpha', name='A replacement'), new=True)
    view.undo_delete()
    assert not view.undo_offered
    assert 'exists again' in view.undo_label.text()
    assert library.load('alpha').name == 'A replacement'


def test_changing_the_library_is_announced(library, qapp):
    view = MissionView(library)
    seen = []
    view.library_changed.connect(lambda: seen.append(True))
    view.select_row(0)
    view.delete_selected()
    view.undo_delete()
    view.list_widget.item(0).setCheckState(Qt.Unchecked)
    assert len(seen) == 3
