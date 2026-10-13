"""A mission's lighting, as each of this machine's strips should show it.

Missions name strips by their id in lights.toml (D-030). A strip the mission
does not name, and every strip of a mission with no lighting, gets the
station's dim white from lights.toml. Strips this machine does not have are
simply not asked for.
"""

from arm_station.lights.plan import StripRequest
from arm_station.lights.settings import LightSettings
from arm_station.missions.model import Lighting


def default_requests(settings: LightSettings) -> list[StripRequest]:
    """The station's dim white, on every strip."""
    return [StripRequest(s.id, settings.default_color, settings.default_brightness)
            for s in settings.strips]


def requests_for(lighting: Lighting | None, settings: LightSettings) -> list[StripRequest]:
    """What every strip in `settings` shows under `lighting`."""
    if lighting is None:
        return default_requests(settings)
    out = []
    for strip in settings.strips:
        lit = lighting.for_strip(strip.id)
        if lit is None:
            out.append(StripRequest(strip.id, settings.default_color,
                                    settings.default_brightness))
        else:
            out.append(StripRequest(strip.id, lit.color, lit.brightness, lit.blink.enabled,
                                    lit.blink.interval_s, lit.blink.fade))
    return out
