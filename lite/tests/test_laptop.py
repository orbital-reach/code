"""
laptop.py's parts, each on its own. test_lite_runs.py holds them on the station's real window.
"""

import pytest
from PyQt5.QtWidgets import QApplication, QComboBox, QWidget

from station_lite import laptop


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def test_one_window_is_written_only_where_nothing_was(tmp_path):
    path = laptop.write_station_config(tmp_path)
    assert path.read_text() == 'layout = "single_window"\n'
    path.write_text('layout = "two_window"\n')
    laptop.write_station_config(tmp_path)
    assert path.read_text() == 'layout = "two_window"\n'


def test_no_camera_is_handed_on_the_arm_view_is_the_one_view():
    from types import SimpleNamespace as Cam
    cameras = (Cam(id='wrist'), Cam(id='sim_overhead'), Cam(id='sim_wrist'))
    assert laptop.lite_cameras(cameras) == ()


def test_the_mission_list_is_one_list_and_has_no_way_into_the_editor(qapp):
    from arm_station.missions import search
    from arm_station.ui import mission_view
    view = mission_view.MissionView()
    assert [view.tab_bar.tabData(i) for i in range(view.tab_bar.count())] == list(search.GROUPS)
    view.set_group(search.GROUP_SIMULATION)          # left on another tab
    laptop.fit_mission_list(view)
    view.show()
    qapp.processEvents()
    assert [view.tab_bar.tabData(i) for i in range(view.tab_bar.count())] == [search.GROUP_ALL]
    assert view.group == search.GROUP_ALL and not view.tab_bar.isVisible()
    texts = [a.text() for a in view.options_menu.actions()]
    assert mission_view.NEW_TEXT not in texts and mission_view.EDIT_TEXT not in texts
    assert mission_view.DELETE_TEXT in texts         # the rest of Options stays


def test_the_cameras_side_is_only_as_wide_as_path(qapp):
    from arm_station.ui.views import CamerasView, PATH_TAB_WIDTH, WAYPOINTS_WIDTH
    view = CamerasView(())
    view.resize(900, 600)
    laptop.narrow_cameras_side(view)
    view.show()
    qapp.processEvents()
    tab = PATH_TAB_WIDTH
    assert not view.panel.isVisible() and view.width() == tab, (view.width(), tab)
    view.show_path(True)
    qapp.processEvents()
    assert view.waypoints.isVisible() and view.width() == tab + WAYPOINTS_WIDTH, view.width()
    view.show_path(False)
    qapp.processEvents()
    assert view.width() == tab


def test_a_hidden_name_stays_hidden_however_often_it_is_shown(qapp):
    keeper = laptop._KeepHidden()
    qapp.installEventFilter(keeper)
    try:
        hidden, kept = QWidget(), QWidget()
        hidden.setObjectName('blockCode')
        kept.setObjectName('missionGoButton')
        made_later = QWidget()
        made_later.setObjectName('shutdownButton')
        for widget in (hidden, kept, made_later):
            widget.show()
            qapp.processEvents()
        assert not hidden.isVisible() and not made_later.isVisible() and kept.isVisible()
        hidden.setVisible(True)
        qapp.processEvents()
        assert not hidden.isVisible()
    finally:
        qapp.removeEventFilter(keeper)


def test_the_startup_switches_leave_the_mode_list_and_stay_out(qapp):
    from arm_station.ui.control_panel import STARTUP_PAGE
    panel = type('Panel', (), {})()
    panel.mode_box = QComboBox()

    def fill():
        panel.mode_box.clear()
        panel.mode_box.addItem('Manual mode', 'HEAD')
        panel.mode_box.insertSeparator(panel.mode_box.count())
        panel.mode_box.addItem('Startup switches', STARTUP_PAGE)
    panel._fill_mode_box = fill
    laptop.drop_startup_page(panel)
    assert [panel.mode_box.itemText(i) for i in range(panel.mode_box.count())] == ['Manual mode']
    panel._fill_mode_box()                       # the station fills it again
    assert panel.mode_box.count() == 1
