"""Reading `arm_teleop`'s joy contract, and building `/joy` payloads from it.

No Qt and no rclpy. This is the half of the control panel that decides *what
to send*, which is the half worth testing exhaustively; `ui/controls.py` only
decides what it looks like.

**The contract is read, never re-derived.** `arm_teleop/config/joy_contract.yaml`
says which index every semantic sits on, and `arm_teleop/test/test_joy_contract.py`
holds that file against the constants the nodes actually use. If this module
hardcoded "halt is button 6" it would be a second copy of the contract in a
second package, and the drift would be silent - the STOP button would send
something else and nothing would error. So the only thing here that knows an
index is `JoyContract`, and it learned it from the file.

The file lives in `arm_teleop`'s **share** directory, which is why
`arm_teleop/test/test_config_installed.py` exists: a config left out of
`data_files` installs as nothing at all, and the failure would surface here, in
a different package, at runtime on the Pi.
"""

from pathlib import Path

import yaml

CONTRACT_PACKAGE = 'arm_teleop'
CONTRACT_RELATIVE = Path('config') / 'joy_contract.yaml'


class ContractError(RuntimeError):
    """The joy contract is missing or does not say what this build expects."""


def contract_path(share_dir=None) -> Path:
    """Locate `joy_contract.yaml`, preferring an explicit directory.

    `share_dir` exists so a test can point at the source tree. Everything
    else asks ament, which answers with the installed share directory.
    """
    if share_dir is not None:
        return Path(share_dir) / CONTRACT_RELATIVE
    try:
        from ament_index_python.packages import get_package_share_directory
        share = get_package_share_directory(CONTRACT_PACKAGE)
    except Exception as error:                       # noqa: BLE001
        raise ContractError(
            f'cannot find the {CONTRACT_PACKAGE} package: {error}') from error
    return Path(share) / CONTRACT_RELATIVE


class JoyContract:
    """What every `/joy` index means, as `joy_contract.yaml` says it does."""

    def __init__(self, data):
        try:
            self.version = data['version']
            self.num_axes = int(data['num_axes'])
            self.num_buttons = int(data['num_buttons'])
            self._axes = list(data['axes'])
            self._buttons = list(data['buttons'])
        except (KeyError, TypeError, ValueError) as error:
            raise ContractError(f'joy_contract.yaml is not usable: {error}') from error

        # semantic -> index, per mode for axes because indices are reused.
        self._axis_index = {}
        for entry in self._axes:
            for mode, semantic in (entry.get('modes') or {}).items():
                self._axis_index.setdefault(mode, {})[semantic] = entry['index']

        self._button_index = {entry['semantic']: entry['index']
                              for entry in self._buttons}
        self._labels = {entry['semantic']: entry.get('label', '')
                        for entry in self._buttons}
        self._reserved = {entry['semantic'] for entry in self._buttons
                          if entry.get('reserved')}

    # --- loading ----------------------------------------------------------

    @classmethod
    def load(cls, share_dir=None) -> 'JoyContract':
        path = contract_path(share_dir)
        try:
            data = yaml.safe_load(path.read_text(encoding='utf-8'))
        except FileNotFoundError as error:
            raise ContractError(
                f'{path} is missing. arm_teleop must be built and installed - '
                f'see its test_config_installed.py.') from error
        except (OSError, yaml.YAMLError) as error:
            raise ContractError(f'{path} cannot be read: {error}') from error
        return cls(data)

    # --- lookups ----------------------------------------------------------

    def modes(self) -> list:
        """Every mode any axis names, in the order the file lists them."""
        seen = []
        for entry in self._axes:
            for mode in (entry.get('modes') or {}):
                if mode not in seen:
                    seen.append(mode)
        return seen

    def axis_index(self, semantic: str, mode: str):
        """Which axis carries `semantic` in `mode`, or None."""
        return self._axis_index.get(mode, {}).get(semantic)

    def button_index(self, semantic: str):
        return self._button_index.get(semantic)

    def label(self, semantic: str) -> str:
        """The contract's own child-facing wording, when a scheme gives none."""
        return self._labels.get(semantic, '')

    def is_reserved(self, semantic: str) -> bool:
        return semantic in self._reserved

    def axis_semantics(self, mode: str) -> set:
        return set(self._axis_index.get(mode, {}))

    def button_semantics(self) -> set:
        return set(self._button_index)

    def knows(self, semantic: str) -> bool:
        """Whether any mode's axes, or the buttons, name this semantic."""
        if semantic in self._button_index:
            return True
        return any(semantic in mapping for mapping in self._axis_index.values())


class JoyFrame:
    """One `/joy` payload under construction: axes held, buttons pressed.

    Axes are *levels* and buttons are *edges*, which is the whole reason this
    is a class rather than a function. A held stick has to be re-sent every
    tick or `cartesian_teleop` drops it as stale, while a button must go high
    for at least one cycle and then back down, or a single press reads as a
    hold. `take_buttons` is what draws that line: it reports the presses since
    the last frame and forgets them.
    """

    def __init__(self, contract: JoyContract):
        self._contract = contract
        self._axes = {}
        self._pending = set()

    # --- axes, which are levels -------------------------------------------

    def set_axis(self, semantic: str, value: float, mode: str) -> bool:
        """Hold `semantic` at `value`. False if this mode has no such axis."""
        index = self._contract.axis_index(semantic, mode)
        if index is None:
            return False
        self._axes[index] = max(-1.0, min(1.0, float(value)))
        return True

    def clear_axes(self) -> None:
        """Centre every stick. What a panel does when it loses focus."""
        self._axes.clear()

    # --- buttons, which are edges -----------------------------------------

    def press(self, semantic: str) -> bool:
        """Queue one press. False if the contract has no such button."""
        index = self._contract.button_index(semantic)
        if index is None:
            return False
        self._pending.add(index)
        return True

    # --- the message ------------------------------------------------------

    def axes(self) -> list:
        return [self._axes.get(i, 0.0) for i in range(self._contract.num_axes)]

    def take_buttons(self) -> list:
        """The buttons pressed since the last call, then forget them.

        Taking rather than reading is deliberate. A press queued between two
        ticks must survive to the next frame, and must appear in exactly one:
        leaving it set would hold the button down, and clearing it on a timer
        would sometimes drop it entirely.
        """
        pressed = self._pending
        self._pending = set()
        return [1 if i in pressed else 0
                for i in range(self._contract.num_buttons)]

    def has_pending_presses(self) -> bool:
        return bool(self._pending)

    def is_centred(self) -> bool:
        return not any(self._axes.values())
