"""The Lunar Lander window (D-034): start page, names, and when a score is saved.

Offscreen, against a board in tmp_path. Frames are run by calling
`GameView.advance` rather than waiting on the 60 Hz timer, so a whole game
takes no real time.
"""

from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtGui import QFocusEvent, QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QLabel
import pytest

from arm_station.lander import app as lander_app
from arm_station.lander import game as rules
from arm_station.lander.scores import Board

DT = 1 / 60


@pytest.fixture
def board(tmp_path):
    return Board(root=tmp_path)


@pytest.fixture
def window(qapp, board):
    window = lander_app.LanderWindow(board=board, seed=2)
    window.resize(1120, 700)
    window.show()
    qapp.processEvents()
    yield window
    window.view.stop()
    window.hide()


def crash_out(window, score=0):
    """Run the game to GAME OVER by crashing every lander."""
    game = window.view.game
    game.score = score
    game.stars.clear()          # falling through one would add to the score
    while not game.over:
        if game.state == rules.FLYING:
            game.lander.vy = 400.0
        window.view.advance(0.1)


def key(view, code, press=True):
    kind = QEvent.KeyPress if press else QEvent.KeyRelease
    event = QKeyEvent(kind, code, Qt.NoModifier)
    (view.keyPressEvent if press else view.keyReleaseEvent)(event)


# --- the start page ----------------------------------------------------------

def test_it_opens_on_the_start_page_with_an_empty_board(window):
    assert not window.playing
    assert window.windowTitle() == 'Exploration Descent'
    assert window.start_page.score_rows == []
    assert window.start_page.name_edit.placeholderText() == 'Space Cadet 1'


def test_the_start_page_lists_the_best_scores_in_order(qapp, board):
    board.record('Maya', 2450, 4, 'TITAN')
    board.record('Leo', 880, 2, 'MARS')
    window = lander_app.LanderWindow(board=board)
    assert window.start_page.score_rows == [(1, 'Maya', 2450, 'Level 4 · Titan'),
                                            (2, 'Leo', 880, 'Level 2 · Mars')]


def test_the_name_box_takes_no_more_than_the_board_keeps(window):
    QTest.keyClicks(window.start_page.name_edit, 'X' * 40)
    assert len(window.start_page.name_edit.text()) == 16


# --- names ----------------------------------------------------------------------

def test_no_name_makes_the_player_the_next_space_cadet(window, board):
    window.start_page.start_button.click()
    assert window.playing
    assert window.player == 'Space Cadet 1'
    assert board.next_cadet_name() == 'Space Cadet 2'
    # Left in the box, so playing again is the same Space Cadet.
    assert window.start_page.name_edit.text() == 'Space Cadet 1'


def test_playing_again_keeps_the_same_space_cadet(window, board):
    window.start_page.start_button.click()
    crash_out(window)
    window.view.advance(lander_app.OVER_HOLD_S)
    assert not window.playing
    window.start_page.start_button.click()
    assert window.player == 'Space Cadet 1'
    assert board.next_cadet_name() == 'Space Cadet 2'


def test_a_typed_name_is_used_and_takes_no_cadet_number(window, board):
    window.start_page.name_edit.setText('  Maya   R ')
    QTest.keyClick(window.start_page.name_edit, Qt.Key_Return)
    assert window.playing and window.player == 'Maya R'
    assert board.next_cadet_name() == 'Space Cadet 1'


# --- recording a score ------------------------------------------------------------

def test_game_over_records_the_score_once_and_shows_its_place(window, board):
    board.record('Leo', 9000)
    window.start_page.name_edit.setText('Maya')
    window.start_page.start_button.click()
    crash_out(window, score=420)
    assert [(s.name, s.score) for s in board.top()] == [('Leo', 9000), ('Maya', 420)]
    assert window.view.over_detail == 'Number 2 on the board!'
    window.view.advance(lander_app.OVER_HOLD_S)
    window.close()                          # a close after GAME OVER saves nothing more
    assert len(board.top()) == 2
    assert window.start_page.result_label.text() == 'You scored 420 - number 2 on the board!'


def test_after_game_over_the_high_scores_come_back_with_the_new_one_picked_out(window):
    window.start_page.start_button.click()
    crash_out(window, score=300)
    window.view.advance(lander_app.OVER_HOLD_S - 0.5)
    assert window.playing, 'GAME OVER is shown for a while first'
    window.view.advance(1.0)
    assert not window.playing
    assert not window.view.running, 'no frames drawn behind the start page'
    picked = [label.text() for label in window.start_page.scores_frame.findChildren(
        QLabel, 'landerScoreNew')]
    assert picked and picked[1] == 'Space Cadet 1'


def test_a_key_skips_the_rest_of_game_over_but_not_at_once(window):
    window.start_page.start_button.click()
    crash_out(window)
    key(window.view, Qt.Key_Space)
    assert window.playing
    window.view.advance(lander_app.OVER_SKIP_S)
    key(window.view, Qt.Key_Space, press=False)
    key(window.view, Qt.Key_Space)
    assert not window.playing


def test_closing_mid_game_saves_a_score_worth_having(window, board):
    window.start_page.start_button.click()
    window.view.game.score = 150
    window.close()
    assert [(s.name, s.score) for s in board.top()] == [('Space Cadet 1', 150)]


def test_closing_mid_game_with_nothing_scored_saves_nothing(window, board):
    window.start_page.start_button.click()
    window.close()
    assert board.top() == []


# --- controls -----------------------------------------------------------------------

def test_keys_lean_and_fire_the_rocket(window):
    window.start_page.start_button.click()
    view = window.view
    assert view.controls() == (False, 0)
    key(view, Qt.Key_Up)
    key(view, Qt.Key_Left)
    assert view.controls() == (True, -1)
    key(view, Qt.Key_Left, press=False)
    key(view, Qt.Key_D)
    assert view.controls() == (True, 1)
    key(view, Qt.Key_Up, press=False)
    key(view, Qt.Key_D, press=False)
    assert view.controls() == (False, 0)


def test_a_key_held_when_the_window_loses_focus_is_let_go(window):
    window.start_page.start_button.click()
    view = window.view
    key(view, Qt.Key_Space)
    view.focusOutEvent(QFocusEvent(QEvent.FocusOut))
    assert view.controls() == (False, 0)


def test_the_round_buttons_work_with_a_mouse(window):
    window.start_page.start_button.click()
    view = window.view
    x, y, _ = lander_app.BUTTONS[lander_app.THRUST_BUTTON]
    where = view.from_world(x, y).toPoint()
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, where)
    assert view.controls() == (True, 0)
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, where)
    assert view.controls() == (False, 0)
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, QPoint(view.width() // 2, 200))
    assert view.controls() == (False, 0), 'the sky is not a button'


def test_fingers_on_two_round_buttons_count_at_once(window):
    # PyQt5 cannot build a QTouchEvent in a test, so this checks the mapping
    # event() uses; a real touch screen has not been tried (docs/lander.md).
    view = window.view
    window.start_page.start_button.click()
    points = [view.from_world(*lander_app.BUTTONS[name][:2])
              for name in (lander_app.LEFT_BUTTON, lander_app.THRUST_BUTTON)]
    held = view.buttons_under(points)
    assert held == {lander_app.LEFT_BUTTON, lander_app.THRUST_BUTTON}
    view._touch_buttons = held
    assert view.controls() == (True, -1)


def test_the_buttons_scale_with_the_window(window, qapp):
    window.start_page.start_button.click()
    view = window.view
    window.resize(800, 500)
    qapp.processEvents()
    x, y, _ = lander_app.BUTTONS[lander_app.LEFT_BUTTON]
    assert view.button_at(view.from_world(x, y)) == lander_app.LEFT_BUTTON


# --- drawing ------------------------------------------------------------------------

def test_a_frame_draws_while_flying_and_after_a_crash(window):
    window.start_page.start_button.click()
    view = window.view
    key(view, Qt.Key_Up)
    view.advance(rules.READY_S + 0.5)
    frame = view.grab().toImage()
    colours = {frame.pixel(x, y) for x in range(0, frame.width(), 37)
               for y in range(0, frame.height(), 29)}
    assert len(colours) > 50, 'a frame should be a picture, not a blank'
    crash_out(window)
    assert not view.grab().isNull()


def test_bring_to_front_shows_a_minimised_window(window):
    window.showMinimized()
    window.bring_to_front()
    assert not window.isMinimized()
