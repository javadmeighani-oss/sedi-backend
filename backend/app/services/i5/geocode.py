"""R-132 (Javad 2026-12-04, «برای استخر و باشگاه هم پیشنهاد تو را انجام میدهیم»): the map point of a pool / gym / service ADDRESS, so its distance from the
user's home can be shown (the way R-129 shows it for physiotherapy).

PRIVACY (the whole point of the design): the ONLY thing that ever leaves the server is the public street address of the PLACE (text from the place's own
listing page). The user's home point is never an input of this module, never a parameter of any request, never logged. The distance is computed by the
caller, on our side.

Safety: one fixed HTTPS host (no user-controlled URL, so no SSRF), a generic identifying User-Agent, at most one request per second (the public Nominatim
policy), a bounded time budget per call, results cached (positive 30 days, negative 1 day), street-level results only (a city centroid would be a wrong
distance), env-only kill switch ``SEDI_GEOCODER_DISABLED``, and fail-open everywhere: any problem = no distance, the list is unchanged."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

DISABLED_ENV = "SEDI_GEOCODER_DISABLED"  # env-only kill switch (code default ON)
HOST = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "SediBot/1.0 (+https://sedi-ai.com; address geocoding)"
MIN_INTERVAL = 1.0  # seconds between two requests to the public service
REQUEST_TIMEOUT = 4.0
BUDGET = 6.0  # seconds for all addresses of one answer
MIN_PLACE_RANK = 26  # Nominatim: 26 = street, 30 = building; anything coarser is a district / city centroid
MAX_KM = 120.0  # a farther «distance» is a wrong match, never shown
_POSITIVE_TTL = 30 * 86400
_NEGATIVE_TTL = 86400
_CACHE_MAX = 1024

Fetch = Callable[[str], Optional[bytes]]

_lock = threading.Lock()
_cache: dict = {}
_last_request = 0.0


def enabled() -> bool:
    return os.getenv(DISABLED_ENV, "").strip().lower() not in {"1", "true", "yes", "on"}


def _key(address: str, city: Optional[str]) -> str:
    return " ".join(f"{address or ''} {city or ''}".split()).lower()


def _default_fetch(url: str, timeout: float = REQUEST_TIMEOUT) -> Optional[bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Accept-Language": "fa,en"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
        return resp.read(200_000) if resp.status == 200 else None


def _parse(body: Optional[bytes]) -> Optional[tuple]:
    try:
        rows = json.loads((body or b"[]").decode("utf-8", "ignore"))
        if not isinstance(rows, list) or not rows:
            return None
        top = rows[0]
        if int(top.get("place_rank") or 0) < MIN_PLACE_RANK:
            return None
        lat, lon = float(top["lat"]), float(top["lon"])
        return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None
    except Exception:  # noqa: BLE001
        return None


def geocode(address: Optional[str], city: Optional[str] = None, *, fetch: Optional[Fetch] = None, deadline: Optional[float] = None) -> Optional[tuple]:
    """(lat, lon) of a street address, or None. Never raises. ``deadline`` is an absolute ``time.time()`` value."""
    global _last_request
    text = " ".join(str(address or "").split())
    if not enabled() or len(text) < 8:
        return None
    key = _key(text, city)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < (_POSITIVE_TTL if hit[1] else _NEGATIVE_TTL):
            return hit[1]
    try:
        query = text if (city and str(city) in text) else f"{text}، {city}" if city else text
        url = HOST + "?" + urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "ir", "accept-language": "fa"})
        with _lock:  # one request per second across all callers (the service's policy)
            wait = _last_request + MIN_INTERVAL - time.time()
            if deadline is not None and time.time() + max(wait, 0) + 0.5 > deadline:
                return None
            if wait > 0:
                time.sleep(wait)
            _last_request = time.time()
        # Codex P2 (PR 248): a request never runs past the answer's budget - its timeout is what is LEFT of it
        timeout = REQUEST_TIMEOUT if deadline is None else min(REQUEST_TIMEOUT, deadline - time.time())
        if timeout < 0.5:
            return None
        point = _parse(fetch(url) if fetch else _default_fetch(url, timeout))
    except Exception:  # noqa: BLE001
        logger.info("geocode_failed")
        return None  # a network problem is not cached: the next answer may succeed
    with _lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (time.time(), point)
    return point


def distances_from(origin: Optional[tuple], places: list, *, fetch: Optional[Fetch] = None, budget: float = BUDGET) -> list:
    """``places`` = [(address, city), ...] -> [km | None, ...] measured from ``origin`` on OUR side (the origin is never sent anywhere)."""
    if not origin or not enabled():
        return [None] * len(places)
    from backend.app.services.i5.site_readers import haversine_km

    deadline = time.time() + budget
    out: list = []
    for address, city in places:
        point = geocode(address, city, fetch=fetch, deadline=deadline)
        km = round(haversine_km(origin, point), 1) if point else None
        out.append(km if km is not None and km <= MAX_KM else None)
    return out


def clear_cache() -> None:  # tests
    with _lock:
        _cache.clear()
