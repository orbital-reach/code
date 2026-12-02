"""Turning a gamepad into the on-screen control panel's own moves (D-027).

No Qt and no rclpy, like `contract.py`: this is the half that decides what a
stick or a button should DO, which is the half worth testing exhaustively.
`ui/gamepad_input.py` only hands the answer to the panel.

**The gamepad drives the panel, not the arm.** The panel is the station's one
`/joy` publisher, and a second one would fight it - the reason `arm_stack.sh`
already turns the keyboard off. Two publishers interleave: the arm sees the
stick flick between the gamepad's value and the panel's centred zero on every
message. So the gamepad's reader publishes on `/station/gamepad/joy`, and this
module turns what it reads into the same calls a finger makes - a stick moved,
a button pressed, a mode or a joint asked for. The on-screen controls move
with the real ones, and the on-screen STOP keeps working.

**What each control does is a file, per mode** - `resources/gamepads/`, one
layout per gamepad - for the reason the on-screen scheme is a file: the
sticks mean different things per mode, and a layer held by a trigger is a
third dimension nobody can see the shape of in `if` branches. Like a scheme,
a layout names `/joy` semantics, never indices, and `check_against` holds every
name it uses against the contract.

**Relative steps live here, not in the contract.** "One speed faster" and
"next joint" are relative, and the contract deliberately has only absolute
buttons: a relative press is wrong the moment either end misses an edge, and
`/joy` is best-effort (D-0 speed decision, station-decisions.md). So this
module reads the speed and joint the ARM reports and asks for the absolute
one next to it - `speed_fast`, or a joint by name - exactly as the panel's
own buttons would.

**It is off until someone switches it on.** One button, the layout's
`on_off` (the F310's Logitech button), switches the gamepad on and off, in
every mode. Off, it does nothing at all and lets go of everything it held.
It starts off, and goes off by itself when its reader goes quiet - unplugged,
usually - so a gamepad plugged back in, perhaps with a stick knocked over,
does nothing until a person presses the button again. Each change is an
`Output.event`, which the station writes into the MISSION LOG.

**A layout can name a switch instead, `on_while`:** the physical control
panel's T5 (D-047). It is on exactly while that switch is on, so a panel
heard again after going quiet comes back on by itself if T5 still says so;
anything held then still waits to be let go first, as below. **Or
`on_while: heard`**: on whenever its reader is heard, the control panel's
since D-079 made its switch 6 SCREEN MODE. The station can still switch
any layout off, `set_ignored`: THE SCREEN IS IN CHARGE, behind the PIN.

**A layout can name a SCREEN MODE switch, `screen_while` (D-079).** While
it is on, nothing in the layout drives the arm: every axis goes to zero,
and its `screen:` section says which stick moves the pointer, which jumps
between boxes, which scrolls, and which buttons click and go back.
`Output.screen` carries their positions; `ui/screen_pointer.py` moves
things on the screen with them, and the arm's freeze is the station's
(`control/screen_nav.py`). An `always` press in SCREEN MODE comes in
`Output.screen_always`, not `presses`: the freeze button toggles, and
would otherwise undo the freeze SCREEN MODE holds.

**A layout can name sliders that move the station's own, `levels`:** the
panel's Volume and Flashlight (control-panel.md s14, 2026-12-01), each to
its on-screen slider in CONTROLS by that slider's own `set_level`, as a
finger on it does. `Output.station_levels` carries a level only when the
slider has moved LEVEL_STEP since it was last sent, or reached an end, so a
slider left alone leaves the on-screen one to whoever moves it; and all of
them once the layout switches on, where its sliders are. Never while
ignored, and never a slider its reader has not read yet (NaN on the topic,
`panel/wiring.py`). In SCREEN MODE only those `screen_levels` names: the
panel's Volume, which the user wanted to work "regardless" of switch 6
(2026-12-01); the Flashlight's slider waits, like the arm.

**A layout can name presses that work whether it is on or not, `always`:**
the panel's freeze button (D-072, the user 2026-11-18: "freezes arm if any
freeze button anywhere is pushed"), in every mode and with switch 6 off.
Such a button does nothing else in any mode, and is never held off: a
freeze waits for nobody.

**A held input waits to be let go after the arm changes under it.** When the
mode or the selected joint changes - asked for here or anywhere else - any
stick or button already held stops counting until it has been released. A
stick held through a joint change would otherwise carry straight on into the
NEW joint, which is the same thing `ControlPanel._on_joint_picked` releases
the on-screen sticks to prevent.
"""

from dataclasses import dataclass, field
import math
from pathlib import Path

import yaml

GAMEPAD_DIR = Path(__file__).resolve().parent.parent / 'resources' / 'gamepads'
DEFAULT_GAMEPAD = 'f310'

# Seconds without a message from the gamepad's reader before everything it
# holds is let go. The reader re-sends its state at 20 Hz while nothing
# changes (the joy package's autorepeat_rate), so silence means it, or the
# gamepad, has gone. Without this a stick held when the cable came out would
# stay held on screen, and the panel would send it to the arm forever.
STALE_AFTER_S = 0.5

# A trigger counts as held past this. Triggers choose a layer, so a light
# brush must not flip what the sticks mean.
TRIGGER_HELD = 0.5

# An input this close to rest counts as let go, for the hold-off above.
CENTRED = 0.1

# The arm's speed words (cartesian_teleop's SPEED_*), slowest first, against
# the contract button that asks for each. test_gamepad.py holds this against
# control_panel.SPEED_SEMANTICS.
SPEED_LEVELS = (('slow', 'speed_slow'),
                ('normal', 'speed_normal'),
                ('fast', 'speed_fast'),
                ('fastest', 'speed_fastest'))

# Presses that are not a contract button: steps the gamepad works out from
# what the arm reports, and the mode switch.
FASTER = 'faster'
SLOWER = 'slower'
NEXT_JOINT = 'next_joint'
PREVIOUS_JOINT = 'previous_joint'
STEPS = (FASTER, SLOWER, NEXT_JOINT, PREVIOUS_JOINT)
MODE_PREFIX = 'mode '

# Layers, chosen by the triggers. A mode that does not name the layer the
# triggers select falls back to NO_TRIGGER, so a mode with no use for the
# triggers ignores them. To make a combination do nothing, name it empty.
NO_TRIGGER = 'none'
LEFT_TRIGGER = 'lt'
RIGHT_TRIGGER = 'rt'
BOTH_TRIGGERS = 'both'
LAYERS = (NO_TRIGGER, LEFT_TRIGGER, RIGHT_TRIGGER, BOTH_TRIGGERS)
TRIGGER_INPUTS = (LEFT_TRIGGER, RIGHT_TRIGGER)

# What `Output.event` says happened to the gamepad's on/off state.
SWITCHED_ON = 'on'
SWITCHED_OFF = 'off'
LOST = 'lost'          # it was on, and its reader went quiet

# `on_while` this word, not a switch: on whenever the reader is heard.
HEARD = 'heard'

# What a layout's `screen:` section names (D-079).
SCREEN_STICKS = ('pointer', 'jump', 'scroll')
SCREEN_BUTTONS = ('click', 'back')

# What a layout's `levels:` can move (control-panel.md s14): the station's
# own on-screen sliders in CONTROLS.
LEVEL_TARGETS = ('volume', 'flashlight')
# A slider's level goes to the station again only once it has moved this
# far, or reached an end, so the ADC's noise never fights a finger on the
# on-screen slider. A choice, not a measurement: resting, each of the
# panel's sliders read within one 10 mV step of the checker's heartbeat
# over each 10 s on 2026-12-01 (it prints to the nearest 10 mV), and 2% of
# their 2.6 V between ends is about 52 mV.
LEVEL_STEP = 0.02

# Modes that are not in the contract's axis table, because nothing can be
# steered in them, but that the arm reports and a layout may give buttons.
BUTTON_ONLY_MODES = ('HOME', 'PARK', 'SCAN')


class GamepadError(ValueError):
    """A layout that cannot be used. Carries every problem, not the first."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class ModeLayout:
    """What the gamepad does in one arm mode."""

    # layer -> {stick axis name: axis semantic}
    sticks: dict = field(default_factory=dict)
    # button name -> (axis semantic, value held while the button is down)
    hold: dict = field(default_factory=dict)
    # button name -> a contract button semantic, a step, or 'mode X'
    press: dict = field(default_factory=dict)

    def axis_semantics(self) -> set:
        """Every axis this mode can drive, from any layer or held button."""
        found = {s for layer in self.sticks.values() for s in layer.values()}
        return found | {semantic for semantic, _ in self.hold.values()}


@dataclass(frozen=True)
class ScreenLayout:
    """What a layout does in SCREEN MODE (D-079). Sticks by name, each S
    the axes S_x and S_y; buttons by name."""

    pointer: str
    jump: str
    scroll: str
    click: str
    back: str


@dataclass(frozen=True)
class ScreenState:
    """A layout's SCREEN MODE controls after one message.

    Each stick is (x, y), +x to the RIGHT and +y UP: the screen's way, not
    the /joy contract's, whose +x is left. On the panel each is -1, 0 or
    +1. `click` is held; `back` was pressed in this message.
    """

    pointer: tuple = (0.0, 0.0)
    jump: tuple = (0.0, 0.0)
    scroll: tuple = (0.0, 0.0)
    click: bool = False
    back: bool = False


@dataclass(frozen=True)
class Layout:
    """A whole gamepad: where its controls are, and what they do per mode."""

    name: str
    axes: dict           # stick or trigger name -> index on the reader's topic
    buttons: dict        # button name -> index
    invert: frozenset    # axis names whose sign the reader has the wrong way
    modes: dict          # arm mode -> ModeLayout
    on_off: str | None = None   # the button that switches the gamepad on/off
    on_while: str | None = None  # or a switch it is on while on (D-047)
    # button name -> a contract button, pressed whether the gamepad is on or
    # not, in every mode (D-072)
    always: dict = field(default_factory=dict)
    # The SCREEN MODE switch, and what the layout does while it is on (D-079)
    screen_while: str | None = None
    screen: ScreenLayout | None = None
    # slider axis -> one of LEVEL_TARGETS (control-panel.md s14)
    levels: dict = field(default_factory=dict)
    # Which of those targets also move in SCREEN MODE (the panel's Volume)
    screen_levels: tuple = ()


@dataclass
class Output:
    """What the panel should do after one gamepad message.

    `levels` holds EVERY axis semantic the current mode's layout can drive,
    at zero when nothing drives it - so a trigger let go zeroes what its
    layer was holding instead of leaving it where it was.
    """

    levels: dict = field(default_factory=dict)
    presses: list = field(default_factory=list)
    mode: str | None = None
    joint: str | None = None
    # SWITCHED_ON, SWITCHED_OFF or LOST, when that just happened.
    event: str | None = None
    # While SCREEN MODE is on (D-079): its controls. None outside it.
    screen: ScreenState | None = None
    # SWITCHED_ON, SWITCHED_OFF or LOST, for SCREEN MODE.
    screen_event: str | None = None
    # `always` presses made in SCREEN MODE, kept out of `presses`.
    screen_always: list = field(default_factory=list)
    # LEVEL_TARGETS -> a level from 0 to 1, for each that should move now.
    station_levels: dict = field(default_factory=dict)


# --- reading a layout ------------------------------------------------------

def _names(raw, what, problems) -> dict:
    if not isinstance(raw, dict) or not raw:
        problems.append(f'{what} must be a mapping of names to indices')
        return {}
    out = {}
    for name, index in raw.items():
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            problems.append(f'{what}: {name} must be an index, got {index!r}')
            continue
        out[str(name)] = index
    return out


def _mode(mode, raw, axes, buttons, problems) -> ModeLayout:
    where = f'modes.{mode}'
    if raw is None:
        return ModeLayout()
    if not isinstance(raw, dict):
        problems.append(f'{where} must be a mapping')
        return ModeLayout()

    sticks = {}
    for layer, bindings in (raw.get('sticks') or {}).items():
        if layer not in LAYERS:
            problems.append(f'{where}.sticks: unknown layer {layer!r}, '
                            f'expected one of {", ".join(LAYERS)}')
            continue
        bindings = bindings or {}
        for stick in bindings:
            if stick not in axes:
                problems.append(f'{where}.sticks.{layer}: no axis called {stick!r}')
            elif stick in TRIGGER_INPUTS:
                problems.append(f'{where}.sticks.{layer}: {stick} chooses the '
                                'layer and cannot also drive an axis')
        sticks[layer] = {str(k): str(v) for k, v in bindings.items()}

    hold = {}
    for button, binding in (raw.get('hold') or {}).items():
        if button not in buttons:
            problems.append(f'{where}.hold: no button called {button!r}')
            continue
        if not isinstance(binding, dict) or len(binding) != 1:
            problems.append(f'{where}.hold.{button}: must be one '
                            '{semantic: value}')
            continue
        (semantic, value), = binding.items()
        if not isinstance(value, (int, float)) or not -1 <= value <= 1:
            problems.append(f'{where}.hold.{button}: value must be in -1..1')
            continue
        hold[str(button)] = (str(semantic), float(value))

    press = {}
    for button, action in (raw.get('press') or {}).items():
        if button not in buttons:
            problems.append(f'{where}.press: no button called {button!r}')
            continue
        press[str(button)] = str(action)

    used = [b for b in hold if b in press]
    if used:
        problems.append(f'{where}: {", ".join(used)} both held and pressed')
    return ModeLayout(sticks=sticks, hold=hold, press=press)


def _screen(raw, axes, buttons, taken, problems) -> ScreenLayout | None:
    if not isinstance(raw, dict):
        problems.append('screen must be a mapping')
        return None
    unknown = sorted(str(k) for k in set(raw) - set(SCREEN_STICKS) - set(SCREEN_BUTTONS))
    if unknown:
        problems.append(f'screen: unknown {", ".join(unknown)}')
    got = {}
    for role in SCREEN_STICKS:
        stick = raw.get(role)
        if stick is None:
            problems.append(f'screen.{role}: name a stick')
            continue
        stick = str(stick)
        if f'{stick}_x' not in axes or f'{stick}_y' not in axes:
            problems.append(f'screen.{role}: no stick called {stick!r} '
                            f'(axes {stick}_x and {stick}_y)')
        got[role] = stick
    for role in SCREEN_BUTTONS:
        button = raw.get(role)
        if button is None:
            problems.append(f'screen.{role}: name a button')
            continue
        button = str(button)
        if button not in buttons:
            problems.append(f'screen.{role}: no button called {button!r}')
        elif button in taken:
            problems.append(f'screen.{role}: {button} already does something else')
        got[role] = button
    for kind, roles in (('stick', SCREEN_STICKS), ('button', SCREEN_BUTTONS)):
        names = [got[role] for role in roles if role in got]
        if len(set(names)) != len(names):
            problems.append(f'screen: one {kind} has two jobs')
    if len(got) != len(SCREEN_STICKS) + len(SCREEN_BUTTONS):
        return None
    return ScreenLayout(**got)


def from_dict(data, contract=None) -> Layout:
    """Parse one layout. Raises GamepadError listing every problem.

    Pass `contract` to also check every semantic against it - the check worth
    having, because a typo'd semantic is a stick that moves nothing.
    """
    if not isinstance(data, dict):
        raise GamepadError(['a gamepad layout must be a mapping'])
    problems = []
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        problems.append('the layout has no name')
        name = ''
    axes = _names(data.get('axes'), 'axes', problems)
    buttons = _names(data.get('buttons'), 'buttons', problems)
    invert = frozenset(str(a) for a in (data.get('invert') or []))
    for axis in invert - set(axes):
        problems.append(f'invert: no axis called {axis!r}')

    raw_modes = data.get('modes') or {}
    if not isinstance(raw_modes, dict):
        problems.append('modes must be a mapping')
        raw_modes = {}
    modes = {str(mode): _mode(mode, raw, axes, buttons, problems)
             for mode, raw in raw_modes.items()}

    # Only a layout that names a trigger layer needs triggers: the control
    # panel has none, and everything it does is the NO_TRIGGER layer.
    if any(layer != NO_TRIGGER for ml in modes.values() for layer in ml.sticks):
        for trigger in TRIGGER_INPUTS:
            if axes and trigger not in axes:
                problems.append(f'axes: no {trigger} - the layers need both triggers')

    # Without one the gamepad could never be switched on, so one is required:
    # a button that toggles (on_off) or a switch it follows (on_while).
    on_off = data.get('on_off')
    on_while = data.get('on_while')
    if on_off is None and on_while is None:
        problems.append('on_off: name the button that switches the gamepad on '
                        '(or on_while, a switch it is on while on)')
    elif on_off is not None and on_while is not None:
        problems.append('on_off and on_while: name one, not both')
    else:
        key, switch = ('on_off', on_off) if on_off is not None else ('on_while', on_while)
        if key == 'on_while' and switch == HEARD:
            if HEARD in buttons:
                problems.append(f'on_while: {HEARD!r} means "while heard", and '
                                'a button has that name')
        elif switch not in buttons:
            problems.append(f'{key}: no button called {switch!r}')
        else:
            for mode, ml in modes.items():
                if switch in ml.press or switch in ml.hold:
                    problems.append(f'{mode}: {switch} is the on/off button and '
                                    'cannot do anything else')

    raw_always = data.get('always') or {}
    always = {}
    if not isinstance(raw_always, dict):
        problems.append('always must be a mapping of buttons to presses')
        raw_always = {}
    for button, action in raw_always.items():
        if button not in buttons:
            problems.append(f'always: no button called {button!r}')
            continue
        if button in (on_off, on_while):
            problems.append(f'always: {button} is the on/off button and '
                            'cannot do anything else')
            continue
        for mode, ml in modes.items():
            if button in ml.press or button in ml.hold:
                problems.append(f'{mode}: {button} is in always: and cannot '
                                'do anything else')
        always[str(button)] = str(action)

    screen_while = data.get('screen_while')
    raw_screen = data.get('screen')
    screen = None
    if (screen_while is None) != (raw_screen is None):
        problems.append('screen_while and screen: name both or neither')
    elif screen_while is not None:
        screen_while = str(screen_while)
        if screen_while not in buttons:
            problems.append(f'screen_while: no button called {screen_while!r}')
        elif screen_while in (on_off, on_while) or screen_while in always:
            problems.append(f'screen_while: {screen_while} already does something else')
        for mode, ml in modes.items():
            if screen_while in ml.press or screen_while in ml.hold:
                problems.append(f'{mode}: {screen_while} is the SCREEN MODE switch '
                                'and cannot do anything else')
        screen = _screen(raw_screen, axes, buttons,
                         {on_off, on_while, screen_while, *always}, problems)

    raw_levels = data.get('levels') or {}
    levels = {}
    if not isinstance(raw_levels, dict):
        problems.append('levels must be a mapping of sliders to station controls')
        raw_levels = {}
    for axis, target in raw_levels.items():
        if axis not in axes:
            problems.append(f'levels: no axis called {axis!r}')
        elif target not in LEVEL_TARGETS:
            problems.append(f'levels.{axis}: {target!r} is not one of '
                            f'{", ".join(LEVEL_TARGETS)}')
        elif target in levels.values():
            problems.append(f'levels: two sliders move {target}')
        else:
            levels[str(axis)] = str(target)

    raw_screen_levels = data.get('screen_levels') or []
    screen_levels = []
    if not isinstance(raw_screen_levels, list):
        problems.append('screen_levels must be a list of station controls')
        raw_screen_levels = []
    for target in raw_screen_levels:
        if target not in levels.values():
            problems.append(f'screen_levels: no slider in levels: moves {target!r}')
        else:
            screen_levels.append(str(target))

    layout = Layout(name=name.strip(), axes=axes, buttons=buttons,
                    invert=invert, modes=modes,
                    on_off=str(on_off) if on_off is not None else None,
                    on_while=str(on_while) if on_while is not None else None,
                    always=always, screen_while=screen_while, screen=screen,
                    levels=levels, screen_levels=tuple(screen_levels))
    if contract is not None:
        problems.extend(check_against(layout, contract))
    if problems:
        raise GamepadError(problems)
    return layout


def check_against(layout: Layout, contract) -> list:
    """Problems that would make the gamepad do nothing where it looks bound."""
    problems = []
    known = list(contract.modes()) + list(BUTTON_ONLY_MODES)
    for mode, ml in layout.modes.items():
        if mode not in known:
            problems.append(f'{mode} is not a mode the arm has')
            continue
        for semantic in sorted(ml.axis_semantics()):
            if contract.axis_index(semantic, mode) is None:
                problems.append(f'{mode}: {semantic!r} is not an axis in {mode}')
        for button, action in ml.press.items():
            if action in STEPS:
                continue
            if action.startswith(MODE_PREFIX):
                target = action[len(MODE_PREFIX):]
                if target not in layout.modes:
                    problems.append(f'{mode}.press.{button}: asks for {target}, '
                                    'which this layout does not map')
                continue
            if contract.button_index(action) is None:
                problems.append(f'{mode}.press.{button}: {action!r} is not a button')
            elif contract.is_reserved(action):
                problems.append(f'{mode}.press.{button}: {action!r} is reserved')
    for button, action in layout.always.items():
        if contract.button_index(action) is None:
            problems.append(f'always.{button}: {action!r} is not a button')
        elif contract.is_reserved(action):
            problems.append(f'always.{button}: {action!r} is reserved')
    return problems


def load(name: str = DEFAULT_GAMEPAD, folder=None, contract=None) -> Layout:
    """Read a named layout out of `resources/gamepads/`."""
    path = (Path(folder) if folder is not None else GAMEPAD_DIR) / f'{name}.yaml'
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except FileNotFoundError as error:
        raise GamepadError([f'no gamepad layout called {name!r}']) from error
    except (OSError, yaml.YAMLError) as error:
        raise GamepadError([f'{path} cannot be read: {error}']) from error
    return from_dict(data, contract)


# --- turning messages into moves -------------------------------------------

class GamepadMapper:
    """One gamepad's messages in, the panel's moves out.

    Told what the arm reports - mode, speed, joints, selection - through the
    same set_* calls the panel gets, and never assumes a request took effect.
    """

    def __init__(self, layout: Layout):
        self.layout = layout
        self._mode = None
        self._speed = None
        self._joints = []
        self._selected = None
        self._prev_buttons = set()
        self._held_off = set()
        self._last_seen = None
        self._stale = True
        self._axes = []
        self._buttons = []
        # What the layout's own on/off asks for, and whether it is on: the
        # same unless the station is ignoring it.
        self._wanted = False
        self._on = False
        self._ignored = False
        self._screen = False
        # LEVEL_TARGETS -> the level last sent for it.
        self._levels_sent = {}

    # --- what the arm reports ---------------------------------------------

    def set_mode(self, mode) -> None:
        if mode != self._mode:
            self._mode = mode
            self._hold_off()

    def set_speed(self, word) -> None:
        self._speed = word

    def set_joints(self, names) -> None:
        self._joints = list(names)

    def set_selected_joint(self, name) -> None:
        if name != self._selected:
            self._selected = name
            self._hold_off()

    @property
    def mode(self):
        """The mode the arm last reported."""
        return self._mode

    @property
    def on(self) -> bool:
        """Whether the gamepad is switched on. It starts off."""
        return self._on

    @property
    def screen_on(self) -> bool:
        """Whether SCREEN MODE is on (D-079): on, and its switch on."""
        return self._screen

    def set_ignored(self, ignored: bool) -> None:
        """Ignore the layout, except its `always` presses: THE SCREEN IS IN
        CHARGE (D-079). Acts on the next message; `refeed` for at once."""
        self._ignored = bool(ignored)

    def refeed(self):
        """The last message again, or None while the reader is quiet."""
        if self._stale or self._last_seen is None:
            return None
        return self.feed(self._axes, self._buttons, self._last_seen)

    @property
    def mode_layout(self) -> ModeLayout:
        """What the gamepad does in the arm's current mode. Empty if unmapped."""
        return self.layout.modes.get(self._mode) or ModeLayout()

    # --- the gamepad ------------------------------------------------------

    def feed(self, axes, buttons, now: float) -> Output:
        """One message from the gamepad's reader."""
        self._axes, self._buttons = list(axes), list(buttons)
        self._last_seen, self._stale = now, False
        for name in list(self._held_off):
            if self._at_rest(name):
                self._held_off.discard(name)

        down = {name for name in self.layout.buttons if self._button(name)}
        pressed = down - self._prev_buttons
        self._prev_buttons = down
        # On or off, switched this message or not (D-072).
        always = [self.layout.always[name] for name in sorted(pressed)
                  if name in self.layout.always]
        if self.layout.on_while is not None:
            self._wanted = (self.layout.on_while == HEARD
                            or self.layout.on_while in down)
        elif self.layout.on_off in pressed:
            self._wanted = not self._wanted
        on = self._wanted and not self._ignored
        screen = (on and self.layout.screen_while is not None
                  and self.layout.screen_while in down)
        if on != self._on or screen != self._screen:
            # The switch, and nothing else this message: whatever is held
            # waits to be let go, below, on the arm or on the screen.
            out = Output(levels=self._zeros())
            if on != self._on:
                out.event = SWITCHED_ON if on else SWITCHED_OFF
                # On again, its sliders say where they are.
                self._levels_sent = {}
            if screen != self._screen:
                out.screen_event = SWITCHED_ON if screen else SWITCHED_OFF
            self._on, self._screen = on, screen
            if on:
                self._hold_off()
            if screen:
                out.screen, out.screen_always = ScreenState(), always
            else:
                out.presses = always
            return out
        if not self._on:
            return Output(levels=self._zeros(), presses=always)
        if self._screen:
            # Nothing drives the arm: every axis at zero lets go of it.
            return Output(levels=self._zeros(), screen=self._screen_state(pressed),
                          screen_always=always,
                          station_levels=self._station_levels(self.layout.screen_levels))

        out = Output(levels=self._levels(), presses=list(always),
                     station_levels=self._station_levels())
        for name in sorted(pressed):
            self._press(name, out)
        return out

    def tick(self, now: float):
        """Let go of everything once the reader has gone quiet. Else None."""
        if self._stale or self._last_seen is None:
            return None
        if now - self._last_seen <= STALE_AFTER_S:
            return None
        self._stale = True
        self._axes, self._buttons = [], []
        self._prev_buttons = set()
        was_on, self._on = self._on, False
        was_screen, self._screen = self._screen, False
        # A toggled gamepad heard again stays off until it is switched on.
        self._wanted = False
        self._levels_sent = {}
        return Output(levels=self._zeros(), event=LOST if was_on else None,
                      screen_event=LOST if was_screen else None)

    # --- inside -----------------------------------------------------------

    def _axis(self, name) -> float:
        index = self.layout.axes.get(name)
        if index is None or index >= len(self._axes):
            return 0.0
        value = float(self._axes[index])
        return -value if name in self.layout.invert else value

    def _button(self, name) -> bool:
        index = self.layout.buttons.get(name)
        return index is not None and index < len(self._buttons) \
            and bool(self._buttons[index])

    def _at_rest(self, name) -> bool:
        if name in self.layout.axes:
            return abs(self._axis(name)) < CENTRED
        return not self._button(name)

    def _hold_off(self) -> None:
        """Ignore every input held right now until it has been let go."""
        self._held_off = {name for name in [*self.layout.axes, *self.layout.buttons]
                          if name not in TRIGGER_INPUTS and not self._at_rest(name)}

    def _screen_state(self, pressed) -> ScreenState:
        sl = self.layout.screen

        def axis(name, sign):
            return 0.0 if name in self._held_off else 0.0 + sign * self._axis(name)

        def stick(name):
            # The contract's +x is left; the screen's is right.
            return (axis(f'{name}_x', -1.0), axis(f'{name}_y', 1.0))

        return ScreenState(
            pointer=stick(sl.pointer), jump=stick(sl.jump), scroll=stick(sl.scroll),
            click=self._button(sl.click) and sl.click not in self._held_off,
            back=sl.back in pressed and sl.back not in self._held_off)

    def _layer(self, ml) -> dict:
        lt = abs(self._axis(LEFT_TRIGGER)) > TRIGGER_HELD
        rt = abs(self._axis(RIGHT_TRIGGER)) > TRIGGER_HELD
        layer = {(False, False): NO_TRIGGER, (True, False): LEFT_TRIGGER,
                 (False, True): RIGHT_TRIGGER, (True, True): BOTH_TRIGGERS}[lt, rt]
        if layer in ml.sticks:
            return ml.sticks[layer]
        return ml.sticks.get(NO_TRIGGER, {})

    def _zeros(self) -> dict:
        return {s: 0.0 for s in self.mode_layout.axis_semantics()}

    def _station_levels(self, only=None) -> dict:
        """Each of `levels` (of `only`, where given) that has moved LEVEL_STEP
        since it was last sent, or reached an end. Never one the reader has
        not read (NaN)."""
        out = {}
        for axis, target in self.layout.levels.items():
            if only is not None and target not in only:
                continue
            value = self._axis(axis)
            if math.isnan(value):
                continue
            value = max(0.0, min(1.0, value))
            sent = self._levels_sent.get(target)
            if (sent is None or abs(value - sent) >= LEVEL_STEP
                    or (value in (0.0, 1.0) and value != sent)):
                out[target] = value
                self._levels_sent[target] = value
        return out

    def _levels(self) -> dict:
        ml = self.mode_layout
        levels = self._zeros()
        for stick, semantic in self._layer(ml).items():
            if stick not in self._held_off:
                value = self._axis(stick)
                # Two sticks on one axis (the panel's three in One joint):
                # the one pushed furthest, whichever is read last.
                if abs(value) > abs(levels[semantic]):
                    levels[semantic] = value
        for button, (semantic, value) in ml.hold.items():
            if self._button(button) and button not in self._held_off:
                # Two held buttons on one axis (open and close) cancel.
                levels[semantic] = max(-1.0, min(1.0, levels[semantic] + value))
        return levels

    def _press(self, button, out: Output) -> None:
        action = self.mode_layout.press.get(button)
        if action is None:
            return
        if action.startswith(MODE_PREFIX):
            out.mode = action[len(MODE_PREFIX):]
            self._hold_off()
        elif action in (FASTER, SLOWER):
            step = self._speed_step(+1 if action == FASTER else -1)
            if step is not None:
                out.presses.append(step)
        elif action in (NEXT_JOINT, PREVIOUS_JOINT):
            joint = self._joint_step(+1 if action == NEXT_JOINT else -1)
            if joint is not None:
                out.joint = joint
                self._hold_off()
        else:
            out.presses.append(action)

    def _speed_step(self, direction):
        """The button for the next speed, or None at the end or when unknown."""
        words = [word for word, _ in SPEED_LEVELS]
        if self._speed not in words:
            return None
        wanted = words.index(self._speed) + direction
        if not 0 <= wanted < len(words):
            return None
        return SPEED_LEVELS[wanted][1]

    def _joint_step(self, direction):
        """The joint before or after the selected one, wrapping like [ and ]."""
        if self._selected not in self._joints:
            return None
        index = self._joints.index(self._selected) + direction
        return self._joints[index % len(self._joints)]
