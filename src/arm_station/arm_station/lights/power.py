"""The lights' smart plug: on when the station starts, off at SHUT DOWN.

The plug (lights.toml's plug_node) powers the decoder's 24 V supply, and
later the ESP32's USB brick too. It is switched like the arm's and the
camera Pi's (power/plug.py: chip-tool, the shared lock, a switch counts
only on the plug's SUCCESS), but nothing here needs their care: cutting
LEDs harms nothing, so there is no parking and no halting first.

What it reports follows SHUT DOWN's rule for judging a device (D-025): a
working state the moment it starts, then OFF only once the plug said so.
After a power cut the plug stays off (start-up-on-off 0, 2026-10-13), so
the station's start is what turns the lights on.
"""

from arm_station.lights import plan

# A switch is tried this many times before it counts as failed, as the arm
# and camera sequences do: the plug has gone unanswered for a read or two
# before (docs/remote-power.md section 15).
SWITCH_TRIES = 3


class LightsPower:

    def __init__(self, plug, report, log):
        self.plug = plug          # a power/plug.py MatterPlug, or a fake
        self._report = report     # one plan.* state code per call
        self._log = log
        self.off = False          # switched off on request: nothing to drive

    def turn_on(self, only_if_off: bool = False) -> bool:
        """Switch the plug on. With `only_if_off`, as at the station's start,
        a plug that is on is left alone and one that cannot be read is not
        switched: that is a plug nobody can see, and starting has to go on."""
        self._report(plan.POWERING_ON)
        if only_if_off:
            state = self.plug.is_on()
            if state is None:
                self._log('the lights plug could not be read; not switching it')
                self.off = False
                return False
            if state:
                self.off = False
                return True
        if self._switch(True):
            self.off = False
            return True
        self._report(plan.FAILED_ON)
        return False

    def turn_off(self) -> bool:
        """Switch the plug off; OFF once the plug confirms it."""
        self._report(plan.POWERING_OFF)
        if self._switch(False):
            self.off = True
            self._report(plan.OFF)
            return True
        self._report(plan.FAILED_OFF)
        return False

    def _switch(self, on: bool) -> bool:
        return any(self.plug.switch(on) for _ in range(SWITCH_TRIES))
