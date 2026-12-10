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


def _allergy_words(db: Any, user_id: int) -> list[str]:
    """The words of the allergies the user stated (consent-gated read, fail-open). «none» answers give no words."""
    try:
        from backend.app.services.i8 import plan_composer as pc

        answers, _ = pc.read_answers(db, int(user_id))
    except Exception:  # noqa: BLE001
        return []
    words: list[str] = []
    for key in ("allergies", "medical_allergies"):
        text = str(answers.get(key) or "")
        if not text.strip() or _NO_ALLERGY.match(text):
            continue
        for w in _WORD.findall(text.lower()):
            if len(w) >= 4 and not w.isdigit():
                words.append(w)
    return list(dict.fromkeys(words))[:20]


def review(db: Any, user_id: int, details: list[dict[str, str]]) -> dict[str, Any]:
    """{items: [{name, state: new|tracked}], alerts: [{kind: duplicate|allergy, name, allergy?}]} - never raises."""
    items: list[dict[str, str]] = []
    alerts: list[dict[str, str]] = []
    try:
        from backend.app.services.medication_care import pill_registry as pr

        try:
            known = pr.existing_pills(db, int(user_id))
        except Exception:  # noqa: BLE001
            known = []
        allergy_words = _allergy_words(db, user_id)
        seen: list[str] = []
        for d in details:
            name = d["name"]
            if any(pr.same_pill(name, s) for s in seen):
                alerts.append({"kind": "duplicate", "name": name})
            else:
                seen.append(name)
                items.append({"name": name, "state": "tracked" if any(pr.same_pill(name, k["name"]) for k in known) else "new"})
            hit = next((w for w in allergy_words if w in {t.lower() for t in _WORD.findall(name)}), None)
            if hit:
                alerts.append({"kind": "allergy", "name": name, "allergy": hit})
    except Exception:  # noqa: BLE001
        logger.info("prescription_review_failed")
    return {"items": items, "alerts": alerts}


def fact_line(d: dict[str, str]) -> str:
    """The picture keeps the medicine as printed: «Metformin 500 mg, twice a day»."""
    extra = ", ".join(x for x in (d.get("strength"), d.get("frequency")) if x)
    return f"{d['name']} {extra}".strip() if extra and extra not in d["name"] else d["name"]

