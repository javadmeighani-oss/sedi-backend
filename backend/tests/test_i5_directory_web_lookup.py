"""D-019: transient web search for providers (offline, fake client). Nothing is written to the directory."""
import json
from types import SimpleNamespace

import pytest

from backend.app.services.i5 import directory_web_lookup as wl


class _FakeClient:
    def __init__(self, results):
        self.calls = []
        self.responses = SimpleNamespace(create=self._create)
        self._results = results

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(output_text=json.dumps({"results": self._results}))


def _r(**kw):
    base = {"name": "دکتر الف", "specialty": "متخصص قلب", "city": "شیراز", "address": "شیراز، خیابان زند",
            "phone": "071-32345678", "source_url": "https://www.paziresh24.com/dr/x/"}
    return {**base, **kw}


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    wl._cache.clear()
    wl._usage.clear()
    monkeypatch.delenv(wl.FLAG, raising=False)
    yield
    wl._cache.clear()
    wl._usage.clear()


def test_query_is_structured_only_and_needs_city():
    assert wl.build_query("LABORATORY", None, "اصفهان", None) == "آزمایشگاه اصفهان"  # Persian entity word for Iran
    assert wl.build_query("SPECIALIST", "heart", "London", None, country="GB") == "heart doctor in London"
    assert wl.build_query("SPECIALIST", "قلب", None, None) is None
    assert wl.build_query("SPECIALIST", "قلب", "شیراز", "فارس") == "متخصص قلب در شیراز, فارس"


def test_any_real_site_is_accepted_but_trust_is_marked_and_ranked():
    items = [
        _r(name="کلینیک شخصی", source_url="https://dr-heart.ir/contact"),
        _r(name="دکتر ب", source_url="https://www.paziresh24.com/dr/b/"),
        _r(name="بیمارستان", source_url="https://hospital.sums.ac.ir/about"),
    ]
    out = wl.validate_results(items, city="شیراز")
    assert [o["trusted"] for o in out] == [True, True, False]
    assert out[2]["source_url"] == "https://dr-heart.ir/contact"


def test_validation_drops_search_engines_city_mismatch_and_bad_urls_but_keeps_a_published_mobile():
    items = [
        _r(source_url="https://www.google.com/search?q=x"),
        _r(name="ب", city="تهران", address="تهران"),
        _r(name="ج", address="", phone="09121234567"),
        _r(name="د", source_url="not a url"),
        _r(name="ه", source_url="https://clinic.example.ir/", phone="071-33334444"),
    ]
    out = wl.validate_results(items, city="شیراز")
    # D-393 / J3-b: a number the page itself publishes is shown even when it is a mobile (it is checked against the page later)
    assert [o["name"] for o in out] == ["ج", "ه"] and out[0]["phone"] == "09121234567" and out[1]["phone"] == "07133334444"


def test_flag_off_means_no_call(monkeypatch):
    c = _FakeClient([_r()])
    assert wl.search_web_providers(entity="SPECIALIST", specialty="قلب", city="شیراز", province=None, client=c) == []
    assert c.calls == []


def test_outbound_input_never_contains_user_text_and_results_are_cached(monkeypatch):
    monkeypatch.setenv(wl.FLAG, "true")
    c = _FakeClient([_r()])
    first = wl.search_web_providers(entity="SPECIALIST", specialty="قلب", city="شیراز", province=None, client=c)
    again = wl.search_web_providers(entity="SPECIALIST", specialty="قلب", city="شیراز", province=None, client=c)
    assert first == again and len(first) == 1 and len(c.calls) == 1
    assert c.calls[0]["input"] == "متخصص قلب در شیراز" and c.calls[0]["tools"] == [{"type": "web_search"}]


def test_errors_never_raise_and_daily_cap(monkeypatch):
    monkeypatch.setenv(wl.FLAG, "true")
    bad = SimpleNamespace(responses=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(RuntimeError("down"))))
    assert wl.search_web_providers(entity="SPECIALIST", specialty="قلب", city="شیراز", province=None, client=bad) == []
    monkeypatch.setenv(wl.DAILY_CAP_ENV, "1")
    wl._usage.clear()
    assert wl._take_quota() is True and wl._take_quota() is False


def _facade(monkeypatch, local_rows, web_results):
    from backend.app.services.i5 import care_navigation_directory as cn

    monkeypatch.setenv(wl.FLAG, "true")
    monkeypatch.setattr(cn, "_dispatch_governed_search", lambda db, req: local_rows)
    monkeypatch.setattr(cn._web_lookup, "search_web_providers", lambda **k: web_results)
    return cn


def test_facade_adds_web_results_with_caveat_and_the_link_only_when_asked(monkeypatch):
    web = wl.validate_results([_r(name="کلینیک قلب شیراز", source_url="https://dr-heart.ir/contact")], city="شیراز")
    cn = _facade(monkeypatch, [], web)
    res = cn.query_governed_directory(None, cn.parse_care_nav_request("یه متخصص قلب در شیراز معرفی کن", language="fa"))
    assert res.status == cn.STATUS_VERIFIED and "WEB_SEARCH_ENRICHED" in res.identity_notes
    # Javad 2026-11-19: the link is shown only when the user asks for the source; the unverified caveat always stays
    assert "کلینیک قلب شیراز" in res.user_message and "https://dr-heart.ir/contact" not in res.user_message
    assert cn.UNVERIFIED_WEB_NOTE["fa"] in res.user_message  # untrusted-site note (R-122 wording: where it came from + call first, no doubt)
    asked = cn.query_governed_directory(None, cn.parse_care_nav_request("یه متخصص قلب در شیراز معرفی کن و منبعش را هم بگو", language="fa"))
    assert "https://dr-heart.ir/contact" in asked.user_message


def test_facade_trusted_listing_has_link_only_when_asked_and_no_caveat(monkeypatch):
    web = wl.validate_results([_r()], city="شیراز")
    cn = _facade(monkeypatch, [], web)
    res = cn.query_governed_directory(None, cn.parse_care_nav_request("یه متخصص قلب در شیراز معرفی کن", language="fa"))
    assert "https://www.paziresh24.com/dr/x/" not in res.user_message and cn.UNVERIFIED_WEB_NOTE["fa"] not in res.user_message
    asked = cn.query_governed_directory(None, cn.parse_care_nav_request("یه متخصص قلب در شیراز معرفی کن و منبعش را هم بگو", language="fa"))
    assert "https://www.paziresh24.com/dr/x/" in asked.user_message and cn.UNVERIFIED_WEB_NOTE["fa"] not in asked.user_message


def test_facade_does_not_search_when_governed_has_enough(monkeypatch):
    from backend.app.services.i5 import care_navigation_directory as cn

    rows = [{"id": i, "entity_type": "DOCTOR", "full_name": f"دکتر {i}", "specialty": "قلب", "city": "شیراز", "province": "فارس",
             "record_state": "ACTIVE", "source_system_label": "irimc_member_search", "canonical_directory_key": f"k{i}",
             "last_verified_at": None} for i in (1, 2)]
    called = []
    monkeypatch.setenv(wl.FLAG, "true")
    monkeypatch.setattr(cn, "_dispatch_governed_search", lambda db, req: rows)
    monkeypatch.setattr(cn._web_lookup, "search_web_providers", lambda **k: called.append(1) or [])
    res = cn.query_governed_directory(None, cn.parse_care_nav_request("یه متخصص قلب در شیراز", language="fa"))
    assert res.status == cn.STATUS_VERIFIED and called == []


def test_laboratory_uses_web_search_only_and_keeps_governed_gate_closed(monkeypatch):
    web = wl.validate_results([_r(name="آزمایشگاه نور", specialty="آزمایشگاه", source_url="https://noorlab.ir/")], city="شیراز")
    cn = _facade(monkeypatch, [], web)
    assert cn.LAB_POPULATION_AUTHORIZED is False
    res = cn.query_governed_directory(None, cn.parse_care_nav_request("یه آزمایشگاه در شیراز پیشنهاد بده", language="fa"))
    assert res.status == cn.STATUS_VERIFIED and "آزمایشگاه نور" in res.user_message and "WEB_SEARCH_ONLY" in res.identity_notes
    cn2 = _facade(monkeypatch, [], [])
    none = cn2.query_governed_directory(None, cn2.parse_care_nav_request("یه آزمایشگاه در شیراز پیشنهاد بده", language="fa"))
    assert none.status == cn2.STATUS_NO_VERIFIED


def test_nothing_is_written_to_the_directory(monkeypatch):
    import inspect

    src = inspect.getsource(wl)
    assert "apply_plan" not in src and "db.add" not in src and "session" not in src.lower()


def test_empty_first_search_is_retried_once_with_address_wording(monkeypatch):
    monkeypatch.setenv(wl.FLAG, "true")
    calls = []

    def fake(query, country, client=None):
        calls.append(query)
        return [] if len(calls) == 1 else [_r(source_url="https://clinic.example.ir/")]

    monkeypatch.setattr(wl, "_call_web_search", fake)
    out = wl.search_web_providers(entity="SPECIALIST", specialty="قلب", city="شیراز", province=None)
    assert len(out) == 1 and calls[0] == "متخصص قلب در شیراز" and "پذیرش۲۴" in calls[1]


def test_concatenated_phone_numbers_are_cut_or_rejected():
    from backend.app.services.i5.iran_directory_p24 import clean_landline

    assert clean_landline("0513616609386069075") is None  # 19 digits, not a multiple of 11
    assert clean_landline("0513616609305136166093") == "05136166093"


def test_laboratory_gets_a_third_wording_before_giving_up(monkeypatch):
    monkeypatch.setenv(wl.FLAG, "true")
    calls = []

    def fake(query, country, client=None):
        calls.append(query)
        return [] if len(calls) < 3 else [_r(name="آزمایشگاه نور", source_url="https://noorlab.ir/")]

    monkeypatch.setattr(wl, "_call_web_search", fake)
    out = wl.search_web_providers(entity="LABORATORY", specialty=None, city="شیراز", province=None)
    assert len(out) == 1 and "تشخیص طبی" in calls[2] and len(calls) == 3


@pytest.fixture(autouse=True)
def _no_network_for_page_checks(monkeypatch):
    """Unit tests never read real pages: the page check sees an unreadable page (claims stay «unchecked»)."""
    from backend.app.services.i5 import safe_fetch
    monkeypatch.setattr(safe_fetch, "fetch_page", lambda url, **k: safe_fetch.FetchResult(False, url, reason="test"))


def test_r118_the_iranian_listing_sites_from_the_lab_and_clinic_eval_are_trusted():
    for url in ("https://darmankade.com/lab/1", "https://www.tabibyab.com/x", "https://lab.e-teb.com/y", "https://iranclinics.org/clinic/z"):
        assert wl.is_trusted_url(url, "IR"), url
    assert not wl.is_trusted_url("https://darmankade.com/lab/1", "US")                       # the Iranian list is for Iran only
    assert not wl.is_trusted_url("https://e-teb.com.evil.example/", "IR")                    # a look-alike host is not the site
    assert not wl.is_trusted_url("https://fekrazadeh.ir/x", "IR")                            # other domains stay unlisted until Javad names them
