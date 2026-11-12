"""The radar and the sound finder (D-064): the pictures, by their pixels, and the node.

The user's aside to D-062: every object a camera has seen as a blip, named
once scanned and "Unknown" before, at its last-seen place; and the sounds'
directions, the one faced in the middle, scrolling as the arm turns,
taller as it comes near. Drawn from the sound node's HeardObjects, so they
turn as the pans do (test_object_sounds.py holds the pans).
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest
import rclpy
import yaml

import arm_station
from arm_station.radar import draw

assert '/src/arm_station/' in arm_station.__file__, arm_station.__file__

TEST_DOMAIN = 201
REPO = Path(arm_station.__file__).resolve().parents[3]


def seen(tag=7, position=(0.2, 0.0, 0.02), scanned=False, volume=0.0, clarity=0.0,
         name='Lost satellite'):
    return draw.Seen(tag=tag, name=name, position=position, scanned=scanned,
                     has_sound=volume > 0, volume=volume, clarity=clarity)


def colour_near(img, u, v, colour, radius=3):
    """Whether `colour` is drawn within `radius` px of (u, v)."""
    u, v = int(round(u)), int(round(v))
    patch = img[max(v - radius, 0):v + radius + 1, max(u - radius, 0):u + radius + 1]
    return bool((patch == np.array(colour, np.uint8)).all(axis=2).any())


# --- where things land ---------------------------------------------------------------

def test_ahead_is_up_and_the_arms_left_is_left():
    cx, cy = draw.WIDTH / 2, draw.HEIGHT / 2
    u, v = draw.radar_pixel((0.2, 0.0), 0.0)          # facing +x, the thing ahead
    assert u == pytest.approx(cx) and v < cy
    u, v = draw.radar_pixel((0.0, 0.2), 0.0)          # +y is the arm's left
    assert u < cx and v == pytest.approx(cy)
    u, v = draw.radar_pixel((0.0, 0.2), math.pi / 2)  # turned to face +y: now ahead
    assert u == pytest.approx(cx) and v < cy
    # The walls' corner, 0.54 m off, is inside the picture.
    u, v = draw.radar_pixel(draw.WALLS[1], 0.0)
    assert 0 <= u < draw.WIDTH and 0 <= v < draw.HEIGHT


def test_the_walls_are_enclosure_yamls_and_the_radar_reaches_past_them():
    from arm_station.radar.node import enclosure_walls
    path = REPO / 'src' / 'arm_description' / 'config' / 'enclosure.yaml'
    assert enclosure_walls(path) == draw.WALLS
    assert enclosure_walls(path.with_name('nowhere.yaml')) == draw.WALLS
    assert draw.RANGE_M > max(abs(v) for corner in draw.WALLS for v in corner)
    # A smaller box: a shorter reach, so the same thing lands farther out.
    small = ((-0.30, -0.30), (0.30, 0.30))
    assert draw.reach(small) < draw.RANGE_M


def test_a_thing_past_the_reach_is_pinned_hollow_at_the_edge():
    """The operator's tag 0.65 m out (2026-11-10) was drawn off the picture."""
    out = (-0.613, -0.215, 0.35)                    # tag_objects' place for it
    (x, y), far = draw.on_radar(out)
    assert far == pytest.approx(math.hypot(-0.613, -0.215))
    assert math.hypot(x, y) == pytest.approx(draw.RANGE_M)
    assert math.atan2(y, x) == pytest.approx(math.atan2(-0.215, -0.613))
    assert draw.on_radar((0.2, 0.0, 0.0)) == ((0.2, 0.0), None)
    img = draw.radar([seen(7, out, scanned=True)], facing=0.0)
    u, v = draw.radar_pixel((x, y), 0.0)
    assert 0 <= u < draw.WIDTH and 0 <= v < draw.HEIGHT
    assert colour_near(img, u, v, draw.SCANNED, radius=draw.BLIP_PX)
    centre = img[int(round(v)), int(round(u))]
    assert tuple(centre) != draw.SCANNED, 'hollow, unlike one inside the reach'


def test_scanned_blips_are_green_and_named_and_the_rest_amber():
    img = draw.radar([seen(7, (0.2, 0.0, 0.02), scanned=True),
                      seen(8, (0.0, 0.2, 0.02), name='Pulsar probe')], facing=0.0)
    assert img.shape == (draw.HEIGHT, draw.WIDTH, 3) and img.dtype == np.uint8
    green = draw.radar_pixel((0.2, 0.0), 0.0)
    amber = draw.radar_pixel((0.0, 0.2), 0.0)
    assert colour_near(img, *green, draw.SCANNED) and not colour_near(img, *green, draw.UNKNOWN)
    assert colour_near(img, *amber, draw.UNKNOWN) and not colour_near(img, *amber, draw.SCANNED)
    assert draw.label(seen(scanned=True)) == 'Lost satellite'
    assert draw.label(seen(scanned=False)) == draw.UNKNOWN_TEXT


def test_one_no_camera_sees_now_is_grey_and_says_last_seen():
    """The operator, 2026-11-10: seen now one colour and label, not seen now another."""
    gone = seen(7, (0.2, 0.0, 0.02), scanned=True, name='Test cube')
    gone = draw.Seen(**{**gone.__dict__, 'in_view': False})
    img = draw.radar([gone, seen(8, (0.0, 0.2, 0.02), scanned=True)], facing=0.0)
    at_gone = draw.radar_pixel((0.2, 0.0), 0.0)
    at_seen = draw.radar_pixel((0.0, 0.2), 0.0)
    assert colour_near(img, *at_gone, draw.GONE) and not colour_near(img, *at_gone, draw.SCANNED)
    assert colour_near(img, *at_seen, draw.SCANNED)
    assert draw.radar_label(gone) == 'Test cube (last seen)'
    assert draw.radar_label(seen(8, scanned=True)) == 'Lost satellite'
    assert draw.colour(gone, card=True) == draw.CARD     # its card open: the card's colour


def test_nothing_seen_draws_no_blip_and_the_tool_is_a_cross():
    img = draw.radar([], facing=0.0, tool=(0.15, -0.1, 0.2))
    for c in (draw.SCANNED, draw.UNKNOWN):
        assert not (img == np.array(c, np.uint8)).all(axis=2).any()
    assert colour_near(draw.radar([], 0.0, tool=(0.15, -0.1, 0.2)),
                       *draw.radar_pixel((0.15, -0.1), 0.0), draw.TOOL)


def test_a_card_open_shows_its_blip_in_the_cards_colour():
    img = draw.radar([seen(7, scanned=True, volume=1.0, clarity=1.0)], 0.0, card=7)
    assert colour_near(img, *draw.radar_pixel((0.2, 0.0), 0.0), draw.CARD)


# --- the sound finder -----------------------------------------------------------------

def test_loudness_is_in_decibels_from_the_line_to_full():
    from arm_station.sound import object_sounds as os_
    assert draw.loudness(0.0) == 0.0 and draw.loudness(1.0) == 1.0
    assert draw.loudness(0.01) == 0.0                  # 40 dB under: the line
    faint, near = draw.loudness(os_.FAINT_VOLUME), draw.loudness(os_.NEAR_VOLUME)
    # Two fifths and three quarters until the levels rose, 2026-11-10.
    assert 0.5 < faint < 0.65 and 0.95 < near < 1.0


def test_the_sound_faced_is_in_the_middle_and_one_to_the_left_is_left():
    ahead = draw.finder_curve([seen(7, (0.2, 0.0), volume=0.3, clarity=1.0)], 0.0)
    assert abs(int(np.argmax(ahead[0])) - draw.WIDTH // 2) <= 1
    left = draw.finder_curve([seen(7, (0.0, 0.2), volume=0.3, clarity=1.0)], 0.0)
    peak = int(np.argmax(left[0]))
    assert peak == pytest.approx(draw.finder_u(math.pi / 2), abs=1) and peak < draw.WIDTH // 2
    # The arm turns to face it: the spike comes to the middle.
    turned = draw.finder_curve([seen(7, (0.0, 0.2), volume=0.3, clarity=1.0)], math.pi / 2)
    assert abs(int(np.argmax(turned[0])) - draw.WIDTH // 2) <= 1


def test_nearer_is_taller_and_clearer_is_narrower_and_silence_is_no_spike():
    faint = draw.finder_curve([seen(volume=0.06, clarity=0.0)], 0.0)[0]
    near = draw.finder_curve([seen(volume=0.3, clarity=1.0)], 0.0)[0]
    assert near.max() > faint.max()
    width = lambda curve: int((curve > curve.max() / 2).sum())  # noqa: E731
    assert width(near) < width(faint)
    assert draw.finder_curve([seen(volume=0.0)], 0.0)[0].max() == 0.0
    # Not knowing which way the arm faces, nothing is placed.
    assert draw.finder_curve([seen(volume=0.3)], None)[1] == []


def test_a_spike_behind_wraps_round_both_ends():
    curve = draw.finder_curve([seen(7, (-0.2, 0.0), volume=0.3, clarity=0.0)], 0.0)[0]
    assert curve[draw.FINDER_MARGIN] > 0.5 * curve.max()
    assert curve[draw.WIDTH - 1 - draw.FINDER_MARGIN] > 0.5 * curve.max()


def test_the_finder_draws_the_loudest_in_its_colour():
    img = draw.finder([seen(7, (0.2, 0.0), scanned=True, volume=0.3, clarity=1.0)], 0.0)
    assert (img == np.array(draw.SCANNED, np.uint8)).all(axis=2).any()
    img = draw.finder([seen(7, (0.2, 0.0), volume=0.3, clarity=1.0)], 0.0)
    assert (img == np.array(draw.UNKNOWN, np.uint8)).all(axis=2).any()
    assert not (img == np.array(draw.SCANNED, np.uint8)).all(axis=2).any()


# --- the node -----------------------------------------------------------------------------

@pytest.fixture
def ros():
    rclpy.init(domain_id=TEST_DOMAIN)
    yield
    if rclpy.ok():
        rclpy.shutdown()


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def radar(ros, tmp_path):
    from arm_station.radar.node import ObjectRadar
    clock = Clock()
    node = ObjectRadar(root=tmp_path, base_names={501: 'test cube'}, clock=clock)
    node.test_clock = clock
    yield node
    node.destroy_node()


def heard_msg(*objects, facing=0.0, card=-1):
    from arm_interfaces.msg import HeardObject, HeardObjects
    msg = HeardObjects(facing_known=facing is not None, facing=float(facing or 0.0), card=card)
    for tag, xyz, scanned, volume in objects:
        o = HeardObject(tag=tag, placed=xyz is not None, scanned=scanned,
                        has_sound=volume > 0, volume=volume, clarity=1.0)
        if xyz is not None:
            o.position.x, o.position.y, o.position.z = xyz
        msg.objects.append(o)
    return msg


def test_it_publishes_only_while_something_says_where_things_are(radar, monkeypatch):
    infos = []
    for camera_id, pub in radar._infos.items():
        monkeypatch.setattr(pub, 'publish', lambda m, cid=camera_id: infos.append(cid))
    radar.tick()
    assert infos == []                                   # nothing heard yet
    radar._on_heard(heard_msg((7, (0.2, 0.0, 0.02), False, 0.06)))
    radar.tick()
    assert infos == []                                   # and /objects quiet: STANDBY
    radar._on_objects(None)
    radar.tick()
    assert sorted(infos) == sorted(['radar', 'sim_radar', 'sound_finder', 'sim_sound_finder'])
    infos.clear()
    radar.test_clock.t += 2.5                            # /objects gone quiet again
    radar.tick()
    assert infos == []


def test_a_picture_is_drawn_once_and_only_for_who_watches(radar, monkeypatch):
    sent = []
    for camera_id, pub in radar._images.items():
        monkeypatch.setattr(pub, 'publish', lambda m, cid=camera_id: sent.append((cid, m)))
        monkeypatch.setattr(pub, 'get_subscription_count',
                            lambda cid=camera_id: 1 if cid in ('radar', 'sim_radar') else 0)
    calls = []
    real = draw.radar
    monkeypatch.setattr(draw, 'radar', lambda *a, **k: calls.append(1) or real(*a, **k))
    radar._on_heard(heard_msg((7, (0.2, 0.0, 0.02), True, 0.3)))
    radar._on_objects(None)
    radar.tick()
    assert sorted(cid for cid, _ in sent) == ['radar', 'sim_radar'] and calls == [1]
    image = sent[0][1]
    assert (image.encoding, image.width, image.height) == ('rgb8', draw.WIDTH, draw.HEIGHT)
    assert len(image.data) == draw.WIDTH * draw.HEIGHT * 3
    assert image.header.frame_id == f'{sent[0][0]}_optical_frame'


def test_names_are_the_teachers_then_tags_yamls_then_the_number(radar, tmp_path):
    from arm_station.objects import model
    from arm_station.objects.store import ObjectStore
    from arm_station.radar.node import name_of, read_names, seen_from
    ObjectStore(tmp_path).save(model.ScanObject(tag=7, name='Lost satellite'), new=True)
    names = read_names(tmp_path, {501: 'test cube', 7: 'size test'})
    assert names[7] == 'Lost satellite' and names[501] == 'test cube'
    assert name_of(42, names) == 'Tag 42'
    things = seen_from(heard_msg((7, (0.2, 0.0, 0.02), True, 0.0), (9, None, False, 0.0)), names)
    assert [(t.name, t.scanned, t.position is None) for t in things] == [
        ('Lost satellite', True, False), ('Tag 9', False, True)]
    msg = heard_msg((7, (0.2, 0.0, 0.02), True, 0.0), (9, None, False, 0.0))
    msg.objects[0].in_view = True
    assert [t.in_view for t in seen_from(msg, names)] == [True, False]


# --- where they are shown, and started ---------------------------------------------------

def shipped_cameras():
    data = yaml.safe_load((REPO / 'src' / 'arm_description' / 'config' / 'cameras' /
                           'cameras.yaml').read_text())
    return {c['id']: c for c in data['cameras']}


def test_the_cameras_side_has_both_pictures_as_drawings():
    cams = shipped_cameras()
    for camera_id in ('radar', 'sound_finder'):
        assert cams[camera_id]['source'] == 'render'
        assert cams[camera_id].get('group', 'cameras') == 'cameras'


def test_the_simulation_side_has_the_same_two_pictures():
    """sim_radar and sim_sound_finder, drawings beside the views of the screen arm."""
    cams = shipped_cameras()
    for camera_id in ('radar', 'sound_finder'):
        sim = cams['sim_' + camera_id]
        assert sim['source'] == 'render' and sim['group'] == 'simulation'
        assert sim['label'] == cams[camera_id]['label']


def test_the_shipped_list_has_every_view_the_node_draws_and_no_other():
    from arm_station.radar.node import VIEWS
    drawn = {cid for cid, c in shipped_cameras().items()
             if c['source'] == 'render' and ('radar' in cid or 'sound_finder' in cid)}
    assert drawn == set(VIEWS), drawn
    for camera_id in ('radar', 'sound_finder'):
        assert VIEWS['sim_' + camera_id] == VIEWS[camera_id]


def test_a_simulation_side_may_hold_a_drawing_but_never_hardware():
    from arm_station.cameras import registry as reg
    cams = reg.from_dict({'cameras': [
        {'id': 'sim_radar', 'label': 'Radar', 'source': 'render', 'group': 'simulation'}]})
    assert cams[0].group == reg.GROUP_SIMULATION and cams[0].source == reg.SOURCE_RENDER
    with pytest.raises(reg.RegistryError, match='must be source sim or render'):
        reg.from_dict({'cameras': [{'id': 'a', 'label': 'A', 'source': 'net',
                                    'group': 'simulation', 'url': 'http://x'}]})


def test_a_drawing_coming_and_going_is_no_camera_in_the_mission_log(qapp, tmp_path):
    """The radar is live only while /objects arrives: no CAMERA OFF warning each time."""
    from arm_station.cameras import registry as reg
    from arm_station.missions.store import MissionStore
    from arm_station.ui.shell import ShellController

    class Liveness:
        live = set()

        def is_live(self, camera_id):
            return camera_id in self.live

        def is_stalled(self, camera_id):
            return False
    cameras = (reg.Camera(id='wrist', label='Wrist', source=reg.SOURCE_USB,
                          port_path='/dev/v4l/by-path/x'),
               reg.Camera(id='radar', label='Radar', source=reg.SOURCE_RENDER))
    shell = ShellController(mission_store=MissionStore(tmp_path / 'm', seed_dir=tmp_path / 'n'),
                            cameras=cameras)
    liveness = Liveness()
    for live in ({'wrist', 'radar'}, set(), {'radar'}):
        liveness.live = live
        shell.cameras_view.apply_liveness(liveness)
    strip = shell.ops_view.log_panel
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    assert any('WRIST' in row for row in rows), rows      # the real one still is
    assert not any('RADAR' in row for row in rows), rows


def test_a_radar_tile_has_reset_and_it_asks_for_the_objects_reset(qapp):
    """The operator, 2026-11-10: a reset on the radar's own view."""
    from arm_station.cameras import registry as reg
    from arm_station.radar.node import RADAR, VIEWS
    from arm_station.ui.camera_view import CamerasPanel, RADAR_IDS
    assert set(RADAR_IDS) == {cid for cid, kind in VIEWS.items() if kind == RADAR}
    cameras = (reg.Camera(id='wrist', label='Wrist', source=reg.SOURCE_USB,
                          port_path='/dev/v4l/by-path/x'),
               reg.Camera(id='radar', label='Radar', source=reg.SOURCE_RENDER),
               reg.Camera(id='sound_finder', label='Sound finder', source=reg.SOURCE_RENDER))
    panel = CamerasPanel(cameras)
    asked = []
    panel.radar_reset_requested.connect(lambda: asked.append(1))
    assert panel._tiles['wrist'].reset_button is None
    assert panel._tiles['sound_finder'].reset_button is None
    panel._tiles['radar'].reset_button.click()
    assert asked == [1]
    app = (REPO / 'src' / 'arm_station' / 'arm_station' / 'station_app.py').read_text()
    assert 'cameras_panel.radar_reset_requested.connect(bridge.request_objects_reset)' in app


def test_radar_reset_is_drawn_as_a_button(qapp):
    """The operator, 2026-11-11: RESET "needs to be more of a button than just
    words". A frame in the theme's accent round it, on a face of its own."""
    from PyQt5.QtWidgets import QApplication
    from arm_station.cameras import registry as reg
    from arm_station.ui.camera_view import CameraTile, RADAR_RESET_TEXT
    from arm_station.ui.theme import PALETTE, load_stylesheet
    tile = CameraTile(reg.Camera(id='radar', label='Radar', source=reg.SOURCE_RENDER))
    tile.setStyleSheet(load_stylesheet())
    tile.resize(480, 320)
    tile.show()
    for _ in range(3):
        QApplication.processEvents()
    button = tile.reset_button
    try:
        assert button.text() == RADAR_RESET_TEXT == 'RESET'
        assert not button.isFlat()
        image = button.grab().toImage()
        middle = image.height() // 2
        # Its left edge is the frame, and just inside is the button's face.
        assert image.pixelColor(0, middle).name() == PALETTE['accent_dim']
        assert image.pixelColor(3, middle).name() == PALETTE['panel_light']
        assert button.width() > button.fontMetrics().horizontalAdvance('RESET') + 12
    finally:
        tile.close()


def test_the_station_starts_it_where_installed_and_its_teardown_takes_it():
    run = (REPO / 'scripts' / 'run_station.sh').read_text()
    assert '/lib/arm_station/object_radar" ]; then' in run
    assert 'ros2 run arm_station object_radar' in run
    procs = (REPO / 'scripts' / 'lib_sim_procs.sh').read_text()
    assert '|sound|object_radar|' in procs
    setup = (REPO / 'src' / 'arm_station' / 'setup.py').read_text()
    assert "'object_radar = arm_station.radar.node:main'," in setup


def test_its_seed_scene_reads_on_the_radar(tmp_path):
    """Sound Hunt's three machines, all inside the radar's reach."""
    scene = yaml.safe_load((REPO / 'src' / 'arm_gazebo' / 'config' / 'sim_scenes' /
                            'sound_hunt.yaml').read_text())['scene']
    for thing in scene['platforms']:
        u, v = draw.radar_pixel(thing['xy'], 0.0)
        assert 0 <= u < draw.WIDTH and 0 <= v < draw.HEIGHT, thing['name']
        assert math.hypot(*thing['xy']) < draw.RANGE_M
    assert json.loads((Path(arm_station.__file__).parent / 'missions_seed' / 'sound_hunt' /
                       'mission.json').read_text())['sim_scene'] == 'sound_hunt'
