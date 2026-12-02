"""The MISSION panel: what is listed, in what order, and what it emits.

Everything here runs offscreen. The panel decides nothing about filtering or
ordering - `test_mission_search.py` owns those rules - so these tests are
about the seam: that the widget asks the right question, draws the answer, and
stays usable when the library is empty, broken or missing entirely.
"""

from dataclasses import replace
import json

import pytest
from PyQt5.QtCore import Qt

from arm_station.missions import model, search
from arm_station.missions.store import SEED_DIR, MissionStore
from arm_station.ui import mission_view as mv
from arm_station.ui.mission_view import (EMPTY_TEXT, HIDDEN_MARK, NO_CUSTOM_TEXT,
                                         NO_MATCH_TEXT, NO_SIMULATION_TEXT,
                                         NO_STORE_TEXT,
                                         TAB_LABELS, MissionView,
                                         difficulty_stars, mission_line)


def draft(mission_id, name='A Mission', difficulty=1, visible=True, text='step one',
          sim_scene=None):
    return model.Mission(id=mission_id, name=name, difficulty=difficulty,
                         visible=visible, steps=(model.Step(text=text),),
                         sim_scene=sim_scene)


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


# --- the tabs: all missions, or the simulation's (2026-11-05) -------------

@pytest.fixture
def scenes(library):
    """The library, plus two missions that bring their own scene (D-038)."""
    library.save(draft('tower', name='Block Tower Training', difficulty=2,
                       text='stack the blocks', sim_scene='block_stacking'), new=True)
    library.save(draft('rocket', name='Build the Rocket', difficulty=4,
                       text='build it up', sim_scene='rocket_launch'), new=True)
    return library


def test_every_group_the_model_offers_is_a_tab(qapp):
    view = MissionView(None)
    offered = [view.tab_bar.tabData(i) for i in range(view.tab_bar.count())]
    assert offered == list(search.GROUPS), 'the tabs and search.GROUPS drifted'
    assert [view.tab_bar.tabText(i) for i in range(view.tab_bar.count())] == \
        [TAB_LABELS[key] for key in search.GROUPS]


def test_the_list_opens_on_all_missions(scenes, qapp):
    view = MissionView(scenes)
    assert view.group == search.GROUP_ALL
    assert [m.id for m in view.missions_shown] == ['alpha', 'tower', 'bravo', 'rocket']


def test_the_simulation_tab_lists_only_missions_with_a_scene(scenes, qapp):
    view = MissionView(scenes)
    view.set_group(search.GROUP_SIMULATION)
    assert view.tab_bar.currentIndex() == list(search.GROUPS).index(search.GROUP_SIMULATION)
    assert [m.id for m in view.missions_shown] == ['tower', 'rocket']
    assert view.list_widget.count() == 2
    view.set_group(search.GROUP_ALL)
    assert len(view.missions_shown) == 4


def test_search_sort_and_hidden_work_inside_the_simulation_tab(scenes, qapp):
    scenes.set_visible('rocket', False)
    view = MissionView(scenes)
    view.set_group(search.GROUP_SIMULATION)
    assert [m.id for m in view.missions_shown] == ['tower']
    view.hidden_box.setChecked(True)
    assert [m.id for m in view.missions_shown] == ['tower', 'rocket']
    view.sort_box.setCurrentIndex(list(search.SORTS).index(search.SORT_HARDEST))
    assert [m.id for m in view.missions_shown] == ['rocket', 'tower']
    view.search_box.setText('stack')
    assert [m.id for m in view.missions_shown] == ['tower']


def test_the_tab_survives_a_reload(scenes, qapp):
    """Leaving a mission reloads the list; the child stays on their tab."""
    view = MissionView(scenes)
    view.set_group(search.GROUP_SIMULATION)
    view.reload()
    assert view.group == search.GROUP_SIMULATION
    assert [m.id for m in view.missions_shown] == ['tower', 'rocket']


def test_changing_tab_never_picks_a_mission(scenes, qapp):
    """The selection rule above, across a tab: none rather than another."""
    view = MissionView(scenes)
    seen = []
    view.mission_chosen.connect(seen.append)
    view.select_row(0)
    assert view.selected_mission.id == 'alpha'
    view.set_group(search.GROUP_SIMULATION)
    assert view.selected_mission is None
    assert seen == []


def test_a_mission_selected_on_both_tabs_stays_selected(scenes, qapp):
    view = MissionView(scenes)
    view.select_row([m.id for m in view.missions_shown].index('tower'))
    view.set_group(search.GROUP_SIMULATION)
    assert view.selected_mission.id == 'tower'


def test_an_empty_simulation_tab_says_so(library, qapp):
    """Not EMPTY_TEXT: a grown-up cannot make a simulation mission in Options."""
    view = MissionView(library)
    view.set_group(search.GROUP_SIMULATION)
    assert view.missions_shown == []
    assert view.status_label.text() == NO_SIMULATION_TEXT


def test_a_search_matching_nothing_on_the_simulation_tab_says_so(scenes, qapp):
    view = MissionView(scenes)
    view.set_group(search.GROUP_SIMULATION)
    view.search_box.setText('zzzz')
    assert view.status_label.text() == NO_MATCH_TEXT


def test_the_simulation_tab_holds_every_seed_with_a_scene(tmp_path, qapp):
    """The pre-made missions themselves, read from their own mission.json."""
    with_scene, without = set(), set()
    for folder in SEED_DIR.iterdir():
        if (folder / 'mission.json').is_file():
            data = json.loads((folder / 'mission.json').read_text(encoding='utf-8'))
            (with_scene if data.get('sim_scene') else without).add(folder.name)
    assert with_scene and without, (with_scene, without)

    store = MissionStore(tmp_path / 'data', seed_dir=SEED_DIR)
    store.ensure_seeded()
    view = MissionView(store)
    view.set_group(search.GROUP_SIMULATION)
    assert {m.id for m in view.missions_shown} == with_scene
    view.set_group(search.GROUP_ALL)
    assert {m.id for m in view.missions_shown} == with_scene | without


# --- the custom tab: the missions a grown-up made (2026-11-12) -------------

def test_the_custom_tab_holds_no_seed_and_every_teachers_mission(tmp_path, qapp):
    store = MissionStore(tmp_path / 'data', seed_dir=SEED_DIR)
    store.ensure_seeded()
    seeds = {m.id for m in store.load_all().missions}
    first = sorted(seeds)[0]
    store.save(replace(store.load(first), name='Edited by a teacher'))
    store.save(draft('ours', name='Our Own Mission'), new=True)

    view = MissionView(store)
    view.set_group(search.GROUP_CUSTOM)
    assert [m.id for m in view.missions_shown] == ['ours']
    view.set_group(search.GROUP_ALL)
    assert {m.id for m in view.missions_shown} == seeds | {'ours'}


def test_an_empty_custom_tab_says_a_grown_up_can_make_one(tmp_path, qapp):
    store = MissionStore(tmp_path / 'data', seed_dir=SEED_DIR)
    store.ensure_seeded()
    view = MissionView(store)
    view.set_group(search.GROUP_CUSTOM)
    assert view.missions_shown == []
    assert view.status_label.text() == NO_CUSTOM_TEXT
    view.set_group(search.GROUP_SIMULATION)
    assert view.missions_shown, 'the seeds are on the simulation tab'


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


# --- the message strip goes by itself, or at its X -------------------------

def _wait(ms):
    from PyQt5.QtTest import QTest
    QTest.qWait(ms)


def test_a_message_goes_by_itself(library, qapp, monkeypatch):
    monkeypatch.setattr(mv, 'NOTE_SHOW_MS', 60)
    view = MissionView(library)
    view.clear_lander_scores()
    assert not view.undo_strip.isHidden()
    _wait(300)
    assert view.undo_strip.isHidden()


def test_an_undo_never_goes_by_itself(library, qapp, monkeypatch):
    """D-014 rejected a timed undo: a young reader would lose it."""
    monkeypatch.setattr(mv, 'NOTE_SHOW_MS', 60)
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    _wait(300)
    assert view.undo_offered


def test_an_undo_after_a_message_is_not_taken_by_its_clock(library, qapp, monkeypatch):
    monkeypatch.setattr(mv, 'NOTE_SHOW_MS', 200)
    view = MissionView(library)
    view.clear_lander_scores()
    view.select_row(0)
    view.delete_selected()
    _wait(400)
    assert view.undo_offered


def test_a_message_stays_long_enough_to_read():
    assert mv.NOTE_SHOW_MS >= 5000


def test_the_x_closes_a_message_at_once(library, qapp):
    view = MissionView(library)
    view.clear_lander_scores()
    assert not view.close_note_button.isHidden()
    view.close_note_button.click()
    assert view.undo_strip.isHidden()
    assert not view.note_timer.isActive()


def test_the_x_closes_an_undo_too(library, qapp):
    view = MissionView(library)
    view.select_row(0)
    view.delete_selected()
    assert view.undo_offered and not view.close_note_button.isHidden()
    view.close_note_button.click()
    assert not view.undo_offered


def test_a_new_message_gets_its_own_full_time(library, qapp, monkeypatch):
    monkeypatch.setattr(mv, 'NOTE_SHOW_MS', 400)
    view = MissionView(library)
    view.clear_lander_scores()
    _wait(250)
    view.clear_lander_scores()
    _wait(250)
    assert not view.undo_strip.isHidden()
    _wait(400)
    assert view.undo_strip.isHidden()


def test_the_pointer_on_the_strip_holds_it_up(library, qapp, monkeypatch):
    monkeypatch.setattr(mv, 'NOTE_SHOW_MS', 60)
    monkeypatch.setattr(mv, 'NOTE_HOVER_RECHECK_MS', 60)
    view = MissionView(library)
    hovered = [True]
    view.undo_strip.underMouse = lambda: hovered[0]
    view.clear_lander_scores()
    _wait(300)
    assert not view.undo_strip.isHidden()
    hovered[0] = False
    _wait(300)
    assert view.undo_strip.isHidden()


def test_changing_the_library_is_announced(library, qapp):
    view = MissionView(library)
    seen = []
    view.library_changed.connect(lambda: seen.append(True))
    view.select_row(0)
    view.delete_selected()
    view.undo_delete()
    view.list_widget.item(0).setCheckState(Qt.Unchecked)
    assert len(seen) == 3


# --- the Options menu: what each line does, before it is clicked ------------

def test_each_options_line_shows_what_kind_it_is(library, qapp):
    """The operator, 2026-11-11: "some options are just check boxes and some
    take you to a new screen, but they all just look like words until you
    click". A switch on each line that turns something on or off, as it is;
    a window, and "...", on each that opens one; the rest act at once."""
    from PyQt5.QtGui import QIcon
    view = MissionView(library)
    marks = {}
    for action in view.options_menu.actions():
        if action.isSeparator() or action.menu() is not None:
            continue
        on = action.icon().pixmap(24, 24, QIcon.Normal, QIcon.On).toImage()
        off = action.icon().pixmap(24, 24, QIcon.Normal, QIcon.Off).toImage()
        if action.icon().isNull():
            marks[action.text()] = 'none'
        elif action.isCheckable():
            assert on != off, f'{action.text()}: on and off look the same'
            marks[action.text()] = 'switch'
        else:
            marks[action.text()] = 'window'
        assert action.icon().isNull() or action.isIconVisibleInMenu(), action.text()
    assert marks == {
        mv.NEW_TEXT: 'window', mv.EDIT_TEXT: 'window', mv.DELETE_TEXT: 'none',
        mv.IDLE_LIGHTING_TEXT: 'window', mv.CLEAR_SCORES_TEXT: 'none',
        mv.OBJECTS_TEXT: 'window', mv.MANUAL_TEXT: 'window', mv.MUSIC_MUTE_TEXT: 'switch',
        mv.OBJECT_SOUNDS_MUTE_TEXT: 'switch', mv.CONTACT_STOP_OFF_TEXT: 'switch',
        mv.DOOR_SENSOR_OFF_TEXT: 'switch', mv.CODE_TYPING_TEXT: 'switch',
        mv.CHANGE_PIN_TEXT: 'window'}, marks
    assert all(text.endswith('...') == (kind == 'window') for text, kind in marks.items())


def _menu_icon_colours(view, action):
    """Count the theme colours in the icon column of one line of the rendered menu."""
    from PyQt5.QtGui import QColor
    from arm_station.ui.theme import PALETTE, load_stylesheet
    view.options_menu.setStyleSheet(load_stylesheet())
    image = view.options_menu.grab().toImage()
    rect = view.options_menu.actionGeometry(action)

    def near(colour, pixel):
        c = QColor(PALETTE[colour])
        return max(abs(pixel.red() - c.red()), abs(pixel.green() - c.green()),
                   abs(pixel.blue() - c.blue())) < 30
    counts = dict.fromkeys(('accent', 'ok', 'muted'), 0)
    for x in range(rect.left(), rect.left() + 44):
        for y in range(rect.top(), rect.bottom()):
            pixel = image.pixelColor(x, y)
            for colour in counts:
                counts[colour] += near(colour, pixel)
    return counts


def test_a_switch_and_a_window_are_told_apart_by_colour_and_size(library, qapp):
    """The operator, 2026-11-12: the tick boxes "look very similar to the
    options that open new windows". A window line is blue and has no green or
    grey; a switch is grey while off and green while on, and never blue. Both
    are drawn 24 px across, not a menu's 16."""
    from arm_station.ui.icons import MENU_ICON_SIZE
    from PyQt5.QtWidgets import QStyle
    view = MissionView(library)
    style = view.options_menu.style()
    assert style.pixelMetric(QStyle.PM_SmallIconSize, None, view.options_menu) == MENU_ICON_SIZE == 24
    window = _menu_icon_colours(view, view.objects_action)
    view.contact_stop_off_action.setChecked(False)
    off = _menu_icon_colours(view, view.contact_stop_off_action)
    view.contact_stop_off_action.setChecked(True)
    on = _menu_icon_colours(view, view.contact_stop_off_action)
    assert window['accent'] > 60 and window['ok'] == 0, window
    assert off['muted'] > 30 and off['accent'] == 0 and off['ok'] == 0, off
    assert on['ok'] > 60 and on['accent'] == 0, on
