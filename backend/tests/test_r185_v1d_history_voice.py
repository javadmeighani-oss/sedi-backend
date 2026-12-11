"""R-185 V1d: the day view of /memory/history carries the voice a turn came from (additive), like /interact/history."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.app import models
from backend.app.services.i7.memory_explorer import _turn_dict


def _row(provenance=None):
    return models.Memory(id=5, user_id=1, user_message="سلام", sedi_response="سلام!", language="fa", created_at=datetime(2026, 12, 11, 8, 0),
                         provenance_json=json.dumps(provenance) if provenance is not None else None)


def test_a_voice_turn_carries_its_attachment_id():
    out = _turn_dict(_row({"voice": {"attachment_id": 42}}), ZoneInfo("Asia/Tehran"))
    assert out["voice"] == {"attachment_id": 42}
    assert out["id"] == 5 and out["user_message"] == "سلام"


def test_a_typed_turn_has_no_voice_key_and_the_shape_is_unchanged():
    out = _turn_dict(_row(), ZoneInfo("Asia/Tehran"))
    assert "voice" not in out
    assert set(out) == {"id", "time", "created_at", "user_message", "sedi_response"}
    assert "voice" not in _turn_dict(_row({"links": []}), ZoneInfo("Asia/Tehran"))


# --- the real GET /memory/history route (Codex P2): DB fixtures, run in CI ---
from datetime import timezone  # noqa: E402

from backend.app.core.security import create_access_token  # noqa: E402


def test_history_route_carries_voice_for_voice_turns_only(client, db):
    u = models.User(name="VoiceHist", secret_key="test", preferred_language="fa")
    db.add(u)
    db.commit()
    db.refresh(u)
    now = datetime.now(timezone.utc)
    db.add(models.Memory(user_id=u.id, user_message="صوتی", sedi_response="پاسخ", language="fa", created_at=now,
                         provenance_json=json.dumps({"voice": {"attachment_id": 77}})))
    db.add(models.Memory(user_id=u.id, user_message="تایپی", sedi_response="پاسخ دو", language="fa", created_at=now))
    db.commit()
    token = create_access_token({"user_id": u.id})
    resp = client.get("/memory/history?group=daily", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    turns = [t for g in resp.json()["items"] for t in g["turns"]]
    by_text = {t["user_message"]: t for t in turns}
    assert by_text["صوتی"]["voice"] == {"attachment_id": 77}
    assert by_text["تایپی"].get("voice") is None
