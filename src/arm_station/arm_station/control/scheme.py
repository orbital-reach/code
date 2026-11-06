"""What the on-screen control panel shows, as data rather than as widget code.

A *scheme* is one input surface's layout: which sticks, sliders, buttons and
lit switches appear, in which mode, and which `/joy` semantic each drives. The
semantics come from `arm_teleop/config/joy_contract.yaml`; a scheme only ever
refers to them by name, never by index.

**Why this is a file and not a layout method.** The panel has to change with
the mode - CARTESIAN wants roll/pitch/yaw where HEAD wants spin/tilt/yaw, and
JOINT_EDIT wants one stick and two buttons - because the arm reuses axis
indices across modes on purpose. Written as widget code that would be three
`if mode ==` branches nobody can see the shape of. Written as data it is one
table, and `test_control_schemes.py` can assert that every semantic it names
actually exists in the contract, which is the failure that would otherwise be
silent: a typo'd semantic draws a control that sends nothing at all.

It is also what makes a second surface cheap later - a touchscreen with fewer,
larger controls for the youngest visitors is a second scheme, not a second
panel implementation.
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

SCHEME_DIR = Path(__file__).resolve().parent.parent / 'resources' / 'schemes'
DEFAULT_SCHEME = 'default'

# What a control can be. Each says how many semantics it carries and whether
# they are axes or buttons, which is all the validation needs to know.
KIND_JOYSTICK = 'joystick'     # two axes, self-centring
KIND_SLIDER = 'slider'         # one axis, self-centring
KIND_BUTTON = 'button'         # one button, momentary
KIND_SWITCH = 'switch'         # one button, drawn lit from latched state
KIND_CHOICE = 'choice'         # several buttons, one at a time
# One button per joint of the arm, drawn from /robot_description. It carries
# NO /joy semantic: /joy only has "previous" and "next", and a picker that
# faked a direct choice by pressing "next" N times would race the arm's own
# answer. It asks on /arm_teleop/select_joint instead - a request topic like
# the set_* ones, which selects rather than drives - and is lit from
# /arm_teleop/selected_joint, like a switch.
KIND_JOINT_PICKER = 'joint_picker'
# Words the station fills in, beside the sticks: `shows` names what, and the
# panel's set_readout(name, text) says it. It sends nothing. The first is
# assisted mode's "Going to" (2026-10-30, the operator: "show next and
# previous waypoint buttons, along with current target").
KIND_READOUT = 'readout'
# A button that holds one axis at `value` while it is pressed, and lets it go
# on release (D-059): the gripper's OPEN and CLOSE, which replaced its slider.
# An axis to the contract, so it lives under a mode, and drawn where the
# slider was, with the sticks: holds next to each other share one box. Its
# words, and the latched state that lights it, can follow the tool on the
# arm (`tool_labels`, `tool_lit_by`, keyed by the TOOL's word).
KIND_HOLD = 'hold'

AXIS_KINDS = (KIND_JOYSTICK, KIND_SLIDER, KIND_HOLD)
BUTTON_KINDS = (KIND_BUTTON, KIND_SWITCH, KIND_CHOICE)
# Kinds that fill a whole row of the button grid.
FULL_ROW_KINDS = (KIND_CHOICE, KIND_JOINT_PICKER)
KINDS = AXIS_KINDS + BUTTON_KINDS + (KIND_JOINT_PICKER, KIND_READOUT)

# How many semantics each kind takes. None means "one or more".
ARITY = {
    KIND_JOYSTICK: 2,
    KIND_SLIDER: 1,
    KIND_HOLD: 1,
    KIND_BUTTON: 1,
    KIND_SWITCH: 1,
    KIND_CHOICE: None,
    KIND_JOINT_PICKER: 0,
    KIND_READOUT: 0,
}


class SchemeError(ValueError):
    """A scheme that cannot be drawn. Carries every problem, not the first."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class Control:
    """One widget, and the semantics it drives."""

    kind: str
    semantics: tuple
    label: str = ''
    # Which latched state topic draws a switch lit, when it is not simply the
    # semantic's own name. Only meaningful for KIND_SWITCH.
    lit_by: str | None = None
    danger: bool = False
    # What a readout shows (KIND_READOUT only).
    shows: str = ''
    # KIND_HOLD only: the axis value held while pressed, and per tool the
    # words and the latched state that lights it, as (tool, text) pairs.
    value: float = 0.0
    tool_labels: tuple = ()
    tool_lit_by: tuple = ()

    @property
    def semantic(self) -> str:
        """The only semantic, for the kinds that have exactly one."""
        return self.semantics[0]

    def label_for(self, tool) -> str:
        """The words for `tool` (the TOOL's word), else the label."""
        return dict(self.tool_labels).get(tool, self.label)

    def lit_for(self, tool):
        """The latched state that lights it with `tool` fitted, or None."""
        return dict(self.tool_lit_by).get(tool)


@dataclass(frozen=True)
class Scheme:
    """A whole input surface: controls shown always, plus controls per mode.

    `hidden` names modes whose layout is kept but not offered in the mode
    list: Fly the hand, retired for now (D-041). The panel still draws a
    hidden mode if the arm reports it, so an older stack is never shown
    controls that mean something else.
    """

    name: str
    always: tuple = ()
    modes: dict = field(default_factory=dict)
    hidden: tuple = ()

    @property
    def offered(self) -> list:
        """The modes to offer in the mode list, in the file's order."""
        return [mode for mode in self.modes if mode not in self.hidden]

    def controls_for(self, mode: str) -> list:
        """Everything drawn in `mode`, with the always-on controls last.

        The order is only the order of the panel's widgets. WHERE the
        always-on group (STOP first) is drawn is the panel's choice: the head
        of its button column, so STOP is in the same place on every screen.
        Being last here never did that: the panel's old grid flowed the mode's
        buttons in first, and STOP sat behind One joint's Done (2026-10-20).
        """
        return list(self.modes.get(mode, ())) + list(self.always)

    def semantics_used(self) -> set:
        every = list(self.always)
        for controls in self.modes.values():
            every.extend(controls)
        return {s for control in every for s in control.semantics}


def _parse_control(raw, where, problems):
    if not isinstance(raw, dict):
        problems.append(f'{where}: a control must be a mapping')
        return None

    kind = raw.get('kind')
    if kind not in KINDS:
        problems.append(f'{where}: unknown kind {kind!r}')
        return None

    # `semantic` for the single-semantic kinds, `semantics` for a choice.
    if ARITY[kind] == 0:
        if 'semantic' in raw or 'semantics' in raw:
            problems.append(f'{where}: a {kind} sends no /joy semantic')
            return None
        semantics = []
    elif 'semantics' in raw:
        semantics = raw['semantics']
        if not isinstance(semantics, list) or not semantics:
            problems.append(f'{where}: semantics must be a non-empty list')
            return None
    else:
        semantics = [raw.get('semantic')]

    if any(not isinstance(s, str) or not s for s in semantics):
        problems.append(f'{where}: every semantic must be a name')
        return None

    wanted = ARITY[kind]
    if wanted is not None and len(semantics) != wanted:
        problems.append(
            f'{where}: a {kind} takes {wanted} semantic(s), got {len(semantics)}')
        return None

    shows = raw.get('shows', '')
    if kind == KIND_READOUT and (not isinstance(shows, str) or not shows):
        problems.append(f'{where}: a readout must say what it shows')
        return None

    value, tool_labels, tool_lit_by = 0.0, (), ()
    if kind == KIND_HOLD:
        value = raw.get('value')
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or value == 0 or abs(value) > 1):
            problems.append(
                f'{where}: a hold needs a value from -1 to 1, not 0')
            return None
        tool_labels = _pairs(raw.get('tool_labels'), 'tool_labels', where,
                             problems)
        tool_lit_by = _pairs(raw.get('tool_lit_by'), 'tool_lit_by', where,
                             problems)
        if tool_labels is None or tool_lit_by is None:
            return None

    return Control(kind=kind,
                   semantics=tuple(semantics),
                   label=str(raw.get('label', '')),
                   lit_by=raw.get('lit_by'),
                   danger=bool(raw.get('danger', False)),
                   shows=shows if kind == KIND_READOUT else '',
                   value=float(value),
                   tool_labels=tool_labels,
                   tool_lit_by=tool_lit_by)


def _pairs(raw, name, where, problems):
    """A mapping of words to words as sorted (key, value) pairs, or None."""
    if raw is None:
        return ()
    if not isinstance(raw, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and k and v
            for k, v in raw.items()):
        problems.append(f'{where}: {name} must map tool words to words')
        return None
    return tuple(sorted(raw.items()))


def from_dict(data, contract=None) -> Scheme:
    """Parse one scheme. Raises SchemeError listing every problem.

    Pass `contract` to also check that every semantic named actually exists -
    which is the check worth having, because a typo'd semantic is a control
    that draws perfectly and sends nothing.
    """
    if not isinstance(data, dict):
        raise SchemeError(['a scheme must be a mapping'])

    problems = []
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        problems.append('the scheme has no name')
        name = ''

    always = []
    for number, raw in enumerate(data.get('always') or [], start=1):
        control = _parse_control(raw, f'always[{number}]', problems)
        if control is not None:
            always.append(control)

    modes = {}
    raw_modes = data.get('modes') or {}
    if not isinstance(raw_modes, dict):
        problems.append('modes must be a mapping')
        raw_modes = {}
    for mode, raw_controls in raw_modes.items():
        if not isinstance(raw_controls, list):
            problems.append(f'{mode}: must be a list of controls')
            continue
        controls = []
        for number, raw in enumerate(raw_controls, start=1):
            control = _parse_control(raw, f'{mode}[{number}]', problems)
            if control is not None:
                controls.append(control)
        modes[mode] = tuple(controls)

    hidden = data.get('hidden_modes') or []
    if not isinstance(hidden, list) or not all(isinstance(m, str) for m in hidden):
        problems.append('hidden_modes must be a list of mode names')
        hidden = []
    for mode in hidden:
        # A typo would offer the mode it meant to hide, with no complaint.
        if mode not in modes:
            problems.append(f'hidden_modes: {mode} is not a mode in this scheme')

    scheme = Scheme(name=name.strip(), always=tuple(always), modes=modes,
                    hidden=tuple(hidden))
    if contract is not None:
        problems.extend(check_against(scheme, contract))
    if problems:
        raise SchemeError(problems)
    return scheme


def check_against(scheme: Scheme, contract) -> list:
    """Problems that would make `scheme` draw a control that does nothing.

    Separated from parsing so a scheme can be read without a contract - which
    is what lets `test_control_schemes.py` report "this semantic does not
    exist" rather than failing to load the file at all.
    """
    problems = []

    for mode, controls in scheme.modes.items():
        if mode not in contract.modes():
            problems.append(f'{mode} is not a mode the arm has')
            continue
        for control in controls:
            problems.extend(_check_control(control, contract, mode, mode))

    for control in scheme.always:
        # An always-on control is drawn in every mode, so an AXIS one would
        # have to exist in every mode. Only buttons are mode-independent.
        if control.kind in AXIS_KINDS:
            problems.append(
                f'always: {control.kind} drives axes, which mean different '
                f'things per mode - put it under a mode instead')
            continue
        problems.extend(_check_control(control, contract, None, 'always'))

    return problems


def _check_control(control, contract, mode, where) -> list:
    problems = []
    for semantic in control.semantics:
        if control.kind in AXIS_KINDS:
            if contract.axis_index(semantic, mode) is None:
                problems.append(
                    f'{where}: {semantic!r} is not an axis in {mode}')
        elif contract.button_index(semantic) is None:
            problems.append(f'{where}: {semantic!r} is not a button')
        elif contract.is_reserved(semantic):
            problems.append(
                f'{where}: {semantic!r} is reserved for assisted mode')
    return problems


def load(name: str = DEFAULT_SCHEME, scheme_dir=None, contract=None) -> Scheme:
    """Read a named scheme out of `resources/schemes/`."""
    folder = Path(scheme_dir) if scheme_dir is not None else SCHEME_DIR
    path = folder / f'{name}.yaml'
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except FileNotFoundError as error:
        raise SchemeError([f'no control scheme called {name!r}']) from error
    except (OSError, yaml.YAMLError) as error:
        raise SchemeError([f'{path} cannot be read: {error}']) from error
    return from_dict(data, contract)


def available(scheme_dir=None) -> list:
    """Every scheme name that ships, sorted. The default first if present."""
    folder = Path(scheme_dir) if scheme_dir is not None else SCHEME_DIR
    if not folder.is_dir():
        return []
    names = sorted(p.stem for p in folder.glob('*.yaml'))
    if DEFAULT_SCHEME in names:
        names.remove(DEFAULT_SCHEME)
        names.insert(0, DEFAULT_SCHEME)
    return names
