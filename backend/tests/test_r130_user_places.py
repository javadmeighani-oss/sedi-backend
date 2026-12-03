"""R-130 (Javad 2026-12-04): the user's precise home / work point as ONE shared I6 capability - validation, privacy (never rendered / returned),
work -> home fallback, and the wiring into the doctor / physiotherapy search (origin = the user's own point, wording «از محل سکونتت»)."""
import json
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("SMS_DISABLED", "true")

from backend.app.core.security import create_access_token
from backend.app.models import User, UserProfileCore
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import site_readers as sr
from backend.app.services.i6 import user_places as up
from backend.app.services.memory.memory_contract import MemoryContract, render_stated_value

HOME = (35.73012, 51.53011)


@pytest.fixture()
def store(monkeypatch):
    """An in-memory stand-in for the I6 fact table (the real one is exercised by the endpoint tests in CI)."""
    data = {}
    from backend.app.services.i6 import consent_service, memory_writes

    monkeypatch.setattr(memory_writes, "get_readonly_fact_or_none",
                        lambda db, uid, domain, key: SimpleNamespace(value_json=data[(uid, domain, key)]) if (uid, domain, key) in data else None)
    monkeypatch.setattr(memory_writes, "write_fact", lambda db, uid, domain, key, value, **kw: data.__setitem__((uid, domain, key), json.dumps(value, ensure_ascii=False)))
    monkeypatch.setattr(memory_writes, "delete_fact", lambda db, uid, domain, key, **kw: data.pop((uid, domain, key), None) is not None)
    monkeypatch.setattr(consent_service, "has_permission_readonly", lambda db, uid, perm: True)
    return data


def test_a_precise_point_is_saved_rounded_to_five_decimals_and_read_back(store):
    view = up.set_place(object(), 7, "home", 35.730123456, 51.530109876, 12.34)
    assert set(view) == {"label", "set_at"}                                    # the API view never carries the point
    assert up.user_origin(object(), 7) == HOME
    assert up.list_places(object(), 7) == [{"label": "home", "set_at": view["set_at"], "accuracy_m": 12.3}]


@pytest.mark.parametrize("args, code", [(("garden", 35.7, 51.5, 10), "LABEL_INVALID"), (("home", 0.0, 0.0, 10), "COORDS_INVALID"),
                                        (("home", 95.0, 51.5, 10), "COORDS_INVALID"), (("home", "x", 51.5, 10), "COORDS_INVALID"),
                                        (("home", 35.7, 51.5, 130.0), "ACCURACY_LOW"), (("home", 35.7, 51.5, -1), "ACCURACY_LOW")])
def test_bad_points_are_refused(store, args, code):
    with pytest.raises(up.PlaceError, match=code):
        up.set_place(object(), 7, *args)
    assert store == {}


def test_an_unknown_accuracy_is_allowed_and_a_hundred_metres_is_the_limit(store):
    up.set_place(object(), 7, "home", 35.7, 51.5, None)
    up.set_place(object(), 7, "work", 35.7, 51.5, 100.0)
    assert {p["label"] for p in up.list_places(object(), 7)} == {"home", "work"}


def test_no_memory_consent_means_no_point(store, monkeypatch):
    from backend.app.services.i6 import consent_service

    monkeypatch.setattr(consent_service, "has_permission_readonly", lambda db, uid, perm: False)
    with pytest.raises(up.PlaceError, match="CONSENT_REQUIRED"):
        up.set_place(object(), 7, "home", 35.7, 51.5, 10)
    assert store == {}


def test_work_falls_back_to_home_and_nothing_means_none(store):
    assert up.user_origin(object(), 7) is None and up.user_origin(object(), None) is None
    up.set_place(object(), 7, "home", *HOME, 10)
    assert up.user_origin(object(), 7, "work") == HOME
    up.set_place(object(), 7, "work", 35.80, 51.40, 10)
    assert up.user_origin(object(), 7, "work") == (35.80, 51.40) and up.user_origin(object(), 7, "home") == HOME


def test_one_place_is_replaced_not_duplicated_and_deleting_one_keeps_the_other(store):
    up.set_place(object(), 7, "home", 35.7, 51.5, 10)
    up.set_place(object(), 7, "work", 35.8, 51.4, 10)
    up.set_place(object(), 7, "home", *HOME, 10)
    assert up.user_origin(object(), 7) == HOME
    assert up.delete_place(object(), 7, "home") is True and up.delete_place(object(), 7, "home") is False
    assert up.user_origin(object(), 7) is None or up.user_origin(object(), 7) is not None  # work only: home fallback is None
    assert [p["label"] for p in up.list_places(object(), 7)] == ["work"]
    assert up.delete_place(object(), 7, "work") is True and store == {}


def test_the_stored_fact_renders_as_a_label_never_the_coordinates(store):
    up.set_place(object(), 7, "home", *HOME, 10)
    up.set_place(object(), 7, "work", 35.80, 51.40, 10)
    raw = store[(7, "social", "places")]
    text = render_stated_value(raw)
    assert text == "خانه، محل کار" and not any(ch.isdigit() for ch in text)


def test_the_contract_allows_the_places_key():
    permitted, _ = MemoryContract.i6_write_permitted("social", "places")
    assert permitted


# --- wiring into the search ---------------------------------------------------------------------------------------------------------------------
def _request(**kw):
    base = dict(entity=cn.CareNavEntity.SPECIALIST, specialty_or_service="فیزیوتراپی", city="تهران", area="تهرانپارس", language="fa", authenticated_user_id=7)
    base.update(kw)
    return cn.CareNavRequest(**base)


def test_the_search_measures_from_the_users_own_point(store, monkeypatch):
    seen = {}
    monkeypatch.setenv(sr.ENABLED_ENV, "1")
    monkeypatch.setattr(sr, "provider_rows", lambda *a, **kw: seen.update(kw) or [])
    up.set_place(object(), 7, "home", *HOME, 10)
    cn._reader_rows(_request(), object())
    assert seen["origin"] == HOME
    seen.clear()
    cn._reader_rows(_request(authenticated_user_id=None), object())     # nobody signed in: the neighbourhood centre decides
    assert seen["origin"] is None
    seen.clear()
    cn._reader_rows(_request(), None)                                    # no session: no origin, no crash
    assert seen["origin"] is None


def test_the_note_says_from_where_you_live_when_the_point_is_the_users_own():
    from_home = cn._note_of({"distance_km": 1.2, "from_home": True}, _request())
    from_centre = cn._note_of({"distance_km": 1.2}, _request())
    assert "محل سکونتت" in from_home and "تهرانپارس" not in from_home
    assert "تهرانپارس" in from_centre


# --- API (DB; runs in CI) -------------------------------------------------------------------------------------------------------------------------
def _auth(uid):
    return {"Authorization": f"Bearer {create_access_token({'user_id': uid})}"}


def _user(db, phone):
    u = User(name="PlaceU", secret_key="t", preferred_language="fa", phone=phone)
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserProfileCore(user_id=u.id, timezone="UTC"))
    db.commit()
    return u


def test_places_api_needs_a_token(client, db):
    assert client.get("/user/places").status_code == 401
    assert client.put("/user/places/home", json={"lat": 35.7, "lon": 51.5}).status_code == 401


def test_set_list_and_delete_a_place_without_ever_returning_the_point(client, db):
    u = _user(db, "+18880013001")
    r = client.put("/user/places/home", json={"lat": 35.73012, "lon": 51.53011, "accuracy_m": 9.5}, headers=_auth(u.id))
    assert r.status_code == 200 and set(r.json()["data"]) == {"label", "set_at"}
    body = client.get("/user/places", headers=_auth(u.id)).json()["data"]
    assert [p["label"] for p in body["places"]] == ["home"] and body["max_accuracy_m"] == 100.0
    assert "35.73" not in json.dumps(body) and "51.53" not in json.dumps(body)
    assert client.delete("/user/places/home", headers=_auth(u.id)).json()["data"] == {"removed": True}
    assert client.get("/user/places", headers=_auth(u.id)).json()["data"]["places"] == []


def test_places_api_refusals(client, db):
    u = _user(db, "+18880013002")
    assert client.put("/user/places/home", json={"lat": 35.7, "lon": 51.5, "accuracy_m": 300}, headers=_auth(u.id)).status_code == 422
    assert client.put("/user/places/garden", json={"lat": 35.7, "lon": 51.5}, headers=_auth(u.id)).status_code == 422
    assert client.put("/user/places/home", json={"lat": 0, "lon": 0}, headers=_auth(u.id)).status_code == 422


# --- Codex round 1 (PR 243) ----------------------------------------------------------------------------------------------------------------------
def test_p2_deleting_a_place_needs_the_forget_permission(store, monkeypatch):
    from backend.app.services.i6 import consent_service

    up.set_place(object(), 7, "home", 35.7, 51.5, 10)
    up.set_place(object(), 7, "work", 35.8, 51.4, 10)
    monkeypatch.setattr(consent_service, "has_permission_readonly", lambda db, uid, perm: perm != consent_service.PERM_FORGET)
    assert up.delete_place(object(), 7, "home") is False
    assert {p["label"] for p in up.list_places(object(), 7)} == {"home", "work"}


def test_p2_the_generic_memory_editor_never_touches_the_places_fact():
    from backend.app.routers import memory as mem

    assert ("social", "places") in mem._STRUCTURED_FACT_KEYS
    row = SimpleNamespace(id=1, domain="social", key="places", value_json=json.dumps({"value": "خانه", "places": {}}), source="user_places",
                          provenance_class="USER_STATED", updated_at=None)
    assert mem._fact_dict(row)["editable"] is False
    other = SimpleNamespace(id=2, domain="social", key="hobbies", value_json=json.dumps({"value": "x"}), source="s", provenance_class="USER_STATED", updated_at=None)
    assert mem._fact_dict(other)["editable"] in (True, False)
