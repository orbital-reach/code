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


def test_only_the_cameras_lite_draws_are_handed_on():
    from types import SimpleNamespace as Cam
    cameras = (Cam(id='wrist'), Cam(id='sim_overhead'), Cam(id='sim_radar'), Cam(id='sim_wrist'))
    kept = laptop.lite_cameras(cameras, {'sim_overhead': 1, 'sim_wrist': 2})
    assert [c.id for c in kept] == ['sim_overhead', 'sim_wrist']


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
