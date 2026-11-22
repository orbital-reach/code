"""The strip a child actually reads, driven headlessly.

Everything here runs under QT_QPA_PLATFORM=offscreen (conftest sets it), which
is invariant 3 in station-contracts.md and the reason the help panel is inline
rather than a modal dialog.
"""

import time

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QPushButton

from arm_station.health import codes
from arm_station.health.assessment import Finding
from arm_station.ui.log_strip import (CURRENT, HINT_TEXT, IDLE_TEXT, LogStrip,
                                      NEWEST_COLOUR)
from arm_station.ui.theme import load_stylesheet

CATALOG = {
    'CONTROLLERS_READY': {'title': 'ALL SYSTEMS GO', 'detail': 'Ready to fly.', 'manual': 'What the MISSION LOG says'},
    'ARM_NOT_RESPONDING': {'title': 'THE ARM IS NOT RESPONDING',
                           'detail': 'Ask a grown-up to restart.', 'manual': 'Restart the station'},
    'ARM_READY': {'title': 'ARM ONLINE', 'detail': 'All good.', 'manual': 'What the MISSION LOG says'},
    'CONTROLS_READY': {'title': 'CONTROLS CONNECTED', 'detail': 'All good.', 'manual': 'What the MISSION LOG says'},
}

HEALTHY = [
    Finding(codes.SUBSYSTEM_CONTROLLERS, codes.OK, 'CONTROLLERS_READY'),
    Finding(codes.SUBSYSTEM_ARM, codes.OK, 'ARM_READY'),
    Finding(codes.SUBSYSTEM_INPUT, codes.OK, 'CONTROLS_READY'),
]

ARM_DEAD = [
    Finding(codes.SUBSYSTEM_CONTROLLERS, codes.OK, 'CONTROLLERS_READY'),
    Finding(codes.SUBSYSTEM_ARM, codes.ERROR, 'ARM_NOT_RESPONDING'),
    Finding(codes.SUBSYSTEM_INPUT, codes.OK, 'CONTROLS_READY'),
]


@pytest.fixture
def strip(qapp):
    return LogStrip(catalog=CATALOG)


# --- expand / shrink -----------------------------------------------------

def test_it_starts_collapsed_with_history_hidden(strip):
    assert not strip.expanded
    assert strip.history.isHidden()


def test_expanding_reveals_the_history(strip):
    # isHidden(), not isVisible(): nothing here has been shown, and
    # isVisible() is false for every widget whose window is unshown. It would
    # be false in both branches and prove nothing.
    strip.set_expanded(True)
    assert strip.expanded
    assert not strip.history.isHidden()


def test_expanding_really_shows_it_on_a_shown_window(strip):
    # The one place the distinction above is worth paying for: once the
    # widget IS shown, the detail must genuinely be on screen.
    strip.show()
    assert not strip.history.isVisible()
    strip.set_expanded(True)
    assert strip.history.isVisible()
    strip.hide()


def test_the_expand_button_toggles(strip):
    strip.expand_button.click()
    assert strip.expanded
    strip.expand_button.click()
    assert not strip.expanded


def test_expanding_announces_itself(strip):
    seen = []
    strip.expanded_changed.connect(seen.append)
    strip.set_expanded(True)
    strip.set_expanded(True)      # no-op, must not re-announce
    strip.set_expanded(False)
    assert seen == [True, False]


def test_collapsed_height_is_bounded(strip):
    # It shares the bottom of the Ops window with the arm and mission panels.
    assert strip.maximumHeight() == 140
    strip.set_expanded(True)
    assert strip.maximumHeight() > 140


# --- the message line ----------------------------------------------------

def test_it_says_something_before_any_diagnostics_arrive(strip):
    assert strip.message_label.text() == IDLE_TEXT


def test_the_worst_state_is_the_line_shown(strip):
    strip.apply_findings(ARM_DEAD)
    assert strip.message_label.text() == 'THE ARM IS NOT RESPONDING'


def test_the_level_drives_the_colour_property(strip):
    # The qss colours on this property; the widget never names a colour.
    strip.apply_findings(ARM_DEAD)
    assert strip.level == codes.ERROR
    strip.apply_findings(HEALTHY)
    assert strip.level == codes.OK


# --- transition-only rendering -------------------------------------------

def test_the_history_grows_only_when_something_changes(strip):
    strip.apply_findings(HEALTHY)
    assert strip.history.count() == 3
    for _ in range(10):
        strip.apply_findings(HEALTHY)
    assert strip.history.count() == 3, 'identical messages were logged again'


def test_the_newest_line_is_first(strip):
    strip.apply_findings(HEALTHY)
    strip.apply_findings(ARM_DEAD)
    assert strip.history.item(0).text().endswith('   THE ARM IS NOT RESPONDING')


def test_every_line_says_when_it_happened(qapp):
    at = time.mktime((2026, 9, 29, 14, 5, 30, 0, 0, -1))
    strip = LogStrip(catalog=CATALOG, clock=lambda: at)
    strip.apply_findings(ARM_DEAD)
    rows = {strip.history.item(i).text() for i in range(strip.history.count())}
    assert '2:05 PM   THE ARM IS NOT RESPONDING' in rows
    assert all(row.startswith('2:05 PM   ') for row in rows)


def test_the_newest_line_shows_while_collapsed(strip):
    assert not strip.expanded
    strip.apply_findings(HEALTHY)
    strip.apply_findings(ARM_DEAD)
    assert strip.latest_label.text().endswith('THE ARM IS NOT RESPONDING')


# --- help: click a message to see what it means (2026-11-11) ----------------

def click(widget, at=None):
    """A real left click, as a finger or the mouse gives one."""
    QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier,
                     widget.rect().center() if at is None else at)


def click_row(strip, row):
    """Click history row `row` where it is drawn (the strip shown, expanded)."""
    rect = strip.history.visualItemRect(strip.history.item(row))
    assert rect.isValid() and not rect.isEmpty(), rect
    click(strip.history.viewport(), rect.center())


@pytest.fixture
def shown(strip, qapp):
    """Shown and expanded, so the history's rows have places to click."""
    strip.resize(900, 400)
    strip.set_expanded(True)
    strip.show()
    qapp.processEvents()
    yield strip
    strip.hide()


def test_help_starts_hidden(strip):
    assert not strip.help_visible


def test_there_is_no_question_mark_button_and_the_title_row_says_to_click(strip):
    """The operator: the ? "only tells what the current message means"."""
    texts = [b.text() for b in strip.findChildren(QPushButton)]
    assert '?' not in texts, texts
    assert strip.hint_label.text() == HINT_TEXT
    assert 'click' in HINT_TEXT.lower()


def test_clicking_the_line_at_the_top_explains_it(strip):
    strip.apply_findings(ARM_DEAD)
    click(strip.message_label)
    assert strip.help_visible
    assert strip.explained is CURRENT
    assert 'Ask a grown-up to restart.' in strip.help_label.text()


def test_help_names_the_manual_page(strip):
    # The manual and the screen have to agree. contracts section 3. The
    # manual is a website, so its pages have titles, not numbers.
    strip.apply_findings(ARM_DEAD)
    click(strip.message_label)
    assert '(Manual: Restart the station)' in strip.help_label.text()


def test_help_on_the_top_line_follows_the_state_while_it_is_open(strip):
    strip.apply_findings(ARM_DEAD)
    click(strip.message_label)
    strip.apply_findings(HEALTHY)
    assert 'Ready to fly.' in strip.help_label.text()


def test_a_second_click_on_the_same_message_hides_it(strip):
    strip.apply_findings(ARM_DEAD)
    click(strip.message_label)
    click(strip.message_label)
    assert not strip.help_visible
    assert strip.explained is None


def test_help_before_any_diagnostics_does_not_crash(strip):
    click(strip.message_label)
    assert strip.help_label.text()


def test_clicking_a_history_line_explains_that_line_not_the_top_one(shown):
    shown.apply_findings(HEALTHY)
    shown.apply_findings(ARM_DEAD)
    # The top line says the arm is not responding; ARM ONLINE is further down.
    rows = [shown.history.item(i).text() for i in range(shown.history.count())]
    row = next(i for i, text in enumerate(rows) if text.endswith('ARM ONLINE'))
    click_row(shown, row)
    assert shown.help_visible
    assert shown.explained is shown.entry_at(row)
    assert shown.help_label.text() == 'ARM ONLINE: All good.  (Manual: What the MISSION LOG says)'
    assert 'Ask a grown-up' not in shown.help_label.text()


def test_the_line_being_explained_is_lit(shown):
    shown.apply_findings(HEALTHY)
    click_row(shown, 1)
    assert [i.text() for i in shown.history.selectedItems()] == [shown.history.item(1).text()]
    click_row(shown, 2)
    assert [shown.history.row(i) for i in shown.history.selectedItems()] == [2]
    assert shown.explained is shown.entry_at(2)


def test_a_second_click_on_the_same_history_line_hides_it_and_unlights_it(shown):
    shown.apply_findings(HEALTHY)
    click_row(shown, 0)
    click_row(shown, 0)
    assert not shown.help_visible
    assert shown.history.selectedItems() == []


def test_a_history_line_stays_explained_while_the_state_changes(shown):
    shown.apply_findings(HEALTHY)
    rows = [shown.history.item(i).text() for i in range(shown.history.count())]
    row = next(i for i, text in enumerate(rows) if text.endswith('ARM ONLINE'))
    click_row(shown, row)
    shown.apply_findings(ARM_DEAD)
    assert shown.help_label.text().startswith('ARM ONLINE: ')


def test_two_lines_with_the_same_words_are_two_lines(qapp):
    """A camera dropping out twice in a minute is two lines; each explains itself.

    On one clock reading the two entries are EQUAL (a frozen dataclass), so
    only telling them apart by identity passes. With time.time() they
    differed by microseconds, and a version comparing with == passed too.
    """
    at = time.mktime((2026, 11, 11, 14, 5, 30, 0, 0, -1))
    strip = LogStrip(catalog=CATALOG, clock=lambda: at)
    strip.resize(900, 400)
    strip.set_expanded(True)
    strip.show()
    qapp.processEvents()
    try:
        strip.note(codes.SUBSYSTEM_ARM, 'ARM_READY')
        strip.note(codes.SUBSYSTEM_ARM, 'ARM_READY')
        assert strip.entry_at(0) == strip.entry_at(1)
        assert strip.entry_at(0) is not strip.entry_at(1)
        click_row(strip, 0)
        click_row(strip, 1)
        assert strip.help_visible, 'the second line was taken for the first'
        assert strip.explained is strip.entry_at(1)
        assert [strip.history.row(i) for i in strip.history.selectedItems()] == [1]
    finally:
        strip.hide()


def test_clicking_the_newest_line_explains_it(strip):
    strip.apply_findings(HEALTHY)
    strip.note(codes.SUBSYSTEM_ARM, 'ARM_NOT_RESPONDING', codes.ERROR)
    click(strip.latest_label)
    assert strip.explained is strip.model.entries[-1]
    assert strip.help_label.text().startswith('THE ARM IS NOT RESPONDING: ')


def test_clicking_the_top_line_after_a_history_line_explains_the_top_one(shown):
    shown.apply_findings(ARM_DEAD)
    click_row(shown, shown.history.count() - 1)
    click(shown.message_label)
    assert shown.explained is CURRENT
    assert shown.history.selectedItems() == []
    assert shown.help_label.text() == 'Ask a grown-up to restart.  (Manual: Restart the station)'


def test_the_messages_show_they_can_be_clicked(strip):
    assert strip.message_label.cursor().shape() == Qt.PointingHandCursor
    assert strip.latest_label.cursor().shape() == Qt.PointingHandCursor
    assert strip.history.viewport().cursor().shape() == Qt.PointingHandCursor


def test_an_unknown_code_is_survivable(strip):
    strip.apply_findings([Finding(codes.SUBSYSTEM_ARM, codes.WARN, 'BRAND_NEW_CODE')])
    assert strip.message_label.text() == 'BRAND_NEW_CODE'
    click(strip.message_label)
    assert 'BRAND_NEW_CODE' in strip.help_label.text()


def test_an_explanation_shows_all_its_lines_with_the_history_open(qapp):
    """Expanded, the history list has the stretch, and a wrapped help box was
    given one line of its two (29 px of 45 at 700 px wide, 2026-11-11)."""
    long_words = dict(CATALOG)
    long_words['ARM_NOT_RESPONDING'] = dict(
        CATALOG['ARM_NOT_RESPONDING'],
        detail='The arm stopped answering the station. ' * 4 + 'Ask a grown-up to restart.')
    strip = LogStrip(catalog=long_words)
    strip.resize(400, 330)
    strip.set_expanded(True)
    strip.show()
    qapp.processEvents()
    try:
        strip.apply_findings(ARM_DEAD)
        click(strip.message_label)
        for _ in range(3):
            qapp.processEvents()
        label = strip.help_label
        need = label.heightForWidth(label.width())
        assert need > label.fontMetrics().lineSpacing() * 1.5, 'the words fit on one line'
        assert label.height() >= need, (label.height(), need)
    finally:
        strip.hide()


# --- the newest line stands out (2026-11-21) -----------------------------

def lit_rows(strip):
    """Which history rows carry a colour of their own, newest first."""
    return [strip.history.item(row).data(Qt.ForegroundRole) is not None
            for row in range(strip.history.count())]


def test_only_the_newest_history_row_is_lit(strip):
    for code in ('CONTROLLERS_READY', 'ARM_READY', 'CONTROLS_READY'):
        strip.note(codes.SUBSYSTEM_ARM, code)
        lit = lit_rows(strip)
        assert lit == [True] + [False] * (len(lit) - 1), lit
    assert len(lit) == 3, lit
    assert strip.history.item(0).foreground().color().name() == NEWEST_COLOUR


def test_the_newest_row_stays_lit_when_old_rows_are_dropped(qapp):
    from arm_station.health.log_model import MAX_ENTRIES
    strip = LogStrip(catalog=CATALOG)
    for _ in range(MAX_ENTRIES + 3):
        strip.note(codes.SUBSYSTEM_ARM, 'ARM_READY')
    lit = lit_rows(strip)
    assert len(lit) == MAX_ENTRIES, len(lit)
    assert lit == [True] + [False] * (MAX_ENTRIES - 1), lit


def brightest(image, rect) -> int:
    """Return the brightest pixel inside `rect`, as red + green + blue."""
    best = 0
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            colour = image.pixelColor(x, y)
            best = max(best, colour.red() + colour.green() + colour.blue())
    return best


def test_the_newest_lines_draw_brighter_than_the_history(qapp):
    """
    Draw the newest line and the newest row brighter than the older rows.

    Drawn with the real theme: the line under the line at the top, and the
    history's newest row. The theme is set on the strip, not the app, so no
    other test inherits it.
    """
    strip = LogStrip(catalog=CATALOG)
    strip.setStyleSheet(load_stylesheet())
    for code in ('CONTROLLERS_READY', 'ARM_READY', 'CONTROLS_READY'):
        strip.note(codes.SUBSYSTEM_ARM, code)
    strip.set_expanded(True)
    strip.resize(700, 400)
    strip.show()
    try:
        for _ in range(3):
            qapp.processEvents()
        image = strip.grab().toImage()
        viewport = strip.history.viewport()
        corner = viewport.mapTo(strip, viewport.rect().topLeft())

        def row(r):
            rect = strip.history.visualItemRect(strip.history.item(r))
            return brightest(image, rect.translated(corner))

        latest = strip.latest_label
        latest_rect = latest.rect().translated(latest.mapTo(strip, latest.rect().topLeft()))
        older = [row(1), row(2)]
        background = brightest(image, viewport.rect().translated(corner).adjusted(
            0, viewport.height() - 20, 0, 0))
        assert min(older) > background + 100, ('no text in the older rows', older, background)
        assert row(0) > max(older), (row(0), older)
        assert brightest(image, latest_rect) > max(older), (brightest(image, latest_rect), older)
    finally:
        strip.hide()
