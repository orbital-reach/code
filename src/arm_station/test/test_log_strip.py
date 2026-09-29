"""The strip a child actually reads, driven headlessly.

Everything here runs under QT_QPA_PLATFORM=offscreen (conftest sets it), which
is invariant 3 in station-contracts.md and the reason the help panel is inline
rather than a modal dialog.
"""

import time

import pytest

from arm_station.health import codes
from arm_station.health.assessment import Finding
from arm_station.ui.log_strip import IDLE_TEXT, LogStrip

CATALOG = {
    'CONTROLLERS_READY': {'title': 'ALL SYSTEMS GO', 'detail': 'Ready to fly.', 'manual_page': 1},
    'ARM_NOT_RESPONDING': {'title': 'THE ARM IS NOT RESPONDING',
                           'detail': 'Ask a grown-up to restart.', 'manual_page': 3},
    'ARM_READY': {'title': 'ARM ONLINE', 'detail': 'All good.', 'manual_page': 1},
    'CONTROLS_READY': {'title': 'CONTROLS CONNECTED', 'detail': 'All good.', 'manual_page': 1},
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


# --- help ----------------------------------------------------------------

def test_help_starts_hidden(strip):
    assert not strip.help_visible


def test_the_help_button_explains_the_current_line(strip):
    strip.apply_findings(ARM_DEAD)
    strip.help_button.click()
    assert strip.help_visible
    assert 'Ask a grown-up to restart.' in strip.help_label.text()


def test_help_cites_the_manual_page(strip):
    # The printed manual and the screen have to agree. contracts section 3.
    strip.apply_findings(ARM_DEAD)
    strip.help_button.click()
    assert 'Manual page 3' in strip.help_label.text()


def test_help_follows_the_state_while_it_is_open(strip):
    strip.apply_findings(ARM_DEAD)
    strip.help_button.click()
    strip.apply_findings(HEALTHY)
    assert 'Ready to fly.' in strip.help_label.text()


def test_help_toggles_off(strip):
    strip.help_button.click()
    strip.help_button.click()
    assert not strip.help_visible


def test_help_before_any_diagnostics_does_not_crash(strip):
    strip.help_button.click()
    assert strip.help_label.text()


def test_an_unknown_code_is_survivable(strip):
    strip.apply_findings([Finding(codes.SUBSYSTEM_ARM, codes.WARN, 'BRAND_NEW_CODE')])
    assert strip.message_label.text() == 'BRAND_NEW_CODE'
    strip.help_button.click()
    assert 'BRAND_NEW_CODE' in strip.help_label.text()
