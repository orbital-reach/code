"""The MISSION LOG says what is going on, not only what is wrong.

Events the station sees for itself - a camera coming and going, the camera
computer restarting, a mission moving through its steps - each add one line,
with the time. They never replace the summary line, which stays the
supervisor's "what is wrong right now". All offscreen, with the real catalog,
so a code whose words are missing fails here rather than on the exhibit.
"""

import time

import pytest

from arm_station.cameras import registry as reg
from arm_station.health import codes
from arm_station.health.log_model import (LogModel, MAX_NAME_CHARS, clock_text,
                                          short_name)
from arm_station.missions import model
from arm_station.missions.store import MissionStore
from arm_station.power import sequence as power
from arm_station.ui.shell import ShellController


def titles(strip):
    """History rows without their times, oldest first."""
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


# --- the clock --------------------------------------------------------------

@pytest.mark.parametrize('hour, minute, expected', [
    (0, 7, '12:07 AM'), (9, 30, '9:30 AM'), (12, 0, '12:00 PM'), (14, 5, '2:05 PM'),
])
def test_times_read_like_a_wall_clock(hour, minute, expected):
    at = time.mktime((2026, 9, 29, hour, minute, 0, 0, 0, -1))
    assert clock_text(at) == expected


def test_long_mission_names_are_cut_to_fit():
    assert short_name('Satellite panel') == 'SATELLITE PANEL'
    cut = short_name('Build the whole space station out of tiny parts')
    assert len(cut) == MAX_NAME_CHARS and cut.endswith('…')


# --- the model ----------------------------------------------------------------

def test_an_event_fills_in_its_title_and_is_stamped():
    m = LogModel(clock=lambda: 1234.0)
    entry = m.note(codes.SUBSYSTEM_MISSION, codes.MISSION_STEP, step=2, steps=5)
    assert entry.title == 'STEP 2 OF 5'
    assert entry.at == 1234.0
    assert m.entries == [entry]


def test_events_do_not_change_the_summary_line():
    m = LogModel()
    m.note(codes.SUBSYSTEM_CAMERAS, codes.CAMERA_OFF, codes.WARN, camera='WRIST')
    assert m.worst() is None


def test_the_same_event_twice_is_two_lines():
    m = LogModel()
    for _ in range(2):
        m.note(codes.SUBSYSTEM_MISSION, codes.MISSION_STARTED, mission='ALPHA')
    assert len(m.entries) == 2


def test_a_title_naming_a_value_nobody_passed_is_survivable():
    m = LogModel(catalog={'X': {'title': 'HELLO {nobody}'}})
    assert m.note('mission', 'X').title == 'HELLO {nobody}'


@pytest.mark.parametrize('state', sorted(power.STATES))
def test_every_power_state_logs_real_words_or_nothing(state):
    entry = LogModel().note_power(state)
    if entry is not None:
        assert entry.title != entry.code


def test_a_restart_reads_as_three_lines():
    m = LogModel()
    for state in (power.UP, power.CHECKING, power.STOPPING, power.WAKING,
                  power.BOOTING, power.UP):
        m.note_power(state)
    assert [e.title for e in m.entries] == [
        'CAMERA COMPUTER ON', 'RESTARTING THE CAMERAS',
        'CAMERAS STARTING UP', 'CAMERA COMPUTER ON']


# --- wired into the real windows -------------------------------------------

class Liveness:
    def __init__(self):
        self.live = set()

    def is_live(self, camera_id):
        return camera_id in self.live

    def is_stalled(self, camera_id):
        return False


@pytest.fixture
def shell(qapp, tmp_path):
    store = MissionStore(tmp_path / 'data', seed_dir=tmp_path / 'no_seeds')
    store.save(model.Mission(id='alpha', name='Alpha Run', briefing_text='Go.',
                             steps=(model.Step(text='a'), model.Step(text='b'))),
               new=True)
    cameras = (reg.Camera(id='wrist', label='Wrist'),
               reg.Camera(id='overhead', label='Overhead'))
    return ShellController(mission_store=store, cameras=cameras)


def test_a_mission_is_logged_step_by_step(shell):
    panel = shell.ops_view.mission_panel
    panel.start_mission(panel.select_view.missions_shown[0])
    panel.next_step()
    panel.next_step()
    panel.next_step()
    assert titles(shell.ops_view.log_panel) == [
        'MISSION: ALPHA RUN', 'STEP 1 OF 2', 'STEP 2 OF 2', 'MISSION ACCOMPLISHED']


def test_cameras_are_logged_coming_and_going(shell):
    liveness = Liveness()
    cams = shell.cameras_view
    cams.apply_liveness(liveness)            # nothing live yet: no lines
    assert titles(shell.ops_view.log_panel) == []
    liveness.live = {'wrist'}
    cams.apply_liveness(liveness)
    cams.apply_liveness(liveness)            # unchanged: no second line
    liveness.live = set()
    cams.apply_liveness(liveness)
    assert titles(shell.ops_view.log_panel) == ['WRIST CAMERA ON', 'WRIST CAMERA OFF']


def test_power_reaches_the_button_and_the_log_once(shell):
    shell.set_camera_pi_power(power.UP)
    shell.set_camera_pi_power(power.UP)      # a latched repeat
    assert shell.cameras_view.panel.camera_pi_power == power.UP
    assert titles(shell.ops_view.log_panel) == ['CAMERA COMPUTER ON']
