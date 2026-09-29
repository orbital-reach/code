"""Restarting the camera Pi: the order of events, and the button that asks for it.

The sequence runs against a fake Pi with a stepped clock, so none of these
sleep, ping or SSH anywhere. What the real node does against the real Pi is
recorded in docs/remote-power.md section 14.
"""

import pytest
from rclpy.qos import DurabilityPolicy

from arm_station.power import sequence as power
from arm_station.power.camera_pi_power import REQUEST, read_web_password
from arm_station.ui.camera_view import (RESTART_TEXT, RESTARTING_TEXT,
                                        TURN_ON_TEXT, CamerasPanel)


class FakePi:
    """A Pi that halts `halts_after` seconds after shutdown and boots
    `boots_after` seconds after a press that lands once it has halted."""

    def __init__(self, up=True, waker=True, refuses=False, halts_after=10.0,
                 boots_after=60.0, presses_work=True, lost_presses=0):
        self.t = 0.0
        self.up = up
        self.waker = waker
        self.refuses = refuses
        self.halts_after = halts_after
        self.boots_after = boots_after
        self.presses_work = presses_work
        self.lost_presses = lost_presses
        self.calls = []
        self._down_at = None
        self._up_at = None

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def answers(self):
        if self._down_at is not None and self.t >= self._down_at:
            self.up, self._down_at = False, None
        if self._up_at is not None and self.t >= self._up_at:
            self.up, self._up_at = True, None
        return self.up

    def waker_ready(self):
        self.calls.append('check')
        return self.waker

    def shutdown(self):
        self.calls.append('shutdown')
        if self.refuses:
            raise power.ShutdownRefused('sudo: a password is required')
        self._down_at = self.t + self.halts_after

    def press(self):
        self.calls.append('press')
        if not self.presses_work:
            return False
        if self.lost_presses:
            self.lost_presses -= 1
            return True
        if not self.answers():
            self._up_at = self.t + self.boots_after
        return True


def run(pi):
    states = []
    last = power.restart(pi, states.append)
    return last, states


def test_a_running_pi_is_shut_down_then_woken():
    pi = FakePi()
    last, states = run(pi)
    assert last == power.UP
    assert states == [power.CHECKING, power.STOPPING, power.WAKING,
                      power.BOOTING, power.UP]
    assert pi.calls == ['check', 'shutdown', 'press']


def test_the_esp32_is_checked_before_anything_is_shut_down():
    """Otherwise an unplugged ESP32 turns a restart into a Pi left off."""
    pi = FakePi(waker=False)
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER
    assert pi.calls == ['check']
    assert pi.up


def test_a_pi_that_is_already_off_is_only_woken():
    pi = FakePi(up=False)
    last, states = run(pi)
    assert last == power.UP
    assert power.STOPPING not in states
    assert pi.calls == ['check', 'press']


def test_a_refused_shutdown_stops_at_once_and_presses_nothing():
    pi = FakePi(refuses=True)
    last, _ = run(pi)
    assert last == power.FAILED_SHUTDOWN
    assert 'press' not in pi.calls


def test_a_pi_that_never_goes_quiet_is_not_pressed():
    pi = FakePi(halts_after=power.STOP_TIMEOUT_S * 10)
    last, _ = run(pi)
    assert last == power.FAILED_SHUTDOWN
    assert 'press' not in pi.calls


def test_a_press_lost_before_the_halt_finished_is_pressed_again():
    """Ping goes quiet before the Pi halts; a pulse in that gap does nothing."""
    pi = FakePi(lost_presses=1)
    last, _ = run(pi)
    assert last == power.UP
    assert pi.calls.count('press') == 2


def test_it_gives_up_after_the_last_press():
    pi = FakePi(lost_presses=power.WAKE_TRIES)
    last, _ = run(pi)
    assert last == power.FAILED_BOOT
    assert pi.calls.count('press') == power.WAKE_TRIES


def test_a_press_the_esp32_refuses_stops_the_sequence():
    pi = FakePi(up=False, presses_work=False)
    last, _ = run(pi)
    assert last == power.FAILED_NO_WAKER


def test_every_reported_state_has_a_code():
    for pi in (FakePi(), FakePi(up=False), FakePi(waker=False),
               FakePi(refuses=True), FakePi(lost_presses=power.WAKE_TRIES)):
        _, states = run(pi)
        assert set(states) <= power.STATES


def test_the_request_topic_is_never_latched():
    """A latched request would restart the Pi every time the node restarted."""
    assert REQUEST.durability != DurabilityPolicy.TRANSIENT_LOCAL


def test_the_web_password_comes_from_the_secrets_file(tmp_path):
    secrets = tmp_path / 'secrets.yaml'
    secrets.write_text('wifi_ssid: "x"\nweb_password: "s3cret"\n')
    assert read_web_password(secrets) == 's3cret'
    assert read_web_password(tmp_path / 'missing.yaml') is None
    secrets.write_text('wifi_ssid: "x"\n')
    assert read_web_password(secrets) is None


# --- the button -------------------------------------------------------------

@pytest.fixture
def panel(qapp):
    return CamerasPanel(())


def test_with_no_node_the_button_cannot_be_pressed(panel):
    assert panel.camera_pi_power is None
    assert not panel.restart_button.isEnabled()
    assert not panel.request_restart()


def test_an_up_pi_offers_a_restart(panel):
    asked = []
    panel.restart_requested.connect(lambda: asked.append(True))
    panel.set_camera_pi_power(power.UP)
    assert panel.restart_button.isEnabled()
    assert panel.restart_button.text() == RESTART_TEXT
    assert panel.request_restart()
    assert asked == [True]


def test_an_off_pi_offers_to_turn_on(panel):
    panel.set_camera_pi_power(power.OFF)
    assert panel.restart_button.text() == TURN_ON_TEXT
    assert panel.restart_button.isEnabled()


@pytest.mark.parametrize('state', sorted(power.BUSY))
def test_a_restart_under_way_cannot_be_asked_for_again(panel, state):
    panel.set_camera_pi_power(state)
    assert panel.restart_button.text() == RESTARTING_TEXT
    assert not panel.restart_button.isEnabled()
    assert not panel.request_restart()
    assert panel.power_label.text()


@pytest.mark.parametrize('state', sorted(power.FAILED))
def test_a_failure_says_so_and_can_be_retried(panel, state):
    panel.set_camera_pi_power(state)
    assert panel.power_label.text()
    assert panel.restart_button.isEnabled()


def test_the_click_asks_first(panel, monkeypatch):
    """A child tapping the button by accident must not blank every camera."""
    asked = []
    panel.restart_requested.connect(lambda: asked.append(True))
    panel.set_camera_pi_power(power.UP)
    monkeypatch.setattr(panel, '_confirm_restart', lambda: False)
    panel.restart_button.click()
    assert asked == []
    monkeypatch.setattr(panel, '_confirm_restart', lambda: True)
    panel.restart_button.click()
    assert asked == [True]
