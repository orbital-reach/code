"""P2's demo, executable.

`docs/station-roadmap.md` words it as: *author a mission through the file
picker, hide it, search it, run it to MISSION ACCOMPLISHED, restart the app,
it is still there.* The roadmap's own rule is that a phase is only done when a
named test or demo is cited beside it, so the demo lives here rather than in a
scratch script somebody has to remember to run.

Unlike the other test files, this one deliberately goes the long way round -
through the widgets, the store and the real seed missions - because the point
is the seam between them, not any single rule. The focused tests next door are
what say *why* something behaves as it does; this one only says the whole
thing still works.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage

from arm_station.missions.store import MissionStore
from arm_station.ui.mission_panel import PAGE_COMPLETE, MissionPanel


@pytest.fixture
def data_root(tmp_path):
    return tmp_path / 'station_data'


@pytest.fixture
def chosen_picture(tmp_path):
    """Stands in for whatever a teacher picks out of their photos."""
    path = tmp_path / 'moon_rock.png'
    QImage(64, 48, QImage.Format_RGB888).save(str(path), 'PNG')
    return path


def test_the_p2_demo(data_root, chosen_picture, qapp):
    store = MissionStore(data_root)
    store.ensure_seeded()
    panel = MissionPanel(store)
    # The one modal in the station, replaced by the value it would return.
    panel.editor.pick_file = lambda _parent: str(chosen_picture)

    # --- author a mission through the file picker ------------------------
    panel.select_view.new_action.trigger()
    panel.editor.name_edit.setText('Moon Rock Grab')
    panel.editor.briefing_edit.setPlainText('Collect the rock and bring it home.')
    panel.editor.briefing_picture.choose_button.click()
    panel.editor.step_rows[0].text_edit.setPlainText('Reach out to the rock')
    panel.editor.add_step().text_edit.setPlainText('Close the gripper')
    panel.editor.complete_picture.choose_button.click()

    assert panel.editor.save() is True, panel.editor.problems
    authored = store.load('moon_rock_grab')
    assert authored.name == 'Moon Rock Grab'
    assert len(authored.images()) == 2, 'the chosen pictures did not come with it'
    for relative in authored.images():
        assert (store.mission_dir('moon_rock_grab') / relative).is_file()

    view = panel.select_view

    # --- hide it ---------------------------------------------------------
    row = [m.id for m in view.missions_shown].index('moon_rock_grab')
    view.list_widget.item(row).setCheckState(Qt.Unchecked)
    assert 'moon_rock_grab' not in [m.id for m in view.missions_shown]
    assert store.load('moon_rock_grab').visible is False

    view.hidden_box.setChecked(True)
    row = [m.id for m in view.missions_shown].index('moon_rock_grab')
    view.list_widget.item(row).setCheckState(Qt.Checked)
    view.hidden_box.setChecked(False)
    assert store.load('moon_rock_grab').visible is True

    # --- search it -------------------------------------------------------
    # 'moon', not 'rock': the space seeds (2026-10-15) say rock and Rocket.
    # And 'collect' with it: Moon Base Builder (2026-10-30) says moon too,
    # and only Comet Catcher says collect.
    view.search_box.setText('moon collect')
    assert [m.id for m in view.missions_shown] == ['moon_rock_grab']

    # A word that appears only in a step. `satellite_panel` says "gripper"
    # too, so two hits here is the search working, not a collision.
    view.search_box.setText('gripper')
    found = [m.id for m in view.missions_shown]
    assert 'moon_rock_grab' in found
    assert 'first_flight' not in found
    view.search_box.setText('')

    # --- run it to MISSION ACCOMPLISHED ----------------------------------
    mission = [m for m in view.missions_shown if m.id == 'moon_rock_grab'][0]
    panel.start_mission(mission)
    panel.next_step()
    assert panel.step_page.heading.text() == 'STEP 1 OF 2'
    panel.next_step()
    assert panel.step_page.heading.text() == 'STEP 2 OF 2'
    panel.next_step()
    assert panel.page == PAGE_COMPLETE
    assert panel.complete_page.heading.text() == 'MISSION ACCOMPLISHED'
    assert panel.complete_page.picture.has_picture

    # --- restart the app, it is still there ------------------------------
    restarted = MissionStore(data_root)
    restarted.ensure_seeded()
    second = MissionPanel(restarted)
    again = [m for m in second.select_view.missions_shown
             if m.id == 'moon_rock_grab']
    assert again, 'the authored mission did not survive a restart'
    assert again[0].name == 'Moon Rock Grab'
    assert again[0].briefing_text == 'Collect the rock and bring it home.'
    assert [s.text for s in again[0].steps] == ['Reach out to the rock',
                                                'Close the gripper']
    for relative in again[0].images():
        assert (restarted.mission_dir('moon_rock_grab') / relative).is_file()


def test_seeding_a_second_time_does_not_duplicate_anything(data_root, qapp):
    """The restart half of the demo, on its own: a restart is not a reseed."""
    first = MissionStore(data_root)
    assert first.ensure_seeded(), 'nothing was seeded at all'
    before = sorted(m.id for m in first.load_all().missions)

    second = MissionStore(data_root)
    assert second.ensure_seeded() == []
    assert sorted(m.id for m in second.load_all().missions) == before
