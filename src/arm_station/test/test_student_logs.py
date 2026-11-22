"""The code catalog and the words behind it must not drift apart.

station-contracts.md makes this test the thing that holds the seam up: a node
publishes a stable code and the GUI looks the words up locally. If a code can
ship with no entry here, a child gets a blank log line and nobody finds out
until an exhibit is running. If an entry can outlive its code, a teacher
rewords text that is never shown again.
"""

import pytest

from arm_station.health import codes

CATALOG = codes.load_catalog()

REQUIRED_KEYS = ('title', 'detail', 'manual')

# The teachers' manual pages a help box may name, by their titles in the
# manual's menu (~/arm_manual, zensical.toml's nav, 2026-11-22). A title
# that is not a page there sends a teacher looking for nothing: rename a
# page in the manual, and rename it here and in student_logs.yaml too.
MANUAL_PAGES = (
    'What the MISSION LOG says',
    'The arm stopped',
    'The arm is floppy',
    'The arm will not switch on',
    'A camera shows no picture',
    'Restart the station',
    'The real arm and the arm on the screen',
)

# The MISSION LOG strip is one line at the bottom of the Ops window. A title
# longer than this wraps or clips, and the child reads half a sentence.
MAX_TITLE_CHARS = 32


@pytest.mark.parametrize('code', codes.ALL_CODES)
def test_every_code_has_catalog_text(code):
    assert code in CATALOG, f'{code} is published but has no student-facing text'


@pytest.mark.parametrize('code', sorted(CATALOG))
def test_every_catalog_entry_has_a_code(code):
    assert code in codes.ALL_CODES, f'{code} has text but no code publishes it'


@pytest.mark.parametrize('code', sorted(CATALOG))
def test_entries_have_every_required_key(code):
    for key in REQUIRED_KEYS:
        assert key in CATALOG[code], f'{code} is missing "{key}"'


@pytest.mark.parametrize('code', sorted(CATALOG))
def test_titles_fit_the_log_strip(code):
    title = CATALOG[code]['title']
    assert title.strip(), f'{code} has an empty title'
    assert len(title) <= MAX_TITLE_CHARS, (
        f'{code} title is {len(title)} chars, over the {MAX_TITLE_CHARS} the '
        f'log strip can show: {title!r}')


@pytest.mark.parametrize('code', sorted(CATALOG))
def test_manual_pages_are_pages_the_manual_has(code):
    page = CATALOG[code]['manual']
    assert page in MANUAL_PAGES, f'{code} names a manual page that is not there: {page!r}'


def test_the_demo_message_says_exactly_what_the_roadmap_promises():
    # station-roadmap.md P1 cites this wording as the demo that proves the
    # health path works end to end. Changing it means changing that demo.
    assert CATALOG[codes.ARM_NOT_RESPONDING]['title'] == 'THE ARM IS NOT RESPONDING'
