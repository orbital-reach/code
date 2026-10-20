"""What the SIMULATION views show, and when the cameras window turns to them.

**A mission can bring its own scene** (D-038). A mission's `sim_scene` names
one of arm_gazebo's `config/sim_scenes` files - block stacking, the first -
and from the moment that mission opens until it closes the station names it
on `/station/sim_scene`. The twin's `twin_scene` node builds it, and shows
the twin's default world again on ''. A mission with no scene, which is
every mission made in Options, has the default. The topic is latched, so a
twin started after the mission opened - the SIMULATION switch flipped
later - builds the scene too.

**The cameras window turns to SIMULATION twice by itself**, each time once,
on the change, and never again until the next one: so the operator can turn
it back to CAMERAS at any time and it stays there.

- When a mission with a scene opens, since its scene is only on the screen.
- When SWITCH TO SIMULATION has switched to the arm on the screen (arm_power
  reports TO_SCREEN, then ON_SCREEN), since the real arm is then resting and
  the one being flown is in the simulation. And back to CAMERAS when SWITCH TO
  REAL ARM has connected the real arm again. Only on a change SEEN, never on
  a first report: that is history replayed from a latched topic to a
  restarted station, as control_panel.set_arm_power treats it. And never on
  an ON_SCREEN nobody switched to: the station opening on the screen arm
  (D-039), or a tool changed there.

No Qt and no ROS, like sound/director.py: what to publish and how to turn
the window are handed in, so test_sim_scene.py watches both.
"""

from arm_station.power import arm_sequence

# The scene of the open mission, by name; '' for the default world. Latched.
# arm_gazebo's twin_scene.py subscribes to the same name.
SIM_SCENE_TOPIC = '/station/sim_scene'


def scene_of(mission) -> str:
    """The scene name `mission` brings, or '' for the default."""
    return (getattr(mission, 'sim_scene', None) or '') if mission is not None else ''


class SceneDirector:
    """Publishes the open mission's scene, and shows it when one opens."""

    def __init__(self, publish_scene, show_simulation):
        self._publish = publish_scene         # str -> None
        self._show_simulation = show_simulation   # () -> None
        self.scene = None                     # the last name published, for tests

    def station_started(self) -> None:
        self._set('')

    def mission_opened(self, mission) -> None:
        self._set(scene_of(mission))
        if self.scene:
            self._show_simulation()

    def mission_closed(self) -> None:
        self._set('')

    def _set(self, name) -> None:
        # Every time, even unchanged: a mission opened again starts its scene
        # over, and closing between the two has already published ''.
        self.scene = name
        self._publish(name)


class ScreenArmViews:
    """Turns the cameras window with SWITCH TO SIMULATION and SWITCH TO REAL ARM."""

    def __init__(self, show_simulation, show_cameras):
        self._show_simulation = show_simulation
        self._show_cameras = show_cameras
        self._state = None
        self._was_on_screen = False

    def arm_power_changed(self, state) -> None:
        previous, self._state = self._state, state
        if previous is None or state == previous:
            return
        if state == arm_sequence.ON_SCREEN and previous == arm_sequence.TO_SCREEN:
            self._was_on_screen = True
            self._show_simulation()
        elif state in arm_sequence.CONNECTED and self._was_on_screen:
            self._was_on_screen = False
            self._show_cameras()
        elif state == arm_sequence.OFF:
            # TURN ARM OFF from the screen: the screen arm is still the one
            # flown, so the window stays where it is.
            self._was_on_screen = False
