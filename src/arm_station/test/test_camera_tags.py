"""Printed tags on the camera tiles (D-052): judged, drawn, tapped, carded.

The judge is pure and takes the time as an argument; the tiles and panel step
a clock rather than sleeping, as test_camera_view.py does. Pictures are plain
colour, with the detector's view handed straight in: what the detector finds
is arm_vision's business and its own tests'.
"""

from pathlib import Path

import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtTest import QTest

from arm_station.cameras import registry as reg
from arm_station.cameras import tags as tv
from arm_station.ui.camera_view import (TAG_READY_COLOUR, TAG_SEEN_COLOUR,
                                        CamerasPanel, CameraTile)

TAGS_YAML = Path(__file__).resolve().parents[2] / 'arm_vision' / 'config' / 'tags.yaml'
WIDTH, HEIGHT = 320, 240


class Clock:
    def __init__(self):
        self.now = 500.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def square(tag_id, x, y, side, distance=None):
    corners = ((x, y), (x + side, y), (x + side, y + side), (x, y + side))
    return tv.SeenTag(id=tag_id, corners=corners, side_px=float(side),
                      distance_m=distance)


def view(*tags):
    return tv.TagView(width=WIDTH, height=HEIGHT, tags=tuple(tags))


def picture():
    image = QImage(WIDTH, HEIGHT, QImage.Format_RGB888)
    image.fill(0x202020)
    return image


def settle(qapp, widget):
    # Twice: a layout measured after one pass reads the old one
    # (station-gui-testing.md s4).
    widget.show()
    for _ in range(3):
        qapp.processEvents()


def coloured(pixmap, colour, where=None):
    """Count the pixels of `colour` in a pixmap, or in one (x0, y0, x1, y1) part of it."""
    image = pixmap.toImage()
    x0, y0, x1, y1 = where or (0, 0, image.width(), image.height())
    want = QColor(colour)
    n = 0
    for y in range(y0, y1, 2):
        for x in range(x0, x1, 2):
            c = QColor(image.pixel(x, y))
            if (abs(c.red() - want.red()) < 30 and abs(c.green() - want.green()) < 30
                    and abs(c.blue() - want.blue()) < 30):
                n += 1
    return n


# --- the judge --------------------------------------------------------------

def feed(judge, frames, start=0.0):
    """Views ten a second, the detector's rate; returns each judgement."""
    return [judge.update(v, start + 0.1 * n) for n, v in enumerate(frames)]


def test_a_tag_seen_three_times_in_one_spot_is_ready_and_not_before():
    answers = feed(tv.ScanJudge(), [view(square(501, 100, 80, 80))] * 4)
    assert [a.ready for a in answers[:2]] == [frozenset()] * 2
    assert answers[2].ready == answers[3].ready == {501}


def test_a_small_tag_is_ready_too():
    # Its number decoded; size only matters for the distance (the operator,
    # 2026-10-29). 30 px is about what the cube's tag is from 3 ft, or less.
    assert feed(tv.ScanJudge(), [view(square(501, 100, 80, 30))] * 3)[-1].ready == {501}


def test_a_moving_tag_is_not_ready():
    # 30 px a tenth of a second: a camera swept past it.
    frames = [view(square(501, 10 + 30 * (n % 7), 80, 80)) for n in range(20)]
    assert all(a.ready == frozenset() for a in feed(tv.ScanJudge(), frames))


def test_a_hands_tremor_is_still():
    frames = [view(square(501, 100 + (n % 2) * 6, 80, 80)) for n in range(6)]
    assert feed(tv.ScanJudge(), frames)[-1].ready == {501}


def test_a_slow_drift_stays_green():
    # 3 px a tenth of a second for three seconds: 90 px in all, more than the
    # tag's own size, which a rule anchored where it began would have refused.
    frames = [view(square(501, 100 + 3 * n, 80, 80)) for n in range(31)]
    answers = feed(tv.ScanJudge(), frames)
    assert all(a.ready == {501} for a in answers[5:])


def test_missed_pictures_keep_the_tag_held_and_green():
    judge = tv.ScanJudge()
    tag = square(501, 100, 80, 80)
    assert feed(judge, [view(tag)] * 6)[-1].ready == {501}
    gap = feed(judge, [view()] * 9, start=0.6)        # 0.6 to 1.4 s: none seen
    assert all(a.ready == {501} and a.held == {501} for a in gap)
    assert all([t.id for t in a.view.tags] == [501] for a in gap)
    back = judge.update(view(tag), 1.5)
    assert back.ready == {501} and back.held == frozenset()


def test_a_tag_gone_longer_than_the_hold_is_forgotten():
    judge = tv.ScanJudge()
    tag = square(501, 100, 80, 80)
    feed(judge, [view(tag)] * 6)
    gone = judge.update(view(), 0.5 + tv.HOLD_S + 0.1)
    assert gone.view.tags == () and gone.ready == frozenset()
    assert judge.update(view(tag), 2.0).ready == frozenset()   # from scratch


def test_each_tag_is_judged_on_its_own():
    still = square(501, 10, 10, 90)
    frames = [view(still, square(503, 150 + 40 * (n % 2), 100, 40)) for n in range(6)]
    assert feed(tv.ScanJudge(), frames)[-1].ready == {501}


# --- from the message, and the names ------------------------------------------

def test_a_detector_message_becomes_a_view_with_distances():
    from arm_interfaces.msg import TagDetection, TagDetections
    msg = TagDetections()
    msg.width, msg.height = 1600, 1200
    placed, bare = TagDetection(), TagDetection()
    placed.id, placed.side_px, placed.has_pose = 501, 88.0, True
    placed.corners_x, placed.corners_y = [1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]
    placed.pose.position.x, placed.pose.position.y, placed.pose.position.z = 0.12, 0.0, 0.16
    bare.id = 7
    msg.tags = [placed, bare]
    out = tv.view_from_msg(msg)
    assert (out.width, out.height) == (1600, 1200)
    first, second = out.tags
    assert first.id == 501 and first.side_px == 88.0
    assert first.corners == ((1.0, 5.0), (2.0, 6.0), (3.0, 7.0), (4.0, 8.0))
    assert first.distance_m == pytest.approx(0.20)
    assert second.distance_m is None


def test_the_topic_is_beside_the_cameras_own():
    assert tv.tags_topic(reg.Camera(id='wrist', label='Wrist')) == '/cameras/wrist/tags'


def test_names_come_from_arm_visions_catalog():
    names = tv.load_names(TAGS_YAML)
    assert names[501] == 'test cube'
    assert tv.label(501, names) == 'Test cube'
    assert tv.label(9, names) == 'Tag 9'


def test_a_missing_catalog_costs_only_the_names(tmp_path):
    assert tv.load_names(tmp_path / 'nowhere.yaml') == {}
    (tmp_path / 'bad.yaml').write_text('tags: [unclosed')
    assert tv.load_names(tmp_path / 'bad.yaml') == {}


# --- one tile ---------------------------------------------------------------

@pytest.fixture
def tile(qapp):
    tile = CameraTile(reg.Camera(id='wrist', label='Wrist'))
    # The wrist opens flipped (FLIPPED_AT_START); these tests place boxes
    # by the picture's own pixels, so they start it the usual way up.
    tile.set_flipped(False)
    tile._clock = Clock()
    # Wider than the picture, so it is centred with room each side and a
    # tap test that forgot that offset would miss.
    tile.resize(WIDTH * 3, HEIGHT * 2 + 40)
    settle(qapp, tile)
    tile.set_frame(picture())
    return tile


def test_a_ready_tag_is_outlined_green_and_a_seen_one_yellow(tile):
    tile.set_tags(view(square(501, 20, 20, 80), square(503, 200, 120, 60)), {501})
    assert tile.shown_tags() == {501: True, 503: False}
    drawn = tile.picture.pixmap()
    w, h = drawn.width(), drawn.height()
    # 501 is in the top-left quarter, 503 in the bottom-right.
    assert coloured(drawn, TAG_READY_COLOUR, (0, 0, w // 2, h // 2)) > 20
    assert coloured(drawn, TAG_SEEN_COLOUR, (w // 2, h // 2, w, h)) > 20
    assert coloured(drawn, TAG_READY_COLOUR, (w // 2, h // 2, w, h)) == 0


def test_the_outlines_turn_with_a_flipped_picture(tile):
    tile.set_flipped(True)
    tile.set_tags(view(square(501, 20, 20, 80)), {501})
    drawn = tile.picture.pixmap()
    w, h = drawn.width(), drawn.height()
    assert coloured(drawn, TAG_READY_COLOUR, (0, 0, w // 2, h // 2)) == 0
    assert coloured(drawn, TAG_READY_COLOUR, (w // 2, h // 2, w, h)) > 20


def test_outlines_go_when_the_detector_falls_silent(tile):
    tile.set_tags(view(square(501, 20, 20, 80)), {501})
    tile._clock.advance(tv.TAGS_STALE_S + 0.1)
    tile.set_frame(picture())
    assert tile.shown_tags() == {}
    assert coloured(tile.picture.pixmap(), TAG_READY_COLOUR) == 0


def test_standby_forgets_the_tags(tile):
    tile.set_tags(view(square(501, 20, 20, 80)), {501})
    tile.set_standby()
    tile.set_frame(picture())
    assert tile.shown_tags() == {}


def test_the_label_says_the_name_the_distance_and_tap_once_green(tile):
    tile.set_tags(view(square(501, 20, 20, 80, distance=0.234)), set(), names={501: 'test cube'})
    (seen,) = tile._tags.tags
    assert tile.tag_text(seen) == 'Test cube  23 cm'
    tile.set_tags(view(square(501, 20, 20, 80, distance=0.234)), {501})
    assert tile.tag_text(seen) == 'Test cube  23 cm  -  TAP TO SCAN'
    tile.set_tags(view(square(7, 20, 20, 80)), set())
    assert tile.tag_text(tile._tags.tags[0]) == 'Tag 7'          # no calibration


def where_on_tile(tile, x, y):
    """A picture pixel's place in the tile, unflipped."""
    drawn = tile.picture.pixmap()
    scale = drawn.width() / WIDTH
    ox = (tile.picture.width() - drawn.width()) / 2
    oy = (tile.picture.height() - drawn.height()) / 2
    return QPoint(int(tile.picture.x() + ox + x * scale),
                  int(tile.picture.y() + oy + y * scale))


def test_only_a_green_box_answers_a_tap(tile):
    tile.set_tags(view(square(501, 20, 20, 80), square(503, 200, 120, 60)), {501})
    assert tile.tag_at(where_on_tile(tile, 60, 60)) == 501
    assert tile.tag_at(where_on_tile(tile, 230, 150)) is None
    assert tile.tag_at(where_on_tile(tile, 160, 200)) is None


def test_tapping_a_green_box_says_which_tag_and_elsewhere_is_a_plain_click(tile):
    tile.set_tags(view(square(501, 20, 20, 80)), {501})
    tags, clicks = [], []
    tile.tag_clicked.connect(lambda cid, tid: tags.append((cid, tid)))
    tile.clicked.connect(clicks.append)
    QTest.mouseClick(tile, Qt.LeftButton, pos=where_on_tile(tile, 60, 60))
    QTest.mouseClick(tile, Qt.LeftButton, pos=where_on_tile(tile, 250, 200))
    assert tags == [('wrist', 501)]
    assert clicks == ['wrist']


# --- the panel and its card ---------------------------------------------------

@pytest.fixture
def panel(qapp):
    cams = [reg.Camera(id=f'cam_{n}', label=f'Cam {n}') for n in range(4)]
    cams.append(reg.Camera(id='wrist', label='Wrist'))
    # Four slots, asked for, so the wrist is a thumbnail: at the default six
    # it would be in the grid with the rest.
    panel = CamerasPanel(cams, grid_slots=4, tag_names={501: 'test cube'})
    panel._clock = Clock()
    return panel


def hold(panel, camera_id, *tags, seconds=0.6):
    """Send the same view for `seconds`, ten a second, the detector's rate."""
    for _ in range(int(seconds * 10) + 1):
        panel.set_tags(camera_id, view(*tags))
        panel._clock.advance(0.1)


def test_a_held_tag_can_be_scanned_and_the_scan_says_what_and_where(panel):
    hold(panel, 'cam_0', square(501, 20, 20, 80, distance=0.412))
    seen = []
    panel.scan_made.connect(seen.append)
    assert panel.scan('cam_0', 501)
    want = tv.Scan(camera_id='cam_0', camera_label='Cam 0', tag_id=501,
                   name='Test cube', distance_m=0.412)
    assert seen == [want]
    assert panel.scanned == want


def test_without_a_calibration_the_scan_has_no_distance(panel):
    hold(panel, 'cam_0', square(501, 20, 20, 80))
    assert panel.scan('cam_0', 501)
    assert panel.scanned.distance_m is None


def test_a_tag_not_yet_ready_cannot_be_scanned(panel):
    seen = []
    panel.scan_made.connect(seen.append)
    panel.set_tags('cam_0', view(square(501, 20, 20, 80)))
    assert not panel.scan('cam_0', 501)
    assert not panel.scan('cam_0', 77)
    assert seen == [] and panel.scanned is None


def test_a_tap_on_a_thumbnails_tag_brings_it_up_rather_than_scanning(panel):
    assert 'wrist' in panel.strip_ids()
    hold(panel, 'wrist', square(501, 20, 20, 80))
    panel._on_tag_clicked('wrist', 501)
    assert panel.grid_ids()[0] == 'wrist'
    assert panel.scanned is None
    panel._on_tag_clicked('wrist', 501)
    assert (panel.scanned.camera_id, panel.scanned.tag_id) == ('wrist', 501)


def test_a_camera_going_to_standby_starts_its_tags_over(panel):
    hold(panel, 'cam_0', square(501, 20, 20, 80))

    class AllDead:
        def is_live(self, _):
            return False

        def is_stalled(self, _):
            return False

    panel.apply_liveness(AllDead())
    assert not panel.scan('cam_0', 501)
    panel.set_tags('cam_0', view(square(501, 20, 20, 80)))
    assert not panel.scan('cam_0', 501)


def test_a_tag_missed_for_a_moment_can_still_be_scanned(panel):
    panel.set_frame('cam_0', picture())      # outlines are drawn on a picture
    hold(panel, 'cam_0', square(501, 20, 20, 80))
    for _ in range(5):                       # half a second of misses
        panel.set_tags('cam_0', view())
        panel._clock.advance(0.1)
    assert panel.tiles['cam_0'].shown_tags() == {501: True}
    assert panel.scan('cam_0', 501)
    for _ in range(6):                       # past the hold
        panel.set_tags('cam_0', view())
        panel._clock.advance(0.1)
    assert panel.tiles['cam_0'].shown_tags() == {}
    assert not panel.scan('cam_0', 501)


def test_a_held_tag_is_drawn_dashed(tile):
    tile.set_tags(view(square(501, 20, 20, 80)), {501})
    solid = coloured(tile.picture.pixmap(), TAG_READY_COLOUR)
    tile.set_tags(view(square(501, 20, 20, 80)), {501}, held={501})
    dashed = coloured(tile.picture.pixmap(), TAG_READY_COLOUR)
    assert 0 < dashed < 0.85 * solid, (dashed, solid)
