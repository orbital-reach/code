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

REQUIRED_KEYS = ('title', 'detail', 'manual_page')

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
def test_manual_pages_are_numbers(code):
    page = CATALOG[code]['manual_page']
    assert isinstance(page, int), f'{code} manual_page is not a number: {page!r}'
    assert page > 0


def test_the_demo_message_says_exactly_what_the_roadmap_promises():
    # station-roadmap.md P1 cites this wording as the demo that proves the
    # health path works end to end. Changing it means changing that demo.
    assert CATALOG[codes.ARM_NOT_RESPONDING]['title'] == 'THE ARM IS NOT RESPONDING'
