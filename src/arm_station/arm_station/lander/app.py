"""The Lunar Lander window: a start page with the high scores, and the game.

    python3 -m arm_station.lander      (what PLAY LUNAR LANDER runs - launcher.py)
    ros2 run arm_station lander        (the same, by hand)

Its own process and its own window (D-034); closing the window is how a
player stops. game.py holds the rules and scores.py the board; this file
draws them, reads the keys and the on-screen buttons, and records a score
when a game ends - or when the window is closed in the middle of one, so a
teacher who arrives and closes it does not cost anyone their score.

Everything here runs under QT_QPA_PLATFORM=offscreen (invariant 3): tests
drive both pages with no display, and `GameView.grab()` draws a frame to a
PNG. The pages' widgets are styled from space.qss by objectName, like the
station's. The game itself is painted, so its colours are here.
"""

import math
import os
import random
import signal
import sys

from PyQt5.QtCore import (QElapsedTimer, QEvent, QObject, QPointF, QRectF, QSocketNotifier, Qt,
                          QTimer, pyqtSignal)
from PyQt5.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QPolygonF, QRadialGradient)
from PyQt5.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QSizePolicy,
                             QStackedWidget, QVBoxLayout, QWidget)

from arm_station.lander import game as rules
from arm_station.lander.scores import Board, MAX_NAME, SHOWN, clean_name
from arm_station.ui.theme import load_stylesheet

WINDOW_TITLE = 'Exploration Descent'
WINDOW_SIZE = (1120, 700)

FRAME_MS = 16
# A frame later than this is run as this long: after a stall, the lander
# should not have fallen a screen's height while nobody could see it.
MAX_FRAME_S = 0.05
# GAME OVER stays up this long before the high scores come back, and after
# the first part of it a key or a tap skips the rest.
OVER_HOLD_S = 4.0
OVER_SKIP_S = 1.5

TITLE_TEXT = 'EXPLORATION DESCENT'
TAGLINE_TEXT = 'Fly down gently and land on a glowing pad. Grab the stars on the way!'
SCORES_TITLE = 'HIGH SCORES'
SCORE_HEADINGS = ('', 'NAME', 'SCORE', 'REACHED')
NO_SCORES_TEXT = 'No scores yet - be the first!'
NAME_LABEL = 'Your name'
START_TEXT = 'START'
CLOSE_TEXT = 'CLOSE GAME'
HELP_TEXT = ('Lean: ◀ ▶ or A D     Rocket: ▲ W or SPACE     '
             'Or press the round buttons on the screen')
RESULT_TEMPLATE = 'You scored {score:,} - number {place} on the board!'
RESULT_UNPLACED_TEMPLATE = 'You scored {score:,}.'
PLACE_TEMPLATE = 'Number {place} on the board!'

LEFT_KEYS = frozenset((Qt.Key_Left, Qt.Key_A))
RIGHT_KEYS = frozenset((Qt.Key_Right, Qt.Key_D))
THRUST_KEYS = frozenset((Qt.Key_Up, Qt.Key_W, Qt.Key_Space))

# The on-screen buttons, in world coordinates: centre and radius.
LEFT_BUTTON = 'left'
RIGHT_BUTTON = 'right'
THRUST_BUTTON = 'thrust'
BUTTONS = {
    LEFT_BUTTON: (95.0, 712.0, 54.0),
    RIGHT_BUTTON: (222.0, 712.0, 54.0),
    THRUST_BUTTON: (1172.0, 700.0, 66.0),
}

# --- the look --------------------------------------------------------------

LETTERBOX = '#010208'
TEXT = '#e2e8f0'
MUTED = '#94a3b8'
ACCENT = '#38bdf8'
GOOD = '#4ade80'
WARN = '#fbbf24'
BAD = '#f87171'
STAR_GOLD = '#fde047'

LOOKS = {
    'THE MOON': {'sky': ('#02040b', '#101b38'), 'ground': ('#8d96a8', '#262b36'),
                 'rim': '#d5dceb', 'planet': 'earth'},
    'MARS': {'sky': ('#0b0306', '#40180f'), 'ground': ('#c4623d', '#45170c'),
             'rim': '#f3a982', 'planet': 'moons'},
    'EUROPA': {'sky': ('#01060d', '#0c2a3b'), 'ground': ('#bfe3f0', '#335f73'),
               'rim': '#f3fcff', 'planet': 'jupiter'},
    'TITAN': {'sky': ('#0d0802', '#4c3711'), 'ground': ('#c99c4b', '#523811'),
              'rim': '#f4d58f', 'planet': 'saturn'},
    'IO': {'sky': ('#0a0601', '#33270a'), 'ground': ('#e2c43e', '#6a4a0e'),
           'rim': '#fff2a8', 'planet': 'jupiter'},
}
PAD_COLOURS = {1: GOOD, 2: ACCENT, 5: '#f472b6'}

MAX_PARTICLES = 900


def _colour(value, alpha=None) -> QColor:
    colour = QColor(value)
    if alpha is not None:
        colour.setAlpha(max(0, min(255, int(alpha))))
    return colour


def _pen(colour: QColor, width: float, cap=Qt.RoundCap) -> QPen:
    pen = QPen(colour, width)
    pen.setCapStyle(cap)
    return pen


def _font(pixels: int, bold: bool = True) -> QFont:
    font = QFont('DejaVu Sans')
    font.setPixelSize(int(pixels))
    font.setBold(bold)
    return font


def world_title(name: str) -> str:
    """'THE MOON' as the high-score table says it: 'The Moon'."""
    return name.title()


def reached_text(level: int, world: str) -> str:
    return f'Level {level} · {world_title(world)}' if world else f'Level {level}'


class _Particle:
    __slots__ = ('x', 'y', 'vx', 'vy', 'age', 'life', 'colour', 'size', 'falls')

    def __init__(self, x, y, vx, vy, life, colour, size, falls):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.age, self.life = 0.0, life
        self.colour, self.size, self.falls = colour, size, falls


def draw_lander(painter, x, y, angle, scale=1.0, flame=0.0) -> None:
    """The lander, centred at (x, y), leaning `angle` degrees. `flame` is the
    rocket's length beyond the nozzle; 0 for none."""
    painter.save()
    painter.translate(x, y)
    painter.rotate(angle)
    painter.scale(scale, scale)

    if flame > 0:
        tip = 13.0 + flame
        glow = QLinearGradient(0, 13, 0, tip + 6)
        glow.setColorAt(0.0, _colour('#fb923c', 150))
        glow.setColorAt(1.0, _colour('#fb923c', 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawPolygon(QPolygonF([QPointF(-10, 13), QPointF(10, 13), QPointF(0, tip + 6)]))
        core = QLinearGradient(0, 13, 0, tip)
        core.setColorAt(0.0, _colour('#fffbe6'))
        core.setColorAt(0.35, _colour('#fde047'))
        core.setColorAt(1.0, _colour('#f97316', 0))
        painter.setBrush(core)
        painter.drawPolygon(QPolygonF([QPointF(-6, 13), QPointF(6, 13), QPointF(0, tip)]))

    legs = QPen(_colour('#cbd5e1'), 2.5)
    legs.setCapStyle(Qt.RoundCap)
    painter.setPen(legs)
    painter.drawLine(QPointF(-9, 4), QPointF(-rules.FOOT_X, rules.FOOT_Y))
    painter.drawLine(QPointF(9, 4), QPointF(rules.FOOT_X, rules.FOOT_Y))
    painter.drawLine(QPointF(-12, 9), QPointF(-6, 3))
    painter.drawLine(QPointF(12, 9), QPointF(6, 3))
    feet = QPen(_colour('#e2e8f0'), 3.0)
    feet.setCapStyle(Qt.RoundCap)
    painter.setPen(feet)
    for side in (-1, 1):
        painter.drawLine(QPointF(side * rules.FOOT_X - 4, rules.FOOT_Y),
                         QPointF(side * rules.FOOT_X + 4, rules.FOOT_Y))

    painter.setPen(Qt.NoPen)
    painter.setBrush(_colour('#475569'))
    painter.drawPolygon(QPolygonF([QPointF(-6, 9), QPointF(6, 9),
                                   QPointF(8, 14), QPointF(-8, 14)]))

    foil = QLinearGradient(-14, 0, 14, 0)
    foil.setColorAt(0.0, _colour('#b45309'))
    foil.setColorAt(0.45, _colour('#fcd34d'))
    foil.setColorAt(1.0, _colour('#92400e'))
    painter.setBrush(foil)
    painter.drawRoundedRect(QRectF(-14, -3, 28, 13), 3, 3)

    cabin = QLinearGradient(-12, -22, 12, 0)
    cabin.setColorAt(0.0, _colour('#f8fafc'))
    cabin.setColorAt(1.0, _colour('#8392a8'))
    painter.setBrush(cabin)
    painter.setPen(QPen(_colour('#e2e8f0'), 1.0))
    painter.drawRoundedRect(QRectF(-12, -22, 24, 20), 9, 9)

    glass = QLinearGradient(0, -17, 0, -8)
    glass.setColorAt(0.0, _colour('#7dd3fc'))
    glass.setColorAt(1.0, _colour('#075985'))
    painter.setPen(Qt.NoPen)
    painter.setBrush(glass)
    painter.drawEllipse(QRectF(-6.5, -17, 13, 9))
    painter.setBrush(_colour('#ffffff', 150))
    painter.drawEllipse(QRectF(-4, -15.5, 4, 2.5))

    painter.setPen(QPen(_colour('#cbd5e1'), 1.5))
    painter.drawLine(QPointF(5, -21), QPointF(8, -28))
    painter.setPen(Qt.NoPen)
    painter.setBrush(_colour(BAD))
    painter.drawEllipse(QPointF(8, -28), 2, 2)
    painter.restore()


def _star_polygon(cx, cy, outer, inner, turn) -> QPolygonF:
    points = []
    for i in range(10):
        radius = outer if i % 2 == 0 else inner
        a = math.radians(turn + i * 36 - 90)
        points.append(QPointF(cx + radius * math.cos(a), cy + radius * math.sin(a)))
    return QPolygonF(points)


def _triangle(cx, cy, size, pointing) -> QPolygonF:
    if pointing == 'left':
        return QPolygonF([QPointF(cx - size, cy), QPointF(cx + size * 0.7, cy - size),
                          QPointF(cx + size * 0.7, cy + size)])
    if pointing == 'right':
        return QPolygonF([QPointF(cx + size, cy), QPointF(cx - size * 0.7, cy - size),
                          QPointF(cx - size * 0.7, cy + size)])
    return QPolygonF([QPointF(cx, cy - size), QPointF(cx - size, cy + size * 0.7),
                      QPointF(cx + size, cy + size * 0.7)])


class GameView(QWidget):
    """One game being played: drawn every frame, steered from keys or taps."""

    game_over = pyqtSignal(object)    # the Game, the moment it ends
    finished = pyqtSignal()           # GAME OVER has been shown: back to the scores

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('landerGame')
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_AcceptTouchEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumSize(640, 400)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.game = None
        # Under the GAME OVER line: where the score came on the board. The
        # window fills it in once the score is saved.
        self.over_detail = ''
        self._keys = set()
        self._mouse_buttons = set()
        self._touch_buttons = set()
        # The control panel's, from the station in SCREEN MODE (D-079).
        self._panel_buttons = set()
        self._particles = []
        self._floaters = []          # [x, y, text, age, colour]
        self._flashes = []           # [x, y, age]
        self._scenery = None
        self._scenery_key = None
        self._sky_stars = []
        self._finished_sent = False
        self._fx = random.Random()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._frame)
        self._clock = QElapsedTimer()

    # --- running ---------------------------------------------------------

    def new_game(self, seed=None) -> None:
        self.game = rules.Game(seed)
        self.over_detail = ''
        self._keys.clear()
        self._mouse_buttons.clear()
        self._touch_buttons.clear()
        self._panel_buttons.clear()
        self._particles.clear()
        self._floaters.clear()
        self._flashes.clear()
        self._finished_sent = False
        self._scenery_key = None
        self._clock.start()
        self._timer.start(FRAME_MS)
        self.setFocus()
        self.update()

    def stop(self) -> None:
        self._timer.stop()

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    @property
    def in_progress(self) -> bool:
        """A game has been started and has not reached GAME OVER."""
        return self.game is not None and not self.game.over

    def controls(self) -> tuple:
        """(thrust, tilt) from every key and button held right now."""
        held = self._mouse_buttons | self._touch_buttons | self._panel_buttons
        left = bool(self._keys & LEFT_KEYS) or LEFT_BUTTON in held
        right = bool(self._keys & RIGHT_KEYS) or RIGHT_BUTTON in held
        thrust = bool(self._keys & THRUST_KEYS) or THRUST_BUTTON in held
        return thrust, int(right) - int(left)

    def advance(self, dt: float) -> list:
        """Run the game on by `dt` seconds with the controls held now."""
        if self.game is None:
            return []
        thrust, tilt = self.controls()
        events = self.game.step(dt, thrust, tilt)
        self._effects(dt, events)
        for event in events:
            if event.kind == rules.OVER_EVENT:
                self.game_over.emit(self.game)
        if (self.game.over and self.game.state_time >= OVER_HOLD_S
                and not self._finished_sent):
            self._finish()
        return events

    def _frame(self) -> None:
        dt = min(MAX_FRAME_S, self._clock.restart() / 1000.0)
        self.advance(dt)
        self.update()

    def _finish(self) -> None:
        if not self._finished_sent:
            self._finished_sent = True
            self.stop()
            self.finished.emit()

    def _maybe_skip(self) -> None:
        if self.game is not None and self.game.over and self.game.state_time >= OVER_SKIP_S:
            self._finish()

    def set_panel(self, lean: int, rocket: bool, press: bool = False) -> None:
        """The control panel's lean and rocket, held, from the station (D-079).
        Its focus does not matter: unlike a key, the next line says again.
        A press skips GAME OVER, as a key does."""
        held = set()
        if lean < 0:
            held.add(LEFT_BUTTON)
        elif lean > 0:
            held.add(RIGHT_BUTTON)
        if rocket:
            held.add(THRUST_BUTTON)
        self._panel_buttons = held
        if press:
            self._maybe_skip()

    # --- effects -----------------------------------------------------------

    def _spawn(self, x, y, vx, vy, life, colour, size, falls=True) -> None:
        if len(self._particles) < MAX_PARTICLES:
            self._particles.append(_Particle(x, y, vx, vy, life, colour, size, falls))

    def _effects(self, dt, events) -> None:
        game, fx = self.game, self._fx
        lander = game.lander
        if lander.thrusting:
            rad = math.radians(lander.angle)
            nx, ny = lander.point(rules.NOZZLE)
            for _ in range(3):
                speed = fx.uniform(120, 210)
                spread = math.radians(fx.uniform(-14, 14))
                self._spawn(nx, ny,
                            lander.vx - math.sin(rad + spread) * speed,
                            lander.vy + math.cos(rad + spread) * speed,
                            fx.uniform(0.25, 0.5),
                            fx.choice(('#fde047', '#fb923c', '#f97316', '#fef3c7')),
                            fx.uniform(2.0, 3.6), falls=False)
        for event in events:
            if event.kind == rules.CRASHED_EVENT:
                self._flashes.append([event.x, event.y, 0.0])
                for _ in range(160):
                    a = fx.uniform(0, 2 * math.pi)
                    speed = fx.uniform(30, 280)
                    self._spawn(event.x, event.y, math.cos(a) * speed, math.sin(a) * speed - 60,
                                fx.uniform(0.8, 2.2),
                                fx.choice(('#fde047', '#fb923c', '#f87171', '#e2e8f0', '#64748b')),
                                fx.uniform(1.6, 4.2))
            elif event.kind == rules.LANDED_EVENT:
                for _ in range(40):
                    side = fx.choice((-1, 1))
                    self._spawn(event.x + side * fx.uniform(8, 20), event.y - 2,
                                side * fx.uniform(30, 110), -fx.uniform(5, 40),
                                fx.uniform(0.5, 1.1), '#cbd5e1', fx.uniform(1.5, 3.0))
                self._floaters.append([event.x, event.y - 60, f'+{event.points}', 0.0, GOOD])
            elif event.kind == rules.STAR_EVENT:
                for _ in range(22):
                    a = fx.uniform(0, 2 * math.pi)
                    speed = fx.uniform(40, 150)
                    self._spawn(event.x, event.y, math.cos(a) * speed, math.sin(a) * speed,
                                fx.uniform(0.3, 0.7), STAR_GOLD, fx.uniform(1.5, 3.0), falls=False)
                self._floaters.append([event.x, event.y - 20, f'+{event.points}', 0.0, STAR_GOLD])

        gravity = game.world.gravity
        alive = []
        for p in self._particles:
            p.age += dt
            if p.age >= p.life:
                continue
            if p.falls:
                p.vy += gravity * 2.5 * dt
            p.x += p.vx * dt
            p.y += p.vy * dt
            floor = game.ground_y(p.x)
            if p.y > floor:
                p.y = floor
                p.vy = -abs(p.vy) * 0.3
                p.vx *= 0.6
            alive.append(p)
        self._particles = alive
        for floater in self._floaters:
            floater[1] -= 30 * dt
            floater[3] += dt
        self._floaters = [f for f in self._floaters if f[3] < 1.6]
        for flash in self._flashes:
            flash[2] += dt
        self._flashes = [f for f in self._flashes if f[2] < 0.7]

    # --- where things are on the widget ------------------------------------

    def _transform(self) -> tuple:
        scale = min(self.width() / rules.WIDTH, self.height() / rules.HEIGHT)
        return (scale, (self.width() - rules.WIDTH * scale) / 2,
                (self.height() - rules.HEIGHT * scale) / 2)

    def to_world(self, pos) -> tuple:
        scale, ox, oy = self._transform()
        return ((pos.x() - ox) / scale, (pos.y() - oy) / scale)

    def from_world(self, x, y) -> QPointF:
        scale, ox, oy = self._transform()
        return QPointF(ox + x * scale, oy + y * scale)

    def button_at(self, pos):
        """Which on-screen button is under a widget position, or None."""
        x, y = self.to_world(pos)
        for name, (bx, by, radius) in BUTTONS.items():
            if math.hypot(x - bx, y - by) <= radius * 1.15:
                return name
        return None

    def buttons_under(self, positions) -> set:
        """The on-screen buttons under any of `positions` (fingers, say)."""
        return {button for button in map(self.button_at, positions) if button}

    # --- input -------------------------------------------------------------

    def keyPressEvent(self, event) -> None:
        if event.isAutoRepeat():
            return
        self._keys.add(event.key())
        self._maybe_skip()

    def keyReleaseEvent(self, event) -> None:
        if not event.isAutoRepeat():
            self._keys.discard(event.key())

    def focusOutEvent(self, event) -> None:
        # A key let go while another window had focus never arrives here, and
        # a rocket stuck on is not something a child can fix.
        self._keys.clear()
        self._mouse_buttons.clear()
        super().focusOutEvent(event)

    def mousePressEvent(self, event) -> None:
        button = self.button_at(event.pos())
        self._mouse_buttons = {button} if button else set()
        self._maybe_skip()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons():
            button = self.button_at(event.pos())
            self._mouse_buttons = {button} if button else set()

    def mouseReleaseEvent(self, event) -> None:
        self._mouse_buttons = set()

    def event(self, event) -> bool:
        """Touch: every finger counts, so lean and rocket can be held at once."""
        kind = event.type()
        if kind in (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd, QEvent.TouchCancel):
            fingers = []
            if kind not in (QEvent.TouchEnd, QEvent.TouchCancel):
                fingers = [point.pos() for point in event.touchPoints()
                           if point.state() != Qt.TouchPointReleased]
            self._touch_buttons = self.buttons_under(fingers)
            if kind == QEvent.TouchBegin:
                self._maybe_skip()
            event.accept()
            return True
        return super().event(event)

    # --- drawing -----------------------------------------------------------

    def _look(self) -> dict:
        return LOOKS.get(self.game.world.name, LOOKS['THE MOON'])

    def _scenery_pixmap(self) -> QPixmap:
        """Sky, planet, background stars and ground: drawn once per level and size."""
        key = (self.width(), self.height(), self.game.ground_id)
        if key == self._scenery_key and self._scenery is not None:
            return self._scenery
        self._scenery_key = key
        look = self._look()
        stars = random.Random(self.game.ground_id * 7919 + 17)
        self._sky_stars = [(stars.uniform(0, rules.WIDTH), stars.uniform(0, rules.GROUND_TOP),
                            stars.uniform(0.5, 1.9), stars.uniform(0.3, 1.0),
                            stars.uniform(0, 2 * math.pi)) for _ in range(170)]

        pixmap = QPixmap(max(1, self.width()), max(1, self.height()))
        pixmap.fill(_colour(LETTERBOX))
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.Antialiasing)
        scale, ox, oy = self._transform()
        p.translate(ox, oy)
        p.scale(scale, scale)
        p.setClipRect(QRectF(0, 0, rules.WIDTH, rules.HEIGHT))

        sky = QLinearGradient(0, 0, 0, rules.HEIGHT)
        sky.setColorAt(0.0, _colour(look['sky'][0]))
        sky.setColorAt(1.0, _colour(look['sky'][1]))
        p.fillRect(QRectF(0, 0, rules.WIDTH, rules.HEIGHT), sky)
        p.setPen(Qt.NoPen)
        for x, y, size, bright, _phase in self._sky_stars:
            p.setBrush(_colour('#ffffff', 90 + 140 * bright))
            p.drawEllipse(QPointF(x, y), size * 0.6, size * 0.6)
        self._draw_planet(p, look['planet'])

        outline = QPolygonF([QPointF(x, y) for x, y in self.game.ground]
                            + [QPointF(rules.WIDTH, rules.HEIGHT), QPointF(0, rules.HEIGHT)])
        ground = QLinearGradient(0, rules.GROUND_TOP, 0, rules.HEIGHT)
        ground.setColorAt(0.0, _colour(look['ground'][0]))
        ground.setColorAt(1.0, _colour(look['ground'][1]))
        p.setBrush(ground)
        p.drawPolygon(outline)
        # Craters: a few darker ovals, always the same for the same ground.
        craters = random.Random(self.game.ground_id * 104729 + 3)
        for _ in range(14):
            cx = craters.uniform(20, rules.WIDTH - 20)
            top = self.game.ground_y(cx)
            cy = craters.uniform(top + 25, min(rules.HEIGHT - 10, top + 160))
            rx = craters.uniform(8, 26)
            p.setBrush(_colour('#000000', 45))
            p.drawEllipse(QPointF(cx, cy), rx, rx * 0.38)
        rim = QPen(_colour(look['rim']), 2.5)
        rim.setJoinStyle(Qt.RoundJoin)
        p.setPen(rim)
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in self.game.ground]))
        p.end()
        self._scenery = pixmap
        return pixmap

    def _draw_planet(self, p, kind) -> None:
        p.save()
        p.setPen(Qt.NoPen)
        if kind == 'earth':
            cx, cy, r = 1035.0, 150.0, 46.0
            body = QRadialGradient(cx - 14, cy - 14, r * 1.3)
            body.setColorAt(0.0, _colour('#60a5fa'))
            body.setColorAt(1.0, _colour('#1e3a8a'))
            p.setBrush(body)
            p.drawEllipse(QPointF(cx, cy), r, r)
            disc = QPainterPath()
            disc.addEllipse(QPointF(cx, cy), r, r)
            p.setClipPath(disc)
            p.setBrush(_colour('#22c55e', 200))
            p.drawEllipse(QPointF(cx - 12, cy - 6), 18, 12)
            p.drawEllipse(QPointF(cx + 16, cy + 14), 13, 9)
            p.setBrush(_colour('#ffffff', 120))
            p.drawEllipse(QPointF(cx + 4, cy - 22), 22, 5)
            p.setBrush(_colour('#000000', 120))
            p.drawEllipse(QPointF(cx + 28, cy + 10), r, r)
        elif kind == 'jupiter':
            cx, cy, r = 1010.0, 175.0, 120.0
            disc = QPainterPath()
            disc.addEllipse(QPointF(cx, cy), r, r)
            p.setClipPath(disc)
            bands = ('#e8c9a0', '#c98a56', '#f1dcc0', '#b9784a', '#e2b58a', '#a7653d', '#efd2b0')
            height = 2 * r / len(bands)
            for i, colour in enumerate(bands):
                p.setBrush(_colour(colour))
                p.drawRect(QRectF(cx - r, cy - r + i * height, 2 * r, height + 1))
            p.setBrush(_colour('#b4442c', 220))
            p.drawEllipse(QPointF(cx + 30, cy + 34), 26, 13)
            shade = QRadialGradient(cx - 40, cy - 40, r * 1.6)
            shade.setColorAt(0.0, _colour('#000000', 0))
            shade.setColorAt(1.0, _colour('#000000', 190))
            p.setBrush(shade)
            p.drawEllipse(QPointF(cx, cy), r, r)
        elif kind == 'saturn':
            cx, cy, r = 1020.0, 165.0, 62.0
            ring = QPen(_colour('#eadbb2', 190), 7)
            p.setPen(ring)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r * 2.0, r * 0.42)
            p.setPen(Qt.NoPen)
            body = QRadialGradient(cx - 18, cy - 18, r * 1.4)
            body.setColorAt(0.0, _colour('#f5deb0'))
            body.setColorAt(1.0, _colour('#8a6a36'))
            p.setBrush(body)
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setClipRect(QRectF(cx - 3 * r, cy, 6 * r, 2 * r))
            p.setPen(ring)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r * 2.0, r * 0.42)
        else:   # Mars' two little moons
            for cx, cy, rx, ry in ((1000.0, 120.0, 20.0, 15.0), (1120.0, 200.0, 10.0, 8.0)):
                body = QRadialGradient(cx - rx / 3, cy - ry / 3, rx * 1.4)
                body.setColorAt(0.0, _colour('#a8a29e'))
                body.setColorAt(1.0, _colour('#44403c'))
                p.setBrush(body)
                p.drawEllipse(QPointF(cx, cy), rx, ry)
        p.restore()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if self.game is None:
            p.fillRect(self.rect(), _colour(LETTERBOX))
            return
        p.drawPixmap(0, 0, self._scenery_pixmap())
        p.setRenderHint(QPainter.Antialiasing)
        scale, ox, oy = self._transform()
        p.translate(ox, oy)
        p.scale(scale, scale)
        p.setClipRect(QRectF(0, 0, rules.WIDTH, rules.HEIGHT))
        now = self.game.time

        p.setPen(Qt.NoPen)
        for x, y, size, bright, phase in self._sky_stars[::6]:
            twinkle = 0.5 + 0.5 * math.sin(now * 2.3 + phase)
            p.setBrush(_colour('#ffffff', 200 * bright * twinkle))
            p.drawEllipse(QPointF(x, y), size, size)

        self._draw_pads(p, now)
        self._draw_stars(p, now)
        self._draw_particles(p)
        self._draw_flashes(p)
        if self.game.state != rules.CRASHED and not (
                self.game.state == rules.OVER):
            lander = self.game.lander
            flame = self._fx.uniform(20, 34) if lander.thrusting else 0.0
            draw_lander(p, lander.x, lander.y, lander.angle, flame=flame)
        self._draw_floaters(p)
        self._draw_hud(p, now)
        self._draw_buttons(p)
        self._draw_banner(p)

    def _draw_pads(self, p, now) -> None:
        for pad in self.game.pads:
            colour = PAD_COLOURS.get(pad.multiplier, WARN)
            p.setPen(_pen(_colour(colour, 70), 12, Qt.FlatCap))
            p.drawLine(QPointF(pad.x0, pad.y), QPointF(pad.x1, pad.y))
            p.setPen(_pen(_colour(colour), 4, Qt.FlatCap))
            p.drawLine(QPointF(pad.x0, pad.y), QPointF(pad.x1, pad.y))
            blink = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(now * 4 + pad.x0))
            p.setPen(Qt.NoPen)
            p.setBrush(_colour(colour, 255 * blink))
            p.drawEllipse(QPointF(pad.x0 + 3, pad.y - 4), 3.5, 3.5)
            p.drawEllipse(QPointF(pad.x1 - 3, pad.y - 4), 3.5, 3.5)
            label = QRectF(pad.centre - 26, pad.y + 9, 52, 26)
            p.setBrush(_colour('#020617', 170))
            p.drawRoundedRect(label, 8, 8)
            p.setPen(_colour(colour))
            p.setFont(_font(18))
            p.drawText(label, Qt.AlignCenter, f'×{pad.multiplier}')

    def _draw_stars(self, p, now) -> None:
        for x, y in self.game.stars:
            pulse = 1.0 + 0.12 * math.sin(now * 5 + x)
            glow = QRadialGradient(x, y, 34 * pulse)
            glow.setColorAt(0.0, _colour(STAR_GOLD, 120))
            glow.setColorAt(1.0, _colour(STAR_GOLD, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), 34 * pulse, 34 * pulse)
            p.setPen(QPen(_colour('#fff7c2'), 1.5))
            p.setBrush(_colour(STAR_GOLD))
            p.drawPolygon(_star_polygon(x, y, 15 * pulse, 6.5 * pulse, now * 60))

    def _draw_particles(self, p) -> None:
        p.setPen(Qt.NoPen)
        for particle in self._particles:
            fade = 1.0 - particle.age / particle.life
            p.setBrush(_colour(particle.colour, 255 * fade))
            size = particle.size * (0.5 + 0.5 * fade)
            p.drawEllipse(QPointF(particle.x, particle.y), size, size)

    def _draw_flashes(self, p) -> None:
        for x, y, age in self._flashes:
            radius = 20 + age * 220
            p.setPen(QPen(_colour('#fde68a', 220 * (1 - age / 0.7)), 5))
            p.setBrush(_colour('#fff7ed', 50 * (1 - age / 0.7)))
            p.drawEllipse(QPointF(x, y), radius, radius)

    def _draw_floaters(self, p) -> None:
        p.setFont(_font(28))
        for x, y, text, age, colour in self._floaters:
            p.setPen(_colour(colour, 255 * max(0.0, 1 - age / 1.6)))
            p.drawText(QRectF(x - 100, y - 20, 200, 40), Qt.AlignCenter, text)

    def _draw_hud(self, p, now) -> None:
        game = self.game
        p.setPen(_colour(MUTED))
        p.setFont(_font(15))
        p.drawText(QPointF(30, 34), 'SCORE')
        p.setPen(_colour(TEXT))
        p.setFont(_font(34))
        p.drawText(QPointF(30, 70), f'{game.score:,}')

        p.setPen(_colour(MUTED))
        p.setFont(_font(15))
        p.drawText(QPointF(30, 104), 'FUEL')
        bar = QRectF(84, 90, 230, 18)
        p.setPen(QPen(_colour(MUTED), 1.5))
        p.setBrush(_colour('#020617', 160))
        p.drawRoundedRect(bar, 5, 5)
        fraction = max(0.0, min(1.0, game.fuel_fraction))
        colour = GOOD if fraction > 0.5 else WARN if fraction > 0.25 else BAD
        p.setPen(Qt.NoPen)
        p.setBrush(_colour(colour))
        if fraction > 0:
            p.drawRoundedRect(QRectF(bar.x() + 2, bar.y() + 2, (bar.width() - 4) * fraction,
                                     bar.height() - 4), 3, 3)
        if fraction < 0.25 and game.state == rules.FLYING and int(now * 3) % 2 == 0:
            p.setPen(_colour(BAD))
            p.setFont(_font(16))
            p.drawText(QPointF(326, 105), 'LOW FUEL')

        p.setPen(_colour(ACCENT))
        p.setFont(_font(22))
        p.drawText(QRectF(0, 14, rules.WIDTH, 34), Qt.AlignHCenter | Qt.AlignVCenter,
                   f'LEVEL {game.level}  ·  {game.world.name}')
        if game.world.wind or game.world.gust:
            wind = game.wind_now()
            p.setPen(_colour(MUTED))
            p.setFont(_font(14))
            p.drawText(QRectF(0, 50, rules.WIDTH, 22), Qt.AlignHCenter | Qt.AlignVCenter, 'WIND')
            length = max(4.0, min(80.0, abs(wind) * 10))
            direction = 1 if wind >= 0 else -1
            cx, cy = rules.WIDTH / 2, 84.0
            p.setPen(_pen(_colour(TEXT, 200), 3))
            half = direction * length / 2
            p.drawLine(QPointF(cx - half, cy), QPointF(cx + half, cy))
            p.setPen(Qt.NoPen)
            p.setBrush(_colour(TEXT, 200))
            p.drawPolygon(_triangle(cx + direction * (length / 2 + 4), cy, 7,
                                    'right' if direction > 0 else 'left'))

        for i in range(game.lives):
            draw_lander(p, rules.WIDTH - 40 - i * 44, 42, 0, scale=0.75)

        if game.state == rules.FLYING:
            safe = game.safe_to_land()
            if safe:
                words, colour = 'SAFE TO LAND', GOOD
            elif not (game.down_speed_ok() and game.side_speed_ok()):
                words, colour = 'TOO FAST', BAD
            else:
                words, colour = 'STAND UP STRAIGHT', WARN
            # On a dark backing: a planet is often behind this corner.
            p.setPen(Qt.NoPen)
            p.setBrush(_colour('#020617', 165))
            p.drawRoundedRect(QRectF(rules.WIDTH - 284, 76, 262, 62), 10, 10)
            p.setBrush(_colour(colour))
            p.drawEllipse(QPointF(rules.WIDTH - 262, 98), 11, 11)
            p.setPen(_colour(colour))
            p.setFont(_font(17))
            p.drawText(QPointF(rules.WIDTH - 244, 104), words)
            p.setPen(_colour(MUTED))
            p.setFont(_font(14, bold=False))
            lander = game.lander
            p.drawText(QPointF(rules.WIDTH - 244, 126),
                       f'down {max(0, round(lander.vy))}   side {abs(round(lander.vx))}')

    def _draw_buttons(self, p) -> None:
        held = self._mouse_buttons | self._touch_buttons | self._panel_buttons
        thrust, tilt = self.controls()
        lit = {LEFT_BUTTON: tilt < 0, RIGHT_BUTTON: tilt > 0, THRUST_BUTTON: thrust}
        for name, (x, y, radius) in BUTTONS.items():
            on = lit[name] or name in held
            p.setPen(QPen(_colour('#ffffff', 150 if on else 90), 2))
            p.setBrush(_colour('#ffffff', 80 if on else 26))
            p.drawEllipse(QPointF(x, y), radius, radius)
            p.setPen(Qt.NoPen)
            p.setBrush(_colour('#ffffff', 230 if on else 150))
            pointing = 'up' if name == THRUST_BUTTON else name
            p.drawPolygon(_triangle(x, y, radius * 0.38, pointing))

    def _banner_text(self) -> tuple:
        game = self.game
        if game.state == rules.READY:
            return f'LEVEL {game.level}  ·  {game.world.name}', game.world.tagline, ACCENT
        if game.state == rules.LANDED:
            title = 'PERFECT LANDING!' if game.last_gentle >= 40 else 'NICE LANDING!'
            detail = f'+{game.last_points} points'
            if game.last_multiplier > 1:
                detail += f'   (×{game.last_multiplier} pad)'
            return title, detail, GOOD
        if game.state == rules.CRASHED:
            if game.lives == 0:
                detail = 'That was your last lander'
            else:
                detail = f'{game.lives} lander{"s" if game.lives != 1 else ""} left'
            return 'CRASH!', detail, BAD
        if game.state == rules.OVER:
            detail = f'Score {game.score:,}'
            if self.over_detail:
                detail += f'   ·   {self.over_detail}'
            return 'GAME OVER', detail, WARN
        return None

    def _draw_banner(self, p) -> None:
        text = self._banner_text()
        if text is None:
            return
        title, detail, colour = text
        fade = min(1.0, self.game.state_time / 0.25)
        box = QRectF(rules.WIDTH / 2 - 340, 250, 680, 150)
        p.setPen(QPen(_colour(colour, 160 * fade), 2))
        p.setBrush(_colour('#020617', 200 * fade))
        p.drawRoundedRect(box, 18, 18)
        p.setPen(_colour(colour, 255 * fade))
        p.setFont(_font(44))
        p.drawText(QRectF(box.x(), box.y() + 18, box.width(), 60), Qt.AlignCenter, title)
        p.setPen(_colour(TEXT, 255 * fade))
        p.setFont(_font(22, bold=False))
        p.drawText(QRectF(box.x(), box.y() + 86, box.width(), 40), Qt.AlignCenter, detail)


class StartPage(QWidget):
    """The high scores, a name box, START. What the window opens on."""

    start_requested = pyqtSignal(str)    # the name typed, cleaned; '' for a Space Cadet
    close_requested = pyqtSignal()

    def __init__(self, board, parent=None):
        super().__init__(parent)
        self.setObjectName('landerStartPage')
        self._board = board

        self.title = QLabel(TITLE_TEXT)
        self.title.setObjectName('landerTitle')
        self.title.setAlignment(Qt.AlignCenter)
        self.tagline = QLabel(TAGLINE_TEXT)
        self.tagline.setObjectName('landerTagline')
        self.tagline.setAlignment(Qt.AlignCenter)
        self.tagline.setWordWrap(True)

        self.scores_title = QLabel(SCORES_TITLE)
        self.scores_title.setObjectName('landerScoresTitle')
        self.scores_title.setAlignment(Qt.AlignCenter)
        self.scores_frame = QFrame()
        self.scores_frame.setObjectName('landerScores')
        self.scores_grid = QGridLayout(self.scores_frame)
        self.scores_grid.setContentsMargins(18, 10, 18, 10)
        self.scores_grid.setHorizontalSpacing(24)
        self.scores_grid.setVerticalSpacing(2)
        self.score_rows = []         # [(place, name, score, reached)] as shown

        self.result_label = QLabel()
        self.result_label.setObjectName('landerResult')
        self.result_label.setAlignment(Qt.AlignCenter)
        self.result_label.setVisible(False)

        self.name_caption = QLabel(NAME_LABEL)
        self.name_caption.setObjectName('landerNameCaption')
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName('landerName')
        self.name_edit.setMaxLength(MAX_NAME)
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.returnPressed.connect(self._start)
        self.start_button = QPushButton(START_TEXT)
        self.start_button.setObjectName('landerStart')
        self.start_button.clicked.connect(self._start)
        self.close_button = QPushButton(CLOSE_TEXT)
        self.close_button.setObjectName('landerClose')
        self.close_button.clicked.connect(self.close_requested)

        self.help_label = QLabel(HELP_TEXT)
        self.help_label.setObjectName('landerHelp')
        self.help_label.setAlignment(Qt.AlignCenter)
        self.help_label.setWordWrap(True)

        name_row = QHBoxLayout()
        name_row.setSpacing(10)
        name_row.addStretch(1)
        name_row.addWidget(self.name_caption)
        name_row.addWidget(self.name_edit, 2)
        name_row.addWidget(self.start_button, 1)
        name_row.addStretch(1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 24, 40, 18)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addWidget(self.tagline)
        layout.addSpacing(6)
        layout.addWidget(self.scores_title)
        scores_row = QHBoxLayout()
        scores_row.addStretch(1)
        scores_row.addWidget(self.scores_frame, 4)
        scores_row.addStretch(1)
        layout.addLayout(scores_row)
        layout.addWidget(self.result_label)
        layout.addSpacing(14)
        layout.addLayout(name_row)
        layout.addWidget(self.help_label)
        layout.addStretch(1)
        layout.addLayout(close_row)

        self.refresh()

    def refresh(self, highlight=None) -> None:
        """Redraw the table from the file; `highlight` is a place to pick out."""
        while self.scores_grid.count():
            cell = self.scores_grid.takeAt(0).widget()
            if cell is not None:
                # Off the page now: deleteLater alone leaves the old row
                # drawn under the new one until the event loop next runs.
                cell.setParent(None)
                cell.deleteLater()
        try:
            top = self._board.top(SHOWN)
            next_name = self._board.next_cadet_name()
        except OSError:
            top, next_name = [], ''
        self.score_rows = [(place, s.name, s.score, reached_text(s.level, s.world))
                           for place, s in enumerate(top, start=1)]
        self.name_edit.setPlaceholderText(next_name)

        if not self.score_rows:
            empty = QLabel(NO_SCORES_TEXT)
            empty.setObjectName('landerScoreEmpty')
            empty.setAlignment(Qt.AlignCenter)
            self.scores_grid.addWidget(empty, 0, 0, 1, len(SCORE_HEADINGS))
            return
        for column, heading in enumerate(SCORE_HEADINGS):
            cell = QLabel(heading)
            cell.setObjectName('landerScoreHead')
            self.scores_grid.addWidget(cell, 0, column)
        for row, (place, name, score, reached) in enumerate(self.score_rows, start=1):
            name_of = 'landerScoreNew' if place == highlight else 'landerScoreCell'
            for column, text in enumerate((f'{place}.', name, f'{score:,}', reached)):
                cell = QLabel(text)
                cell.setObjectName(name_of)
                if column == 2:
                    cell.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.scores_grid.addWidget(cell, row, column)
        self.scores_grid.setColumnStretch(1, 1)

    def show_result(self, score: int, place) -> None:
        if place is not None and place <= SHOWN:
            text = RESULT_TEMPLATE.format(score=score, place=place)
        else:
            text = RESULT_UNPLACED_TEMPLATE.format(score=score)
        self.result_label.setText(text)
        self.result_label.setVisible(True)

    def _start(self) -> None:
        self.start_requested.emit(clean_name(self.name_edit.text()))


class LanderWindow(QWidget):
    """The game's one window: the start page, or a game in play."""

    def __init__(self, board=None, seed=None, parent=None):
        super().__init__(parent)
        self.setObjectName('landerWindow')
        self.setWindowTitle(WINDOW_TITLE)
        self.board = board if board is not None else Board()
        self._seed = seed
        self._player = ''
        self._recorded = True

        self.start_page = StartPage(self.board)
        self.start_page.start_requested.connect(self.start_game)
        self.start_page.close_requested.connect(self.close)
        self.view = GameView()
        self.view.game_over.connect(self._on_game_over)
        self.view.finished.connect(self._on_finished)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.start_page)
        self.stack.addWidget(self.view)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)
        self.last_result = None      # (score, place) of the last game recorded

    @property
    def playing(self) -> bool:
        return self.stack.currentWidget() is self.view

    @property
    def player(self) -> str:
        return self._player

    def start_game(self, typed: str = '') -> None:
        """START: a typed name, or the next Space Cadet's."""
        name = clean_name(typed)
        if not name:
            try:
                name = self.board.claim_cadet_name()
            except OSError as error:
                print(f'lander: the Space Cadet count could not be saved ({error})',
                      file=sys.stderr)
                name = self.board.next_cadet_name()
        # Kept in the box, so PLAY AGAIN is the same player unless they change it.
        self.start_page.name_edit.setText(name)
        self._player = name
        self._recorded = False
        self.stack.setCurrentWidget(self.view)
        self.view.new_game(self._seed)

    def _record(self, game):
        """Save `game`'s score, once. Returns its place, or None."""
        if self._recorded or game is None:
            return None
        self._recorded = True
        try:
            place = self.board.record(self._player, game.score, game.level, game.world.name)
        except OSError as error:
            print(f'lander: the score could not be saved ({error})', file=sys.stderr)
            place = None
        self.last_result = (game.score, place)
        return place

    def _on_game_over(self, game) -> None:
        place = self._record(game)
        self.view.over_detail = (PLACE_TEMPLATE.format(place=place)
                                 if place is not None and place <= SHOWN else '')

    def _on_finished(self) -> None:
        self.view.stop()
        score, place = self.last_result if self.last_result else (0, None)
        self.start_page.refresh(highlight=place)
        self.start_page.show_result(score, place)
        self.stack.setCurrentWidget(self.start_page)
        self.start_page.start_button.setFocus()

    def panel_line(self, line: str) -> bool:
        """One line from the station: the control panel in SCREEN MODE
        (D-079, launcher.panel_line). In a game it leans and fires; on the
        start page OPEN is START and CLOSE is CLOSE GAME. False if it is not
        such a line."""
        words = line.split()
        if not words or words[0] != 'PANEL':
            return False
        try:
            values = dict(word.split('=', 1) for word in words[1:])
            lean, rocket = int(values['lean']), values['rocket'] == '1'
            press, back = values['press'] == '1', values['back'] == '1'
        except (KeyError, ValueError):
            return False
        if self.playing:
            self.view.set_panel(lean, rocket, press)
        else:
            self.view.set_panel(0, False)
            if press:
                self.start_page.start_button.click()
            elif back:
                self.start_page.close_button.click()
        return True

    def closeEvent(self, event) -> None:
        """Closing mid-game still saves a score worth having."""
        if self.view.in_progress and self.view.game.score > 0:
            self._record(self.view.game)
        self.view.stop()
        event.accept()

    def bring_to_front(self) -> None:
        """The station's button pressed again: come back to the top."""
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        width, height = WINDOW_SIZE
        if screen is not None:
            room = screen.availableGeometry()
            if room.width() < width + 40 or room.height() < height + 60:
                self.showMaximized()
                return
            self.resize(width, height)
            self.move(room.x() + (room.width() - width) // 2,
                      room.y() + (room.height() - height) // 2)
        else:
            self.resize(width, height)
        self.show()


class PanelInput(QObject):
    """The station's lines on stdin, to `LanderWindow.panel_line` (D-079).

    Read as they come, by Qt's loop, never blocking it. Run by hand, from a
    terminal, there is nothing to read and it does nothing. The station
    gone, the pipe ends, and so does this.
    """

    def __init__(self, window, fd=0):
        super().__init__(window)
        self.window = window
        self.fd = fd
        self._buffer = b''
        self.notifier = None
        if os.isatty(fd):
            return
        os.set_blocking(fd, False)
        self.notifier = QSocketNotifier(fd, QSocketNotifier.Read, self)
        self.notifier.activated.connect(self.read)

    def read(self, *_) -> None:
        try:
            chunk = os.read(self.fd, 4096)
        except BlockingIOError:
            return
        except OSError:
            chunk = b''
        if not chunk:
            self.notifier.setEnabled(False)
            return
        lines = (self._buffer + chunk).split(b'\n')
        self._buffer = lines.pop()[-1024:]
        for raw in lines:
            self.window.panel_line(raw.decode('ascii', 'replace'))


def main(argv=None) -> int:
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName(WINDOW_TITLE)
    app.setStyleSheet(load_stylesheet())
    window = LanderWindow()
    # The control panel, from the station, in SCREEN MODE (D-079).
    window.panel_input = PanelInput(window)
    # The station closes the game with SIGTERM when its finished page is left
    # (and PR_SET_PDEATHSIG sends one if the station dies). Closing the
    # window, not quitting, is what saves a game in progress.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: QTimer.singleShot(0, window.close))
    signal.signal(signal.SIGUSR1, lambda *_: QTimer.singleShot(0, window.bring_to_front))
    # Python runs a signal handler only between bytecodes, and Qt's loop is
    # C++: this makes sure some Python runs often enough (station_app does
    # the same).
    wake = QTimer()
    wake.timeout.connect(lambda: None)
    wake.start(200)
    window.open_on_screen()
    return app.exec_()
