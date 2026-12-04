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


# ---- R-133 am.10: the app's food list, time-of-day chips and meal entry -------------------------------------------------------------------------------
def test_meals_endpoints_need_a_token(client, db):
    assert client.get("/lifestyle/meals").status_code == 401
    assert client.post("/lifestyle/meal", json={"text": "omelette"}).status_code == 401


def test_a_meal_is_added_listed_and_counted(client, db):
    u = _user(db, "+18880002611")
    h = _auth(u.id)
    assert client.get("/lifestyle/meals", headers=h).json()["data"] == {"meals": [], "eaten_kcal": None, "my_foods": []}
    foods = client.post("/lifestyle/meal", json={"items": [{"food": "apple", "qty": 1}], "slot": "snack"}, headers=h)
    assert foods.status_code == 200, foods.text
    assert foods.json()["data"]["meal"]["kcal"] > 0
    got = client.get("/lifestyle/meals", headers=h).json()["data"]
    assert len(got["meals"]) == 1 and got["meals"][0]["slot"] == "snack"
    assert got["meals"][0]["items"][0]["food"] == "apple" and got["meals"][0]["items"][0]["unit_label"]
    assert got["eaten_kcal"] == got["meals"][0]["kcal"]
    assert got["my_foods"] and got["my_foods"][0]["food"] == "apple"
    assert client.get("/lifestyle/today", headers=h).json()["data"]["today"]["eaten_kcal"] == got["eaten_kcal"]


def test_a_meal_by_free_text_and_the_refusals(client, db):
    u = _user(db, "+18880002612")
    h = _auth(u.id)
    assert client.post("/lifestyle/meal", json={"text": "qwerty zzz"}, headers=h).status_code == 422
    assert client.post("/lifestyle/meal", json={"items": [{"food": "not_a_food", "qty": 1}]}, headers=h).status_code == 422
    assert client.post("/lifestyle/meal", json={"items": [{"food": "apple", "qty": 99}]}, headers=h).status_code == 422
    assert client.post("/lifestyle/meal", json={"extra": 1}, headers=h).status_code == 422


def test_eat_options_slot_chips_and_drinks(client, db):
    u = _user(db, "+18880002613")
    h = _auth(u.id)
    drinks = client.get("/lifestyle/eat-options?slot=drink", headers=h).json()["data"]
    assert drinks["needs_allergies"] is True and drinks["options"] == []  # the allergy answer comes first (R-008), also for the chips


def test_a_zero_quantity_is_refused_not_turned_into_a_full_portion(client, db):
    u = _user(db, "+18880002614")
    r = client.post("/lifestyle/meal", json={"items": [{"food": "apple", "qty": 0}]}, headers=_auth(u.id))
    assert r.status_code == 422
    assert client.get("/lifestyle/meals", headers=_auth(u.id)).json()["data"]["meals"] == []
