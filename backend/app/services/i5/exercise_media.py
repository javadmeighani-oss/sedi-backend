# backend.app.services.i5.exercise_media
"""R-158 am.2 (Javad 2026-12-06): the exercise MEDIA library - for every move Sedi knows by name, the pictures / videos that show it done correctly.

What it does (one owner, no parallel path):

* ``search`` - ONE guarded open-web search for the pages / videos that show a library move (the outbound query is the move's own canonical name + two lane words,
  never anything about the user);
* ``evaluate`` - Leo's automatic approval, no human step: https only, a known video / illustrated-page host, the TITLE names the move (fa / ar / en names of the
  library), the link is LIVE (the page is read through ``safe_fetch``; a video site that blocks robots is checked through its public oEmbed endpoint), and a VIDEO is
  popular enough - views + likes + comments reported by the page (or, when the page hides them, by the search result);
* ``store`` - an approved item is written to the I5 library as a ``KnowledgeUnit`` (domain ``exercise_media``, knowledge_type PROCEDURE, review_state APPROVED,
  NEVER runtime-eligible: it is a pointer served only by ``media_links``, never a statement for the model) with its provenance; a PHYSIOTHERAPY move is stored with
  ``clinical_review = PENDING`` (review_state IN_REVIEW): there is no physiotherapy approver yet, but the state exists so the clinical review can be completed later;
* ``media_links`` - the chat cards («تماشای ویدیوی آموزش در {site}»), each shown in its OWN bubble with a blue link below (R-157 / R-120 am.3 card fields);
* ``run_weekly_growth`` - the weekly automatic growth, behind its own flag (code default OFF; ON = Tier 2), per-run cap, fail-open, a report of what was added.

Nothing here is a diagnosis or a medical claim; physiotherapy cards carry a neutral «coordinate your programme with your physiotherapist» line.
Registered writer: ``know05/write_path_guard.ALLOWED_WRITER_FILES`` + ``repo_write_path_assurance.PATH_CLASSIFICATION``."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Callable, Optional, Sequence
from urllib.parse import quote, urlparse

logger = logging.getLogger(__name__)

SEARCH_FLAG = "SEDI_EXERCISE_MEDIA_ENABLED"  # search + store on demand / weekly (code default OFF; ON = Tier 2)
GROWTH_FLAG = "SEDI_EXERCISE_LIBRARY_GROWTH_ENABLED"  # the weekly automatic growth (code default OFF; ON = Tier 2)
MODEL_ENV = "SEDI_EXERCISE_MEDIA_MODEL"
MIN_SCORE_ENV = "SEDI_EXERCISE_MEDIA_MIN_SCORE"
DEFAULT_MIN_SCORE = 10_000  # views + 20 x likes + 50 x comments
PER_RUN_ENV = "SEDI_EXERCISE_MEDIA_PER_RUN"
DEFAULT_PER_RUN = 10  # moves searched per weekly run
KEEP_PER_MOVE = 2
DOMAIN = "exercise_media"
RETRIEVAL_METHOD = "exercise_media_web_search"
SOURCE_KEY_PREFIX = "exercise_media:"
KIND_VIDEO = "video"
KIND_IMAGE = "image"
CLINICAL_NOT_REQUIRED = "NOT_REQUIRED"
CLINICAL_PENDING = "PENDING"

VIDEO_HOSTS = ("youtube.com", "youtu.be", "aparat.com", "vimeo.com", "dailymotion.com")
# illustrated reference pages (a picture / diagram of the move): reputable health and physiotherapy references - these need no popularity count
IMAGE_HOSTS = ("nhs.uk", "physio-pedia.com", "orthoinfo.aaos.org", "versusarthritis.org", "acefitness.org", "mayoclinic.org", "healthline.com", "verywellfit.com")
_OEMBED = {"youtube.com": "https://www.youtube.com/oembed?format=json&url=", "youtu.be": "https://www.youtube.com/oembed?format=json&url=",
           "vimeo.com": "https://vimeo.com/api/oembed.json?url=", "dailymotion.com": "https://www.dailymotion.com/services/oembed?format=json&url="}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["results"],
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "source_url", "kind", "views", "likes", "comments"],
                "properties": {
                    "title": {"type": "string"},
                    "source_url": {"type": "string"},
                    "kind": {"type": "string", "enum": ["video", "image"]},
                    "views": {"type": ["integer", "null"]},
                    "likes": {"type": ["integer", "null"]},
                    "comments": {"type": ["integer", "null"]},
                },
            },
        }
    },
}
_INSTRUCTIONS = (
    "Search the web for pages or videos that SHOW how to perform the exercise in the query correctly: a YouTube / Aparat / Vimeo video of the exercise itself, or a "
    "health / physiotherapy reference page with a picture or diagram of it. The title must name the exercise. For a video return its public view count, like count and "
    "comment count exactly as the page shows them (null when not shown); never guess a number, never invent a link. Prefer the most viewed, clearest videos; "
    "return an empty list when nothing credible exists. Return at most 5 results."
)


def search_enabled() -> bool:
    return os.getenv(SEARCH_FLAG, "").strip().lower() in {"1", "true", "yes", "on"}


def growth_enabled() -> bool:
    return os.getenv(GROWTH_FLAG, "").strip().lower() in {"1", "true", "yes", "on"}


def _min_score() -> int:
    try:
        return max(1, int(os.getenv(MIN_SCORE_ENV, "") or DEFAULT_MIN_SCORE))
    except ValueError:
        return DEFAULT_MIN_SCORE


def _host(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _host_in(host: str, domains: Sequence[str]) -> Optional[str]:
    for d in domains:
        if host == d or host.endswith("." + d):
            return d
    return None


def kind_of(url: str) -> Optional[str]:
    host = _host(url)
    if _host_in(host, VIDEO_HOSTS):
        return KIND_VIDEO
    if _host_in(host, IMAGE_HOSTS):
        return KIND_IMAGE
    return None


# ---- the move's names / popularity -----------------------------------------------------------------------------------------------------------------
def _fold(text: Any) -> str:
    from backend.app.services.i8 import move_library as ml

    return ml._fold(str(text or ""))


def names_of(move_id: str) -> list:
    """Every name the library has for a move (fa / ar / en, with and without the bracket part), folded, not shorter than 4 letters."""
    from backend.app import sedi_copy

    out: list = []
    for lang in ("fa", "ar", "en"):
        full = sedi_copy.t(f"move.{move_id}.name", lang)
        parts = [full, re.sub(r"\s*\(.*?\)", "", full)] + re.findall(r"\((.*?)\)", full)
        out += [_fold(p) for p in parts if len(p.strip()) >= 4]
    out.append(_fold(move_id.replace("_", " ")))
    return list(dict.fromkeys(n for n in out if n))


def title_matches(title: Any, move_id: str) -> bool:
    t = _fold(title)
    if not t:
        return False
    return any(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", t) for n in names_of(move_id))


def _count(raw: Any) -> Optional[int]:
    text = str(raw or "").translate(_DIGITS).replace(",", "").replace("٬", "").replace(" ", "")
    return int(text) if text.isdigit() else None


_POP_PATTERNS = {
    "views": (r'"viewCount"\s*:\s*"?(\d[\d,]*)', r'itemprop="interactionCount"\s+content="(\d+)"', r'interactionStatistic.{0,160}?"userInteractionCount"\s*:\s*"?(\d+)',
              r'([\d,٬.۰-۹]+)\s*(?:بازدید|views)'),
    "likes": (r'"likeCount"\s*:\s*"?(\d[\d,]*)', r'([\d,٬.۰-۹]+)\s*(?:پسند|likes)'),
    "comments": (r'"commentCount"\s*:\s*"?(\d[\d,]*)', r'([\d,٬.۰-۹]+)\s*(?:دیدگاه|نظر|comments)'),
}


def parse_popularity(html: Any) -> dict:
    """The counts a video page itself reports (schema.org / player JSON / visible words); {} when the page hides them."""
    text = str(html or "")
    out: dict = {}
    for key, patterns in _POP_PATTERNS.items():
        for pat in patterns:
            m = re.search(pat, text, re.I | re.S)
            n = _count(m.group(1)) if m else None
            if n:
                out[key] = n
                break
    return out


def score(stats: dict) -> int:
    return int(stats.get("views") or 0) + 20 * int(stats.get("likes") or 0) + 50 * int(stats.get("comments") or 0)


def _page_title(html: str) -> str:
    m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I) or re.search(r"<title[^>]*>([^<]+)", html, re.I)
    return " ".join((m.group(1) if m else "").split())


# ---- the automatic approval ------------------------------------------------------------------------------------------------------------------------
def _reject(reason: str) -> dict:
    return {"ok": False, "reason": reason}


def evaluate(cand: dict, move_id: str, fetch: Optional[Callable[[str], Any]] = None) -> dict:
    """Leo's approval of ONE search result for a move. Never raises. ``{"ok": True, ...verified fields}`` or ``{"ok": False, "reason": ...}``."""
    try:
        from backend.app.services.i5 import provider_links as pl
        from backend.app.services.i5 import safe_fetch

        url = pl.safe_url(cand.get("source_url"))
        kind = kind_of(url) if url else None
        if not url or not kind:
            return _reject("host")
        title = " ".join(str(cand.get("title") or "").split())[:200]
        stats = {k: _count(cand.get(k)) for k in ("views", "likes", "comments")}
        stats = {k: v for k, v in stats.items() if v}
        get = fetch or safe_fetch.fetch_page
        page = None
        try:
            page = get(url)
        except Exception:  # noqa: BLE001
            page = None
        live, page_title, pop_source = False, "", "search_reported"
        if page is not None and getattr(page, "ok", False):
            html = bytes(getattr(page, "body", b"") or b"").decode("utf-8", "replace")
            live, page_title = True, _page_title(html)
            seen = parse_popularity(html)
            if seen:
                stats, pop_source = seen, "page"
        elif kind == KIND_VIDEO:  # the video site refuses robots: its public oEmbed answer proves the link is live and gives the real title
            endpoint = _OEMBED.get(_host_in(_host(url), VIDEO_HOSTS) or "")
            if endpoint:
                try:
                    o = get(endpoint + quote(url, safe=""))
                    if o is not None and getattr(o, "ok", False):
                        data = json.loads(bytes(getattr(o, "body", b"") or b"").decode("utf-8", "replace") or "{}")
                        live, page_title = bool(data.get("title")), str(data.get("title") or "")
                except Exception:  # noqa: BLE001
                    live = False
        if not live:
            return _reject("unreachable")
        if not title_matches(title, move_id) or (page_title and not title_matches(page_title, move_id)):  # the result AND the page itself name the move
            return _reject("title")
        total = score(stats)
        if kind == KIND_VIDEO and total < _min_score():
            return _reject("popularity")
        return {"ok": True, "url": url, "kind": kind, "site": _host(url), "title": title, "page_title": page_title[:200], "views": stats.get("views"),
                "likes": stats.get("likes"), "comments": stats.get("comments"), "score": total, "popularity_source": pop_source, "move_id": move_id}
    except Exception:  # noqa: BLE001
        logger.info("exercise_media_evaluate_failed")
        return _reject("error")


# ---- the search ------------------------------------------------------------------------------------------------------------------------------------
def query_for(move_id: str) -> str:
    from backend.app.services.i5 import health_research as hr

    return f"{hr.sedi_copy_en_name(move_id)} exercise how to do it correctly video demonstration"[:120]


def _call(query: str, client: Any = None) -> list:
    if client is None:
        from openai import OpenAI

        client = OpenAI()
    from backend.app.services.i5 import public_web_lookup as pwl

    resp = client.responses.create(
        model=os.getenv(MODEL_ENV, os.getenv(pwl.MODEL_ENV, pwl.DEFAULT_MODEL)),
        tools=[{"type": "web_search"}],
        instructions=_INSTRUCTIONS,
        input=query,
        text={"format": {"type": "json_schema", "name": "exercise_media", "schema": _SCHEMA, "strict": True}},
    )
    data = json.loads(getattr(resp, "output_text", "") or "{}")
    return [r for r in (data.get("results") or []) if isinstance(r, dict)]


def search(move_id: str, client: Any = None) -> list:
    """The raw candidates of ONE guarded search ([] on any failure / when the search flag is off)."""
    if not search_enabled():
        return []
    try:
        return _call(query_for(move_id), client)
    except Exception:  # noqa: BLE001
        return []


# ---- the library -----------------------------------------------------------------------------------------------------------------------------------
def _dedupe_key(move_id: str, url: str) -> str:
    return hashlib.sha256(f"r158:media:{move_id}|{url.split('#')[0]}".encode("utf-8")).hexdigest()


def clinical_state(move_id: str) -> str:
    from backend.app.services.i8 import move_library as ml

    return CLINICAL_PENDING if ml.CATEGORY.get(move_id) == "physio" else CLINICAL_NOT_REQUIRED


def stored_count(db: Any, move_id: str) -> int:
    from backend.app import models

    return db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.domain == DOMAIN, models.KnowledgeUnit.topic_taxonomy == f"exercise_media/{move_id}").count()


def store(db: Any, verdict: dict) -> bool:
    """Write one approved item to the library. True = a NEW unit was written. Own savepoint, fail-open."""
    try:
        if db is None or not verdict or not verdict.get("ok"):
            return False
        from backend.app import models
        from backend.app.services.i5.enums import (ConflictState, EvidenceStrength, FreshnessState, KnowledgeType, KnowledgeUnitRuntimeEligibility,
                                                   MedicalSafetyState, PublicationState, ReviewState)
        from backend.app.services.i5.know01.registry_service import ensure_gsp

        move_id, url, host = verdict["move_id"], verdict["url"], verdict["site"]
        dedupe = _dedupe_key(move_id, url)
        if db.query(models.KnowledgeUnit).filter_by(deduplication_key=dedupe).first() is not None:
            return False
        clinical = clinical_state(move_id)
        statement = f"{move_id}: {verdict.get('title') or ''} ({host})"[:400]
        digest = hashlib.sha256(statement.encode("utf-8")).hexdigest()
        with db.begin_nested():
            source = ensure_gsp(db, canonical_key=f"{SOURCE_KEY_PREFIX}{host}", locator=f"https://{host}/")
            ku = models.KnowledgeUnit(
                canonical_unit_id=dedupe[:32], immutable_version_id="v1", domain=DOMAIN, topic_taxonomy=f"exercise_media/{move_id}"[:256],
                disease_or_health_condition=move_id[:256], language="en", knowledge_type=KnowledgeType.PROCEDURE.value, normalized_statement=statement,
                evidence_strength=EvidenceStrength.UNKNOWN.value, medical_safety_state=MedicalSafetyState.UNKNOWN.value, conflict_state=ConflictState.NONE.value,
                freshness_state=FreshnessState.CURRENT.value,
                review_state=(ReviewState.IN_REVIEW if clinical == CLINICAL_PENDING else ReviewState.APPROVED).value,
                publication_state=PublicationState.PUBLISHED.value,
                runtime_eligibility=KnowledgeUnitRuntimeEligibility.NOT_ELIGIBLE.value,  # a pointer to a video / picture, never a statement for the model
                provenance_complete=False, canonical_hash=digest, deduplication_key=dedupe, hash_algorithm="SHA-256", canonicalization_version="v1",
            )
            db.add(ku)
            db.flush()
            db.add(models.KnowledgeProvenance(
                knowledge_unit_id=ku.id, source_profile_id=source.id, source_document_id=url[:128], source_version_id=datetime.utcnow().date().isoformat(),
                retrieval_method=RETRIEVAL_METHOD, access_route="PUBLIC_WEB_SEARCH", content_hash=digest, extraction_process="exercise_media_evaluate_v1",
                normalization_process="exercise_media_store_v1",
                attribution_data=json.dumps({
                    "kind": verdict["kind"], "url": url, "site": host, "title": verdict.get("title"), "move_id": move_id, "views": verdict.get("views"),
                    "likes": verdict.get("likes"), "comments": verdict.get("comments"), "score": verdict.get("score"), "popularity_source": verdict.get("popularity_source"),
                    "checked_at": datetime.utcnow().date().isoformat(), "verification": "AUTO_LIVE_TITLE_POPULARITY_V1", "clinical_review": clinical,
                }, sort_keys=True, ensure_ascii=False),
            ))
        return True
    except Exception:  # noqa: BLE001
        logger.warning("exercise_media_store_failed", exc_info=True)
        return False


def _stored_items(db: Any, move_id: str) -> list:
    from backend.app import models

    rows = (db.query(models.KnowledgeProvenance)
            .join(models.KnowledgeUnit, models.KnowledgeUnit.id == models.KnowledgeProvenance.knowledge_unit_id)
            .filter(models.KnowledgeUnit.domain == DOMAIN, models.KnowledgeUnit.topic_taxonomy == f"exercise_media/{move_id}",
                    models.KnowledgeUnit.publication_state == "PUBLISHED", models.KnowledgeUnit.review_state.in_(("APPROVED", "IN_REVIEW")))
            .all())
    out: list = []
    for r in rows:
        try:
            data = json.loads(r.attribution_data or "{}")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("url"):
            out.append(data)
    out.sort(key=lambda d: (d.get("kind") != KIND_VIDEO, -int(d.get("score") or 0)))  # videos first, the most popular first
    return out


def media_links(db: Any, move_ids: Sequence[str], language: Optional[str], limit: int = 3) -> list:
    """The chat cards for the moves just explained: each item its OWN bubble (title, site, short note) with a blue link below (R-157 card fields)."""
    try:
        if db is None or not move_ids:
            return []
        from backend.app import sedi_copy
        from backend.app.services.i5 import provider_links as pl
        from backend.app.services.i8 import move_library as ml

        lang = language if language in ("fa", "ar", "en") else "en"
        out: list = []
        per_move = 1 if len(move_ids) > 1 else KEEP_PER_MOVE
        for move_id in move_ids:
            added = 0
            for data in _stored_items(db, move_id):
                if added >= per_move:
                    break
                site = pl.site_name(str(data["url"]), lang)
                label = sedi_copy.t("exercise_media.link." + str(data.get("kind") or KIND_VIDEO), lang, site=site)
                item = pl.link(label, str(data["url"]), str(data.get("kind") or KIND_VIDEO))
                if not item or any(o["url"] == item["url"] for o in out):
                    continue
                item["title"] = " ".join(str(data.get("title") or "").split())[:120] or sedi_copy.t(f"move.{move_id}.name", lang)
                item["location"] = f"{sedi_copy.t(f'move.{move_id}.name', lang)} — {site}"
                if ml.CATEGORY.get(move_id) == "physio":
                    item["note"] = sedi_copy.t("exercise_media.physio.note", lang)
                item["link_text"] = label
                item["index"] = len(out) + 1
                out.append(item)
                added += 1
                if len(out) >= limit:
                    return out
        return out
    except Exception:  # noqa: BLE001 - media is an extra; the answer is never blocked
        logger.info("exercise_media_links_failed")
        return []


# ---- the weekly automatic growth -------------------------------------------------------------------------------------------------------------------
def _per_run() -> int:
    try:
        return max(1, int(os.getenv(PER_RUN_ENV, "") or DEFAULT_PER_RUN))
    except ValueError:
        return DEFAULT_PER_RUN


def run_weekly_growth(db: Any, client: Any = None, fetch: Optional[Callable[[str], Any]] = None, move_ids: Optional[Sequence[str]] = None) -> dict:
    """The weekly growth: the moves with the fewest media items (physiotherapy first - the most important) are searched, every result evaluated, approved items stored.
    Returns the report ``{"searched", "found", "stored", "rejected": {reason: n}, "moves": [...]}``. Never raises; nothing happens while a flag is off."""
    report: dict = {"searched": 0, "found": 0, "stored": 0, "rejected": {}, "moves": []}
    try:
        if db is None or not (search_enabled() and growth_enabled()):
            return report
        from backend.app.services.i8 import move_library as ml

        pool = list(move_ids) if move_ids else list(ml.MOVES)
        week = datetime.utcnow().strftime("%G-%V")
        # fewest items first, physiotherapy first; ties rotate WEEK BY WEEK (Codex P2, PR 272) so moves whose search found nothing never block the rest of the library
        pool.sort(key=lambda m: (stored_count(db, m), ml.CATEGORY.get(m) != "physio", hashlib.sha256(f"{week}|{m}".encode()).hexdigest()))
        for move_id in pool[:_per_run()]:
            report["searched"] += 1
            kept = 0
            for cand in search(move_id, client):
                verdict = evaluate(cand, move_id, fetch)
                report["found"] += 1
                if not verdict.get("ok"):
                    report["rejected"][verdict["reason"]] = report["rejected"].get(verdict["reason"], 0) + 1
                    continue
                if store(db, verdict):
                    report["stored"] += 1
                    kept += 1
                if stored_count(db, move_id) >= KEEP_PER_MOVE + 1:
                    break
            report["moves"].append({"move": move_id, "stored": kept})
        logger.info("exercise_media_growth %s", json.dumps({k: v for k, v in report.items() if k != "moves"}, sort_keys=True))
    except Exception:  # noqa: BLE001
        logger.warning("exercise_media_growth_failed", exc_info=True)
    return report


def maybe_run_weekly_growth(db: Any) -> Optional[dict]:
    """Weekly-tick hook: only with BOTH flags on; own savepoint; never breaks the weekly run."""
    if db is None or not (search_enabled() and growth_enabled()):
        return None
    nested = None
    try:
        begin = getattr(db, "begin_nested", None)
        nested = begin() if callable(begin) else None
        report = run_weekly_growth(db)
        if nested is not None:
            nested.commit()
        return report
    except Exception:  # noqa: BLE001
        if nested is not None:
            try:
                nested.rollback()
            except Exception:  # noqa: BLE001
                pass
        return None
