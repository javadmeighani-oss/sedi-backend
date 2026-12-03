"""R-114 am.1 / R-116 am.1 (Javad 2026-11-23): Sedi READS the booking sites Javad named - real data, not a model's guess.

Investigation (D-503): the provider web_search tool returns NOTHING from Doctoreto / Paziresh24 / Doctor-Doctor / Saina / Doctor-Yab, but the
server's own page reader CAN read their public pages, and the pages carry structured data:

  * Doctoreto   ``/doctors/speciality/{slug}/city/{city}``  - Next.js ``__NEXT_DATA__``: 25 doctors per page with address, coordinates, rating
                (average, count, satisfaction %), next free time, profile route; plus the nearby cities / neighbourhoods of the page.
  * Paziresh24  ``/s/{city}/{expertise}/``                  - Next.js ``__NEXT_DATA__``: 20 results per page with address, centers, satisfaction %,
                number of ratings, visits, waiting time, profile URL.

This module is the ONE reader for them: build the listing URLs, fetch through ``safe_fetch.fetch_page`` (public https only, robots honoured,
size/time capped - R-045), parse the embedded JSON into one normalised ``SiteProvider``, rank by the patients' ratings (a shrunk average, so a
5.0 from two reviews does not beat 4.7 from 400) and distance, page through the ranking FIVE at a time (Javad: five per introduction, the next
five when the first do not suit). Reading is LIVE and transient (cached a short while in memory); nothing is stored here (the library of
providers Sedi's users actually used is a separate, consented step). Fail-open: any site that cannot be read is reported and skipped.

Reading goes behind ``SEDI_SITE_READERS_ENABLED`` (default OFF) when wired into the chat; the eval harness calls it directly.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence
from urllib.parse import quote, urlparse

from backend.app.services.i5 import safe_fetch

logger = logging.getLogger(__name__)

ENABLED_ENV = "SEDI_SITE_READERS_ENABLED"  # default OFF: the chat reads the booking sites only when this is switched on
MIN_GAP_SECONDS = 1.0  # polite reading: a burst of requests can make a site answer with empty pages (D-503)
MAX_PAGES = 3  # listing pages read for one request (20-25 providers each) when too few qualified providers were found
SPARE = 3  # candidates kept beyond the five, to replace any whose profile page fails the check
READ_TOTAL_SECONDS = 24.0  # all listing pages of ONE request
VERIFY_BUDGET_SECONDS = 10.0  # the profile-page checks of ONE request; beyond it the remaining candidates are shown unchecked (fail-open)
VERIFY_TTL_SECONDS = 24 * 3600  # a checked profile is not fetched again for a day (Javad 2026-11-25: option C - slow only the first time)
VERIFY_ENV = "SEDI_SITE_LINK_VERIFY_ENABLED"  # default ON; «false» turns the profile check off
PAGE_SIZE = 5  # providers per introduction (Javad); the next five on request
CACHE_TTL_SECONDS = 6 * 3600
READ_TIMEOUT_SECONDS = 14.0  # the whole parallel read of one request
RATING_PRIOR = 4.0  # shrink every average toward this by how few reviews back it
RATING_PRIOR_WEIGHT = 10
_NEXT_DATA = re.compile(r"<script id=.__NEXT_DATA__.[^>]*>")

SITE_DOCTORETO = "doctoreto.com"
SITE_P24 = "paziresh24.com"

# canonical specialty (specialty_lexicon) -> the slug each site uses in its listing URL (verified against the live sites 2026-11-23)
P24_SLUGS = {
    "ارتوپدی": "orthopedics", "زنان": "obstetrics-gynecology", "چشم": "ophthalmology", "گوارش": "gastroenterology", "اورولوژی": "urology",
    "غدد": "endocrinology", "قلب": "cardiovascular", "داخلی": "internal", "دندانپزشکی": "dental-oral", "پوست": "dermatology",
    "جراحی عمومی": "surgery", "اطفال": "pediatrics", "روانپزشکی": "psychiatry", "ریه": "pulmonology", "گوش و حلق و بینی": "otorhinolaryngology",
    "مغز و اعصاب": "neurology", "عفونی": "infectious", "پزشک عمومی": "general-practitioner", "روانشناسی": "psychology", "تغذیه": "nutrition",
    "توانبخشی": "rehabilitation", "طب سنتی": "traditional-medicine", "آلرژی": "allergies", "دیابت": "diabetes",
}
DOCTORETO_SLUGS = {"گوارش": "gastroenterologist", "کلیه": "nephrologist", "روماتولوژی": "rheumatologist",
                   "فیزیوتراپی": "physiotherapist"}  # only slugs verified live so far (physiotherapist: Tehran/Shiraz/Mashhad/Karaj/Pardis 25 each, 2026-11-25)
_CITY_SLUGS = {
    "تهران": "tehran", "شیراز": "shiraz", "اصفهان": "isfahan", "مشهد": "mashhad", "کرج": "karaj", "تبریز": "tabriz", "اهواز": "ahvaz",
    "قم": "qom", "کرمانشاه": "kermanshah", "رشت": "rasht", "ارومیه": "urmia", "زاهدان": "zahedan", "کرمان": "kerman", "یزد": "yazd",
    "ساری": "sari", "قزوین": "qazvin", "همدان": "hamedan", "اراک": "arak", "اردبیل": "ardabil", "پردیس": "pardis", "بومهن": "boomehen",
}


@dataclass(frozen=True)
class SiteProvider:
    site: str
    name: str
    specialty: str = ""
    address: str = ""
    city: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    rating: Optional[float] = None  # 0-5
    rating_count: int = 0
    satisfaction_percent: Optional[int] = None
    url: str = ""
    next_free: str = ""
    waiting_time: str = ""
    phone: str = ""  # R-120 am.3: the number the site itself publishes for the doctor's clinic
    visits: Optional[int] = None

    @property
    def key(self) -> str:
        return re.sub(r"[\s‌]+", "", f"{self.name}|{self.city}").lower()


@dataclass
class ReadReport:
    providers: list = field(default_factory=list)
    sites: dict = field(default_factory=dict)  # site -> {"ok": bool, "reason": str, "count": int, "seconds": float}
    nearby: list = field(default_factory=list)  # place names the site itself lists as nearby (Doctoreto)


# --- parsing ------------------------------------------------------------------------------------------------------------------------------------
def _next_data(raw: bytes) -> Optional[dict]:
    try:
        html = raw.decode("utf-8", "replace")
        m = _NEXT_DATA.search(html)
        if not m:
            return None
        body = html[m.end():]
        return json.loads(body[: body.index("</script>")])
    except (ValueError, KeyError):
        return None


def _num(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _clean(text: Any, limit: int = 300) -> str:
    return " ".join(str(text or "").split())[:limit]


def _coords(box: Any) -> tuple:
    """(lat, lon) from {lat,lng} / {latitude,longitude} / {lat,lon}; (None, None) when absent or outside Iran."""
    if not isinstance(box, dict):
        return None, None
    lat = _num(box.get("lat", box.get("latitude")))
    lon = _num(box.get("lng", box.get("lon", box.get("longitude"))))
    if lat is None or lon is None or not (24.0 <= lat <= 40.5 and 43.5 <= lon <= 64.0):
        return None, None
    return lat, lon


def parse_paziresh24(raw: bytes) -> list:
    """Providers of a Paziresh24 listing page (``/s/{city}/{expertise}/``); [] when the page is not a listing."""
    data = _next_data(raw)
    out: list = []
    try:
        queries = data["props"]["pageProps"]["dehydratedState"]["queries"]  # type: ignore[index]
        search = next(q["state"]["data"]["search"] for q in queries if isinstance(q.get("state", {}).get("data"), dict) and "search" in q["state"]["data"])
        items = search.get("result") or []
    except (TypeError, KeyError, StopIteration):
        return out
    for it in items:
        if not isinstance(it, dict) or str(it.get("type") or it.get("record_type") or "doctor") != "doctor":
            continue
        core = _clean(it.get("display_name") or it.get("name"), 100)
        if not core:
            continue
        name = _clean(" ".join(x for x in (it.get("prefix"), core) if x), 120)
        centers = [c for c in (it.get("centers") or []) if isinstance(c, dict)]
        center = centers[0] if centers else {}
        lat, lon = _coords(center.get("map") or center.get("location"))
        count = _int(it.get("rates_count"))
        sat = _int(it.get("satisfaction")) if it.get("satisfaction") is not None else None
        star = _num(it.get("star"))
        rating = star if star else (round(sat / 20.0, 2) if sat is not None else None)  # the site's own 0-5 star, else its satisfaction % on a 0-5 scale
        url = str(it.get("url") or "")
        url = ("https://www.paziresh24.com" + url) if url.startswith("/") else url
        out.append(SiteProvider(
            site=SITE_P24, name=name, specialty=unique_parts(_clean(it.get("display_expertise"), 160))[:80],
            address=_clean(center.get("address") or it.get("display_address")), city=_clean(center.get("city_name"), 40), lat=lat, lon=lon,
            rating=rating if count else None, rating_count=count, satisfaction_percent=sat if count else None, url=url,
            waiting_time=_clean(it.get("waiting_time"), 40), visits=_int(it.get("number_of_visits")) or None,
            phone=_clean(center.get("display_number"), 40)))
    return out


def parse_doctoreto(raw: bytes) -> tuple:
    """(providers, nearby place names) of a Doctoreto listing page (``/doctors/speciality/{slug}/city/{city}``)."""
    data = _next_data(raw)
    providers: list = []
    nearby: list = []
    try:
        queries = data["props"]["pageProps"]["dehydratedState"]["queries"]  # type: ignore[index]
    except (TypeError, KeyError):
        return providers, nearby
    for q in queries:
        key = str(q.get("queryKey"))
        state = (q.get("state") or {}).get("data")
        if key.startswith("['doctors', 'list'") and isinstance(state, dict):
            for it in state.get("data") or []:
                if not isinstance(it, dict) or not it.get("fullName"):
                    continue
                place = (it.get("places") or [{}])[0] if isinstance(it.get("places"), list) and it.get("places") else {}
                coords = place.get("coordinates") if isinstance(place, dict) else None
                lat, lon = _coords({"lat": (coords or {}).get("latitude"), "lon": (coords or {}).get("longitude")}) if isinstance(coords, dict) else (None, None)
                rate = it.get("rate") if isinstance(it.get("rate"), dict) else {}
                count = _int(rate.get("count"))
                avg = _num(rate.get("rateAverage"))
                nxt = ((it.get("nextFreeTimes") or {}).get("general") or {}) if isinstance(it.get("nextFreeTimes"), dict) else {}
                route = str(it.get("profileRoute") or "")
                providers.append(SiteProvider(
                    site=SITE_DOCTORETO, name=_clean(it.get("fullName"), 120), specialty=_clean(it.get("specialityLabel"), 80),
                    address=_clean((place or {}).get("address")), city=_clean(((place or {}).get("city") or {}).get("name"), 40), lat=lat, lon=lon,
                    rating=avg if (count and avg is not None) else None, rating_count=count,
                    satisfaction_percent=_int(rate.get("percent")) if (count and rate.get("percent") is not None) else None,
                    url=("https://doctoreto.com" + route) if route.startswith("/") else route, next_free=_clean(nxt.get("fullTextDisplay"), 60)))
        elif key.startswith("['doctors', 'nearbyNeighborhood'") and isinstance(state, dict):
            for group in ("nearbyCities", "nearbyNeighborhoods"):
                for item in (state.get(group) or [])[:12]:
                    name = _clean(item.get("name") if isinstance(item, dict) else item, 40)
                    if name:
                        nearby.append(name)
    return providers, nearby


# --- URLs ---------------------------------------------------------------------------------------------------------------------------------------
def city_slug(city: Optional[str]) -> Optional[str]:
    return _CITY_SLUGS.get(re.sub(r"\s+", " ", (city or "").strip()))


def unique_parts(text: Optional[str]) -> str:
    """«متخصص قلب و عروق, متخصص قلب و عروق» -> «متخصص قلب و عروق»: a site's expertise list without repeats (order kept)."""
    import re as _re

    parts = [p.strip() for p in _re.split(r"\s*[,،]\s*", text or "") if p.strip()]
    return "، ".join(dict.fromkeys(parts)) if parts else (text or "")


def listing_urls(specialty: Optional[str], city: Optional[str], page: int = 1) -> list:
    """[(site, url)] listing pages for (canonical specialty, city); only sites whose slugs are known for BOTH the specialty and the city.
    ``page`` > 1 is the site's own ``?page=N`` (both sites paginate, checked live 2026-11-25)."""
    slug = city_slug(city)
    out: list = []
    if not slug:
        return out
    suffix = f"?page={int(page)}" if int(page) > 1 else ""
    if specialty in P24_SLUGS:
        out.append((SITE_P24, f"https://www.paziresh24.com/s/{slug}/{P24_SLUGS[specialty]}/{suffix}"))
    if specialty in DOCTORETO_SLUGS:
        out.append((SITE_DOCTORETO, f"https://doctoreto.com/doctors/speciality/{DOCTORETO_SLUGS[specialty]}/city/{slug}{suffix}"))
    return out


# --- ranking ------------------------------------------------------------------------------------------------------------------------------------
def haversine_km(a: tuple, b: tuple) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def trust_score(p: SiteProvider) -> float:
    """0-5: the patients' average shrunk toward the prior by how few reviews back it (no reviews = the prior, never a perfect score)."""
    avg = p.rating if p.rating is not None else RATING_PRIOR
    n = p.rating_count if p.rating is not None else 0
    return (avg * n + RATING_PRIOR * RATING_PRIOR_WEIGHT) / (n + RATING_PRIOR_WEIGHT)


def rank(providers: Sequence[SiteProvider], *, origin: Optional[tuple] = None, exclude: Sequence[str] = ()) -> list:
    """Most credible first: the shrunk rating dominates, the distance from ``origin`` (lat, lon) breaks near-ties and lifts what is close, and the
    same doctor seen on two sites is one entry (the one with more reviews). ``exclude`` = keys already introduced (the next-five flow)."""
    skip = set(exclude)
    best: dict = {}
    for p in providers:
        if p.key in skip:
            continue
        cur = best.get(p.key)
        if cur is None or p.rating_count > cur.rating_count:
            best[p.key] = p

    def score(p: SiteProvider) -> float:
        s = trust_score(p)
        if origin and p.lat is not None and p.lon is not None:
            s -= min(haversine_km(origin, (p.lat, p.lon)), 60.0) / 60.0 * 0.8  # up to -0.8 star for being 60 km away
        return s

    return sorted(best.values(), key=lambda p: (-score(p), -p.rating_count, p.name))


def page(ranked: Sequence[SiteProvider], number: int = 1) -> list:
    """Page ``number`` (1-based) of FIVE."""
    start = (max(1, number) - 1) * PAGE_SIZE
    return list(ranked[start:start + PAGE_SIZE])


# --- reading ------------------------------------------------------------------------------------------------------------------------------------
_cache: dict = {}
_areas: dict = {}  # R-120 am.2: listing url -> (read at, {area title: href}) - Paziresh24's own «محله و خیابان» filter
_lock = threading.Lock()
_pace_lock = threading.Lock()
_last_live_fetch = [0.0]


def readers_enabled() -> bool:
    return (os.getenv(ENABLED_ENV) or "").strip().lower() in {"1", "true", "yes", "on"}


def _pace_live_fetch(deadline: Optional[float] = None) -> bool:
    """At least ``MIN_GAP_SECONDS`` between two LIVE page requests of this process (cache hits never wait). False = the caller's deadline would
    pass before this request could start: it is skipped, so work whose caller already gave up never uses a pacing slot (Codex P2, PR 220)."""
    with _pace_lock:
        now = time.time()
        wait = _last_live_fetch[0] + MIN_GAP_SECONDS - now
        if deadline is not None and now + max(wait, 0.0) >= deadline:
            return False
        if wait > 0:
            time.sleep(wait)
        _last_live_fetch[0] = time.time()
        return True


def parse_p24_areas(raw: bytes) -> dict:
    """{area title: href} of a Paziresh24 listing's own neighbourhood filter (``filters[name=area]``), {} when the page has none."""
    data = _next_data(raw)

    def walk(node: Any) -> Optional[list]:
        if isinstance(node, dict):
            if isinstance(node.get("filters"), list):
                return node["filters"]
            for value in node.values():
                got = walk(value)
                if got:
                    return got
        elif isinstance(node, list):
            for value in node:
                got = walk(value)
                if got:
                    return got
        return None

    out: dict = {}
    try:
        for flt in walk(data) or []:
            if isinstance(flt, dict) and flt.get("name") == "area":
                for item in flt.get("items") or []:
                    title, href = _clean(item.get("title"), 80), str(item.get("href") or "")
                    if title and href.startswith("/s/"):
                        out[title] = href
    except Exception:  # noqa: BLE001
        return {}
    return out


def _read_one(site: str, url: str, fetch: Callable[[str], Any], deadline: Optional[float] = None) -> tuple:
    started = time.time()
    with _lock:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
            return site, hit[1], hit[2], {"ok": True, "reason": "cache", "count": len(hit[1]), "seconds": 0.0}
    try:
        if not _pace_live_fetch(deadline):
            return site, [], [], {"ok": False, "reason": "deadline", "count": 0, "seconds": round(time.time() - started, 2)}
        fr = fetch(url)
        if not getattr(fr, "ok", False):
            return site, [], [], {"ok": False, "reason": getattr(fr, "reason", "") or "unreadable", "count": 0, "seconds": round(time.time() - started, 2)}
        if site == SITE_DOCTORETO:
            items, nearby = parse_doctoreto(fr.body)
        else:
            items, nearby = parse_paziresh24(fr.body), []
            found_areas = parse_p24_areas(fr.body)
            if found_areas:
                with _lock:
                    if len(_areas) > 128:
                        _areas.pop(next(iter(_areas)))
                    _areas[url] = (time.time(), found_areas)
        if items or nearby:  # an empty page may be a temporary/challenge page: never cache it, so the next read retries (Codex P2, PR 218)
            with _lock:
                if len(_cache) > 128:
                    _cache.pop(next(iter(_cache)))
                _cache[url] = (time.time(), items, nearby)
        return site, items, nearby, {"ok": True, "reason": "", "count": len(items), "seconds": round(time.time() - started, 2)}
    except Exception as exc:  # noqa: BLE001 - one site down never breaks the answer
        logger.info("site_reader_failed site=%s reason=%s", site, type(exc).__name__)
        return site, [], [], {"ok": False, "reason": type(exc).__name__, "count": 0, "seconds": round(time.time() - started, 2)}


def read_sites(specialty: Optional[str], city: Optional[str], *, fetch: Optional[Callable[[str], Any]] = None, page: int = 1) -> ReadReport:
    """Read the listing pages (page ``page``) of every known site for (canonical specialty, city) IN PARALLEL within one time budget."""
    report = ReadReport()
    urls = listing_urls(specialty, city, page)
    if not urls:
        return report
    fetcher = fetch or safe_fetch.fetch_page
    pool = ThreadPoolExecutor(max_workers=len(urls))
    try:
        deadline = time.time() + READ_TIMEOUT_SECONDS
        futures = [pool.submit(_read_one, site, url, fetcher, deadline) for site, url in urls]
        for (site, _url), fut in zip(urls, futures):
            try:
                _s, items, nearby, status = fut.result(timeout=max(0.1, deadline - time.time()))
            except Exception:  # noqa: BLE001
                items, nearby, status = [], [], {"ok": False, "reason": "timeout", "count": 0, "seconds": READ_TIMEOUT_SECONDS}
            report.providers.extend(items)
            report.nearby.extend(n for n in nearby if n not in report.nearby)
            report.sites[site] = status
    finally:
        pool.shutdown(wait=False)
    return report


def _squash(text: Any) -> str:
    return re.sub(r"[\s‌‎‏\-_.,،]+", "", str(text or "")).lower()


def _area_first(ranked: Sequence[SiteProvider], area: Optional[str]) -> list:
    """Providers whose address names the user's neighbourhood come first (the credibility order is kept inside each group)."""
    key = _squash(area)
    if not key:
        return list(ranked)
    near = [p for p in ranked if key in _squash(p.address)]
    return near + [p for p in ranked if p not in near]


_PROFILE_PATHS = {SITE_P24: re.compile(r"^/(?:dr|doctor)/[^/?#]+/?"), SITE_DOCTORETO: re.compile(r"^/doctor/[^/?#]+")}


def encode_url(url: str) -> str:
    """The profile URL with its path percent-encoded (the live pages carry raw Persian slugs, «/dr/دکتر-الف/»): every browser, launcher and page
    reader opens the encoded form (checked on the live pages 2026-11-25: the raw form fails in the server's page reader)."""
    try:
        parsed = urlparse(url or "")
        return f"{parsed.scheme}://{parsed.netloc}{quote(parsed.path, safe='/-._~%')}" + (f"?{parsed.query}" if parsed.query else "")
    except ValueError:
        return url


def profile_url_ok(url: str) -> bool:
    """The link is the PAGE OF ONE DOCTOR on its own site (not a listing, not another host): https, the site's host, and the site's profile path."""
    try:
        parsed = urlparse(url or "")
        host = (parsed.hostname or "").lower().removeprefix("www.")
        rx = _PROFILE_PATHS.get(host)
        return parsed.scheme == "https" and bool(rx) and bool(rx.match(parsed.path or "")) and not parsed.username
    except ValueError:
        return False


def _wrong_specialty(specialty: Optional[str], p: SiteProvider) -> bool:
    """True when the provider's OWN text explicitly names other specialties and not the requested one (a listing can carry a neighbouring
    specialty). The first text that names any specialty decides, like ``specialty_lexicon.result_matches_specialty``. ACCURACY (Javad 2026-11-25):
    a provider whose own text names NO specialty (a degree, a fellowship, a midwife - the Mashhad gynaecology listing was 14 of 20 midwives) is
    NOT introduced as that specialist. A label the lexicon does not know never filters. Never raises."""
    try:
        from backend.app.services.i5 import specialty_lexicon as lexicon

        for text in (p.specialty, p.name):
            names = lexicon.named_specialties(re.sub(r"[،,.;:/|()\-–]+", " ", str(text or "")))
            if names:
                return specialty not in names
        return bool(lexicon.is_known(specialty))
    except Exception:  # noqa: BLE001
        return False


def _wrong_city(city: Optional[str], p: SiteProvider) -> bool:
    """True when the provider's selected clinic names ANOTHER city than the one asked (the parsers take the provider's first clinic; a doctor with
    clinics in two cities can come up on a listing of the other). A provider with no city text is kept - the listing page is for that city."""
    want, have = _squash(city), _squash(p.city)
    return bool(want and have and want not in have and have not in want)


_verified: dict = {}  # (profile url, listed name components) -> (checked at, "ok" | "bad")


def _fa_fold(text: Any) -> str:
    """Letters comparable across sites: Arabic Yeh/Kaf folded, the «دکتر» prefix, spaces, half-spaces and punctuation removed."""
    t = str(text or "").replace("\u064a", "\u06cc").replace("\u0643", "\u06a9").replace("\u0649", "\u06cc")
    t = re.sub(r"[\u064b-\u0652\u0640]", "", t)
    t = re.sub(r"^\s*(?:\u062f\u06a9\u062a\u0631|\u062f\u06a9\u062a\u0631\u0627)\s+", "", t)
    return re.sub(r"[\s\u200c\u200e\u200f\-_.,\u060c:;()]+", "", t).lower()


def verify_enabled() -> bool:
    return (os.getenv(VERIFY_ENV) or "true").strip().lower() not in {"0", "false", "no", "off"}


def _fetch_bounded(fetch: Callable[[str], Any], url: str, deadline: Optional[float]) -> Any:
    """``fetch(url)``, but never waiting past ``deadline`` (the page reader has its own, longer timeout; two slow pages must not spend 16 s of a 10 s
    budget - Codex P2, PR 226). None = no answer in time (the abandoned worker finishes on its own and its result is dropped)."""
    if deadline is None:
        return fetch(url)
    left = deadline - time.time()
    if left <= 0:
        return None
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(fetch, url).result(timeout=left)
    except Exception:  # noqa: BLE001 - timeout or reader error: unknown, never fatal
        return None
    finally:
        pool.shutdown(wait=False)


_TITLE_PREFIX = re.compile(r"^\s*(?:\u062f\u06a9\u062a\u0631|\u062f\u06a9\u062a\u0631\u0627|\u062e\u0627\u0646\u0645|\u0622\u0642\u0627\u06cc|\u0627\u0633\u062a\u0627\u062f)\s+")


def _page_owner(html: str) -> list:
    """The text pieces of the profile page's first <h1> (the doctor's name block: Paziresh24 = the name; Doctoreto = the name + the degree + the
    city as separate pieces). [] when the page has none (a captcha / empty shell)."""
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html or "", re.S | re.I)
    if not m:
        return []
    pieces = (" ".join(re.sub(r"&[a-z#0-9]+;", " ", x).split()) for x in re.split(r"<[^>]+>", m.group(1)))
    return [x[:120] for x in pieces if x][:12]


def _name_tokens(name: Any) -> list:
    t = _TITLE_PREFIX.sub("", str(name or "").replace("\u064a", "\u06cc").replace("\u0643", "\u06a9"))
    return [x for x in (_fa_fold(w) for w in re.split(r"\s+", t.strip())) if len(x) >= 2]


def _same_person(listed: Any, owner: Any) -> bool:
    """The page's owner is the listed doctor: every name component of the listing is a WHOLE component of the page's name, and the page adds at most
    one more (a middle name). «علی احمدی» is not «علیرضا احمدیان» - substrings do not count (Codex P2, PR 226)."""
    want, have = _name_tokens(listed), _name_tokens(owner)
    return bool(want) and set(want) <= set(have) and len(have) - len(want) <= 1


def verify_profile(p: SiteProvider, fetch: Optional[Callable[[str], Any]] = None, deadline: Optional[float] = None) -> str:
    """Does the doctor's own page open and show that doctor? ``ok`` / ``bad`` (cached 24 h) or ``unknown`` (blocked, timed out, no time left: NOT cached,
    and the doctor is then shown unchecked - the check never makes the chat worse than not checking). ``bad`` = the page is gone (404/410) or it does
    not carry the listed name."""
    url = encode_url(p.url)
    key = (url, " ".join(sorted(_name_tokens(p.name))))  # the verdict belongs to THIS listed name on THIS page (two listings can name different people)
    now = time.time()
    with _lock:
        hit = _verified.get(key)
        if hit and now - hit[0] < VERIFY_TTL_SECONDS:
            return hit[1]
    try:
        if not _pace_live_fetch(deadline):
            return "unknown"
        fr = _fetch_bounded(fetch or safe_fetch.fetch_page, url, deadline)
        if fr is None:
            return "unknown"  # the page did not answer within the remaining verification time
        if not getattr(fr, "ok", False):
            status = "bad" if str(getattr(fr, "reason", "")) in {"http_404", "http_410"} else "unknown"
        else:
            body = getattr(fr, "body", b"") or b""
            owner = _page_owner(body.decode("utf-8", "ignore") if isinstance(body, (bytes, bytearray)) else str(body))
            if not owner:
                return "unknown"  # a challenge / empty shell / unreadable page: NOT a verdict about the doctor, never cached (Codex P2, PR 226)
            status = "ok" if any(_same_person(p.name, piece) for piece in owner) else "bad"
    except Exception:  # noqa: BLE001
        return "unknown"
    if status in ("ok", "bad"):
        with _lock:
            if len(_verified) > 512:
                _verified.pop(next(iter(_verified)))
            _verified[key] = (time.time(), status)
    return status


def _qualified(providers: Sequence[SiteProvider], specialty: Optional[str], city: Optional[str]) -> list:
    """The specialty, city and link checks come BEFORE ranking and paging, so a wrong or unusable entry never takes one of the five places."""
    return [p for p in providers if p.name and profile_url_ok(p.url) and not _wrong_specialty(specialty, p) and not _wrong_city(city, p)]


TEHRAN = "تهران"
WORTH_MARGIN = 0.2  # a farther doctor is added only when his shrunk rating beats the best near one by this much
WORTH_MIN_REVIEWS = 100
NEAR_KM = 4.0  # «near»: within this distance of the neighbourhood's centre
# R-129 (Javad 2026-12-04): a specialty the user visits MANY times (physiotherapy: sessions, often with a painful body) is ordered by NEARNESS to
# home first (rating only breaks ties within the same kilometre) and carries its distance; no «worth the trip» farther doctor replaces a near one.
NEARNESS_FIRST = frozenset({"فیزیوتراپی"})


def distance_km(p: "SiteProvider", centre: Optional[tuple]) -> Optional[float]:
    """Kilometres from the user's neighbourhood centre to the provider (one decimal); None when either has no map point."""
    if not centre or p.lat is None or p.lon is None:
        return None
    return round(haversine_km(centre, (p.lat, p.lon)), 1)


def nearest_first(ranked: Sequence["SiteProvider"], centre: Optional[tuple]) -> list:
    """By distance in whole kilometres, then the patients' trust; doctors without a map point come after the located ones."""
    if not centre:
        return list(ranked)
    def key(p: "SiteProvider"):
        d = distance_km(p, centre)
        return (1, 0, -trust_score(p)) if d is None else (0, int(d), -trust_score(p))
    return sorted(ranked, key=key)


def is_tehran(city: Optional[str]) -> bool:
    return _squash(city) == _squash(TEHRAN)


def _mentions_area(p: SiteProvider, area: Optional[str]) -> bool:
    key = _squash(area)
    return bool(key) and key in _squash(p.address)


def _centre(providers: Sequence[SiteProvider]) -> Optional[tuple]:
    pts = [(p.lat, p.lon) for p in providers if p.lat is not None and p.lon is not None]
    if not pts:
        return None
    return (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))


def _area_providers(specialty: Optional[str], city: Optional[str], area: str, fetch: Optional[Callable[[str], Any]], deadline: float) -> list:
    """The doctors OF the neighbourhood (Tehran): Paziresh24's own neighbourhood page(s) («تهرانپارس غربی» …) + its text search for the
    neighbourhood, keeping only addresses that name it. Fail-open: []."""
    try:
        slug = city_slug(city)
        if not slug or specialty not in P24_SLUGS:
            return []
        base = f"https://www.paziresh24.com/s/{slug}/{P24_SLUGS[specialty]}/"
        key = _squash(area)
        with _lock:
            known = dict((_areas.get(base) or (0, {}))[1])
        urls = [("https://www.paziresh24.com" + href, False) for title, href in known.items() if key and (key in _squash(title) or _squash(title) in key)][:2]
        urls.append((base + "?text=" + quote(area), True))
        fetcher = fetch or safe_fetch.fetch_page
        out: list = []
        for url, only_named in urls:
            _site, items, _nearby, _status = _read_one(SITE_P24, url, fetcher, deadline)
            out.extend(p for p in items if not only_named or _mentions_area(p, area))
        return out
    except Exception:  # noqa: BLE001
        return []


def provider_rows(specialty: Optional[str], city: Optional[str], *, area: Optional[str] = None, number: int = 1, exclude: Sequence[str] = (),
                  origin: Optional[tuple] = None, fetch: Optional[Callable[[str], Any]] = None, only_area: bool = False) -> list:
    """Page ``number`` (FIVE) of the most credible providers for (canonical specialty, city), as the SAME row dicts the web lookup returns, so the
    chat's identities, links and wording need no second path. Every row is a page of a known listing site (``trusted``), carries the patients'
    rating and count the site published, and is transient (nothing is stored). Up to ``MAX_PAGES`` listing pages are read while fewer than five
    (plus spares) qualify; each shown doctor's PROFILE PAGE is checked (opens, carries the listed name; result kept 24 h). Fail-open: any problem
    = an empty list."""
    try:
        if not listing_urls(specialty, city):
            return []
        started = time.time()
        providers: list = []
        ranked: list = []
        for pg in range(1, MAX_PAGES + 1):
            if pg > 1 and time.time() - started > READ_TOTAL_SECONDS:
                break
            report = read_sites(specialty, city, fetch=fetch, page=pg)
            if not any(v.get("ok") and v.get("count") for v in report.sites.values()):
                break  # nothing (more) to read on this page
            providers.extend(report.providers)
            ranked = rank(_qualified(providers, specialty, city), origin=origin, exclude=exclude)
            if len(ranked) >= (max(1, number) - 1) * PAGE_SIZE + PAGE_SIZE + SPARE:
                break
        worth: Optional[SiteProvider] = None
        centre: Optional[tuple] = origin
        if is_tehran(city) and area:
            # R-120 am.2 (Javad 2026-11-26): in TEHRAN the neighbourhood decides - its own doctors first, then the nearest; one clearly better
            # doctor farther away may be added with why he is worth the trip; «only my neighbourhood» = only there. Other cities: city-wide.
            # the neighbourhood's own pages PLUS every city-listing doctor whose address names it (Doctoreto included - Codex P2, PR 228)
            local = _area_providers(specialty, city, area, fetch, time.time() + READ_TIMEOUT_SECONDS) + [p for p in providers if _mentions_area(p, area)]
            near = rank(_qualified(local, specialty, city), exclude=exclude)
            near_keys = {p.key for p in near}
            city_rest = [p for p in ranked if p.key not in near_keys]
            centre = origin or _centre(near) or _centre([p for p in ranked if _mentions_area(p, area)])
            if only_area:
                ranked = near
            else:
                if centre:
                    by_distance = sorted((p for p in city_rest if p.lat is not None and p.lon is not None), key=lambda p: haversine_km(centre, (p.lat, p.lon)))
                    close = [p for p in by_distance if haversine_km(centre, (p.lat, p.lon)) <= NEAR_KM]
                    unlocated = [p for p in city_rest if p.lat is None or p.lon is None]  # no map data: still usable, after the located ones
                    ranked = near + close + [p for p in by_distance if p not in close] + unlocated
                else:
                    ranked = near + city_rest
                # «clearly better» is measured against the neighbourhood's OWN best (the nearest fill-ins are not the neighbourhood)
                best_near = max((trust_score(p) for p in (near or ranked[:PAGE_SIZE])), default=0.0)
                shown = {p.key for p in ranked[:PAGE_SIZE]}
                for p in sorted(city_rest, key=lambda x: -trust_score(x)):
                    if p.key in shown:
                        continue
                    if p.rating_count >= WORTH_MIN_REVIEWS and trust_score(p) >= best_near + WORTH_MARGIN:
                        worth = p  # the best doctor not already shown, and clearly better than the near ones
                    break
        if centre is None and area:
            centre = _centre([p for p in providers if _mentions_area(p, area)])  # other cities: the neighbourhood's own doctors give its centre
        if specialty in NEARNESS_FIRST and centre:
            ranked = nearest_first(ranked, centre)
            worth = None
        today = date.today().isoformat()
        chosen: list = []
        checking = verify_enabled()
        deadline = time.time() + VERIFY_BUDGET_SECONDS
        for p in ranked[(max(1, number) - 1) * PAGE_SIZE:]:
            if len(chosen) >= PAGE_SIZE:
                break
            # ALWAYS asked when checking is on: a profile already known to be bad (404 / another person) stays out even when time has run out;
            # ``verify_profile`` answers from its cache first and makes no live request past the deadline (Codex P2, PR 226)
            status = verify_profile(p, fetch, deadline) if checking else "unknown"
            if status != "bad":
                chosen.append((p, status))
        if worth is not None and all(worth.key != p.key for p, _ in chosen):
            status = verify_profile(worth, fetch, deadline) if checking else "unknown"
            if status != "bad":
                # R-121 / D-544 (Javad: «گفته بودم 5 تا اما صدی 6 تا معرفی کرد»): always FIVE - the clearly better farther doctor takes the fifth
                # place; the one he replaces is not «shown», so he comes with the next five
                if len(chosen) >= PAGE_SIZE:
                    chosen[PAGE_SIZE - 1] = (worth, status)
                else:
                    chosen.append((worth, status))
        from backend.app.services.i5 import page_facts as _page_facts

        rows = []
        for p, status in chosen:
            rows.append({"name": p.name, "specialty": p.specialty or specialty, "city": p.city or city, "address": p.address or None,
                         "phone": _page_facts.published_phone(p.phone) if p.phone else None,
                         "source_url": encode_url(p.url), "trusted": True, "visit_days": [], "next_turn": p.next_free or None,
                         "rating_avg": p.rating, "rating_count": p.rating_count or None, "phone_status": None, "checked_on": today,
                         "page_read": True, "why": (), "_key": p.key, "link_checked": status == "ok",
                         "worth_far": bool(worth is not None and p.key == worth.key), "distance_km": distance_km(p, centre), "from_home": origin is not None})
        return rows
    except Exception:  # noqa: BLE001 - the chat must never break because a site could not be read
        logger.info("site_reader_rows_failed")
        return []
