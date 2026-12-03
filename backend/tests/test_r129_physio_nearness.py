"""R-129 (Javad 2026-12-04, knee-pain pilot chat): physiotherapy is ordered by NEARNESS to the user's neighbourhood and SHOWS the distance;
the reasons (area, cause, onset, doctor referral, pattern) are remembered in I6 and shown again. Metro / route link / travel question are
OUT of scope by Javad's decision (the distance is enough)."""
import json
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.care_journey import preferences as prefs
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import site_readers as sr
from backend.app.services.knowledge import llm_memory_extractor_v2 as ex
from backend.tests.test_r114_site_readers import _page  # noqa: F401
from backend.tests.test_r120_am2_local_doctors_care import _doc, _fresh, _p24  # noqa: F401  (autouse fixture + page builders)

TP = (35.73, 51.53)  # Tehranpars


def _dr(name, address, lat, lon, avg, count):
    place = {"address": address, "city": {"name": "تهران", "slug": "tehran"}}
    if lat is not None:
        place["coordinates"] = {"latitude": lat, "longitude": lon}
    return {"fullName": name, "profileRoute": "/doctor/" + name.replace(" ", "-") + "/Ab" + str(count), "specialityLabel": "فیزیوتراپی",
            "places": [place], "rate": {"count": count, "rateAverage": avg, "percent": 90, "recommend": 90}, "nextFreeTimes": {"general": {"fullTextDisplay": "فردا"}}}


def _physio_site():
    """Physiotherapy is listed by Doctoreto only (the live check of 2026-11-25): the first page of Tehran, best rated far away, near ones less rated."""
    items = [_dr("دکتر نزدیک", "تهرانپارس، فلکه سوم", 35.735, 51.535, 4.2, 40),               # ~0.7 km
             _dr("دکتر پاسداران", "پاسداران", 35.80, 51.45, 4.95, 900),                         # ~11 km, the best rated
             _dr("دکتر پیروزی", "خیابان پیروزی", 35.72, 51.51, 4.6, 200),                       # ~2 km
             _dr("دکتر شریعتی", "شریعتی", 35.76, 51.43, 4.9, 500),                              # ~9 km
             _dr("دکتر نارمک", "نارمک", 35.74, 51.50, 4.5, 120),                                # ~3 km
             _dr("دکتر بی نقشه", "تهران، جایی", None, None, 5.0, 1000),                         # no map point
             _dr("دکتر محله", "تهرانپارس، خیابان ۱۹۶", *TP, 4.0, 30)]                           # in the neighbourhood
    queries = [{"queryKey": ["doctors", "list", "plp", {"specialitySlug": "physiotherapist"}], "state": {"data": {"data": items, "pagination": {"total": len(items)}}}}]
    body = _page({"props": {"pageProps": {"dehydratedState": {"queries": queries}}}})
    url = dict(sr.listing_urls("فیزیوتراپی", "تهران"))["doctoreto.com"]
    return lambda u: SimpleNamespace(ok=u == url, reason="" if u == url else "http_404", body=body if u == url else b"")


def _p(name, lat, lon, rating=4.5, count=50):
    return sr.SiteProvider(site="paziresh24.com", name=name, lat=lat, lon=lon, rating=rating, rating_count=count, city="تهران")


# --- distance helpers ---------------------------------------------------------------------------------------------------------------------------
def test_distance_is_one_decimal_and_never_a_guess():
    assert sr.distance_km(_p("a", 35.735, 51.535), TP) == pytest.approx(0.7, abs=0.1)
    assert sr.distance_km(_p("b", None, None), TP) is None and sr.distance_km(_p("c", 35.7, 51.5), None) is None


def test_nearest_first_orders_by_whole_kilometre_then_trust_and_puts_unlocated_last():
    far_best = _p("far_best", 35.80, 51.45, 4.95, 900)
    near_low = _p("near_low", 35.735, 51.535, 4.0, 20)
    near_high = _p("near_high", 35.731, 51.531, 4.9, 400)  # same kilometre as near_low: the better rated first
    mid = _p("mid", 35.72, 51.51, 4.6, 200)
    unknown = _p("unknown", None, None, 5.0, 2000)
    out = sr.nearest_first([far_best, unknown, mid, near_low, near_high], TP)
    assert [p.name for p in out] == ["near_high", "near_low", "mid", "far_best", "unknown"]
    assert [p.name for p in sr.nearest_first([far_best, mid], None)] == ["far_best", "mid"]  # no centre: the order is kept


# --- provider_rows ----------------------------------------------------------------------------------------------------------------------------------
def test_physiotherapy_rows_are_nearest_first_with_their_distance_and_no_far_replacement():
    rows = sr.provider_rows("فیزیوتراپی", "تهران", area="تهرانپارس", fetch=_physio_site())
    names = [r["name"] for r in rows]
    assert len(rows) == 5 and set(names[:2]) == {"دکتر محله", "دکتر نزدیک"}     # the neighbourhood's own doctors first (same kilometre: better rated first)
    kms = [r["distance_km"] for r in rows]
    assert all(isinstance(k, float) for k in kms) and kms == sorted(kms) and kms[0] < 1.0   # nearest first, every row shows its distance
    assert "دکتر پاسداران" not in names and "دکتر بی نقشه" not in names        # the farthest (best rated) and the unlocated stay out of the five
    assert not any(r.get("worth_far") for r in rows)


def test_a_non_physio_specialty_keeps_the_rating_first_order_and_still_carries_distance():
    base = "https://www.paziresh24.com/s/tehran/cardiovascular/"
    items = [_doc(1, "تهرانپارس، فلکه دوم", 35.735, 51.535, star=4.0, count=30), _doc(2, "ونک", 35.76, 51.41, star=4.9, count=800)]
    fetch = lambda u: SimpleNamespace(ok=u == base, reason="", body=_p24(items))  # noqa: E731
    rows = sr.provider_rows("قلب", "تهران", area="تهرانپارس", fetch=fetch, only_area=False)
    assert rows and all("distance_km" in r for r in rows)


def test_without_a_neighbourhood_there_is_no_distance_and_no_reorder():
    rows = sr.provider_rows("فیزیوتراپی", "تهران", fetch=_physio_site())
    assert rows and all(r["distance_km"] is None for r in rows)


# --- the note text (3 languages) -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, km, expected", [("fa", 3.5, "حدود ۳٫۵ کیلومتر تا تهرانپارس"), ("fa", 12.0, "حدود ۱۲ کیلومتر تا تهرانپارس"),
                                                 ("en", 3.5, "About 3.5 km from تهرانپارس"), ("en", 0.4, "Less than a kilometre from تهرانپارس"),
                                                 ("ar", 2.0, "حوالي ٢ كم من تهرانپارس"), ("fa", 0.4, "کمتر از یک کیلومتر تا تهرانپارس")])
def test_the_distance_note_is_in_the_users_language(lang, km, expected):
    req = cn.CareNavRequest(entity=cn.CareNavEntity.SPECIALIST, specialty_or_service="فیزیوتراپی", city="تهران", area="تهرانپارس", language=lang)
    note = cn._note_of({"distance_km": km}, req)
    digits = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹") if lang == "fa" else (str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩") if lang == "ar" else {})
    assert note is not None and expected.translate(digits) in note.translate(digits)


def test_no_note_without_a_distance_and_home_wording_without_an_area():
    req = cn.CareNavRequest(entity=cn.CareNavEntity.SPECIALIST, specialty_or_service="فیزیوتراپی", city="تهران", language="fa")
    assert cn._note_of({}, req) is None and cn._note_of({"distance_km": None}, req) is None
    assert "محل سکونتت" in cn._note_of({"distance_km": 4.0}, req)


def test_the_worth_line_is_kept_after_the_distance():
    req = cn.CareNavRequest(entity=cn.CareNavEntity.SPECIALIST, specialty_or_service="قلب", city="تهران", area="تهرانپارس", language="fa")
    note = cn._note_of({"distance_km": 8.0, "worth_far": True, "rating_avg": 4.9, "rating_count": 300}, req)
    assert note.startswith("حدود ۸ کیلومتر".replace("۸", "8")) or "کیلومتر" in note
    assert "ارزش ویزیت" in note


def test_catalog_keys_exist_in_three_languages():
    for key in ("care_nav.distance", "care_nav.distance_home", "care_nav.distance_lt1", "care_nav.distance_lt1_home"):
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(key, lang, km="3", area="X").strip()


# --- reasons in memory (R-129) ----------------------------------------------------------------------------------------------------------------
def test_the_physio_slots_exist_and_the_extractor_is_told_about_them():
    assert prefs.SLOTS["physio"] == ("body_area", "cause", "onset", "referral", "pattern")
    assert "physio: body_area, cause, onset, referral, pattern" in ex._preferences_instruction()


def test_the_extractor_accepts_the_stated_reasons_and_drops_what_is_not_quoted():
    message = "دکتر برای من فیزیوتراپی نوشته، درد زانو دارم از دو هفته پیش بعد از ورزش"
    raw = json.dumps({"preferences": [
        {"field": "physio", "slot": "body_area", "value": "زانو", "evidence": "درد زانو دارم"},
        {"field": "physio", "slot": "referral", "value": "با تجویز پزشک", "evidence": "دکتر برای من فیزیوتراپی نوشته"},
        {"field": "physio", "slot": "onset", "value": "دو هفته پیش", "evidence": "از دو هفته پیش"},
        {"field": "physio", "slot": "cause", "value": "ضربه", "evidence": "این جمله در پیام نیست"},   # no quote: dropped
        {"field": "physio", "slot": "mood", "value": "x", "evidence": "درد زانو دارم"},                  # unknown slot: dropped
    ]}, ensure_ascii=False)
    got = ex.parse_preferences(raw, message)
    assert got == {"physio": {"body_area": "زانو", "referral": "با تجویز پزشک", "onset": "دو هفته پیش"}}


def test_the_remembered_line_lists_the_reasons_in_slot_order():
    known = {"onset": "دو هفته پیش", "body_area": "زانو", "referral": "با تجویز پزشک"}
    line = prefs.remembered_line("physio", known, "fa")
    assert line.index("زانو") < line.index("دو هفته پیش") < line.index("با تجویز پزشک")


def test_the_results_block_starts_with_what_sedi_remembers_for_physiotherapy(monkeypatch):
    from backend.app.services.care_journey import journey as jr

    monkeypatch.setattr(jr, "enabled", lambda: True)
    monkeypatch.setattr(jr, "tier_for", lambda text, lang: "routine")
    monkeypatch.setattr(jr, "_journey_open", lambda db, uid: True)
    monkeypatch.setattr(prefs, "known", lambda db, uid, field, lang="fa": {"body_area": "زانو", "referral": "با تجویز پزشک"} if field == "physio" else {})
    out = jr.results_block(object(), 1, "میخواهم برای من فیزیوتراپی خوب معرفی کنی", "fa", explanations=["درد زانو دارم"])
    assert out and out.startswith(prefs.remembered_line("physio", {"body_area": "زانو", "referral": "با تجویز پزشک"}, "fa"))
    # a doctor request of another field never gets the physiotherapy memory line
    monkeypatch.setattr(prefs, "known", lambda db, uid, field, lang="fa": {"body_area": "زانو"})
    other = jr.results_block(object(), 1, "یه متخصص قلب خوب پیدا کن", "fa", explanations=None)
    assert other is None or "زانو" not in other
