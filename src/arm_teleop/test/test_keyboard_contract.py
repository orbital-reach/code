# Copyright 2025 bcdav
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
The keyboard and cartesian_teleop must agree on the /joy contract.

The two sides of that contract are written in two different files, and
nothing ties them together except this: keyboard_teleop decides which
button index a key sends, cartesian_teleop decides which index does what.
If they drifted, TAB would quietly do something other than toggle joint
edit, with no error anywhere.

These drive the REAL KeyboardJoyNode with real pygame key events, under
SDL's dummy video driver so no window or display is needed, and capture the
Joy messages it would have published.
"""
import os

from arm_teleop import cartesian_teleop as ct
import pytest


@pytest.fixture
def keyboard():
    # Headless: SDL reads these when the node calls pygame.init(), which is
    # after this runs. No window opens and no display is needed.
    os.environ['SDL_VIDEODRIVER'] = 'dummy'
    os.environ['SDL_AUDIODRIVER'] = 'dummy'
    import pygame
    import rclpy
    from arm_teleop.keyboard_teleop import KeyboardJoyNode

    rclpy.init()
    node = KeyboardJoyNode()
    sent = []
    node.publisher.publish = sent.append     # capture instead of the wire

    def press(key, hold=False):
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))
        if not hold:
            pygame.event.post(pygame.event.Event(pygame.KEYUP, key=key))
        node._tick()
        return sent[-1]

    def release(key):
        pygame.event.post(pygame.event.Event(pygame.KEYUP, key=key))
        node._tick()
        return sent[-1]

    yield pygame, node, press, release, sent
    node.destroy_node()
    pygame.quit()
    rclpy.shutdown()


def test_each_joint_edit_key_sends_the_button_cartesian_teleop_reads(keyboard):
    from arm_teleop.keyboard_teleop import BUTTON_HOLD_PUBLISHES
    pygame, node, press, _, _ = keyboard
    for key, index in ((pygame.K_TAB, ct.BUTTON_JOINT_EDIT),
                       (pygame.K_LEFTBRACKET, ct.BUTTON_JOINT_PREV),
                       (pygame.K_RIGHTBRACKET, ct.BUTTON_JOINT_NEXT),
                       (pygame.K_h, ct.BUTTON_GO_HOME),
                       (pygame.K_SPACE, ct.BUTTON_HALT)):
        buttons = list(press(key).buttons)
        assert buttons[index] == 1, pygame.key.name(key)
        assert sum(buttons) == 1, pygame.key.name(key)
        for _ in range(BUTTON_HOLD_PUBLISHES):   # let this pulse finish
            node._tick()


def test_a_press_is_one_short_pulse(keyboard):
    """
    High for BUTTON_HOLD_PUBLISHES in a row, then clear.

    Several highs so a single dropped best-effort message cannot swallow
    the press; a bounded number so cartesian_teleop's rising-edge detector
    still sees exactly one press rather than a toggle every tick.
    """
    from arm_teleop.keyboard_teleop import BUTTON_HOLD_PUBLISHES
    pygame, node, press, _, sent = keyboard
    press(pygame.K_TAB)
    for _ in range(BUTTON_HOLD_PUBLISHES - 1):
        node._tick()
    highs = [m.buttons[ct.BUTTON_JOINT_EDIT] for m in sent[-BUTTON_HOLD_PUBLISHES:]]
    assert highs == [1] * BUTTON_HOLD_PUBLISHES
    node._tick()
    assert not any(sent[-1].buttons)


def test_losing_focus_releases_held_keys(keyboard, monkeypatch):
    """
    A key released while another window has focus must not stay held.

    Its KEYUP goes to whichever window has focus - RViz, after clicking a
    joint name - so this window never hears it, and the key would read as
    held forever, jogging the arm on its own.
    """
    pygame, node, press, _, sent = keyboard
    assert press(pygame.K_w, hold=True).axes[0] == 1.0
    monkeypatch.setattr(pygame.key, 'get_focused', lambda: False)
    node._tick()
    assert sent[-1].axes[0] == 0.0
    assert not node.focused


def test_w_drives_the_joint_jog_axis_while_held(keyboard):
    """In JOINT_EDIT, w/s jog the selected joint through AXIS_JOINT_JOG."""
    pygame, _, press, release, _ = keyboard
    assert press(pygame.K_w, hold=True).axes[ct.AXIS_JOINT_JOG] == 1.0
    assert release(pygame.K_w).axes[ct.AXIS_JOINT_JOG] == 0.0
    assert press(pygame.K_s, hold=True).axes[ct.AXIS_JOINT_JOG] == -1.0


def test_the_button_array_is_long_enough_for_every_consumed_index(keyboard):
    """A short array reads as "not pressed" downstream - silently."""
    pygame, _, press, _, _ = keyboard
    consumed = (ct.BUTTON_HALT, ct.BUTTON_JOINT_EDIT, ct.BUTTON_JOINT_PREV,
                ct.BUTTON_JOINT_NEXT, ct.BUTTON_GO_HOME)
    assert len(press(pygame.K_TAB).buttons) > max(consumed)


def test_number_keys_send_their_reserved_buttons(keyboard):
    """
    1 2 0 3 4 5 are wired to buttons 0-5 even though nothing consumes them.

    They are reserved for the orientation-lock and assisted-mode work, so a
    future consumer must find them already on the wire in this order.
    """
    from arm_teleop.keyboard_teleop import BUTTON_HOLD_PUBLISHES
    pygame, node, press, _, _ = keyboard
    for key, index in ((pygame.K_1, 0), (pygame.K_2, 1), (pygame.K_0, 2),
                       (pygame.K_3, 3), (pygame.K_4, 4), (pygame.K_5, 5)):
        buttons = list(press(key).buttons)
        assert buttons[index] == 1 and sum(buttons) == 1, pygame.key.name(key)
        for _ in range(BUTTON_HOLD_PUBLISHES):
            node._tick()


def test_every_key_press_is_acknowledged_on_screen(keyboard):
    """
    A key with no visible effect must still visibly register.

    Buttons are momentary, so they never show as "held", and the reserved
    ones do nothing downstream yet. Together that made 1-5 look like keys
    the window was not receiving at all. Keys that are not controls say so,
    rather than being silently ignored.
    """
    pygame, node, press, _, _ = keyboard
    press(pygame.K_1)
    assert 'not wired up yet' in node.last_key_text()
    press(pygame.K_TAB)
    assert 'joint edit' in node.last_key_text()
    press(pygame.K_SLASH)
    assert 'not a control key' in node.last_key_text()


def test_the_help_text_fits_the_window(keyboard):
    """Every line, including the longest status line, fits unclipped."""
    from arm_teleop.keyboard_teleop import BUTTON_LABELS, HELP_LINES, WINDOW_SIZE
    _, node, _, _, _ = keyboard
    lines = list(HELP_LINES) + ['NOT FOCUSED - click this window to type']
    lines += [f'last key: SPACE: {label}' for label in BUTTON_LABELS.values()]
    for line in lines:
        assert 10 + node.font.size(line)[0] <= WINDOW_SIZE[0], line
