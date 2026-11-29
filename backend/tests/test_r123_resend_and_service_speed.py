"""D-559 / D-561 (Javad's pool pilot 2026-11-29): the app re-sent a message while a long search was running; the resend reached the free
model with a changed history. DEBT-118: the same message again within 120 s of a deterministic introduction gets THE SAME answer (links and
state too); a «next five» asked twice is still the next page. DEBT-120: a non-medical service search tries ONE wording (Luna takes 12-25 s
per search)."""
from datetime import timedelta

from backend.app import models
from backend.app.services.i5 import directory_web_lookup as wl
from backend.app.services.intelligence import orchestrator as orch_mod
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)
from backend.tests.test_r116_next_five import _names, _readers, _turn, orch  # noqa: F401  (same pages + orchestrator)

_FIRST = "یک متخصص پوست در شیراز معرفی کن"


def _newest(db, user):
    return db.query(models.Memory).filter(models.Memory.user_id == user.id).order_by(models.Memory.id.desc()).first()


def test_a_resend_of_the_same_request_gets_the_same_introduction(db, user, orch):
    first = _turn(orch, user, _FIRST)
    again = _turn(orch, user, _FIRST)
    assert "GEN" not in again.message
    assert again.message == first.message and _names(again) == _names(first)
    assert "D559_RESEND_REPLAYED" in " ".join(str(c) for c in (again.reason_codes or ()))


def test_a_resend_after_the_window_is_a_new_request(db, user, orch):
    _turn(orch, user, _FIRST)
    row = _newest(db, user)
    row.created_at = row.created_at - timedelta(seconds=orch_mod.REPLAY_WINDOW_SECONDS + 5)
    db.commit()
    out = _turn(orch, user, _FIRST)
    assert "D559_RESEND_REPLAYED" not in " ".join(str(c) for c in (out.reason_codes or ()))


def test_next_five_asked_twice_is_the_next_page_not_a_replay(db, user, orch):
    _turn(orch, user, _FIRST)
    second = _turn(orch, user, "پنج تای بعدی")
    third = _turn(orch, user, "پنج تای بعدی")
    assert "D559_RESEND_REPLAYED" not in " ".join(str(c) for c in (third.reason_codes or ()))
    assert not set(_names(third)) & set(_names(second))


def test_an_ordinary_chat_message_repeated_is_never_replayed(db, user, orch):
    from backend.app.core.conversation.memory import ConversationMemory

    ConversationMemory(db).save_conversation(user.id, "سلام", "سلام جواد", "fa")
    out = _turn(orch, user, "سلام")
    assert "D559_RESEND_REPLAYED" not in " ".join(str(c) for c in (out.reason_codes or ()))


def test_a_service_search_tries_one_wording(monkeypatch):
    calls = []
    monkeypatch.setattr(wl, "web_lookup_enabled", lambda: True)
    monkeypatch.setattr(wl, "_take_quota", lambda: True)
    monkeypatch.setattr(wl, "_take_request_budget", lambda: True)
    monkeypatch.setattr(wl, "_call_web_search", lambda q, *a, **k: calls.append(q) or [])
    wl._cache.clear()
    wl.search_web_providers(entity="SERVICE", specialty="استخر و آموزش شنا", city="تهران", province=None, area="تهرانپارس")
    assert len(calls) == wl.SERVICE_VARIANTS == 1
    calls.clear()
    wl.search_web_providers(entity="SPECIALIST", specialty="پوست", city="شیراز", province=None)
    assert len(calls) > 1  # doctors keep their wordings (booking sites, address)
    wl._cache.clear()
