"""SCREEN MODE, put together (D-079): the freeze, the pointer, the game, the log.

The control panel's switch 6. `GamepadInput` hands over what the layout's
`screen:` controls say (`on_screen`), and this sends each part on:

- **the freeze**: SCREEN MODE on freezes the arm, off lets go of a freeze
  it made (`screen_nav.ScreenFreeze` decides), sent as teleop's absolute
  `/arm_teleop/set_halted`, never /joy's STOP, which toggles. Help pressed
  in SCREEN MODE toggles Help's freeze, as it does flying: whether the arm
  stays frozen after SCREEN MODE. `on_help` hears whether Help's freeze is
  on, SCREEN MODE's own left out, for Help's light (panel/startup.py).
- **the pointer and ring** over the station's windows (`ScreenPointer`),
- **or the game**, while Exploration Descent is open: any stick leans and
  pushed up fires, and so does OPEN held; OPEN is START on its start page
  and CLOSE is CLOSE GAME (`lander.launcher.panel_line`). The pointer waits.
- **the MISSION LOG**: SCREEN MODE ON and OFF. A panel gone quiet says
  CONTROL PANEL DISCONNECTED already, and leaves the arm frozen.

No Qt of its own, so a test drives it with fakes.
"""

from arm_station.control import gamepad as gp
from arm_station.control import screen_nav as sn

# The contract's freeze, the panel's `always:` press (the big button).
FREEZE = 'halt'


class ScreenMode:
    """SCREEN MODE's parts, from the panel's SCREEN MODE output."""

    def __init__(self, pointer, request_halted, lander=None, note=None):
        self.pointer = pointer
        self.freeze = sn.ScreenFreeze()
        self._request_halted = request_halted
        self._lander = lander
        self._note = note if note is not None else (lambda on: None)
        self._in_game = False
        self._game_click = False
        # Told ScreenFreeze.help_frozen whenever it changes, and first as
        # teleop is first heard: the station sets it.
        self.on_help = lambda frozen: None
        self._help = None

    @property
    def on(self) -> bool:
        return self.freeze.screen

    # --- what the station reports ------------------------------------------------

    def halted_changed(self, halted: bool) -> None:
        """/arm_teleop/halted, as teleop says it."""
        self._ask(self.freeze.halted_reported(halted))
        self._tell_help()

    # --- the panel ------------------------------------------------------------------

    def on_screen(self, state, event, always) -> None:
        """GamepadInput's on_screen: the state, SCREEN MODE's change, and the
        `always` presses made in it."""
        if event == gp.SWITCHED_ON:
            self._ask(self.freeze.screen_on())
            self.pointer.set_active(True)
            self._note(True)
        elif event == gp.SWITCHED_OFF:
            self._ask(self.freeze.screen_off())
            self._end()
            self._note(False)
        elif event == gp.LOST:
            self._ask(self.freeze.panel_lost())
            self._end()
        if FREEZE in always:
            self._ask(self.freeze.freeze_pressed())
        self._tell_help()
        if state is not None and self.on:
            self._route(state)

    def _route(self, state) -> None:
        game = self._lander is not None and self._lander.running
        self.pointer.set_paused(game)
        if not game:
            self._leave_game()
            self.pointer.feed(state)
            return
        if not self._in_game:
            # A press already held as the game takes over (the OPEN that
            # pressed PLAY, say) is not a press of START.
            self._in_game = True
            self._game_click = state.click
        lean, rocket = sn.game_controls(state)
        press = state.click and not self._game_click
        self._game_click = state.click
        self._lander.send_panel(lean, rocket, press, state.back)

    def _leave_game(self) -> None:
        if self._in_game:
            self._in_game = False
            self._game_click = False
            if self._lander is not None:
                self._lander.send_panel(0, False)

    def _end(self) -> None:
        self._leave_game()
        self.pointer.set_active(False)

    def _ask(self, halted) -> None:
        if halted is not None:
            self._request_halted(halted)

    def _tell_help(self) -> None:
        if self.freeze.halted is None:
            return                   # teleop not heard: nothing to tell
        frozen = self.freeze.help_frozen
        if frozen != self._help:
            self._help = frozen
            self.on_help(frozen)
