"""R-130 (Javad 2026-12-04, D-596..D-598): the user's PLACES - home, work - as ONE shared capability on the existing I6 memory.

A precise point (the GPS fix, 5 decimals) is kept ONLY as a consent-gated I6 fact ``social.places`` {label: {lat, lon, accuracy_m, set_at}} that the
user sets once («اینجا خانهٔ من است»), can see, replace and delete. Every search that cares about «near me» (doctors, labs, physiotherapy, later pools
and gyms) reads it through ONE accessor, ``user_origin``; nobody keeps a second copy.

Privacy contract (tested): the point is never logged, never sent to an outside service or a model - only the DISTANCE computed here is used;
the stored value renders as a plain label («خانه، محل کار») in every memory page, recap and search, so the coordinates stay out of text;
a fix worse than ``MAX_ACCURACY_M`` is refused (the user is asked to try again, e.g. near a window). Fail-open: any problem = no origin, and the
search falls back to the neighbourhood centre."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

DOMAIN, KEY = "social", "places"
LABELS = ("home", "work")
MAX_ACCURACY_M = 100.0  # Javad 2026-12-04: 100 m (indoors 50 m was rarely reachable; distances are shown in km)
_LABEL_TEXT = {"home": "خانه", "work": "محل کار"}


class PlaceError(ValueError):
    """The value of ``args[0]``: LABEL_INVALID / COORDS_INVALID / ACCURACY_LOW / CONSENT_REQUIRED."""


def _valid_point(lat: Any, lon: Any) -> bool:
    try:
        return -90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0 and not (float(lat) == 0.0 and float(lon) == 0.0)
    except (TypeError, ValueError):
        return False


def _read_all(db: Session, user_id: int) -> dict:
    """{label: {lat, lon, accuracy_m, set_at}} from I6 (read-only, consent-gated); {} when nothing / no consent / error."""
    try:
        from backend.app.services.i6.memory_writes import get_readonly_fact_or_none

        fact = get_readonly_fact_or_none(db, int(user_id), DOMAIN, KEY) if db is not None and user_id else None
        data = json.loads(fact.value_json) if fact is not None and fact.value_json else {}
        places = data.get("places") if isinstance(data, dict) else None
        if not isinstance(places, dict):
            return {}
        return {k: v for k, v in places.items() if k in LABELS and isinstance(v, dict) and _valid_point(v.get("lat"), v.get("lon"))}
    except Exception:  # noqa: BLE001
        return {}


def _store(db: Session, user_id: int, places: dict) -> None:
    from backend.app.services.i6.memory_writes import delete_fact, write_fact

    if not places:
        delete_fact(db, int(user_id), DOMAIN, KEY, reason="user_deleted", commit=True)
        return
    labels = "، ".join(_LABEL_TEXT[k] for k in LABELS if k in places)
    # «value» is what every memory page / recap / search renders: a label, never the coordinates
    write_fact(db, int(user_id), DOMAIN, KEY, {"value": labels, "places": places}, source="user_places", provenance_class="USER_STATED")


def set_place(db: Session, user_id: int, label: str, lat: Any, lon: Any, accuracy_m: Optional[float] = None, *, now: Optional[datetime] = None) -> dict:
    """Save (replace) the user's ``label`` place. Raises PlaceError; returns the public view (no coordinates): {label, set_at}."""
    if label not in LABELS:
        raise PlaceError("LABEL_INVALID")
    if not _valid_point(lat, lon):
        raise PlaceError("COORDS_INVALID")
    if accuracy_m is not None:
        try:
            if float(accuracy_m) > MAX_ACCURACY_M or float(accuracy_m) < 0:
                raise PlaceError("ACCURACY_LOW")
        except (TypeError, ValueError):
            raise PlaceError("ACCURACY_LOW")
    from backend.app.services.i6.consent_service import PERM_READ, has_permission_readonly

    if not has_permission_readonly(db, int(user_id), PERM_READ):
        raise PlaceError("CONSENT_REQUIRED")  # the merge needs what is stored; without memory.read a write would drop the other place
    moment = (now or datetime.now(timezone.utc)).isoformat()
    places = _read_all(db, user_id)
    places[label] = {"lat": round(float(lat), 5), "lon": round(float(lon), 5),
                     "accuracy_m": round(float(accuracy_m), 1) if accuracy_m is not None else None, "set_at": moment}
    try:
        _store(db, user_id, places)
    except PlaceError:
        raise
    except Exception as exc:  # noqa: BLE001 - no write consent / storage error: the caller answers, never a crash
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise PlaceError("CONSENT_REQUIRED") from exc
    return {"label": label, "set_at": moment}


def delete_place(db: Session, user_id: int, label: str) -> bool:
    """Remove one place; True when it existed."""
    if label not in LABELS:
        raise PlaceError("LABEL_INVALID")
    places = _read_all(db, user_id)
    if label not in places:
        return False
    places.pop(label)
    try:
        from backend.app.services.i6.consent_service import PERM_FORGET, has_permission_readonly

        if not has_permission_readonly(db, int(user_id), PERM_FORGET):  # Codex P2: removing a place is a «forget», whichever way it is stored
            return False
        _store(db, user_id, places)
    except Exception:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
    return True


def list_places(db: Session, user_id: int) -> list:
    """What the user may see: [{label, set_at, accuracy_m}] - the point itself is never returned over the API."""
    places = _read_all(db, user_id)
    return [{"label": k, "set_at": places[k].get("set_at"), "accuracy_m": places[k].get("accuracy_m")} for k in LABELS if k in places]


def user_origin(db: Session, user_id: Optional[int], purpose: str = "home") -> Optional[tuple]:
    """(lat, lon) a «near me» search measures from: the ``purpose`` place (home / work), work falling back to home; None when not set / no consent."""
    if not user_id:
        return None
    places = _read_all(db, int(user_id))
    for label in ((purpose,) if purpose == "home" else (purpose, "home")):
        point = places.get(label)
        if point:
            return float(point["lat"]), float(point["lon"])
    return None


def place_set_at(db: Session, user_id: Optional[int], label: str = "home") -> Optional[datetime]:
    """When the user saved (and confirmed) the ``label`` place, as a naive UTC time; None = not set / no consent."""
    if not user_id:
        return None
    point = _read_all(db, int(user_id)).get(label)
    try:
        moment = datetime.fromisoformat(str(point.get("set_at"))) if point else None
        if moment is None:
            return None
        return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment.tzinfo else moment
    except (TypeError, ValueError):
        return None
