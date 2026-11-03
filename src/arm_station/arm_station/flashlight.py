"""The flashlight's topics and state words, as the station uses them (D-056).

arm_hardware's flashlight_driver owns the light and defines its topic and
words. They are written again here so the GUI imports nothing from
arm_hardware, which it never has; test_flashlight.py reads the driver's file
and holds the two copies together.

**Two levels, because the two lights follow different arms.** The user,
2026-11-02: "the real flashlight should only be controlled when controlling
the real arm (but the sim flashlight should be controlled in both
scenarios)". So the slider's own level goes to the screen arm's spotlight
always, and RealLight below decides what the real one is sent.
"""

# The slider's level: std_msgs/Float32, 0 dark to 1 full, latched, from the
# GUI. twin_scene's spotlight follows it, whichever arm is flown.
LEVEL_TOPIC = '/station/flashlight/level'
# What the real flashlight should show: the same, while the real arm is
# flown, and 0 otherwise. Latched; flashlight_driver follows it.
REAL_LEVEL_TOPIC = '/station/flashlight/real_level'
# Whether the flashlight's ESP32 answers: std_msgs/String, latched, from
# flashlight_driver, which runs only where flashlight.toml exists.
STATE_TOPIC = '/station/flashlight/state'
ONLINE = 'ONLINE'
OFFLINE = 'OFFLINE'


class RealLight:
    """The real flashlight's level: the slider's while the real arm is flown.

    `publish` is called with each new level, and only when it changes. Until
    the station has said which arm is flown nothing is published; after
    that, flying the screen arm is dark.
    """

    def __init__(self, publish):
        self._publish = publish
        self._level = 0.0
        self._flown = None
        self._sent = None

    def set_level(self, level: float) -> None:
        """The slider moved."""
        self._level = max(0.0, min(1.0, float(level)))
        self._send()

    def set_flown(self, flown: bool) -> None:
        """The real arm is (True) or is not (False) the one being flown."""
        self._flown = bool(flown)
        self._send()

    def _send(self) -> None:
        if self._flown is None:
            return
        wanted = self._level if self._flown else 0.0
        if wanted != self._sent:
            self._sent = wanted
            self._publish(wanted)
