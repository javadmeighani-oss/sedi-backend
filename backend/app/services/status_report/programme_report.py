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
        section("programme_plan", [sedi_copy.t("report.programme.about", lang, title=card["title"], day=str(card.get("created_day") or stamp))]
                + pg.content_lines(db, user_id, lang, cards=[{**card, "status": "active"}]))
        section("programme_how", [f"{it.get('name') or ''}: {it['how']}" for it in card.get("items") or [] if it.get("how")])
        progress = []
        for key, bucket in (("report.programme.week", card.get("week") or {}), ("report.programme.month", card.get("month") or {})):
            if int(bucket.get("planned") or 0) > 0:
                progress.append(sedi_copy.t(key, lang, done=int(bucket.get("done") or 0), planned=int(bucket.get("planned") or 0), percent=int(bucket.get("percent") or 0)))
        section("programme_progress", progress)
    except Exception:  # noqa: BLE001 - a section never breaks the report
        logger.exception("[R-148] programme report skipped")
    report["state"] = "ready" if report["sections"] else "empty"
    return report
