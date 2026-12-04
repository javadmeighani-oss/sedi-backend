"""R-145..R-148 endpoints (DB fixtures - CI evidence): the programme cards, done, feedback, the chart of one programme, the status.
There is NO create endpoint - a programme exists only because Sedi made it in conversation, so the tests make it through the service."""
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


def _walk(db, u) -> dict:
    return pg.create_programme(db, u.id, domain="exercise", kind="walking", title="Morning walk",
                               items=[{"activity": "walking", "days": [1, 2, 3, 4, 5, 6, 7], "minutes": 30, "time": "07:00"}])


def test_every_programme_endpoint_needs_a_token(client, db):
    assert client.get("/lifestyle/programmes").status_code == 401
    assert client.get("/lifestyle/programmes/x/progress").status_code == 401
    assert client.post("/lifestyle/programmes/x/feedback", json={"rating": "ok"}).status_code == 401
    assert client.post("/lifestyle/programmes/x/done", json={"item": "i1"}).status_code == 401
    assert client.patch("/lifestyle/programmes/x", json={"status": "paused"}).status_code == 401


def test_the_list_shows_the_card_with_session_kcal_and_the_domain_filter(client, db):
    u = _user(db, "+18880004501")
    p = _walk(db, u)
    data = client.get("/lifestyle/programmes", headers=_auth(u.id)).json()["data"]["programmes"]
    assert [c["id"] for c in data] == [p["id"]] and data[0]["items"][0]["kcal"] > 0 and data[0]["status"] == "active"
    assert client.get("/lifestyle/programmes?domain=nutrition", headers=_auth(u.id)).json()["data"]["programmes"] == []
    assert client.get("/lifestyle/programmes?domain=sleep", headers=_auth(u.id)).status_code == 422


def test_done_lands_in_the_programme_chart_and_the_general_chart(client, db):
    u = _user(db, "+18880004502")
    p = _walk(db, u)
    r = client.post(f"/lifestyle/programmes/{p['id']}/done", json={"item": "i1", "feedback": "easy"}, headers=_auth(u.id))
    assert r.status_code == 200 and r.json()["data"]["report"]["programme_id"] == p["id"] and r.json()["data"]["line"]
    chart = client.get(f"/lifestyle/programmes/{p['id']}/progress?days=7", headers=_auth(u.id)).json()["data"]
    assert chart["summary"]["sessions_done"] == 1 and chart["summary"]["feedback"]["easy"] == 1
    general = client.get("/lifestyle/progress?days=7", headers=_auth(u.id)).json()["data"]
    assert general["summary"]["sessions"] == 1  # the same ledger row


def test_pain_feedback_gets_the_safety_line_and_unknowns_are_refused(client, db):
    u = _user(db, "+18880004503")
    p = _walk(db, u)
    r = client.post(f"/lifestyle/programmes/{p['id']}/feedback", json={"rating": "pain", "text": "knee"}, headers=_auth(u.id))
    assert r.status_code == 200 and "doctor" in r.json()["data"]["line"].lower()
    assert r.json()["data"]["programme"]["last_feedback"]["rating"] == "pain"
    assert client.post(f"/lifestyle/programmes/{p['id']}/feedback", json={"rating": "meh"}, headers=_auth(u.id)).status_code == 422
    assert client.post("/lifestyle/programmes/nope/feedback", json={"rating": "ok"}, headers=_auth(u.id)).status_code == 404
    assert client.get("/lifestyle/programmes/nope/progress", headers=_auth(u.id)).status_code == 404
    assert client.post(f"/lifestyle/programmes/{p['id']}/done", json={"item": "i9"}, headers=_auth(u.id)).status_code == 404


def test_status_pause_resume_and_archive(client, db):
    u = _user(db, "+18880004504")
    p = _walk(db, u)
    assert client.patch(f"/lifestyle/programmes/{p['id']}", json={"status": "paused"}, headers=_auth(u.id)).json()["data"]["programme"]["status"] == "paused"
    assert client.post(f"/lifestyle/programmes/{p['id']}/done", json={"item": "i1"}, headers=_auth(u.id)).status_code == 422  # a paused programme is not logged
    assert client.patch(f"/lifestyle/programmes/{p['id']}", json={"status": "archived"}, headers=_auth(u.id)).status_code == 200
    assert client.get("/lifestyle/programmes", headers=_auth(u.id)).json()["data"]["programmes"] == []
    assert client.patch(f"/lifestyle/programmes/{p['id']}", json={"status": "boring"}, headers=_auth(u.id)).status_code == 422


def test_a_free_report_with_feedback_is_kept_and_a_bad_one_is_refused(client, db):
    u = _user(db, "+18880004505")
    ok = client.post("/lifestyle/report", json={"activity": "walking", "minutes": 20, "feedback": "hard"}, headers=_auth(u.id))
    assert ok.status_code == 200 and ok.json()["data"]["report"]["feedback"] == "hard"
    assert client.post("/lifestyle/report", json={"activity": "walking", "minutes": 20, "feedback": "meh"}, headers=_auth(u.id)).status_code == 422
    opts = client.get("/lifestyle/burn-options?kcal=200", headers=_auth(u.id)).json()["data"]["options"]
    assert opts  # after «hard» the options are gentler / shorter but still real


def test_without_memory_consent_the_programme_cannot_be_made(db):
    import pytest

    u = User(name="NoConsent", secret_key="t", preferred_language="en", phone="+18880004506")
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserProfileCore(user_id=u.id, timezone="UTC", weight_kg=70.0))
    db.commit()
    with pytest.raises(Exception):
        pg.create_programme(db, u.id, domain="exercise", kind="walking", title="x", items=[{"activity": "walking", "minutes": 10}])


def test_mutation_responses_carry_item_names_in_the_users_language(client, db):
    from backend.app.services.i8 import burn_options as bm

    u = _user(db, "+18880004507")  # preferred_language = en
    p = _walk(db, u)
    want = bm.name("activity", "walking", "en")
    fb = client.post(f"/lifestyle/programmes/{p['id']}/feedback", json={"rating": "ok"}, headers=_auth(u.id)).json()["data"]["programme"]
    done = client.post(f"/lifestyle/programmes/{p['id']}/done", json={"item": "i1"}, headers=_auth(u.id)).json()["data"]["programme"]
    status = client.patch(f"/lifestyle/programmes/{p['id']}", json={"status": "paused"}, headers=_auth(u.id)).json()["data"]["programme"]
    assert fb["items"][0]["name"] == done["items"][0]["name"] == status["items"][0]["name"] == want
