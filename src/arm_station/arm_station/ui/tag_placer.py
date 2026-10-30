"""PLACE THE TAG: drag the tag's square to where it is on the 3D model (D-053).

The operator, 2026-10-30: "in order for the users to determine where the
tag is in relation to teh obj/stl model, could there be an interactive
window where a square representing the tag outline is moved over a view of
the stl/obj to position where it will be on this object?"

OBJECTS AND TAGS' PLACE THE TAG ON THE MODEL... opens this. Six buttons
pick the side of the model's box the tag is on, and the model is drawn
straight on from that side (its triangles, nearest on top, lighter the
nearer and the more squarely they face the viewer: by facing alone a step
seen from above was the same grey as the floor below it), with the side's
edge dashed. The tag's
printed square sits on it, its white margin dashed round it and its printed
top marked ▲. Drag the square to where the tag is; TURN turns it a quarter
clockwise, for a tag stuck on another way round; CENTRE IT puts it back in
the middle. OK gives the form the three things it asks, the face, which way
the tag's top points and its offset (arm_vision/placement.py), and nothing
else: the form's own boxes still say them, and still save them.

**The view's up is the side's usual one** (placement.DEFAULT_UP: the top
for a side, the back for the top, the front for the bottom), and its right
is what someone looking straight at that side sees as right
(view_axes()). The square turns inside it. The offset it gives is in the
tag's own right and up, which is what placement.py means by it, so a drag
is read through the tag's turn (offset_for, drawn_at): the test holds the
two together, so the tag's centre placement.tag_in_box works out is the
point the square was dropped on.

The centre stays on the side: a drag past an edge stops at it, as the
form's own check refuses a centre past the edge. Every step is 0.5 mm.
"""

import math

import numpy as np
from arm_vision import placement
from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                             QPushButton, QVBoxLayout, QWidget)

from arm_station.objects import shape
from arm_station.ui.theme import PALETTE

WINDOW_TITLE = 'Where the tag is on {name}'
SIDE_CAPTION = 'Which side of it is the tag on?'
HINT = ('Drag the tag to where it is on the real thing. TURN it until ▲ '
        'points the way the top of the printed tag does.')
TURN_TEXT = 'TURN ⟳'
CENTRE_TEXT = 'CENTRE IT'
CENTRED_TEXT = 'In the middle of its {face}.'
# As seen here, not in the tag's own right and up (the form's boxes): with
# the tag turned the two differ, and these are the words for what is seen.
OFFSET_WORDS = '{right:g} mm {rl}, {up:g} mm {ud} of the middle of its {face}, as seen here.'
# A triangle's shade: this much from how squarely it faces, the rest from
# how near it is.
FACING_SHARE = 0.55
NO_MODEL_TEXT = 'This model has nothing to draw.'
# The white margin round the printed square, as tag_objects counts it.
MARGIN_SHARE = 12.0 / 8.0
SNAP_MM = 0.5
PAD_PX = 24
VIEW_SIZE = (520, 440)
# Drawn at most this many, every k-th of a bigger model: a CAD export can
# hold hundreds of thousands, and the picture is redrawn as the side
# changes. ESTIMATED, not measured on a big model.
MAX_TRIANGLES = 60000
FACE_ORDER = ('top', 'front', 'right', 'back', 'left', 'bottom')


def vec(name):
    return np.array(placement.FACES[name], dtype=float)


def view_axes(face):
    """(right, up, out) of the view straight onto `face`, in the model's axes."""
    out = vec(face)
    up = vec(placement.DEFAULT_UP[face])
    right = np.cross(-out, up)
    return right, up, out


def tag_axes(face, up):
    """The tag's (right, up) in the model's axes: placement.py's x = y cross z."""
    y = vec(up)
    return np.cross(y, vec(face)), y


def extent(size_mm, axis):
    """How wide the box is along `axis` (a face's right or up), mm."""
    return float(np.dot(np.abs(axis), np.asarray(size_mm, dtype=float)))


def drawn_at(face, up, offset_mm):
    """Where the tag's centre is in the view, (right, up) mm from the side's middle."""
    r, v, _ = view_axes(face)
    x, y = tag_axes(face, up)
    disp = offset_mm[0] * x + offset_mm[1] * y
    return float(np.dot(disp, r)), float(np.dot(disp, v))


def offset_for(face, up, at_mm):
    """The tag's offset (right, up) for its centre at `at_mm` in the view."""
    r, v, _ = view_axes(face)
    x, y = tag_axes(face, up)
    disp = at_mm[0] * r + at_mm[1] * v
    return float(np.dot(disp, x)), float(np.dot(disp, y))


def top_direction(face, up):
    """Which way the tag's printed top points in the view, (right, up), unit."""
    r, v, _ = view_axes(face)
    y = vec(up)
    return float(np.dot(y, r)), float(np.dot(y, v))


def clockwise(face, up):
    """The turn a quarter clockwise from `up`, as seen in the view."""
    dx, dy = top_direction(face, up)
    want = (dy, -dx)                       # (right, up) turned clockwise
    for other in placement.ups(face):
        if np.allclose(top_direction(face, other), want):
            return other
    return up


def snap(value):
    return round(value / SNAP_MM) * SNAP_MM


class FaceView(QWidget):
    """The model seen straight on from one side, and the tag's square on it."""

    moved = pyqtSignal()

    def __init__(self, triangles, size_mm, centre_mm, tag_mm, parent=None):
        super().__init__(parent)
        self.setObjectName('tagPlacerView')
        self.setMinimumSize(*VIEW_SIZE)
        self.setMouseTracking(False)
        tris = np.asarray(triangles, dtype=float).reshape(-1, 3, 3)
        if len(tris) > MAX_TRIANGLES:
            tris = tris[::int(math.ceil(len(tris) / MAX_TRIANGLES))]
        self._tris = tris - np.asarray(centre_mm, dtype=float)
        self.size_mm = tuple(float(s) for s in size_mm)
        self.tag_mm = float(tag_mm)
        self.face, self.up, self.offset = 'top', placement.DEFAULT_UP['top'], (0.0, 0.0)
        self._picture = None              # (face, width, height, QImage)
        self._grab = None                 # mm from the square's centre to the press

    # --- what it shows ---------------------------------------------------------

    def set_tag(self, face, up, offset_mm) -> None:
        if face != self.face:
            self._picture = None
        self.face, self.up = face, up
        self.offset = (float(offset_mm[0]), float(offset_mm[1]))
        self.update()

    def face_mm(self):
        """(width, height) of the side in view, mm."""
        r, v, _ = view_axes(self.face)
        return extent(self.size_mm, r), extent(self.size_mm, v)

    def scale(self) -> float:
        """Pixels per mm, the side as large as fits."""
        w, h = self.face_mm()
        return min((self.width() - 2 * PAD_PX) / max(w, 1e-6),
                   (self.height() - 2 * PAD_PX) / max(h, 1e-6))

    def to_pixels(self, at_mm) -> QPointF:
        s = self.scale()
        return QPointF(self.width() / 2.0 + at_mm[0] * s, self.height() / 2.0 - at_mm[1] * s)

    def to_mm(self, point):
        s = self.scale()
        return ((point.x() - self.width() / 2.0) / s, (self.height() / 2.0 - point.y()) / s)

    def centre(self):
        """The tag's centre in the view, mm from the side's middle."""
        return drawn_at(self.face, self.up, self.offset)

    def place_at(self, at_mm) -> None:
        """Put the tag's centre at `at_mm` in the view: held on the side, snapped."""
        w, h = self.face_mm()
        x = snap(max(-w / 2.0, min(w / 2.0, at_mm[0])))
        y = snap(max(-h / 2.0, min(h / 2.0, at_mm[1])))
        right, up = offset_for(self.face, self.up, (x, y))
        self.offset = (snap(right) + 0.0, snap(up) + 0.0)
        self.update()
        self.moved.emit()

    def square(self) -> QRectF:
        """The printed square, in pixels."""
        c = self.to_pixels(self.centre())
        half = self.tag_mm * self.scale() / 2.0
        return QRectF(c.x() - half, c.y() - half, 2 * half, 2 * half)

    # --- the mouse -------------------------------------------------------------

    def mousePressEvent(self, event):  # noqa: N802 - Qt's name
        if event.button() != Qt.LeftButton:
            return
        at = self.to_mm(event.pos())
        cx, cy = self.centre()
        margin = self.tag_mm * MARGIN_SHARE / 2.0
        if abs(at[0] - cx) <= margin and abs(at[1] - cy) <= margin:
            self._grab = (at[0] - cx, at[1] - cy)
        else:
            self._grab = (0.0, 0.0)       # a press off it brings it there
            self.place_at(at)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt's name
        if self._grab is None:
            return
        at = self.to_mm(event.pos())
        self.place_at((at[0] - self._grab[0], at[1] - self._grab[1]))

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt's name
        self._grab = None

    # --- drawing ---------------------------------------------------------------

    def _model_picture(self) -> QImage:
        key = (self.face, self.width(), self.height())
        if self._picture is not None and self._picture[:3] == key:
            return self._picture[3]
        image = QImage(self.width(), self.height(), QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        if len(self._tris):
            r, v, out = view_axes(self.face)
            xs, ys, depth = self._tris @ r, self._tris @ v, self._tris @ out
            edges = np.cross(self._tris[:, 1] - self._tris[:, 0], self._tris[:, 2] - self._tris[:, 0])
            lengths = np.linalg.norm(edges, axis=1)
            facing = np.abs(edges @ out) / np.where(lengths > 0, lengths, 1.0)
            mean = depth.mean(axis=1)
            near = (mean - mean.min()) / max(float(np.ptp(mean)), 1e-9)
            light_share = FACING_SHARE * facing + (1.0 - FACING_SHARE) * near
            dark, light = QColor(PALETTE['panel_light']), QColor(PALETTE['muted'])
            painter = QPainter(image)
            painter.setRenderHint(QPainter.Antialiasing)
            s, w2, h2 = self.scale(), self.width() / 2.0, self.height() / 2.0
            for i in np.argsort(mean):
                f = float(light_share[i])
                shade = QColor(int(dark.red() + (light.red() - dark.red()) * f),
                               int(dark.green() + (light.green() - dark.green()) * f),
                               int(dark.blue() + (light.blue() - dark.blue()) * f))
                painter.setBrush(shade)
                painter.setPen(QPen(shade, 1))     # over the seams between triangles
                painter.drawPolygon(QPolygonF([QPointF(w2 + xs[i, k] * s, h2 - ys[i, k] * s)
                                               for k in range(3)]))
            painter.end()
        self._picture = key + (image,)
        return image

    def paintEvent(self, event):  # noqa: N802 - Qt's name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(PALETTE['bg_deep']))
        painter.drawImage(0, 0, self._model_picture())
        w, h = self.face_mm()
        corner = self.to_pixels((-w / 2.0, h / 2.0))
        s = self.scale()
        edge = QPen(QColor(PALETTE['accent']), 1, Qt.DashLine)
        painter.setPen(edge)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(corner.x(), corner.y(), w * s, h * s))

        square = self.square()
        c = square.center()
        dx, dy = top_direction(self.face, self.up)
        painter.save()
        painter.translate(c)
        painter.rotate(math.degrees(math.atan2(dx, dy)))   # 0 with its top up the screen
        half = square.width() / 2.0
        margin = half * MARGIN_SHARE
        painter.setPen(QPen(QColor(PALETTE['text']), 1, Qt.DashLine))
        painter.drawRect(QRectF(-margin, -margin, 2 * margin, 2 * margin))
        tag = QColor(PALETTE['warn'])
        tag.setAlpha(150)
        painter.setPen(QPen(QColor(PALETTE['warn']), 2))
        painter.setBrush(QBrush(tag))
        painter.drawRect(QRectF(-half, -half, 2 * half, 2 * half))
        painter.setBrush(QBrush(QColor(PALETTE['text'])))
        painter.setPen(Qt.NoPen)
        tip = max(6.0, half * 0.45)
        painter.drawPolygon(QPolygonF([QPointF(0, -half + 2), QPointF(-tip * 0.6, -half + 2 + tip),
                                       QPointF(tip * 0.6, -half + 2 + tip)]))
        painter.restore()
        painter.end()


class TagPlacer(QWidget):
    """The sides to choose from, the view, TURN and CENTRE IT, and where it is in words."""

    changed = pyqtSignal()

    def __init__(self, triangles, size_mm, centre_mm, tag_mm, start=None, parent=None):
        super().__init__(parent)
        self.view = FaceView(triangles, size_mm, centre_mm, tag_mm)
        self.view.moved.connect(self._moved)
        self.face_buttons = {}
        sides = QHBoxLayout()
        for face in FACE_ORDER:
            b = QPushButton(face.upper())
            b.setObjectName('waypointsEdit')
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, f=face: self.choose_face(f))
            self.face_buttons[face] = b
            sides.addWidget(b)
        caption = QLabel(SIDE_CAPTION)
        caption.setObjectName('editorCaption')
        hint = QLabel(HINT)
        hint.setObjectName('editorCaption')
        hint.setWordWrap(True)
        self.turn_button = QPushButton(TURN_TEXT)
        self.turn_button.setObjectName('waypointsEdit')
        self.turn_button.clicked.connect(self.turn)
        self.centre_button = QPushButton(CENTRE_TEXT)
        self.centre_button.setObjectName('waypointsEdit')
        self.centre_button.clicked.connect(self.centre)
        self.where_label = QLabel('')
        self.where_label.setObjectName('editorCaption')
        tools = QHBoxLayout()
        tools.addWidget(self.turn_button)
        tools.addWidget(self.centre_button)
        tools.addWidget(self.where_label, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(caption)
        layout.addLayout(sides)
        layout.addWidget(self.view, 1)
        layout.addWidget(hint)
        layout.addLayout(tools)
        start = start or placement.Placement('top')
        self.set_placement(start)

    def placement(self):
        """The face, the tag's turn and its offset, as placement.py has them."""
        return placement.Placement(self.view.face, self.view.up, self.view.offset)

    def set_placement(self, placed) -> None:
        up = placed.up_face
        self.view.set_tag(placed.face, up, placed.offset_mm)
        self._draw()

    def choose_face(self, face) -> None:
        """Another side: the tag starts in its middle, the usual way up."""
        self.view.set_tag(face, placement.DEFAULT_UP[face], (0.0, 0.0))
        self._draw()

    def turn(self) -> None:
        """A quarter clockwise, about where the square is on the screen."""
        at = self.view.centre()
        self.view.set_tag(self.view.face, clockwise(self.view.face, self.view.up), (0.0, 0.0))
        self.view.place_at(at)

    def centre(self) -> None:
        self.view.place_at((0.0, 0.0))

    def where_words(self) -> str:
        right, up = self.view.centre()
        if right == 0.0 and up == 0.0:
            return CENTRED_TEXT.format(face=self.view.face)
        return OFFSET_WORDS.format(right=abs(right), rl='right' if right >= 0 else 'left',
                                   up=abs(up), ud='up' if up >= 0 else 'down',
                                   face=self.view.face)

    def _moved(self) -> None:
        self._draw()

    def _draw(self) -> None:
        for face, b in self.face_buttons.items():
            b.setChecked(face == self.view.face)
        self.where_label.setText(self.where_words())
        self.changed.emit()


class TagPlacerDialog(QDialog):
    """TagPlacer with OK and Cancel, for the editor's PLACE THE TAG ON THE MODEL..."""

    def __init__(self, name, model_path, units, tag_mm, start, parent=None):
        super().__init__(parent)
        self.setWindowTitle(WINDOW_TITLE.format(name=name or 'it'))
        tris = shape.triangles(model_path, units)
        lows, highs = shape.bounds(model_path)
        scale = shape.UNITS_MM[units]
        size = tuple((hi - lo) * scale for lo, hi in zip(lows, highs))
        centre = tuple((hi + lo) / 2.0 * scale for lo, hi in zip(lows, highs))
        self.placer = TagPlacer(tris, size, centre, tag_mm, start)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        if not tris:
            layout.addWidget(QLabel(NO_MODEL_TEXT))
        layout.addWidget(self.placer, 1)
        layout.addWidget(buttons)


def ask(parent, name, model_path, units, tag_mm, start):
    """Open the window; return the placement chosen, or None if cancelled."""
    dialog = TagPlacerDialog(name, model_path, units, tag_mm, start, parent)
    if dialog.exec_() != QDialog.Accepted:
        return None
    return dialog.placer.placement()
