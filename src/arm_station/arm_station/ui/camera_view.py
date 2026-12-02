"""The cameras window: a main grid, a thumbnail strip, and STANDBY.

Layout is one idea: **every camera has a tile, and tiles move between the grid
and the strip.** The grid is what an operator is watching; the strip is
everything else, drawn small and slowly. Dragging a thumbnail into the grid
swaps the two, which is the whole interaction.

**Dragging calls `swap()`, which is also a plain method.** Qt drag-and-drop is
the one interaction a headless test cannot drive, so the rearranging logic
lives behind a method and the drop handler is one caller - the same rule
`MissionPanel.next_step` and the control widgets already follow. Without that
the most fiddly part of this window would be the least tested.

**STANDBY comes from `camera_info` age, not from images** (contracts section
5). Same publisher, same rate, ~200 bytes, no JPEG decode - which matters
because this window may be watching four feeds at once on a Pi that is already
short of headroom. A feed whose pictures stall while its info keeps arriving is
a rendering problem, not a dead camera, so it says WAITING rather than STANDBY:
it is coming back on its own, and telling a child otherwise would be wrong.

**CAMERAS / SIMULATION / LIDAR is a switch between sets of tiles**, the
registry's `group`. The simulation views exist only inside Gazebo, so that
side is only there where one can run (`set_simulation_available`) - the
station starts its own when nothing else is (`cameras/twin.py`). LIDAR, what
the lidar has measured (D-054), is only there while the lidar's nodes run
(`set_lidar_available`), and carries its own CLEAR SCAN while one of its
tiles draws the lidar's cloud (none since D-078: the slice alone is live,
and clearing would change nothing on it). Each side
keeps its own arrangement - flipping over and back puts every
tile where it was. Dragging never crosses the switch: a swap is between two
cameras on the side being shown. **SIMULATION is greyed while the real arm
is flown** (`set_simulation_locked`, the operator, 2026-11-10): those views
show the arm on the screen, and a mission with a scene opened by mistake had
turned the window to them.

**A thumbnail is drawn as often as a big tile.** This said thumbnails
repaint at `THUMBNAIL_HZ`, and nothing has ever applied it: it came with
this file on 2026-09-20 as the constant and this paragraph alone (found
2026-11-19). The one limit on how often a tile is drawn is the bridge's
`CAMERA_DRAW_HZ`, the same for every camera, big or small (`ros/bridge.py`).

**Printed tags are outlined on the tiles (D-052)**: yellow while a tag is too
small or moving, green once it can be scanned (`cameras/tags.py` has the
rule). A tap on a green one is a scan: `scan_made` carries it to the card
window (`ui/object_card.py`). `scan()` is the plain method, and the tap is
one caller of it, as with `swap()`. The outlines are drawn on the scaled copy, after the flip, so
they turn with the picture.

**A right-click on a thing makes it a waypoint (D-053, stage 3).** A
SIMULATION view outlines what it shows (cameras/things.py, from the twin), a
real one its printed tags; right-clicking one asks for its menu
(`object_menu_requested`), which the cameras view builds from PATH's list.
A thing with waypoints wears their numbers, in their purposes' colours.
"""

import time

from PyQt5.QtCore import QMimeData, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import (QColor, QDrag, QFont, QImage, QPainter, QPen, QPixmap,
                         QPolygonF, QTransform)
from PyQt5.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from arm_station.cameras import tags as tag_views
from arm_station.cameras import things as thing_views
from arm_station.cameras.registry import (GROUP_CAMERAS, GROUP_LIDAR, GROUP_SIMULATION,
                                          SOURCE_RENDER)
from arm_station.power import sequence as power
from arm_station.ui.theme import PALETTE

STANDBY_TEXT = 'STANDBY'
WAITING_TEXT = 'WAITING'
# A real camera while the camera feed switch is off (D-072, the control
# panel's switch 3): the camera runs, its picture is not shown.
FEED_OFF_TEXT = 'CAMERA FEED OFF'
NO_CAMERAS_TEXT = 'No cameras are set up on this station.'
# Shown on the SIMULATION side until its first view arrives. Starting the
# twin takes about four and a half seconds on the OptiPlex, and six STANDBY
# tiles with no explanation read as broken.
STARTING_SIMULATION_TEXT = 'Starting the simulation...'
# The LIDAR side until its view arrives: the lidar's nodes start with the
# stack, and the slice draws only once the first scan is in.
WAITING_LIDAR_TEXT = 'Waiting for the lidar...'
# The LIDAR side's own CLEAR SCAN, the ARM VIEW's twin: both ask on
# /station/lidar/clear, and the cloud empties. Shown only while a tile on
# that side draws the cloud. The slice view (LIDAR_LIVE_IDS) draws the
# lidar's last few turns and never the cloud, and since D-078 it is the
# side's only tile, so the button is hidden: pressed, it changed nothing in
# this window (the user, 2026-11-22: "sure", to hiding it). Uncommenting
# the cloud views in cameras.yaml brings it back with them.
LIDAR_CLEAR_TEXT = 'CLEAR SCAN'
LIDAR_CLEAR_TIP = 'Forget the lidar\'s points and start a new scan'
LIDAR_LIVE_IDS = ('lidar',)
COUNT_LABEL = 'CAMERAS AT ONCE'

# How many tiles the main grid holds, and how they are arranged. Which number
# is right depends on what is being done: two while watching a grasp closely,
# six while looking for where something has got to. The rest live in the
# thumbnail strip either way.
#
# Six is the default since 2026-11-19 (the operator's ask): the station opens
# with every real camera big at once. It was four. The cameras group lists the
# six lenses first (wrist, overhead, the four corners, in cameras.yaml), so
# six slots hold exactly them and the drawn pictures (radar, sound finder,
# shake) start in the strip. SIMULATION lists its six camera views first the
# same way. LIDAR has the slice alone since D-078 (it had six).
#
# Columns chosen so each layout stays roughly landscape, matching the shape
# of a camera frame - six in two columns would be three tall thin cells.
GRID_LAYOUTS = {2: 2, 4: 2, 6: 3}
GRID_CHOICES = tuple(sorted(GRID_LAYOUTS))
DEFAULT_GRID_SLOTS = 6

# Kept as module constants because other modules and tests refer to them.
GRID_SLOTS = DEFAULT_GRID_SLOTS
GRID_COLUMNS = GRID_LAYOUTS[DEFAULT_GRID_SLOTS]

# Qt's own "no maximum", spelled out because QWIDGETSIZE_MAX is not exposed
# through PyQt5's Python API. Same constant ui/expandable.py names.
UNLIMITED = 16777215

THUMBNAIL_SIZE = QSize(160, 90)
# Never applied: see the module docstring.
THUMBNAIL_HZ = 2

# What a dragged tile carries. A private type rather than text/plain so a
# stray drag from a text editor cannot rearrange the camera window.
TILE_MIME = 'application/x-arm-station-camera'

# The camera Pi's power, as camera_pi_power reports it. The button only ever
# ASKS: what it says, and whether it can be pressed, follow the node's report,
# never the click - the same rule the control panel's mode box follows. With
# no report at all the node is not running, and the button says so by being
# unpressable.
RESTART_TEXT = 'RESTART CAMERAS'
TURN_ON_TEXT = 'TURN CAMERAS ON'
# Whatever is under way: a restart, or the station switching the Pi on as it
# opens, or off with SHUT DOWN. The line under the button says which.
BUSY_TEXT = 'PLEASE WAIT...'
RESTART_CONFIRM = ('Restart the camera computer?\n\n'
                   'Every camera goes dark for about two minutes, '
                   'then comes back on its own.')
RESTART_UNAVAILABLE = 'Camera power control is not running.'
POWER_STATUS = {
    power.UNKNOWN: '',
    power.UP: '',
    power.OFF: 'The camera computer is off.',
    power.CHECKING: 'Getting ready to restart...',
    power.STOPPING: 'Camera computer shutting down...',
    power.WAKING: 'Turning the camera computer on...',
    power.BOOTING: 'Camera computer starting up. This takes about a minute.',
    power.FAILED_NO_WAKER: ('Could not switch the cameras: their power switch '
                            'is not answering.'),
    power.FAILED_SHUTDOWN: ('Could not switch the cameras: their computer would '
                            'not shut down. Ask a grown-up.'),
    power.FAILED_BOOT: 'The camera computer did not come back on. Ask a grown-up.',
}

# The switch's sides, in the registry's group names.
GROUP_TEXT = {GROUP_CAMERAS: 'CAMERAS', GROUP_SIMULATION: 'SIMULATION',
              GROUP_LIDAR: 'LIDAR'}
GROUP_TIPS = {
    GROUP_CAMERAS: 'The cameras watching the arm',
    GROUP_SIMULATION: 'Views from inside the simulation',
    GROUP_LIDAR: 'What the lidar sees around it right now',
}
# SIMULATION's tip while it is greyed: the real arm is flown, and these
# views show the arm on the screen. The ARM VIEW's button undoes it.
SIMULATION_LOCKED_TIP = ('The real arm is being controlled. '
                         'Press SWITCH TO SIMULATION in the ARM VIEW to see these views.')

ENLARGE_GLYPH = '\u2922'      # diagonal arrows: grow
RESTORE_GLYPH = '\u21f2'
# Up-down arrows: turn the picture over. For a camera mounted upside down.
# It turns what is drawn and nothing else: no topic, no teleop input and no
# arm frame changes, so the controls keep matching the real arm.
FLIP_GLYPH = '\u21c5'
FLIP_TIP = 'Flip this picture upside down'
FLIP_BACK_TIP = 'Show this picture the usual way up'
# Cameras whose tile opens already flipped (the operator, 2026-11-18): the
# real wrist camera is mounted upside down, so its picture is wanted turned
# over every time. The button still turns it back. And the twin's sim_wrist
# since 2026-11-28: it rides on the real camera's frame, so its picture
# comes upside down as the real one does. Until then it was the sim
# bracket's, drawn the right way up.
FLIPPED_AT_START = frozenset({'wrist', 'sim_wrist'})
# The radar's tiles (radar/node.py's VIEWS for its RADAR picture) carry a
# RESET (2026-11-10, the operator's ask): it forgets every object seen,
# as opening a mission does. One still in a camera's view comes back at once.
# Drawn as a button, a frame round its word, since 2026-11-11 (the operator:
# it "needs to be more of a button than just words"); it was styled as the
# flip and enlarge glyphs beside it are.
RADAR_IDS = ('radar', 'sim_radar')
RADAR_RESET_TEXT = 'RESET'
RADAR_RESET_TIP = ('Forget every object the radar has seen, as a new mission does. '
                   'Anything a camera still sees comes straight back.')
UPSIDE_DOWN = QTransform().rotate(180)

# Assisted mode's waypoints, beside the grid (D-053), open from a tab on
# the window's right edge since 2026-11-11 (views.py's PathTab). They were a
# PATH button in this panel's title row.

# Printed tags (D-052). Yellow: seen, not yet scannable. Green: tap to scan.
# The theme's warn and ok, painted rather than styled, as icons.py does.
TAG_SEEN_COLOUR = QColor(PALETTE['warn'])
TAG_READY_COLOUR = QColor(PALETTE['ok'])
TAG_LABEL_BACK = QColor(PALETTE['bg_deep'])
TAG_LABEL_BACK.setAlpha(190)
TAG_READY_SUFFIX = '  -  TAP TO SCAN'
# Below this width a tile is a thumbnail: outlines, but no words.
TAG_LABEL_MIN_WIDTH = 240
# Slack round a green box for a finger, in screen pixels.
TAG_HIT_SLACK = 12
# Things in a SIMULATION view (D-053): a dark dashed outline, until a
# waypoint colours it; the waypoints' numbers on a disc of the purpose's
# colour. Dark, not the theme's text: the sim's floor is light grey, and a
# faint white line on it could not be seen (2026-10-29, a live twin).
THING_COLOUR = QColor(PALETTE['bg_deep'])
THING_COLOUR.setAlpha(170)
PURPOSE_COLOURS = {'move_to': QColor(PALETTE['accent']), 'pick_up': QColor(PALETTE['warn']),
                   'put_down': QColor(PALETTE['ok'])}
BADGE_SIZE = 20


class CameraTile(QFrame):
    """One camera: its picture, or why there is no picture.

    Holds the last frame as a QImage and scales it on paint rather than
    keeping a pre-scaled pixmap, so a tile that moves between the strip and
    the grid does not have to go back to the source for a bigger copy.
    """

    clicked = pyqtSignal(str)
    # (camera id, tag number): a tap landed on a green tag's box.
    tag_clicked = pyqtSignal(str, int)
    # (camera id, thing's /objects name, its kind, the click's global QPoint):
    # a right-click on a thing or a tag (D-053).
    object_menu_requested = pyqtSignal(str, str, str, object)
    enlarge_toggled = pyqtSignal(str)
    # A radar tile's RESET (RADAR_IDS).
    radar_reset_requested = pyqtSignal()
    # (dragged camera id, the camera it was dropped on)
    dropped_on = pyqtSignal(str, str)

    def __init__(self, camera, parent=None):
        super().__init__(parent)
        self.setObjectName('cameraTile')
        self.camera = camera
        self._image = None
        self._state = STANDBY_TEXT
        # The camera feed switch off (D-072): no picture, whatever arrives.
        self._feed_off = False
        self._flipped = False
        self._press_at = None
        # The detector's last view, which of its tags are ready, their names,
        # and when it came; and where the green boxes were last drawn.
        self._tags = None
        self._ready = frozenset()
        self._held = frozenset()
        self._names = {}
        self._tags_at = None
        self._clock = time.monotonic
        self._hits = []
        # What the view shows (cameras/things.py) and when it said so; the
        # waypoints' numbers on each thing; and where each was drawn, for a
        # right-click: (polygon in label pixels, name, kind).
        self._things = None
        self._things_at = None
        self._badges = {}
        self._regions = []
        # Both ends of a drag: every tile can be picked up and every tile can
        # be dropped onto, which is what makes "swap" the only operation.
        self.setAcceptDrops(True)

        self.picture = QLabel()
        self.picture.setObjectName('cameraPicture')
        self.picture.setAlignment(Qt.AlignCenter)
        self.picture.setMinimumSize(QSize(120, 68))
        # Ignored, not Expanding: a label holding a pixmap asks its layout for
        # the pixmap's size, and _render draws the pixmap at the label's size,
        # so every tile asked to stay as big as it was last drawn. One that
        # had been enlarged, or shown two at once, kept that size and squeezed
        # the others to their minimum; a camera on STANDBY, whose text asks
        # for little, lost room to the live ones; and cameras of different
        # shapes asked for different widths. Ignoring the hint makes every
        # tile in the grid ask for the same thing, so they share it equally.
        self.picture.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

        self.caption = QLabel(camera.label)
        self.caption.setObjectName('cameraCaption')
        self.caption.setAlignment(Qt.AlignCenter)

        self.enlarge_button = QPushButton(ENLARGE_GLYPH)
        self.enlarge_button.setObjectName('cameraEnlarge')
        self.enlarge_button.setFlat(True)
        self.enlarge_button.setFixedSize(26, 22)
        self.enlarge_button.setToolTip('Make this one big')
        self.enlarge_button.clicked.connect(
            lambda: self.enlarge_toggled.emit(self.camera_id))

        self.flip_button = QPushButton(FLIP_GLYPH)
        self.flip_button.setObjectName('cameraFlip')
        self.flip_button.setFlat(True)
        self.flip_button.setFixedSize(26, 22)
        self.flip_button.setToolTip(FLIP_TIP)
        self.flip_button.clicked.connect(lambda: self.set_flipped(not self._flipped))
        if camera.id in FLIPPED_AT_START:
            self._flipped = True
            self.flip_button.setToolTip(FLIP_BACK_TIP)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(2)
        footer.addWidget(self.caption, 1)
        self.reset_button = None
        if camera.id in RADAR_IDS:
            self.reset_button = QPushButton(RADAR_RESET_TEXT)
            self.reset_button.setObjectName('radarReset')
            self.reset_button.setFixedHeight(22)
            self.reset_button.setToolTip(RADAR_RESET_TIP)
            self.reset_button.clicked.connect(self.radar_reset_requested)
            footer.addWidget(self.reset_button)
        footer.addWidget(self.flip_button)
        footer.addWidget(self.enlarge_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        layout.addWidget(self.picture, 1)
        layout.addLayout(footer)
        self._render()

    def set_enlarged(self, enlarged: bool) -> None:
        """Only changes the button. The panel owns where the tile actually is."""
        self.enlarge_button.setText(RESTORE_GLYPH if enlarged else ENLARGE_GLYPH)
        self.enlarge_button.setToolTip(
            'Show all the cameras' if enlarged else 'Make this one big')

    @property
    def flipped(self) -> bool:
        return self._flipped

    def set_flipped(self, flipped: bool) -> None:
        """Turn the picture over, or back. Only the drawing changes.

        The flag lives on the tile, so it survives a tile moving between the
        grid and the strip, and a swap. It does not survive a restart: the
        station does not remember it anywhere, and each tile opens the way
        FLIPPED_AT_START says.
        """
        self._flipped = bool(flipped)
        self.flip_button.setToolTip(FLIP_BACK_TIP if self._flipped else FLIP_TIP)
        self._render()

    # --- what it is showing ----------------------------------------------

    @property
    def camera_id(self) -> str:
        return self.camera.id

    @property
    def state(self) -> str:
        """STANDBY, WAITING, or '' when a picture is showing."""
        return self._state

    @property
    def has_picture(self) -> bool:
        return self._image is not None and not self._image.isNull()

    def set_frame(self, image) -> None:
        """A new picture arrived. Clears whatever overlay was up."""
        if self._feed_off:
            return
        self._image = image if image is not None and not image.isNull() else None
        self._state = '' if self._image is not None else STANDBY_TEXT
        self._render()

    @property
    def feed_off(self) -> bool:
        return self._feed_off

    def set_feed_off(self, off: bool) -> None:
        """The camera feed switch (D-072): off drops the picture and shows
        FEED_OFF_TEXT until it is on again and the next picture comes."""
        off = bool(off)
        if off == self._feed_off:
            return
        self._feed_off = off
        self._image = None
        self._tags = None
        self._things = None
        self._state = FEED_OFF_TEXT if off else STANDBY_TEXT
        self._render()

    def set_standby(self) -> None:
        """The feed is gone. The last frame is dropped rather than frozen.

        Leaving the last picture up under a STANDBY label would be worse than
        showing nothing: a still image of the arm somewhere it no longer is
        reads as the arm having stopped there.
        """
        self._image = None
        self._state = FEED_OFF_TEXT if self._feed_off else STANDBY_TEXT
        self._tags = None
        self._things = None
        self._render()

    def set_tags(self, view, ready=frozenset(), names=None, held=frozenset()) -> None:
        """The latest view of this camera: which tags are ready, and which held.

        Held tags were not in the latest picture; they are drawn dashed, where
        they were last seen (cameras/tags.py, HOLD_S).
        """
        self._tags = view
        self._ready = frozenset(ready)
        self._held = frozenset(held)
        if names is not None:
            self._names = names
        self._tags_at = self._clock()
        self._render()

    def shown_tags(self) -> dict:
        """Tag number -> True if drawn green, False if yellow. What is on screen."""
        if not self._tags_fresh():
            return {}
        return {tag.id: tag.id in self._ready for tag in self._tags.tags}

    def tag_at(self, pos):
        """The green tag under a point in the tile, or None."""
        here = QPointF(pos) - QPointF(self.picture.pos())
        for rect, tag_id in self._hits:
            if rect.contains(here):
                return tag_id
        return None

    def tag_text(self, tag) -> str:
        """What is written over a tag: its name, its distance, and TAP TO SCAN once green."""
        text = tag_views.label(tag.id, self._names)
        if tag.distance_m is not None:
            text += f'  {tag_views.distance_text(tag.distance_m)}'
        if tag.id in self._ready:
            text += TAG_READY_SUFFIX
        return text

    def set_things(self, view) -> None:
        """What things the view shows, and where (cameras.things.ThingsView)."""
        self._things = view
        self._things_at = self._clock()
        self._render()

    def set_badges(self, badges) -> None:
        """{thing's name: ((number, action), ...)}: the waypoints at each thing."""
        self._badges = dict(badges)
        self._render()

    def shown_things(self) -> tuple:
        """The names outlined now."""
        if not self._things_fresh():
            return ()
        return tuple(t.name for t in self._things.things)

    def thing_at(self, pos):
        """(name, kind) of the thing or tag under a point in the tile, or None."""
        here = QPointF(pos) - QPointF(self.picture.pos())
        for polygon, name, kind in self._regions:
            if polygon.containsPoint(here, Qt.OddEvenFill):
                return name, kind
        return None

    def _things_fresh(self) -> bool:
        return (self._things is not None and self._image is not None
                and self._clock() - self._things_at <= tag_views.TAGS_STALE_S)

    def _tags_fresh(self) -> bool:
        return (self._tags is not None and self._image is not None
                and self._clock() - self._tags_at <= tag_views.TAGS_STALE_S)

    def set_waiting(self) -> None:
        """Info is arriving, pictures are not. Keeps the last frame."""
        if self._feed_off:
            return
        self._state = WAITING_TEXT
        self._render()

    def resizeEvent(self, event):                                # noqa: N802
        super().resizeEvent(event)
        self._render()

    def mousePressEvent(self, event):                            # noqa: N802
        # The left button only: a right-click is the thing's menu (D-053),
        # and must not also bring a thumbnail up.
        if event.button() == Qt.LeftButton:
            self._press_at = event.pos()

    def contextMenuEvent(self, event):                           # noqa: N802
        hit = self.thing_at(event.pos())
        if hit is None:
            super().contextMenuEvent(event)
            return
        event.accept()
        self.object_menu_requested.emit(self.camera_id, hit[0], hit[1], event.globalPos())

    def mouseMoveEvent(self, event):                             # noqa: N802
        """Start a drag once the pointer has actually travelled.

        Qt's startDragDistance is what separates a drag from a click. Without
        it a tap with a slightly unsteady finger - which is most taps, on a
        touchscreen, by a child - would begin a drag and the tap would never
        arrive.
        """
        if self._press_at is None:
            return
        moved = (event.pos() - self._press_at).manhattanLength()
        if moved < QApplication.startDragDistance():
            return
        self._press_at = None
        self._start_drag()

    def mouseReleaseEvent(self, event):                          # noqa: N802
        if self._press_at is not None:
            self._press_at = None
            tag_id = self.tag_at(event.pos())
            if tag_id is not None:
                self.tag_clicked.emit(self.camera_id, tag_id)
            else:
                self.clicked.emit(self.camera_id)

    def _start_drag(self) -> None:
        payload = QMimeData()
        payload.setData(TILE_MIME, self.camera_id.encode('utf-8'))
        drag = QDrag(self)
        drag.setMimeData(payload)
        # Drag the picture itself, so it is obvious what is being moved.
        preview = self.grab().scaled(THUMBNAIL_SIZE, Qt.KeepAspectRatio,
                                     Qt.SmoothTransformation)
        drag.setPixmap(preview)
        drag.exec_(Qt.MoveAction)

    def dragEnterEvent(self, event):                             # noqa: N802
        if event.mimeData().hasFormat(TILE_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):                              # noqa: N802
        if event.mimeData().hasFormat(TILE_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):                                  # noqa: N802
        """One caller of `swap`. The logic lives on the panel, not here."""
        if not event.mimeData().hasFormat(TILE_MIME):
            return
        dragged = bytes(event.mimeData().data(TILE_MIME)).decode('utf-8')
        event.acceptProposedAction()
        self.dropped_on.emit(dragged, self.camera_id)

    def _render(self) -> None:
        self._hits = []
        self._regions = []
        if self._image is None:
            self.picture.setPixmap(QPixmap())
            self.picture.setText(self._state or STANDBY_TEXT)
            self.picture.setProperty('state', self._state or STANDBY_TEXT)
        else:
            scaled = QPixmap.fromImage(self._image).scaled(
                self.picture.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if self._flipped:
                # A half turn is exact, so no smoothing is wanted.
                scaled = scaled.transformed(UPSIDE_DOWN, Qt.FastTransformation)
            self._draw_things(scaled)
            self._draw_tags(scaled)
            self.picture.setText('')
            self.picture.setPixmap(scaled)
            self.picture.setProperty('state', self._state)
        # Qt does not restyle on a property change by itself.
        self.picture.style().unpolish(self.picture)
        self.picture.style().polish(self.picture)
        self.caption.setText(
            self.camera.label if not self._state
            else f'{self.camera.label}  -  {self._state}')

    def _draw_tags(self, pixmap) -> None:
        """Outline each tag on the scaled picture, and note where the green ones are."""
        if not self._tags_fresh() or not self._tags.tags or not self._tags.width:
            return
        sw, sh = pixmap.width(), pixmap.height()
        sx, sy = sw / self._tags.width, sh / max(self._tags.height, 1)
        # QLabel centres its pixmap; the hit boxes are kept in label pixels.
        ox = (self.picture.width() - sw) / 2.0
        oy = (self.picture.height() - sh) / 2.0
        words = sw >= TAG_LABEL_MIN_WIDTH

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(painter.font())
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        for tag in self._tags.tags:
            ready = tag.id in self._ready
            colour = TAG_READY_COLOUR if ready else TAG_SEEN_COLOUR
            points = []
            for x, y in tag.corners:
                x, y = x * sx, y * sy
                if self._flipped:
                    x, y = sw - x, sh - y
                points.append(QPointF(x, y))
            outline = QPolygonF(points)
            pen = QPen(colour, 3 if ready else 2)
            if tag.id in self._held:
                pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(outline)
            box = outline.boundingRect()
            if words:
                text = self.tag_text(tag)
                metrics = painter.fontMetrics()
                tw, th = metrics.horizontalAdvance(text) + 8, metrics.height() + 4
                left = min(max(box.center().x() - tw / 2, 0), max(sw - tw, 0))
                top = box.top() - th - 4
                if top < 0:
                    top = min(box.bottom() + 4, sh - th)
                back = QRectF(left, top, tw, th)
                painter.fillRect(back, TAG_LABEL_BACK)
                painter.setPen(colour)
                painter.drawText(back, Qt.AlignCenter, text)
                box = box.united(back)
            if ready:
                hit = box.adjusted(-TAG_HIT_SLACK, -TAG_HIT_SLACK,
                                   TAG_HIT_SLACK, TAG_HIT_SLACK)
                self._hits.append((hit.translated(ox, oy), tag.id))
            # Any tag seen can be right-clicked into a waypoint (D-053).
            name = thing_views.tag_object(tag.id)
            region = outline.boundingRect().adjusted(-TAG_HIT_SLACK, -TAG_HIT_SLACK,
                                                     TAG_HIT_SLACK, TAG_HIT_SLACK)
            self._regions.append((QPolygonF(region.translated(ox, oy)), name, 'object'))
            self._draw_badges(painter, outline.boundingRect(), self._badges.get(name, ()))
        painter.end()

    def _draw_things(self, pixmap) -> None:
        """Outline what the view shows, waypoints' numbers on it, and note where for a right-click."""
        if not self._things_fresh() or not self._things.things or not self._things.width:
            return
        sw, sh = pixmap.width(), pixmap.height()
        sx, sy = sw / self._things.width, sh / max(self._things.height, 1)
        ox = (self.picture.width() - sw) / 2.0
        oy = (self.picture.height() - sh) / 2.0
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(painter.font())
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        # Nearest last, so the nearest thing is drawn over and found first.
        nearest_first = sorted(self._things.things, key=lambda t: t.distance)
        for thing in reversed(nearest_first):
            points = []
            for u, v in thing.outline:
                x, y = u * sx, v * sy
                if self._flipped:
                    x, y = sw - x, sh - y
                points.append(QPointF(x, y))
            outline = QPolygonF(points)
            badges = self._badges.get(thing.name, ())
            colour = PURPOSE_COLOURS.get(badges[0][1], THING_COLOUR) if badges else THING_COLOUR
            pen = QPen(colour, 2 if badges else 1)
            if not badges:
                pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(outline)
            self._draw_badges(painter, outline.boundingRect(), badges)
        painter.end()
        for thing in nearest_first:
            points = []
            for u, v in thing.outline:
                x, y = u * sx, v * sy
                if self._flipped:
                    x, y = sw - x, sh - y
                points.append(QPointF(x + ox, y + oy))
            self._regions.append((QPolygonF(points), thing.name, thing.kind))

    def _draw_badges(self, painter, box, badges) -> None:
        """The waypoints' numbers above a thing, each on its purpose's colour."""
        if not badges:
            return
        left = box.center().x() - len(badges) * (BADGE_SIZE + 2) / 2.0
        top = max(box.top() - BADGE_SIZE - 3, 0)
        font = QFont(painter.font())
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        for k, (number, action) in enumerate(badges):
            disc = QRectF(left + k * (BADGE_SIZE + 2), top, BADGE_SIZE, BADGE_SIZE)
            painter.setPen(Qt.NoPen)
            painter.setBrush(PURPOSE_COLOURS.get(action, THING_COLOUR))
            painter.drawEllipse(disc)
            painter.setPen(QColor(PALETTE['bg_deep']))
            painter.drawText(disc, Qt.AlignCenter, str(number))


class CamerasPanel(QWidget):
    """Every camera: six in the grid (or two or four), the rest in the strip below."""

    layout_changed = pyqtSignal()
    # Asks camera_pi_power to restart the camera Pi. Only asks - see
    # set_camera_pi_power.
    restart_requested = pyqtSignal()
    # Asks camera_pi_power to turn the camera Pi off and leave it off. Only
    # SHUT DOWN sends it (D-025); this panel has no button for it.
    power_off_requested = pyqtSignal()
    # (camera id, live) when a camera starts or stops sending, judged from
    # camera_info like STANDBY is. A camera never seen is not announced as
    # off: on a station with six declared and two plugged in, that would be
    # four lines of noise at every start.
    camera_live_changed = pyqtSignal(str, bool)
    # The group now on screen. station_app subscribes to a group's feeds only
    # while it is shown, which is what lets Gazebo render nothing for it.
    group_changed = pyqtSignal(str)
    # A cameras.tags.Scan when a student scans a tag; its card opens (D-052).
    scan_made = pyqtSignal(object)
    # A tile's right-click on a thing (D-053): its CameraTile signal, passed on.
    object_menu_requested = pyqtSignal(str, str, str, object)
    # The LIDAR side's CLEAR SCAN (D-054). Only asks: the cloud emptying in
    # the ARM VIEW is the answer.
    lidar_clear_requested = pyqtSignal()
    # A radar tile's RESET: every object seen forgotten (RADAR_IDS).
    radar_reset_requested = pyqtSignal()

    def __init__(self, cameras=(), grid_slots=DEFAULT_GRID_SLOTS, parent=None,
                 tag_names=None):
        super().__init__(parent)
        self.setObjectName('camerasPanel')
        self._power = None
        self._live = {}
        # Printed tags (D-052): names from arm_vision's tags.yaml, one judge
        # per camera, and the last view each camera's detector sent.
        self._tag_names = dict(tag_names or {})
        self._judges = {c.id: tag_views.ScanJudge() for c in cameras}
        self._tag_views = {}
        self._clock = time.monotonic
        self._scanned = None

        self._grid_slots = (grid_slots if grid_slots in GRID_LAYOUTS
                            else DEFAULT_GRID_SLOTS)
        self._tiles = {}
        # Camera ids, in order, one list per group. The first grid_slots of
        # the group being shown are in the grid.
        self._group = GROUP_CAMERAS
        self._orders = {group: [c.id for c in cameras if c.group == group]
                        for group in GROUP_TEXT}
        self._simulation_available = False
        self._simulation_locked = False
        self._lidar_available = False

        # Which camera is filling the grid on its own, or None for the grid.
        self._enlarged = None

        for camera in cameras:
            tile = CameraTile(camera)
            tile.clicked.connect(self._on_tile_clicked)
            tile.tag_clicked.connect(self._on_tag_clicked)
            tile.object_menu_requested.connect(self.object_menu_requested)
            tile.enlarge_toggled.connect(self.toggle_enlarged)
            tile.radar_reset_requested.connect(self.radar_reset_requested)
            tile.dropped_on.connect(self._on_dropped)
            self._tiles[camera.id] = tile

        self.grid_frame = QFrame()
        self.grid_frame.setObjectName('panel')
        self.grid = QGridLayout(self.grid_frame)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setSpacing(8)

        self.strip_frame = QFrame()
        self.strip_frame.setObjectName('panel')
        self.strip = QHBoxLayout(self.strip_frame)
        self.strip.setContentsMargins(6, 6, 6, 6)
        self.strip.setSpacing(8)
        # Fixed, not a maximum. The strip used to grow from 140 to 150 the
        # first time a camera left the grid for it, taking the grid's height
        # with it; 150 is where it ended up, and the thumbnails fill it.
        self.strip_frame.setFixedHeight(150)

        self.status_label = QLabel(NO_CAMERAS_TEXT)
        self.status_label.setObjectName('missionStatus')
        self.status_label.setAlignment(Qt.AlignCenter)

        self.count_label = QLabel(COUNT_LABEL)
        self.count_label.setObjectName('controlCaption')
        self.count_box = QComboBox()
        self.count_box.setObjectName('modeBox')
        for choice in GRID_CHOICES:
            self.count_box.addItem(str(choice), choice)
        self.count_box.setCurrentIndex(GRID_CHOICES.index(self._grid_slots))
        self.count_box.activated.connect(
            lambda i: self.set_grid_slots(self.count_box.itemData(i)))

        # Two buttons that light like a switch, rather than a combo box: a
        # child can see both choices, and which one is on, without opening
        # anything. Exclusive, so the group never has neither.
        self.group_buttons = {}
        self._group_box = QButtonGroup(self)
        self._group_box.setExclusive(True)
        for group, text in GROUP_TEXT.items():
            button = QPushButton(text)
            button.setObjectName('cameraGroup')
            button.setCheckable(True)
            button.setToolTip(GROUP_TIPS[group])
            button.clicked.connect(lambda _, g=group: self.set_group(g))
            self._group_box.addButton(button)
            self.group_buttons[group] = button
        self.group_buttons[self._group].setChecked(True)

        self.restart_button = QPushButton(RESTART_TEXT)
        self.restart_button.setObjectName('cameraRestart')
        self.restart_button.clicked.connect(self._on_restart_clicked)
        self.power_label = QLabel('')
        self.power_label.setObjectName('controlCaption')

        self.lidar_clear_button = QPushButton(LIDAR_CLEAR_TEXT)
        self.lidar_clear_button.setObjectName('lidarClear')
        self.lidar_clear_button.setToolTip(LIDAR_CLEAR_TIP)
        self.lidar_clear_button.setVisible(False)
        self.lidar_clear_button.clicked.connect(self.lidar_clear_requested)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(6)
        header.addWidget(self.restart_button)
        header.addWidget(self.power_label)
        header.addStretch(1)
        header.addWidget(self.lidar_clear_button)
        header.addSpacing(12)
        for button in self.group_buttons.values():
            header.addWidget(button)
        header.addSpacing(12)
        header.addWidget(self.count_label)
        header.addWidget(self.count_box)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.grid_frame, 1)
        layout.addWidget(self.strip_frame)
        layout.addWidget(self.status_label)

        self._relayout()
        self.set_camera_pi_power(None)
        self._show_switch()

    # --- the camera Pi's power -------------------------------------------

    @property
    def camera_pi_power(self):
        """The last state camera_pi_power reported, or None if it never has."""
        return self._power

    def set_camera_pi_power(self, state) -> None:
        """Draw the button and status line from what the node reports."""
        self._power = state
        busy = state in power.BUSY
        self.restart_button.setText(
            BUSY_TEXT if busy
            else TURN_ON_TEXT if state == power.OFF
            else RESTART_TEXT)
        self.restart_button.setEnabled(self.can_restart())
        self.restart_button.setToolTip(
            RESTART_UNAVAILABLE if state is None else '')
        self.power_label.setText(POWER_STATUS.get(state, ''))

    def can_restart(self) -> bool:
        """Pressable once the node has said the Pi is up, off, or failed."""
        return (self._power is not None and self._power != power.UNKNOWN
                and self._power not in power.BUSY)

    def request_restart(self) -> bool:
        """Ask for a restart, with no questions. False if it cannot be asked.

        The button's click handler is one caller, after a confirmation that a
        headless test cannot answer - the same split as swap() and dragging.
        """
        if not self.can_restart():
            return False
        self.restart_requested.emit()
        return True

    def _confirm_restart(self) -> bool:
        answer = QMessageBox.question(self, 'Restart cameras', RESTART_CONFIRM,
                                      QMessageBox.Yes | QMessageBox.No,
                                      QMessageBox.No)
        return answer == QMessageBox.Yes

    def _on_restart_clicked(self) -> None:
        if self.can_restart() and self._confirm_restart():
            self.request_restart()

    # --- where each camera is --------------------------------------------

    @property
    def tiles(self) -> dict:
        return dict(self._tiles)

    @property
    def _order(self) -> list:
        """The shown group's order - the list itself, so a swap edits it."""
        return self._orders[self._group]

    @property
    def order(self) -> list:
        return list(self._order)

    # --- which side of the switch ----------------------------------------

    @property
    def group(self) -> str:
        return self._group

    @property
    def simulation_available(self) -> bool:
        return self._simulation_available

    def set_simulation_available(self, available: bool) -> None:
        """Offer the switch only where the simulation views can be shown.

        That is a machine with Gazebo, where the station can start its twin,
        or one already running a simulator. Anywhere else - the camera Pi, a
        station built without arm_gazebo - the switch would lead a child to
        six STANDBY tiles. Losing it while the views are up puts the cameras
        back, rather than leaving the window on a side that cannot show
        anything.
        """
        self._simulation_available = bool(available)
        if not self._simulation_available and self._group == GROUP_SIMULATION:
            self.set_group(GROUP_CAMERAS)
        self._show_switch()

    @property
    def simulation_locked(self) -> bool:
        return self._simulation_locked

    def set_simulation_locked(self, locked: bool) -> None:
        """Grey SIMULATION while the real arm is flown (2026-11-10).

        The operator: the simulation view "should not be togglable when the
        real arm is being controlled". Greyed, not hidden, with a tip that
        says why, so the side is plainly still there for later. Nothing can
        turn the window to it meanwhile - a click, a mission with a scene
        opening (cameras/scene.py) - and locking it while it is shown puts
        the cameras back, as losing a side does. `ScreenArmViews` sets it
        from the arm power state.
        """
        self._simulation_locked = bool(locked)
        if self._simulation_locked and self._group == GROUP_SIMULATION:
            self.set_group(GROUP_CAMERAS)
        self._show_switch()

    @property
    def lidar_available(self) -> bool:
        return self._lidar_available

    def set_lidar_available(self, available: bool) -> None:
        """Offer LIDAR only while the lidar's views can draw (D-054).

        That is while its cloud builder runs - with the lidar tool fitted,
        on the real arm or the screen arm. Anywhere else the side would be
        a STANDBY tile. Losing it while shown puts the cameras back.
        """
        self._lidar_available = bool(available)
        if not self._lidar_available and self._group == GROUP_LIDAR:
            self.set_group(GROUP_CAMERAS)
        self._show_switch()

    def _offered(self, group: str) -> bool:
        if not self._orders.get(group):
            return False
        if group == GROUP_SIMULATION:
            return self._simulation_available
        if group == GROUP_LIDAR:
            return self._lidar_available
        return True

    def set_group(self, group: str) -> bool:
        """Show one side of the switch. False if it is not on offer."""
        if group not in self._orders or group == self._group:
            self._check_group_button()
            return False
        if not self._offered(group) or (
                group == GROUP_SIMULATION and self._simulation_locked):
            self._check_group_button()
            return False
        self._group = group
        # Enlarging is a view of one camera, and that camera just left the
        # screen. Coming back shows the side as it was arranged, in the grid.
        self._enlarged = None
        self._check_group_button()
        self._show_switch()
        self._relayout()
        self.group_changed.emit(group)
        self.layout_changed.emit()
        return True

    def _check_group_button(self) -> None:
        self.group_buttons[self._group].setChecked(True)

    def _show_switch(self) -> None:
        # A switch with one side is no switch: shown only when there is
        # somewhere else to go, and then each side that is on offer.
        offered = {g for g in self.group_buttons if self._offered(g)}
        for group, button in self.group_buttons.items():
            button.setVisible(len(offered) > 1 and group in offered)
        # Greyed while the real arm is flown, and still shown (above).
        simulation = self.group_buttons[GROUP_SIMULATION]
        simulation.setEnabled(not self._simulation_locked)
        simulation.setToolTip(SIMULATION_LOCKED_TIP if self._simulation_locked
                              else GROUP_TIPS[GROUP_SIMULATION])
        self.lidar_clear_button.setVisible(
            self._group == GROUP_LIDAR and self._lidar_side_draws_cloud())

    def _lidar_side_draws_cloud(self) -> bool:
        """True if a LIDAR tile draws the cloud, which CLEAR SCAN empties."""
        return any(camera_id not in LIDAR_LIVE_IDS
                   for camera_id in self._orders.get(GROUP_LIDAR, ()))

    @property
    def grid_slots(self) -> int:
        """How many cameras the main area shows at once."""
        return self._grid_slots

    def set_grid_slots(self, slots: int) -> bool:
        """Show 2, 4 or 6 at a time. Everything else goes to the strip.

        Which cameras are in the grid follows from the order, so showing
        fewer pushes the last ones down to the strip and showing more pulls
        them back - nobody has to re-arrange anything to change the count.
        """
        if slots not in GRID_LAYOUTS or slots == self._grid_slots:
            return False
        self._grid_slots = slots
        index = GRID_CHOICES.index(slots)
        if self.count_box.currentIndex() != index:
            self.count_box.blockSignals(True)
            self.count_box.setCurrentIndex(index)
            self.count_box.blockSignals(False)
        self._relayout()
        self.layout_changed.emit()
        return True

    def grid_ids(self) -> list:
        """What is in the main area: `grid_slots`, or one when enlarged."""
        if self._enlarged is not None:
            return [self._enlarged]
        return self._order[:self._grid_slots]

    def strip_ids(self) -> list:
        if self._enlarged is not None:
            return [c for c in self._order if c != self._enlarged]
        return self._order[self._grid_slots:]

    def tile(self, camera_id):
        return self._tiles.get(camera_id)

    # --- rearranging, which drag-and-drop is one caller of ---------------

    def swap(self, first: str, second: str) -> bool:
        """Exchange two cameras' places. False if either is unknown.

        The one operation this window's whole interaction reduces to:
        dragging a thumbnail onto a grid tile is a swap, and so is clicking a
        thumbnail (which swaps it with the first grid slot).
        """
        if first == second:
            return False
        if first not in self._order or second not in self._order:
            return False
        i, j = self._order.index(first), self._order.index(second)
        self._order[i], self._order[j] = self._order[j], self._order[i]
        self._relayout()
        self.layout_changed.emit()
        return True

    def promote(self, camera_id: str) -> bool:
        """Bring a camera into the main grid's first slot."""
        if camera_id not in self._order:
            return False
        if camera_id == self._order[0]:
            return False
        return self.swap(camera_id, self._order[0])

    def _on_tile_clicked(self, camera_id: str) -> None:
        """A tap on a thumbnail is the touchscreen form of dragging it up."""
        if camera_id in self.strip_ids():
            self.promote(camera_id)

    def _on_dropped(self, dragged: str, target: str) -> None:
        """A tile was dropped on another one. Dragging IS swapping."""
        self.swap(dragged, target)

    # --- printed tags (D-052) --------------------------------------------

    def set_things(self, camera_id: str, view) -> None:
        """What a view shows, and where (cameras.things.ThingsView)."""
        tile = self._tiles.get(camera_id)
        if tile is not None:
            tile.set_things(view)

    def set_waypoints(self, waypoints) -> None:
        """PATH's list (assist.waypoints.Waypoint): each thing wears its numbers."""
        badges = {}
        for number, w in enumerate(waypoints, start=1):
            badges.setdefault(w.object, []).append((number, w.action))
        for tile in self._tiles.values():
            tile.set_badges({k: tuple(v) for k, v in badges.items()})

    @property
    def tag_names(self) -> dict:
        return dict(self._tag_names)

    def set_tag_names(self, names) -> None:
        """Tag number -> name, from arm_vision's tags.yaml (cameras/tags.load_names)."""
        self._tag_names = dict(names or {})

    def set_tags(self, camera_id: str, view) -> None:
        """The detector's latest view of one camera: judge it and draw it."""
        tile, judge = self._tiles.get(camera_id), self._judges.get(camera_id)
        if tile is None:
            return
        judged = judge.update(view, self._clock())
        self._tag_views[camera_id] = (judged.view, judged.ready)
        tile.set_tags(judged.view, judged.ready, self._tag_names, judged.held)

    def scan(self, camera_id: str, tag_id: int) -> bool:
        """Scan a tag, if that camera has it ready. The tap is one caller."""
        view, ready = self._tag_views.get(camera_id, (None, frozenset()))
        if tag_id not in ready:
            return False
        tag = next(t for t in view.tags if t.id == tag_id)
        self._scanned = tag_views.Scan(
            camera_id=camera_id, camera_label=self._tiles[camera_id].camera.label,
            tag_id=tag_id, name=tag_views.label(tag_id, self._tag_names),
            distance_m=tag.distance_m)
        self.scan_made.emit(self._scanned)
        return True

    @property
    def scanned(self):
        """The last Scan made, or None."""
        return self._scanned

    def _on_tag_clicked(self, camera_id: str, tag_id: int) -> None:
        """A thumbnail's tap brings it up, as ever; a grid tile's is a scan."""
        if camera_id in self.strip_ids():
            self.promote(camera_id)
        else:
            self.scan(camera_id, tag_id)

    # --- one camera filling the window -----------------------------------

    @property
    def enlarged(self):
        """The camera filling the grid alone, or None when showing the grid."""
        return self._enlarged

    def set_enlarged(self, camera_id) -> bool:
        """Show one camera big, or pass None to go back to the grid.

        The tile does not move in `_order`: enlarging is a view state, not a
        rearrangement, so restoring puts everything back exactly where it was
        rather than where a swap would have left it.
        """
        if camera_id is not None and camera_id not in self._order:
            return False
        if camera_id == self._enlarged:
            return False
        self._enlarged = camera_id
        self._relayout()
        self.layout_changed.emit()
        return True

    def toggle_enlarged(self, camera_id: str) -> bool:
        return self.set_enlarged(None if camera_id == self._enlarged else camera_id)

    # --- feeding it ------------------------------------------------------

    def set_frame(self, camera_id: str, image) -> None:
        tile = self._tiles.get(camera_id)
        if tile is not None:
            tile.set_frame(image)

    def real_tiles(self) -> list:
        """The real cameras' tiles: the CAMERAS side's, less drawings."""
        return [tile for tile in self._tiles.values()
                if tile.camera.group == GROUP_CAMERAS
                and tile.camera.source != SOURCE_RENDER]

    def set_feed_on(self, on: bool) -> None:
        """The control panel's switch 3 (D-072): every tile's picture shown,
        or each tile saying CAMERA FEED OFF: the real cameras, the
        SIMULATION and LIDAR sides, and the drawings (the user, 2026-12-01).
        The cameras and the twin keep running; only the window stops
        showing them."""
        for tile in self._tiles.values():
            tile.set_feed_off(not on)

    def real_feed_shown(self) -> bool:
        """Whether any real camera's picture is in its tile (light G)."""
        return any(tile.has_picture for tile in self.real_tiles())

    def apply_liveness(self, liveness) -> None:
        """Put every tile into the state its camera's info age implies."""
        any_live = False
        for camera_id, tile in self._tiles.items():
            live = liveness.is_live(camera_id)
            if not live:
                tile.set_standby()
                self._judges[camera_id].reset()
                self._tag_views.pop(camera_id, None)
            elif liveness.is_stalled(camera_id):
                tile.set_waiting()
            if live and tile.camera.group == self._group:
                any_live = True
            if tile.camera.group != GROUP_CAMERAS or tile.camera.source == SOURCE_RENDER:
                # A simulation view comes and goes with the switch, because
                # its feed is only subscribed while shown. Announcing that
                # would log six lines every time someone flipped it. A
                # drawing (D-064's radar) comes and goes with what it draws,
                # which is no camera fault.
                continue
            was = self._live.get(camera_id)
            self._live[camera_id] = live
            if live != was and (live or was is not None):
                self.camera_live_changed.emit(camera_id, live)
        self._show_status(any_live)

    # --- drawing ---------------------------------------------------------

    def _take_out(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)

    def _relayout(self) -> None:
        self._take_out(self.grid)
        self._take_out(self.strip)
        for tile in self._tiles.values():
            tile.setMaximumWidth(UNLIMITED)
            tile.set_enlarged(tile.camera_id == self._enlarged)

        if self._enlarged is not None:
            # One camera, the whole grid. Everything else goes to the strip,
            # including the ones it was sharing the grid with - so nothing
            # disappears, it just gets small.
            big = self._tiles[self._enlarged]
            big.setMinimumSize(QSize(320, 200))
            self.grid.addWidget(big, 0, 0, 1, GRID_LAYOUTS[self._grid_slots])
            big.show()
            small = [c for c in self._order if c != self._enlarged]
        else:
            columns = GRID_LAYOUTS[self._grid_slots]
            for position, camera_id in enumerate(self.grid_ids()):
                tile = self._tiles[camera_id]
                tile.setMinimumSize(QSize(200, 140))
                self.grid.addWidget(tile, position // columns,
                                    position % columns)
                tile.show()
            small = self.strip_ids()

        for camera_id in small:
            tile = self._tiles[camera_id]
            tile.setMinimumSize(THUMBNAIL_SIZE)
            tile.setMaximumWidth(THUMBNAIL_SIZE.width() + 40)
            self.strip.addWidget(tile)
            tile.show()
        self.strip.addStretch(1)

        self.strip_frame.setVisible(bool(small))
        self._show_status()

    def _show_status(self, any_live: bool = False) -> None:
        if not self._order:
            self.status_label.setText(NO_CAMERAS_TEXT)
            self.status_label.setVisible(True)
        elif self._group == GROUP_SIMULATION and not any_live:
            self.status_label.setText(STARTING_SIMULATION_TEXT)
            self.status_label.setVisible(True)
        elif self._group == GROUP_LIDAR and not any_live:
            self.status_label.setText(WAITING_LIDAR_TEXT)
            self.status_label.setVisible(True)
        else:
            self.status_label.setVisible(False)


def frame_from_ros(msg):
    """A `sensor_msgs/Image` as a QImage, or None if the encoding is unknown.

    Kept here rather than in `ros/bridge.py` only because it is about pixels;
    the bridge still owns every rclpy call. Returning None rather than raising
    is deliberate - an unexpected encoding should show STANDBY, not take the
    window down.
    """
    formats = {
        'rgb8': QImage.Format_RGB888,
        'bgr8': QImage.Format_RGB888,
        'mono8': QImage.Format_Grayscale8,
    }
    fmt = formats.get(msg.encoding)
    if fmt is None:
        return None
    image = QImage(bytes(msg.data), msg.width, msg.height, msg.step, fmt)
    if msg.encoding == 'bgr8':
        image = image.rgbSwapped()
    # QImage does not own the buffer it was handed; copy before the message
    # goes out of scope or the picture becomes whatever reuses that memory.
    return image.copy()


def frame_from_compressed(msg):
    """
    Decode a `sensor_msgs/CompressedImage` to a QImage, or None.

    Same contract as frame_from_ros - returns None rather than raising, so a
    frame this build cannot draw shows STANDBY instead of taking the window
    down. Bad bytes are routine here in a way they are not for raw: a JPEG
    truncated by a dropped UDP fragment is a normal event on a loaded link,
    and must cost one frame, not the exhibit.

    THE DECODE HAPPENS ON THE STATION, ON PURPOSE. D-016 requires the capture
    Pi to forward the camera's own JPEG untouched - decoding there is what
    the pass-through rule forbids, and on that board it is a power problem
    before it is a throughput one. The OptiPlex has the headroom the Pi does
    not, so the cost lands here.

    Qt's JPEG support is an image-format plugin, independent of the platform
    plugin, so this works under QT_QPA_PLATFORM=offscreen. It is not
    guaranteed present in every Qt build, which is why there is a test
    asserting QImageReader can read jpeg at all - without it a stripped Qt
    would look like six dead cameras.

    This runs on the executor thread rather than the Qt main thread, because
    the bridge converts at its boundary. That is where the decode belongs:
    the GUI stays responsive while four feeds are being unpacked.
    """
    data = bytes(msg.data)
    if not data:
        return None
    image = QImage()
    # loadFromData sniffs the format, so this handles jpeg and png alike and
    # does not care what msg.format claims - a header that disagrees with the
    # payload is exactly the case where trusting the label would be wrong.
    if not image.loadFromData(data):
        return None
    if image.isNull():
        return None
    return image
