"""
Station Lite: the station's own GUI, flying the screen arm, in one process. D-069.

    python3 lite/run_lite.py            # what a school laptop will run

What it does, in order:

1. Points the station's files into Lite's own folder (home.py), before any of
   the station's code is loaded.
2. Starts rclpy, Lite's own (lite/standins, first on the path: run_lite.py
   puts it there), so nothing that follows can reach a ROS graph.
3. Starts the robot side on a thread of its own (stack.py): the screen arm,
   the station's cartesian_teleop and gripper_teleop, and the supervisor.
4. Runs the station's own `station_app.main()`, whose bridge finds rclpy
   already up and joins it.

When the window closes, the robot side is stopped and rclpy shut down.
"""

import os
from pathlib import Path
import sys
import time

from station_lite import home as lite_home
from station_lite import stack as lite_stack


# What each stand-in's names are made of: a name the module must hand on
# from Lite's own code (lite/standins).
OWN = {'rclpy': ('init', 'station_lite.ros.core'), 'PyKDL': ('Chain', 'station_lite.kdl')}


def check_path() -> None:
    """Refuse to start unless rclpy and PyKDL are Lite's own: never a real ROS.

    Asked of what each module holds, not of where its file is: packaged, a
    real rclpy would sit in the package just where the stand-in does, had
    it been built from a shell with ROS in it (lite/packaging).
    """
    import PyKDL
    import rclpy
    for module in (rclpy, PyKDL):
        name, home = OWN[module.__name__]
        made_in = getattr(getattr(module, name, None), '__module__', None)
        if made_in != home:
            where = getattr(module, '__file__', None)
            raise RuntimeError(f'{module.__name__} is not Station Lite\'s own: {where} '
                               f'({name} from {made_in})')


def choose_tool(config_home) -> str:
    """The tool the station's own file says, or Lite's default where it says none Lite flies."""
    from arm_station.power.tool import read_tool
    tool = read_tool(config_home)
    if tool is None or tool not in lite_stack.TOOL_ARGS:
        return lite_stack.DEFAULT_TOOL
    return tool


def stand_in_for_gazebo_and_rviz(station_app, stack) -> None:
    """Hand the station's GUI Lite's drawn ARM VIEW and twin, in RViz's and Gazebo's places.

    The station's code is unchanged: these are the names it looks up as it
    builds the window (ui/views.py builds `EmbeddedRvizView()`, station_app
    `SimTwin()` and asks `twin_available()`), each given Lite's own.
    """
    from arm_station.ui import views
    from station_lite import arm_view
    from station_lite import twin as lite_twin
    views.EmbeddedRvizView = lambda: arm_view.DrawnArmView(stack.view_source, stack.scene)
    station_app.SimTwin = lambda: lite_twin.LiteTwin(stack.sim_cameras)
    station_app.twin_available = lite_twin.available


def fit_for_a_laptop(station_app, stack, config_home) -> None:
    """One window, no camera views, and no control that needs the trailer (laptop.py).

    The GUI is built with no cameras (the ARM VIEW is Lite's one view), and
    the window is fitted as it is shown: the shell's class is wrapped where
    station_app looks it up, as a subclass of whatever is there now.
    """
    from station_lite import laptop
    laptop.write_station_config(config_home)
    cameras = station_app.open_cameras
    station_app.open_cameras = lambda: laptop.lite_cameras(cameras())
    base = station_app.ShellController

    class LiteShell(base):
        def show_all(self, *args, **kwargs):
            super().show_all(*args, **kwargs)
            self.lite_hidden = laptop.fit(self)
            from station_lite import block_pane
            self.lite_blocks = block_pane.add_to(
                self, stack.blocks, lite_home.lite_home(),
                lambda: BLOCK_CODE_SWITCH[-1] if BLOCK_CODE_SWITCH else None)
            selftest(self, stack)
    station_app.ShellController = LiteShell


# The station's BLOCK CODE switch, as station_app makes it (stand_in_for_turbowarp).
BLOCK_CODE_SWITCH = []


class NoTurboWarp:
    """TurboWarpLauncher's calls, starting nothing: Lite's blocks are its own (block_pane.py)."""

    def __init__(self, *args, **kwargs):
        pass

    @property
    def running(self) -> bool:
        return False

    def start(self) -> bool:
        return True


def stand_in_for_turbowarp() -> None:
    """Block code in Lite's own pane, through the station's BLOCK CODE switch, with no TurboWarp.

    station_app builds its BLOCK CODE switch (ui/block_code.py) with a
    TurboWarp launcher, and lets the program's feed reach the CONTROLS only
    while it is on and the controls fly the arm on the screen. In Lite there
    is no TurboWarp and no real arm: the launcher starts nothing, this
    machine is one that cannot have the real arm (ARM_STATION_REAL_ARM, the
    variable run_station.sh sets, read by station_app for the switch alone),
    and the switch made is kept for block_pane.py to turn.
    """
    from arm_station.blocks import launcher
    from arm_station.ui import block_code
    os.environ['ARM_STATION_REAL_ARM'] = 'false'
    launcher.TurboWarpLauncher = NoTurboWarp
    base = block_code.BlockCode

    class KeptBlockCode(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            BLOCK_CODE_SWITCH.append(self)
            # Let go of it as the app quits: kept here, it would outlive Qt
            # (docs/station-lite.md s9, "A crash at exit").
            from PyQt5.QtWidgets import QApplication
            QApplication.instance().aboutToQuit.connect(BLOCK_CODE_SWITCH.clear)
    block_code.BlockCode = KeptBlockCode


SELFTEST = 'STATION_LITE_SELFTEST'
SELFTEST_FILE = 'selftest.json'   # in Lite's folder: the line, where no one sees stdout
LOG_FILE = 'lite.log'             # in Lite's folder, when there is no stderr (keep_a_log)
STARTED = time.monotonic()      # this module loaded: the selftest's seconds_to_ready
SELFTEST_HOLD_S = 1.0       # Q held, as a child would
SELFTEST_SETTLE_S = 0.5     # then let go, and the arm let stop


def selftest(shell, stack) -> None:
    """With STATION_LITE_SELFTEST=<seconds>: fly a key, say how Lite stands, and quit.

    For a packaged Lite, here and on Windows (docs/station-lite.md s7): once
    the station is up, Q (the /joy contract's axis 2, "Up / down") is held
    for SELFTEST_HOLD_S and let go, as a child's key would be, and after
    SELFTEST_SETTLE_S one line,
    `STATION_LITE_SELFTEST {json}`, goes to stdout, saying how far the arm's
    joints moved, what SAVE TAG AS would tell a teacher (the package carries
    no OpenCV), and where rclpy and PyKDL came from; the same JSON goes to
    SELFTEST_FILE in Lite's folder, for the windowed package on Windows,
    whose stdout nobody sees (keep_a_log). If the station is not
    up within <seconds>, the line says so (`ready` false) and nothing is
    pressed. On a desktop the window must be in front for the key to count
    (keyboard.py): `active` says whether it was.
    """
    seconds = os.environ.get(SELFTEST)
    if not seconds:
        return
    from PyQt5.QtCore import Qt, QTimer
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication

    give_up = time.monotonic() + float(seconds)
    window = shell.windows[0]
    panel = shell.ops_view.control_panel
    state = {'phase': 'waiting'}

    def ready() -> bool:
        return (all(w._stack.currentIndex() == 1 for w in shell.windows)
                and bool(panel.mode) and bool(panel.widgets))

    def save_tag() -> str:
        from types import SimpleNamespace
        from arm_station.objects import printing
        try:
            printing.tag_pdf(SimpleNamespace(tag=1, printed_mm=50.0, name='test'))
        except printing.PrintError as error:
            return str(error)
        return 'drawn'

    def report():
        import json
        import PyKDL
        import rclpy
        after = stack.arm.positions()
        before = state.get('before', after)
        result = {
            'ready': state['phase'] != 'waiting',
            'seconds_to_ready': state.get('ready_s'),
            'mode': panel.mode,
            'key': 'q' if 'before' in state else None,
            'active': state.get('active'),
            'moved_rad': round(max(abs(after[j] - before[j]) for j in before), 4),
            'joints': len(after),
            'twin_cameras': sorted(stack.sim_cameras.cameras),
            'save_tag': save_tag(),
            'frozen': bool(getattr(sys, 'frozen', False)),
            'utf8_mode': sys.flags.utf8_mode,
            'rclpy': rclpy.__file__, 'PyKDL': PyKDL.__file__,
            'platform': sys.platform}
        print(f'{SELFTEST} {json.dumps(result)}', flush=True)
        out = lite_home.lite_home() / SELFTEST_FILE
        out.write_text(json.dumps(result) + '\n', encoding='utf-8')
        QApplication.instance().quit()

    def step():
        now = time.monotonic()
        if state['phase'] == 'waiting':
            if ready():
                state['ready_s'] = round(now - STARTED, 2)
                state['before'] = stack.arm.positions()
                window.activateWindow()
                QApplication.setActiveWindow(window)
                state['active'] = window.isActiveWindow()
                QTest.keyPress(window.windowHandle(), Qt.Key_Q)
                state['phase'], state['until'] = 'holding', now + SELFTEST_HOLD_S
            elif now > give_up:
                timer.stop()
                report()
        elif state['phase'] == 'holding' and now >= state['until']:
            QTest.keyRelease(window.windowHandle(), Qt.Key_Q)
            state['phase'], state['until'] = 'settling', now + SELFTEST_SETTLE_S
        elif state['phase'] == 'settling' and now >= state['until']:
            timer.stop()
            report()

    timer = QTimer(window)
    timer.timeout.connect(step)
    timer.start(50)


def keep_a_log(home) -> None:
    """Where there is no stderr, Lite's log goes to LOG_FILE in its own folder.

    A windowed program has none (sys.stderr is None, as under pythonw): the
    package is one (lite/packaging, console=False), so that a laptop shows no
    black window beside Lite. Without this, Lite's log and the station's own
    lines would go nowhere, and a teacher's problem would leave no trace.
    The last run's log is kept. Not yet seen on Windows itself.
    """
    if sys.stderr is not None:
        return
    Path(home).mkdir(parents=True, exist_ok=True)
    log = open(Path(home) / LOG_FILE, 'w', encoding='utf-8', buffering=1)
    sys.stderr = log
    if sys.stdout is None:
        sys.stdout = log


def main(argv=None) -> int:
    home = lite_home.lite_home()
    keep_a_log(home)
    os.environ.update(lite_home.station_environment(home))
    check_path()

    import rclpy
    from arm_station import station_app

    config_home = os.environ['XDG_CONFIG_HOME']
    rclpy.init()
    stack = lite_stack.Stack(choose_tool(config_home), config_home)
    stand_in_for_gazebo_and_rviz(station_app, stack)
    stand_in_for_turbowarp()
    fit_for_a_laptop(station_app, stack, config_home)
    stack.start()
    try:
        return station_app.main(list(sys.argv[1:] if argv is None else argv))
    finally:
        stack.stop()
        rclpy.try_shutdown()
