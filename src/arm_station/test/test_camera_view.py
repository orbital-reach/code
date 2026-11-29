"""The cameras window: what each tile shows, and where tiles live.

All offscreen. Drag-and-drop is the one interaction a headless test cannot
drive, so the rearranging lives behind `swap()` and `promote()` and the drop
handler is one caller - which is exactly why the fiddliest part of this window
is also the best tested part.

STANDBY is judged from `camera_info` age (contracts section 5), never from
images, so these tests step a clock rather than sleeping.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage

from arm_station.cameras import registry as reg
from arm_station.ui.camera_view import (DEFAULT_GRID_SLOTS, STANDBY_TEXT,
                                        STARTING_SIMULATION_TEXT, WAITING_TEXT,
                                        WAITING_LIDAR_TEXT,
                                        CamerasPanel, CameraTile)
from arm_station.ui.theme import load_stylesheet


def camera(camera_id, label=None):
    return reg.Camera(id=camera_id, label=label or camera_id.title())


def picture(width=32, height=24):
    image = QImage(width, height, QImage.Format_RGB888)
    image.fill(0x3366aa)
    return image


class Clock:
    def __init__(self):
        self.now = 500.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def five(qapp):
    """
    Five cameras: four fill the grid, one lands in the strip.

    Four slots, asked for: at the default six all five would be in the grid
    and the strip these tests are about would be empty.
    """
    cams = [camera(f'cam_{n}') for n in range(5)]
    return CamerasPanel(cams, grid_slots=4), cams


# --- one tile --------------------------------------------------------------

def test_a_fresh_tile_is_on_standby(qapp):
    tile = CameraTile(camera('overhead'))
    assert tile.state == STANDBY_TEXT
    assert not tile.has_picture


def test_a_frame_clears_the_overlay(qapp):
    tile = CameraTile(camera('overhead'))
    tile.set_frame(picture())
    assert tile.has_picture
    assert tile.state == ''


def test_standby_drops_the_last_frame(qapp):
    """A frozen picture of where the arm WAS reads as the arm having stopped."""
    tile = CameraTile(camera('overhead'))
    tile.set_frame(picture())
    tile.set_standby()
    assert not tile.has_picture
    assert tile.state == STANDBY_TEXT


def test_waiting_keeps_the_last_frame(qapp):
    """A rendering stall comes back on its own; the view is still valid."""
    tile = CameraTile(camera('overhead'))
    tile.set_frame(picture())
    tile.set_waiting()
    assert tile.has_picture
    assert tile.state == WAITING_TEXT


def test_a_null_frame_is_treated_as_no_picture(qapp):
    tile = CameraTile(camera('overhead'))
    tile.set_frame(QImage())
    assert not tile.has_picture
    assert tile.state == STANDBY_TEXT


def test_the_caption_says_the_state(qapp):
    """A fresh tile is already on standby - nothing has been heard yet."""
    tile = CameraTile(camera('overhead', 'Overhead'))
    assert STANDBY_TEXT in tile.caption.text()

    tile.set_frame(picture())
    assert tile.caption.text() == 'Overhead', 'a working feed should just be named'

    tile.set_standby()
    assert STANDBY_TEXT in tile.caption.text()


# --- where tiles live ------------------------------------------------------

def test_the_first_four_cameras_fill_the_grid(five):
    panel, _ = five
    assert panel.grid_ids() == ['cam_0', 'cam_1', 'cam_2', 'cam_3']
    assert panel.strip_ids() == ['cam_4']


def test_fewer_cameras_than_slots_leaves_an_empty_strip(qapp):
    panel = CamerasPanel([camera('a'), camera('b')])
    assert panel.grid_ids() == ['a', 'b']
    assert panel.strip_ids() == []


def test_no_cameras_at_all_says_so(qapp):
    panel = CamerasPanel([])
    assert panel.grid_ids() == []
    assert panel.status_label.text()


def test_every_camera_gets_a_tile(five):
    panel, cams = five
    assert set(panel.tiles) == {c.id for c in cams}


# --- rearranging -----------------------------------------------------------

def test_swapping_exchanges_two_places(five):
    panel, _ = five
    assert panel.swap('cam_4', 'cam_0') is True
    assert panel.grid_ids()[0] == 'cam_4'
    assert panel.strip_ids() == ['cam_0']


def test_a_swap_is_announced(five):
    panel, _ = five
    seen = []
    panel.layout_changed.connect(lambda: seen.append(True))
    panel.swap('cam_4', 'cam_0')
    assert seen


def test_swapping_a_camera_with_itself_does_nothing(five):
    panel, _ = five
    before = panel.order
    assert panel.swap('cam_0', 'cam_0') is False
    assert panel.order == before


def test_swapping_an_unknown_camera_does_nothing(five):
    panel, _ = five
    before = panel.order
    assert panel.swap('cam_0', 'nope') is False
    assert panel.order == before


def test_promoting_brings_a_thumbnail_into_the_grid(five):
    panel, _ = five
    assert panel.promote('cam_4') is True
    assert 'cam_4' in panel.grid_ids()
    assert len(panel.grid_ids()) == 4


def test_promoting_what_is_already_first_does_nothing(five):
    panel, _ = five
    assert panel.promote('cam_0') is False


def test_tapping_a_thumbnail_promotes_it(five):
    """The touchscreen form of dragging it up."""
    panel, _ = five
    panel.tile('cam_4').clicked.emit('cam_4')
    assert 'cam_4' in panel.grid_ids()


def test_tapping_a_grid_tile_does_not_reshuffle(five):
    """A child touching the picture they are watching must not move it."""
    panel, _ = five
    before = panel.order
    panel.tile('cam_1').clicked.emit('cam_1')
    assert panel.order == before


def test_a_tile_keeps_its_picture_across_a_swap(five):
    panel, _ = five
    panel.set_frame('cam_4', picture())
    panel.swap('cam_4', 'cam_0')
    assert panel.tile('cam_4').has_picture


# --- liveness drives the overlays -----------------------------------------

def test_a_camera_nobody_has_heard_from_shows_standby(five):
    panel, cams = five
    live = reg.Liveness(cams, clock=Clock())
    panel.apply_liveness(live)
    assert all(t.state == STANDBY_TEXT for t in panel.tiles.values())


def test_a_live_camera_with_pictures_shows_neither_overlay(five):
    panel, cams = five
    clock = Clock()
    live = reg.Liveness(cams, clock=clock)
    live.saw_info('cam_0')
    live.saw_image('cam_0')
    panel.set_frame('cam_0', picture())
    panel.apply_liveness(live)
    assert panel.tile('cam_0').state == ''


def test_a_feed_that_dies_falls_back_to_standby(five):
    panel, cams = five
    clock = Clock()
    live = reg.Liveness(cams, clock=clock)
    live.saw_info('cam_0')
    live.saw_image('cam_0')
    panel.set_frame('cam_0', picture())

    clock.advance(reg.STALE_AFTER_S + 0.1)
    panel.apply_liveness(live)
    assert panel.tile('cam_0').state == STANDBY_TEXT
    assert not panel.tile('cam_0').has_picture


def test_stalled_pictures_say_waiting_rather_than_standby(five):
    """Info still arriving means it is coming back. STANDBY would be a lie."""
    panel, cams = five
    clock = Clock()
    live = reg.Liveness(cams, clock=clock)
    live.saw_info('cam_0')
    live.saw_image('cam_0')
    panel.set_frame('cam_0', picture())

    clock.advance(reg.STALE_AFTER_S + 0.1)
    live.saw_info('cam_0')
    panel.apply_liveness(live)
    assert panel.tile('cam_0').state == WAITING_TEXT
    assert panel.tile('cam_0').has_picture


def test_cameras_are_judged_one_at_a_time(five):
    panel, cams = five
    clock = Clock()
    live = reg.Liveness(cams, clock=clock)
    live.saw_info('cam_0')
    live.saw_image('cam_0')
    panel.set_frame('cam_0', picture())
    panel.apply_liveness(live)
    assert panel.tile('cam_0').state == ''
    assert panel.tile('cam_1').state == STANDBY_TEXT


# --- one camera filling the window ----------------------------------------

def test_enlarging_puts_one_camera_in_the_main_area(five):
    panel, _ = five
    assert panel.set_enlarged('cam_1') is True
    assert panel.grid_ids() == ['cam_1']
    assert panel.enlarged == 'cam_1'


def test_enlarging_sends_everything_else_to_the_strip(five):
    """Nothing disappears - the other three just get small."""
    panel, _ = five
    panel.set_enlarged('cam_1')
    assert set(panel.strip_ids()) == {'cam_0', 'cam_2', 'cam_3', 'cam_4'}


def test_restoring_puts_everything_back_where_it_was(five):
    """Enlarging is a view state, not a rearrangement."""
    panel, _ = five
    before = panel.order
    panel.set_enlarged('cam_4')
    panel.set_enlarged(None)
    assert panel.order == before
    assert panel.grid_ids() == ['cam_0', 'cam_1', 'cam_2', 'cam_3']
    assert panel.enlarged is None


def test_the_enlarge_button_toggles(five):
    panel, _ = five
    panel.tile('cam_1').enlarge_button.click()
    assert panel.enlarged == 'cam_1'
    panel.tile('cam_1').enlarge_button.click()
    assert panel.enlarged is None


# --- flipping a picture -----------------------------------------------------

def red_over_blue(height=8):
    """Top half red, bottom half blue: a picture that shows when it is upside down."""
    image = QImage(8, height, QImage.Format_RGB888)
    for y in range(height):
        for x in range(8):
            image.setPixel(x, y, 0xff0000 if y < height // 2 else 0x0000ff)
    return image


def top_is_red(tile):
    shown = tile.picture.pixmap().toImage()
    return shown.pixelColor(shown.width() // 2, 1).red() > 128


def test_a_fresh_tile_is_not_flipped(qapp):
    assert CameraTile(camera('overhead')).flipped is False


def test_the_wrist_camera_opens_flipped_and_flips_back(qapp):
    tile = CameraTile(camera('wrist'))
    assert tile.flipped is True
    assert tile.flip_button.toolTip() == 'Show this picture the usual way up'
    tile.flip_button.click()
    assert tile.flipped is False


def test_the_sim_wrist_camera_opens_flipped_as_the_real_one_does(qapp):
    """It rides on the real camera's frame since 2026-11-28, upside down as it is."""
    tile = CameraTile(camera('sim_wrist'))
    assert tile.flipped is True
    tile.flip_button.click()
    assert tile.flipped is False


def test_the_flip_button_turns_the_picture_over(qapp):
    tile = CameraTile(camera('overhead'))
    tile.set_frame(red_over_blue())
    assert top_is_red(tile)
    tile.flip_button.click()
    assert tile.flipped is True
    assert not top_is_red(tile)
    tile.flip_button.click()
    assert tile.flipped is False
    assert top_is_red(tile)


def test_flipping_says_how_to_flip_back(qapp):
    tile = CameraTile(camera('overhead'))
    before = tile.flip_button.toolTip()
    tile.set_flipped(True)
    assert tile.flip_button.toolTip() != before


def test_flipping_leaves_the_caption_and_state_alone(qapp):
    tile = CameraTile(camera('overhead', 'Overhead'))
    tile.set_frame(red_over_blue())
    tile.set_flipped(True)
    assert tile.state == ''
    assert tile.caption.text() == 'Overhead'


def test_a_flipped_tile_stays_flipped_across_a_move(five):
    """Enlarging re-lays the tiles; the flip belongs to the tile, not the slot."""
    panel, _ = five
    panel.tile('cam_2').set_flipped(True)
    panel.set_enlarged('cam_2')
    panel.set_enlarged(None)
    assert panel.tile('cam_2').flipped is True


def test_flipping_one_camera_leaves_the_others_alone(five):
    panel, _ = five
    panel.tile('cam_1').flip_button.click()
    assert panel.tile('cam_1').flipped is True
    assert all(not panel.tile(c).flipped for c in ('cam_0', 'cam_2', 'cam_3', 'cam_4'))


def test_enlarging_a_thumbnail_works_too(five):
    """A camera in the strip can go straight to filling the window."""
    panel, _ = five
    panel.tile('cam_4').enlarge_button.click()
    assert panel.grid_ids() == ['cam_4']


def test_the_button_says_which_way_it_goes(five):
    panel, _ = five
    before = panel.tile('cam_1').enlarge_button.text()
    panel.set_enlarged('cam_1')
    assert panel.tile('cam_1').enlarge_button.text() != before


def test_enlarging_an_unknown_camera_does_nothing(five):
    panel, _ = five
    assert panel.set_enlarged('nope') is False
    assert panel.enlarged is None


def test_a_tile_keeps_its_picture_when_enlarged(five):
    panel, _ = five
    panel.set_frame('cam_1', picture())
    panel.set_enlarged('cam_1')
    assert panel.tile('cam_1').has_picture


def test_swapping_still_works_while_enlarged(five):
    panel, _ = five
    panel.set_enlarged('cam_1')
    panel.swap('cam_0', 'cam_4')
    panel.set_enlarged(None)
    assert panel.grid_ids()[0] == 'cam_4'


# --- dragging one camera onto another -------------------------------------

def test_dropping_one_tile_on_another_swaps_them(five):
    """The interaction the window is built around."""
    panel, _ = five
    panel.tile('cam_0').dropped_on.emit('cam_4', 'cam_0')
    assert panel.grid_ids()[0] == 'cam_4'
    assert panel.strip_ids() == ['cam_0']


def test_dropping_a_tile_on_itself_changes_nothing(five):
    panel, _ = five
    before = panel.order
    panel.tile('cam_0').dropped_on.emit('cam_0', 'cam_0')
    assert panel.order == before


def test_every_tile_accepts_drops(five):
    """Dragging works in both directions: grid to strip as well as back."""
    panel, _ = five
    for tile in panel.tiles.values():
        assert tile.acceptDrops()


def test_a_drag_carries_the_camera_id(qapp):
    """A private mime type, so a stray text drag cannot rearrange anything."""
    from arm_station.ui.camera_view import TILE_MIME
    from PyQt5.QtCore import QMimeData

    payload = QMimeData()
    payload.setData(TILE_MIME, b'overhead')
    assert payload.hasFormat(TILE_MIME)
    assert bytes(payload.data(TILE_MIME)).decode() == 'overhead'


def test_a_drop_of_something_else_is_ignored(five):
    """A file dragged from a browser must not reshuffle the cameras."""
    from PyQt5.QtCore import QMimeData, QPoint
    from PyQt5.QtGui import QDropEvent

    panel, _ = five
    before = panel.order
    junk = QMimeData()
    junk.setText('some text from somewhere else')
    event = QDropEvent(QPoint(5, 5), Qt.MoveAction, junk,
                       Qt.LeftButton, Qt.NoModifier)
    panel.tile('cam_0').dropEvent(event)
    assert panel.order == before


# --- a tap is still a tap --------------------------------------------------

def test_a_press_and_release_without_moving_is_a_click(five):
    """Drag support must not eat taps - most taps wobble slightly."""
    from PyQt5.QtCore import QPoint
    from PyQt5.QtGui import QMouseEvent

    panel, _ = five
    tile = panel.tile('cam_4')
    at = QPoint(10, 10)
    tile.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, at,
                                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    tile.mouseReleaseEvent(QMouseEvent(QMouseEvent.MouseButtonRelease, at,
                                       Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    assert 'cam_4' in panel.grid_ids(), 'the tap never promoted the thumbnail'


# --- how many cameras at once ---------------------------------------------

@pytest.fixture
def six(qapp):
    cams = [camera(f'cam_{n}') for n in range(6)]
    return CamerasPanel(cams), cams


def test_six_at_once_by_default(six):
    """The operator, 2026-11-19: every real camera big when the station opens."""
    panel, _ = six
    assert DEFAULT_GRID_SLOTS == 6
    assert panel.grid_slots == 6
    assert len(panel.grid_ids()) == 6
    assert panel.strip_ids() == []
    assert panel.count_box.currentData() == 6


@pytest.mark.parametrize('slots', [2, 4, 6])
def test_the_count_can_be_changed(six, slots):
    panel, _ = six
    panel.set_grid_slots(slots)
    assert panel.grid_slots == slots
    assert len(panel.grid_ids()) == slots


def test_showing_fewer_pushes_the_rest_to_the_strip(six):
    panel, _ = six
    panel.set_grid_slots(2)
    assert panel.grid_ids() == ['cam_0', 'cam_1']
    assert panel.strip_ids() == ['cam_2', 'cam_3', 'cam_4', 'cam_5']


def test_showing_more_pulls_them_back(six):
    panel, _ = six
    panel.set_grid_slots(2)
    panel.set_grid_slots(6)
    assert panel.strip_ids() == []


def test_changing_the_count_does_not_reorder_anything(six):
    """Nobody should have to re-arrange cameras to change how many show."""
    panel, _ = six
    before = panel.order
    panel.set_grid_slots(2)
    panel.set_grid_slots(6)
    panel.set_grid_slots(4)
    assert panel.order == before


def test_the_dropdown_changes_the_count(six):
    panel, _ = six
    index = panel.count_box.findData(2)
    panel.count_box.setCurrentIndex(index)
    panel.set_grid_slots(panel.count_box.itemData(index))
    assert panel.grid_slots == 2


def test_the_dropdown_follows_a_programmatic_change(six):
    panel, _ = six
    panel.set_grid_slots(2)
    assert panel.count_box.currentData() == 2


def test_every_offered_count_is_a_layout_that_exists(six):
    from arm_station.ui.camera_view import GRID_LAYOUTS
    panel, _ = six
    offered = {panel.count_box.itemData(i) for i in range(panel.count_box.count())}
    assert offered == set(GRID_LAYOUTS)


def test_an_unknown_count_is_refused(six):
    panel, _ = six
    assert panel.set_grid_slots(5) is False
    assert panel.grid_slots == DEFAULT_GRID_SLOTS


def test_setting_the_count_it_already_has_does_nothing(six):
    panel, _ = six
    assert panel.set_grid_slots(DEFAULT_GRID_SLOTS) is False


def test_tiles_keep_their_pictures_across_a_count_change(six):
    panel, _ = six
    panel.set_grid_slots(2)
    panel.set_frame('cam_5', picture())
    panel.set_grid_slots(6)
    assert panel.tile('cam_5').has_picture


def test_swapping_still_works_at_any_count(six):
    panel, _ = six
    panel.set_grid_slots(2)
    panel.swap('cam_5', 'cam_0')
    assert panel.grid_ids()[0] == 'cam_5'


def test_enlarging_survives_a_count_change(six):
    panel, _ = six
    panel.set_enlarged('cam_3')
    panel.set_grid_slots(4)
    assert panel.grid_ids() == ['cam_3'], 'the enlarged camera was lost'
    panel.set_enlarged(None)
    assert len(panel.grid_ids()) == 4


# --- every tile in the main area the same size ---------------------------

def settle(qapp):
    """Three passes: one measures the old layout (station-gui-testing.md s4)."""
    for _ in range(3):
        qapp.processEvents()


# The shapes the real cameras send (640x480, 1280x720 and 1600x1200 in the
# camera docs), and one camera off: its STANDBY text asks the layout for less
# room than a picture does.
SHAPES = {'cam_0': (640, 480), 'cam_1': (1280, 720), 'cam_2': (1600, 1200),
          'cam_3': None, 'cam_4': (640, 480), 'cam_5': (1280, 720)}


@pytest.fixture
def shown(six, qapp):
    """Six cameras shown in the station's theme, set on the panel only."""
    panel, _ = six
    panel.setStyleSheet(load_stylesheet())
    panel.resize(1600, 1000)
    panel.show()
    settle(qapp)
    yield panel
    panel.close()


def feed(panel, qapp):
    """A few frames from every camera that is on, as live feeds send them."""
    for _ in range(3):
        for camera_id, shape in SHAPES.items():
            if shape is not None:
                panel.set_frame(camera_id, picture(*shape))
        settle(qapp)


def nothing(panel, qapp):
    pass


def enlarge_and_restore(panel, qapp):
    panel.set_enlarged('cam_0')
    feed(panel, qapp)
    panel.set_enlarged(None)


def two_then_six(panel, qapp):
    panel.set_grid_slots(2)
    feed(panel, qapp)
    panel.set_grid_slots(6)


def grow_then_shrink(panel, qapp):
    panel.resize(1920, 1150)
    feed(panel, qapp)
    panel.resize(1300, 800)


def four_at_once(panel, qapp):
    panel.set_grid_slots(4)


@pytest.mark.parametrize('action', [nothing, enlarge_and_restore,
                                    two_then_six, grow_then_shrink,
                                    four_at_once])
def test_every_tile_in_the_main_area_is_the_same_size(shown, qapp, action):
    """Each tile used to keep asking for the size its last picture was drawn
    at, so one that had been big stayed big and squeezed the rest. Within a
    pixel: an odd pixel left over goes to one row or column."""
    feed(shown, qapp)
    action(shown, qapp)
    feed(shown, qapp)
    sizes = {c: (shown.tile(c).width(), shown.tile(c).height())
             for c in shown.grid_ids()}
    widths = [w for w, _ in sizes.values()]
    heights = [h for _, h in sizes.values()]
    assert max(widths) - min(widths) <= 1, sizes
    assert max(heights) - min(heights) <= 1, sizes


def test_tapping_a_thumbnail_up_leaves_the_main_area_its_size(shown, qapp):
    """The strip used to grow when a camera that had been big moved into it,
    and the grid shrank by as much."""
    shown.set_grid_slots(4)
    feed(shown, qapp)
    assert 'cam_4' in shown.strip_ids()
    before = shown.grid_frame.height()
    shown.promote('cam_4')
    feed(shown, qapp)
    assert shown.grid_frame.height() == before


# --- MJPEG: the station decodes, the capture board does not (D-016) --------

def _jpeg_bytes(width=32, height=24, fmt='JPEG'):
    """
    Encode a real picture in-process, with no file and no cv2.

    Building the bytes here rather than shipping a fixture keeps this test
    honest about what Qt can actually decode on the machine running it.
    """
    from PyQt5.QtCore import QBuffer, QByteArray

    source = picture(width, height)
    store = QByteArray()
    buffer = QBuffer(store)
    buffer.open(QBuffer.WriteOnly)
    assert source.save(buffer, fmt), f'this Qt cannot WRITE {fmt}'
    buffer.close()
    return bytes(store)


class _Compressed:
    """Enough of sensor_msgs/CompressedImage for the converter."""

    def __init__(self, data, fmt='jpeg'):
        self.data = data
        self.format = fmt


def test_this_qt_can_decode_jpeg():
    """
    Assert the image-format plugin exists, not just that our code is right.

    A Qt built without the jpeg plugin would show six cameras stuck on
    STANDBY with nothing in the logs pointing at Qt. That is an expensive
    way to discover a missing package, so it fails here instead.
    """
    from PyQt5.QtGui import QImageReader

    assert b'jpeg' in QImageReader.supportedImageFormats()


def test_a_jpeg_frame_decodes():
    from arm_station.ui.camera_view import frame_from_compressed

    image = frame_from_compressed(_Compressed(_jpeg_bytes(32, 24)))

    assert image is not None
    assert (image.width(), image.height()) == (32, 24)


def test_a_png_frame_decodes_too():
    """
    Sniff the payload rather than trusting msg.format.

    image_transport's compressed plugin can be configured to send PNG, and a
    format string that disagrees with the bytes is exactly the case where
    believing the label produces a blank tile.
    """
    from arm_station.ui.camera_view import frame_from_compressed

    image = frame_from_compressed(_Compressed(_jpeg_bytes(16, 16, 'PNG'),
                                              fmt='jpeg'))

    assert image is not None
    assert (image.width(), image.height()) == (16, 16)


def test_garbage_bytes_are_not_a_picture():
    """
    A truncated JPEG costs one frame, never the window.

    Dropped UDP fragments make this routine on a loaded link, so it has to
    return None rather than raise - same contract as frame_from_ros.
    """
    from arm_station.ui.camera_view import frame_from_compressed

    assert frame_from_compressed(_Compressed(b'\xff\xd8not a jpeg')) is None
    assert frame_from_compressed(_Compressed(b'')) is None


def test_a_half_sent_jpeg_is_not_a_picture():
    from arm_station.ui.camera_view import frame_from_compressed

    whole = _jpeg_bytes(64, 48)
    assert frame_from_compressed(_Compressed(whole)) is not None
    assert frame_from_compressed(_Compressed(whole[:len(whole) // 3])) is None


# --- CAMERAS / SIMULATION --------------------------------------------------

def sim_camera(camera_id):
    return reg.Camera(id=camera_id, label=camera_id.title(),
                      group=reg.GROUP_SIMULATION)


@pytest.fixture
def both(qapp):
    """Five exhibit cameras and six simulation views."""
    real = [camera(f'cam_{n}') for n in range(5)]
    sims = [sim_camera(f'sim_{n}') for n in range(6)]
    return CamerasPanel(real + sims), real, sims


def ids(cams):
    return [c.id for c in cams]


def test_it_opens_on_the_exhibits_cameras(both):
    panel, real, _ = both
    assert panel.group == reg.GROUP_CAMERAS
    assert panel.grid_ids() + panel.strip_ids() == ids(real)


def test_no_switch_until_the_station_says_the_views_can_be_shown(both):
    """Where no Gazebo can run - the camera Pi, a station without arm_gazebo -
    the switch would lead to six STANDBY tiles."""
    panel, _, _ = both
    assert not any(b.isVisibleTo(panel) for b in panel.group_buttons.values())
    assert panel.set_group(reg.GROUP_SIMULATION) is False
    assert panel.group == reg.GROUP_CAMERAS
    assert panel.group_buttons[reg.GROUP_CAMERAS].isChecked(), \
        'a refused switch must not leave the other button lit'


def test_a_running_simulator_offers_the_switch(both):
    panel, _, _ = both
    panel.set_simulation_available(True)
    for group in (reg.GROUP_CAMERAS, reg.GROUP_SIMULATION):
        assert panel.group_buttons[group].isVisibleTo(panel), group
    # No lidar running: its side is not offered (D-054).
    assert not panel.group_buttons[reg.GROUP_LIDAR].isVisibleTo(panel)


def test_the_switch_shows_only_the_simulation_views(both):
    panel, _, sims = both
    changed = []
    panel.group_changed.connect(changed.append)
    panel.set_simulation_available(True)
    assert panel.set_group(reg.GROUP_SIMULATION)
    assert changed == [reg.GROUP_SIMULATION]
    assert panel.grid_ids() + panel.strip_ids() == ids(sims)
    assert panel.group_buttons[reg.GROUP_SIMULATION].isChecked()


def test_clicking_the_switch_is_set_group(both):
    panel, _, _ = both
    panel.set_simulation_available(True)
    panel.group_buttons[reg.GROUP_SIMULATION].click()
    assert panel.group == reg.GROUP_SIMULATION
    panel.group_buttons[reg.GROUP_CAMERAS].click()
    assert panel.group == reg.GROUP_CAMERAS


def test_only_the_shown_sides_tiles_are_on_screen(both):
    panel, real, sims = both
    panel.show()
    panel.set_simulation_available(True)
    panel.set_group(reg.GROUP_SIMULATION)
    assert all(panel.tile(c.id).isVisible() for c in sims)
    assert not any(panel.tile(c.id).isVisible() for c in real)
    panel.hide()


def test_a_swap_never_crosses_the_switch(both):
    panel, real, sims = both
    panel.set_simulation_available(True)
    panel.set_group(reg.GROUP_SIMULATION)
    assert panel.swap(sims[0].id, real[0].id) is False
    assert panel.promote(real[4].id) is False


def test_each_side_keeps_its_own_arrangement(both):
    """Flip over and back and every tile is where it was left."""
    panel, real, sims = both
    panel.set_simulation_available(True)
    panel.swap(real[0].id, real[4].id)
    arranged = panel.order
    panel.set_group(reg.GROUP_SIMULATION)
    panel.swap(sims[0].id, sims[5].id)
    sim_arranged = panel.order
    panel.set_group(reg.GROUP_CAMERAS)
    assert panel.order == arranged
    panel.set_group(reg.GROUP_SIMULATION)
    assert panel.order == sim_arranged


def test_switching_sides_lets_go_of_an_enlarged_camera(both):
    panel, real, sims = both
    panel.set_simulation_available(True)
    panel.set_enlarged(real[0].id)
    panel.set_group(reg.GROUP_SIMULATION)
    assert panel.enlarged is None
    assert panel.set_enlarged(real[1].id) is False, 'not on this side'
    assert panel.set_enlarged(sims[1].id)


def test_losing_the_simulator_puts_the_cameras_back(both):
    panel, real, _ = both
    changed = []
    panel.group_changed.connect(changed.append)
    panel.set_simulation_available(True)
    panel.set_group(reg.GROUP_SIMULATION)
    panel.set_simulation_available(False)
    assert panel.group == reg.GROUP_CAMERAS
    assert changed[-1] == reg.GROUP_CAMERAS, \
        'the bridge must hear it, or it keeps Gazebo rendering the views'
    assert panel.grid_ids() + panel.strip_ids() == ids(real)
    assert not any(b.isVisibleTo(panel) for b in panel.group_buttons.values())


def test_no_simulation_views_no_switch(qapp):
    panel = CamerasPanel([camera('overhead')])
    panel.set_simulation_available(True)
    assert not any(b.isVisibleTo(panel) for b in panel.group_buttons.values())


# --- SIMULATION locked while the real arm is flown (2026-11-10) --------------

def test_a_locked_simulation_is_greyed_and_says_why(both):
    panel, _, _ = both
    panel.set_simulation_available(True)
    button = panel.group_buttons[reg.GROUP_SIMULATION]
    assert button.isEnabled() and 'SWITCH TO SIMULATION' not in button.toolTip()
    panel.set_simulation_locked(True)
    assert panel.simulation_locked
    assert button.isVisibleTo(panel), 'greyed, not hidden'
    assert not button.isEnabled()
    assert 'SWITCH TO SIMULATION' in button.toolTip()
    assert panel.group_buttons[reg.GROUP_CAMERAS].isEnabled()


def test_nothing_turns_a_locked_window_to_the_simulation(both):
    panel, real, _ = both
    panel.set_simulation_available(True)
    panel.set_simulation_locked(True)
    changed = []
    panel.group_changed.connect(changed.append)
    panel.group_buttons[reg.GROUP_SIMULATION].click()
    assert panel.set_group(reg.GROUP_SIMULATION) is False
    assert panel.group == reg.GROUP_CAMERAS and changed == []
    assert panel.group_buttons[reg.GROUP_CAMERAS].isChecked()
    assert panel.grid_ids() + panel.strip_ids() == ids(real)


def test_locking_while_the_simulation_shows_puts_the_cameras_back(both):
    panel, real, _ = both
    panel.set_simulation_available(True)
    panel.set_group(reg.GROUP_SIMULATION)
    changed = []
    panel.group_changed.connect(changed.append)
    panel.set_simulation_locked(True)
    assert panel.group == reg.GROUP_CAMERAS and changed == [reg.GROUP_CAMERAS]
    assert panel.grid_ids() + panel.strip_ids() == ids(real)


def test_unlocked_the_simulation_is_a_choice_again(both):
    panel, _, sims = both
    panel.set_simulation_available(True)
    panel.set_simulation_locked(True)
    panel.set_simulation_locked(False)
    button = panel.group_buttons[reg.GROUP_SIMULATION]
    assert button.isEnabled() and 'SWITCH TO SIMULATION' not in button.toolTip()
    assert panel.group == reg.GROUP_CAMERAS, 'unlocking turns nothing'
    button.click()
    assert panel.group == reg.GROUP_SIMULATION
    assert panel.grid_ids() + panel.strip_ids() == ids(sims)


def test_simulation_views_are_not_announced(both):
    """Their feeds follow the switch, so they come and go every flip."""
    panel, real, sims = both
    clock = Clock()
    liveness = reg.Liveness(real + sims, clock=clock)
    announced = []
    panel.camera_live_changed.connect(lambda cid, live: announced.append(cid))
    liveness.saw_info(sims[0].id)
    liveness.saw_info(real[0].id)
    panel.apply_liveness(liveness)
    assert announced == [real[0].id]


def test_a_simulation_view_still_shows_standby(both):
    panel, _, sims = both
    liveness = reg.Liveness(sims, clock=Clock())
    panel.set_frame(sims[0].id, picture())
    panel.apply_liveness(liveness)
    assert panel.tile(sims[0].id).state == STANDBY_TEXT


def test_the_simulation_side_says_it_is_starting(both):
    """The twin takes seconds to come up; six bare STANDBYs read as broken."""
    panel, real, sims = both
    clock = Clock()
    liveness = reg.Liveness(real + sims, clock=clock)
    panel.set_simulation_available(True)
    panel.set_group(reg.GROUP_SIMULATION)
    panel.apply_liveness(liveness)
    assert panel.status_label.isVisibleTo(panel)
    assert panel.status_label.text() == STARTING_SIMULATION_TEXT
    liveness.saw_info(sims[2].id)
    panel.apply_liveness(liveness)
    assert not panel.status_label.isVisibleTo(panel)


def test_the_cameras_side_never_says_it_is_starting(both):
    panel, real, _ = both
    panel.apply_liveness(reg.Liveness(real, clock=Clock()))
    assert not panel.status_label.isVisibleTo(panel)


# --- the LIDAR side (D-054) ---------------------------------------------------

def lidar_camera(camera_id):
    return reg.Camera(id=camera_id, label=camera_id.title(),
                      source=reg.SOURCE_RENDER, group=reg.GROUP_LIDAR)


@pytest.fixture
def three(qapp):
    """Five exhibit cameras, six simulation views and six lidar views."""
    real = [camera(f'cam_{n}') for n in range(5)]
    sims = [sim_camera(f'sim_{n}') for n in range(6)]
    lidar = [lidar_camera(f'lidar_{n}') for n in range(6)]
    return CamerasPanel(real + sims + lidar), real, sims, lidar


def _shown_sides(panel):
    return {g for g, b in panel.group_buttons.items() if b.isVisibleTo(panel)}


def test_the_lidar_side_is_offered_only_while_the_lidar_runs(three):
    panel, _, _, lidar = three
    assert not panel.set_group(reg.GROUP_LIDAR)
    assert _shown_sides(panel) == set()            # one side: no switch
    panel.set_lidar_available(True)
    assert _shown_sides(panel) == {reg.GROUP_CAMERAS, reg.GROUP_LIDAR}
    panel.set_simulation_available(True)
    assert _shown_sides(panel) == {reg.GROUP_CAMERAS, reg.GROUP_SIMULATION,
                                   reg.GROUP_LIDAR}
    assert panel.set_group(reg.GROUP_LIDAR)
    assert panel.grid_ids() + panel.strip_ids() == ids(lidar)


def test_losing_the_lidar_puts_the_cameras_back(three):
    panel, real, _, _ = three
    panel.set_lidar_available(True)
    panel.set_group(reg.GROUP_LIDAR)
    panel.set_lidar_available(False)
    assert panel.group == reg.GROUP_CAMERAS
    assert panel.grid_ids() + panel.strip_ids() == ids(real)


def test_clear_scan_is_on_the_lidar_side_only_and_only_asks(three):
    panel, _, _, _ = three
    asked = []
    panel.lidar_clear_requested.connect(lambda: asked.append(1))
    panel.set_lidar_available(True)
    panel.set_simulation_available(True)
    assert not panel.lidar_clear_button.isVisibleTo(panel)
    panel.set_group(reg.GROUP_LIDAR)
    assert panel.lidar_clear_button.isVisibleTo(panel)
    panel.lidar_clear_button.click()
    assert asked == [1]
    panel.set_group(reg.GROUP_SIMULATION)
    assert not panel.lidar_clear_button.isVisibleTo(panel)


def test_clear_scan_stays_hidden_beside_the_slice_alone(qapp):
    """The slice never draws the cloud, so CLEAR SCAN would change nothing there.

    D-078 left the LIDAR side the slice alone, and the user agreed to hide
    the button (2026-11-22). A tile drawing the cloud beside it brings it back.
    """
    real = [camera('cam_0')]
    alone = CamerasPanel(real + [lidar_camera('lidar')])
    alone.set_lidar_available(True)
    assert alone.set_group(reg.GROUP_LIDAR)
    assert not alone.lidar_clear_button.isVisibleTo(alone)
    both = CamerasPanel(real + [lidar_camera('lidar'), lidar_camera('lidar_overhead')])
    both.set_lidar_available(True)
    assert both.set_group(reg.GROUP_LIDAR)
    assert both.lidar_clear_button.isVisibleTo(both)


def test_the_shipped_lidar_side_has_no_clear_scan(qapp):
    cameras = reg.load()
    assert [c.id for c in cameras if c.group == reg.GROUP_LIDAR] == ['lidar']
    panel = CamerasPanel(cameras)
    panel.set_lidar_available(True)
    assert panel.set_group(reg.GROUP_LIDAR)
    assert not panel.lidar_clear_button.isVisibleTo(panel)


def test_the_lidar_side_says_it_is_waiting(three):
    panel, real, sims, lidar = three
    liveness = reg.Liveness(real + sims + lidar, clock=Clock())
    panel.set_lidar_available(True)
    panel.set_group(reg.GROUP_LIDAR)
    panel.apply_liveness(liveness)
    assert panel.status_label.text() == WAITING_LIDAR_TEXT
    assert panel.status_label.isVisibleTo(panel)
    liveness.saw_info(lidar[0].id)
    panel.apply_liveness(liveness)
    assert not panel.status_label.isVisibleTo(panel)


def test_a_lidar_view_coming_and_going_is_not_announced(three):
    """Subscribed only while shown, like the simulation views: no log noise."""
    panel, real, sims, lidar = three
    said = []
    panel.camera_live_changed.connect(lambda cid, live: said.append(cid))
    liveness = reg.Liveness(real + sims + lidar, clock=Clock())
    liveness.saw_info(lidar[0].id)
    panel.apply_liveness(liveness)
    assert lidar[0].id not in said
