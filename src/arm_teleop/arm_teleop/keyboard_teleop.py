#!/usr/bin/env python3
"""
Publish sensor_msgs/Joy from keyboard state via a small pygame window.

Stands in for a real joystick during development. Keep the window
focused while testing - unlike a global hook, this only sees keys typed
into it, which is what makes it work reliably under WSLg (see README.md
for why the original pynput/global-hook approach didn't).

See README.md in this package for the semantic meaning of each axis/
button index - every input device (this one, and later a real joystick/
wheel) must agree on that same layout so nothing downstream needs to
know which device produced the message.
"""
import time

import pygame
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Joy

# pygame key constant -> our semantic key char
KEY_TO_CHAR = {
    pygame.K_w: 'w', pygame.K_s: 's',
    pygame.K_a: 'a', pygame.K_d: 'd',
    pygame.K_q: 'q', pygame.K_e: 'e',
    pygame.K_u: 'u', pygame.K_o: 'o',
    pygame.K_i: 'i', pygame.K_k: 'k',
    pygame.K_j: 'j', pygame.K_l: 'l',
    pygame.K_1: '1', pygame.K_2: '2', pygame.K_0: '0',
    pygame.K_3: '3', pygame.K_4: '4', pygame.K_5: '5',
    pygame.K_7: '7', pygame.K_8: '8', pygame.K_9: '9', pygame.K_MINUS: '-',
    pygame.K_SPACE: ' ',
    pygame.K_TAB: 'tab',
    pygame.K_LEFTBRACKET: '[', pygame.K_RIGHTBRACKET: ']',
    pygame.K_h: 'h', pygame.K_p: 'p',
    # HEAD mode. The arrows go on aiming the head because that is the one
    # thing in this mode that reads as "look around", and , . sit under the
    # right hand next to j k l where the other orientation keys already are.
    pygame.K_LEFT: 'left', pygame.K_RIGHT: 'right',
    pygame.K_UP: 'up', pygame.K_DOWN: 'down',
    pygame.K_COMMA: ',', pygame.K_PERIOD: '.',
    pygame.K_m: 'm', pygame.K_g: 'g', pygame.K_b: 'b',
    # The gripper. One column under the WASD hand: r opens, f toggles,
    # v closes - so it can be worked without letting go of the arm keys.
    pygame.K_r: 'r', pygame.K_f: 'f', pygame.K_v: 'v',
}

# key char -> (axis_index, direction). Two keys share an axis, each
# pushing it to +1.0 or -1.0 while held.
AXIS_KEYS = {
    'w': (0, 1.0), 's': (0, -1.0),   # linear_x: forward / back
    'a': (1, 1.0), 'd': (1, -1.0),   # linear_y: left / right
    'q': (2, 1.0), 'e': (2, -1.0),   # linear_z: up / down
    'u': (3, 1.0), 'o': (3, -1.0),   # angular_x: roll  (HEAD: gripper spin)
    'i': (4, 1.0), 'k': (4, -1.0),   # angular_y: pitch (HEAD: tilt)
    'j': (5, 1.0), 'l': (5, -1.0),   # angular_z: yaw   (HEAD: yaw)
    # HEAD mode's aim axes. Appended past the original six rather than
    # overloading anything, because HEAD needs aiming and moving live at the
    # same time - see the AXIS_HEAD_* block in cartesian_teleop.py. A
    # consumer that only knows six axes never sees these.
    'left': (6, 1.0), 'right': (6, -1.0),   # head turn  (the base swivel)
    'up': (7, 1.0), 'down': (7, -1.0),      # head nod   (the wrist pitch)
    ',': (8, 1.0), '.': (8, -1.0),          # head swing (the wrist yaw)
    # The gripper hold, consumed by gripper_teleop. An axis rather than two
    # buttons because buttons on this contract are momentary pulses, and
    # this has to keep moving for as long as the key is down.
    'r': (9, 1.0), 'v': (9, -1.0),          # gripper: open / close gradually
}

# key char -> button index. Momentary: high for BUTTON_HOLD_PUBLISHES
# publishes per press, and consumers act on the rising edge.
BUTTON_KEYS = {
    '1': 0,   # heading_lock_horizontal - parallel to the ground  (HEAD)
    '2': 1,   # heading_lock_down       - facing the ground       (HEAD)
    '0': 2,   # heading_lock_free       - release it              (HEAD)
    '3': 3,   # mode_toggle (manual/assisted, future)
    '4': 4,   # next_step (assisted mode, future)
    '5': 5,   # grasp (assisted mode, future)
    ' ': 6,   # halt - latching stop/resume, consumed by cartesian_teleop
    'tab': 7,  # joint_edit_toggle - consumed by cartesian_teleop
    '[': 8,   # joint_prev  (JOINT_EDIT)
    ']': 9,   # joint_next  (JOINT_EDIT)
    'h': 10,  # go_home
    'm': 11,  # head_mode_toggle - CARTESIAN <-> HEAD
    'g': 12,  # gravity_lock - level the control frame            (HEAD)
    'b': 13,  # enclosure - enforce the workspace bounds, or don't
    'f': 14,  # gripper_toggle - open fully / close fully (gripper_teleop)
    '7': 15,  # speed_slow
    '8': 16,  # speed_normal - the speed every start begins at
    '9': 17,  # speed_fast
    'p': 18,  # park - HOME, then the slow line into park_positions
    '-': 19,  # speed_fastest - one past fast
}

NUM_AXES = 10
NUM_BUTTONS = 20
TICK_RATE_HZ = 20.0

# Publishes a button stays high per key press, 150 ms at 20 Hz. /joy is
# best-effort, so a press that was high for ONE message was lost outright
# whenever that one message was dropped - one of the reasons TAB seemed not
# to work in the first user test. cartesian_teleop acts on the rising edge
# only, so three highs in a row are still exactly one press.
BUTTON_HOLD_PUBLISHES = 3

# This node stays deliberately ignorant of what a mode IS - it reports key
# presses against the /joy contract and nothing more, which is what lets a
# joystick replace it without anything downstream noticing. So the help
# below describes what each key SENDS, not what the arm will do with it;
# which joint is selected and which mode is live are shown in RViz and in
# cartesian_teleop's log, by the node that actually decides them.
#
# No slashes between key names. "1/2/0" was read as a key list that
# included "/", and pressing "/" then appeared to do nothing.
HELP_LINES = [
    'arm_teleop keyboard input - keep this window focused',
    '',
    'w s  forward, back     a d  left, right     q e  up, down',
    'u o  roll     i k  pitch     j l  yaw',
    'TAB  joint edit on, off     [ ]  previous, next joint',
    'in joint edit, w s turn the selected joint',
    'h  go home     SPACE  halt, resume     Esc  quit',
    'f  gripper open, close     r v  open, close slowly',
    '',
    'm  HEAD MODE on, off - then w s a d q e move where it looks',
    'LEFT RIGHT  turn the head (base swivel)',
    'UP DOWN     nod the head up, down (wrist pitch)',
    ',  .        swing the head sideways (wrist yaw)',
    'u o  spin the gripper (head mode)     i k  tilt   j l  yaw',
    'g  gravity lock: keep forward level',
    '1  Stay upright    2  Point down    0  Free aim   (a lock holds)',
    'b  enclosure limits on, off (off = full reach, no guard)',
    '7 8 9 -  speed: slow, normal, fast, fastest',
    '3 4 5  reserved for later modes - no effect yet',
]

# What the window says a button key did, shown under "held" for a moment
# after each press. Buttons are momentary, so they never appear as held;
# without this, a key with no visible effect - a reserved one especially -
# looked exactly like a key that had not been received at all.
BUTTON_LABELS = {
    '1': 'Stay upright: the head held level',
    '2': 'Point down: the head held facing the ground',
    '0': 'Free aim: heading lock off',
    '3': 'manual / assisted mode (not wired up yet)',
    '4': 'next step (not wired up yet)',
    '5': 'grasp (not wired up yet)',
    ' ': 'halt / resume',
    'tab': 'joint edit on / off',
    '[': 'previous joint',
    ']': 'next joint',
    'h': 'go home',
    'm': 'head mode on / off',
    'g': 'gravity lock (level the control frame)',
    'b': 'enclosure limits on / off',
    'f': 'gripper open / close',
    '7': 'speed: slow',
    '8': 'speed: normal',
    '9': 'speed: fast',
    '-': 'speed: fastest',
}
LAST_KEY_SHOW_S = 2.0

LINE_HEIGHT = 24
# Wide enough for the longest help line, tall enough for the help plus the
# "held" and "last key" lines. test_keyboard_contract checks the text fits.
WINDOW_SIZE = (500, 10 + LINE_HEIGHT * (len(HELP_LINES) + 3))


class KeyboardJoyNode(Node):
    def __init__(self):
        super().__init__('keyboard_joy_node')
        # Best-effort to match cartesian_teleop's subscription: for teleop the
        # newest sample is the only one worth having, and reliable QoS would
        # redeliver a dropped command late rather than dropping it.
        self.publisher = self.create_publisher(Joy, 'joy',
                                               qos_profile_sensor_data)

        self.pressed_keys = set()
        self.button_hold = {}      # key char -> publishes it has left high
        self.focused = True
        self.last_key = None       # (what to say about it, monotonic time)

        pygame.init()
        self.screen = pygame.display.set_mode(WINDOW_SIZE)
        pygame.display.set_caption('arm_teleop keyboard input')
        self.font = pygame.font.SysFont(None, 22)

        self.timer = self.create_timer(1.0 / TICK_RATE_HZ, self._tick)
        self.get_logger().info(
            'Keyboard joy node running - a window opened, click into it '
            'and it must stay focused for keys to register.'
        )

    def _tick(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self._shutdown()
                return
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    self._shutdown()
                    return
                ch = KEY_TO_CHAR.get(event.key)
                if ch in AXIS_KEYS:
                    self.pressed_keys.add(ch)
                elif ch in BUTTON_KEYS:
                    self.button_hold[ch] = BUTTON_HOLD_PUBLISHES
                    name = 'SPACE' if ch == ' ' else ch.upper()
                    self.last_key = (f'{name}: {BUTTON_LABELS[ch]}',
                                     time.monotonic())
                else:
                    self.last_key = (
                        f"'{pygame.key.name(event.key)}' is not a control key",
                        time.monotonic())
            elif event.type == pygame.KEYUP:
                ch = KEY_TO_CHAR.get(event.key)
                if ch in AXIS_KEYS:
                    self.pressed_keys.discard(ch)

        # Keys only reach this window while it has keyboard focus, and
        # clicking a joint name in RViz takes focus away. Say so on screen -
        # in the first user test keys were silently going to RViz. And drop
        # held keys: a key released while another window had focus sends
        # its KEYUP there, so without this it would read as held forever
        # and jog the arm on its own.
        self.focused = pygame.key.get_focused()
        if not self.focused:
            self.pressed_keys.clear()

        self._draw()
        self._publish()

    def _draw(self):
        self.screen.fill((22, 22, 26))
        y = 10
        for line in HELP_LINES:
            surf = self.font.render(line, True, (225, 225, 225))
            self.screen.blit(surf, (10, y))
            y += LINE_HEIGHT

        if self.focused:
            held = ' '.join(sorted(self.pressed_keys)) or '(none)'
            status = self.font.render(f'held: {held}', True, (120, 220, 140))
        else:
            status = self.font.render(
                'NOT FOCUSED - click this window to type', True,
                (255, 90, 90))
        self.screen.blit(status, (10, y + 10))

        text = self.last_key_text()
        if text:
            self.screen.blit(self.font.render(f'last key: {text}', True,
                                              (230, 200, 120)),
                             (10, y + 10 + LINE_HEIGHT))

        pygame.display.flip()

    def last_key_text(self):
        """Describe the most recent non-movement key, for a short while."""
        if self.last_key and (time.monotonic() - self.last_key[1]
                              < LAST_KEY_SHOW_S):
            return self.last_key[0]
        return None

    def _publish(self):
        axes = [0.0] * NUM_AXES
        for ch in self.pressed_keys:
            idx, val = AXIS_KEYS[ch]
            axes[idx] = val  # opposing keys both held: last one wins, fine for now

        buttons = [0] * NUM_BUTTONS
        for ch in list(self.button_hold):
            buttons[BUTTON_KEYS[ch]] = 1
            self.button_hold[ch] -= 1
            if self.button_hold[ch] <= 0:
                del self.button_hold[ch]

        msg = Joy()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.axes = axes
        msg.buttons = buttons
        self.publisher.publish(msg)

    def _shutdown(self):
        self.get_logger().info('Shutting down keyboard node.')
        pygame.quit()
        if rclpy.ok():
            rclpy.shutdown()


def main():
    rclpy.init()
    node = KeyboardJoyNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        pygame.quit()
        if rclpy.ok():
            node.destroy_node()
            rclpy.shutdown()


if __name__ == '__main__':
    main()
