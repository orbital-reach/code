# coding:utf-8
# VENDOR SCRIPT, NEARLY VERBATIM. Source: Elephant Robotics, pymycobot repo,
# demo/handle_control/myCobot280_handle_control.py, branch main, fetched
# 2026-10-28. Every change is marked "ARM_WS EDIT n" and listed in
# docs/vendor-gamepad-test.md. Nothing else differs from the vendor's file.
# It is meant to run ON the arm's Jetson (python3.8, pymycobot 4.0.4b5),
# with the Logitech F310 (switch on X) in the arm's USB port, and with our
# relay and the station stack stopped: it opens /dev/ttyTHS1 itself.
# ARM_WS EDIT 5: --speed N, the jog speed every jog_coord below is sent at
# (the vendor's is a fixed 50). Read before anything else, so a bad value
# never opens the serial port. 1-50: 50 is the vendor's own, and what
# jog_coord's numbers mean in mm/s or deg/s has never been measured, so
# nothing above it is offered. The two pose buttons stay at the vendor's 50.
import argparse
_args = argparse.ArgumentParser(description="Elephant's F310 jog script, ARM_WS copy")
_args.add_argument('--speed', type=int, default=50, help='jog speed, 1-50 (vendor: 50)')
JOG_SPEED = _args.parse_args().speed
if not 1 <= JOG_SPEED <= 50:
    _args.error('--speed must be 1-50, got %d' % JOG_SPEED)
print("jog speed %d" % JOG_SPEED)

import pygame
import sys
import time
from pymycobot import MyCobot280
# ARM_WS EDIT 2: get_port_list import dropped; it is only used for Windows.
import platform
import threading

IS_LINUX = "linux" in platform.platform().lower()
IS_WINDOWS = platform.system() == "Windows"

# ARM_WS EDIT 1: the RPi.GPIO block is removed. It drives a Raspberry Pi's
# header pins for a vacuum pump; the Jetson arm has neither. The pump buttons
# below now only print.
GPIO = None

# Initialize MyCobot280 with serial port and baud rate
# ARM_WS EDIT 2: the Jetson arm's port (the vendor's Linux line opens a Pi's
# /dev/ttyAMA0, which does not exist here). Same baud as theirs.
mc = MyCobot280('/dev/ttyTHS1', 1000000)

init_angles = [0, 0, -90, 0, 0, 0]
go_home = [0, 0, 0, 0, 0, 0]

# Initialize Pygame and joystick modules
pygame.init()
pygame.joystick.init()
button_pressed = False
hat_pressed = False
previous_state = [0, 0, 0, 0, 0, 0]

if IS_WINDOWS:
    AXIS_MAP = {
        'x': 1,
        'y': 0,
        'z': 3,
        'rz': 2,
    }
    RELEASE_AXIS = 4
    POWER_AXIS = 5
else:
    AXIS_MAP = {
        'x': 1,
        'y': 0,
        'z': 4,
        'rz': 3,
    }
    # ARM_WS EDIT 3: on an F310 under Linux, axis 2 is the LEFT TRIGGER and 5
    # the RIGHT one. Squeezed fully, the vendor's code releases every servo
    # (the arm goes limp) or powers on. Both are set to axes that do not
    # exist, so neither can fire.
    RELEASE_AXIS = -1
    POWER_AXIS = -1

BUTTON_MAP = {
    'gripper_open': 2,
    'gripper_close': 3,
    'pump_on': 0,
    'pump_off': 1,
    'to_init': 5,
    'to_home': 4,
}


# Function to turn on the vacuum pump (electromagnetic valve)
def pump_on():
    # 打开电磁阀
    if GPIO is None:  # ARM_WS EDIT 1
        print("pump_on: no pump on this arm")
    elif IS_LINUX:
        GPIO.output(20, 0)
    else:
        mc.set_basic_output(5, 0)
        time.sleep(0.05)


# Function to turn off the vacuum pump (close electromagnetic valve and open release)
def pump_off():
    if GPIO is None:  # ARM_WS EDIT 1
        print("pump_off: no pump on this arm")
    elif IS_LINUX:
        # Close valve
        GPIO.output(20, 1)
        time.sleep(0.05)
        # Open release valve
        GPIO.output(21, 0)
        time.sleep(1)
        GPIO.output(21, 1)
        time.sleep(0.05)
    else:
        # Close valve
        mc.set_basic_output(5, 1)
        time.sleep(0.05)
        # Open release valve
        mc.set_basic_output(2, 0)
        time.sleep(1)
        mc.set_basic_output(2, 1)
        time.sleep(0.05)


# Function to safely stop the robot (used in a thread)
def safe_stop():
    try:
        mc.stop()
        time.sleep(0.02)
    except Exception as e:
        print("stop 出错：", e)


# Handler for joystick input events
def joy_handler():
    global button_pressed
    global hat_pressed
    global previous_state
    # Joystick axis movement (analog stick)
    if event.type == pygame.JOYAXISMOTION:
        axis = event.axis
        value = round(event.value, 2)
        if abs(value) > 0.1:
            flag = True
            previous_state[axis] = value
            if axis == AXIS_MAP['y'] and value == -1.00:
                mc.jog_coord(2, 1, JOG_SPEED)
            elif axis == AXIS_MAP['y'] and value == 1.00:
                mc.jog_coord(2, 0, JOG_SPEED)
            if axis == AXIS_MAP['x'] and value == 1.00:
                mc.jog_coord(1, 0, JOG_SPEED)
            elif axis == AXIS_MAP['x'] and value == -1.00:
                mc.jog_coord(1, 1, JOG_SPEED)
            if axis == AXIS_MAP['z'] and value == 1.00:
                mc.jog_coord(3, 1, JOG_SPEED)
            elif axis == AXIS_MAP['z'] and value == -1.00:
                mc.jog_coord(3, 0, JOG_SPEED)
            if axis == AXIS_MAP['rz'] and value == 1.00:
                mc.jog_coord(6, 1, JOG_SPEED)
            elif axis == AXIS_MAP['rz'] and value == -1.00:
                mc.jog_coord(6, 0, JOG_SPEED)
            # Axis RELEASE_AXIS for servo release
            elif axis == RELEASE_AXIS and value == 1.00:
                mc.release_all_servos()
                time.sleep(0.03)
            # Axis POWER_AXIS to power on
            elif axis == POWER_AXIS and value == 1.00:
                mc.power_on()
                time.sleep(0.03)
        else:
            if previous_state[axis] != 0:
                # mc.stop()
                threading.Thread(target=safe_stop).start()
                previous_state[axis] = 0
    # Joystick button pressed
    elif event.type == pygame.JOYBUTTONDOWN:
        if joystick.get_button(BUTTON_MAP['gripper_open']):
            mc.set_gripper_state(0, 100)
        elif joystick.get_button(BUTTON_MAP['gripper_close']):
            mc.set_gripper_state(1, 100)
        elif joystick.get_button(BUTTON_MAP['pump_on']):
            pump_on()
        elif joystick.get_button(BUTTON_MAP['pump_off']):
            pump_off()
        elif joystick.get_button(BUTTON_MAP['to_init']):
            mc.send_angles(init_angles, 50)
            time.sleep(2)
        elif joystick.get_button(BUTTON_MAP['to_home']):
            mc.send_angles(go_home, 50)
            time.sleep(3)
    # D-Pad (HAT) movement
    elif event.type == pygame.JOYHATMOTION:
        hat_value = joystick.get_hat(0)
        if hat_value == (0, -1):
            mc.jog_coord(4, 0, JOG_SPEED)
        elif hat_value == (0, 1):
            mc.jog_coord(4, 1, JOG_SPEED)
        elif hat_value == (-1, 0):
            mc.jog_coord(5, 1, JOG_SPEED)
        elif hat_value == (1, 0):
            mc.jog_coord(5, 0, JOG_SPEED)
        if hat_value != (0, 0):
            hat_pressed = True
        else:
            if hat_pressed:
                # mc.stop()
                threading.Thread(target=safe_stop).start()
                hat_pressed = False


# Initialize joystick if detected
if pygame.joystick.get_count() > 0:
    joystick = pygame.joystick.Joystick(0)
    joystick.init()
else:
    print("没有检测到手柄")
    pygame.quit()
    sys.exit()
# Main loop to process events
running = True
# ARM_WS EDIT 4: stop the arm when this script ends. The vendor's loop has no
# exit path: Ctrl-C while a jog is running would leave the firmware jogging.
try:
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            joy_handler()
finally:
    try:
        mc.stop()
    except Exception as e:
        print("stop on exit failed:", e)
    pygame.quit()
