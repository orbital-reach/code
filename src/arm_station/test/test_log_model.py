"""The log is a history of events, not a history of ticks.

The supervisor publishes twice a second whether or not anything changed. If
that reached the strip unfiltered, a child would watch identical lines scroll
past forever and the one line that mattered would be gone. These assertions
are what keep that from regressing.
"""

from arm_station.health import codes
from arm_station.health.assessment import Finding
from arm_station.health.log_model import LogModel

CATALOG = {
    'CONTROLLERS_READY': {'title': 'ALL SYSTEMS GO', 'detail': 'Ready.', 'manual': 'What the MISSION LOG says'},
    'ARM_NOT_RESPONDING': {'title': 'THE ARM IS NOT RESPONDING',
                           'detail': 'Ask a grown-up.', 'manual': 'Restart the station'},
    'ARM_READY': {'title': 'ARM ONLINE', 'detail': 'Good.', 'manual': 'What the MISSION LOG says'},
    'CONTROLS_READY': {'title': 'CONTROLS CONNECTED', 'detail': 'Good.', 'manual': 'What the MISSION LOG says'},
}


def finding(subsystem, level, code):
    return Finding(subsystem=subsystem, level=level, code=code)


HEALTHY = [
    finding(codes.SUBSYSTEM_CONTROLLERS, codes.OK, 'CONTROLLERS_READY'),
    finding(codes.SUBSYSTEM_ARM, codes.OK, 'ARM_READY'),
    finding(codes.SUBSYSTEM_INPUT, codes.OK, 'CONTROLS_READY'),
]

ARM_DEAD = [
    finding(codes.SUBSYSTEM_CONTROLLERS, codes.OK, 'CONTROLLERS_READY'),
    finding(codes.SUBSYSTEM_ARM, codes.ERROR, 'ARM_NOT_RESPONDING'),
    finding(codes.SUBSYSTEM_INPUT, codes.OK, 'CONTROLS_READY'),
]


def model():
    return LogModel(catalog=CATALOG)


def test_the_first_message_logs_every_subsystem():
    assert len(model().update(HEALTHY)) == 3


def test_repeating_the_same_state_logs_nothing():
    m = model()
    m.update(HEALTHY)
    assert m.update(HEALTHY) == []
    assert m.update(HEALTHY) == []
    assert len(m.entries) == 3


def test_only_the_subsystem_that_changed_is_logged():
    m = model()
    m.update(HEALTHY)
    new = m.update(ARM_DEAD)
    assert [e.code for e in new] == ['ARM_NOT_RESPONDING']


def test_recovering_logs_again():
    m = model()
    m.update(HEALTHY)
    m.update(ARM_DEAD)
    new = m.update(HEALTHY)
    assert [e.code for e in new] == ['ARM_READY']


def test_the_worst_current_state_is_what_the_strip_shows():
    m = model()
    m.update(ARM_DEAD)
    assert m.worst().code == 'ARM_NOT_RESPONDING'


def test_all_healthy_shows_the_ok_line():
    m = model()
    m.update(HEALTHY)
    assert m.worst().code == 'CONTROLLERS_READY'


def test_history_is_capped():
    # An exhibit runs all day. The list must not grow without bound.
    m = LogModel(catalog=CATALOG, max_entries=4)
    for _ in range(20):
        m.update(HEALTHY)
        m.update(ARM_DEAD)
    assert len(m.entries) == 4


def test_words_come_from_the_catalog():
    entry = model().update(ARM_DEAD)[1]
    assert entry.title == 'THE ARM IS NOT RESPONDING'
    assert entry.detail == 'Ask a grown-up.'
    assert entry.manual == 'Restart the station'


def test_an_unknown_code_falls_back_to_the_code_itself():
    # A supervisor newer than this build must not blank the strip.
    m = model()
    entries = m.update([finding(codes.SUBSYSTEM_ARM, codes.WARN, 'SOMETHING_NEW')])
    assert entries[0].title == 'SOMETHING_NEW'
    assert entries[0].detail == ''


def test_the_real_catalog_covers_everything_assess_can_produce():
    # LogModel's default catalog is the shipped one; nothing it renders
    # should ever fall back to a raw code.
    m = LogModel()
    for code in codes.ALL_CODES:
        entry = m.entry_for(finding(codes.SUBSYSTEM_ARM, codes.OK, code))
        assert entry.title != code, f'{code} rendered as a raw code'
