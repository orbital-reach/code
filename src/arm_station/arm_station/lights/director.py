"""Which lighting the room should show, as the station moves between missions.

The user's rules (D-030): the lighting between missions when the station
starts and whenever a mission is closed; a mission's own lighting from the
moment it is opened; and the editor's TEST LIGHTS shows what is being edited
until the editor closes, which is a mission closing like any other.

The lighting between missions is the one chosen in Options (lights/idle.py,
2026-10-30), and the usual dim white from lights.toml until one is. A
mission with no lighting of its own shows the usual dim white, not the
lighting between missions, as a mission with no song of its own is silent
rather than playing the song between missions (D-033).

**The control panel's switch 4 can put the room dark** (D-071, `set_enabled`):
off, every strip is sent dark whatever is asked for, TEST LIGHTS included,
and the lighting asked for is kept; on, it is shown again. The 2026-10-15
plan's words: "on, the lights do what the mission or the default white
says; off, dark whatever the mission says. A fun control, not a power
switch": the strips' plug stays on.

No Qt and no ROS: `publish` is handed in, a list of StripRequests per call,
so test_lights_station.py can watch what would have been sent. A machine
with no lights.toml (`settings` None) publishes nothing at all.
"""

from arm_station.lights.plan import StripRequest
from arm_station.lights.scene import requests_for


class LightingDirector:

    def __init__(self, settings, publish, idle_lighting=lambda: None):
        self.settings = settings
        self._publish = publish
        # () -> the lighting between missions, a model.Lighting, or None for
        # the usual dim white. Asked each time, so a new choice is used.
        self._idle_lighting = idle_lighting
        self._mission_open = False
        self.shown = None   # the last requests published, for tests and the curious
        self._enabled = True
        # The lighting last asked for, shown again when switch 4 comes on.
        self._asked = None
        self._asked_any = False

    @property
    def available(self) -> bool:
        return self.settings is not None

    def station_started(self) -> None:
        self._mission_open = False
        self._show(self._idle_lighting())

    def mission_opened(self, mission) -> None:
        self._mission_open = True
        self._show(mission.lighting)

    def mission_closed(self) -> None:
        self._mission_open = False
        self._show(self._idle_lighting())

    def idle_changed(self) -> None:
        """Options' lighting between missions was saved, or its window closed.

        Shown at once unless a mission is open. Also sent after Cancel, so a
        TEST LIGHTS in that window does not outlast it.
        """
        if not self._mission_open:
            self._show(self._idle_lighting())

    def test(self, lighting) -> None:
        """TEST LIGHTS, in the editor or in Options: show `lighting` now, saved or not."""
        self._show(lighting)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        """Switch 4: the lighting asked for (True), or every strip dark."""
        on = bool(on)
        if on == self._enabled:
            return
        self._enabled = on
        if self._asked_any:
            self._show(self._asked)

    def _show(self, lighting) -> None:
        if self.settings is None:
            return
        self._asked, self._asked_any = lighting, True
        if self._enabled:
            self.shown = requests_for(lighting, self.settings)
        else:
            self.shown = [StripRequest(s.id, self.settings.default_color, 0.0)
                          for s in self.settings.strips]
        self._publish(self.shown)
