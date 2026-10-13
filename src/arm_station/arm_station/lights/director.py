"""Which lighting the room should show, as the station moves between missions.

The user's rules (D-030): dim white when the station starts and whenever a
mission is closed; a mission's own lighting from the moment it is opened;
and the editor's TEST LIGHTS shows what is being edited until the editor
closes, which is a mission closing like any other.

No Qt and no ROS: `publish` is handed in, a list of StripRequests per call,
so test_lights_station.py can watch what would have been sent. A machine
with no lights.toml (`settings` None) publishes nothing at all.
"""

from arm_station.lights.scene import requests_for


class LightingDirector:

    def __init__(self, settings, publish):
        self.settings = settings
        self._publish = publish
        self.shown = None   # the last requests published, for tests and the curious

    @property
    def available(self) -> bool:
        return self.settings is not None

    def station_started(self) -> None:
        self._show(None)

    def mission_opened(self, mission) -> None:
        self._show(mission.lighting)

    def mission_closed(self) -> None:
        self._show(None)

    def test(self, lighting) -> None:
        """The editor's TEST LIGHTS: show `lighting` now, saved or not."""
        self._show(lighting)

    def _show(self, lighting) -> None:
        if self.settings is None:
            return
        self.shown = requests_for(lighting, self.settings)
        self._publish(self.shown)
