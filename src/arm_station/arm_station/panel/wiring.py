"""The physical control panel's raw readings, turned into a gamepad message (D-047).

No rclpy and no sockets, like `control/gamepad.py`: this is the half worth
testing exhaustively. `panel/link.py` fetches the readings and `panel/node.py`
publishes what this makes of them.

**The panel's Pi sends raw readings and knows nothing else** (D-040's dumb
panel, taken one step further): which input each control is on lives here,
in `resources/gamepads/panel.yaml`'s `wiring:`, because the panel gets
rewired and inputs move when it does (docs/control-panel.md s9). The line
`scripts/panel_sender.py` sends, 50 times a second:

    RAW seq=1234 bits=1111111101110000101011111001111100000000 adc=1956,1558,1620

`bits` is every input in the order the chips shift them out; `adc` is the
three sliders in millivolts, `-` where a read failed. Once told where the
knob is (`hello()`, sent on connecting), the line ends
`enc=<count> encmiss=<n>`: the knob's running count of steps, counted on
the Pi at its scan rate, and how many steps went by unseen. Run with its
wake pin read (`--wake-pin 3`, D-072), it also says `wake=0` or `wake=1`
after `adc`: switch 1, wired to the Pi's GPIO 3 rather than to the chips.
A sender from 2026-12-01 on adds `asked=0` or `asked=1` after it: 1 while
switch 1 has been on with no station computer connected, and no computer
has seen it on since (`panel_sender.py`'s `Asked`, control-panel.md s15).

**The lights go the other way**, from the station to the Pi (D-072): the
map of which 74HC595 output drives which light is `wiring:`'s `outputs:`,
here for the same reason the inputs' is, and `lights_line()` makes the line
the Pi's sender reads, one character per output, OR1's QA first:

    LIGHTS out=1s000110f0100000000000000

`0` off, `1` on, `s` slow blink, `b` blink, `f` fast blink. The Pi does the
blinking, so a busy station does not make a light stutter.

**So do the three 7-segment displays** (2026-12-04): which MAX7219 in the
chain shows which is `outputs:`'s `display_chain:` and `displays:`, and
`panel/displays.py` draws them into a DISPLAYS line.

**Out comes what a gamepad reader would publish**: axes and buttons at the
indices `panel.yaml` names, so the GUI reads the panel with the same engine
and the same kind of layout as the F310. A 3-way knob becomes three buttons,
one held at a time, and a slider's band one held button per band, so that
moving one is a press the layout can map: the engine acts on presses, and a
knob's position held for an hour is not one. The turning knob becomes two
buttons, `_cw` and `_ccw`, each held for KNOB_HOLD_S after a click that way
(the plan's "each detent holds the spin for a short time", control-panel.md
s3), so the layout can hold an axis with it like any button.
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import time

import yaml

from arm_station.control.gamepad import GAMEPAD_DIR
from arm_station.panel import displays as panel_displays
from arm_station.panel import startup

PANEL_LAYOUT = 'panel'

# A 74HC165 shifts its H out first and its A last.
CHIP_PINS = 'HGFEDCBA'
PIN_RE = re.compile(r'^(IR\d+)\.([A-H])$')
LINE_RE = re.compile(r'^RAW seq=(\d+) bits=([01]+) adc=(\S+)'
                     r'(?: wake=([01]))?'
                     r'(?: asked=([01]))?'
                     r'(?: enc=(-?\d+) encmiss=(\d+))?$')

# Switch 1, on the Pi's own wake pin rather than a chip (D-072). Its place
# in `wiring.buttons`, and the position that stands for it.
WAKE_PIN = 'WAKE'
WAKE = -1

# A 74HC595's outputs, QA to QH. QA is the one the last bit shifted in
# lands on, so QA is first in a chip's eight on the LIGHTS line.
OUT_PIN_RE = re.compile(r'^(OR\d+)\.Q([A-H])$')
OUT_LETTERS = 'ABCDEFGH'
PATTERN_CHARS = {startup.OFF: '0', startup.ON: '1', startup.SLOW: 's',
                 startup.BLINK: 'b', startup.FAST: 'f'}
# Lights that are not a control's own: A-J and the help light.
STATION_LIGHTS = startup.LIGHT_NAMES + (startup.HELP_LIGHT,)

STICK_PINS = ('up', 'down', 'left', 'right')
KNOB_PINS = ('left', 'right')
KNOB_POSITIONS = ('left', 'middle', 'right')

# The sliders are fed from the panel's 3.3 V bus. Measured 2026-10-23, the
# bottom reads 0.38-0.46 V and the top 3.27-3.30 V (control-panel.md s9).
# A slider read otherwise gives its own ends in `wiring.pots`: on 2026-12-01
# every one read about 2.75 V at the bottom and -0.28 V at the top (s14).
FULL_SCALE_MV = 3300.0
# A slider's axis before its first read (PanelReader.joy).
NOT_READ = float('nan')

# A slider's two ends must be at least this far apart: closer, and a
# reading's noise would be a large part of its travel.
MIN_POT_SPAN_MV = 1000.0

# How far past a band's edge a slider must go to change band, as a fraction
# of its travel, so one resting on an edge does not flick between two.
BAND_HYSTERESIS = 0.04

# How long one click of the knob holds its button. ESTIMATED, a first try
# (2026-10-23): long enough that slow clicks each turn the gripper a little,
# short enough that it stops soon after the knob does.
KNOB_HOLD_S = 0.15

# A knob count that jumps this far in one line is a restarted count, not a
# turn: nobody turns a knob 200 steps in 20 ms.
KNOB_JUMP = 200


class WiringError(ValueError):
    """A wiring map that cannot be used. Carries every problem, not the first."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class Reading:
    """One line from the panel."""

    seq: int
    bits: tuple          # 0 or 1, in the order the chips send them
    adc_mv: tuple        # A0, A1, ...; None where the read failed
    enc: int | None = None         # the knob's running count of steps
    enc_missed: int | None = None  # steps that went by between two scans
    wake: int | None = None        # the wake pin's level, where it is read
    asked: int | None = None       # switch 1 on unseen by any computer (s15)


@dataclass(frozen=True)
class Knob:
    """A turning knob (encoder) on two bits."""

    a: int
    b: int
    steps_per_click: int
    sign: int            # +1 if the count rises when it turns clockwise


@dataclass(frozen=True)
class Wiring:
    """Where each control is: bit positions and ADC channels."""

    inputs: int                       # how many bits a line carries
    pressed: int                      # the level a pressed input reads
    buttons: dict = field(default_factory=dict)    # name -> bit
    knobs: dict = field(default_factory=dict)      # name -> (left bit, right bit)
    sticks: dict = field(default_factory=dict)     # name -> {up/down/left/right: bit}
    pots: dict = field(default_factory=dict)       # name -> ADC channel
    pot_ends: dict = field(default_factory=dict)   # name -> (bottom, top) mV, if not 0-3.3 V
    bands: dict = field(default_factory=dict)      # name -> (pot name, count)
    encoders: dict = field(default_factory=dict)   # name -> Knob
    outputs: int = 0                               # how many light outputs
    lights: dict = field(default_factory=dict)     # light name -> output
    display_chips: int = 0                         # MAX7219s in the displays' chain
    displays: dict = field(default_factory=dict)   # display name -> chip, 0 = MAX 1
    flipped: frozenset = frozenset()               # buttons on while released

    def axis_names(self) -> set:
        return ({f'{s}_{xy}' for s in self.sticks for xy in 'xy'}
                | set(self.pots))

    def button_names(self) -> set:
        return (set(self.buttons)
                | {f'{k}_{p}' for k in self.knobs for p in KNOB_POSITIONS}
                | {f'{b}_{i}' for b, (_, n) in self.bands.items()
                   for i in range(1, n + 1)}
                | {f'{e}_{way}' for e in self.encoders for way in ('cw', 'ccw')})


def hello(wiring: Wiring) -> str:
    """What the driver tells the Pi on connecting: where the knob is."""
    return ''.join(f'ENCODER a={k.a} b={k.b}\n' for k in wiring.encoders.values())


def parse_line(line: str):
    """A Reading, or None for anything that is not a well-formed RAW line."""
    match = LINE_RE.match(line.strip())
    if match is None:
        return None
    adc = []
    for field_ in match.group(3).split(','):
        if field_ == '-':
            adc.append(None)
        elif field_.lstrip('-').isdigit():
            adc.append(int(field_))
        else:
            return None
    wake, asked = match.group(4), match.group(5)
    enc, missed = match.group(6), match.group(7)
    return Reading(seq=int(match.group(1)),
                   bits=tuple(int(b) for b in match.group(2)),
                   adc_mv=tuple(adc),
                   enc=int(enc) if enc is not None else None,
                   enc_missed=int(missed) if missed is not None else None,
                   wake=int(wake) if wake is not None else None,
                   asked=int(asked) if asked is not None else None)


def impossible(wiring: Wiring, reading: Reading):
    """Why no hand on the panel could have made this reading, or None.

    Every input pressed, a stick pushed two opposite ways, or a 3-way knob
    at both ends: a fault in the reading, not the controls, and nothing in
    the line can be trusted (control-panel.md s19). On 2026-12-01 the panel
    turned over read all 40 inputs pressed for between 40 ms and 0.9 s, and
    with the board flexed every input after IR5's own eight (s14), which
    the sticks on IR2-IR4 give away here. A line of the wrong length is
    `PanelReader.joy`'s to refuse, so it is None here.
    """
    if len(reading.bits) != wiring.inputs:
        return None
    if all(b == wiring.pressed for b in reading.bits):
        return 'every input pressed'

    def down(position):
        return reading.bits[position] == wiring.pressed

    found = []
    for name, pins in wiring.sticks.items():
        ways = [f'{one} and {other}' for one, other in (('up', 'down'), ('left', 'right'))
                if down(pins[one]) and down(pins[other])]
        if ways:
            found.append(f'stick {name} {", ".join(ways)} at once')
    for name, (left, right) in wiring.knobs.items():
        if down(left) and down(right):
            found.append(f'the {name} knob at both ends')
    return '; '.join(found) or None


def lights_line(wiring, patterns: dict) -> str:
    """The LIGHTS line for the Pi: each output's pattern, OR1's QA first.

    A light the map does not place is left out; an output no light is on
    is off. An unknown pattern is off.
    """
    chars = ['0'] * wiring.outputs
    for name, pattern in patterns.items():
        position = wiring.lights.get(name)
        if position is not None:
            chars[position] = PATTERN_CHARS.get(pattern, '0')
    return f'LIGHTS out={"".join(chars)}\n'


# --- reading the map -----------------------------------------------------------

def _displays(raw_out, problems) -> tuple:
    """(chips, name -> chip) from `outputs:`'s `display_chain:` and
    `displays:`, or (0, {}) where it has neither."""
    if not isinstance(raw_out, dict) or ('display_chain' not in raw_out
                                         and 'displays' not in raw_out):
        return 0, {}
    chain = raw_out.get('display_chain')
    if not isinstance(chain, list) or not chain:
        problems.append('wiring.outputs.display_chain: list the MAX7219s, the one '
                        "on the Pi's GPIO 10 first")
        chain = []
    chain = [str(c) for c in chain]
    if len(set(chain)) != len(chain):
        problems.append('wiring.outputs.display_chain: a chip is listed twice')
    raw = raw_out.get('displays')
    if raw is not None and not isinstance(raw, dict):
        problems.append('wiring.outputs.displays: each display by name, and its chip')
        raw = {}
    displays, taken = {}, {}
    for name, chip in (raw or {}).items():
        where = f'wiring.outputs.displays.{name}'
        if str(name) not in panel_displays.NAMES:
            problems.append(f'{where}: not a display: one of '
                            f'{", ".join(panel_displays.NAMES)}')
            continue
        if str(chip) not in chain:
            problems.append(f'{where}: {chip!r} is not a chip in display_chain')
            continue
        spot = chain.index(str(chip))
        if spot in taken:
            problems.append(f"{where}: {chip} is also {taken[spot]}'s")
        taken[spot] = str(name)
        displays[str(name)] = spot
    return len(chain), displays


def from_dict(data) -> tuple:
    """(Wiring, axes index, buttons index) from a whole panel layout.

    Raises WiringError listing every problem, including any name the
    layout's `axes` / `buttons` and the wiring do not share: a control the
    layout maps but nothing reads would look bound and do nothing.
    """
    problems = []
    if not isinstance(data, dict):
        raise WiringError(['the panel layout must be a mapping'])
    raw = data.get('wiring')
    if not isinstance(raw, dict):
        raise WiringError(['the panel layout has no wiring: section'])

    chain = raw.get('chain')
    if not isinstance(chain, list) or not chain:
        problems.append('wiring.chain: list the chips, the first one read first')
        chain = []
    chain = [str(c) for c in chain]
    if len(set(chain)) != len(chain):
        problems.append('wiring.chain: a chip is listed twice')

    pressed = {'low': 0, 'high': 1}.get(raw.get('pressed'))
    if pressed is None:
        problems.append("wiring.pressed: 'low' or 'high'")
        pressed = 0

    used = {}

    def bit(pin, where):
        match = PIN_RE.match(str(pin))
        if match is None or match.group(1) not in chain:
            problems.append(f'{where}: {pin!r} is not a pin of a chip in the chain')
            return None
        position = chain.index(match.group(1)) * 8 + CHIP_PINS.index(match.group(2))
        if position in used:
            problems.append(f'{where}: {pin} is also {used[position]}')
        used[position] = where
        return position

    buttons = {}
    for name, pin in (raw.get('buttons') or {}).items():
        if str(pin) == WAKE_PIN:
            # The Pi's wake pin (D-072), not a chip's: one switch at most.
            if WAKE in used:
                problems.append(f'wiring.buttons.{name}: {WAKE_PIN} is also {used[WAKE]}')
            used[WAKE] = f'wiring.buttons.{name}'
            buttons[str(name)] = WAKE
        else:
            buttons[str(name)] = bit(pin, f'wiring.buttons.{name}')

    # A switch whose on is the position that does not close it (switch 6,
    # the user 2026-12-02): the message says it on while its input is
    # released. A wiring fact for the station, not for the Pi.
    raw_flipped = raw.get('flipped') or []
    if not isinstance(raw_flipped, list):
        problems.append('wiring.flipped: a list of buttons')
        raw_flipped = []
    flipped = frozenset(str(n) for n in raw_flipped)
    for name in sorted(flipped):
        if name not in buttons:
            problems.append(f'wiring.flipped: no button called {name!r} in wiring.buttons')
        elif buttons[name] == WAKE:
            problems.append(f'wiring.flipped: {name} is on {WAKE_PIN}, which the Pi '
                            'reads for itself')

    knobs = {}
    for name, pins in (raw.get('three_way') or {}).items():
        if not isinstance(pins, dict) or set(pins) != set(KNOB_PINS):
            problems.append(f'wiring.three_way.{name}: give its left and right pins')
            continue
        knobs[str(name)] = tuple(bit(pins[p], f'wiring.three_way.{name}.{p}')
                                 for p in KNOB_PINS)

    sticks = {}
    for name, pins in (raw.get('sticks') or {}).items():
        if not isinstance(pins, dict) or set(pins) != set(STICK_PINS):
            problems.append(f'wiring.sticks.{name}: give its up, down, left and right pins')
            continue
        sticks[str(name)] = {p: bit(pins[p], f'wiring.sticks.{name}.{p}')
                             for p in STICK_PINS}

    pots, pot_ends = {}, {}
    for name, spec in (raw.get('pots') or {}).items():
        # A channel alone, its ends 0 and 3.3 V; or the channel and the
        # millivolts read at each end, whichever way round they are.
        channel, ends = spec, None
        if isinstance(spec, dict):
            channel = spec.get('channel')
            bottom, top = spec.get('bottom_mv'), spec.get('top_mv')
            if (not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        for v in (bottom, top))
                    or abs(top - bottom) < MIN_POT_SPAN_MV):
                problems.append(f'wiring.pots.{name}: bottom_mv and top_mv, what its ends '
                                f'read in millivolts, at least {MIN_POT_SPAN_MV:.0f} apart')
                continue
            ends = (float(bottom), float(top))
        if not isinstance(channel, int) or isinstance(channel, bool) or not 0 <= channel <= 3:
            problems.append(f'wiring.pots.{name}: an ADC channel, 0-3')
            continue
        pots[str(name)] = channel
        if ends is not None:
            pot_ends[str(name)] = ends

    bands = {}
    for name, spec in (raw.get('bands') or {}).items():
        pot = spec.get('pot') if isinstance(spec, dict) else None
        count = spec.get('count') if isinstance(spec, dict) else None
        if pot not in pots:
            problems.append(f'wiring.bands.{name}: pot must be one of wiring.pots')
        elif not isinstance(count, int) or isinstance(count, bool) or count < 2:
            problems.append(f'wiring.bands.{name}: count must be 2 or more')
        else:
            bands[str(name)] = (str(pot), count)

    encoders = {}
    raw_encoders = raw.get('encoders') or {}
    if len(raw_encoders) > 1:
        problems.append('wiring.encoders: panel_sender.py counts one knob')
    for name, spec in raw_encoders.items():
        where = f'wiring.encoders.{name}'
        if not isinstance(spec, dict) or not {'a', 'b'} <= set(spec):
            problems.append(f'{where}: give its a and b pins')
            continue
        steps = spec.get('steps_per_click', 1)
        if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
            problems.append(f'{where}.steps_per_click: 1 or more')
            steps = 1
        sign = {'up': 1, 'down': -1}.get(spec.get('clockwise', 'up'))
        if sign is None:
            problems.append(f"{where}.clockwise: 'up' or 'down', the way the count goes")
            sign = 1
        encoders[str(name)] = Knob(a=bit(spec['a'], f'{where}.a'),
                                   b=bit(spec['b'], f'{where}.b'),
                                   steps_per_click=steps, sign=sign)

    outputs, lights = 0, {}
    display_chips, displays = 0, {}
    raw_out = raw.get('outputs')
    if raw_out is not None:
        out_chain = raw_out.get('chain') if isinstance(raw_out, dict) else None
        if not isinstance(out_chain, list) or not out_chain:
            problems.append('wiring.outputs.chain: list the 74HC595s, the one on '
                            'the Pi\'s data pin first')
            out_chain = []
        out_chain = [str(c) for c in out_chain]
        if len(set(out_chain)) != len(out_chain):
            problems.append('wiring.outputs.chain: a chip is listed twice')
        outputs = 8 * len(out_chain)
        known = set(STATION_LIGHTS) | set(buttons) | set(knobs)
        taken = {}
        raw_lights = raw_out.get('lights') if isinstance(raw_out, dict) else None
        for name, pin in (raw_lights or {}).items():
            where = f'wiring.outputs.lights.{name}'
            match = OUT_PIN_RE.match(str(pin))
            if match is None or match.group(1) not in out_chain:
                problems.append(f'{where}: {pin!r} is not an output of a chip in the chain')
                continue
            if str(name) not in known:
                problems.append(f'{where}: not a status light, a button or a knob')
                continue
            spot = out_chain.index(match.group(1)) * 8 + OUT_LETTERS.index(match.group(2))
            if spot in taken:
                problems.append(f'{where}: {pin} is also {taken[spot]}\'s')
            taken[spot] = str(name)
            lights[str(name)] = spot
        display_chips, displays = _displays(raw_out, problems)

    wiring = Wiring(inputs=8 * len(chain), pressed=pressed, buttons=buttons,
                    knobs=knobs, sticks=sticks, pots=pots, pot_ends=pot_ends,
                    bands=bands, encoders=encoders, outputs=outputs, lights=lights,
                    display_chips=display_chips, displays=displays, flipped=flipped)

    axes_index = data.get('axes') if isinstance(data.get('axes'), dict) else {}
    buttons_index = data.get('buttons') if isinstance(data.get('buttons'), dict) else {}
    for what, index, made in (('axes', axes_index, wiring.axis_names()),
                              ('buttons', buttons_index, wiring.button_names())):
        for name in sorted(set(index) - made):
            problems.append(f'{what}: {name} comes out of nothing in wiring:')
        for name in sorted(made - set(index)):
            problems.append(f'{what}: wiring: makes {name}, which has no index')
        if len(set(index.values())) != len(index):
            problems.append(f'{what}: two names share an index')

    if problems:
        raise WiringError(problems)
    return wiring, dict(axes_index), dict(buttons_index)


def load(folder=None) -> tuple:
    """The panel's (Wiring, axes index, buttons index), from its layout file."""
    path = (Path(folder) if folder is not None else GAMEPAD_DIR) / f'{PANEL_LAYOUT}.yaml'
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError) as error:
        raise WiringError([f'{path} cannot be read: {error}']) from error
    return from_dict(data)


# --- turning readings into messages --------------------------------------------

class PanelReader:
    """Readings in, (axes, buttons) out, as a gamepad's reader would publish.

    Keeps what a single line cannot carry: each slider's last good value, for
    a line whose ADC read failed, each band's position, for hysteresis, and
    the knob's last count and how long each of its buttons is still held.
    """

    def __init__(self, wiring: Wiring, axes_index: dict, buttons_index: dict):
        self.wiring = wiring
        self._axes = axes_index
        self._buttons = buttons_index
        self._pot_values = {}
        self._band_at = {}
        self._knobs = {}

    def restart(self) -> None:
        """A new connection: the Pi's knob count starts again from 0."""
        self._knobs = {}

    def skip(self) -> None:
        """A line not used, a read `impossible()` refused: the knob counts
        again from the next good line, so what the Pi counted through the
        bad read is not taken as a turn."""
        for state in self._knobs.values():
            state['count'] = None

    def joy(self, reading: Reading, now: float | None = None):
        """(axes, buttons) lists, or None for a line of the wrong length."""
        w = self.wiring
        if len(reading.bits) != w.inputs:
            return None
        if now is None:
            now = time.monotonic()
        axes = [0.0] * (max(self._axes.values(), default=-1) + 1)
        buttons = [0] * (max(self._buttons.values(), default=-1) + 1)

        def down(position):
            return reading.bits[position] == w.pressed

        for name, position in w.buttons.items():
            if position == WAKE:
                # A Pi not reading its wake pin is running, and a Pi runs
                # only with switch 1 on (D-072): it halts when it goes off.
                buttons[self._buttons[name]] = (
                    1 if reading.wake is None else int(reading.wake == w.pressed))
            else:
                buttons[self._buttons[name]] = int(down(position) != (name in w.flipped))

        for name, (left, right) in w.knobs.items():
            at_left, at_right = down(left), down(right)
            # Both ends at once is a fault: no position, so nothing is pressed.
            position = {(True, False): 'left', (False, True): 'right',
                        (False, False): 'middle'}.get((at_left, at_right))
            for p in KNOB_POSITIONS:
                buttons[self._buttons[f'{name}_{p}']] = int(p == position)

        for name, pins in w.sticks.items():
            # Left and up read positive: the /joy contract's way round.
            axes[self._axes[f'{name}_x']] = float(down(pins['left'])) - float(down(pins['right']))
            axes[self._axes[f'{name}_y']] = float(down(pins['up'])) - float(down(pins['down']))

        for name, channel in w.pots.items():
            mv = reading.adc_mv[channel] if channel < len(reading.adc_mv) else None
            if mv is not None:
                bottom, top = w.pot_ends.get(name, (0.0, FULL_SCALE_MV))
                self._pot_values[name] = min(1.0, max(0.0, (mv - bottom) / (top - bottom)))
            # Not yet read is NaN, not 0: a slider at 0 turns the volume or
            # the flashlight down (`levels`, control/gamepad.py), and the
            # first read failed in 4 of 2026-12-01's 6 recordings (s14).
            axes[self._axes[name]] = self._pot_values.get(name, NOT_READ)

        for name, (pot, count) in w.bands.items():
            at = self._band(name, pot, count)
            for i in range(1, count + 1):
                buttons[self._buttons[f'{name}_{i}']] = int(i == at)

        for name, knob in w.encoders.items():
            cw_until, ccw_until = self._turn(name, knob, reading.enc, now)
            buttons[self._buttons[f'{name}_cw']] = int(now < cw_until)
            buttons[self._buttons[f'{name}_ccw']] = int(now < ccw_until)
        return axes, buttons

    def _turn(self, name, knob, count, now):
        """(held clockwise until, held counter-clockwise until) for a knob."""
        state = self._knobs.setdefault(
            name, {'count': None, 'steps': 0, 'cw': float('-inf'), 'ccw': float('-inf')})
        if count is None:
            state['count'] = None
            return state['cw'], state['ccw']
        last, state['count'] = state['count'], count
        if last is None or abs(count - last) > KNOB_JUMP:
            state['steps'] = 0
            return state['cw'], state['ccw']
        state['steps'] += (count - last) * knob.sign
        while state['steps'] >= knob.steps_per_click:
            state['steps'] -= knob.steps_per_click
            state['cw'], state['ccw'] = now + KNOB_HOLD_S, float('-inf')
        while state['steps'] <= -knob.steps_per_click:
            state['steps'] += knob.steps_per_click
            state['ccw'], state['cw'] = now + KNOB_HOLD_S, float('-inf')
        return state['cw'], state['ccw']

    def _band(self, name, pot, count):
        """1..count, or None before the slider has been read at all."""
        value = self._pot_values.get(pot)
        if value is None:
            return None
        at = self._band_at.get(name)
        if at is None:
            at = min(count, int(value * count) + 1)
        else:
            while at < count and value >= at / count + BAND_HYSTERESIS:
                at += 1
            while at > 1 and value <= (at - 1) / count - BAND_HYSTERESIS:
                at -= 1
        self._band_at[name] = at
        return at
