"""The startup switches wired into the station (D-072).

`panel/startup.py`'s controller decides; this hands it what the station
reports, does what it asks with the station's own calls, and draws CONTROLS'
Startup switches page from it. No call here is new: the camera feed switch
is the tiles' CAMERA FEED OFF, the lights switch the lighting director's
dark, switch 5 the ARM VIEW's SWITCH and TURN ARM ON, and switches 1 and 2
SHUT DOWN.

**The screen asks what the screen's own buttons ask.** Its switch 5 asks
TURN ARM ON's question, SWITCH TO REAL ARM's, or SWITCH TO SIMULATION's PIN
and warning (`OpsView.confirm_arm_switch`); putting the screen in charge
asks the PIN, since it overrules the panel (the user, 2026-10-15); handing
back asks a yes, listing what will change (control-panel.md s4). The
panel's own switches ask nothing: a switch is a person asking.

**Except with the real arm standing.** SHUT DOWN switches the arm off
where it is (D-043), and it may fall. So switch 1 or 2 turned off with
the real arm on and not known to be resting puts up a box instead (the
user, 2026-11-18): turn the switch back on and rest the arm first, or
SHUT DOWN ANYWAY, behind the PIN as SHUT DOWN is (D-032). The box does
not hold up the station, so GO TO REST POSE can be pressed with it up;
the switch turned back on takes it away; and the arm coming to rest with
the switch still off goes on to SHUT DOWN, which is what the switch asked.
"Not known to be resting" is the safe side: a real arm whose pose the
station has not seen (on the screen arm since the station opened, or a
rest pose teleop has not given) counts as standing.
"""

import math
import time

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QMessageBox

from arm_station.panel import startup
from arm_station.panel import wiring as panel_wiring
from arm_station.power import arm_sequence
from arm_station.ui import pin_dialog

HANDOVER_TITLE = 'Hand the switches back'
HANDOVER_ASK = 'Hand control back to the control panel?'
HANDOVER_CHANGES = 'Its switches then count, and these change:'
SCREEN_FIRST_PIN = 'put the screen in charge of the control panel'

# The real arm standing as switch 1 or 2 asks for SHUT DOWN.
STANDING_TITLE = 'The arm is still standing'
STANDING_TEXT = ('The real arm is still standing up. Shutting down now switches '
                 'it off where it is, and it may fall and damage itself.')
STANDING_REST = ('To rest it first: turn switch {n} back on, press GO TO REST POSE '
                 'in ARM POSES, then turn switch {n} off again. Or press GO TO REST '
                 'POSE now: the station shuts down once the arm is resting.')
STANDING_REST_SCREEN = ('To rest it first: turn switch {n} back on, press SWITCH TO '
                        'REAL ARM and then GO TO REST POSE in ARM POSES, then turn '
                        'switch {n} off again.')
ANYWAY_TEXT = 'SHUT DOWN ANYWAY'
WAIT_TEXT = 'WAIT'
ANYWAY_PIN = 'shut the station down with the arm standing'
# What arm_power counts as resting: its park_tolerance_deg default.
REST_TOLERANCE_DEG = 3.0


def open_controller(layout, from_switches=False):
    """A StartupController for the panel's layout (None: no panel here).

    Which buttons and knobs have a light of their own comes from the
    wiring's `outputs:`; a wiring that does not load costs those lights,
    never the switches. `from_switches`: panel_keeper started this station
    (its keeper.STARTED_ENV), with switches 1 and 2 on.
    """
    buttons = dict(layout.buttons) if layout is not None else {}
    always = tuple(layout.always) if layout is not None else ()
    screen = getattr(layout, 'screen', None)
    screen_buttons = (screen.click, screen.back) if screen is not None else ()
    lit, knobs = (), ()
    if layout is not None:
        try:
            wiring = panel_wiring.load()[0]
        except panel_wiring.WiringError as error:
            print(f'station: the panel\'s lights are not mapped ({error})')
        else:
            lit = tuple(n for n in wiring.lights if n in wiring.buttons)
            knobs = tuple(n for n in wiring.lights if n in wiring.knobs)
    return startup.StartupController(buttons, lit_buttons=lit, knobs=knobs,
                                     always=always, screen_buttons=screen_buttons,
                                     from_switches=from_switches)


class StartupLink:
    """The controller, the page, and what each switch does, joined."""

    def __init__(self, controller, shell, lighting=None, publish_lights=None,
                 at_rest=None, clock=time.monotonic):
        self.controller = controller
        self.shell = shell
        self.panel = shell.ops_view.control_panel
        self.page = self.panel.startup_page
        self.cameras = shell.cameras_view.panel
        self._clock = clock
        self._publish = publish_lights or (lambda lights: None)
        # (tolerance_rad) -> True, False, or None: the arm flown at its rest
        # pose (the bridge's at_rest). The real arm's, while it is flown.
        self._at_rest = at_rest or (lambda tolerance_rad: None)
        # The real arm's last known: resting, standing, or None for not seen.
        # Kept while the screen arm is flown: the real one stays where it was.
        self.real_resting = None
        # Switches turned off whose SHUT DOWN waits on the standing arm.
        self.waiting = set()
        self.standing_box = None
        # Kept across restarts (startup.read_screen_first); a test swaps it.
        self.save_screen_first = startup.save_screen_first
        # Told whenever the screen is put in charge or hands back: since
        # D-079 that is the panel's off, for its sticks and buttons too.
        self.on_screen_first = lambda on: None
        controller.on_feed = self.cameras.set_feed_on
        controller.on_lights = (lighting.set_enabled if lighting is not None
                                else (lambda on: None))
        controller.on_arm = self._arm
        controller.on_power_off = self.power_off
        controller.on_changed = self.redraw
        self.page.switch_flipped.connect(self.screen_switch_flipped)
        self.page.screen_first_requested.connect(self.screen_first_requested)

    def connect_bridge(self, bridge) -> None:
        """What the station reports, to the controller. Before bridge.start():
        the latched reports come as it subscribes."""
        c = self.controller
        bridge.panel_received.connect(
            lambda _axes, buttons: c.panel_joy(buttons, self._clock()))
        bridge.ready_changed.connect(lambda ready: c.set_fact('station_ready', bool(ready)))
        bridge.camera_pi_power_changed.connect(lambda state: c.set_fact('camera_pi', state))
        bridge.lights_state_changed.connect(lambda state: c.set_fact('lights', state))
        bridge.arm_power_changed.connect(c.arm_reported)
        bridge.arm_contact_changed.connect(lambda level: c.set_fact('contact', level))
        bridge.halted_changed.connect(lambda on: c.set_fact('halted', bool(on)))
        bridge.door_state_changed.connect(lambda state: c.set_fact('door', state))

    def tick(self) -> None:
        """Often (the CONTROLS' send rate): the panel gone quiet, whether a
        real camera's picture is on screen, and where the real arm is."""
        self.controller.tick(self._clock())
        self.controller.set_fact('feed_shown', self.cameras.real_feed_shown())
        self._watch_rest()

    # --- the real arm standing, as switch 1 or 2 asks for SHUT DOWN ------------

    def _watch_rest(self) -> None:
        state = self.controller.facts.arm
        if state in arm_sequence.CONNECTED:
            self.real_resting = self._at_rest(math.radians(REST_TOLERANCE_DEG))
        elif state not in arm_sequence.POWERED and state not in arm_sequence.BUSY:
            # Off, or not known: whatever it was, it is not seen now.
            self.real_resting = None
        if self.waiting:
            effective = self.controller.switches.effective()
            self.waiting = {n for n in self.waiting if effective.get(n) is False}
            if not self.waiting:
                self._close_standing_box()
            elif not self.arm_standing():
                self._close_standing_box()
                self.waiting = set()
                self.shell.shutdown_from_switch()

    def arm_standing(self) -> bool:
        """The real arm on and not known to be resting."""
        state = self.controller.facts.arm
        if state is None or state == arm_sequence.OFF:
            return False
        return self.real_resting is not True

    def power_off(self, number) -> None:
        """Switch 1 or 2 turned off: SHUT DOWN, or the box first."""
        if not self.arm_standing():
            self.shell.shutdown_from_switch()
            return
        self.waiting.add(number)
        self.show_standing(number)

    def standing_text(self, number) -> str:
        on_screen = self.controller.facts.arm == arm_sequence.ON_SCREEN
        rest = STANDING_REST_SCREEN if on_screen else STANDING_REST
        return '\n\n'.join([STANDING_TEXT, rest.format(n=number)])

    def show_standing(self, number) -> None:
        """The box, not modal: the station goes on, GO TO REST POSE included."""
        self._close_standing_box()
        box = QMessageBox(QMessageBox.Warning, STANDING_TITLE, self.standing_text(number),
                          parent=self.shell.windows[-1] if self.shell.windows else None)
        anyway = box.addButton(ANYWAY_TEXT, QMessageBox.DestructiveRole)
        wait = box.addButton(WAIT_TEXT, QMessageBox.RejectRole)
        box.setDefaultButton(wait)
        box.setEscapeButton(wait)
        box.setWindowModality(Qt.NonModal)
        box.setAttribute(Qt.WA_DeleteOnClose)
        anyway.clicked.connect(self.shut_down_anyway)
        self.standing_box = box
        box.show()

    def shut_down_anyway(self) -> bool:
        """SHUT DOWN with the arm standing: the PIN first. True if begun."""
        parent = self.shell.windows[-1] if self.shell.windows else None
        if not pin_dialog.require(parent, ANYWAY_PIN):
            return False
        self._close_standing_box()
        self.waiting = set()
        return self.shell.shutdown_from_switch()

    def _close_standing_box(self) -> None:
        box, self.standing_box = self.standing_box, None
        if box is not None:
            box.close()

    # --- what the switches do --------------------------------------------------

    def _arm(self, action) -> None:
        if action == startup.TURN_ON:
            self.panel.switch_arm(True)
        elif action == startup.TO_REAL:
            self.panel.switch_screen(False)
        elif action == startup.TO_SCREEN:
            self.panel.switch_screen(True)

    # --- the screen -----------------------------------------------------------------

    def screen_switch_flipped(self, number, on) -> bool:
        """A switch on the page was clicked. True if it moved."""
        if (number == startup.REAL_ARM
                and not self.shell.ops_view.confirm_arm_switch(on)):
            return False
        return self.controller.set_screen_switch(number, on)

    def screen_first_requested(self, on) -> bool:
        """The box was clicked. True if the screen's say changed."""
        on = bool(on)
        if on == self.controller.switches.screen_first:
            return False
        if on:
            if not pin_dialog.require(self.page, SCREEN_FIRST_PIN):
                return False
        else:
            changes = self.controller.switches.handover()
            if changes and not self.confirm_handover(self.handover_text(changes)):
                return False
        self.controller.set_screen_first(on)
        self.save_screen_first(on)
        self.on_screen_first(on)
        return True

    @staticmethod
    def handover_text(changes) -> str:
        lines = [f'  • {startup.BY_NUMBER[n].number} {startup.BY_NUMBER[n].label}: '
                 f'{"ON" if on else "OFF"}' for n, on in sorted(changes.items())]
        return '\n\n'.join([HANDOVER_ASK, HANDOVER_CHANGES + '\n' + '\n'.join(lines)])

    def confirm_handover(self, text) -> bool:
        answer = QMessageBox.question(self.page, HANDOVER_TITLE, text,
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def redraw(self) -> None:
        c = self.controller
        lights = c.lights()
        state = c.facts.arm
        busy = state == arm_sequence.UNKNOWN or state in arm_sequence.BUSY
        self.page.show_state(c.switches.effective(), c.switches.panel_live,
                             c.switches.panel_in_charge, c.switches.screen_first,
                             lights, arm_busy=busy)
        self._publish(lights)
