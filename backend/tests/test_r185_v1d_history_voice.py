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
