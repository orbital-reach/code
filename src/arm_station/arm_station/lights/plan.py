"""What to send the ESP32 for a lighting scene: the lights node's pure part.

No ROS and no network here, so all of it is tested directly
(test_lights.py). The firmware's HTTP calls are listed in
firmware/led_strips/strip.yaml; its brightness is linear, so the curve the
eye sees is applied here, from lights.toml.
"""

from dataclasses import dataclass
import math
from urllib.parse import quote

from arm_station.lights.settings import Curve, LightSettings

# Mirrors dmx_output.h. Flashing faster than twice a second can trigger
# seizures in people with photosensitive epilepsy, and these light a whole
# room for children, so nothing faster is ever sent. The firmware refuses it
# too: this is one of three guards, with the editor's.
MIN_BLINK_INTERVAL_S = 0.5
MAX_BLINK_INTERVAL_S = 10.0
DEFAULT_BLINK_INTERVAL_S = 1.0

# What the lights node reports on /station/lights/state.
UNKNOWN = 'UNKNOWN'
NOT_CONFIGURED = 'NOT_CONFIGURED'   # no lights.toml, or no password
OFFLINE = 'OFFLINE'                 # the ESP32 does not answer
ONLINE = 'ONLINE'                   # it answers, and has what was last asked for
# The plug (lights/power.py), when lights.toml names one.
POWERING_ON = 'POWERING_ON'
POWERING_OFF = 'POWERING_OFF'       # SHUT DOWN's "working": asked, not yet off
OFF = 'OFF'                         # the plug confirmed off
FAILED_ON = 'FAILED_ON'
FAILED_OFF = 'FAILED_OFF'
STATES = (UNKNOWN, NOT_CONFIGURED, OFFLINE, ONLINE,
          POWERING_ON, POWERING_OFF, OFF, FAILED_ON, FAILED_OFF)
BUSY = frozenset({POWERING_ON, POWERING_OFF})
FAILED = frozenset({FAILED_ON, FAILED_OFF})


@dataclass(frozen=True)
class StripRequest:
    """One strip as a scene asks for it: arm_interfaces/StripLight, minus ROS."""

    strip: str
    rgb: tuple[int, int, int]
    brightness: float
    blink: bool = False
    interval_s: float = DEFAULT_BLINK_INTERVAL_S
    fade: bool = False


@dataclass(frozen=True)
class StripTarget:
    """What one firmware strip should show, in the firmware's own terms."""

    output: int
    on: bool
    rgb: tuple[int, int, int] = (0, 0, 0)  # channel ratios, brightest 255
    level: int = 0                         # DMX level of the brightest channel
    blink: bool = False
    interval_s: float = DEFAULT_BLINK_INTERVAL_S
    fade: bool = False


def level(brightness: float, curve: Curve) -> int:
    """The DMX level, 0-255, for a brightness as the eye sees it, 0.0-1.0."""
    if not brightness > 0:   # also catches NaN
        return 0
    b = min(brightness, 1.0)
    value = curve.min_level + (255 - curve.min_level) * b ** curve.gamma
    return min(255, max(curve.min_level, round(value)))


def led_color(rgb, color_gamma: float) -> tuple[int, int, int]:
    """A screen colour as LED channel ratios, 0-255, with the brightest at 255.

    Brightness is carried separately, by level(), so the colour is only the
    mix. (0, 0, 0) has no mix; a black strip is off.
    """
    linear = [(min(max(int(c), 0), 255) / 255) ** color_gamma for c in rgb]
    peak = max(linear)
    if peak == 0:
        return (0, 0, 0)
    return tuple(round(255 * v / peak) for v in linear)


def blink_interval(seconds) -> float:
    """An interval the firmware will take: never under MIN_BLINK_INTERVAL_S."""
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return DEFAULT_BLINK_INTERVAL_S
    return round(min(max(seconds, MIN_BLINK_INTERVAL_S), MAX_BLINK_INTERVAL_S), 1)


def targets(requests, settings: LightSettings) -> tuple[list[StripTarget], list[str]]:
    """A target for every strip in settings, and what was ignored.

    A strip the scene does not name is off. A name this machine has no strip
    for is skipped, so a mission written on another trailer still loads.
    """
    problems = []
    wanted = {}
    for request in requests:
        if settings.strip(request.strip) is None:
            problems.append(f'no strip "{request.strip}" here; ignored')
            continue
        if request.strip in wanted:
            problems.append(f'strip "{request.strip}" given twice; the last one counts')
        wanted[request.strip] = request

    out = []
    for strip in settings.strips:
        request = wanted.get(strip.id)
        rgb = led_color(request.rgb, settings.color_gamma) if request else (0, 0, 0)
        brightness = level(request.brightness, settings.curve) if request else 0
        if request is None or brightness == 0 or rgb == (0, 0, 0):
            out.append(StripTarget(strip.output, on=False))
            continue
        out.append(StripTarget(
            strip.output, on=True, rgb=rgb, level=brightness,
            blink=bool(request.blink),
            interval_s=blink_interval(request.interval_s),
            fade=bool(request.fade)))
    return out, problems


def _entity(kind: str, output: int, suffix: str = '') -> str:
    # The firmware's entity names, from strip.yaml: "Strip 3", "Strip 3 blink".
    return f'{kind}/{quote(f"Strip {output}{suffix}")}'


def calls(target: StripTarget, sent: StripTarget | None, transition_s: float) -> list[str]:
    """The HTTP POST paths that take one strip from `sent` to `target`.

    `sent` is what this node last got through, or None when that is unknown
    (first contact, or the ESP32 restarted): then everything is sent. The
    blink interval and fade go before blink is switched on, so a strip never
    blinks for a moment with the old settings.
    """
    out = []
    n = target.output
    interval = target.interval_s if target.blink else (
        sent.interval_s if sent else DEFAULT_BLINK_INTERVAL_S)
    fade = target.fade if target.blink else (sent.fade if sent else False)

    if sent is None or interval != sent.interval_s:
        out.append(f'{_entity("number", n, " blink interval")}/set?value={interval:g}')
    if sent is None or fade != sent.fade:
        out.append(f'{_entity("switch", n, " blink fade")}/turn_{"on" if fade else "off"}')

    if not target.on:
        if sent is None or sent.on:
            out.append(f'{_entity("light", n)}/turn_off?transition={transition_s:g}')
    elif sent is None or not sent.on or (target.rgb, target.level) != (sent.rgb, sent.level):
        r, g, b = target.rgb
        out.append(f'{_entity("light", n)}/turn_on?effect=None&r={r}&g={g}&b={b}'
                   f'&brightness={target.level}&transition={transition_s:g}')

    if sent is None or target.blink != sent.blink:
        out.append(f'{_entity("switch", n, " blink")}/turn_{"on" if target.blink else "off"}')
    return out


def sent_after(target: StripTarget, sent: StripTarget | None) -> StripTarget:
    """What the ESP32 holds once calls(target, sent) have all gone through.

    An off or steady strip keeps the blink interval and fade it had, since
    calls() leaves them alone; the cache must say so, or the next scene would
    resend them for nothing.
    """
    if target.blink:
        return target
    return StripTarget(
        target.output, target.on, target.rgb, target.level, False,
        sent.interval_s if sent else DEFAULT_BLINK_INTERVAL_S,
        sent.fade if sent else False)
