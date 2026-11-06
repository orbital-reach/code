"""The enclosure door's topic and words, as the station uses them (D-061).

The door's magnetic switch is wired to the flashlight's ESP32, so
arm_hardware's flashlight_driver reads it and defines its topic and words.
They are written again here so the GUI imports nothing from arm_hardware,
which it never has; test_door.py reads the driver's file and holds the two
copies together.

**Shown, not yet acted on.** The control panel's plan (control-panel.md s3)
has the real arm freeze while the door is open; nothing does that yet.
"""

# What the board last said about the door: std_msgs/String, latched, from
# flashlight_driver, which runs only where flashlight.toml exists. UNKNOWN
# when the board is not answering, or has no door in its firmware.
STATE_TOPIC = '/station/door/state'
OPEN = 'OPEN'
CLOSED = 'CLOSED'
UNKNOWN = 'UNKNOWN'
