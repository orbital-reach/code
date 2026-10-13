"""The station's PIN: four letters or digits that guard grown-ups' actions (D-032).

Turning the arm off, shutting the station down, changing the tool on the
flange and authoring missions ask for it (ui/pin_dialog.py has the dialog and
the list). It keeps children out of those, not attackers: anyone at the
station's keyboard with a terminal can reset it by deleting the file.

STORED AS A SALTED HASH in ~/.config/arm_station/pin, never the PIN itself,
mode 600, and never under install/ (contracts invariant 1). Case does not
matter: 'ab12' and 'AB12' are the same PIN, because a child-proof lock that
locks out the teacher over a caps key is worse than one a little easier to
guess. With no file, there is no PIN yet, and the first protected action
asks for one to be set.
"""

import hashlib
import hmac
import os
from pathlib import Path
import secrets

PIN_LENGTH = 4
_ALGORITHM = 'pbkdf2_sha256'
_ITERATIONS = 200_000


def normalise(pin):
    """Return the PIN as it is compared (upper case), or None if not valid."""
    pin = (pin or '').strip().upper()
    if len(pin) != PIN_LENGTH:
        return None
    if not all(c.isascii() and c.isalnum() for c in pin):
        return None
    return pin


def pin_file(config_home=None) -> Path:
    """Return where the PIN's hash is kept."""
    base = config_home or os.environ.get('XDG_CONFIG_HOME') \
        or str(Path.home() / '.config')
    return Path(base) / 'arm_station' / 'pin'


def _digest(pin, salt, iterations):
    return hashlib.pbkdf2_hmac('sha256', pin.encode('ascii'), salt, iterations)


def has_pin(config_home=None) -> bool:
    """Return True once a PIN has been set."""
    return _read(config_home) is not None


def _read(config_home):
    try:
        text = pin_file(config_home).read_text(encoding='ascii').strip()
        algorithm, iterations, salt, digest = text.split('$')
        if algorithm != _ALGORITHM:
            return None
        return int(iterations), bytes.fromhex(salt), bytes.fromhex(digest)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def check_pin(pin, config_home=None) -> bool:
    """Return True if `pin` is the station's PIN. False if none is set."""
    stored = _read(config_home)
    pin = normalise(pin)
    if stored is None or pin is None:
        return False
    iterations, salt, digest = stored
    return hmac.compare_digest(_digest(pin, salt, iterations), digest)


def set_pin(pin, config_home=None) -> Path:
    """Set the PIN. Raises ValueError for anything but 4 letters or digits."""
    pin = normalise(pin)
    if pin is None:
        raise ValueError('a PIN is %d letters or digits' % PIN_LENGTH)
    salt = secrets.token_bytes(16)
    line = '$'.join([_ALGORITHM, str(_ITERATIONS), salt.hex(),
                     _digest(pin, salt, _ITERATIONS).hex()])
    path = pin_file(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as handle:
        handle.write(line + '\n')
    os.replace(tmp, path)
    return path
