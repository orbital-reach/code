"""The enclosure door's lines in the log (D-061).

The door's switch is on the flashlight's ESP32, and flashlight_driver says
what it reads on /station/door/state. Offscreen.
"""

import ast
from pathlib import Path

import pytest

from arm_station import door
from arm_station.ui.shell import ShellController

DRIVER = (Path(__file__).resolve().parents[2]
          / 'arm_hardware' / 'arm_hardware' / 'flashlight_driver.py')


def constants(path):
    """The module-level string and number constants in a source file."""
    found = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                found[target.id] = node.value.value
    return found


def test_the_gui_names_the_drivers_door_topic_and_words():
    """arm_station imports nothing from arm_hardware, so it keeps its own
    copy; read from the driver's source, not an installed copy of it."""
    driver = constants(DRIVER)
    assert door.STATE_TOPIC == driver['DOOR_TOPIC']
    assert door.OPEN == driver['DOOR_OPEN']
    assert door.CLOSED == driver['DOOR_CLOSED']
    assert door.UNKNOWN == driver['DOOR_UNKNOWN']


def titles(strip):
    rows = [strip.history.item(i).text() for i in range(strip.history.count())]
    return [row.split('   ', 1)[1] for row in reversed(rows)]


@pytest.fixture
def shell(qapp):
    return ShellController()


def test_open_and_shut_are_logged_once_each_change(shell):
    shell.note_door(door.CLOSED)
    shell.note_door(door.CLOSED)             # a latched repeat
    shell.note_door(door.OPEN)
    shell.note_door(door.OPEN)
    shell.note_door(door.CLOSED)
    assert titles(shell.ops_view.log_panel) == [
        'THE DOOR IS SHUT', 'THE DOOR IS OPEN', 'THE DOOR IS SHUT']


def test_unknown_logs_nothing_and_the_door_is_said_again_after_it(shell):
    shell.note_door(door.OPEN)
    shell.note_door(door.UNKNOWN)
    shell.note_door(door.OPEN)
    assert titles(shell.ops_view.log_panel) == [
        'THE DOOR IS OPEN', 'THE DOOR IS OPEN']


def test_a_word_it_does_not_know_logs_nothing_and_is_not_kept(shell):
    shell.note_door(door.OPEN)
    shell.note_door('AJAR')
    shell.note_door(door.OPEN)
    assert titles(shell.ops_view.log_panel) == ['THE DOOR IS OPEN']
