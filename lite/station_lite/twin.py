"""
Station Lite's twin: the station's SimTwin, with Lite's drawn cameras in place of Gazebo. D-069.

The station's GUI starts its twin, a second Gazebo, when the cameras window
turns to SIMULATION and stops it on the way back (arm_station's
cameras/twin.py: `SimTwin`, driven by `SimulationViews`). It offers that
side only where `twin_available()` finds arm_gazebo's twin launch file,
which Lite's package finder never does (station_lite/paths.py).

So Lite's app hands station_app these in their place, and changes nothing
in the station's code: `twin_available` says yes, and `LiteTwin` keeps
SimTwin's interface, every name station_app and SimulationViews call
(lite/tests/test_twin.py lists SimTwin's and holds them equal), where
starting means Lite's sim_cameras.py draws while its views are watched.
Nothing is launched, and no process is started.
"""


class LiteTwin:
    """SimTwin's interface over Lite's drawn cameras."""

    def __init__(self, cameras):
        self._cameras = cameras
        self.tool = None
        self.last_error = ''

    @property
    def running(self) -> bool:
        return bool(self._cameras.running)

    def partition(self, number: int) -> str:
        return f'station_lite_twin_{number}'

    def start(self) -> bool:
        self._cameras.running = True
        return True

    def stop(self) -> None:
        self._cameras.running = False

    def reap(self) -> None:
        pass

    @property
    def stopping(self) -> bool:
        return False

    def shutdown(self) -> None:
        self.stop()


def available(*_args, **_kwargs) -> bool:
    """twin_available's answer in Lite: its drawn twin is always there."""
    return True
