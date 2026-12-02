"""SCREEN MODE on the screen (D-079): the panel's pointer, ring and presses.

Offscreen, with real widgets and Qt's own events: each press here goes in
as the mouse press and release a child's would, and is judged by what the
widget did (a click counted, a tab chosen, a box shut), never by what the
pointer meant to do. A fake clock drives the ticks.
"""

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QSlider,
                             QStackedWidget, QTabBar, QVBoxLayout, QWidget)
import pytest

from arm_station.control import screen_nav as sn
from arm_station.control.gamepad import ScreenState
from arm_station.ui import screen_pointer as sp

TICK = 0.016


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def settle(qapp, n=5):
    for _ in range(n):
        qapp.processEvents()


def page(qapp, rows, parent=None):
    """A window of buttons, row by row, each named by its text."""
    win = QWidget(parent)
    win.resize(900, 600)
    layout = QVBoxLayout(win)
    buttons = {}
    for row in rows:
        line = QHBoxLayout()
        for text in row:
            button = QPushButton(text)
            button.setObjectName(text)
            button.setMinimumSize(140, 60)
            button.clicks = []
            button.clicked.connect(lambda _=False, b=button: b.clicks.append(1))
            line.addWidget(button)
            buttons[text] = button
        layout.addLayout(line)
    return win, buttons


@pytest.fixture
def clock():
    return Clock()


def make(qapp, clock, windows, **kw):
    for w in windows:
        w.show()
    settle(qapp)
    pointer = sp.ScreenPointer(windows, clock=clock, **kw)
    pointer.set_active(True)
    settle(qapp)
    return pointer


def hold(pointer, clock, qapp, state, seconds):
    """Feed one state and tick through `seconds`, as the timer would, with
    the event loop's own work (layouts, shown pages) done between ticks."""
    pointer.feed(state)
    t = 0.0
    while t < seconds:
        clock.now += TICK
        t += TICK
        pointer.tick()
        qapp.processEvents()
    settle(qapp, 2)


def push(pointer, clock, qapp, **controls):
    """A push of a little over a tenth of a second, then let go."""
    hold(pointer, clock, qapp, ScreenState(**controls), 0.12)
    hold(pointer, clock, qapp, ScreenState(), 0.15)


def press(pointer, qapp):
    pointer.feed(ScreenState(click=True))
    settle(qapp, 2)
    pointer.feed(ScreenState())
    settle(qapp, 2)


def centre(widget):
    return widget.mapToGlobal(widget.rect().center())


# --- where the ring starts, and jumps ---------------------------------------------------

def test_the_ring_starts_on_the_pages_main_button(qapp, clock):
    win, b = page(qapp, [['missionBackButton', 'missionGoButton']])
    pointer = make(qapp, clock, [win])
    assert pointer.ring_widget is b['missionGoButton']
    assert (pointer.pointer_point() - centre(b['missionGoButton'])).manhattanLength() <= 2


def test_one_push_one_box_and_right_stays_in_the_row(qapp, clock):
    win, b = page(qapp, [['A', 'B', 'C'], ['D', 'E', 'F']])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['A']))
    push(pointer, clock, qapp, jump=(1.0, 0.0))
    assert pointer.ring_widget is b['B']
    push(pointer, clock, qapp, jump=(1.0, 0.0))
    assert pointer.ring_widget is b['C']
    push(pointer, clock, qapp, jump=(0.0, -1.0))          # down
    assert pointer.ring_widget is b['F']
    push(pointer, clock, qapp, jump=(-1.0, 0.0))
    assert pointer.ring_widget is b['E']


def test_a_push_with_nowhere_to_go_bumps_and_stays(qapp, clock):
    win, b = page(qapp, [['A', 'B']])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['A']))
    pointer.feed(ScreenState(jump=(-1.0, 0.0)))
    for _ in range(6):
        clock.now += TICK
        pointer.tick()
    assert pointer.ring_widget is b['A'] and pointer._bump is not None
    hold(pointer, clock, qapp, ScreenState(), 0.5)
    assert pointer._bump is None


# --- pressing ------------------------------------------------------------------------------

def test_open_presses_the_ringed_button_once(qapp, clock):
    win, b = page(qapp, [['A', 'B']])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['B']))
    press(pointer, qapp)
    assert b['B'].clicks == [1] and b['A'].clicks == []


def test_screen_mode_off_while_open_is_held_presses_nothing(qapp, clock):
    win, b = page(qapp, [['A']])
    pointer = make(qapp, clock, [win])
    pointer.feed(ScreenState(click=True))
    settle(qapp)
    assert b['A'].isDown()
    pointer.set_active(False)
    settle(qapp)
    assert b['A'].clicks == [] and not b['A'].isDown()


def test_the_pointer_stick_moves_the_pointer_and_the_ring_follows_it(qapp, clock):
    win, b = page(qapp, [['A', 'B']])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['A']))
    start = pointer.pointer_point()
    gap = centre(b['B']).x() - start.x()
    hold(pointer, clock, qapp, ScreenState(pointer=(1.0, 0.0)), 0.1)
    assert 0 < pointer.pointer_point().x() - start.x() < 40      # slow at first
    seconds = 0.0
    while pointer.pointer_point().x() < start.x() + gap and seconds < 5:
        hold(pointer, clock, qapp, ScreenState(pointer=(1.0, 0.0)), 0.05)
        seconds += 0.05
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert pointer.ring_widget is b['B']
    press(pointer, qapp)
    assert b['B'].clicks == [1]


def test_off_every_box_there_is_no_ring_and_a_press_does_nothing(qapp, clock):
    win, b = page(qapp, [['A']])
    win.layout().addStretch(1)
    pointer = make(qapp, clock, [win])
    pointer._move_to(centre(win).x(), win.mapToGlobal(win.rect().bottomLeft()).y() - 5)
    pointer._hover()
    assert pointer.ring_widget is None
    press(pointer, qapp)
    assert b['A'].clicks == []


def test_back_presses_the_pages_back_button(qapp, clock):
    win, b = page(qapp, [['missionBackButton', 'missionGoButton']])
    pointer = make(qapp, clock, [win])
    pointer.feed(ScreenState(back=True))
    pointer.feed(ScreenState())
    assert b['missionBackButton'].clicks == [1] and b['missionGoButton'].clicks == []


def test_a_slider_is_dragged_with_open_held(qapp, clock):
    win = QWidget()
    win.resize(600, 200)
    slider = QSlider(Qt.Horizontal, win)
    slider.setGeometry(50, 80, 500, 30)
    slider.setRange(0, 100)
    pointer = make(qapp, clock, [win])
    handle = slider.mapToGlobal(slider.rect().center())
    slider.setValue(50)
    settle(qapp)
    pointer._move_to(handle.x(), handle.y())
    pointer.feed(ScreenState(click=True))
    hold(pointer, clock, qapp, ScreenState(pointer=(1.0, 0.0), click=True), 0.6)
    pointer.feed(ScreenState())
    assert slider.value() > 55


# --- boxes, tabs, scrolling, and pages that change ------------------------------------------

def test_a_box_takes_the_ring_and_back_shuts_it_with_no(qapp, clock):
    win, b = page(qapp, [['A', 'missionGoButton']])
    pointer = make(qapp, clock, [win])
    box = QMessageBox(QMessageBox.Question, 'Restart?', 'Restart the cameras?',
                      QMessageBox.Yes | QMessageBox.No, win)
    box.setDefaultButton(QMessageBox.No)
    box.setWindowModality(Qt.ApplicationModal)
    answers = []
    box.finished.connect(answers.append)
    box.show()
    settle(qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert pointer.ring_widget in box.buttons()
    # Only the box's buttons can be jumped to while it is up.
    for _ in range(3):
        push(pointer, clock, qapp, jump=(1.0, 0.0))
        assert pointer.ring_widget in box.buttons()
    pointer.feed(ScreenState(back=True))
    pointer.feed(ScreenState())
    settle(qapp)
    assert box.clickedButton() is box.button(QMessageBox.No)
    assert answers and not box.isVisible()
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert pointer.ring_widget is b['missionGoButton']


def standing_box(win):
    """A box as ui/startup_link.py puts up "The arm is still standing": not
    modal, deleted on close, its WAIT the default and the escape."""
    box = QMessageBox(QMessageBox.Warning, 'The arm is still standing', 'Rest it first?',
                      parent=win)
    anyway = box.addButton('SHUT DOWN ANYWAY', QMessageBox.DestructiveRole)
    wait = box.addButton('WAIT', QMessageBox.RejectRole)
    box.setDefaultButton(wait)
    box.setEscapeButton(wait)
    box.setWindowModality(Qt.NonModal)
    box.setAttribute(Qt.WA_DeleteOnClose)
    pressed = []
    anyway.clicked.connect(lambda: pressed.append('anyway'))
    wait.clicked.connect(lambda: pressed.append('wait'))
    return box, anyway, wait, pressed


def test_a_box_that_is_not_modal_takes_the_ring_and_is_drawn_over(qapp, clock):
    """The user, 2026-12-01: the standing arm's box could not be reached."""
    win, b = page(qapp, [['A', 'missionGoButton']])
    pointer = make(qapp, clock, [win])
    box, anyway, wait, pressed = standing_box(win)
    box.show()
    settle(qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert pointer.ring_widget in (anyway, wait)
    overlay = pointer.overlay_for(box)
    assert overlay is not None and overlay.isVisible()
    for _ in range(3):
        push(pointer, clock, qapp, jump=(-1.0, 0.0))
        assert pointer.ring_widget in (anyway, wait)
    pointer._put_ring(sp.Target(anyway))
    press(pointer, qapp)
    assert pressed == ['anyway']


def test_back_shuts_a_box_that_is_not_modal_with_its_escape(qapp, clock):
    win, b = page(qapp, [['A', 'missionGoButton']])
    pointer = make(qapp, clock, [win])
    box, anyway, wait, pressed = standing_box(win)
    box.show()
    settle(qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    pointer.feed(ScreenState(back=True))
    pointer.feed(ScreenState())
    settle(qapp)
    assert pressed == ['wait']
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert pointer.ring_widget is b['missionGoButton']


def test_a_box_is_answered_with_a_press_on_its_ringed_button(qapp, clock):
    win, _ = page(qapp, [['A']])
    pointer = make(qapp, clock, [win])
    box = QMessageBox(QMessageBox.Question, 'Go?', 'Go?', QMessageBox.Yes | QMessageBox.No, win)
    box.setWindowModality(Qt.ApplicationModal)
    answers = []
    box.finished.connect(answers.append)
    box.show()
    settle(qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    yes = box.button(QMessageBox.Yes)
    pointer._put_ring(sp.Target(yes))
    press(pointer, qapp)
    assert box.clickedButton() is yes and answers and not box.isVisible()


def test_tabs_are_boxes_and_a_press_picks_one(qapp, clock):
    win = QWidget()
    win.resize(700, 300)
    tabs = QTabBar(win)
    for text in ('Missions', 'Simulation', 'Custom'):
        tabs.addTab(text)
    tabs.move(20, 20)
    tabs.resize(500, 40)
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(tabs, 0))
    push(pointer, clock, qapp, jump=(1.0, 0.0))
    push(pointer, clock, qapp, jump=(1.0, 0.0))
    assert pointer.ring_widget is tabs and pointer.ring_part == 2
    press(pointer, qapp)
    assert tabs.currentIndex() == 2


def test_the_scroll_stick_scrolls_and_a_jump_down_brings_the_next_into_view(qapp, clock):
    win = QWidget()
    win.resize(400, 300)
    area = QScrollArea(win)
    area.setGeometry(0, 0, 400, 300)
    inner = QWidget()
    column = QVBoxLayout(inner)
    rows = []
    for i in range(12):
        button = QPushButton(f'Mission {i}')
        button.setMinimumHeight(60)
        column.addWidget(button)
        rows.append(button)
    area.setWidget(inner)
    area.setWidgetResizable(True)
    pointer = make(qapp, clock, [win])
    bar = area.verticalScrollBar()
    assert bar.value() == 0
    pointer._put_ring(sp.Target(rows[1]))
    hold(pointer, clock, qapp, ScreenState(scroll=(0.0, -1.0)), 0.5)     # down
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert bar.value() > 0
    bar.setValue(0)
    settle(qapp)
    pointer._put_ring(sp.Target(rows[3]))
    for _ in range(4):
        push(pointer, clock, qapp, jump=(0.0, -1.0))
    assert pointer.ring_widget is rows[7]
    assert not sp.on_screen(rows[7]).isEmpty() and bar.value() > 0


def test_when_the_page_changes_the_ring_goes_to_the_new_pages_main_button(qapp, clock):
    win = QWidget()
    win.resize(800, 500)
    stack = QStackedWidget(win)
    stack.setGeometry(0, 0, 800, 500)
    first, fb = page(qapp, [['welcomeChooseButton']])
    second, sb = page(qapp, [['missionBackButton', 'Mission 1', 'missionGoButton']])
    stack.addWidget(first)
    stack.addWidget(second)
    fb['welcomeChooseButton'].clicked.connect(lambda: stack.setCurrentIndex(1))
    sb['missionBackButton'].clicked.connect(lambda: stack.setCurrentIndex(0))
    pointer = make(qapp, clock, [win])
    assert pointer.ring_widget is fb['welcomeChooseButton']
    press(pointer, qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert stack.currentIndex() == 1 and pointer.ring_widget is sb['missionGoButton']
    pointer.feed(ScreenState(back=True))
    pointer.feed(ScreenState())
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert stack.currentIndex() == 0 and pointer.ring_widget is fb['welcomeChooseButton']


def test_grown_ups_controls_and_what_skip_inside_holds_are_never_jumped_to(qapp, clock):
    win, b = page(qapp, [['A', 'missionOptions', 'B'], ['C', 'D']])
    controls = QWidget(win)
    controls.setGeometry(0, 0, 10, 10)
    pointer = make(qapp, clock, [win], skip_inside=[])
    pointer._put_ring(sp.Target(b['A']))
    push(pointer, clock, qapp, jump=(1.0, 0.0))
    assert pointer.ring_widget is b['B']
    pointer2 = sp.ScreenPointer([win], skip_inside=[b['D']], clock=clock)
    names = {t.widget.objectName() for t in pointer2.targets()}
    assert names == {'A', 'B', 'C'}


# --- drawn, and out of the way --------------------------------------------------------------

def test_the_ring_is_drawn_yellow_and_a_real_mouse_goes_through_it(qapp, clock):
    win, b = page(qapp, [['A', 'B']])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['A']))
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    overlay = pointer.overlay_for(win)
    assert overlay is not None and overlay.isVisible()
    image = win.grab().toImage()
    ring = pointer.ring_rect()
    edge = win.mapFromGlobal(ring.topLeft())
    found = [QColor(image.pixel(edge.x() + 30, edge.y() + dy)) for dy in range(-3, 4)]
    assert any(c.red() > 200 and c.green() > 180 and c.blue() < 80 for c in found)
    inside = win.mapFromGlobal(centre(b['B']))
    assert win.childAt(inside) is b['B']


def _area(region):
    return sum(r.width() * r.height() for r in region.rects())


@pytest.mark.parametrize('native_page', [False, True])
def test_the_overlay_is_there_only_where_it_draws(qapp, clock, native_page):
    """On the real screen a native overlay takes every click inside it,
    whatever WA_TransparentForMouseEvents says, and the Operations window's
    is native: RViz's window makes the page native, and its siblings with it
    (2026-12-01, control-panel.md s14). So its mask is the ring's band, the
    pointer and the banner, and nothing else. `native_page` is that window's
    case: a child made native first, as the adopted RViz makes one."""
    win, b = page(qapp, [['A', 'B']])
    if native_page:
        b['B'].winId()
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(b['A']))
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    overlay = pointer.overlay_for(win)
    assert overlay.testAttribute(Qt.WA_NativeWindow) == native_page
    mask = overlay.mask()
    edge = overlay.mapFromGlobal(pointer.ring_rect().topLeft())
    assert mask.contains(QPoint(edge.x() + 30, edge.y()))                 # the ring
    assert mask.contains(overlay.mapFromGlobal(pointer.pointer_point()))  # the pointer
    assert mask.contains(overlay.banner_rect().center())                 # the banner
    inside_ring = b['A'].mapToGlobal(QPoint(20, 20))
    elsewhere = b['B'].mapToGlobal(QPoint(10, 10))
    assert pointer.pointer_point() not in (inside_ring, elsewhere)
    for point in (inside_ring, elsewhere):
        assert not mask.contains(overlay.mapFromGlobal(point))
    assert _area(mask) < 0.2 * overlay.width() * overlay.height()


def test_the_overlay_is_not_a_see_through_window(qapp, clock):
    """WA_TranslucentBackground made the native overlay a 32-bit X window
    the size of the page, which on the station showed none of its ring or
    banner (2026-12-01)."""
    win, b = page(qapp, [['A']])
    b['A'].winId()
    pointer = make(qapp, clock, [win])
    assert not pointer.overlay_for(win).testAttribute(Qt.WA_TranslucentBackground)


def test_off_or_paused_there_is_nothing_drawn_and_nothing_pressed(qapp, clock):
    win, b = page(qapp, [['A']])
    pointer = make(qapp, clock, [win])
    pointer.set_paused(True)
    press(pointer, qapp)
    assert b['A'].clicks == [] and not pointer.overlay_for(win).isVisible()
    pointer.set_paused(False)
    assert pointer.overlay_for(win).isVisible()
    pointer.set_active(False)
    assert not pointer.overlay_for(win).isVisible()


def test_the_repeat_never_reaches_three_jumps_a_second(qapp, clock):
    win, _ = page(qapp, [[str(i) for i in range(6)], [str(i) for i in range(6, 12)]])
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(win.findChild(QPushButton, '0')))
    seen = []
    pointer.feed(ScreenState(jump=(1.0, 0.0)))
    t = 0.0
    while t < 3.0:
        clock.now += TICK
        t += TICK
        before = pointer.ring_widget
        pointer.tick()
        if pointer.ring_widget is not before:
            seen.append(t)
    gaps = [b - a for a, b in zip(seen[1:], seen[2:])]
    assert seen and all(g >= sn.JUMP_EVERY_S - TICK for g in gaps), gaps
    assert sn.JUMP_EVERY_S >= 1 / 3


# --- the station's own pages -----------------------------------------------------------------

def test_on_the_stations_own_welcome_page_choose_then_back(qapp, clock, tmp_path):
    from arm_station.missions.store import MissionStore
    from arm_station.ui.shell import ShellController
    shell = ShellController(
        mission_store=MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'none'))
    missions = shell.ops_view.mission_panel
    missions.show_welcome()
    pointer = make(qapp, clock, shell.windows,
                   skip_inside=[shell.ops_view.control_panel])
    # The splash, until the arm is ready: nothing to press, so no ring;
    # then the ring finds the main button by itself.
    assert pointer.ring_widget is None
    shell.set_ready(True)
    settle(qapp)
    hold(pointer, clock, qapp, ScreenState(), sp.RETRY_S + 0.05)
    assert pointer.ring_widget is missions.welcome_page.choose_button
    press(pointer, qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert not missions.welcome_page.isVisible()
    # The ring followed the page: onto the mission list, not the PATH tab at
    # the cameras window's edge, where it stayed in the first try.
    assert missions.isAncestorOf(pointer.ring_widget), pointer.ring_widget
    pointer.feed(ScreenState(back=True))
    pointer.feed(ScreenState())
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert missions.welcome_page.isVisible()
    assert pointer.ring_widget is missions.welcome_page.choose_button
    for w in shell.windows:
        w.close()


def test_after_choose_a_mission_the_ring_is_on_the_first_mission_not_back(
        qapp, clock, tmp_path):
    """It landed on BACK, the box nearest the pointer, in the second try: a
    second press then went straight back to the welcome page."""
    from arm_station.missions.store import MissionStore
    from arm_station.ui.shell import ShellController
    store = MissionStore(tmp_path / 'data')
    store.ensure_seeded()
    shell = ShellController(mission_store=store)
    shell.set_ready(True)
    missions = shell.ops_view.mission_panel
    missions.show_welcome()
    pointer = make(qapp, clock, shell.windows, skip_inside=[shell.ops_view.control_panel])
    assert pointer.ring_widget is missions.welcome_page.choose_button
    press(pointer, qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    view = missions.select_view.list_widget
    assert pointer.ring_widget is view and pointer.ring_part == 0
    for w in shell.windows:
        w.close()


def test_a_mission_is_a_box_and_a_press_on_it_opens_it(qapp, clock, tmp_path):
    """The mission list's missions are rows of a list, not buttons: the first
    try of this could not jump to them at all."""
    from arm_station.missions.store import MissionStore
    from arm_station.ui.shell import ShellController
    store = MissionStore(tmp_path / 'data')
    store.ensure_seeded()
    shell = ShellController(mission_store=store)
    shell.set_ready(True)
    missions = shell.ops_view.mission_panel
    missions.show_missions()
    pointer = make(qapp, clock, shell.windows, skip_inside=[shell.ops_view.control_panel])
    view = missions.select_view.list_widget
    assert view.count() > 3
    pointer._put_ring(sp.Target(view, 0))
    push(pointer, clock, qapp, jump=(0.0, -1.0))           # down one mission
    assert pointer.ring_widget is view and pointer.ring_part == 1
    chosen = view.item(1).data(Qt.UserRole)
    press(pointer, qapp)
    hold(pointer, clock, qapp, ScreenState(), 0.15)
    assert not missions.select_view.isVisible()
    assert missions.mission is not None and missions.mission.id == chosen
    # And the ring is on the briefing's START MISSION.
    assert pointer.ring_widget is missions.start_button
    for w in shell.windows:
        w.close()


def test_a_jump_down_a_long_list_scrolls_the_next_row_into_view(qapp, clock):
    from PyQt5.QtWidgets import QListWidget
    win = QWidget()
    win.resize(400, 300)
    view = QListWidget(win)
    view.setGeometry(0, 0, 400, 300)
    for i in range(30):
        view.addItem(f'Mission {i}')
    pointer = make(qapp, clock, [win])
    pointer._put_ring(sp.Target(view, 0))
    for _ in range(15):
        push(pointer, clock, qapp, jump=(0.0, -1.0))
    assert pointer.ring_part == 15
    assert view.viewport().rect().intersects(view.visualRect(view.model().index(15, 0)))
