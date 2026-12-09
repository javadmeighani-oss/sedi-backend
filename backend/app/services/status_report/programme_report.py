"""R-148 / R-110 am.1: the status-report data of ONE programme (its plan, how to do each move / meal, its own weekly and monthly progress).

Built only from the programme owner (``i8/programmes``: the stored programme + its own ledger rows) in the same shape as ``builder.build_status_report``
({kind, title, language, generated_on, state, sections:[{key,title,lines:[{id,text}]}], note}), so the app's line review and the PDF renderer need no second
path (R-005). Consent-gated like every report; ``None`` when the programme does not exist.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.status_report import builder

logger = logging.getLogger(__name__)


def build(db: Any, user_id: int, programme_id: str, language: Optional[str] = None, *, now: Optional[datetime] = None) -> Optional[dict]:
    from backend.app.services.i8 import programmes as pg

    lang = builder._lang(language)
    stamp = (now or datetime.utcnow()).date().isoformat()
    programme = pg.find(db, user_id, programme_id)
    if programme is None:
        return None
    report: dict[str, Any] = {
        "kind": "programme",
        "title": str(programme.get("title") or ""),
        "language": lang,
        "generated_on": stamp,
        "state": "no_consent",
        "sections": [],
        "note": sedi_copy.t("report.note", lang),
    }
    if not builder._has_read_consent(db, user_id):
        return report
    card = pg.view(db, user_id, programme, lang=lang)

    def section(key: str, lines: list[str]) -> None:
        lines = [ln for ln in lines if ln]
        if lines:
            report["sections"].append({"key": key, "title": sedi_copy.t(f"report.section.{key}", lang),
                                       "lines": [{"id": f"{key}-{i}", "text": text} for i, text in enumerate(lines)]})

    try:
        about = sedi_copy.t("report.programme.about", lang, title=card["title"], day=str(card.get("created_day") or stamp))
        plan = _meal_lines(db, user_id, card, lang) if card.get("domain") == "nutrition" else pg.content_lines(db, user_id, lang, cards=[{**card, "status": "active"}])
        section("programme_plan", [about] + plan)
        section("programme_how", [f"{it.get('name') or ''}: {it['how']}" for it in card.get("items") or [] if it.get("how")])
        progress = []
        for key, bucket in (("report.programme.week", card.get("week") or {}), ("report.programme.month", card.get("month") or {})):
            if int(bucket.get("planned") or 0) > 0:
                progress.append(sedi_copy.t(key, lang, done=int(bucket.get("done") or 0), planned=int(bucket.get("planned") or 0), percent=int(bucket.get("percent") or 0)))
        section("programme_progress", progress)
        section("programme_history", _history_lines(db, user_id, programme, card, lang))
    except Exception:  # noqa: BLE001 - a section never breaks the report
        logger.exception("[R-148] programme report skipped")
    report["state"] = "ready" if report["sections"] else "empty"
    return report


def _meal_lines(db: Any, user_id: int, card: dict, lang: str) -> list[str]:
    """Codex P2: the file of a meal plan is the PLAN - every meal with each food, its portion and unit (and, unless withheld, its energy), not the conversational summary."""
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import programmes as pg

    sep = "؛ " if lang in ("fa", "ar") else "; "
    withheld = pg._kcal_withheld(db, user_id, lang)
    lines = []
    for item in sorted(card.get("items") or [], key=lambda i: pg.SLOTS.index(i["slot"]) if i.get("slot") in pg.SLOTS else 9):
        foods = []
        for f in item.get("foods") or []:
            meta = fe.FOODS.get(f.get("food"))
            if not meta:
                continue
            foods.append(sedi_copy.t("report.programme.food", lang, name=fe.name(f["food"], lang), qty=f"{float(f.get('qty') or 1.0):g}",
                                     unit=sedi_copy.t(f"today.food.unit.{meta['unit']}", lang)))
        if not foods:
            continue
        at = (" (" + sedi_copy.t("programme.content.at", lang, time=item["time"]) + ")") if item.get("time") else ""
        key = "report.programme.meal.nokcal" if withheld else "report.programme.meal"
        lines.append(sedi_copy.t(key, lang, slot=sedi_copy.t(f"programme.slot.{item.get('slot')}", lang), at=at, foods=sep.join(foods), kcal=int(item.get("kcal") or 0)))
    return lines


def _history_lines(db: Any, user_id: int, programme: dict, card: dict, lang: str) -> list[str]:
    """R-168: ALL the work of the programme - a summary line, then one line per day with every step (done with minutes / energy, not done with the reason, not recorded)."""
    from backend.app.services.i8 import programmes as pg

    days = pg.history(db, user_id, programme, lang=lang)
    if not days:
        return []
    withheld = card.get("domain") == "nutrition" and pg._kcal_withheld(db, user_id, lang)
    sep = "؛ " if lang in ("fa", "ar") else "; "
    count = {"done": 0, "skipped": 0, "missed": 0}
    lines = []
    for day in days:
        parts = []
        for e in day["entries"]:
            state = e["state"]
            if state in count:
                count[state] += 1
            if state == "done":
                minutes, kcal = e.get("minutes"), None if withheld else e.get("kcal")
                detail = ""
                if minutes and kcal:
                    detail = sedi_copy.t("report.history.detail.both", lang, minutes=int(minutes), kcal=int(kcal))
                elif minutes:
                    detail = sedi_copy.t("report.history.detail.minutes", lang, minutes=int(minutes))
                elif kcal:
                    detail = sedi_copy.t("report.history.detail.kcal", lang, kcal=int(kcal))
                parts.append(sedi_copy.t("report.history.entry.done", lang, name=e["name"], detail=detail))
            elif state == "skipped":
                reason = e.get("reason") if e.get("reason") in pg.SKIP_REASONS else "other"
                parts.append(sedi_copy.t("report.history.entry.skipped", lang, name=e["name"], reason=sedi_copy.t(f"report.history.reason.{reason}", lang)))
            else:
                parts.append(sedi_copy.t(f"report.history.entry.{state}", lang, name=e["name"]))
        lines.append(sedi_copy.t("report.history.line", lang, day=day["day"], entries=sep.join(parts)))
    head = sedi_copy.t("report.history.summary", lang, first=days[0]["day"], last=days[-1]["day"], **count)
    return [head] + lines
