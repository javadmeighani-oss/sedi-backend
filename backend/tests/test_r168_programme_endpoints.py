"""R-168 endpoints (DB fixtures - CI evidence): rename and delete a programme from its own card; a deleted programme leaves the list, keeps its history and comes back
with PATCH status=active. There is still NO create endpoint - the programme is made through the service."""
import os

os.environ.setdefault("SMS_DISABLED", "true")

from backend.app.core.security import create_access_token
from backend.app.models import User, UserProfileCore
from backend.app.services.i6.consent_service import grant_memory_consent
from backend.app.services.i6.memory_writes import write_fact
from backend.app.services.i8 import programmes as pg


def _auth(uid: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token({'user_id': uid})}"}


def _user(db, phone: str) -> User:
    u = User(name="ProgU", secret_key="t", preferred_language="en", phone=phone)
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserProfileCore(user_id=u.id, timezone="UTC", birth_year=1985, sex="male", weight_kg=70.0))
    db.commit()
    grant_memory_consent(db, u.id, commit=True)
    write_fact(db, u.id, "lifestyle", "diet_notes", "home cooking", commit=True)
    return u


def _walk(db, u, title="Morning walk") -> dict:
    return pg.create_programme(db, u.id, domain="exercise", kind="walking", title=title,
                               items=[{"activity": "walking", "days": [1, 2, 3, 4, 5, 6, 7], "minutes": 30, "time": "07:00"}])


def test_rename_and_delete_need_a_token(client, db):
    assert client.post("/lifestyle/programmes/x/rename", json={"title": "A"}).status_code == 401
    assert client.delete("/lifestyle/programmes/x").status_code == 401


def test_rename_changes_the_card_and_keeps_its_id(client, db):
    u = _user(db, "+18880006801")
    p = _walk(db, u)
    r = client.post(f"/lifestyle/programmes/{p['id']}/rename", json={"title": "  Evening stroll  "}, headers=_auth(u.id))
    assert r.status_code == 200 and r.json()["data"]["programme"]["title"] == "Evening stroll" and r.json()["data"]["programme"]["id"] == p["id"]
    cards = client.get("/lifestyle/programmes", headers=_auth(u.id)).json()["data"]["programmes"]
    assert [c["title"] for c in cards] == ["Evening stroll"]


def test_rename_errors_are_404_and_422(client, db):
    u = _user(db, "+18880006802")
    p = _walk(db, u, "One")
    _walk(db, u, "Two")
    assert client.post("/lifestyle/programmes/nope/rename", json={"title": "x"}, headers=_auth(u.id)).status_code == 404
    taken = client.post(f"/lifestyle/programmes/{p['id']}/rename", json={"title": "two"}, headers=_auth(u.id))
    assert taken.status_code == 422 and taken.json()["detail"] == "TITLE_TAKEN"
    assert client.post(f"/lifestyle/programmes/{p['id']}/rename", json={"title": ""}, headers=_auth(u.id)).status_code == 422


def test_delete_is_soft_and_the_programme_can_come_back(client, db):
    u = _user(db, "+18880006803")
    p = _walk(db, u)
    r = client.delete(f"/lifestyle/programmes/{p['id']}", headers=_auth(u.id))
    assert r.status_code == 200 and r.json()["data"] == {"deleted": True, "id": p["id"]}
    assert client.get("/lifestyle/programmes", headers=_auth(u.id)).json()["data"]["programmes"] == []
    assert pg.find(db, u.id, p["id"])["status"] == "archived"  # the history stays
    back = client.patch(f"/lifestyle/programmes/{p['id']}", json={"status": "active"}, headers=_auth(u.id))
    assert back.status_code == 200 and back.json()["data"]["programme"]["status"] == "active"
    assert [c["id"] for c in client.get("/lifestyle/programmes", headers=_auth(u.id)).json()["data"]["programmes"]] == [p["id"]]


def test_deleting_an_unknown_programme_is_404(client, db):
    u = _user(db, "+18880006804")
    assert client.delete("/lifestyle/programmes/nope", headers=_auth(u.id)).status_code == 404
