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
    pygame.K_SPACE: ' ',
}

# key char -> (axis_index, direction). Two keys share an axis, each
# pushing it to +1.0 or -1.0 while held.
AXIS_KEYS = {
    'w': (0, 1.0), 's': (0, -1.0),   # linear_x: forward / back
    'a': (1, 1.0), 'd': (1, -1.0),   # linear_y: left / right
    'q': (2, 1.0), 'e': (2, -1.0),   # linear_z: up / down
    'u': (3, 1.0), 'o': (3, -1.0),   # angular_x: roll
    'i': (4, 1.0), 'k': (4, -1.0),   # angular_y: pitch
    'j': (5, 1.0), 'l': (5, -1.0),   # angular_z: yaw
}

# key char -> button index. Edge-triggered: high for one publish cycle per press.
BUTTON_KEYS = {
    '1': 0,  # orientation_lock_horizontal
    '2': 1,  # orientation_lock_vertical
    '0': 2,  # orientation_lock_free (clear any lock)
    '3': 3,  # mode_toggle (manual/assisted, future)
    '4': 4,  # next_step (assisted mode, future)
    '5': 5,  # grasp (assisted mode, future)
    ' ': 6,  # halt - latching stop/resume, consumed by cartesian_teleop
}

NUM_AXES = 6
NUM_BUTTONS = 7
TICK_RATE_HZ = 20.0
WINDOW_SIZE = (440, 285)   # one row taller than the 6-line help it started with

HELP_LINES = [
    'arm_teleop keyboard input - keep this window focused',
    '',
    'w/s fwd-back   a/d left-right   q/e up-down',
    'u/o roll   i/k pitch   j/l yaw',
    '1/2/0 lock horiz/vert/free   3/4/5 mode/step/grasp',
    'SPACE = halt / resume',
    'Esc or close window to quit',
]


class KeyboardJoyNode(Node):
    def __init__(self):
        super().__init__('keyboard_joy_node')
        # Best-effort to match cartesian_teleop's subscription: for teleop the
        # newest sample is the only one worth having, and reliable QoS would
        # redeliver a dropped command late rather than dropping it.
        self.publisher = self.create_publisher(Joy, 'joy',
                                               qos_profile_sensor_data)

        self.pressed_keys = set()
        self.button_edge = set()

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
                    self.button_edge.add(ch)
            elif event.type == pygame.KEYUP:
                ch = KEY_TO_CHAR.get(event.key)
                if ch in AXIS_KEYS:
                    self.pressed_keys.discard(ch)

        self._draw()
        self._publish()

    def _draw(self):
        self.screen.fill((22, 22, 26))
        y = 10
        for line in HELP_LINES:
            surf = self.font.render(line, True, (225, 225, 225))
            self.screen.blit(surf, (10, y))
            y += 24

        held = ' '.join(sorted(self.pressed_keys)) or '(none)'
        held_surf = self.font.render(f'held: {held}', True, (120, 220, 140))
        self.screen.blit(held_surf, (10, y + 10))

        pygame.display.flip()

    def _publish(self):
        axes = [0.0] * NUM_AXES
        for ch in self.pressed_keys:
            idx, val = AXIS_KEYS[ch]
            axes[idx] = val  # opposing keys both held: last one wins, fine for now

        buttons = [0] * NUM_BUTTONS
        for ch in self.button_edge:
            buttons[BUTTON_KEYS[ch]] = 1
        self.button_edge.clear()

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
