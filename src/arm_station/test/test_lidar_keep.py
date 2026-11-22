"""
SCAN OPTIONS' "Remember only the last n sweeps" (D-078).

The user: "for the gui for the lidar, can we add an option that when on
causes the lidar to "forget" scans as it records them, so you only see the
most recent X sweeps?"

Here: the kept count and its file, the ticks in the ARM VIEW's SCAN OPTIONS
menu, the bridge carrying the count latched to a cloud builder that starts
later, and the station wiring it. What the cloud builder does with it is
arm_lidar's test_cloud_builder.py. Nothing joins the station's ROS graph:
the bridge runs on a domain of its own.
"""

from pathlib import Path
import re
import time

import pytest
import rclpy
from std_msgs.msg import Int32

from arm_station import lidar_mode as lm
from arm_station.ui.views import (KEEP_EVERY_TEXT, KEEP_LAST_TEXT, LIDAR_CLEAR_TEXT,
                                  OpsView)

# A domain no station or other test uses.
TEST_DOMAIN = 209
CLOUD_BUILDER = (Path(__file__).resolve().parents[2]
                 / 'arm_lidar' / 'arm_lidar' / 'cloud_builder.py')


# --- the kept count ----------------------------------------------------------------------

def test_every_sweep_is_remembered_until_something_else_is_picked(tmp_path):
    assert lm.read_keep_sweeps(str(tmp_path)) == lm.KEEP_EVERY_SWEEP == 0
    assert lm.DEFAULT_KEEP_SWEEPS == lm.KEEP_EVERY_SWEEP


def test_the_count_is_kept_by_rename_and_read_back(tmp_path):
    for sweeps in lm.KEEP_SWEEPS:
        lm.save_keep_sweeps(sweeps, str(tmp_path))
        assert lm.read_keep_sweeps(str(tmp_path)) == sweeps
    path = lm.keep_sweeps_file(str(tmp_path))
    assert path == tmp_path / 'arm_station' / 'lidar_keep_sweeps'
    assert path.read_text(encoding='utf-8') == f'{lm.KEEP_SWEEPS[-1]}\n'
    assert sorted(p.name for p in path.parent.iterdir()) == ['lidar_keep_sweeps']


@pytest.mark.parametrize('sweeps', [7, -1, 10.5, '10', None, False])
def test_a_count_not_offered_is_not_saved(tmp_path, sweeps):
    with pytest.raises(ValueError):
        lm.save_keep_sweeps(sweeps, str(tmp_path))
    assert not lm.keep_sweeps_file(str(tmp_path)).exists()


@pytest.mark.parametrize('text', ['', 'ten\n', '7\n', '-50\n', '50 sweeps\n'])
def test_a_file_that_makes_no_sense_is_every_sweep(tmp_path, text):
    path = lm.keep_sweeps_file(str(tmp_path))
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding='utf-8')
    assert lm.read_keep_sweeps(str(tmp_path)) == lm.KEEP_EVERY_SWEEP


def test_it_is_not_the_scan_modes_file(tmp_path):
    """Two choices, two files: saving one leaves the other as it was."""
    lm.save_scan_mode(lm.SCAN_AUTO, str(tmp_path))
    lm.save_keep_sweeps(50, str(tmp_path))
    assert lm.read_scan_mode(str(tmp_path)) == lm.SCAN_AUTO
    lm.save_scan_mode(lm.SCAN_MANUAL, str(tmp_path))
    assert lm.read_keep_sweeps(str(tmp_path)) == 50


# --- the menu ----------------------------------------------------------------------------

def menu_lines(ops):
    """Return SCAN OPTIONS' entries in order, a line as '---'."""
    return ['---' if a.isSeparator() else a.text() for a in ops.lidar_menu.actions()]


def test_the_ticks_sit_between_the_modes_and_clear_scan(qapp):
    ops = OpsView()
    ops.set_tool('lidar')
    keeps = [KEEP_EVERY_TEXT] + [KEEP_LAST_TEXT.format(n=n) for n in lm.KEEP_SWEEPS[1:]]
    assert menu_lines(ops) == (['Manual scan', 'Semi-auto scan', 'Automatic scan', '---']
                               + keeps + ['---', LIDAR_CLEAR_TEXT])
    assert keeps == ['Remember every sweep', 'Remember only the last 10 sweeps',
                     'Remember only the last 50 sweeps', 'Remember only the last 200 sweeps']


def test_one_tick_at_a_time_every_sweep_to_start(qapp):
    ops = OpsView()
    assert ops.keep_sweeps() == 0
    assert [n for n, a in ops.keep_sweeps_actions.items() if a.isChecked()] == [0]
    ops.keep_sweeps_actions[50].trigger()
    assert [n for n, a in ops.keep_sweeps_actions.items() if a.isChecked()] == [50]
    # ...and picking one leaves the scan mode as it was.
    assert ops.scan_mode() == lm.DEFAULT_SCAN_MODE


def test_picking_says_so_and_showing_the_saved_one_does_not(qapp):
    ops = OpsView()
    changed = []
    ops.keep_sweeps_changed.connect(changed.append)
    ops.set_keep_sweeps(200)
    assert changed == [] and ops.keep_sweeps() == 200
    ops.keep_sweeps_actions[10].trigger()
    ops.keep_sweeps_actions[0].trigger()
    assert changed == [10, 0] and ops.keep_sweeps() == 0
    ops.set_keep_sweeps(7)                    # not offered: nothing changes
    assert ops.keep_sweeps() == 0


def test_the_ticks_are_live_whenever_the_menu_shows(qapp):
    """They are the cloud's, not how the arm moves: a cloud run by hand too."""
    ops = OpsView()
    ops.set_lidar_available(True)             # a cloud, the lidar not fitted
    assert not ops.lidar_button.isHidden()
    assert not any(a.isEnabled() for a in ops.scan_mode_actions.values())
    assert all(a.isEnabled() for a in ops.keep_sweeps_actions.values())


def test_each_tick_says_what_it_does(qapp):
    ops = OpsView()
    for n, action in ops.keep_sweeps_actions.items():
        tip = action.toolTip()
        assert ('Clear scan' in tip) if n == 0 else (f'last {n} sweeps' in tip), n


# --- the bridge and the station ----------------------------------------------------------

@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


def pump(qapp, node, done, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
        qapp.processEvents()
        if done():
            return True
    return False


def test_the_count_is_latched_for_a_cloud_builder_that_starts_later(qapp, ros):
    from rclpy.node import Node
    from arm_station.ros.bridge import LATCHED, LIDAR_KEEP_SWEEPS_TOPIC, StationBridge
    bridge = StationBridge(node_name='station_gui_lidar_keep_test')
    bridge.start()
    bridge.publish_lidar_keep_sweeps(10)
    bridge.publish_lidar_keep_sweeps(50)
    counts = []
    late = Node('late_lidar_keep_test')
    late.create_subscription(Int32, LIDAR_KEEP_SWEEPS_TOPIC, counts.append, LATCHED)
    arrived = pump(qapp, late, lambda: counts)
    late.destroy_node()
    bridge.stop()
    assert arrived
    assert [m.data for m in counts] == [50]


def test_the_bridge_and_the_cloud_builder_name_one_topic():
    """arm_station does not import arm_lidar, so the two strings are held here."""
    from arm_station.ros.bridge import LIDAR_KEEP_SWEEPS_TOPIC
    source = CLOUD_BUILDER.read_text(encoding='utf-8')
    (theirs,) = re.findall(r"^KEEP_SWEEPS_TOPIC = '([^']+)'$", source, re.M)
    assert theirs == LIDAR_KEEP_SWEEPS_TOPIC == '/station/lidar/keep_sweeps'


def test_the_station_wires_the_count():
    import arm_station.station_app as app
    source = Path(app.__file__).read_text()
    for line in ('shell.ops_view.set_keep_sweeps(read_keep_sweeps())',
                 'shell.ops_view.keep_sweeps_changed.connect(save_keep_sweeps)',
                 'shell.ops_view.keep_sweeps_changed.connect(bridge.publish_lidar_keep_sweeps)',
                 'bridge.publish_lidar_keep_sweeps(shell.ops_view.keep_sweeps())'):
        assert len(re.findall(r'^\s*' + re.escape(line) + r'$', source, re.M)) == 1, line
    # Said once ROS is up, and after the saved count is shown.
    said = re.search(r'^\s*bridge\.publish_lidar_keep_sweeps\(shell', source, re.M).start()
    assert said > re.search(r'^\s*bridge\.start\(\)$', source, re.M).start()
    assert said > re.search(r'^\s*shell\.ops_view\.set_keep_sweeps\(', source, re.M).start()
