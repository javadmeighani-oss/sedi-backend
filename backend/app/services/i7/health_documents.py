"""R-074 step 4 - the user's lab results and prescriptions become part of the OVERALL HEALTH PICTURE (existing owners, no new table).

Flow (the pipeline in `attachments.py` stays the entry): upload -> vision reading -> THIS module adds a deterministic, plain-words
analysis (what the document itself marks out of range, how a value moved against the user's earlier confirmed documents) ->
the user confirms -> the facts are written to I6 (`medical.lab_results`, `medical.prescribed_medications`, read back into chat
context through HealthContextAdapter) and the life-event timeline (I7) as before.

Boundaries: no model call here, no diagnosis, no advice, no drug change; «out of range» is only what the document printed; a
trend is only arithmetic on the user's own documents. Everything is consent-gated (I6 write), bounded and fail-open.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app import models, sedi_copy
from backend.app.services.i7 import document_domains as dd
from backend.app.services.i7 import prescription_review as rv

logger = logging.getLogger(__name__)

MAX_LAB_FACT_ITEMS = 20
MAX_MEDS = 15
MAX_IMAGING = 6
MAX_TREND_LINES = 6
MAX_FLAG_LINES = 8
_PREV_DOCS = 12
_SAME_BAND = 0.03  # within 3 % = "about the same"

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_TO_ASCII = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬", "01234567890123456789.,")
_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _lang(language: Optional[str]) -> str:
    return language if language in ("fa", "ar", "en") else "en"


def _show(text: Any, lang: str) -> str:
    s = str(text)
    return s.translate(_FA_DIGITS) if lang in ("fa", "ar") else s


def _num(value: Any) -> Optional[float]:
    m = _NUM.search(str(value or "").translate(_TO_ASCII))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", "."))
    except ValueError:
        return None


def _norm(name: Any) -> str:
    return re.sub(r"[\s‌\-_/().,:;]+", " ", str(name or "").lower()).strip()


def _unit_key(unit: Any) -> str:
    return re.sub(r"[\s.‌]+", "", str(unit or "").lower())


def _by_date_desc(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Newest REPORT date first (Codex P2): a backdated report confirmed later never overwrites a newer result."""
    return sorted(docs, key=lambda d: str(d.get("date") or ""), reverse=True)


def _previous_docs(db: Session, user_id: int, exclude_id: Optional[int]) -> list[dict[str, Any]]:
    """Earlier CONFIRMED documents of the user, newest first: [{date, type, findings, medications}]."""
    q = (
        db.query(models.UserAttachment)
        .filter(models.UserAttachment.user_id == user_id, models.UserAttachment.status == "confirmed")
        .order_by(models.UserAttachment.id.desc())
        .limit(_PREV_DOCS + 1)
    )
    out: list[dict[str, Any]] = []
    for row in q.all():
        if exclude_id is not None and int(row.id) == int(exclude_id):
            continue
        try:
            data = json.loads(row.extracted_json) if row.extracted_json else {}
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        out.append(
            {
                "date": data.get("date") or (row.processed_at.date().isoformat() if row.processed_at else ""),
                "type": data.get("document_type"),
                "findings": [f for f in (data.get("findings") or []) if isinstance(f, dict)],
                "medications": [str(m) for m in (data.get("medications") or []) if str(m).strip()],
                "modality": str(data.get("modality") or ""),
                "impression": str(data.get("impression") or ""),
                "summary": str(data.get("summary") or ""),
                "details": [d for d in (data.get("medication_details") or []) if isinstance(d, dict)],
                "package": data.get("package") if isinstance(data.get("package"), dict) else {},
            }
        )
    return _by_date_desc(out)[:_PREV_DOCS]


def _trends(current: list[dict[str, Any]], previous: list[dict[str, Any]], current_date: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in current:
        cur = _num(f.get("value"))
        name = _norm(f.get("name"))
        if cur is None or not name:
            continue
        for doc in previous:
            if current_date and doc.get("date") and str(doc["date"]) > current_date:
                continue  # only EARLIER documents are a 'before'
            # Codex P2: values are compared only when the unit matches (mg/dL vs mmol/L are different scales)
            hit = next(
                (
                    p
                    for p in doc["findings"]
                    if _norm(p.get("name")) == name
                    and _num(p.get("value")) is not None
                    and _unit_key(p.get("unit")) == _unit_key(f.get("unit"))
                ),
                None,
            )
            if hit is None:
                continue
            prev = _num(hit.get("value"))
            direction = "same"
            if prev and abs(cur - prev) / abs(prev) >= _SAME_BAND:
                direction = "up" if cur > prev else "down"
            elif prev == 0 and cur != 0:
                direction = "up" if cur > 0 else "down"
            out.append(
                {
                    "name": str(f.get("name")),
                    "unit": str(f.get("unit") or ""),
                    "prev": str(hit.get("value")),
                    "cur": str(f.get("value")),
                    "date": str(doc["date"] or ""),
                    "direction": direction,
                }
            )
            break
        if len(out) >= MAX_TREND_LINES:
            break
    return out


def _what(finding: dict[str, Any], lang: str) -> dict[str, str]:
    test_id = dd.match_test(finding.get("name"))
    return {"test": test_id, "what": sedi_copy.t(f"doc.test.{test_id}", lang)} if test_id else {}


def _pack_payload(package: dict[str, Any], lang: str, db: Any = None, user_id: Optional[int] = None) -> dict[str, str]:
    """R-172: what the app shows for a photographed medicine pack: the name, the printed facts, one short introduction (drug_brief: name-only web lookup,
    two-source rule, fail-open) - never a dose, never an instruction."""
    t = sedi_copy.t
    brand = " ".join(str(package.get("brand") or "").split())
    generic = " ".join(str(package.get("generic") or "").split())
    name = brand or generic
    sep = "؛ " if lang in ("fa", "ar") else "; "
    parts = []
    for key in ("generic", "strength", "form", "maker"):
        val = " ".join(str(package.get(key) or "").split())
        if val and not (key == "generic" and val.lower() == name.lower()):
            parts.append(f"{t('doc.pack.' + key, lang)}: {val}")
    intro = t("doc.analysis.pack.intro_none", lang)
    try:
        from backend.app.services.medication_care import drug_brief

        brief = drug_brief.lookup(generic or brand, lang)
        if (brief is None or not brief.recognized) and generic and brand:
            brief = drug_brief.lookup(brand, lang)  # R-174: the brand name is a second chance when the active ingredient alone was not found
        if brief is not None and brief.recognized:
            intro = t("medpack.intro.line", lang, name=name, summary=brief.summary)  # R-174 (Javad): the pages are NOT shown here
            if db is not None and user_id:
                from backend.app.services.medication_care import medicine_answer

                medicine_answer.remember_sources(db, user_id, name, brief.urls)  # kept for «how do you know?»
    except Exception:  # noqa: BLE001 - the introduction is optional; the card never breaks
        pass
    return {"name": name, "generic": generic, "strength": str(package.get("strength") or ""), "form": str(package.get("form") or ""),
            "maker": str(package.get("maker") or ""), "facts": sep.join(parts), "intro": intro, "question": t("doc.analysis.pack.ask", lang)}


def analyse(db: Session, user_id: int, parsed: dict[str, Any], *, attachment_id: Optional[int], language: str, confirmed: bool) -> dict[str, Any]:
    """Deterministic plain-words analysis of one read document (never raises past the caller's guard)."""
    lang = _lang(language)
    doc_type = str(parsed.get("document_type") or "other")
    findings = [f for f in (parsed.get("findings") or []) if isinstance(f, dict)]
    meds = [str(m) for m in (parsed.get("medications") or []) if str(m).strip()]
    lines: list[str] = []
    flagged: list[dict[str, str]] = []
    trends: list[dict[str, Any]] = []
    domain_counts: dict[str, int] = {}
    rx: dict[str, Any] = {"states": [], "alerts": []}
    details: list[dict[str, str]] = []
    head_line = ""  # R-171 D2: the app draws the lab result as a card (head + rows + trends + notes) from these structured parts
    note_lines: list[str] = []
    modality: Optional[str] = None
    pack_out: dict[str, Any] = {}
    t = sedi_copy.t

    if doc_type == "lab_result" and findings:
        flagged = [f for f in findings if f.get("flag") in ("low", "high")][:MAX_FLAG_LINES]
        n = len(findings)
        if flagged:
            lines.append(t("doc.analysis.lab.head", lang, n=_show(n, lang), k=_show(len(flagged), lang)))
            head_line = lines[-1]
            for f in flagged:
                test_id = dd.match_test(f.get("name"))  # R-171 D1: what the test is about (known tests only; an unknown name keeps the plain line)
                domain = dd.domain_of(test_id)
                if domain:
                    domain_counts[domain] = domain_counts.get(domain, 0) + 1
                lines.append(
                    t(
                        "doc.analysis.lab.flag_line_what" if test_id else "doc.analysis.lab.flag_line",
                        lang,
                        name=str(f.get("name")),
                        value=_show(f.get("value"), lang),
                        unit=str(f.get("unit") or ""),
                        dir=t(f"doc.analysis.dir.{f.get('flag')}", lang),
                        **({"what": t(f"doc.test.{test_id}", lang)} if test_id else {}),
                    ).replace("  ", " ")
                )
            if domain_counts:
                groups = ("، " if lang in ("fa", "ar") else ", ").join(
                    f"{t('doc.domain.' + d, lang)} ({_show(c, lang)})" for d, c in domain_counts.items()
                )
                lines.append(t("doc.analysis.lab.groups", lang, groups=groups))
                note_lines.append(lines[-1])
        else:
            lines.append(t("doc.analysis.lab.none_flagged", lang, n=_show(n, lang)))
            head_line = lines[-1]
        trends = _trends(findings, _previous_docs(db, user_id, attachment_id), str(parsed.get("date") or ""))
        for tr in trends:
            lines.append(
                t(
                    "doc.analysis.lab.trend_line",
                    lang,
                    name=tr["name"],
                    prev=_show(tr["prev"], lang),
                    cur=_show(tr["cur"], lang),
                    unit=tr["unit"],
                    dir=t(f"doc.analysis.trend.{tr['direction']}", lang),
                    date=_show(tr["date"], lang),
                ).replace("  ", " ")
            )
        if flagged:
            lines.append(t("doc.analysis.lab.see_doctor", lang))
            note_lines.append(lines[-1])
        lines.append(t("doc.analysis.lab.saved" if confirmed else "doc.analysis.lab.saved_pending", lang))
        note_lines.append(lines[-1])
        if flagged and confirmed:
            try:
                from backend.app.services.i7 import lab_why  # R-178 am.1: each out-of-range value becomes a dated episode + ONE question about the why (food / sleep / medicines / before)

                if lab_why.open(db, user_id, flagged, lang, doc_date=parsed.get("date"), doc_id=attachment_id):
                    lines.append(t("doc.analysis.lab.ask_why", lang))
                    note_lines.append(lines[-1])
            except Exception:  # noqa: BLE001
                logger.info("lab_why_open_skipped")
    elif doc_type == "medicine_package" and isinstance(parsed.get("package"), dict) and (parsed["package"].get("brand") or parsed["package"].get("generic")):
        pack = _pack_payload(parsed["package"], lang, db, user_id)  # R-172: one medicine, a short complete introduction, then ONE question about the user's purpose
        lines.append(t("doc.analysis.pack.head", lang, name=pack["name"]))
        head_line = lines[-1]
        if pack["facts"]:
            lines.append(pack["facts"])
        lines.append(pack["intro"])
        lines.append(t("doc.analysis.pack.saved" if confirmed else "doc.analysis.pack.saved_pending", lang))
        note_lines.append(lines[-1])
        lines.append(t("doc.analysis.pack.ask", lang))
        pack_out = pack
        try:
            from backend.app.services.medication_care import pack_purpose as _pp

            _pp.open_purpose(db, user_id, pack["name"], pack.get("generic", ""), f"{pack.get('strength', '')} {pack.get('form', '')}".strip())  # Codex P1, PR 290: the card's question is open, so «I take it» / «I am ill» answers it without repeating the name
        except Exception:  # noqa: BLE001
            logger.info("pack_purpose_open_failed")
        details = rv.details_of(parsed)  # the ONE medicine, like a prescription row (no checks: a pack is not a prescription)
    elif doc_type in ("imaging", "report") and dd.modality_of(parsed):
        modality = dd.modality_of(parsed)  # R-171 D1: an imaging report - what it is + the conclusion exactly as printed; no reading of our own
        lines.append(t("doc.analysis.img.head", lang, modality=t(f"doc.modality.{modality}", lang)))
        impression = " ".join(str(parsed.get("impression") or "").split())[:400]
        if impression:
            lines.append(t("doc.analysis.img.impression", lang, impression=impression))
        lines.append(t("doc.analysis.img.see_doctor", lang))
        lines.append(t("doc.analysis.img.saved" if confirmed else "doc.analysis.img.saved_pending", lang))
    elif meds:
        names = "، ".join(meds[:MAX_MEDS]) if lang in ("fa", "ar") else ", ".join(meds[:MAX_MEDS])
        lines.append(t("doc.analysis.rx", lang, n=_show(len(meds), lang), names=names))
        details = rv.details_of(parsed)  # R-171 D1b: what the document printed per medicine + the checks against what Sedi already knows
        rx = rv.review(db, user_id, details)
        if any(rv.printed_detail(d, lang) for d in details):
            for d in details:
                lines.append(t("doc.analysis.rx.line", lang, name=d["name"], detail=rv.printed_detail(d, lang)))
        for al in rx["alerts"]:
            if al["kind"] == "duplicate":
                lines.append(t("doc.analysis.rx.duplicate", lang, name=al["name"]))
            else:
                lines.append(t("doc.analysis.rx.allergy", lang, name=al["name"], allergy=al.get("allergy", "")))
            al["text"] = lines[-1]  # the app shows the same sentence in its warning row
        tracked = list(dict.fromkeys(d["name"] for d, st in zip(details, rx["states"]) if st == "tracked"))
        if tracked:
            lines.append(t("doc.analysis.rx.tracked", lang, names=("، " if lang in ("fa", "ar") else ", ").join(tracked)))
        lines.append(t("doc.analysis.rx.saved" if confirmed else "doc.analysis.rx.pending", lang))
        note_lines.append(lines[-1])
    else:
        lines.append(t("doc.analysis.other.saved" if confirmed else "doc.analysis.other", lang))

    suggestions: list[dict[str, Any]] = []
    visit = _future_date(parsed.get("next_visit_date"))
    if visit is not None:
        vtime = _clock(parsed.get("next_visit_time"))
        if not confirmed:
            key = "doc.analysis.next_visit"
        elif vtime is None:
            key = "doc.analysis.next_visit.ask_notime"  # the time was not printed: ask for it instead of guessing (Codex P2)
        elif _reminders_deliverable():
            key = "doc.analysis.next_visit.ask"
        else:
            key = "doc.analysis.next_visit.ask_noremind"  # never promise a reminder the scheduler would not send (Codex P2)
        when = visit.isoformat() + (f" {vtime}" if vtime else "")
        lines.append(t(key, lang, date=_show(visit.isoformat(), lang), when=_show(when, lang)))
        suggestions.append({"kind": "next_visit", "date": visit.isoformat(), "time": vtime or ""})
    instr = [str(i) for i in (parsed.get("instructions") or []) if str(i).strip()][:5]
    if instr:
        lines.append(t("doc.analysis.instructions", lang, items=("؛ " if lang in ("fa", "ar") else "; ").join(instr)))
    if meds:
        suggestions.append({"kind": "medication_times", "names": meds[:MAX_MEDS]})

    return {
        "suggestions": suggestions,
        "document_type": doc_type,
        "flagged": [
            {"name": str(f.get("name")), "value": str(f.get("value")), "unit": str(f.get("unit") or ""), "flag": f.get("flag"),
             **_what(f, lang)}  # R-171 D2: the structured card shows the same «what this test is about» sentence (known tests only)
            for f in flagged
        ],
        "trends": trends,
        "domains": [{"id": d, "count": c} for d, c in domain_counts.items()],
        "modality": modality or "",
        "medications": [{**d, "state": (rx["states"][i] if i < len(rx["states"]) else "")} for i, d in enumerate(details)],
        "alerts": rx["alerts"],
        "head": head_line,
        "notes": note_lines,
        "pack": pack_out,
        "text": "\n".join(lines),
    }


def _fact_line(f: dict[str, Any], date: str) -> str:
    flag = {"high": " (high)", "low": " (low)"}.get(f.get("flag"), "")
    unit = f" {f.get('unit')}" if f.get("unit") else ""
    when = f" [{date}]" if date else ""
    return f"{f.get('name')} {f.get('value')}{unit}{flag}{when}".strip()


def _sync_picture(db: Session, user_id: int, docs: list[dict[str, Any]]) -> dict[str, bool]:
    """Write (or, when nothing remains, forget) the two I6 facts from the user's confirmed documents, newest first."""
    from backend.app.services.i6.memory_writes import delete_fact, write_fact

    done = {"lab_results": False, "prescribed_medications": False, "imaging_reports": False, "medicines_shown": False}
    docs = _by_date_desc(docs)
    latest: dict[str, str] = {}
    for doc in docs:  # the first sighting of a test is its latest value
        if doc.get("type") != "lab_result":
            continue
        for f in doc["findings"]:
            key = _norm(f.get("name"))
            if key and key not in latest and len(latest) < MAX_LAB_FACT_ITEMS:
                latest[key] = _fact_line(f, str(doc.get("date") or ""))
    meds: list[str] = []
    seen: set[str] = set()  # identities (name + printed strength) taken from NEWER documents
    for doc in docs:
        if doc.get("type") == "medicine_package":
            continue  # R-172: a pack the user showed is not a prescription (its own fact below)
        entries: list[tuple[str, str]] = []  # (identity, line); one document keeps each distinct printed row (the same name twice stays twice)
        printed = [d for d in (doc.get("details") or []) if isinstance(d, dict) and str(d.get("name") or "").strip()]
        if printed:
            for d in printed:
                row = {kk: str(d.get(kk) or "") for kk in ("name", "strength", "form", "frequency", "duration")}
                entries.append((_norm(rv._identity(row)), rv.fact_line(row)))  # R-171 D1b: strength/frequency as printed
        covered = {_norm(d.get("name")) for d in printed}
        entries += [(_norm(m), m.strip()) for m in doc["medications"] if _norm(m) and _norm(m) not in covered]  # a name without a printed row (older reading)
        taken_here: set[str] = set()
        for ident, line in entries:
            if not ident or ident in seen or line in taken_here or len(meds) >= MAX_MEDS:
                continue
            taken_here.add(line)
            meds.append(line)
        seen |= {ident for ident, _ in entries if ident}
    shown: list[str] = []
    for doc in docs:  # R-172: the medicine packs the user showed Sedi (one line each: name, printed strength / form, date)
        pack = doc.get("package") if doc.get("type") == "medicine_package" else None
        if isinstance(pack, dict) and len(shown) < MAX_MEDS:
            nm = " ".join(str(pack.get("brand") or pack.get("generic") or "").split())
            if nm:
                extra = " ".join(x for x in (str(pack.get("strength") or ""), str(pack.get("form") or "")) if x)
                gen = f" ({pack.get('generic')})" if pack.get("generic") and pack.get("brand") else ""
                head = f"{nm}{gen}"
                when = f" [{doc.get('date')}]" if doc.get("date") else ""
                shown.append(f"{head}, {extra}{when}".replace("  ", " ").strip() if extra else f"{head}{when}")
    imaging: list[str] = []
    for doc in docs:  # R-171 D1: imaging reports (newest first), only what the report itself printed
        if doc.get("type") in ("imaging", "report") and len(imaging) < MAX_IMAGING:
            mid = dd.modality_of({"document_type": doc.get("type"), "modality": doc.get("modality"), "summary": doc.get("summary"), "impression": doc.get("impression")})
            if mid:
                when = f" [{doc.get('date')}]" if doc.get("date") else ""
                imp = " ".join(str(doc.get("impression") or "").split())[:160]
                imaging.append(f"{mid}{when}" + (f": {imp}" if imp else ""))
    for key, items, limit in (("lab_results", list(latest.values()), 900), ("prescribed_medications", meds, 600), ("imaging_reports", imaging, 700), ("medicines_shown", shown, 700)):
        try:
            if items:
                write_fact(db, user_id, "medical", key, "؛ ".join(items)[:limit], source="document", sensitivity_class="high")
                done[key] = True
            else:
                delete_fact(db, user_id, "medical", key, reason="document_forgotten")
        except Exception:
            db.rollback()
    return done


def record_into_picture(db: Session, user_id: int, parsed: dict[str, Any], *, attachment_id: int) -> dict[str, bool]:
    """After the user's confirmation: latest value per test + prescribed medicines go to I6 (read back into chat context)."""
    current = {
        "date": parsed.get("date") or "",
        "type": parsed.get("document_type"),
        "findings": [f for f in (parsed.get("findings") or []) if isinstance(f, dict)],
        "medications": [str(m) for m in (parsed.get("medications") or [])],
        "modality": str(parsed.get("modality") or ""),
        "impression": str(parsed.get("impression") or ""),
        "summary": str(parsed.get("summary") or ""),
        "details": [d for d in (parsed.get("medication_details") or []) if isinstance(d, dict)],
        "package": parsed.get("package") if isinstance(parsed.get("package"), dict) else {},  # R-172 (Codex P2, PR 289): the pack just confirmed reaches medicines_shown
    }
    if parsed.get("document_type") == "medicine_package" and not current["date"]:
        current["date"] = date.today().isoformat()  # a pack photo prints no date: the day it was shown orders it among the other packs
    done = _sync_picture(db, user_id, [current] + _previous_docs(db, user_id, attachment_id))
    try:  # R-153: a flagged marker in the user's own confirmed lab sheet can confirm a condition the user stated (never a diagnosis)
        from backend.app.services.care_state import conditions as _conditions

        _conditions.document_support(db, user_id, [f for f in current["findings"] if f.get("flag") in ("low", "high")])
    except Exception:
        pass
    return done


def forget_from_picture(db: Session, user_id: int) -> dict[str, bool]:
    """After a document is deleted: the picture is rebuilt from the documents that remain (or forgotten when none do)."""
    remaining = _previous_docs(db, user_id, None)
    done = _sync_picture(db, user_id, remaining)
    try:  # R-153 (Codex P2): a forgotten document no longer supports a condition
        from backend.app.services.care_state import conditions as _conditions

        _conditions.refresh_document_support(db, user_id, [f for d in remaining for f in d["findings"] if f.get("flag") in ("low", "high")])
    except Exception:
        pass
    return done


def _clock(value: Any) -> Optional[str]:
    try:
        return datetime.strptime(str(value or ""), "%H:%M").strftime("%H:%M")
    except ValueError:
        return None


def _reminders_deliverable() -> bool:
    try:
        from backend.app.services.section10.feature_flags import event_reminder_scheduler_enabled

        return bool(event_reminder_scheduler_enabled())
    except Exception:
        return False


def _future_date(value: Any) -> Optional[date]:
    try:
        d = datetime.strptime(str(value or ""), "%Y-%m-%d").date()
    except ValueError:
        return None
    return d if d >= (datetime.utcnow().date() - timedelta(days=1)) else None


def create_next_visit_event(
    db: Session, user_id: int, parsed: dict[str, Any], *, language: str, time: Optional[str] = None
) -> Optional[dict[str, Any]]:
    """The next appointment printed on a confirmed document becomes a doctor-visit event with a reminder (event owner: gate2)."""
    visit = _future_date(parsed.get("next_visit_date"))
    if visit is None:
        return None
    lang = _lang(language)
    clock = _clock(time) or _clock(parsed.get("next_visit_time"))
    hh, mm = (int(x) for x in (clock or "09:00").split(":"))
    day_start = datetime(visit.year, visit.month, visit.day)
    dup = (
        db.query(models.UserEvent)
        .filter(
            models.UserEvent.user_id == user_id,
            models.UserEvent.event_type == "doctor_visit",
            models.UserEvent.status == "scheduled",
            models.UserEvent.starts_at >= day_start,
            models.UserEvent.starts_at < day_start + timedelta(days=1),
        )
        .first()
    )
    if dup is not None:
        return {"created": False, "duplicate": True, "event_id": int(dup.id), "date": visit.isoformat()}
    from backend.app.schemas.gate2 import EventCreateIn
    from backend.app.services.gate2_data_service import create_event
    from backend.app.services.gate4.policy_prefs_bridge import resolve_validated_user_timezone

    try:
        tz = resolve_validated_user_timezone(db, user_id)
    except Exception:
        tz = None
    body = EventCreateIn(
        title=sedi_copy.t("doc.next_visit.title", lang),
        event_domain="medical",
        event_type="doctor_visit",
        starts_at=day_start.replace(hour=hh, minute=mm),
        timezone=tz,
        status="scheduled",
        importance="high",
        reminder_enabled=True,
        reminder_offsets=[60],
        source="system",
    )
    ev = create_event(db, user_id, body)
    return {
        "created": True, "duplicate": False, "event_id": ev.get("id"), "date": visit.isoformat(),
        "time": clock or "09:00", "time_assumed": clock is None, "reminder_active": _reminders_deliverable(),
    }


def previsit_checklist(db: Session, user_id: int, language: str) -> dict[str, Any]:
    """Deterministic «before the visit» list built ONLY from what the user's own picture holds (no invented values, no advice)."""
    from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

    lang = _lang(language)
    t = sedi_copy.t
    facts = {f.key: str(f.value_json) for f in list_facts_readonly_or_empty(db, user_id, domain="medical")}
    bring = [t("previsit.bring.generic", lang)]
    if facts.get("lab_results"):
        bring.insert(0, t("previsit.bring.labs", lang))
    meds = facts.get("prescribed_medications")
    if meds:
        bring.insert(0, t("previsit.bring.meds", lang, names=meds[:200]))
    ask = [t("previsit.ask.change", lang)]
    if meds:
        ask.append(t("previsit.ask.meds", lang))
    ask.append(t("previsit.ask.questions", lang))
    text = "\n".join([t("previsit.head", lang)] + ["• " + b for b in bring] + [t("previsit.say", lang)] + ["• " + a for a in ask])
    return {"bring": bring, "say": ask, "text": text}
