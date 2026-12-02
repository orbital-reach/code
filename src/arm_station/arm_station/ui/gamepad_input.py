"""Hands a gamepad's moves to the CONTROLS panel (D-027).

`control/gamepad.py` decides what each message means; this only applies the
answer, and only what CHANGED. Re-applying every level on every message
would pin an on-screen stick that a finger is holding while the gamepad sits
untouched, so a control the gamepad has not moved is left to whoever has.

In SCREEN MODE (D-079) the arm's controls are let go of, and what the
layout's `screen:` controls say goes to `on_screen` instead: the station's
pointer, its freeze, and the game.
"""

import time

from arm_station.control.gamepad import GamepadMapper


class GamepadInput:
    """A gamepad, driving one panel through its public calls."""

    def __init__(self, panel, layout, clock=time.monotonic, on_event=None,
                 on_screen=None):
        self.panel = panel
        self.mapper = GamepadMapper(layout)
        self._clock = clock
        # Called with the mapper's SWITCHED_ON, SWITCHED_OFF or LOST. The
        # station writes them into the MISSION LOG.
        self._on_event = on_event
        # Called with (Output.screen, Output.screen_event,
        # Output.screen_always) whenever SCREEN MODE is on or has just
        # changed (D-079).
        self._on_screen = on_screen
        # semantic -> the value this gamepad last put on it. Missing is zero.
        self._applied = {}

    # --- what the arm reports, as the panel gets it -------------------------

    def set_mode(self, mode) -> None:
        if mode != self.mapper.mode:
            # The panel relayouts and releases every control on a new mode.
            self._applied = {}
        self.mapper.set_mode(mode)

    def set_speed(self, word) -> None:
        self.mapper.set_speed(word)

    def set_joints(self, names) -> None:
        self.mapper.set_joints(names)

    def set_selected_joint(self, name) -> None:
        self.mapper.set_selected_joint(name)

    def set_ignored(self, ignored: bool) -> None:
        """THE SCREEN IS IN CHARGE (D-079): ignore all but the freeze, now."""
        self.mapper.set_ignored(ignored)
        out = self.mapper.refeed()
        if out is not None:
            self._apply(out)

    # --- the gamepad --------------------------------------------------------

    def on_joy(self, axes, buttons) -> None:
        """One message from the gamepad's reader."""
        self._apply(self.mapper.feed(axes, buttons, self._clock()))

    def tick(self) -> None:
        """Called at the panel's send rate: lets go when the reader has gone."""
        out = self.mapper.tick(self._clock())
        if out is not None:
            self._apply(out)

    def _apply(self, out) -> None:
        changed = {s: v for s, v in out.levels.items()
                   if self._applied.get(s, 0.0) != v}
        if changed:
            self.panel.drive_axes(changed)
            self._applied.update(changed)
        for semantic in out.presses:
            self.panel.press(semantic)
        for target, level in out.station_levels.items():
            # The on-screen slider's own call, as a finger on it makes.
            control = getattr(self.panel, target, None)
            if control is not None:
                control.set_level(level)
        if out.mode is not None:
            self.panel.request_mode(out.mode)
            # request_mode released every control.
            self._applied = {}
        if out.joint is not None:
            self.panel.request_joint(out.joint)
            self._applied = {}
        if out.event is not None and self._on_event is not None:
            self._on_event(out.event)
        screen = (out.screen is not None or out.screen_event is not None
                  or out.screen_always)
        if screen and self._on_screen is not None:
            self._on_screen(out.screen, out.screen_event, list(out.screen_always))
