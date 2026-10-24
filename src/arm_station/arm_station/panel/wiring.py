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
three sliders in millivolts, `-` where a read failed.

**Out comes what a gamepad reader would publish**: axes and buttons at the
indices `panel.yaml` names, so the GUI reads the panel with the same engine
and the same kind of layout as the F310. A 3-way knob becomes three buttons,
one held at a time, and a slider's band one held button per band, so that
moving one is a press the layout can map: the engine acts on presses, and a
knob's position held for an hour is not one.
"""

from dataclasses import dataclass, field
from pathlib import Path
import re

import yaml

from arm_station.control.gamepad import GAMEPAD_DIR

PANEL_LAYOUT = 'panel'

# A 74HC165 shifts its H out first and its A last.
CHIP_PINS = 'HGFEDCBA'
PIN_RE = re.compile(r'^(IR\d+)\.([A-H])$')
LINE_RE = re.compile(r'^RAW seq=(\d+) bits=([01]+) adc=(\S+)$')

STICK_PINS = ('up', 'down', 'left', 'right')
KNOB_PINS = ('left', 'right')
KNOB_POSITIONS = ('left', 'middle', 'right')

# The sliders are fed from the panel's 3.3 V bus. Measured 2026-10-23, the
# bottom reads 0.38-0.46 V and the top 3.27-3.30 V (control-panel.md s9).
FULL_SCALE_MV = 3300.0

# How far past a band's edge a slider must go to change band, as a fraction
# of its travel, so one resting on an edge does not flick between two.
BAND_HYSTERESIS = 0.04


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


@dataclass(frozen=True)
class Wiring:
    """Where each control is: bit positions and ADC channels."""

    inputs: int                       # how many bits a line carries
    pressed: int                      # the level a pressed input reads
    buttons: dict = field(default_factory=dict)    # name -> bit
    knobs: dict = field(default_factory=dict)      # name -> (left bit, right bit)
    sticks: dict = field(default_factory=dict)     # name -> {up/down/left/right: bit}
    pots: dict = field(default_factory=dict)       # name -> ADC channel
    bands: dict = field(default_factory=dict)      # name -> (pot name, count)

    def axis_names(self) -> set:
        return ({f'{s}_{xy}' for s in self.sticks for xy in 'xy'}
                | set(self.pots))

    def button_names(self) -> set:
        return (set(self.buttons)
                | {f'{k}_{p}' for k in self.knobs for p in KNOB_POSITIONS}
                | {f'{b}_{i}' for b, (_, n) in self.bands.items()
                   for i in range(1, n + 1)})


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
    return Reading(seq=int(match.group(1)),
                   bits=tuple(int(b) for b in match.group(2)),
                   adc_mv=tuple(adc))


# --- reading the map -----------------------------------------------------------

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

    buttons = {str(name): bit(pin, f'wiring.buttons.{name}')
               for name, pin in (raw.get('buttons') or {}).items()}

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

    pots = {}
    for name, channel in (raw.get('pots') or {}).items():
        if not isinstance(channel, int) or isinstance(channel, bool) or not 0 <= channel <= 3:
            problems.append(f'wiring.pots.{name}: an ADC channel, 0-3')
            continue
        pots[str(name)] = channel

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

    wiring = Wiring(inputs=8 * len(chain), pressed=pressed, buttons=buttons,
                    knobs=knobs, sticks=sticks, pots=pots, bands=bands)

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
    a line whose ADC read failed, and each band's position, for hysteresis.
    """

    def __init__(self, wiring: Wiring, axes_index: dict, buttons_index: dict):
        self.wiring = wiring
        self._axes = axes_index
        self._buttons = buttons_index
        self._pot_values = {}
        self._band_at = {}

    def joy(self, reading: Reading):
        """(axes, buttons) lists, or None for a line of the wrong length."""
        w = self.wiring
        if len(reading.bits) != w.inputs:
            return None
        axes = [0.0] * (max(self._axes.values(), default=-1) + 1)
        buttons = [0] * (max(self._buttons.values(), default=-1) + 1)

        def down(position):
            return reading.bits[position] == w.pressed

        for name, position in w.buttons.items():
            buttons[self._buttons[name]] = int(down(position))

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
                self._pot_values[name] = min(1.0, max(0.0, mv / FULL_SCALE_MV))
            axes[self._axes[name]] = self._pot_values.get(name, 0.0)

        for name, (pot, count) in w.bands.items():
            at = self._band(name, pot, count)
            for i in range(1, count + 1):
                buttons[self._buttons[f'{name}_{i}']] = int(i == at)
        return axes, buttons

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
