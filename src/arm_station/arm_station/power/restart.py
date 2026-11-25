"""THE POWER WAS CUT: what its notice says, and what RESTART EVERYTHING asks (D-080).

No ROS and no Qt. The shell feeds it the supervisor's findings, in which a
POWER_CUT says which devices went silent together and which are still off
(health/power_cut.py), and each power node's report; both windows' notices
are drawn from it (ui/power_cut_notice.py).

**The notice shows while the supervisor says a cut lasts**, unless NOT NOW
was pressed for that cut; the MISSION LOG keeps its line either way, and the
next cut shows again. It says what went, what is still off, and to release
the emergency stop and press RESTART EVERYTHING. When the station's own
network went with the router, the notice first shows once the router is
back, because only then does the GUI hear the supervisor again
(camera-pipeline.md s9, 2026-11-24).

**RESTART EVERYTHING asks each device the cut left off**, the way the
station's opening does (D-026), except that the arm comes back on the
screen arm (the user, 2026-11-24, "on screen arm first"):

- the real arm: arm_power's back_on (power/arm_sequence.py), the screen
  arm's stack first, then the plug;
- the camera computer: camera_pi_power's wake. Its plug comes back on by
  itself after a cut (remote-power.md s15), so the Pi is usually already
  booting, and wake leaves it to;
- the room lights: their plug on (lights/power.py). It stays off after a cut.

A yes first, as TURN ARM ON asks one, and no PIN, as it asks none: nothing
here moves the arm. Whatever cannot be asked (the lights with no plug in
lights.toml) is left to come back by itself.
"""

from dataclasses import dataclass

from arm_station.health import codes
from arm_station.lights import plan as lights_plan
from arm_station.power import arm_sequence as arm_states
from arm_station.power import sequence as camera_states

# The supervisor's names for the devices (health/power_cut.DEVICES).
ARM = 'arm'
CAMERA_PI = 'camera_pi'
LIGHTS = 'lights'
DEVICES = (ARM, CAMERA_PI, LIGHTS)

NAMES = {ARM: 'the real arm', CAMERA_PI: 'the camera computer',
         LIGHTS: 'the room lights'}

BUSY = {ARM: arm_states.BUSY, CAMERA_PI: camera_states.BUSY,
        LIGHTS: lights_plan.BUSY}
FAILED = {ARM: arm_states.FAILED, CAMERA_PI: camera_states.FAILED,
          LIGHTS: lights_plan.FAILED}

# Why a device did not come back, by the state its node reported.
WHY_FAILED = {
    ARM: {arm_states.FAILED_NO_PLUG: 'its plug did not answer',
          arm_states.FAILED_BOOT: 'it did not start up',
          arm_states.FAILED_SCREEN: 'the arm on the screen did not start'},
    CAMERA_PI: {camera_states.FAILED_NO_WAKER: 'its plug did not answer',
                camera_states.FAILED_BOOT: 'it did not start up'},
    LIGHTS: {lights_plan.FAILED_ON: 'their plug did not answer'},
}
WHY_UNKNOWN = 'it did not work'

TITLE = 'THE POWER WAS CUT'
RESTART_TEXT = 'RESTART EVERYTHING'
NOT_NOW_TEXT = 'NOT NOW'
WHAT_WENT = ('{devices} stopped answering at the same moment. That is what '
             'happens when the emergency stop cuts their power.')
WHAT_TO_DO = ('When it is safe, release the emergency stop, then press '
              f'{RESTART_TEXT}.')
ARM_STAYS_STILL = ('The real arm switches on where it is and stays still: the '
                   'controls fly the arm on the screen until you press SWITCH '
                   'TO REAL ARM.')
STILL_OFF = 'Still off: {devices}.'
RESTARTING = 'Switching back on.'
# TURN ARM ON's own estimate (the shell's BUSY_WORDS).
RESTARTING_ARM = 'Switching back on. The real arm takes about two minutes.'
DID_NOT_COME_BACK = '{device} did not come back: {why}.'
TRY_AGAIN = ('If the emergency stop is still pressed in, release it, wait a '
             f'minute, and press {RESTART_TEXT} again.')

CONFIRM_TITLE = 'Restart everything'
CONFIRM_ASK = 'Switch everything back on?'
CONFIRM_WHAT = {
    ARM: ('The real arm switches on where it is and stays still. With its '
          'power cut it went limp, so check that it has not fallen onto '
          'anything. The controls fly the arm on the screen until SWITCH TO '
          'REAL ARM.'),
    CAMERA_PI: ('The camera computer starts by itself once its power is back; '
                'if its plug is off, it is switched on.'),
    LIGHTS: 'The room lights switch on.',
}


@dataclass(frozen=True)
class Cut:
    devices: tuple
    off: tuple
    at: str
    """The supervisor's name for this cut, so NOT NOW lasts for it alone."""


def cut_from(findings):
    """The POWER_CUT in a diagnostics message, as a Cut, or None."""
    for finding in findings:
        if (finding.subsystem == codes.SUBSYSTEM_POWER
                and finding.code == codes.POWER_CUT):
            values = finding.values or {}
            return Cut(devices=_names(values.get('cut', '')),
                       off=_names(values.get('off', '')),
                       at=str(values.get('at', '')))
    return None


def _names(text) -> tuple:
    return tuple(name for name in str(text).split(',') if name)


def joined(names) -> str:
    """'the real arm, the camera computer and the room lights'."""
    words = [NAMES.get(name, name) for name in names]
    if len(words) <= 1:
        return ''.join(words)
    return f'{", ".join(words[:-1])} and {words[-1]}'


def _capital(text) -> str:
    return text[:1].upper() + text[1:]


class RestartModel:

    def __init__(self):
        self.cut = None
        self._states = {}
        self._dismissed = None   # the cut NOT NOW was pressed for
        self._asked_for = None   # the cut RESTART EVERYTHING was pressed for
        self._asked = ()
        self._failed = {}        # device -> its FAILED_* since the press

    # --- what it is told -----------------------------------------------------

    def apply_findings(self, findings) -> None:
        self.cut = cut_from(findings)

    def reported(self, device, state) -> None:
        """A power node's report: `device` one of DEVICES."""
        self._states[device] = state
        if (self._pressed_now() and device in self._asked
                and state in FAILED.get(device, ())):
            self._failed[device] = state

    def dismiss(self) -> None:
        """NOT NOW: hidden until the next cut."""
        if self.cut is not None:
            self._dismissed = self.cut.at

    def pressed(self, asked) -> None:
        """RESTART EVERYTHING asked these devices."""
        if self.cut is None:
            return
        self._asked_for = self.cut.at
        self._asked = tuple(asked)
        self._failed = {}

    # --- what it says ----------------------------------------------------------

    @property
    def visible(self) -> bool:
        return self.cut is not None and self.cut.at != self._dismissed

    def to_ask(self, askable) -> tuple:
        """The devices RESTART EVERYTHING would ask: still off, and one the
        station has a way to ask (`askable`, device names)."""
        if self.cut is None:
            return ()
        return tuple(name for name in self.cut.off if name in askable)

    def busy(self) -> bool:
        """Something RESTART EVERYTHING asked is still switching."""
        return self._pressed_now() and any(
            self._states.get(name) in BUSY.get(name, ()) for name in self._asked)

    def can_restart(self, askable) -> bool:
        return bool(self.to_ask(askable)) and not self.busy()

    def text(self, askable=DEVICES) -> str:
        if self.cut is None:
            return ''
        paragraphs = [WHAT_WENT.format(devices=_capital(joined(self.cut.devices)))]
        if not self._pressed_now():
            paragraphs.append(WHAT_TO_DO)
            if ARM in self.to_ask(askable):
                paragraphs.append(ARM_STAYS_STILL)
        elif self._failed:
            paragraphs += [DID_NOT_COME_BACK.format(
                device=_capital(NAMES.get(name, name)),
                why=WHY_FAILED.get(name, {}).get(state, WHY_UNKNOWN))
                for name, state in self._failed.items()]
            paragraphs.append(TRY_AGAIN)
        else:
            paragraphs.append(RESTARTING_ARM if ARM in self._asked else RESTARTING)
        if self.cut.off:
            paragraphs.append(STILL_OFF.format(devices=joined(self.cut.off)))
        return '\n\n'.join(paragraphs)

    def confirm_text(self, asked) -> str:
        return '\n\n'.join([CONFIRM_ASK] + [CONFIRM_WHAT[name] for name in asked
                                            if name in CONFIRM_WHAT])

    def _pressed_now(self) -> bool:
        return self.cut is not None and self._asked_for == self.cut.at
