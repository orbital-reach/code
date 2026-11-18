"""The startup switches wired into the station (D-071).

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
"""

import time

from PyQt5.QtWidgets import QMessageBox

from arm_station.panel import startup
from arm_station.panel import wiring as panel_wiring
from arm_station.power import arm_sequence
from arm_station.ui import pin_dialog

HANDOVER_TITLE = 'Hand the switches back'
HANDOVER_ASK = 'Hand switches 3-5 back to the control panel?'
HANDOVER_CHANGES = 'Its switches then count, and these change:'
SCREEN_FIRST_PIN = "put the screen in charge of the control panel's switches"


def open_controller(layout):
    """A StartupController for the panel's layout (None: no panel here).

    Which buttons and knobs have a light of their own comes from the
    wiring's `outputs:`; a wiring that does not load costs those lights,
    never the switches.
    """
    buttons = dict(layout.buttons) if layout is not None else {}
    always = tuple(layout.always) if layout is not None else ()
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
                                     always=always,
                                     power_switches=startup.read_power_switches())


class StartupLink:
    """The controller, the page, and what each switch does, joined."""

    def __init__(self, controller, shell, lighting=None, publish_lights=None,
                 clock=time.monotonic):
        self.controller = controller
        self.shell = shell
        self.panel = shell.ops_view.control_panel
        self.page = self.panel.startup_page
        self.cameras = shell.cameras_view.panel
        self._clock = clock
        self._publish = publish_lights or (lambda lights: None)
        # Kept across restarts (startup.read_screen_first); a test swaps it.
        self.save_screen_first = startup.save_screen_first
        controller.on_feed = self.cameras.set_feed_on
        controller.on_lights = (lighting.set_enabled if lighting is not None
                                else (lambda on: None))
        controller.on_arm = self._arm
        controller.on_power_off = lambda number: shell.shutdown_from_switch()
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
        """Often (the CONTROLS' send rate): the panel gone quiet, and whether
        a real camera's picture is on screen."""
        self.controller.tick(self._clock())
        self.controller.set_fact('feed_shown', self.cameras.real_feed_shown())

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
