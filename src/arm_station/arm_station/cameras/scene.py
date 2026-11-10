"""What the SIMULATION views show, and when the cameras window turns to them.

**A mission can bring its own scene** (D-038). A mission's `sim_scene` names
one of arm_gazebo's `config/sim_scenes` files - block stacking, the first -
and from the moment that mission opens until it closes the station names it
on `/station/sim_scene`. The twin's `twin_scene` node builds it, and shows
the twin's default world again on ''. A mission with no scene, which is
every mission made in Options, has the default. The topic is latched, so a
twin started after the mission opened - the SIMULATION switch flipped
later - builds the scene too.

**The cameras window turns by itself**, each time once, on the change, and
never again until the next one: so the operator can turn it back with its
own switch at any time and it stays there.

- To SIMULATION when a mission with a scene opens, since its scene is only
  on the screen - but not while the real arm is flown, below.
- And it follows the arm the controls fly (the operator, 2026-10-31; D-039's
  amendment). SIMULATION when the station opens, since it opens on the arm
  on the screen (D-039): once the stack first says ready, the splash's own
  signal, by when `clock_published` can tell a running simulator from none,
  so a twin is not started beside one. CAMERAS whenever the real arm is
  connected, by SWITCH TO REAL ARM or TURN ARM ON (arm_power reports ON or
  ON_PARKED). SIMULATION again whenever SWITCH TO SIMULATION lands
  (ON_SCREEN). Turning the real arm OFF leaves the window alone, as SHUT
  DOWN does it and the twin would start as the station closes; a tool
  changed, a switch that failed, and the states on the way turn nothing.
  Until 2026-10-31 the window opened on CAMERAS and only a SWITCH TO
  SIMULATION seen live armed the turn back, so the day's first SWITCH TO
  REAL ARM, from the screen arm the station opened on, turned nothing.
- **While the real arm is flown, SIMULATION is locked** (the operator,
  2026-11-10): greyed in the window, and nothing turns to it, the operator
  or a mission's scene. A Mars mission opened by mistake on the real arm
  had turned the window to it, which started the twin. The lock follows the
  same arm as the turns, and is set before them, so SWITCH TO SIMULATION
  lifts it and then shows the views. TURN ARM OFF lifts it too: the arm on
  the screen is flown then, though the window stays on CAMERAS. The open
  mission's scene is still named, latched, for a twin started later.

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


REAL_ARM = 'real'
SCREEN_ARM = 'screen'


class ScreenArmViews:
    """Turns the cameras window to follow the arm the controls fly. See above."""

    def __init__(self, show_simulation, show_cameras, lock_simulation=None):
        self._show_simulation = show_simulation
        self._show_cameras = show_cameras
        # bool -> None: SIMULATION locked while the real arm is flown.
        self._lock_simulation = lock_simulation or (lambda locked: None)
        # D-039: the station opens on the arm on the screen.
        self.arm = SCREEN_ARM
        self._opened = False

    def station_ready(self, ready=True) -> None:
        """The stack said ready. The first time, open on SIMULATION.

        Not on a later ready: a stack swapped by SWITCH TO REAL ARM says it
        again, and arm_power's report turns the window then. Not either if
        the real arm is already flown, as D-040's panel toggle can have it.
        """
        if not ready or self._opened:
            return
        self._opened = True
        if self.arm == SCREEN_ARM:
            self._show_simulation()

    def arm_power_changed(self, state) -> None:
        if state in arm_sequence.CONNECTED:
            arm = REAL_ARM
        elif state == arm_sequence.ON_SCREEN:
            arm = SCREEN_ARM
        elif state == arm_sequence.OFF:
            # The real arm switched off: the screen arm is flown now, but the
            # window stays (above). TURN ARM ON after it turns it to CAMERAS.
            self.arm = SCREEN_ARM
            self._lock_simulation(False)
            return
        else:
            return                  # on the way, failed, or not known yet
        # Before the turn, so SIMULATION is free by the time it is shown.
        self._lock_simulation(arm == REAL_ARM)
        if arm == self.arm:
            return
        self.arm = arm
        if arm == REAL_ARM:
            self._show_cameras()
        else:
            self._show_simulation()
