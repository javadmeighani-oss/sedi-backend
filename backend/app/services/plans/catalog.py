"""R-138: plan catalog loaded from plans.yaml (cached); a safe built-in default is used if the file cannot be read."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

PLAN_ORDER = ("free", "plus", "pro")
_DEFAULT: Dict[str, Any] = {
    "day_timezone": "Asia/Tehran",
    "plans": {
        "free": {"name": {"fa": "رایگان", "ar": "مجاني", "en": "Free"}, "daily_limit": 3, "internal_abuse_cap": None, "price_rial": {"monthly": 0, "yearly": 0}},
        "plus": {"name": {"fa": "پلن پلاس", "ar": "خطة بلس", "en": "Plus"}, "daily_limit": 10, "internal_abuse_cap": None, "price_rial": {"monthly": None, "yearly": None}},
        "pro": {"name": {"fa": "پلن پرو", "ar": "خطة برو", "en": "Pro"}, "daily_limit": None, "internal_abuse_cap": 100, "price_rial": {"monthly": None, "yearly": None}},
    },
    "free_kinds": ["chat", "notification", "voice_message", "gadget_connect", "gadget_data"],
    "kinds": {"other_heavy": {"weight": 1}},
    "models": {"gpt-6-luna": {"in_usd_per_m": 0.10, "out_usd_per_m": 0.50}},
}


@lru_cache(maxsize=1)
def load() -> Dict[str, Any]:
    path = Path(os.environ.get("SEDI_PLANS_FILE") or Path(__file__).with_name("plans.yaml"))
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("plans"), dict) and "free" in data["plans"]:
            return data
    except Exception:  # fail-open: never break the app because of a plan file
        pass
    return _DEFAULT


def reload() -> None:
    load.cache_clear()


def plan(plan_id: str) -> Dict[str, Any]:
    plans = load()["plans"]
    return plans.get(plan_id) or plans["free"]


def normalize_plan(plan_id: Optional[str]) -> str:
    return plan_id if plan_id in load()["plans"] else "free"


def is_free_kind(kind: str) -> bool:
    return kind in load().get("free_kinds", [])


def kind_weight(kind: str) -> int:
    """Unknown kinds count as one heavy task (safe default); library kinds may be 0."""
    spec = (load().get("kinds") or {}).get(kind)
    if spec is None:
        return 1
    try:
        return max(0, int(spec.get("weight", 1)))
    except (TypeError, ValueError):
        return 1


def kind_daily_cap(plan_id: str, kind: str) -> Optional[int]:
    """R-186 am.2: a plan's own daily cap for ONE kind (None = no cap, the default for every kind)."""
    try:
        v = ((load().get("kind_daily_caps") or {}).get(kind) or {}).get(normalize_plan(plan_id))
        return None if v is None else max(0, int(v))
    except (TypeError, ValueError, AttributeError):
        return None


def capped_kinds(plan_id: str) -> list:
    """Kinds that have their own cap on this plan (they leave the shared pool)."""
    return [k for k in (load().get("kind_daily_caps") or {}) if kind_daily_cap(plan_id, k) is not None]


def session_window_min(kind: str) -> Optional[int]:
    """R-186 am.2: calls of this kind closer together than this many minutes are ONE conversation (counted once); None = every call counts."""
    try:
        v = ((load().get("kinds") or {}).get(kind) or {}).get("session_window_min")
        return None if v in (None, 0) else max(1, int(v))
    except (TypeError, ValueError, AttributeError):
        return None


def public_view(language: str = "fa") -> Dict[str, Any]:
    """What the app shows: names, limits, prices. The internal abuse cap is never exposed."""
    lang = language if language in ("fa", "ar", "en") else "fa"
    out = []
    for pid in PLAN_ORDER:
        p = plan(pid)
        out.append({
            "id": pid,
            "name": (p.get("name") or {}).get(lang) or pid,
            "daily_limit": p.get("daily_limit"),
            "unlimited": p.get("daily_limit") is None,
            "price_rial": p.get("price_rial") or {},
        })
    return {"plans": out, "free_kinds": list(load().get("free_kinds", [])), "day_timezone": load().get("day_timezone", "Asia/Tehran")}
