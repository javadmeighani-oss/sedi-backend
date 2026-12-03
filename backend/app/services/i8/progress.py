"""R-133 am.6 (Javad 2026-12-04): the CHARTS of change and progress - one read model over the user's lifelong ledger (activity energy, minutes, weight, energy level).

Everything the user ever told Sedi stays in the ledger (``interaction_events``: lifestyle_activity / lifestyle_weight / lifestyle_energy) and in I6/I7; this module only
READS it - no new table. Short ranges are daily points, long ones weekly (the payload stays small for a whole lifetime). Never raises: on any error an empty series."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.services.i8 import today as td

logger = logging.getLogger(__name__)

MIN_DAYS, MAX_DAYS, DAILY_UP_TO = 7, 3660, 92  # up to ~3 months: one point per day; beyond: one point per week (7 days ending on the bucket's last day)


def _bucket_ends(today: date, days: int) -> list[date]:
    step = 1 if days <= DAILY_UP_TO else 7
    first = today - timedelta(days=days - 1)
    ends = []
    d = first + timedelta(days=step - 1)
    while d <= today:
        ends.append(d)
        d += timedelta(days=step)
    if not ends or ends[-1] != today:
        ends.append(today)
    return ends


def series(db: Session, user_id: int, days: int = 30, *, now: Optional[datetime] = None) -> dict:
    """{days, step, points: [{day, burn_kcal, minutes, sessions, weight_kg, energy_avg}], summary: {...}} - oldest first."""
    try:
        days = max(MIN_DAYS, min(MAX_DAYS, int(days)))
        today = td._local_today(db, user_id, now)
        first = today - timedelta(days=days - 1)
        step = 1 if days <= DAILY_UP_TO else 7
        reports = td._rows(db, user_id, td.LEDGER_ACTIVITY, first, today)
        energies = td._rows(db, user_id, td.LEDGER_ENERGY, first, today)
        meals = td._rows(db, user_id, td.LEDGER_MEAL, first, today)
        weights = td.weight_history(db, user_id, first - timedelta(days=3650), today)  # the last weight BEFORE the window is the starting point
        points = []
        prev_end = first - timedelta(days=1)
        for end in _bucket_ends(today, days):
            start = prev_end + timedelta(days=1)  # buckets never overlap: the last (partial) one starts right after the previous one
            prev_end = end
            rs = [r for r in reports if start <= r["_day"] <= end]
            en = [int(e["level"]) for e in energies if start <= e["_day"] <= end and isinstance(e.get("level"), int)]
            en += [int(r[k]) for r in rs for k in ("energy_before", "energy_after") if isinstance(r.get(k), int)]
            known = [w["kg"] for w in weights if w["day"] <= end.isoformat()]
            in_bucket = [w["kg"] for w in weights if start.isoformat() <= w["day"] <= end.isoformat()]
            points.append({"day": end.isoformat(), "burn_kcal": sum(int(r.get("energy_kcal") or 0) for r in rs),
                           "minutes": sum(int(r.get("minutes") or 0) for r in rs), "sessions": len(rs),
                           "intake_kcal": sum(int(m.get("kcal") or 0) for m in meals if start <= m["_day"] <= end),
                           "weight_kg": in_bucket[-1] if in_bucket else None, "weight_known_kg": known[-1] if known else None,
                           "energy_avg": round(sum(en) / len(en), 1) if en else None})
        in_window = [w for w in weights if w["day"] >= first.isoformat()]
        start_w = next((w["kg"] for w in reversed(weights) if w["day"] < first.isoformat()), in_window[0]["kg"] if in_window else None)
        end_w = in_window[-1]["kg"] if in_window else start_w
        summary = {"burn_kcal": sum(int(r.get("energy_kcal") or 0) for r in reports), "minutes": sum(int(r.get("minutes") or 0) for r in reports),
                   "intake_kcal": sum(int(m.get("kcal") or 0) for m in meals), "logged_days": len({m["_day"] for m in meals}),
                   "active_days": len({r["_day"] for r in reports}), "sessions": len(reports),
                   "weight_start_kg": start_w, "weight_end_kg": end_w,
                   "weight_change_kg": round(end_w - start_w, 1) if (start_w is not None and end_w is not None) else None,
                   "weights_recorded": len(in_window)}
        return {"days": days, "step": step, "from": first.isoformat(), "to": today.isoformat(), "points": points, "summary": summary}
    except Exception:  # noqa: BLE001
        logger.info("progress_series_failed")
        return {"days": days if isinstance(days, int) else 30, "step": 1, "points": [], "summary": {}}
