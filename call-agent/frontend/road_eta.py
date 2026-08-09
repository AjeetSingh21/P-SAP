"""Real road-network travel times, opt-in, from a public OSRM router.

    road_eta.enabled()                     -> bool          is this switched on
    road_eta.status()                      -> (bool, str)   on/off, and why
    road_eta.minutes(a_latlon, b_latlon)   -> Leg | None    real road time and distance

WHY THIS EXISTS, AND WHAT IT IS NOT
-----------------------------------
Every ETA this project reports comes from `coverage-optimizer/step3_traveltime.py`:

    travel_minutes = overhead + (detour_factor * straight_line_km) / speed_kmh

That model is honest work — it is fitted to 2,270 georeferenced Delhi crashes and 5,074
real dispatch-to-on-scene durations, matched by quantile — and it is the right thing for
the optimizer, which has to score 174 zones against every base and cannot call a router
30,000 times. But it is a STRAIGHT LINE with a fudge factor. It does not know that the
Yamuna is in the way, or that there is no road through the cantonment. Asked for a single
live call, a router can simply answer.

**This is not live traffic.** OSRM answers from a fixed speed profile per road class, so
it knows the roads and not the jam on them this minute. Live traffic needs Google, Mapbox
or TomTom, all of which need a billed API key. What this buys is REAL ROADS instead of a
straight line — which is most of the gap, and needs no key.

OFF BY DEFAULT, AND THAT IS DELIBERATE
--------------------------------------
Using it sends two coordinates to a third-party server. The project's headline promise is
that everything runs on your machine, and this is the second thing in the repository that
can break it — `sarvam_llm.py` being the first. It follows the same rule that one does:
opt-in, off unless switched on, and the screen says when it is on.

    PSAP_ROAD_ETA=1        switch it on
    PSAP_OSRM_URL=...      point at your own OSRM instance (then nothing leaves your
                           network at all, which is the right answer for a real
                           deployment)
    PSAP_ROAD_ETA_TIMEOUT  seconds to wait before giving up (default 4)

FAILURE IS NEVER FATAL
----------------------
A router that is slow, down, rate-limited or unreachable must not cost a caller their
dispatch. Every failure returns None and the caller falls back to the modelled time, which
is always computed anyway. Nothing here raises.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

try:
    import requests
except Exception:                                    # noqa: BLE001
    requests = None                                  # type: ignore[assignment]

DEFAULT_OSRM = "http://router.project-osrm.org"
_TIMEOUT = float(os.environ.get("PSAP_ROAD_ETA_TIMEOUT", "4"))

# One in-process cache. A demo asks for the same base->zone leg repeatedly, and the public
# router is rate-limited; paying for the same answer twice is rude and slow.
_CACHE: dict[tuple, "Leg | None"] = {}
_LOCK = threading.Lock()

# After this many consecutive failures, stop trying for the rest of the process. A router
# that is down stays down for the length of a demo, and a 4-second timeout on every leg of
# every call turns one outage into a console that feels broken.
_MAX_FAILS = 3
_fails = 0


@dataclass(frozen=True)
class Leg:
    minutes: float
    km: float
    source: str = "osrm"


def enabled() -> bool:
    """Is this on?

    Three states, not two. An explicit PSAP_ROAD_ETA always wins, in either direction.
    With it unset, a PSAP_OSRM_URL naming something other than the public demo server is
    taken as consent: a router you host is inside your own network, so the privacy reason
    this defaults off does not apply to it. A clone with neither variable set behaves
    exactly as it did before this function was touched.
    """
    flag = os.environ.get("PSAP_ROAD_ETA", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    if flag in {"0", "false", "no", "off"}:
        return False
    return base_url() != DEFAULT_OSRM


def base_url() -> str:
    return os.environ.get("PSAP_OSRM_URL", DEFAULT_OSRM).rstrip("/")


def status() -> tuple[bool, str]:
    """(on, why) — the string is written to be shown to an operator verbatim."""
    if not enabled():
        return False, ("off — ETAs are the calibrated model. Set PSAP_ROAD_ETA=1 for real "
                       "road times (sends two coordinates per call to " + base_url() + "), "
                       "or point PSAP_OSRM_URL at your own OSRM instance, which switches "
                       "this on by itself and sends nothing off your network.")
    if requests is None:
        return False, "on, but `requests` is not installed, so the modelled time is used."
    if _fails >= _MAX_FAILS:
        return False, (f"on, but {base_url()} failed {_fails} times and was given up on. "
                       "Modelled times are being used.")
    if not os.environ.get("PSAP_ROAD_ETA", "").strip():
        return True, (f"on — real road times from your own router at {base_url()}. Nothing "
                      f"leaves your network. Road geometry, not traffic conditions.")
    return True, f"on — real road times from {base_url()}."


def minutes(a: tuple[float, float], b: tuple[float, float]) -> Leg | None:
    """Road time and distance from a to b, both (lat, lon). None if unavailable.

    None is not an error to report — it is the ordinary answer when this is switched off,
    and the caller already has a modelled time to fall back on.
    """
    global _fails
    if not enabled() or requests is None or _fails >= _MAX_FAILS:
        return None
    if not (_valid(a) and _valid(b)):
        return None

    key = (round(a[0], 5), round(a[1], 5), round(b[0], 5), round(b[1], 5))
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]

    # OSRM takes lon,lat — the opposite order to every CSV in this repository, which is
    # exactly the sort of thing that produces a confident answer about the wrong continent.
    url = (f"{base_url()}/route/v1/driving/"
           f"{a[1]},{a[0]};{b[1]},{b[0]}?overview=false&alternatives=false")
    leg: Leg | None = None
    try:
        r = requests.get(url, timeout=_TIMEOUT)
        if r.status_code == 200:
            routes = (r.json() or {}).get("routes") or []
            if routes:
                leg = Leg(minutes=float(routes[0]["duration"]) / 60.0,
                          km=float(routes[0]["distance"]) / 1000.0)
    except Exception:                                # noqa: BLE001 — never fatal
        leg = None

    with _LOCK:
        if leg is None:
            _fails += 1
        else:
            _fails = 0
        _CACHE[key] = leg
    return leg


def _valid(p) -> bool:
    try:
        lat, lon = float(p[0]), float(p[1])
    except Exception:                                # noqa: BLE001
        return False
    # Anything outside this is not Delhi, and routing it would waste a request on a
    # coordinate that came from a parsing accident rather than from the build files.
    return 27.5 <= lat <= 29.5 and 76.0 <= lon <= 78.5


def annotate_legs(pts: dict, turnout_min: float) -> dict:
    """Road time and distance for the two legs of a dispatch chain.

    `pts` is `{"base": (lat, lon) | None, "scene": ..., "hospital": ...}` — exactly what
    `fleet_dispatcher.leg_coords` returns. Returns only the keys it could fill:

        road_travel_min, road_eta_min, road_km     base -> scene
        road_hospital_min, road_hospital_km        scene -> hospital
        road_source                                which router answered

    `road_eta_min` carries `turnout_min` and `road_hospital_min` deliberately does not.
    The modelled `eta_min` counts mobilisation, so the road figure must too or the two are
    different quantities sitting next to each other on a screen. By the hospital leg the
    vehicle is already moving and there is nothing to mobilise.

    Lives here rather than in either app because both need it and hand-mirroring is how
    the injury gate came to exist in one file and not the other.
    """
    if not enabled():
        return {}
    out: dict = {}
    base, scene, hosp = pts.get("base"), pts.get("scene"), pts.get("hospital")
    if base and scene:
        leg = minutes(base, scene)
        if leg:
            out["road_travel_min"] = round(leg.minutes, 1)
            out["road_eta_min"] = round(leg.minutes + turnout_min, 1)
            out["road_km"] = round(leg.km, 1)
    if scene and hosp:
        leg = minutes(scene, hosp)
        if leg:
            out["road_hospital_min"] = round(leg.minutes, 1)
            out["road_hospital_km"] = round(leg.km, 1)
    if out:
        out["road_source"] = base_url()
    return out


def reset() -> None:
    """Forget the cache and the failure count. For tests."""
    global _fails
    with _LOCK:
        _CACHE.clear()
        _fails = 0
