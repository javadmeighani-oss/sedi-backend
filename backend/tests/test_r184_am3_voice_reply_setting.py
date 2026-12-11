"""R-184 am.3: the «Sedi replies with voice» switch - default OFF, stored as one consent-gated I6 fact, vocabulary only."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.app.services.i6 import memory_writes
from backend.app.services.memory.memory_contract import MemoryContract
from backend.app.services.voice import reply_setting as rs


def test_the_key_is_in_the_contract_and_not_shown_to_the_model():
    ok, err = MemoryContract.validate_fact("preferences", "voice_reply")
    assert ok, err
    from backend.app.services.memory.memory_contract import I6_CONTEXT_EXCLUDED_KEYS

    assert ("preferences", "voice_reply") in I6_CONTEXT_EXCLUDED_KEYS


def _facts(monkeypatch, rows):
    monkeypatch.setattr(memory_writes, "list_facts_readonly_or_empty", lambda db, uid, domain=None: rows)


def test_default_is_off_when_nothing_is_stored_or_the_value_is_unreadable(monkeypatch):
    _facts(monkeypatch, [])
    assert rs.get_reply_with_voice(None, 1) is False
    _facts(monkeypatch, [SimpleNamespace(key="voice_reply", value_json="not json")])
    assert rs.get_reply_with_voice(None, 1) is False
    _facts(monkeypatch, [SimpleNamespace(key="voice_reply", value_json=json.dumps({"reply_with_voice": "yes"}))])
    assert rs.get_reply_with_voice(None, 1) is False  # only a real true switches it on
    _facts(monkeypatch, [SimpleNamespace(key="other", value_json=json.dumps({"reply_with_voice": True}))])
    assert rs.get_reply_with_voice(None, 1) is False


def test_on_only_for_an_explicit_true(monkeypatch):
    _facts(monkeypatch, [SimpleNamespace(key="voice_reply", value_json=json.dumps({"reply_with_voice": True}))])
    assert rs.get_reply_with_voice(None, 1) is True


def test_save_writes_one_preferences_fact(monkeypatch):
    seen = {}
    monkeypatch.setattr(memory_writes, "write_fact", lambda db, uid, dom, key, value, **k: seen.update(dom=dom, key=key, value=value, commit=k.get("commit")))
    assert rs.save_reply_with_voice(None, 7, True) is True
    assert seen == {"dom": "preferences", "key": "voice_reply", "value": {"reply_with_voice": True}, "commit": True}
    assert rs.save_reply_with_voice(None, 7, False) is False


def test_get_is_fail_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(memory_writes, "list_facts_readonly_or_empty", boom)
    assert rs.get_reply_with_voice(None, 1) is False


# ------------------------------------------------------------------------------ routes (DB fixtures: run in CI)
def _auth(uid):
    from backend.app.core.security import create_access_token

    return {"Authorization": f"Bearer {create_access_token({'user_id': uid})}"}


def test_routes_need_a_login_and_default_off(client, db):
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    assert client.get("/voice/settings").status_code in (401, 403)
    assert client.put("/voice/settings", json={"reply_with_voice": True}).status_code in (401, 403)
    u = _user(db, "+17770184001", tz="Asia/Tehran")
    r = client.get("/voice/settings", headers=_auth(u.id))
    assert r.status_code == 200 and r.json()["reply_with_voice"] is False


def test_put_stores_and_reports_the_value_and_refuses_extra_fields(client, db, monkeypatch):
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    u = _user(db, "+17770184002", tz="Asia/Tehran")
    monkeypatch.setattr(rs, "save_reply_with_voice", lambda db_, uid, enabled: bool(enabled))
    r = client.put("/voice/settings", json={"reply_with_voice": True}, headers=_auth(u.id))
    assert r.status_code == 200 and r.json()["reply_with_voice"] is True
    assert client.put("/voice/settings", json={"reply_with_voice": True, "x": 1}, headers=_auth(u.id)).status_code == 422


def test_put_without_memory_consent_is_a_clear_403(client, db, monkeypatch):
    from backend.app.services.i6.consent_service import ConsentDenied
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    u = _user(db, "+17770184003", tz="Asia/Tehran")

    def deny(*a, **k):
        raise ConsentDenied("no consent")

    monkeypatch.setattr(rs, "save_reply_with_voice", deny)
    r = client.put("/voice/settings", json={"reply_with_voice": True}, headers=_auth(u.id))
    assert r.status_code == 403 and r.json()["detail"] == "MEMORY_WRITE_NOT_GRANTED"
