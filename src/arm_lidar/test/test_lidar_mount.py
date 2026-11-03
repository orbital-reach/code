"""
Hold up where lidar_mount says the lidar is.

The mount is a stopgap (config/mounts.yaml says why), but every point the
cloud builder places goes through it, so a wrong sign here is a cloud in the
wrong place. The flange face is held to the number arm_description already
measured, so the two cannot drift apart.
"""
import importlib
import math
import pathlib
import sys

import pytest
import yaml

PKG = pathlib.Path(__file__).resolve().parents[1]
MOUNTS = PKG / 'config' / 'mounts.yaml'
WRIST_MOUNT = (PKG.parent / 'arm_description' / 'config' / 'camera_mounts'
               / 'arducam_wrist.yaml')


@pytest.fixture
def lm():
    """Import the module under test."""
    sys.path.insert(0, str(PKG))
    return importlib.reload(importlib.import_module('arm_lidar.lidar_mount'))


@pytest.fixture
def taped(lm):
    """Return the shipped temporary mount."""
    return lm.load_mount(MOUNTS, 'c1_flange_temp')


def test_the_taped_mount_hangs_off_the_flange(taped):
    assert taped['parent'] == 'link6'


def test_its_flange_face_is_the_one_arm_description_measured(taped):
    wrist = yaml.safe_load(WRIST_MOUNT.read_text())['arducam_wrist']
    assert taped['flange_offset'] == wrist['flange_offset']


def test_its_yaw_is_the_one_the_operator_gave(taped):
    # The operator's mount of 2026-11-02, from their words against the wrist
    # camera (mounts.yaml, docs/lidar.md s14); the taped mount's -90 deg was
    # checked two ways (s10). Change it only with a new check: every point in
    # the cloud turns with it.
    assert taped['yaw'] == pytest.approx(math.pi / 4, abs=1e-4)


def test_its_standoff_is_the_one_the_operator_measured(taped):
    assert taped['standoff'] == pytest.approx(0.02066)


def test_the_body_is_slamtecs_listed_size(taped):
    assert taped['body'] == [0.0556, 0.0556, 0.0413]


def test_the_scan_plane_is_inside_the_body(taped):
    assert 0 < taped['scan_height'] < taped['body'][2]


def test_lidar_link_sits_in_the_scan_plane_above_the_face(lm, taped):
    (x, y, z), _ = lm.mount_pose(taped)
    assert (x, y) == (0.0, 0.0)
    assert z == pytest.approx(taped['flange_offset'] + taped['standoff']
                              + taped['scan_height'])


def test_the_body_box_sits_the_standoff_out_from_the_flange_face(lm, taped):
    (_, _, z), _ = lm.mount_pose(taped)
    bottom = z + lm.body_centre_z(taped) - taped['body'][2] / 2
    assert bottom == pytest.approx(taped['flange_offset'] + taped['standoff'])


def test_a_mount_with_no_standoff_rests_on_the_flange_face(lm, taped):
    entry = {k: v for k, v in taped.items() if k != 'standoff'}
    (_, _, z), _ = lm.mount_pose(entry)
    bottom = z + lm.body_centre_z(entry) - entry['body'][2] / 2
    assert bottom == pytest.approx(entry['flange_offset'])


@pytest.mark.parametrize('yaw_deg', [0, 90, -45, 180])
def test_yaw_is_a_turn_about_the_flange_axis_only(lm, taped, yaw_deg):
    entry = dict(taped, yaw=math.radians(yaw_deg), roll=0.0, pitch=0.0)
    _, (qx, qy, qz, qw) = lm.mount_pose(entry)
    assert (qx, qy) == (0.0, 0.0)
    assert 2 * math.atan2(qz, qw) == pytest.approx(math.radians(yaw_deg))
    assert qx * qx + qy * qy + qz * qz + qw * qw == pytest.approx(1.0)


def _matrix(q):
    """Return the rotation matrix of an (x, y, z, w) quaternion."""
    x, y, z, w = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def _rz_ry_rx(yaw, pitch, roll):
    """Return Rz(yaw) . Ry(pitch) . Rx(roll), written out by hand."""
    import numpy as np
    cz, sz, cy, sy, cx, sx = (math.cos(yaw), math.sin(yaw), math.cos(pitch),
                              math.sin(pitch), math.cos(roll), math.sin(roll))
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    return rz @ ry @ rx


@pytest.mark.parametrize('yaw, pitch, roll', [
    (-90, 0, 0), (0, 10, 0), (0, 0, 10), (-90, 2.29, 9.22), (30, -5, 7)])
def test_roll_and_pitch_are_about_the_lidars_own_axes(lm, taped, yaw, pitch, roll):
    import numpy as np
    entry = dict(taped, yaw=math.radians(yaw), pitch=math.radians(pitch),
                 roll=math.radians(roll))
    _, q = lm.mount_pose(entry)
    assert np.allclose(_matrix(q), _rz_ry_rx(*map(math.radians, (yaw, pitch, roll))))


def test_a_mount_with_no_roll_or_pitch_sits_flat(lm, taped):
    flat = {k: v for k, v in taped.items() if k not in ('roll', 'pitch')}
    _, (qx, qy, _, _) = lm.mount_pose(flat)
    assert (qx, qy) == pytest.approx((0.0, 0.0), abs=1e-12)


def test_the_transform_names_parent_and_lidar_link(lm, taped):
    t = lm.make_transform(taped, stamp=None or _stamp())
    assert t.header.frame_id == 'link6'
    assert t.child_frame_id == 'lidar_link'


def test_the_markers_show_the_body_and_the_arrow_forward(lm, taped):
    from visualization_msgs.msg import Marker
    box, arrow = lm.make_markers(taped, _stamp()).markers
    assert box.type == Marker.CUBE
    assert [box.scale.x, box.scale.y, box.scale.z] == taped['body']
    assert arrow.type == Marker.ARROW
    # An arrow marker points along its pose's +x: the lidar's forward.
    assert arrow.pose.orientation.w == 1.0
    assert all(m.header.frame_id == 'lidar_link' for m in (box, arrow))


def test_an_unknown_mount_names_the_ones_there_are(lm):
    with pytest.raises(lm.MountError) as caught:
        lm.load_mount(MOUNTS, 'nowhere')
    assert 'c1_flange_temp' in str(caught.value)


def test_a_mount_missing_a_number_is_refused(lm, tmp_path):
    path = tmp_path / 'mounts.yaml'
    path.write_text('mounts:\n  half:\n    parent: link6\n')
    with pytest.raises(lm.MountError) as caught:
        lm.load_mount(path, 'half')
    assert 'yaw' in str(caught.value)


def _stamp():
    """Return a zero builtin_interfaces Time."""
    from builtin_interfaces.msg import Time
    return Time()
