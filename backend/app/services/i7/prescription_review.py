"""R-171 D1b - a read prescription becomes a clear list of the user's medicines, checked against what Sedi already knows.

Deterministic, no model call, no dose or start/stop/change advice (R-014): the strength, form, frequency and duration are exactly what the document printed.
Three plain checks, each fail-open:
- a medicine listed twice in the same prescription (same identity, `pill_registry.same_pill`);
- a medicine whose NAME is the allergy the user told Sedi (direct name match only: no drug-class cross-reactivity claims of our own);
- which medicines are already among the user's reminders (`pill_registry.existing_pills`) and which are new.
The texts live in the copy catalog (R-043)."""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

MAX_DETAILS = 15
_FIELD_CHARS = 40
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_NO_ALLERGY = re.compile(r"^\W*(?:none|no|nil|nothing|ندارم|ندارد|هیچ(?:ی)?|لا\s*يوجد|لا\s*شيء|بدون)\W*$", re.I)


def _s(value: Any, n: int = _FIELD_CHARS) -> str:
    return " ".join(str(value or "").split())[:n]


def details_of(parsed: dict) -> list[dict[str, str]]:
    """[{name, strength, form, frequency, duration}] as printed; falls back to the plain names list of older readings."""
    out: list[dict[str, str]] = []
    for d in parsed.get("medication_details") or []:
        if not isinstance(d, dict) or not _s(d.get("name")):
            continue
        out.append({k: _s(d.get(k)) for k in ("name", "strength", "form", "frequency", "duration")})
    if not out:
        for m in parsed.get("medications") or []:
            if _s(m):
                out.append({"name": _s(m), "strength": "", "form": "", "frequency": "", "duration": ""})
    return out[:MAX_DETAILS]


def printed_detail(d: dict[str, str], lang: str) -> str:
    """« — 500 mg, twice a day, 30 days» (only what was printed) or an empty string."""
    parts = [d.get(k, "") for k in ("strength", "form", "frequency", "duration") if d.get(k)]
    if not parts:
        return ""
    sep = "، " if lang in ("fa", "ar") else ", "
    return " — " + sep.join(parts)


_SPLIT = re.compile(r"[,،;؛/\n]|\s+(?:and|or|و|يا|أو)\s+", re.I)


def _allergy_phrases(db: Any, user_id: int) -> list[tuple[str, frozenset]]:
    """The allergies the user stated as (phrase, its words): «Vitamin C» is ONE allergy of two words, not two allergies (consent-gated, fail-open, «none» gives none)."""
    try:
        from backend.app.services.i8 import plan_composer as pc

        answers, _ = pc.read_answers(db, int(user_id))
    except Exception:  # noqa: BLE001
        return []
    out: list[tuple[str, frozenset]] = []
    for key in ("allergies", "medical_allergies"):
        text = str(answers.get(key) or "")
        if not text.strip() or _NO_ALLERGY.match(text):
            continue
        for part in _SPLIT.split(text):
            words = frozenset(w for w in _WORD.findall(part.lower()) if not w.isdigit())
            phrase = " ".join(part.split())
            if words and len(phrase) >= 4 and (phrase, words) not in out:
                out.append((phrase[:40], words))
    return out[:20]


def _identity(d: dict[str, str]) -> str:
    """The name WITH its printed strength: «Metformin» + «500 mg» is not «Metformin 1000 mg» (pill_registry.same_pill compares strengths when both state one)."""
    name, strength = d.get("name", ""), d.get("strength", "")
    return f"{name} {strength}".strip() if strength and strength.lower() not in name.lower() else name


def review(db: Any, user_id: int, details: list[dict[str, str]]) -> dict[str, Any]:
    """{states: [new|tracked per printed row, same order], alerts: [{kind: duplicate|allergy, name, allergy?}]} - never raises."""
    states: list[str] = ["new"] * len(details)
    alerts: list[dict[str, str]] = []
    try:
        from backend.app.services.medication_care import pill_registry as pr

        try:
            known = pr.existing_pills(db, int(user_id))
        except Exception:  # noqa: BLE001
            known = []
        phrases = _allergy_phrases(db, user_id)
        seen: list[str] = []
        for i, d in enumerate(details):
            ident = _identity(d)
            if any(pr.same_pill(ident, s) for s in seen):
                alerts.append({"kind": "duplicate", "name": d["name"]})
            else:
                seen.append(ident)
            if any(pr.same_pill(ident, k["name"]) for k in known):
                states[i] = "tracked"
            name_words = {t.lower() for t in _WORD.findall(d["name"])}
            hit = next((p for p, words in phrases if words <= name_words), None)  # every word of the stated allergy is in the drug's name
            if hit:
                alerts.append({"kind": "allergy", "name": d["name"], "allergy": hit})
    except Exception:  # noqa: BLE001
        logger.info("prescription_review_failed")
    return {"states": states, "alerts": alerts}


def fact_line(d: dict[str, str]) -> str:
    """The picture keeps the medicine as printed: «Metformin 500 mg, twice a day»."""
    extra = ", ".join(x for x in (d.get("strength"), d.get("frequency")) if x)
    return f"{d['name']} {extra}".strip() if extra and extra not in d["name"] else d["name"]

