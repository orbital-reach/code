"""SCREEN MODE on the screen (D-079): the panel's pointer, its ring, its presses.

Panel switch 6 off (on until 2026-12-02: panel.yaml's wiring.flipped), the
arm is frozen and the panel drives the station's own
windows. `control/screen_nav.py` decides where a jump lands and how things
move; this draws the pointer and the ring and does the presses, as Qt mouse
and wheel events sent to the station's own widgets. **Only the station's
windows**, and the boxes they put up: not RViz's 3D view (a window of
another program, adopted into ours, which Qt's events do not reach and our
drawing does not cover), and not other programs. The game gets the panel
another way (`lander/`).

**One pointer, two ways to move it.** The pointer stick moves it freely;
the jump stick snaps it to the middle of the next box. Either way **the
ring is on what the press button will press**: the box under the pointer.
So a press always lands where the child is looking.

**Where the ring starts.** When SCREEN MODE comes on, when a press or
Back changes the page, and when a box opens or closes, the ring goes to the
page's main button (`START_NAMES`: CHOOSE A MISSION, START MISSION, NEXT);
else, on a page with a list, to its chosen row or its first (the mission
list: the ring first landed on BACK there, and a second press went
straight back); else to the box nearest the pointer, where the child was
looking, never BACK if anything else is there. After a page change, only
the boxes that page brought count, and of them those where the old page
was (the same stack of pages): otherwise the ARM VIEW drawer's tab, which
comes out with the mission list, took the ring from an empty list.

While a box (a QMessageBox, the PIN) is up, only its buttons can be jumped
to, as only they can be pressed. **So also while the station's one box that
is not modal is up**, "The arm is still standing" (ui/startup_link.py),
which switch 1 or 2 puts up: a window of its own over the page, its buttons
were within reach but the ring was drawn on the page under it, where nobody
could see it, and Back could not shut it (the user, 2026-12-01: "i couldnt
highlight a certain force off box"). Its WAIT shuts it, and the page is
there again.

**Back** shuts a box (ESC: its No or Cancel), else presses the page's BACK
(`BACK_NAMES`). With nothing to go back to the ring gives a small bump, as
it does when a jump has nowhere to go: something always answers a push.

**Not jumped to** (`SKIP_NAMES`, and whatever `skip_inside` holds, which
the station sets to CONTROLS): grown-ups' controls, and the arm's own,
which do nothing while SCREEN MODE holds the arm frozen. The pointer still
reaches them, as a mouse does.

Nothing here blinks: the ring is steady. Only small areas are redrawn as
the pointer moves, never the whole window, which the cameras keep busy.

**Drawn only where it draws** (2026-12-01, control-panel.md s14). Each
window's overlay has a mask: the ring's band, the pointer and the banner,
with their edges, and nothing else. The Operations window holds RViz's
window, so Qt builds it of native X windows, and an overlay laid over
native siblings is made native too. There, until the mask, a see-through
overlay was a 32-bit X window the size of the page: on the real screen it
took every mouse click on the page, and showed no ring and no banner,
while offscreen, where Qt's own hit-testing is all there is, every test
passed. A masked native window is there only inside its mask, so X sends
every other click to the page. Over the cameras window, which has no
native children, the overlay is a plain widget and the mask only clips.
"""

from dataclasses import dataclass
import time

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PyQt5.QtGui import (QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen,
                         QPolygonF, QRegion, QWheelEvent)
from PyQt5.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea,
                             QApplication, QListView, QMessageBox, QScrollArea, QSlider,
                             QStackedWidget,
                             QTabBar, QWidget)

from arm_station.control import screen_nav as sn
from arm_station.control.gamepad import ScreenState

# The page's main button, where the ring starts.
START_NAMES = ('welcomeChooseButton', 'missionGoButton')
# What Back presses when no box is up.
BACK_NAMES = ('missionBackButton',)
# Grown-ups' controls: never jumped to (Options asks the PIN; "show hidden").
SKIP_NAMES = ('missionOptions', 'missionHidden')
# What a jump can land on: buttons, sliders, each tab of a tab bar, and each
# row of a list (the mission list is one: its missions are rows, not
# buttons, and the first try of this could not reach them). Combo boxes
# are left out: their lists open as popups, and no student page has one.
PRESSABLE = (QAbstractButton, QSlider, QTabBar, QAbstractItemView)

TICK_MS = 16
# The ring: yellow, which no part of the station's blue theme uses, with a
# dark edge so it shows on light pictures too.
RING_COLOUR = QColor('#ffd400')
RING_EDGE = QColor(0, 0, 0, 170)
RING_WIDTH = 5
RING_PAD = 5
RING_RADIUS = 10
# A push with nowhere to go: the ring leans that way and back.
BUMP_S = 0.18
BUMP_PX = 10
POINTER_SIZE = 34
# How far an overlay's mask reaches past the middle of the ring's line: half
# its edge pen (RING_WIDTH + 4) and a pixel or two of antialiasing.
SHAPE_MARGIN = (RING_WIDTH + 4) // 2 + 2
# A page with nothing to press (the splash, say) is looked at again this
# often, so the ring is on the main button as soon as there is one.
RETRY_S = 0.25
# After the page changes, or a box opens or shuts, the ring waits this long
# for the new page to be laid out: placed at once, it finds buttons of no
# size, and lands on the wrong one (seen in test_screen_pointer.py).
SETTLE_S = 0.1
BANNER_TEXT = 'SCREEN MODE  -  the arm is frozen'
# A wheel notch, in Qt's eighths of a degree.
NOTCH = 120


@dataclass(frozen=True)
class Target:
    """A box the ring can be on: a widget, or one part of it, a tab of a tab
    bar or a row of a list."""

    widget: QWidget
    part: int | None = None

    def alive(self) -> bool:
        return not sip.isdeleted(self.widget)

    def is_row(self) -> bool:
        return self.part is not None and isinstance(self.widget, QAbstractItemView)

    def model_index(self):
        view = self.widget
        return view.model().index(self.part, 0, view.rootIndex())

    def parts(self) -> int:
        """How many parts the widget has now: tabs, or rows."""
        if isinstance(self.widget, QTabBar):
            return self.widget.count()
        model = self.widget.model()
        return 0 if model is None else model.rowCount(self.widget.rootIndex())

    def box(self) -> sn.Box:
        if self.part is None:
            rect = self.widget.rect()
            top_left = self.widget.mapToGlobal(rect.topLeft())
        elif self.is_row():
            rect = self.widget.visualRect(self.model_index())
            top_left = self.widget.viewport().mapToGlobal(rect.topLeft())
        else:
            rect = self.widget.tabRect(self.part)
            top_left = self.widget.mapToGlobal(rect.topLeft())
        return sn.Box(top_left.x(), top_left.y(), rect.width(), rect.height())

    def receiver(self) -> QWidget:
        """Where a press on it goes: a list takes its mouse on its viewport."""
        if isinstance(self.widget, QAbstractScrollArea):
            return self.widget.viewport()
        return self.widget


def on_screen(widget) -> QRect:
    """The part of `widget` its parents leave on screen, in screen pixels.
    (Not visibleRegion(): that is empty for a widget its children cover,
    a scroll area's viewport for one.)"""
    rect = QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())
    parent = widget.parentWidget()
    while parent is not None:
        rect = rect.intersected(QRect(parent.mapToGlobal(QPoint(0, 0)), parent.size()))
        parent = parent.parentWidget()
    return rect


def _arrow(tip: QPointF, size: float) -> QPolygonF:
    s = size / 34.0
    points = [(0, 0), (0, 26), (7, 20), (12, 31), (17, 29), (12, 18), (21, 18)]
    return QPolygonF([QPointF(tip.x() + x * s, tip.y() + y * s) for x, y in points])


def _rounded(rect: QRect, radius: float) -> QRegion:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    return QRegion(path.toFillPolygon().toPolygon())


class _Overlay(QWidget):
    """Drawn over one window: the ring and the pointer where they fall on it.
    Never takes a mouse event, so a real mouse works through it: in Qt by
    WA_TransparentForMouseEvents, and on the screen by its mask (the module's
    "Drawn only where it draws")."""

    def __init__(self, window, owner):
        super().__init__(window)
        self.owner = owner
        self.setObjectName('screenModeOverlay')
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        # Not WA_TranslucentBackground: made native, over the Operations
        # window's native page, that made it a 32-bit X window showing none
        # of what it drew (the module's "Drawn only where it draws").
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(window.rect())
        self._shape = None
        window.installEventFilter(self)

    def shape(self) -> QRegion:
        """Where this draws, in its own pixels: the ring's band, the pointer
        and the banner, each with its edge."""
        region = QRegion()
        ring = self.owner.ring_rect()
        if ring is not None:
            rect = QRect(self.mapFromGlobal(ring.topLeft()), ring.size())
            m = SHAPE_MARGIN
            region = _rounded(rect.adjusted(-m, -m, m, m), RING_RADIUS + m).subtracted(
                _rounded(rect.adjusted(m, m, -m, -m), max(0, RING_RADIUS - m)))
        tip = QPointF(self.mapFromGlobal(self.owner.pointer_point()))
        arrow = _arrow(tip, POINTER_SIZE).boundingRect().toAlignedRect()
        region = region.united(QRegion(arrow.adjusted(-3, -3, 3, 3)))
        if self.owner.banner_on(self):
            region = region.united(QRegion(self.banner_rect()))
        return region

    def update_shape(self) -> None:
        """Mask this to `shape()`, when that has changed."""
        region = self.shape()
        if region.isEmpty():
            # An empty mask is no mask, the whole window: one pixel instead.
            region = QRegion(0, 0, 1, 1)
        if region != self._shape:
            self._shape = region
            self.setMask(region)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt's name
        if obj is self.parent():
            if event.type() == QEvent.Resize:
                self.setGeometry(obj.rect())
                self.update_shape()
            elif event.type() == QEvent.ChildAdded and self.isVisible():
                QTimer.singleShot(0, self._raise)
        return False

    def _raise(self):
        if not sip.isdeleted(self):
            self.raise_()

    def paintEvent(self, event):  # noqa: N802 - Qt's name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        ring = self.owner.ring_rect()
        if ring is not None:
            rect = QRect(self.mapFromGlobal(ring.topLeft()), ring.size())
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(RING_EDGE, RING_WIDTH + 4))
            painter.drawRoundedRect(rect, RING_RADIUS, RING_RADIUS)
            painter.setPen(QPen(RING_COLOUR, RING_WIDTH))
            painter.drawRoundedRect(rect, RING_RADIUS, RING_RADIUS)
        tip = self.mapFromGlobal(self.owner.pointer_point())
        painter.setPen(QPen(QColor('black'), 2))
        painter.setBrush(QColor('white'))
        painter.drawPolygon(_arrow(QPointF(tip), POINTER_SIZE))
        if self.owner.banner_on(self):
            self._banner(painter)
        painter.end()

    def banner_rect(self) -> QRect:
        width = min(self.width() - 20, 460)
        return QRect((self.width() - width) // 2, self.height() - 52, width, 40)

    def _banner(self, painter):
        rect = self.banner_rect()
        painter.setPen(QPen(RING_COLOUR, 2))
        painter.setBrush(QColor(5, 7, 15, 220))
        painter.drawRoundedRect(rect, 10, 10)
        font = QFont(painter.font())
        font.setBold(True)
        font.setPointSize(13)
        painter.setFont(font)
        painter.setPen(RING_COLOUR)
        painter.drawText(rect, Qt.AlignCenter, BANNER_TEXT)


class ScreenPointer(QObject):
    """SCREEN MODE's pointer and ring over the station's windows.

    `feed` it the panel's ScreenState on each message; it moves things on
    its own timer while active. `clock` and `tick(now)` let a test run it
    without the timer.
    """

    def __init__(self, windows, skip_inside=(), clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._windows = list(windows)
        self._skip_inside = list(skip_inside)
        self._clock = clock
        self.active = False
        self.paused = False
        self._x, self._y = 0.0, 0.0
        self._placed = False
        self._state = ScreenState()
        self._ring = None
        self._scope = None
        self._pressed = None
        self._bump = None          # (dx, dy, until)
        self._last_tick = None
        self._start_pending = False
        self._retry_at = 0.0
        # After a press or Back: the boxes before it, the stack of pages the
        # ringed box was in, and when to look again.
        self._before = None
        self._stack = None
        self._page_check_at = None
        self._motion = sn.PointerMotion()
        self._jumper = sn.Repeater(sn.JUMP_SETTLE_S, sn.JUMP_DELAY_S, sn.JUMP_EVERY_S)
        self._scroller = sn.Repeater(sn.SCROLL_SETTLE_S, sn.SCROLL_DELAY_S, sn.SCROLL_EVERY_S)
        self._overlays = {}
        self._drawn = QRect()
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    # --- switched on and off -------------------------------------------------

    def set_active(self, on: bool) -> None:
        """SCREEN MODE on or off."""
        on = bool(on)
        if on == self.active:
            return
        self.active = on
        self._state = ScreenState()
        self._motion = sn.PointerMotion()
        if on:
            self._scope = self._find_scope()
            self._start_ring()
            if not self.paused:
                self._timer.start()
        else:
            self._cancel_press()
            self._ring = None
            self._timer.stop()
        self._show_overlays()

    def set_paused(self, on: bool) -> None:
        """The game has the panel: nothing drawn, nothing pressed."""
        on = bool(on)
        if on == self.paused:
            return
        self.paused = on
        if on:
            self._cancel_press()
            self._timer.stop()
        elif self.active:
            self._scope = self._find_scope()
            self._start_ring()
            self._timer.start()
        self._show_overlays()

    @property
    def live(self) -> bool:
        return self.active and not self.paused

    # --- the panel ---------------------------------------------------------------

    def feed(self, state: ScreenState) -> None:
        """The panel's SCREEN MODE controls, one message."""
        before, self._state = self._state, state
        if not self.live:
            return
        if state.click and not before.click:
            self._press()
        elif before.click and not state.click:
            self._release()
        if state.back:
            self._back()

    def tick(self, now=None) -> None:
        if not self.live:
            return
        now = self._clock() if now is None else now
        dt = 0.0 if self._last_tick is None else min(0.1, now - self._last_tick)
        self._last_tick = now
        scope = self._find_scope()
        if scope is not self._scope:
            self._scope = scope
            self._show_overlays()
            self._restart_after(now)
        elif self._ring is not None and not self._usable(self._ring):
            if self._page_check_at is not None:
                # Gone with a press or Back: the page check, due in a moment,
                # knows which boxes the new page brought. Restarted blind
                # here instead, the ring landed by chance (a flaky test).
                self._ring = None
            else:
                self._restart_after(now)
        if self._page_check_at is not None:
            if now >= self._page_check_at:
                self._page_check()
        elif self._start_pending and now >= self._retry_at:
            self._retry_at = now + RETRY_S
            self._start_ring()

        dx, dy = self._motion.step(*self._state.pointer, dt)
        if dx or dy:
            # Moved by hand: the ring is what the pointer is on, now.
            self._start_pending = False
            self._move_to(self._x + dx, self._y + dy)
            if self._pressed is not None:
                self._send_mouse(self._pressed, QEvent.MouseMove, Qt.LeftButton)
            else:
                self._hover()

        step = self._jumper.feed(sn.screen_direction(*self._state.jump), now)
        if step is not None:
            self._jump(step, now)
        step = self._scroller.feed(sn.screen_direction(*self._state.scroll), now)
        if step is not None:
            self._scroll(step)
        if self._bump is not None and now >= self._bump[2]:
            self._bump = None
        self._redraw()

    # --- what the overlays draw ------------------------------------------------------

    def pointer_point(self) -> QPoint:
        return QPoint(round(self._x), round(self._y))

    def ring_rect(self):
        """The ring, in screen pixels, or None."""
        if self._ring is None or not self._ring.alive():
            return None
        box = self._ring.box()
        rect = QRect(int(box.left), int(box.top), int(box.width), int(box.height))
        rect = rect.adjusted(-RING_PAD, -RING_PAD, RING_PAD, RING_PAD)
        if self._bump is not None:
            rect.translate(self._bump[0] * BUMP_PX, self._bump[1] * BUMP_PX)
        return rect

    def banner_on(self, overlay) -> bool:
        """The banner goes on each of the station's windows, not on boxes."""
        return overlay.parent() in self._windows

    @property
    def ring_widget(self):
        return None if self._ring is None else self._ring.widget

    @property
    def ring_part(self):
        """The ringed tab or row, or None for a whole widget."""
        return None if self._ring is None else self._ring.part

    # --- the boxes ---------------------------------------------------------------------

    def targets(self) -> list:
        """Every box a jump can land on, in the scope a child can press in."""
        found = []
        for root in self._roots():
            for widget in [root, *root.findChildren(QWidget)]:
                if not isinstance(widget, PRESSABLE) or isinstance(widget.parent(), QTabBar):
                    continue
                if not self._shown(widget) or self._skipped(widget):
                    continue
                if isinstance(widget, QTabBar):
                    found.extend(Target(widget, i) for i in range(widget.count())
                                 if widget.isTabEnabled(i) and widget.isTabVisible(i))
                elif isinstance(widget, QAbstractItemView):
                    found.extend(self._rows(widget))
                else:
                    found.append(Target(widget))
        return found

    @staticmethod
    def _rows(view) -> list:
        model = view.model()
        if model is None:
            return []
        rows = []
        for row in range(model.rowCount(view.rootIndex())):
            if isinstance(view, QListView) and view.isRowHidden(row):
                continue
            index = model.index(row, 0, view.rootIndex())
            if model.flags(index) & Qt.ItemIsEnabled:
                rows.append(Target(view, row))
        return rows

    def _roots(self) -> list:
        if self._scope is not None and not sip.isdeleted(self._scope):
            return [self._scope]
        return [w for w in self._windows if not sip.isdeleted(w) and w.isVisible()]

    def _find_scope(self):
        popup = QApplication.activePopupWidget()
        if popup is not None:
            return popup
        modal = QApplication.activeModalWidget()
        if modal is not None:
            return modal
        return self._loose_box()

    def _loose_box(self):
        """The newest box the station's windows have up that is not modal
        (the standing arm's), or None."""
        found = None
        for window in self._windows:
            if sip.isdeleted(window):
                continue
            for box in window.findChildren(QMessageBox):
                if (not sip.isdeleted(box) and box.isWindow() and box.isVisible()
                        and not box.isModal()):
                    found = box
        return found

    def _shown(self, widget) -> bool:
        if not (widget.isVisible() and widget.isEnabled() and widget.window().isVisible()):
            return False
        if not on_screen(widget).isEmpty():
            return True
        # Scrolled out of view in a list that can be scrolled: still there.
        parent = widget.parentWidget()
        while parent is not None:
            area = parent.parentWidget()
            if isinstance(area, QScrollArea) and area.viewport() is parent:
                return not on_screen(parent).isEmpty()
            parent = area
        return False

    def _skipped(self, widget) -> bool:
        if widget.objectName() in SKIP_NAMES or widget.property('screenSkip'):
            return True
        return any(not sip.isdeleted(c) and (c is widget or c.isAncestorOf(widget))
                   for c in self._skip_inside)

    def _usable(self, target) -> bool:
        if not target.alive():
            return False
        widget = target.widget
        if not self._shown(widget) or self._skipped(widget):
            return False
        if target.part is not None and target.part >= target.parts():
            return False
        return all(r.isAncestorOf(widget) or r is widget for r in self._roots()[:1]) \
            if self._scope is not None else True

    def _index(self, targets):
        if self._ring is None:
            return None
        for i, t in enumerate(targets):
            if t.widget is self._ring.widget and t.part == self._ring.part:
                return i
        return None

    # --- moving the ring and the pointer --------------------------------------------------

    @staticmethod
    def _key(target):
        return (id(target.widget), target.part)

    def _watch_page(self) -> None:
        """A press or Back may change the page: look again once it settles."""
        self._before = {self._key(t) for t in self.targets()}
        self._stack = None
        widget = self._ring.widget if self._ring is not None and self._ring.alive() else None
        while widget is not None and not isinstance(widget, QStackedWidget):
            widget = widget.parentWidget()
        self._stack = widget
        self._page_check_at = self._clock() + SETTLE_S

    def _page_check(self) -> None:
        before, self._before, self._page_check_at = self._before, None, None
        if before is None:
            return
        after = {self._key(t) for t in self.targets()}
        if after != before:
            self._start_ring(among=after - before, within=self._stack)
        elif self._ring is None:
            self._start_ring()

    def _restart_after(self, now) -> None:
        self._ring = None
        self._start_pending = True
        self._retry_at = now + SETTLE_S

    def _start_ring(self, among=None, within=None) -> None:
        targets = self.targets()
        boxes = [t.box() for t in targets]
        preferred = [i for i, t in enumerate(targets)
                     if t.part is None and t.widget.objectName() in START_NAMES]
        near = (self._x, self._y) if self._placed else None
        if not preferred and targets:
            preferred = [self._landing(targets, boxes, among, near, within)]
        i = sn.first_box(boxes, preferred, near=near)
        self._start_pending = i is None
        if i is None:
            self._ring = None
            if not self._placed:
                roots = self._roots()
                if roots:
                    centre = roots[0].mapToGlobal(roots[0].rect().center())
                    self._move_to(centre.x(), centre.y())
            return
        self._put_ring(targets[i])

    def _landing(self, targets, boxes, among, near, within=None) -> int:
        """Where the ring lands on a page with no main button."""
        pool = [i for i, t in enumerate(targets) if among and self._key(t) in among]
        if within is not None and not sip.isdeleted(within):
            pool = [i for i in pool if within.isAncestorOf(targets[i].widget)] or pool
        pool = pool or list(range(len(targets)))
        rows = [i for i in pool if targets[i].is_row()]
        if rows:
            view = targets[rows[0]].widget
            current = view.currentIndex().row()
            mine = [i for i in rows if targets[i].widget is view]
            for i in mine:
                if targets[i].part == current:
                    return i
            return min(mine, key=lambda i: targets[i].part)
        forward = [i for i in pool if targets[i].widget.objectName() not in BACK_NAMES]
        pool = forward or pool
        return pool[sn.first_box([boxes[i] for i in pool], near=near)]

    def _put_ring(self, target) -> None:
        self._ring = target
        if target.is_row():
            target.widget.scrollTo(target.model_index())
        elif target.part is None:
            self._ensure_visible(target.widget)
        box = target.box()
        self._move_to(box.cx, box.cy)

    def _jump(self, direction, now) -> None:
        targets = self.targets()
        boxes = [t.box() for t in targets]
        i = sn.jump(boxes, self._index(targets), direction, point=(self._x, self._y))
        if i is None:
            self._bump = (direction[0], direction[1], now + sn.JUMP_SETTLE_S + BUMP_S)
            return
        self._put_ring(targets[i])

    def _hover(self) -> None:
        """The ring on the box under the pointer, or none."""
        found = self._target_at(self.pointer_point())
        self._ring = found

    def _target_at(self, point):
        widget, _ = self._widget_at(point)
        while widget is not None and not isinstance(widget, PRESSABLE):
            widget = widget.parentWidget()
        if widget is None or self._skipped(widget) or not self._shown(widget):
            return None
        if isinstance(widget, QTabBar):
            tab = widget.tabAt(widget.mapFromGlobal(point))
            return Target(widget, tab) if tab >= 0 else None
        if isinstance(widget, QAbstractItemView):
            index = widget.indexAt(widget.viewport().mapFromGlobal(point))
            return Target(widget, index.row()) if index.isValid() else None
        return Target(widget)

    def _move_to(self, x, y) -> None:
        bounds = self._bounds()
        if bounds is not None:
            x = min(max(x, bounds.left()), bounds.right())
            y = min(max(y, bounds.top()), bounds.bottom())
        self._x, self._y = float(x), float(y)
        self._placed = True

    def _bounds(self):
        rect = QRect()
        for w in self._roots():
            rect = rect.united(QRect(w.mapToGlobal(QPoint(0, 0)), w.size()))
        return None if rect.isNull() else rect

    def _ensure_visible(self, widget) -> None:
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea) and parent.widget() is not None \
                    and parent.widget().isAncestorOf(widget):
                parent.ensureWidgetVisible(widget, 20, 20)
                return
            parent = parent.parentWidget()

    # --- pressing --------------------------------------------------------------------------

    def _widget_at(self, point):
        """The deepest widget of ours under a screen point, and the window.
        Where two of our windows overlap, the one on top."""
        under = [r for r in self._roots() if r.rect().contains(r.mapFromGlobal(point))]
        if not under:
            return None, None
        top = QApplication.topLevelAt(point)
        if top not in under:
            active = QApplication.activeWindow()
            top = active if active in under else under[-1]
        child = top.childAt(top.mapFromGlobal(point))
        return (child if child is not None else top), top

    def _press(self) -> None:
        point = self.pointer_point()
        if self._ring is not None and self._ring.alive() \
                and self._ring.box().contains(point.x(), point.y()):
            # The ringed box: what the child is looking at.
            self._pressed = self._ring.receiver()
        else:
            widget, _ = self._widget_at(point)
            if widget is None:
                return
            target = widget
            while target is not None and not isinstance(target, PRESSABLE):
                target = target.parentWidget()
            self._pressed = Target(target).receiver() if target is not None else widget
        self._watch_page()
        self._send_mouse(self._pressed, QEvent.MouseButtonPress, Qt.LeftButton)

    def _release(self) -> None:
        widget, self._pressed = self._pressed, None
        if widget is None or sip.isdeleted(widget):
            return
        # The state is set first: a press can open a box whose own event
        # loop runs this object's timer before the release returns.
        self._send_mouse(widget, QEvent.MouseButtonRelease, Qt.NoButton,
                         button=Qt.LeftButton)

    def _cancel_press(self) -> None:
        """Let go of a press without pressing: released far outside it."""
        widget, self._pressed = self._pressed, None
        if widget is None or sip.isdeleted(widget):
            return
        far = QPointF(-100000.0, -100000.0)
        event = QMouseEvent(QEvent.MouseButtonRelease, far, far, far,
                            Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(widget, event)

    def _send_mouse(self, widget, kind, buttons, button=None) -> None:
        point = self.pointer_point()
        local = QPointF(widget.mapFromGlobal(point))
        window = QPointF(widget.window().mapFromGlobal(point))
        if button is None:
            button = Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton
        event = QMouseEvent(kind, local, window, QPointF(point), button, buttons,
                            Qt.NoModifier)
        QApplication.sendEvent(widget, event)

    def _scroll_area(self, direction):
        """What a push scrolls: the scroll area under the pointer, else the
        page's, so a child need not aim first. None if nothing can move."""
        def can_move(area):
            if sip.isdeleted(area) or not area.isVisible() \
                    or on_screen(area.viewport()).isEmpty():
                return False
            dx, dy = direction
            bar = area.horizontalScrollBar() if dx else area.verticalScrollBar()
            step = dx or dy
            return bar.value() < bar.maximum() if step > 0 else bar.value() > bar.minimum()

        widget, _ = self._widget_at(self.pointer_point())
        while widget is not None:
            if isinstance(widget, QAbstractScrollArea) and can_move(widget):
                return widget
            widget = widget.parentWidget()
        for root in self._roots():
            for area in root.findChildren(QAbstractScrollArea):
                if can_move(area) and not self._skipped(area):
                    return area
        return None

    def _scroll(self, direction) -> None:
        area = self._scroll_area(direction)
        if area is None:
            return
        # To the viewport itself: Qt 5 does not pass a wheel event it did
        # not make itself on to a parent, so one sent to a button in a list
        # would scroll nothing.
        viewport = area.viewport()
        point = self.pointer_point()
        local = viewport.mapFromGlobal(point)
        if not viewport.rect().contains(local):
            local = viewport.rect().center()
        dx, dy = direction
        angle = QPoint(-dx * NOTCH, -dy * NOTCH)
        event = QWheelEvent(QPointF(local), QPointF(viewport.mapToGlobal(local)), QPoint(),
                            angle, Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)
        if self._ring is not None and self._ring.part is None:
            # The ring stays on its box as the page moves under it; the
            # pointer goes with it, so a press is still on the ring.
            box = self._ring.box()
            if on_screen(self._ring.widget).isEmpty():
                self._hover()
            else:
                self._move_to(box.cx, box.cy)

    def _back(self) -> None:
        self._watch_page()
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()
            return
        modal = QApplication.activeModalWidget() or self._loose_box()
        if modal is not None:
            # ESC, as a keyboard would: a QMessageBox presses the No or
            # Cancel it works out for itself (escapeButton() is only one the
            # code set), and any other dialog rejects.
            for kind in (QEvent.KeyPress, QEvent.KeyRelease):
                QApplication.sendEvent(modal, QKeyEvent(kind, Qt.Key_Escape, Qt.NoModifier))
            return
        for target in self.targets():
            if target.part is None and target.widget.objectName() in BACK_NAMES:
                target.widget.click()
                return
        self._bump = (0, 0, self._clock() + BUMP_S)

    # --- drawing -----------------------------------------------------------------------------

    def _overlay_windows(self) -> list:
        windows = [w for w in self._windows if not sip.isdeleted(w)]
        if self._scope is not None and self._scope not in windows:
            windows.append(self._scope)
        return windows

    def _show_overlays(self) -> None:
        wanted = self._overlay_windows() if self.live else []
        for window, overlay in list(self._overlays.items()):
            if sip.isdeleted(window) or sip.isdeleted(overlay):
                del self._overlays[window]
            elif window not in wanted:
                overlay.hide()
        for window in wanted:
            overlay = self._overlays.get(window)
            if overlay is None:
                overlay = self._overlays[window] = _Overlay(window, self)
            overlay.setGeometry(window.rect())
            overlay.update_shape()
            overlay.show()
            overlay.raise_()
            overlay.update()
        self._drawn = QRect()

    def _redraw(self) -> None:
        """Redraw where the ring and pointer were and are now, only."""
        now = QRect(self.pointer_point(), self.pointer_point()).adjusted(
            -4, -4, POINTER_SIZE + 4, POINTER_SIZE + 4)
        ring = self.ring_rect()
        if ring is not None:
            pad = RING_WIDTH + 4 + BUMP_PX
            now = now.united(ring.adjusted(-pad, -pad, pad, pad))
        dirty = now.united(self._drawn) if not self._drawn.isNull() else now
        if dirty == self._drawn and now == self._drawn:
            return
        self._drawn = now
        for window, overlay in self._overlays.items():
            if sip.isdeleted(overlay) or not overlay.isVisible():
                continue
            overlay.update_shape()
            overlay.update(QRect(overlay.mapFromGlobal(dirty.topLeft()), dirty.size()))

    def overlay_for(self, window):
        """The overlay drawn over `window`, for tests and pictures."""
        return self._overlays.get(window)
