"""R-185 V1c: the chat reply carries the id of its stored turn so the app can have Sedi read it aloud."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.schemas.interaction import InteractionResponse
from backend.app.services.i7.governed_raw import last_turn_id, latest_turn_id


@pytest.fixture()
def sdb():
    eng = create_engine("sqlite://")
    models.Memory.__table__.create(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _turn(s, uid=1, text="سلام", reply="سلام، چه خبر؟", minutes_ago=0):
    m = models.Memory(user_id=uid, user_message=text, sedi_response=reply, language="fa", created_at=datetime.utcnow() - timedelta(minutes=minutes_ago))
    s.add(m)
    s.commit()
    return m


def test_newest_matching_turn_of_this_user(sdb):
    _turn(sdb, text="سردرد دارم", reply="old", minutes_ago=3)
    new = _turn(sdb, text="سردرد دارم", reply="new")
    _turn(sdb, uid=2, text="سردرد دارم", reply="other user")
    assert latest_turn_id(sdb, 1, "سردرد دارم") == new.id


def test_spacing_is_ignored_and_other_text_does_not_match(sdb):
    t = _turn(sdb, text="امروز  حالم\nخوب نیست")
    assert latest_turn_id(sdb, 1, "امروز حالم خوب نیست") == t.id
    assert latest_turn_id(sdb, 1, "چیز دیگری") is None


def test_old_empty_or_unreplied_turn_gives_none(sdb):
    _turn(sdb, text="قدیمی", minutes_ago=60)
    _turn(sdb, text="بی‌پاسخ", reply="")
    assert latest_turn_id(sdb, 1, "قدیمی") is None
    assert latest_turn_id(sdb, 1, "بی‌پاسخ") is None
    assert latest_turn_id(sdb, 1, "") is None


def test_ineligible_turn_is_not_offered(sdb):
    t = _turn(sdb, text="منقضی")
    t.retain_until = None
    t.durable_write = False
    sdb.commit()
    assert latest_turn_id(sdb, 1, "منقضی") is None


def test_fail_open_on_any_error():
    class Boom:
        def query(self, *a, **k):
            raise RuntimeError("db down")

    assert latest_turn_id(Boom(), 1, "x") is None


def test_response_field_is_additive_and_optional():
    base = dict(message="m", language="fa", timestamp=datetime.utcnow())
    assert InteractionResponse(**base).turn_id is None
    assert InteractionResponse(**base, turn_id=7).model_dump(mode="json")["turn_id"] == 7


def test_a_reply_that_was_not_stored_never_borrows_an_older_turn(sdb):
    """Codex P2: the same text asked twice - when the second turn is not saved, the first one's id must not come back."""
    old = _turn(sdb, text="سردرد دارم", reply="پاسخ قدیمی", minutes_ago=2)
    baseline = last_turn_id(sdb, 1)
    assert baseline == old.id
    assert latest_turn_id(sdb, 1, "سردرد دارم", after_id=baseline) is None  # nothing new was stored
    fresh = _turn(sdb, text="سردرد دارم", reply="پاسخ تازه")
    assert latest_turn_id(sdb, 1, "سردرد دارم", after_id=baseline) == fresh.id


def test_last_turn_id_is_zero_for_a_new_user_and_fail_open():
    class Boom:
        def query(self, *a, **k):
            raise RuntimeError("db down")

    assert last_turn_id(Boom(), 1) == 0


def test_idempotent_replay_of_the_same_answer_keeps_its_turn_id(sdb):
    """Codex round 2 P2: a repeated command/terminal reply is stored once (replay); the older row IS this answer."""
    old = _turn(sdb, text="امروز هدفم چیست", reply="هدف امروز تو ۲۰۰۰ کیلوکالری است", minutes_ago=1)
    baseline = last_turn_id(sdb, 1)
    assert latest_turn_id(sdb, 1, "امروز هدفم چیست", after_id=baseline, reply="هدف امروز تو  ۲۰۰۰ کیلوکالری است") == old.id
    # a DIFFERENT answer that was not stored never borrows it
    assert latest_turn_id(sdb, 1, "امروز هدفم چیست", after_id=baseline, reply="پاسخ دیگر") is None
    assert latest_turn_id(sdb, 1, "امروز هدفم چیست", after_id=baseline) is None
