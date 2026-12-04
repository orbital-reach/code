"""The control panel's startup switches and status lights (D-072).

No Qt and no ROS, like `control/gamepad.py`: this is the half that decides,
and the half worth testing exhaustively. `ui/startup_page.py` draws it, and
`station_app.py` hands it what the station reports and does what it asks.

**The switches, the user's numbering (2026-11-18).** Six toggles, each with
the light beside it but the first:

    1  POWER         wired to the panel Pi's wake pin, GPIO 3, not to the
                     chips. On: the Pi boots and wakes the station computer.
                     Off: everything shuts down, the computer last.
    2  SCREENS       the monitors and the station's GUI. Off: SHUT DOWN.
    3  CAMERA FEED   every view in the cameras window shown, or not.
    4  LIGHTS        the room's lights as the station has them set, or dark.
    5  REAL ARM      on: the real arm. Off: the arm on the screen.
    6  SCREEN MODE   on: the arm frozen, and the panel drives the screen
                     (D-079, 2026-11-21; it was PANEL, the panel's on/off).

Switches 1 and 2 are power, and only the panel has them. 3, 4 and 5 the
screen has too (the page in CONTROLS), and **who is in charge** says whose
positions count: the panel's, while it is connected and the screen has not
been put in charge (THE SCREEN IS IN CHARGE, behind the PIN); the screen's
otherwise. Since D-079 that box is the panel's off as well: checked, its
sticks, buttons and SCREEN MODE are ignored too, its freeze never. While
the panel is in charge the screen's switches follow it, so handing over
changes nothing until somebody moves a switch. Switch 6 is the panel's
alone.

**Each light, the user's words (2026-11-18), as `lights()` works them out:**

    A  the station computer   blinks while it boots, steady once up; the
                              panel's Pi shows it before the station can
    B  the camera computer    off when off, slow while it boots, steady up
    C  the arm's computer     off when off, slow while it connects, steady
                              ready to drive, fast while the arm is pushing
                              on something
    D  the door               off shut; open, fast with the arm on and slow
                              with it off
    E  frozen                 on while the arm is frozen
    F  beside switch 2        blinks until the station is ready, then steady
    G  beside switch 3        blinks until a camera's picture is on screen
    H  beside switch 4        blinks until the lights answer
    I  beside switch 5        blinks until the real arm is ready to drive
    J  beside switch 6        on while SCREEN MODE is on

F to I are off while their switch is. Lights named after a button or a
knob are that control's own: a button's is lit while it is held and the
station acts on it, so with the panel ignored only the freeze button
lights, and in SCREEN MODE only freeze, press and back (Open and Close
gripper); a knob's is lit while the panel flies the arm (the user,
2026-11-18: while switch 6, then the panel's on, was on).

**The freeze button's light stays on while Help's freeze is on** (the
user, 2026-12-04: "make it stay red when the estop is on"): the arm
frozen, SCREEN MODE's own freeze left out, so that in SCREEN MODE, where
the arm is frozen anyway, each Help press still shows (`help_on`). E shows
every freeze. The panel has no help light of its own (control-panel.md
s22); `help` is this light too, for a panel that has one.

**The panel's Pi does the blinking** (control-panel.md s6), so a busy
station never makes a light stutter. These are the words it is told.
"""

from dataclasses import dataclass, field
import os
from pathlib import Path

from arm_station.panel import keeper as panel_keeper
from arm_station.power import arm_sequence as arm
from arm_station.power import sequence as cameras

# --- the lights' patterns --------------------------------------------------------

OFF = 'off'
ON = 'on'
SLOW = 'slow'
BLINK = 'blink'
FAST = 'fast'
PATTERNS = (OFF, ON, SLOW, BLINK, FAST)

# One on and one off, in seconds. Chosen 2026-11-18, not yet seen on the
# panel. **Fast is no faster than 2.5 flashes a second**: these lights face
# children, flashing at 3 a second and more can trigger seizures in some
# (the usual guideline, WCAG's "three flashes"), and the room's strips
# already refuse anything under 0.5 s a cycle (arm_interfaces/Blink.msg).
# Every light blinks from one clock, so two that blink alike blink together.
BLINK_PERIOD_S = {SLOW: 2.0, BLINK: 1.0, FAST: 0.4}
# The fastest a light may flash, in flashes (cycles) a second.
MOST_FLASHES_PER_S = 3.0

# The lights on ROS (arm_interfaces/PanelLights, latched), and each
# pattern's code in it. The GUI publishes; panel_driver sends them on.
LIGHTS_TOPIC = '/station/panel/lights'
PATTERN_CODES = {OFF: 0, ON: 1, SLOW: 2, BLINK: 3, FAST: 4}


def lit(pattern: str, t: float) -> bool:
    """Whether a light showing `pattern` is on at `t` seconds."""
    if pattern == ON:
        return True
    period = BLINK_PERIOD_S.get(pattern)
    if period is None:
        return False
    return (t % period) < period / 2


# --- the switches ----------------------------------------------------------------

POWER, SCREENS, CAMERA_FEED, LIGHTS, REAL_ARM, SCREEN_MODE = 1, 2, 3, 4, 5, 6


@dataclass(frozen=True)
class Switch:
    number: int
    name: str          # its button in panel.yaml
    label: str         # on the screen
    light: str | None  # the light beside it
    on_screen: bool    # the screen has one of its own


SWITCHES = (
    Switch(POWER, 'switch_1', 'POWER', None, False),
    Switch(SCREENS, 'switch_2', 'SCREENS', 'F', False),
    Switch(CAMERA_FEED, 'switch_3', 'CAMERA FEED', 'G', True),
    Switch(LIGHTS, 'switch_4', 'LIGHTS', 'H', True),
    Switch(REAL_ARM, 'switch_5', 'REAL ARM', 'I', True),
    Switch(SCREEN_MODE, 'switch_6', 'SCREEN MODE', 'J', False),
)
BY_NUMBER = {s.number: s for s in SWITCHES}
SCREEN_SWITCHES = tuple(s.number for s in SWITCHES if s.on_screen)

# Where the screen's own switches start: the station as it was before
# there were switches. The feed shown, the lights on, and the arm on the
# screen, which is where the station opens (D-039).
SCREEN_START = {CAMERA_FEED: True, LIGHTS: True, REAL_ARM: False}

STATUS_LIGHTS = ('A', 'B', 'C', 'D', 'E')
SWITCH_LIGHTS = ('F', 'G', 'H', 'I', 'J')
LIGHT_NAMES = STATUS_LIGHTS + SWITCH_LIGHTS

# What the status lights stand for, on the screen.
LIGHT_LABELS = {
    'A': 'STATION COMPUTER',
    'B': 'CAMERA COMPUTER',
    'C': 'ARM',
    'D': 'DOOR',
    'E': 'FROZEN',
}

# The help light (the user, 2026-11-18): "another led that turns on when the
# help button is pressed". The panel has none (control-panel.md s22), and the
# freeze button's own light does its job: both show `help_on`.
HELP_LIGHT = 'help'

# /arm/contact's levels (arm_interfaces/ArmContact) that mean pushing.
PUSHING = frozenset({'CONTACT', 'HARD'})

# The arm's own computer is on: powered, or on its way on or off.
ARM_ON = arm.POWERED | {arm.STARTING, arm.CONNECTING, arm.STOPPING,
                        arm.TO_SCREEN, arm.CHANGING_TOOL}


@dataclass
class Facts:
    """What the station reports, for the lights. None is not reported."""

    host_stopping: bool = False      # switch 1 turned off: the computer is going
    station_ready: bool = False      # /station/ready
    camera_pi: str | None = None     # camera_pi_power's state
    feed_shown: bool = False         # a real camera's picture is on screen
    lights: str | None = None        # the lights node's state
    arm: str | None = None           # arm_power's state
    contact: str | None = None       # /arm/contact's level
    halted: bool = False             # /arm_teleop/halted
    # Help's freeze, as SCREEN MODE's router works it out from its own copy
    # of /arm_teleop/halted (ScreenFreeze.help_frozen); None with no router.
    help_frozen: bool | None = None
    door: str | None = None          # /station/door/state
    # The switches as they count (effective), by number; None not known.
    switches: dict = field(default_factory=dict)
    screen_mode: bool | None = None  # SCREEN MODE on: switch 6, counted (D-079)


def _camera_light(state) -> str:
    if state == cameras.UP:
        return ON
    if state in (cameras.CHECKING, cameras.STOPPING, cameras.WAKING, cameras.BOOTING):
        return SLOW
    # Shut down refused: it is still running and answering.
    if state == cameras.FAILED_SHUTDOWN:
        return ON
    return OFF


def _arm_light(state, contact) -> str:
    if state in arm.CONNECTED and contact in PUSHING:
        return FAST
    if state in arm.POWERED:
        return ON
    if state in arm.BUSY:
        return SLOW
    # Off, not known, or failed: a failure holds 30 s and then the plain
    # state replaces it (arm_power's FAILURE_HOLD_S); the screen says why.
    return OFF


def _switch_light(on, ready) -> str:
    if on is False:
        return OFF
    return ON if ready else BLINK


def help_on(facts: Facts) -> bool:
    """Help's freeze is on: the arm frozen, and not by SCREEN MODE alone.

    Flying, every freeze is Help's, STOP on screen's included: one button
    toggles it on /joy. In SCREEN MODE the arm is frozen whatever Help says,
    so only a freeze that will outlast SCREEN MODE counts. SCREEN MODE's
    router says which (`help_frozen`), from one copy of teleop's word: the
    `halted` here comes from another slot on the same signal, so the two
    read together are half-updated between them. With no router, `halted`.
    """
    if facts.help_frozen is not None:
        return facts.help_frozen
    return bool(facts.halted)


def lights(facts: Facts) -> dict:
    """Every status and switch light, A to J, and the help light."""
    sw = facts.switches
    door = OFF
    if facts.door == 'OPEN':
        door = FAST if facts.arm in ARM_ON else SLOW
    frozen = ON if facts.halted else OFF
    return {
        'A': BLINK if facts.host_stopping else ON,
        'B': _camera_light(facts.camera_pi),
        'C': _arm_light(facts.arm, facts.contact),
        'D': door,
        'E': frozen,
        # Switch 2 not known means no panel: the screen being up is the
        # answer to whether the screens and the station are on.
        'F': _switch_light(sw.get(SCREENS), facts.station_ready),
        'G': _switch_light(bool(sw.get(CAMERA_FEED)), facts.feed_shown),
        'H': _switch_light(bool(sw.get(LIGHTS)), facts.lights == 'ONLINE'),
        'I': _switch_light(bool(sw.get(REAL_ARM)), facts.arm in arm.CONNECTED),
        'J': ON if facts.screen_mode else OFF,
        HELP_LIGHT: ON if help_on(facts) else OFF,
    }


def boot_lights(switches: dict, host_stopping: bool = False) -> dict:
    """The lights before the station's GUI is up, or after it has gone.

    What the panel's driver can say alone: the computer is up (it is
    running), and which switches are on and waiting.
    """
    out = {name: OFF for name in LIGHT_NAMES}
    out['A'] = BLINK if host_stopping else ON
    for number, light in ((SCREENS, 'F'), (CAMERA_FEED, 'G'), (LIGHTS, 'H'),
                          (REAL_ARM, 'I')):
        out[light] = BLINK if switches.get(number) else OFF
    out['J'] = ON if switches.get(SCREEN_MODE) else OFF
    out[HELP_LIGHT] = OFF
    return out


def control_lights(held, buttons, knobs, panel_on: bool, always=(),
                   screen_mode: bool = False, screen_buttons=(),
                   helping: bool = False) -> dict:
    """The lit buttons' and knobs' lights.

    A button's while it is held and the station acts on it: with the panel
    ignored only the `always` ones (the freeze); in SCREEN MODE those and
    `screen_buttons`, press and back (D-079). The `always` ones also while
    `helping`, Help's freeze on (`help_on`), however the panel stands. A
    knob's while the panel flies the arm: counted, and not in SCREEN MODE.
    """
    out = {}
    for name in buttons:
        acted_on = name in always or (
            panel_on and (not screen_mode or name in screen_buttons))
        out[name] = ON if (name in held and acted_on
                           or helping and name in always) else OFF
    for name in knobs:
        out[name] = ON if panel_on and not screen_mode else OFF
    return out


# --- who is in charge, and where each switch is -----------------------------------

class StartupSwitches:
    """The panel's switches and the screen's, and which count.

    `physical` is what the panel last said (None for a switch it has not,
    or with no panel). `screen` is the screen's own 3, 4 and 5. `effective`
    is the position each switch has for the station.
    """

    def __init__(self):
        self.physical = {s.number: None for s in SWITCHES}
        self.screen = dict(SCREEN_START)
        self.panel_live = False
        self.screen_first = False

    @property
    def panel_in_charge(self) -> bool:
        return self.panel_live and not self.screen_first

    def effective(self) -> dict:
        """Number -> on, off, or None for a power switch no panel reports."""
        out = {}
        for s in SWITCHES:
            if s.on_screen and not self.panel_in_charge:
                out[s.number] = self.screen[s.number]
            else:
                out[s.number] = self.physical[s.number]
        return out

    def set_physical(self, positions: dict) -> None:
        """The panel's positions, by number. While in charge, the screen's
        switches follow them."""
        for number, on in positions.items():
            if number in self.physical:
                self.physical[number] = None if on is None else bool(on)
        self._follow()

    def set_panel_live(self, live: bool) -> None:
        self.panel_live = bool(live)
        if not self.panel_live:
            self.physical = {s.number: None for s in SWITCHES}
        self._follow()

    def set_screen_first(self, on: bool) -> None:
        self.screen_first = bool(on)
        self._follow()

    def set_screen(self, number: int, on: bool) -> bool:
        """The screen's switch moved. False if the screen has no such switch,
        or the panel is in charge of it."""
        if number not in SCREEN_SWITCHES or self.panel_in_charge:
            return False
        self.screen[number] = bool(on)
        return True

    def handover(self) -> dict:
        """What would change if the panel took charge now: number -> its
        position. For the confirmation before the screen hands back. SCREEN
        MODE is in it when the panel's is on: the arm freezes (D-079)."""
        if not self.panel_live:
            return {}
        changes = {n: self.physical[n] for n in SCREEN_SWITCHES
                   if self.physical[n] is not None and self.physical[n] != self.screen[n]}
        if self.physical[SCREEN_MODE] is True:
            changes[SCREEN_MODE] = True
        return changes

    def _follow(self) -> None:
        if self.panel_in_charge:
            for number in SCREEN_SWITCHES:
                if self.physical[number] is not None:
                    self.screen[number] = self.physical[number]


# --- switch 5: the real arm or the one on the screen -------------------------------

TURN_ON = 'turn_on'          # TURN ARM ON
TO_REAL = 'to_real'          # SWITCH TO REAL ARM
TO_SCREEN = 'to_screen'      # SWITCH TO SIMULATION


def arm_action(want_real: bool, state):
    """What to ask arm_power for, now, so the arm flown is the one wanted.

    None when nothing needs asking. A state that is not settled (not
    reported, being worked out, busy, or a failure still showing) is
    never acted on: see ArmFollower.
    """
    if want_real:
        if state == arm.OFF:
            return TURN_ON
        if state == arm.ON_SCREEN:
            return TO_REAL
        return None
    if state in arm.CONNECTED:
        return TO_SCREEN
    return None


def settled(state) -> bool:
    return (state is not None and state != arm.UNKNOWN
            and state not in arm.BUSY and state not in arm.FAILED)


class ArmFollower:
    """Switch 5, acted on once each time it moves.

    A move while arm_power is busy waits for it to settle. Each move is
    acted on at most once: a TURN ARM ON that fails is not tried again until
    the switch moves again, so a dead arm cannot be switched on and off by
    itself every 30 s. Nor is the switch put back over a choice made on the
    ARM VIEW's own buttons: the switch and the arm then disagree, and light
    I says so, until the switch is moved.
    """

    def __init__(self):
        self._pending = None      # the position not yet acted on
        self._state = None

    @property
    def pending(self):
        return self._pending

    def switch_moved(self, want_real: bool):
        """The switch's position changed. The action to take now, or None."""
        self._pending = bool(want_real)
        return self._try()

    def arm_reported(self, state):
        """arm_power reported. The action a waiting move takes now, or None."""
        self._state = state
        return self._try()

    def _try(self):
        if self._pending is None or not settled(self._state):
            return None
        action = arm_action(self._pending, self._state)
        self._pending = None
        return action


# --- the station's half: switches in, effects and lights out -----------------------

# Seconds without a line from the panel before its switches count as unknown,
# as the gamepad engine lets go of its controls (control/gamepad.py).
PANEL_STALE_S = 0.5

# Switch 3, 4 or 5 moved, from the panel or the screen, counts once it has
# stayed put this long (control-panel.md s15). Flicked, switches 3 and 4
# would flash every camera view and the room's lights as fast as a hand can
# flick, and three flashes a second and more can trigger seizures
# (BLINK_PERIOD_S). Each position held this long, they change at most twice
# a second: one flash. And a flick of switch 5 does not turn the arm on.
SWITCH_SETTLE_S = 0.5


class StartupController:
    """What the station does with its startup switches, and what its lights show.

    Fed the panel's messages (`panel_joy`, by the layout's button indices)
    and what the station reports (`facts`, `arm_reported`); the screen's
    switches and its "the screen is in charge" box come in through
    `set_screen_switch` and `set_screen_first`. It answers through the
    callbacks, each called only on a change:

        on_feed(on)       switch 3: the cameras window's pictures, or not
        on_lights(on)     switch 4: the room's lights as set, or dark
        on_arm(action)    switch 5: TURN_ON, TO_REAL or TO_SCREEN
        on_power_off(n)   switch 1 or 2 turned off: SHUT DOWN
        on_changed()      anything drawn changed

    **Only a turn to off counts** for switches 1 and 2 (control-panel.md s8,
    question 6): a switch first seen off, or a panel that goes quiet, shuts
    nothing down. With the real arm standing, on_power_off's caller asks
    first (ui/startup_link.py): SHUT DOWN switches it off where it is.

    **A turn counts once it has held** keeper.OFF_HOLD_S, as panel_keeper
    holds it: a child's flick off and on again shuts nothing down
    (control-panel.md s15). **A station panel_keeper started**
    (`from_switches`, its keeper.STARTED_ENV) was started with both on, so
    one first seen off was turned off while it started, and counts.
    """

    def __init__(self, buttons: dict, lit_buttons=(), knobs=(), always=(),
                 screen_buttons=(), from_switches=False,
                 hold_s=panel_keeper.OFF_HOLD_S, settle_s=SWITCH_SETTLE_S):
        # name -> index in the panel's Joy buttons, for the six switches and
        # every held button whose light the station drives.
        self._index = dict(buttons)
        self._lit_buttons = tuple(lit_buttons)
        self._knobs = tuple(knobs)
        self._always = frozenset(always)
        # What the panel's buttons do in SCREEN MODE, press and back (D-079).
        self._screen_buttons = frozenset(screen_buttons)
        self.switches = StartupSwitches()
        self.facts = Facts()
        self.follower = ArmFollower()
        self._applied = {}
        self._was_on = {POWER: bool(from_switches), SCREENS: bool(from_switches)}
        self._hold = hold_s
        self._off_since = {}
        self._settle = settle_s
        self._moving = {}             # switch 3-5 -> (position, since), not yet acted on
        self._shown = None            # the positions last drawn
        self._now = 0.0               # the last time a line or a tick said
        self._held = frozenset()
        self._last_seen = None
        self.on_feed = lambda on: None
        self.on_lights = lambda on: None
        self.on_arm = lambda action: None
        self.on_power_off = lambda number: None
        self.on_changed = lambda: None

    # --- the panel ------------------------------------------------------------

    def panel_joy(self, buttons, now: float) -> None:
        """One message from the panel, its Joy buttons."""
        self._now = now

        def down(name):
            index = self._index.get(name)
            return index is not None and index < len(buttons) and bool(buttons[index])

        self._last_seen = now
        positions = {s.number: down(s.name) for s in SWITCHES if s.name in self._index}
        held = frozenset(name for name in self._lit_buttons if down(name))
        held_changed, self._held = held != self._held, held
        was_live = self.switches.panel_live
        self.switches.panel_live = True
        self.switches.set_physical(positions)
        for number in (POWER, SCREENS):
            on = positions.get(number)
            if on:
                self._was_on[number] = True
                self._off_since.pop(number, None)
                if number == POWER:
                    self.facts.host_stopping = False
            elif on is False and self._was_on[number]:
                since = self._off_since.setdefault(number, now)
                if now - since < self._hold:
                    continue
                del self._off_since[number]
                self._was_on[number] = False
                if number == POWER:
                    self.facts.host_stopping = True
                self.on_power_off(number)
        self._apply(changed=not was_live or held_changed)

    def start(self) -> None:
        """Apply where the switches start, panel or not: called once, when
        everything is connected."""
        self._apply(changed=True)

    def tick(self, now: float) -> None:
        """Called often: the panel's switches go unknown once it is quiet,
        and a switch 3-5 that has settled is acted on."""
        self._now = now
        if (self.switches.panel_live and self._last_seen is not None
                and now - self._last_seen > PANEL_STALE_S):
            self.switches.set_panel_live(False)
            self._held = frozenset()
            self._apply(changed=True)
        elif self._moving:
            self._apply(changed=False)

    # --- the screen -------------------------------------------------------------

    def set_screen_switch(self, number: int, on: bool) -> bool:
        """The screen's switch 3, 4 or 5. False if the panel is in charge."""
        if not self.switches.set_screen(number, on):
            return False
        self._apply(changed=True)
        return True

    def set_screen_first(self, on: bool) -> None:
        self.switches.set_screen_first(on)
        self._apply(changed=True)

    # --- what the station reports -------------------------------------------------

    def set_fact(self, name: str, value) -> None:
        if getattr(self.facts, name) == value:
            return
        setattr(self.facts, name, value)
        self.on_changed()

    def arm_reported(self, state) -> None:
        self.facts.arm = state
        action = self.follower.arm_reported(state)
        if action is not None:
            self.on_arm(action)
        self.on_changed()

    # --- out ------------------------------------------------------------------------

    @property
    def panel_on(self) -> bool:
        """The panel connected and counted: the screen not put in charge."""
        return self.switches.panel_in_charge

    @property
    def screen_mode(self) -> bool:
        """SCREEN MODE: the panel counted, with its switch_6 on (D-079).

        On as the message says it: the switch itself off since 2026-12-02
        (panel.yaml's wiring.flipped).
        """
        return self.panel_on and self.switches.physical[SCREEN_MODE] is True

    def lights(self) -> dict:
        """Every light the station drives: A-J, help, and the controls' own."""
        self.facts.screen_mode = self.screen_mode
        out = lights(self.facts)
        out.update(control_lights(self._held, self._lit_buttons, self._knobs,
                                  self.panel_on, self._always,
                                  screen_mode=self.screen_mode,
                                  screen_buttons=self._screen_buttons,
                                  helping=help_on(self.facts)))
        return out

    def _settled(self, effective: dict) -> dict:
        """The positions to act on: switch 3, 4 or 5 moved counts once it
        has stayed put SWITCH_SETTLE_S. The first positions count at once."""
        acted = dict(effective)
        for number in (CAMERA_FEED, LIGHTS, REAL_ARM):
            applied = self._applied.get(number)
            if applied is None or effective[number] == applied:
                self._moving.pop(number, None)
                continue
            moving = self._moving.get(number)
            if moving is None or moving[0] != effective[number]:
                self._moving[number] = (effective[number], self._now)
                acted[number] = applied
            elif self._now - moving[1] < self._settle:
                acted[number] = applied
            else:
                del self._moving[number]
        return acted

    def _apply(self, changed: bool) -> None:
        effective = self.switches.effective()
        self.facts.switches = effective
        acted = self._settled(effective)
        for number, call in ((CAMERA_FEED, self.on_feed), (LIGHTS, self.on_lights)):
            if acted[number] != self._applied.get(number):
                call(bool(acted[number]))
        # Switch 5 is acted on only when it moves, and its first position
        # only if it asks for the real arm: the station opens on the arm on
        # the screen (D-039), and a switch found on asks for the real one
        # (the user, 2026-10-15).
        arm_was = self._applied.get(REAL_ARM)
        if acted[REAL_ARM] != arm_was and (arm_was is not None or acted[REAL_ARM]):
            action = self.follower.switch_moved(bool(acted[REAL_ARM]))
            if action is not None:
                self.on_arm(action)
        if acted != self._applied or effective != self._shown or changed:
            self._applied = dict(acted)
            self._shown = dict(effective)
            self.on_changed()


# --- the screen in charge, kept across restarts ------------------------------------

# A stuck switch is still stuck after a restart (control-panel.md s4), so the
# choice is kept in ~/.config/arm_station/screen_in_charge, `on` or `off`, as
# contact_stop.py keeps its own. No file, or anything but `on`: the panel is
# in charge when it can be.
SCREEN_FIRST_FILE = 'screen_in_charge'


def screen_first_file(config_home=None) -> Path:
    base = config_home or os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / SCREEN_FIRST_FILE


def read_screen_first(config_home=None) -> bool:
    try:
        return screen_first_file(config_home).read_text(encoding='utf-8').split()[:1] == ['on']
    except OSError:
        return False


def save_screen_first(on: bool, config_home=None) -> Path:
    """Keep the choice, written by rename so a reader never sees it half written."""
    path = screen_first_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(('on' if on else 'off') + '\n', encoding='utf-8')
    os.replace(temp, path)
    return path
