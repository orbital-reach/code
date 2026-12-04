"""Entry point for the operator station.

    ros2 run arm_station station
    ros2 run arm_station station --layout single_window
    ros2 run arm_station station --no-ros      # UI only, no ROS connection
"""

import argparse
import os
import signal
import sys
import time

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

from arm_station import contact_stop
from arm_station import door
from arm_station import flashlight
from arm_station.config import ARM_VIEW_SIDES, LAYOUTS, load_config
from arm_station.cameras import registry as camera_registry
from arm_station.cameras import tags as tag_views
from arm_station.cameras.scene import SceneDirector, ScreenArmViews
from arm_station.cameras.twin import SimTwin, SimulationViews, twin_available
from arm_station.control import gamepad as control_gamepad
from arm_station.control import joints as arm_joints
from arm_station.control import scheme as control_scheme
from arm_station.control.contract import ContractError, JoyContract
from arm_station.lander.launcher import LanderLauncher
from arm_station.lidar_mode import (read_keep_sweeps, read_scan_mode, save_keep_sweeps,
                                    save_scan_mode, StepGate)
from arm_station.lights import idle as idle_lights
from arm_station.lights.director import LightingDirector
from arm_station.lights.settings import load_settings as load_light_settings
from arm_station.missions.store import MissionStore, data_root
from arm_station.objects.library import ObjectLibrary
from arm_station.objects.store import ObjectStore
from arm_station.panel.displays import MissionTimer
from arm_station.power import arm_sequence
from arm_station.power import restart
from arm_station.power.tool import read_tool
from arm_station.sound import library as sound_library
from arm_station.sound import object_sounds
from arm_station.sound import volume as station_volume
from arm_station.sound.director import SoundDirector
from arm_station.ui import early_splash
from arm_station.ui.object_card import ObjectCard
from arm_station.ui.objects_editor import ObjectsEditor
from arm_station.ui.shell import ShellController
from arm_station.ui.theme import load_stylesheet


# The rate the on-screen panel sends /joy at. 20 Hz is what the contract
# names and what keyboard_teleop already uses; going slower would make a
# button press easier to miss, and faster buys nothing the arm can act on.
JOY_RATE_HZ = 20

# How often the cameras window re-judges which feeds are alive. Cheap - it
# compares timestamps - but it has to be faster than STALE_AFTER_S or a dead
# feed would sit there looking fine for up to a second longer than it is.
CAMERA_CHECK_HZ = 4

# The signals that end a session: Ctrl+C, kill and kill_sim.sh, and the
# launcher's terminal window closing. Each one quits the event loop, so the
# bridge is stopped in order rather than the window outliving its ROS link.
QUIT_SIGNALS = tuple(getattr(signal, name) for name in ('SIGINT', 'SIGTERM', 'SIGHUP')
                     # Windows has no SIGHUP: Station Lite (D-069) runs this there.
                     if hasattr(signal, name))

# Python runs a signal handler only between bytecodes on the main thread, and
# Qt's event loop is C++, so a handler can wait until some Python code next
# runs. This timer makes sure some does, at least this often.
SIGNAL_CHECK_MS = 200


def choose_platform(environ) -> None:
    """Run on X11 whenever there is an X display, unless told otherwise.

    The ARM VIEW adopts rviz2's window, and only X11 can do that - Wayland has
    no cross-process window adoption (D-012, D-018). On GNOME's Wayland session
    Qt 5 here picks `wayland` on its own (measured 2026-09-29), so without this
    the embed would say it needs X11 on the very machine it was built for.

    An explicit QT_QPA_PLATFORM always wins: the test suite's `offscreen`, or a
    `wayland` someone chose on purpose. With no DISPLAY - an SSH shell reaching
    the monitor through WAYLAND_DISPLAY alone (station-gui-testing.md s2) -
    forcing xcb would stop the GUI starting at all, so nothing is forced.
    """
    if not environ.get('QT_QPA_PLATFORM') and environ.get('DISPLAY'):
        environ['QT_QPA_PLATFORM'] = 'xcb'


def open_mission_store():
    """The mission library, or None if this machine cannot give us one.

    Seeding happens here rather than in a widget: it is a once-per-install
    side effect on disk, and the panel that shows the result should stay
    something a test can hand a tmp_path to.

    Returning None rather than raising is the same call `config.load_config`
    makes. A station that refuses to start because its data directory is
    unwritable is worse than one that starts and says the mission folder
    could not be opened - the arm still flies, and a grown-up can fix it.
    """
    try:
        store = MissionStore(data_root())
        store.ensure_seeded()
        return store
    except (OSError, ValueError) as error:
        print(f'station: missions unavailable ({error})', file=sys.stderr)
        return None


def open_object_store():
    """The teachers' tagged objects (D-052), or None, softly as missions are.

    With the station's own seed objects copied out, once each (D-062).
    """
    try:
        store = ObjectStore(data_root())
        store.ensure_seeded()
        return store
    except (OSError, ValueError) as error:
        print(f'station: tagged objects unavailable ({error})', file=sys.stderr)
        return None


def open_light_settings():
    """This machine's LED strips (~/.config/arm_station/lights.toml), or None.

    Same soft-failure rule again: a bad line in lights.toml is printed and
    skipped, and no file at all means a station with no lights, which is
    every machine but the trailer's. D-030.
    """
    settings, problems = load_light_settings()
    for problem in problems:
        print(f'station: lights.toml: {problem}', file=sys.stderr)
    return settings


def _parse_args(argv):
    parser = argparse.ArgumentParser(prog='station', description='Arm operator station.')
    parser.add_argument('--layout', choices=LAYOUTS)
    parser.add_argument('--arm-view-side', choices=ARM_VIEW_SIDES)
    parser.add_argument('--no-ros', action='store_true',
                        help='run the interface without connecting to ROS')
    args, _ = parser.parse_known_args(argv)
    return args


def open_control_scheme():
    """The joy contract and the panel layout, or (None, None).

    Same soft-failure rule as the mission store: a station that will not
    start because arm_teleop is not installed is worse than one that starts
    and says the control panel could not be set up. The arm is still flyable
    from the keyboard, and the missions still run.
    """
    try:
        contract = JoyContract.load()
        return contract, control_scheme.load(contract=contract)
    except (ContractError, control_scheme.SchemeError) as error:
        print(f'station: control panel unavailable ({error})', file=sys.stderr)
        return None, None


def open_gamepad_layout(contract, name=control_gamepad.DEFAULT_GAMEPAD,
                        what='gamepad'):
    """A gamepad's layout (D-027), or None - that gamepad then does nothing.

    Soft like the rest: a layout that does not load costs the gamepad, never
    the station, and the panel still flies the arm. The physical control
    panel is a layout too, 'panel' (D-047).
    """
    if contract is None:
        return None
    try:
        return control_gamepad.load(name, contract=contract)
    except control_gamepad.GamepadError as error:
        print(f'station: {what} unavailable ({error})', file=sys.stderr)
        return None


def open_joint_palette():
    """The joint colors, or None - the buttons then draw uncolored.

    Soft for the same reason as the rest: a missing palette costs the color
    matching, not the ability to pick a joint.
    """
    try:
        return arm_joints.load_palette()
    except arm_joints.JointsError as error:
        print(f'station: joint colors unavailable ({error})', file=sys.stderr)
        return None


def open_cameras():
    """The declared camera list, or () if this machine cannot say.

    Soft like the other two: a station with no camera list still flies the
    arm and still runs missions. The cameras window then says so rather than
    refusing to open.
    """
    try:
        return camera_registry.load()
    except camera_registry.RegistryError as error:
        print(f'station: cameras unavailable ({error})', file=sys.stderr)
        return ()


def quit_on_signals(app) -> QTimer:
    """Make every QUIT_SIGNALS signal quit `app`. Keep the returned timer.

    The quit goes through a zero-length timer rather than straight to
    app.quit(): quit() does nothing to an event loop that is not running
    yet, so a Ctrl+C during startup would otherwise be lost.
    """
    for sig in QUIT_SIGNALS:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, app.quit))
    wake = QTimer()
    wake.timeout.connect(lambda: None)
    wake.start(SIGNAL_CHECK_MS)
    return wake


def main(argv=None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))

    config = load_config()
    if args.layout:
        config['layout'] = args.layout
    if args.arm_view_side:
        config['arm_view_side'] = args.arm_view_side

    choose_platform(os.environ)
    # Only the program name: ros2 run appends --ros-args, which Qt would reject.
    app = QApplication([sys.argv[0]])
    app.setApplicationName('Arm Station')
    app.setStyleSheet(load_stylesheet())
    signal_timer = quit_on_signals(app)

    contract, scheme = open_control_scheme()
    cameras = open_cameras()
    store = open_mission_store()
    shell = ShellController(layout=config['layout'],
                            arm_view_side=config['arm_view_side'],
                            mission_store=store,
                            contract=contract, scheme=scheme,
                            cameras=cameras,
                            # SHUT DOWN's last step. Through the event loop,
                            # as a signal's quit is, so that it is never lost.
                            on_closed=lambda: QTimer.singleShot(0, app.quit))
    shell.show_all()

    # The mission editor offers this machine's strips whether or not ROS is
    # up; TEST LIGHTS needs ROS, because the lights node is what shows it.
    light_settings = open_light_settings()
    missions = shell.ops_view.mission_panel
    light_strips = [(s.id, s.label) for s in light_settings.strips] if light_settings else ()
    can_test_lights = light_settings is not None and not args.no_ros
    missions.editor.set_light_strips(light_strips, can_test=can_test_lights)
    # And Options' lighting between missions, the same section in a window.
    missions.select_view.set_light_strips(light_strips, can_test=can_test_lights)

    # Printed tags (D-052): names for the camera tiles' outlines, the card a
    # scan opens over the cameras, and OBJECTS AND TAGS for a teacher (from
    # the mission list's OPTIONS, behind the PIN). ROS or not: the editor
    # needs none, and without it the tiles simply see no tags.
    object_store = open_object_store()
    objects = ObjectLibrary(object_store, tag_views.load_names())
    cameras_panel = shell.cameras_view.panel
    cameras_panel.set_tag_names(objects.names())
    card = ObjectCard(shell.cameras_view)
    cameras_panel.scan_made.connect(
        lambda scan: card.show_scan(scan, objects.object(scan.tag_id),
                                    objects.picture(scan.tag_id)))
    objects_editor = []

    def objects_changed():
        objects.reload()
        cameras_panel.set_tag_names(objects.names())

    def open_objects_editor():
        if object_store is None:
            return
        if not objects_editor:
            objects_editor.append(ObjectsEditor(object_store, objects.reserved,
                                                parent=shell.ops_view))
            objects_editor[0].changed.connect(objects_changed)
        objects_editor[0].refresh()
        objects_editor[0].show()
        objects_editor[0].raise_()
        objects_editor[0].activateWindow()
    missions.select_view.objects_requested.connect(open_objects_editor)

    # A mission that brings assisted-mode waypoints (D-053, stage 4) puts them
    # in PATH as it opens, and takes them away as it closes, with its scene.
    missions.mission_started.connect(shell.cameras_view.mission_opened)
    missions.mission_closed.connect(shell.cameras_view.mission_closed)

    # PLAY LUNAR LANDER (D-034): the game's own window, in its own process.
    # Closed with the mission, so a game left open never covers the next
    # group's screen; it saves a game in progress as it goes.
    lander = LanderLauncher()
    missions.game_requested.connect(lander.open)
    missions.mission_closed.connect(lander.close)

    bridge = None
    twin = None
    joy_timer = None
    timers = [signal_timer]
    # The loading screen switch 2 put up before these windows opened
    # (run_station.sh --splash, ui/early_splash.py): ended once they are up.
    handover = early_splash.hand_over(shell.windows)
    if handover is not None:
        timers.append(handover)
    if not args.no_ros:
        from arm_station.ros.bridge import StationBridge
        bridge = StationBridge(cameras=cameras)
        bridge.ready_changed.connect(shell.set_ready)
        # RViz starts on the first ready, not before: by then the description
        # is published and, on the simulator, /clock is up to be seen. Later
        # readies change nothing - start() is a no-op while it runs.
        arm_view = shell.ops_view.arm_body
        bridge.ready_changed.connect(
            lambda ready: ready and arm_view.start(
                sim_time=bridge.clock_published()))
        # The cameras window's SIMULATION side (D-019): offered wherever
        # Gazebo is installed, or a simulator runs. And the window follows
        # the arm flown (cameras/scene.py, 2026-10-31): SIMULATION at the
        # first ready, since the station opens on the arm on the screen
        # (D-039), CAMERAS once the real arm is connected, SIMULATION on
        # SWITCH TO SIMULATION. Connected before bridge.start(), which
        # subscribes: /station/ready is latched and said only on a change,
        # so a ready that came first would turn nothing all day. And in
        # this order, as Qt calls them: the side offered, then turned to.
        has_twin = twin_available()
        cameras_panel.set_simulation_available(has_twin)
        bridge.ready_changed.connect(
            lambda ready: ready and cameras_panel.set_simulation_available(
                has_twin or bridge.clock_published()))
        # And SIMULATION greyed while the real arm is flown (2026-11-10).
        screen_views = ScreenArmViews(
            lambda: cameras_panel.set_group(camera_registry.GROUP_SIMULATION),
            lambda: cameras_panel.set_group(camera_registry.GROUP_CAMERAS),
            cameras_panel.set_simulation_locked)
        bridge.ready_changed.connect(screen_views.station_ready)
        bridge.arm_power_changed.connect(screen_views.arm_power_changed)
        bridge.diagnostics_received.connect(shell.apply_findings)

        panel = shell.ops_view.control_panel
        # The arm reports; the panel is drawn from what it reports. Picking a
        # mode only ASKS - see control_panel's docstring for why.
        bridge.mode_changed.connect(panel.set_mode)
        bridge.halted_changed.connect(
            lambda on: panel.set_state('halted', on))
        bridge.enclosure_changed.connect(
            lambda on: panel.set_state('enclosure', on))
        # The gripper's OPEN and CLOSE take their words from the tool flown,
        # and CLOSE is lit from what that tool says (D-059).
        bridge.tool_changed.connect(panel.set_tool)
        bridge.magnet_changed.connect(
            lambda on: panel.set_state('magnet_on', on))
        bridge.lidar_recording_changed.connect(
            lambda on: panel.set_state('lidar_recording', on))
        # And with a gripper, OPEN or CLOSE while its jaws are being moved
        # that way, by whatever moved them (2026-11-21).
        bridge.gripper_state_changed.connect(panel.set_gripper)
        bridge.heading_lock_changed.connect(panel.set_heading_lock)
        bridge.speed_changed.connect(panel.set_speed)
        panel.mode_requested.connect(bridge.request_mode)
        # Joint buttons: drawn from the description, lit by the arm's own
        # selection, and a press only asks - same shape as the mode.
        panel.set_joint_palette(open_joint_palette())
        bridge.joints_changed.connect(panel.set_joints)
        bridge.selected_joint_changed.connect(panel.set_selected_joint)
        panel.joint_requested.connect(bridge.request_joint)
        # Semi-auto scanning (D-031's Step & scan, D-054): with the lidar
        # fitted and Semi-auto picked, a held push goes out in steps with
        # pauses to scan. Buttons always pass.
        step_gate = StepGate()

        def send_joy(axes, buttons):
            if shell.ops_view.step_active():
                axes = step_gate.apply(axes, time.monotonic())
            bridge.publish_joy(axes, buttons)
        panel.joy_ready.connect(send_joy)

        # The flashlight (D-056): the twin's spotlight follows the slider
        # whichever arm is flown; the real light only while the real arm is
        # (the user, 2026-11-02), which RealLight decides from arm_power's
        # report, as the ARM POSES menu does. The driver says whether its
        # ESP32 answers, to the slider and the MISSION LOG.
        real_light = flashlight.RealLight(bridge.publish_real_flashlight_level)
        panel.flashlight.level_changed.connect(bridge.publish_flashlight_level)
        panel.flashlight.level_changed.connect(real_light.set_level)

        def arm_flown(state):
            flown = state in arm_sequence.CONNECTED
            real_light.set_flown(flown)
            panel.flashlight.set_real_arm(flown)
        bridge.arm_power_changed.connect(arm_flown)
        bridge.flashlight_state_changed.connect(shell.note_flashlight)

        # The station's Volume (2026-11-11): the slider starts where it was
        # left, set before it is listened to so that is not saved back; each
        # step goes to the sound node, and where it comes to rest is kept.
        panel.volume.set_level(station_volume.read_level())
        panel.volume.level_changed.connect(bridge.publish_volume)
        panel.volume.level_kept.connect(station_volume.save_level)
        bridge.door_state_changed.connect(shell.note_door)
        bridge.door_frozen_changed.connect(shell.note_door_frozen)

        # The gamepad drives the panel, never /joy itself (D-027). It is told
        # what the arm reports exactly as the panel is.
        gamepad = None
        gamepad_layout = open_gamepad_layout(contract)
        if gamepad_layout is not None:
            from arm_station.ui.gamepad_input import GamepadInput
            # Its Logitech button switches it on and off; the log says so.
            gamepad = GamepadInput(panel, gamepad_layout,
                                   on_event=shell.note_gamepad)
            bridge.mode_changed.connect(gamepad.set_mode)
            bridge.speed_changed.connect(gamepad.set_speed)
            bridge.joints_changed.connect(gamepad.set_joints)
            bridge.selected_joint_changed.connect(gamepad.set_selected_joint)
            bridge.gamepad_received.connect(gamepad.on_joy)

        # The physical control panel (D-047): a second layout, fed by
        # panel_driver on its own topic, on whenever it is heard and the
        # screen has not been put in charge (D-079, below).
        # D-040: one input device is ON at a time, so no mux yet.
        # Its switch 6, turned OFF, is SCREEN MODE (D-079; on until
        # 2026-12-02, panel.yaml's wiring.flipped): the arm frozen, and the panel
        # moving the pointer and ring over the station's windows, or playing
        # the game while it is open. CONTROLS is never jumped to: its arm
        # controls do nothing while the arm is frozen.
        physical_panel = None
        physical_layout = open_gamepad_layout(contract, 'panel', 'control panel')
        if physical_layout is not None:
            from arm_station.ui.gamepad_input import GamepadInput
            from arm_station.ui.screen_mode import ScreenMode
            from arm_station.ui.screen_pointer import ScreenPointer
            screen_mode = ScreenMode(ScreenPointer(shell.windows, skip_inside=[panel]),
                                     bridge.request_halted, lander=lander,
                                     note=shell.note_screen_mode)
            bridge.halted_changed.connect(screen_mode.halted_changed)
            physical_panel = GamepadInput(panel, physical_layout,
                                          on_event=shell.note_panel,
                                          on_screen=screen_mode.on_screen)
            bridge.mode_changed.connect(physical_panel.set_mode)
            bridge.speed_changed.connect(physical_panel.set_speed)
            bridge.joints_changed.connect(physical_panel.set_joints)
            bridge.selected_joint_changed.connect(physical_panel.set_selected_joint)
            bridge.panel_received.connect(physical_panel.on_joy)

        # BLOCK CODE (D-050): a Scratch program, fed by block_bridge on its
        # own topic and a third layout, the same way again. Only while BLOCK
        # CODE is on and the controls fly the arm on the screen; otherwise
        # its feed reaches the layout as all let go, so a program dropped
        # mid-move lets go at once and the log says it stopped.
        code_input = None
        block_code = None
        code_layout = open_gamepad_layout(contract, 'code', 'block code')
        if code_layout is not None:
            from PyQt5.QtWidgets import QMessageBox
            from arm_station.blocks.launcher import TurboWarpLauncher
            from arm_station.blocks.starter import write_starter
            from arm_station.ui import block_code as block_code_ui
            from arm_station.ui.gamepad_input import GamepadInput
            # Whether this machine can have the real arm: run_station.sh says,
            # and anything else is assumed to, so block code waits for
            # arm_power's ON_SCREEN. Not ARM_HARDWARE, which D-039 sets to
            # mock on the machine that has the arm.
            block_code = block_code_ui.BlockCode(
                os.environ.get('ARM_STATION_REAL_ARM') != 'false',
                TurboWarpLauncher(project=write_starter))
            block_code.tell = lambda text: QMessageBox.information(
                shell.ops_view, block_code_ui.TITLE, text)
            # In the mission pane's title row, beside SHUT DOWN (the operator,
            # 2026-10-29); it was at the right of the ARM VIEW's.
            shell.ops_view.mission_panel.add_beside_corner(block_code.button)
            code_input = GamepadInput(panel, code_layout, on_event=shell.note_code)
            bridge.mode_changed.connect(code_input.set_mode)
            bridge.speed_changed.connect(code_input.set_speed)
            bridge.joints_changed.connect(code_input.set_joints)
            bridge.selected_joint_changed.connect(code_input.set_selected_joint)

            def on_code(axes, buttons):
                if not block_code.accepts():
                    axes, buttons = [0.0] * len(axes), [0] * len(buttons)
                code_input.on_joy(axes, buttons)
            bridge.code_received.connect(on_code)
            bridge.arm_power_changed.connect(block_code.set_arm_power)
            block_code.enabled_changed.connect(bridge.publish_code_enabled)
            block_code.enabled_changed.connect(shell.note_code_mode)

        # The room's lighting (D-030): Options' lighting between missions
        # (the usual dim white until one is chosen) at start and whenever a
        # mission closes, a mission's own from the moment it opens, and TEST
        # LIGHTS in the editor or in Options. Without lights.toml nothing is
        # published.
        lighting = LightingDirector(light_settings, bridge.publish_lighting,
                                    idle_lighting=idle_lights.read_idle_lighting)
        missions.mission_started.connect(lighting.mission_opened)
        missions.mission_closed.connect(lighting.mission_closed)
        missions.editor.test_lights_requested.connect(lighting.test)
        missions.select_view.idle_lighting_changed.connect(lighting.idle_changed)
        missions.select_view.idle_lighting_test_requested.connect(lighting.test)
        # SHUT DOWN switches the lights' plug off last, where there is one.
        if light_settings is not None and light_settings.plug_node is not None:
            bridge.lights_state_changed.connect(shell.set_lights_power)
            shell.ask_lights_off = lambda: bridge.request_lights_power(False)
            # And RESTART EVERYTHING switches it back on after a cut (D-080).
            shell.ask_restart[restart.LIGHTS] = lambda: bridge.request_lights_power(True)

        # The control panel's startup switches and its lights (D-072):
        # panel/startup.py decides from the panel's switches, or the screen's
        # on CONTROLS' Startup switches page, and ui/startup_link.py does what
        # each asks with the station's own calls: CAMERA FEED OFF on every
        # camera tile, the lighting dark, SWITCH and TURN ARM ON, and SHUT
        # DOWN for switch 1 or 2 turned off. Where the screen is put in
        # charge is kept across restarts.
        from arm_station.panel import keeper as panel_keeper
        from arm_station.panel import startup as panel_startup
        from arm_station.ui.startup_link import open_controller, StartupLink
        # Started by panel_keeper, with switches 1 and 2 on: one seen off
        # first was turned off while this started (control-panel.md s15).
        from_switches = os.environ.get(panel_keeper.STARTED_ENV) == '1'
        startup_controller = open_controller(physical_layout, from_switches=from_switches)
        # Left as this closes after a SHUT DOWN a switch asked for; one
        # left by an earlier station that panel_keeper never read goes.
        shell.closed_by_switch_file = panel_keeper.closed_by_switch_path()
        shell.closed_by_switch_file.unlink(missing_ok=True)
        startup_controller.set_screen_first(panel_startup.read_screen_first())
        startup_link = StartupLink(startup_controller, shell, lighting=lighting,
                                   publish_lights=bridge.publish_panel_lights,
                                   at_rest=bridge.at_rest)
        startup_link.connect_bridge(bridge)
        if physical_panel is not None:
            # THE SCREEN IS IN CHARGE is the panel's off since D-079: its
            # sticks, buttons and SCREEN MODE ignored, its freeze never.
            physical_panel.set_ignored(startup_controller.switches.screen_first)
            startup_link.on_screen_first = physical_panel.set_ignored
            # Help's light leaves out SCREEN MODE's own freeze (2026-12-04).
            screen_mode.on_help = (
                lambda frozen: startup_controller.set_fact('help_frozen', frozen))

        # Sound (D-033): the Options song between missions, a mission's own
        # while it is open, silence in one that has none, and its finish
        # song, where it has one, from MISSION ACCOMPLISHED until it closes.
        # LISTEN asks the sound node to read a page and is drawn from what
        # the node says.
        sound = SoundDirector(
            bridge.publish_music,
            music_file=lambda mission: store.music_file(mission) if store else None,
            idle_song=lambda: sound_library.idle_song(store.root if store else None),
            complete_music_file=lambda mission: (store.complete_music_file(mission)
                                                 if store else None))
        missions.mission_started.connect(sound.mission_opened)
        missions.mission_completed.connect(sound.mission_completed)
        missions.mission_closed.connect(sound.mission_closed)
        missions.select_view.idle_music_changed.connect(sound.idle_changed)
        # Options' mute for every song (2026-11-18), latched like the song.
        missions.select_view.music_muted_changed.connect(bridge.publish_music_muted)
        missions.speak_requested.connect(bridge.request_speech)
        missions.stop_speaking_requested.connect(bridge.request_speech_stop)
        bridge.sound_state_changed.connect(missions.set_sound_state)
        # A scanned object's card reads aloud the same way (D-052).
        card.speak_requested.connect(bridge.request_speech)
        card.stop_speaking_requested.connect(bridge.request_speech_stop)
        bridge.sound_state_changed.connect(card.set_sound_state)
        # The objects' sounds (D-062): which card is open, so its object's
        # sound plays in full; Options' mute; and a mission opening or
        # closing, when no object has been heard yet.
        card.shown.connect(bridge.publish_object_card)
        card.closed.connect(bridge.publish_object_card_closed)
        missions.select_view.objects_muted_changed.connect(bridge.publish_objects_muted)
        # Options' switch for the arm's stop on a hard hit (D-066, amended
        # 2026-11-11), sent latched for every teleop started after it.
        missions.select_view.contact_stop_changed.connect(bridge.publish_contact_stop)
        # And DOOR SENSOR OFF (D-061, amended 2026-11-30), the same way.
        missions.select_view.door_stop_changed.connect(bridge.publish_door_stop)
        # And for typed words in block code's say block (D-068).
        missions.select_view.code_typing_changed.connect(bridge.publish_code_typing)
        missions.mission_started.connect(lambda _mission: bridge.request_objects_reset())
        missions.mission_closed.connect(bridge.request_objects_reset)
        # And a radar tile's RESET, the same request (2026-11-10).
        cameras_panel.radar_reset_requested.connect(bridge.request_objects_reset)
        # A finished mission calls the teacher (D-034): /station/attention,
        # latched, true from MISSION ACCOMPLISHED until it is left.
        missions.attention_changed.connect(bridge.publish_attention)

        bridge.start()
        # Before the first song, though the node read the same file as it started.
        bridge.publish_volume(panel.volume.level)
        # The station's own list, empty, over any plan a teleop kept latched
        # from a GUI before this one (D-053).
        bridge.publish_assist_plan(shell.cameras_view.waypoints.list.items)
        lighting.station_started()
        sound.station_started()
        bridge.publish_music_muted(sound_library.read_music_muted())
        bridge.publish_objects_muted(object_sounds.read_muted())
        bridge.publish_contact_stop(contact_stop.read_stop_on())
        bridge.publish_door_stop(door.read_sensor_on())
        # Never kept: every start says phrases only, over anything latched.
        bridge.publish_code_typing(False)
        bridge.publish_attention(missions.wants_attention)
        # The control panel's mission display (control-panel.md s24): from
        # START MISSION to MISSION ACCOMPLISHED or the list, latched. Made
        # after bridge.start(), so its first time, 0, goes out.
        mission_timer = MissionTimer(bridge.publish_mission_clock)
        missions.mission_started.connect(mission_timer.mission_opened)
        missions.step_changed.connect(mission_timer.step_changed)
        missions.mission_completed.connect(mission_timer.mission_completed)
        missions.mission_closed.connect(mission_timer.mission_closed)
        # The switches where they start, panel or not (D-072).
        startup_controller.start()

        # A Qt timer rather than a ROS one: it fires on the main thread, so
        # the panel's widget state is read from the thread that owns it. A
        # ROS timer would read Qt widgets from the executor thread.
        joy_timer = QTimer()
        joy_timer.timeout.connect(panel.tick)
        joy_timer.timeout.connect(startup_link.tick)
        if gamepad is not None:
            joy_timer.timeout.connect(gamepad.tick)
        if physical_panel is not None:
            joy_timer.timeout.connect(physical_panel.tick)
        if code_input is not None:
            joy_timer.timeout.connect(code_input.tick)
        joy_timer.start(int(1000 / JOY_RATE_HZ))

        # Liveness is judged from camera_info age, so it has to be re-checked
        # on a timer rather than only when something arrives - a feed that
        # stops sending generates no event to react to.
        liveness = camera_registry.Liveness(cameras)
        bridge.camera_info.connect(liveness.saw_info)
        bridge.camera_frame.connect(
            lambda cid, image: (liveness.saw_image(cid),
                                shell.cameras_view.set_frame(cid, image)))
        # Printed tags on the tiles (D-052): tag_detector's findings, named
        # above. run_station.sh starts the detectors.
        bridge.camera_tags.connect(cameras_panel.set_tags)
        # PATH, assisted mode's waypoints (D-053): the list goes to teleop
        # whole on every change; teleop's state comes back to draw it; its
        # four buttons are /joy presses through the control panel's frame.
        path = shell.cameras_view.waypoints
        bridge.objects_changed.connect(path.set_objects)
        bridge.assist_state.connect(path.set_state)
        path.plan_changed.connect(bridge.publish_assist_plan)
        path.press_requested.connect(panel.press)
        # Assisted mode picked in the mode list opens PATH at once; then
        # every change of the arm's mode puts PATH back to that mode's
        # default, open in Assisted mode and shut in any other (2026-11-12).
        # EXIT PATH puts the arm in Manual mode (2026-10-30).
        panel.mode_requested.connect(shell.cameras_view.mode_chosen)
        panel.mode_shown.connect(shell.cameras_view.mode_shown)
        path.exit_requested.connect(lambda: panel.request_mode('HEAD'))
        # And a path's first step asks for Follow a path, from a mode flown by
        # hand (2026-11-10). From the panel's mode, which is drawn on this
        # thread, so none is missed for being connected after bridge.start().
        panel.mode_shown.connect(path.set_mode)
        path.set_mode(panel.mode)
        path.mode_wanted.connect(panel.request_mode)
        # And the controls' Going to says the step the arm is going to.
        path.target_changed.connect(lambda text: panel.set_readout('assist_target', text))
        panel.set_readout('assist_target', path.target_text())
        # Right-clicking a thing in a view (D-053, stage 3): what each SIMULATION
        # view shows, from the twin.
        bridge.camera_things.connect(cameras_panel.set_things)
        # The simulation views (D-019). Offered wherever Gazebo is installed;
        # shown from a running simulator if there is one, and otherwise from
        # a twin the station starts on the flip and stops on the flip back -
        # cameras/twin.py. Subscribed only while shown, so neither Gazebo
        # renders for nobody.
        # Offered, and turned to as the station opens, before bridge.start():
        # see there.
        twin = SimTwin()
        sim_views = SimulationViews(
            twin,
            watch=lambda shown: bridge.watch_group(
                camera_registry.GROUP_SIMULATION, shown),
            sim_running=bridge.clock_published)
        cameras_panel.group_changed.connect(
            lambda group: sim_views.show(
                group == camera_registry.GROUP_SIMULATION))
        # The twin carries the tool on the real arm, so its jaws open and
        # close as the arm's do: the saved choice until arm_power says (D-038).
        twin.tool = read_tool()
        bridge.connect_latched('tool_changed', sim_views.set_tool)
        # The screen arm's lidar is the twin's simulated one (D-054), so with
        # the lidar fitted and the screen arm flown the twin runs whatever the
        # window shows; sim_views.tick starts it.
        bridge.connect_latched('arm_power_changed', sim_views.arm_power_changed)
        # The LIDAR side (D-054): what the lidar has measured, drawn by
        # arm_lidar. Subscribed only while shown, as SIMULATION is, and with
        # its own CLEAR SCAN, the ARM VIEW's twin.
        cameras_panel.group_changed.connect(
            lambda group: bridge.watch_group(
                camera_registry.GROUP_LIDAR, group == camera_registry.GROUP_LIDAR))
        cameras_panel.lidar_clear_requested.connect(bridge.request_lidar_clear)

        # A mission's own simulation scene (D-038): named while the mission
        # is open, for the twin's twin_scene to build. Opening one turns the
        # cameras window to SIMULATION once; SWITCH TO SIMULATION and SWITCH
        # TO REAL ARM turn it too (screen_views, before bridge.start()).
        # cameras/scene.py has the rules.
        def show_group(group):
            return lambda: cameras_panel.set_group(group)
        scenes = SceneDirector(bridge.publish_sim_scene,
                               show_group(camera_registry.GROUP_SIMULATION))
        missions.mission_started.connect(scenes.mission_opened)
        missions.mission_closed.connect(scenes.mission_closed)
        scenes.station_started()
        if block_code is not None:
            # BLOCK CODE switches to the simulation itself, through SWITCH TO
            # SIMULATION's own PIN and warning, and shows its views (D-050).
            block_code.ask_screen = shell.ops_view.request_screen
            block_code.show_simulation = show_group(camera_registry.GROUP_SIMULATION)
        # The restart button asks; camera_pi_power answers with a state, and
        # the button is drawn from that answer alone.
        bridge.connect_latched('camera_pi_power_changed', shell.set_camera_pi_power)
        shell.cameras_view.panel.restart_requested.connect(
            bridge.request_camera_pi_restart)
        # SHUT DOWN's request for the cameras (D-025); the arm's goes through
        # the control panel's arm_power_requested, below.
        shell.cameras_view.panel.power_off_requested.connect(
            bridge.request_camera_pi_shutdown)
        # And SHUT DOWN's forced offs (D-051), which only the shell asks for.
        shell.ask_arm_force_off = bridge.request_arm_force_off
        shell.ask_cameras_force_off = bridge.request_camera_pi_force_off
        # RESTART EVERYTHING after a power cut (D-080): the arm back on the
        # screen arm, the camera Pi woken; the lights, above, where they have
        # a plug. Asked only for a device the supervisor says the cut took.
        shell.ask_restart[restart.ARM] = bridge.request_arm_restart
        shell.ask_restart[restart.CAMERA_PI] = bridge.request_camera_pi_wake
        # TURN ARM ON / OFF the same way: the panel asks, arm_power answers,
        # and the button is drawn from the answer (D-024).
        bridge.connect_latched('arm_power_changed', shell.set_arm_power)
        shell.ops_view.control_panel.arm_power_requested.connect(
            bridge.request_arm_power)
        # SWITCH TO SIMULATION / SWITCH TO REAL ARM, the same way (D-028). The
        # button is in the ARM VIEW, but it asks through the panel.
        shell.ops_view.control_panel.screen_requested.connect(
            bridge.request_screen)
        # CLEAR SCAN asks the lidar's cloud_builder; the cloud emptying in
        # the ARM VIEW is the answer. Shown only while there is a cloud.
        shell.ops_view.lidar_clear_requested.connect(
            bridge.request_lidar_clear)
        # The tool on the flange (D-031): the dropdown asks arm_power, is
        # drawn from its answer, and waits while arm_power says it takes no
        # tool (/station/arm/tool_open): busy, but not in the start-up check,
        # beside which the arm on the screen takes one (2026-12-02). It shows
        # what the real arm has; the scan controls follow the tool flown,
        # which block code may change on the screen arm (D-057). Where no
        # real arm is configured, screen_tool answers instead, for the arm
        # on the screen, and says nothing of power (D-083).
        shell.ops_view.real_arm_possible = (
            os.environ.get('ARM_STATION_REAL_ARM') != 'false')
        bridge.connect_latched('tool_changed', shell.ops_view.set_tool)
        bridge.connect_latched('fitted_tool_changed', shell.ops_view.set_fitted_tool)
        bridge.connect_latched(
            'tool_open_changed',
            lambda taken: shell.ops_view.set_tool_busy(not taken))
        shell.ops_view.tool_requested.connect(bridge.request_tool)
        # The rest pose for the tool fitted (D-035). SET asks teleop, which
        # checks PARK's way there, saves it and answers; GO is PARK, pressed on
        # /joy through the panel like every other press. SET live only while
        # the real arm is connected; GO on either arm, once teleop has a pose
        # to go to (the screen arm has the real arm's, 2026-11-02).
        bridge.connect_latched(
            'arm_power_changed',
            lambda state: shell.ops_view.set_arm_connected(state in arm_sequence.CONNECTED))
        bridge.connect_latched('rest_pose_known', shell.ops_view.set_rest_pose_known)
        bridge.rest_result.connect(shell.ops_view.show_rest_result)
        shell.ops_view.rest_set_requested.connect(bridge.request_set_rest)
        shell.ops_view.rest_go_requested.connect(
            lambda: shell.ops_view.control_panel.press('park'))
        # Home, the same way (D-044): SET and GO HOME in ARM POSES. GO HOME
        # presses HOME, as the gamepad's Back does. The CONTROLS no longer
        # carry a Go home.
        bridge.home_result.connect(shell.ops_view.show_home_result)
        shell.ops_view.home_set_requested.connect(bridge.request_set_home)
        shell.ops_view.home_go_requested.connect(
            lambda: shell.ops_view.control_panel.press('go_home'))
        # How the lidar scans (D-054), remembered (lidar_mode.py). Nothing
        # else needs telling: the cloud builder keeps still scans whichever.
        # Semi-auto gates the panel's /joy (send_joy, above); Automatic shows
        # SCAN THE ROOM, a press of /joy's lidar_scan through the panel like
        # every press, and the button follows teleop's SCAN and its progress.
        shell.ops_view.set_scan_mode(read_scan_mode())
        shell.ops_view.scan_mode_changed.connect(save_scan_mode)
        # How many sweeps the cloud remembers (D-078), in the same menu and
        # remembered the same way. Sent latched, here after bridge.start(),
        # so the cloud_builder each TOOL change starts hears it.
        shell.ops_view.set_keep_sweeps(read_keep_sweeps())
        shell.ops_view.keep_sweeps_changed.connect(save_keep_sweeps)
        shell.ops_view.keep_sweeps_changed.connect(bridge.publish_lidar_keep_sweeps)
        bridge.publish_lidar_keep_sweeps(shell.ops_view.keep_sweeps())
        shell.ops_view.scan_room_requested.connect(
            lambda: shell.ops_view.control_panel.press('lidar_scan'))
        scan_state = {'mode': None, 'progress': 0.0}

        def show_scanning(mode=None, progress=None):
            if mode is not None:
                scan_state['mode'] = mode
            if progress is not None:
                scan_state['progress'] = progress
            shell.ops_view.set_scanning(scan_state['mode'] == 'SCAN',
                                        scan_state['progress'])
        bridge.mode_changed.connect(lambda mode: show_scanning(mode=mode))
        bridge.scan_progress.connect(lambda done: show_scanning(progress=done))
        # Why a press of SCAN THE ROOM did not start, or a scan stopped, and
        # whether the real lidar's scans arrive: to the MISSION LOG, where
        # the operator sees them (docs/lidar.md s22).
        bridge.scan_result.connect(shell.note_scan_result)
        bridge.lidar_state_changed.connect(shell.note_lidar)

        def check_cameras():
            shell.cameras_view.apply_liveness(liveness)
            sim_views.tick()
            # CLEAR SCAN, and the LIDAR side, while something builds a cloud.
            lidar = bridge.lidar_cloud_published()
            shell.ops_view.set_lidar_available(lidar)
            cameras_panel.set_lidar_available(lidar)
        camera_timer = QTimer()
        camera_timer.timeout.connect(check_cameras)
        camera_timer.start(int(1000 / CAMERA_CHECK_HZ))
        timers.append(camera_timer)

    try:
        return app.exec_()
    finally:
        for timer in [joy_timer, *timers]:
            if timer is not None:
                timer.stop()
        shell.ops_view.arm_body.shutdown()
        lander.close()
        if twin is not None:
            twin.shutdown()
        if bridge is not None:
            bridge.stop()


if __name__ == '__main__':
    sys.exit(main())
