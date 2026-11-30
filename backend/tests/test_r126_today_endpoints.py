"""R-126 P2: GET /lifestyle/today and POST /lifestyle/report (auth, free text, energy-only, 422)."""
import os

os.environ.setdefault("SMS_DISABLED", "true")

from backend.app.core.security import create_access_token
from backend.app.models import User, UserProfileCore


def _auth(uid: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token({'user_id': uid})}"}


def _user(db, phone: str) -> User:
    u = User(name="TodayU", secret_key="t", preferred_language="en", phone=phone)
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserProfileCore(user_id=u.id, timezone="UTC", birth_year=1985, sex="male", weight_kg=70.0))
    db.commit()
    return u


def test_today_and_report_need_a_token(client, db):
    assert client.get("/lifestyle/today").status_code == 401
    assert client.post("/lifestyle/report", json={"text": "walked"}).status_code == 401


def test_a_free_text_report_is_recorded_and_returns_today(client, db):
    u = _user(db, "+18880002601")
    r = client.post("/lifestyle/report", json={"text": "I played football for an hour", "channel": "chat"}, headers=_auth(u.id))
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["report"]["activity"] == "football" and data["report"]["minutes"] == 60
    assert data["today"]["week"]["equivalent_minutes"] == 120
    again = client.get("/lifestyle/today", headers=_auth(u.id)).json()["data"]
    assert again["week"]["equivalent_minutes"] == 120 and again["today"]["reports"] == 1


def test_an_energy_only_report_and_the_refusals(client, db):
    u = _user(db, "+18880002602")
    ok = client.post("/lifestyle/report", json={"energy_before": 2}, headers=_auth(u.id))
    assert ok.status_code == 200 and ok.json()["data"]["today"]["energy_today"] == [{"moment": "before", "level": 2}]
    assert client.post("/lifestyle/report", json={}, headers=_auth(u.id)).status_code == 422
    assert client.post("/lifestyle/report", json={"activity": "flying", "minutes": 10}, headers=_auth(u.id)).status_code == 422
