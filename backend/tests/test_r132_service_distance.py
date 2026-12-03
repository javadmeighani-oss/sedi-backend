"""R-132 (Javad 2026-12-04): pools / gyms show «about N km from your home». The place's public ADDRESS is geocoded (external service); the user's home point
is NEVER sent anywhere - the distance is computed on our side. Fail-open: any problem = the list unchanged."""
import json
import re

import pytest

from backend.app.services.i5 import care_navigation_directory as cnd
from backend.app.services.i5 import geocode as geo
from backend.app.services.i6 import user_places

HOME = (35.7312, 51.4001)
ADDR = "تهران، خیابان ولیعصر، نرسیده به میدان ونک، پلاک ۱۲"


def _reply(lat, lon, rank=30):
    return json.dumps([{"lat": str(lat), "lon": str(lon), "place_rank": rank}]).encode()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    geo.clear_cache()
    monkeypatch.delenv(geo.DISABLED_ENV, raising=False)
    monkeypatch.setattr(geo.time, "sleep", lambda s: None)
    monkeypatch.setattr(geo, "_last_request", 0.0)
    yield
    geo.clear_cache()


def _identity(name="استخر آزادی", address=ADDR, note=None):
    return cnd.VerifiedDirectoryIdentity(
        directory_record_id=0, entity_type="HOSPITAL", canonical_name=name, canonical_directory_key=name, specialty_or_service="استخر",
        city="تهران", province=None, source_system_label="web", record_state="ACTIVE", last_verified_at=None, endorsement_disclaimer="",
        address=address, source_url="https://www.paziresh24.com/center/pool-1", note=note)


def _request(lang="fa", uid=7, entity=cnd.CareNavEntity.SERVICE):
    return cnd.CareNavRequest(entity=entity, specialty_or_service="استخر", city="تهران", language=lang, authenticated_user_id=uid)


# --- geocoder ----------------------------------------------------------------------------------------------------------------------------------
def test_a_street_level_result_is_a_point():
    assert geo.geocode(ADDR, "تهران", fetch=lambda url: _reply(35.75, 51.41)) == (35.75, 51.41)


@pytest.mark.parametrize("body", [b"", b"[]", b"not json", _reply(35.7, 51.4, rank=16), _reply(95, 51.4), b'[{"lat":"x","lon":"y","place_rank":30}]'])
def test_a_coarse_empty_or_broken_result_is_no_point(body):
    assert geo.geocode(ADDR, "تهران", fetch=lambda url: body) is None


def test_short_text_is_never_sent():
    calls = []
    assert geo.geocode("تهران", "تهران", fetch=lambda url: calls.append(url)) is None
    assert geo.geocode(None, "تهران", fetch=lambda url: calls.append(url)) is None
    assert calls == []


def test_the_kill_switch_stops_everything(monkeypatch):
    monkeypatch.setenv(geo.DISABLED_ENV, "1")
    calls = []
    assert geo.geocode(ADDR, "تهران", fetch=lambda url: calls.append(url)) is None
    assert geo.distances_from(HOME, [(ADDR, "تهران")], fetch=lambda url: calls.append(url)) == [None]
    assert calls == []


def test_results_are_cached_and_a_network_error_is_not():
    calls = []

    def ok(url):
        calls.append(url)
        return _reply(35.75, 51.41)

    geo.geocode(ADDR, "تهران", fetch=ok)
    geo.geocode(ADDR, "تهران", fetch=ok)
    assert len(calls) == 1

    def boom(url):
        raise OSError("down")

    assert geo.geocode("خیابان دیگر، پلاک ۴۵، تهران", "تهران", fetch=boom) is None
    assert geo.geocode("خیابان دیگر، پلاک ۴۵، تهران", "تهران", fetch=lambda u: _reply(35.7, 51.3)) == (35.7, 51.3)


def test_one_request_per_second(monkeypatch):
    slept = []
    monkeypatch.setattr(geo.time, "sleep", lambda s: slept.append(s))
    geo.geocode(ADDR + " الف", "تهران", fetch=lambda u: _reply(35.7, 51.4))
    geo.geocode(ADDR + " ب", "تهران", fetch=lambda u: _reply(35.7, 51.4))
    assert slept and max(slept) <= geo.MIN_INTERVAL + 0.01


def test_the_time_budget_stops_the_lookups():
    calls = []
    out = geo.distances_from(HOME, [(ADDR + str(i), "تهران") for i in range(5)], fetch=lambda u: calls.append(u) or _reply(35.7, 51.4), budget=0.0)
    assert out == [None] * 5 and calls == []


def test_a_far_wrong_match_is_not_a_distance():
    assert geo.distances_from(HOME, [(ADDR, "تهران")], fetch=lambda u: _reply(29.6, 52.5)) == [None]  # Shiraz, ~680 km


def test_privacy_only_the_address_is_sent_never_the_home_point():
    seen = []
    geo.distances_from(HOME, [(ADDR, "تهران")], fetch=lambda u: seen.append(u) or _reply(35.75, 51.41))
    assert len(seen) == 1 and seen[0].startswith(geo.HOST + "?")
    flat = seen[0]
    for part in ("35.7312", "51.4001", "35.73", "51.40"):
        assert part not in flat
    assert "ولیعصر" in __import__("urllib.parse", fromlist=["unquote"]).unquote(flat)
    assert re.search(r"[?&]q=", flat)


# --- the service list ----------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def home(monkeypatch):
    monkeypatch.setattr(user_places, "user_origin", lambda db, uid, purpose="home": HOME)
    monkeypatch.setattr(geo, "_default_fetch", lambda url, timeout=4.0: _reply(35.7600, 51.4100))


@pytest.mark.parametrize("lang, needle", [("fa", "کیلومتر"), ("ar", "كم"), ("en", "km")])
def test_a_pool_carries_its_distance_from_home(home, lang, needle):
    out = cnd._service_distances(object(), _request(lang), (_identity(),))
    assert out[0].note and needle in out[0].note and re.search(r"[\d۰-۹٠-٩]", out[0].note)


def test_a_distance_never_replaces_an_existing_note_and_order_is_kept(home):
    first, second = _identity("الف", note="NOTE"), _identity("ب", address=ADDR + " شماره دو")
    out = cnd._service_distances(object(), _request(), (first, second))
    assert [i.canonical_name for i in out] == ["الف", "ب"] and out[0].note == "NOTE" and out[1].note


def test_no_home_point_means_no_distance_and_no_lookup(monkeypatch):
    monkeypatch.setattr(user_places, "user_origin", lambda db, uid, purpose="home": None)
    calls = []
    monkeypatch.setattr(geo, "_default_fetch", lambda url, timeout=4.0: calls.append(url))
    ident = _identity()
    assert cnd._service_distances(object(), _request(), (ident,)) == (ident,) and calls == []


def test_only_services_and_only_signed_in_users(home):
    ident = _identity()
    assert cnd._service_distances(object(), _request(entity=cnd.CareNavEntity.SPECIALIST), (ident,)) == (ident,)
    assert cnd._service_distances(object(), _request(uid=None), (ident,)) == (ident,)
    assert cnd._service_distances(None, _request(), (ident,)) == (ident,)


def test_an_unlocatable_address_leaves_the_place_unchanged(monkeypatch):
    monkeypatch.setattr(user_places, "user_origin", lambda db, uid, purpose="home": HOME)
    monkeypatch.setattr(geo, "_default_fetch", lambda url, timeout=4.0: b"[]")
    ident = _identity()
    assert cnd._service_distances(object(), _request(), (ident,)) == (ident,)


def test_any_failure_is_fail_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(user_places, "user_origin", boom)
    ident = _identity()
    assert cnd._service_distances(object(), _request(), (ident,)) == (ident,)


def test_a_request_never_outlasts_the_remaining_budget(monkeypatch):
    seen = []
    monkeypatch.setattr(geo, "_default_fetch", lambda url, timeout=4.0: seen.append(timeout) or _reply(35.75, 51.41))
    out = geo.distances_from(HOME, [(ADDR + " یک", "تهران")], budget=2.0)
    assert out[0] is not None and seen and seen[0] <= 2.0 and seen[0] >= 0.5
    seen.clear()
    assert geo.geocode(ADDR + " دو", "تهران", deadline=__import__("time").time() + 0.6) is None and seen == []  # cannot fit: skipped


def test_the_distance_reaches_the_service_card(home):
    from backend.app.services.i5 import provider_links as pl

    out = cnd._service_distances(object(), _request("fa"), (_identity(),))
    cards = pl.links_for_identities(out, "fa", specialty="استخر", service=True)
    assert cards and "کیلومتر" in cards[0]["note"]  # the card (rendered by the app under the place) carries it
