"""The flashlight's topics and state words, as the station uses them (D-056).

arm_hardware's flashlight_driver owns the light and defines these. They are
written again here so the GUI imports nothing from arm_hardware, which it
never has; test_flashlight.py reads the driver's file and holds the two
copies together.
"""

# The level the operator asks for: std_msgs/Float32, 0 dark to 1 full,
# latched, published by the GUI. The twin's spotlight follows it too.
LEVEL_TOPIC = '/station/flashlight/level'
# Whether the flashlight's ESP32 answers: std_msgs/String, latched, from
# flashlight_driver, which runs only where flashlight.toml exists.
STATE_TOPIC = '/station/flashlight/state'
ONLINE = 'ONLINE'
OFFLINE = 'OFFLINE'
