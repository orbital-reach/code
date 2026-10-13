"""The LED strip ESP32's web API, as the lights node uses it.

ESPHome's web server, with digest auth: firmware/led_strips/led-strips.yaml.
Every call is a short HTTP request that either works or does not; nothing
here raises on a network failure, because an ESP32 that is rebooting or
unpowered is an ordinary state for the lights node, not an error.
"""

import json
from pathlib import Path
import urllib.error
import urllib.request

import yaml

USER = 'admin'
# Long enough for the 0.2 s replies measured on 2026-10-12, with room for a
# slow Wi-Fi moment; short enough that an unpowered ESP32 is noticed quickly.
TIMEOUT_S = 3.0


def read_web_password(secrets: Path) -> str | None:
    """web_password from ESPHome's secrets.yaml, or None.

    The same file the firmware is built from, so the password lives in one
    place. It is gitignored and mode 600; see docs/led-strips/README.md.
    """
    try:
        data = yaml.safe_load(Path(secrets).read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError):
        return None
    password = data.get('web_password') if isinstance(data, dict) else None
    return str(password) if password else None


class Esp32:

    def __init__(self, host: str, password: str, timeout_s: float = TIMEOUT_S):
        self.base = f'http://{host}/'
        self.timeout_s = timeout_s
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, self.base, USER, password)
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPDigestAuthHandler(passwords))

    def post(self, path: str) -> bool:
        """POST an action, e.g. 'light/Strip%203/turn_off'. True if it was taken.

        The body is empty but present: ESPHome refuses a POST with no
        Content-Length (411).
        """
        request = urllib.request.Request(self.base + path, data=b'', method='POST')
        try:
            with self._opener.open(request, timeout=self.timeout_s) as reply:
                return 200 <= reply.status < 300
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def get_json(self, path: str) -> dict | None:
        try:
            with self._opener.open(self.base + path, timeout=self.timeout_s) as reply:
                data = json.loads(reply.read().decode('utf-8'))
        except (urllib.error.URLError, OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def uptime(self) -> float | None:
        """Seconds since the ESP32 started, or None if it does not answer.

        A smaller number than last time means it restarted, and has forgotten
        everything but its power-up dim white.
        """
        data = self.get_json('sensor/Uptime')
        value = data.get('value') if data else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)
