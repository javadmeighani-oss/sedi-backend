"""R-158 am.2: the exercise MEDIA library - search, Leo's automatic approval (live link + title + popularity), the library store (physio = clinical review
PENDING), the cards below the bubble, the weekly growth. DB-less: a fake session and a fake page fetcher."""
from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from backend.app import models, sedi_copy
from backend.app.services.i5 import exercise_media as em
from backend.app.services.i5.know05 import write_path_guard as wpg
from backend.app.services.i8 import move_library as ml


class _Q:
    def __init__(self, db, model):
        self.db, self.model = db, model

    def filter_by(self, **kw):
        self.kw = kw
        return self

    def filter(self, *a):
        return self

    def first(self):
        for r in self.db.rows.get(self.model, []):
            if all(getattr(r, k, None) == v for k, v in getattr(self, "kw", {}).items()):
                return r
        return None

    def count(self):
        return len(self.db.rows.get(self.model, []))


class FakeDB:
    def __init__(self):
        self.rows: dict = {}
        self._id = 0

    def query(self, model):
        return _Q(self, model)

    def add(self, obj):
        self.rows.setdefault(type(obj), []).append(obj)

    def flush(self):
        for rows in self.rows.values():
            for r in rows:
                if getattr(r, "id", None) is None:
                    self._id += 1
                    r.id = self._id

    @contextmanager
    def begin_nested(self):
        yield


def _page(html: str = "", ok: bool = True, body: bytes = b""):
    return SimpleNamespace(ok=ok, body=(html.encode("utf-8") if html else body), url="https://x", reason="" if ok else "blocked")


YT = "https://www.youtube.com/watch?v=abc123"
GOOD_HTML = '<html><head><meta property="og:title" content="Plank exercise - how to do a perfect plank"></head><body>"viewCount":"250000" "likeCount":"9000" "commentCount":"400"</body></html>'


def _fetch(mapping):
    def get(url):
        for key, val in mapping.items():
            if url.startswith(key):
                return val
        return _page(ok=False)

    return get


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    monkeypatch.setenv(em.SEARCH_FLAG, "1")
    monkeypatch.delenv(em.GROWTH_FLAG, raising=False)
    monkeypatch.delenv(em.MIN_SCORE_ENV, raising=False)


# ---------------------------------------------------------------- the automatic approval
def test_a_live_popular_video_with_the_moves_title_is_approved():
    cand = {"title": "How to do a Plank correctly", "source_url": YT, "kind": "video", "views": 1000, "likes": None, "comments": None}
    v = em.evaluate(cand, "plank", _fetch({YT: _page(GOOD_HTML)}))
    assert v["ok"] and v["kind"] == "video" and v["site"] == "youtube.com"
    assert v["views"] == 250000 and v["popularity_source"] == "page"  # the page's own numbers beat the search result's claim
    assert v["score"] >= em.DEFAULT_MIN_SCORE


@pytest.mark.parametrize("cand,fetch,reason", [
    ({"title": "Plank", "source_url": "http://www.youtube.com/watch?v=a", "views": 10 ** 6}, {}, "host"),  # not https
    ({"title": "Plank", "source_url": "https://evil.example.com/plank", "views": 10 ** 6}, {}, "host"),  # unknown host
    ({"title": "Plank", "source_url": "https://www.google.com/search?q=plank", "views": 10 ** 6}, {}, "host"),  # a search engine is never a source
    ({"title": "Plank", "source_url": YT, "views": 10 ** 6}, {}, "unreachable"),  # dead link
    ({"title": "My morning vlog", "source_url": YT, "views": 10 ** 6}, {YT: _page(GOOD_HTML)}, "title"),  # the result's title does not name the move
    ({"title": "Plank", "source_url": YT, "views": 10 ** 6}, {YT: _page('<title>Cat videos</title>"viewCount":"900000"')}, "title"),  # the PAGE does not name it
    ({"title": "Plank", "source_url": YT, "views": 12, "likes": 1}, {YT: _page('<title>Plank tutorial</title>')}, "popularity"),  # unpopular
])
def test_everything_else_is_rejected_with_its_reason(cand, fetch, reason):
    v = em.evaluate(cand, "plank", _fetch(fetch))
    assert v == {"ok": False, "reason": reason}


def test_a_video_site_that_blocks_robots_is_checked_through_oembed():
    oembed = _page(body=json.dumps({"title": "Perfect Plank tutorial"}).encode("utf-8"))
    cand = {"title": "Perfect Plank tutorial", "source_url": YT, "views": 500000, "likes": 20000, "comments": 300}
    v = em.evaluate(cand, "plank", _fetch({YT: _page(ok=False), "https://www.youtube.com/oembed": oembed}))
    assert v["ok"] and v["popularity_source"] == "search_reported" and v["title"] == "Perfect Plank tutorial"


def test_an_illustrated_reference_page_needs_no_popularity_count():
    url = "https://www.nhs.uk/live-well/exercise/strength-exercises/plank/"
    v = em.evaluate({"title": "Plank exercise", "source_url": url, "views": None}, "plank", _fetch({url: _page("<title>Plank exercise - NHS</title>")}))
    assert v["ok"] and v["kind"] == "image"


def test_titles_are_matched_in_every_language_of_the_library():
    assert em.title_matches("تمرین پلانک در خانه", "plank") and em.title_matches("البلانك", "plank") or em.title_matches("Plank", "plank")
    for lang in ("fa", "ar", "en"):
        for mid in ("plank", "push_up", "quad_set", "arm_circles"):
            assert em.title_matches(sedi_copy.t(f"move.{mid}.name", lang) + " آموزش", mid), (lang, mid)
    assert not em.title_matches("Squat challenge", "plank")


def test_parse_popularity_reads_page_json_and_persian_words():
    assert em.parse_popularity('"viewCount":"1,200","likeCount":"30","commentCount":"4"') == {"views": 1200, "likes": 30, "comments": 4}
    assert em.parse_popularity("۱۲٬۰۰۰ بازدید") == {"views": 12000}
    assert em.parse_popularity("nothing here") == {}


# ---------------------------------------------------------------- the library
def _verdict(move_id="plank", url=YT, kind="video"):
    return {"ok": True, "url": url, "kind": kind, "site": "youtube.com", "title": "Plank tutorial", "views": 250000, "likes": 9000, "comments": 400,
            "score": 450000, "popularity_source": "page", "move_id": move_id}


def test_an_approved_video_is_stored_as_a_verified_pointer_never_eligible():
    db = FakeDB()
    assert em.store(db, _verdict()) is True
    ku = db.rows[models.KnowledgeUnit][0]
    assert ku.domain == em.DOMAIN and ku.knowledge_type == "PROCEDURE" and ku.topic_taxonomy == "exercise_media/plank"
    assert ku.review_state == "APPROVED" and ku.publication_state == "PUBLISHED"
    assert ku.runtime_eligibility == "NOT_ELIGIBLE"  # a pointer, never a statement the model can retrieve
    data = json.loads(db.rows[models.KnowledgeProvenance][0].attribution_data)
    assert data["clinical_review"] == "NOT_REQUIRED" and data["verification"] == "AUTO_LIVE_TITLE_POPULARITY_V1" and data["url"] == YT and data["views"] == 250000
    assert em.store(db, _verdict()) is False  # the same page is stored once


def test_a_physiotherapy_move_is_stored_with_the_clinical_review_pending():
    db = FakeDB()
    assert em.store(db, _verdict("quad_set")) is True
    ku = db.rows[models.KnowledgeUnit][0]
    assert ku.review_state == "IN_REVIEW" and ku.runtime_eligibility == "NOT_ELIGIBLE"
    assert json.loads(db.rows[models.KnowledgeProvenance][0].attribution_data)["clinical_review"] == "PENDING"
    assert em.clinical_state("plank") == "NOT_REQUIRED" and em.clinical_state("quad_set") == "PENDING"


def test_a_rejected_verdict_or_a_failing_session_stores_nothing():
    db = FakeDB()
    assert em.store(db, {"ok": False, "reason": "title"}) is False and em.store(None, _verdict()) is False
    assert em.store(object(), _verdict()) is False  # fail-open
    assert not db.rows


def test_the_writer_is_registered_in_the_write_path_guard():
    assert "exercise_media.py" in wpg.ALLOWED_WRITER_FILES
    from backend.app.services.i5 import repo_write_path_assurance as rwa

    assert "app/services/i5/exercise_media.py" in rwa.PATH_CLASSIFICATION


# ---------------------------------------------------------------- the cards
def _items(monkeypatch, per_move):
    monkeypatch.setattr(em, "_stored_items", lambda db, mid: per_move.get(mid, []))


def _data(url, kind="video", score=1000, title="Plank tutorial"):
    return {"url": url, "kind": kind, "title": title, "score": score}


def test_media_links_are_independent_cards_with_a_blue_link_each(monkeypatch):
    _items(monkeypatch, {"plank": [_data("https://www.youtube.com/watch?v=a", score=9), _data("https://www.aparat.com/v/b", score=5)]})
    out = em.media_links(object(), ["plank"], "fa")
    assert [o["index"] for o in out] == [1, 2] and all(o["kind"] == "video" and o["url"].startswith("https://") for o in out)
    assert out[0]["label"] == out[0]["link_text"] and "youtube.com" in out[0]["label"]
    assert out[0]["title"] == "Plank tutorial" and sedi_copy.t("move.plank.name", "fa") in out[0]["location"]
    assert "note" not in out[0]  # a home move carries no physiotherapy line


def test_a_physiotherapy_card_carries_the_coordinate_with_your_physio_line(monkeypatch):
    _items(monkeypatch, {"quad_set": [_data("https://www.youtube.com/watch?v=q", title="Quad set")]})
    out = em.media_links(object(), ["quad_set"], "en")
    assert out and out[0]["note"] == sedi_copy.t("exercise_media.physio.note", "en")


def test_several_moves_get_one_card_each_and_nothing_is_repeated(monkeypatch):
    same = _data("https://www.youtube.com/watch?v=same")
    _items(monkeypatch, {"plank": [same, _data("https://www.aparat.com/v/p2")], "squat": [same, _data("https://www.aparat.com/v/s2")]})
    out = em.media_links(object(), ["plank", "squat"], "en")
    assert [o["url"] for o in out] == ["https://www.youtube.com/watch?v=same", "https://www.aparat.com/v/s2"]


def test_no_stored_media_means_no_cards():
    assert em.media_links(FakeDB(), ["plank"], "fa") == [] and em.media_links(None, ["plank"], "fa") == [] and em.media_links(FakeDB(), [], "fa") == []


# ---------------------------------------------------------------- chat plumbing
def test_how_to_reply_carries_the_cards_and_the_text_stays_plain(monkeypatch):
    from backend.app.services.i8 import today_chat as tc

    _items(monkeypatch, {"plank": [_data("https://www.youtube.com/watch?v=a")]})
    reply = tc._with_media(object(), 1, "پلانک را چطور انجام بدهم؟", "TEXT", "fa")
    assert reply == "TEXT" and isinstance(reply, tc.LinkedText) and reply.links and reply.links[0]["url"].startswith("https://")
    assert tc._with_media(object(), 1, "سلام", "TEXT", "fa") == "TEXT" and not hasattr(tc._with_media(object(), 1, "سلام", "TEXT", "fa"), "links")


def test_media_targets_for_a_warm_up_question_and_a_how_to():
    assert ml.media_targets(None, 1, "how should I warm up before training?") == ["march_in_place", "arm_circles"]
    assert ml.media_targets(None, 1, "پلانک را چطور انجام بدهم؟") == ["plank"]
    assert ml.media_targets(None, 1, "پلانک") == []  # not a how-to question: no cards


# ---------------------------------------------------------------- the weekly growth
class _Resp:
    def __init__(self, results):
        self.output_text = json.dumps({"results": results})


class _Client:
    def __init__(self, results):
        self.results, self.queries = results, []
        self.responses = self

    def create(self, **kw):
        self.queries.append(kw["input"])
        return _Resp(self.results)


def test_search_is_off_without_its_flag_and_the_query_names_only_the_move(monkeypatch):
    client = _Client([{"title": "Plank", "source_url": YT, "kind": "video", "views": 1, "likes": None, "comments": None}])
    monkeypatch.delenv(em.SEARCH_FLAG)
    assert em.search("plank", client) == [] and client.queries == []
    monkeypatch.setenv(em.SEARCH_FLAG, "1")
    assert len(em.search("plank", client)) == 1
    assert client.queries[0].lower().startswith("plank") and "video" in client.queries[0]


def test_weekly_growth_needs_both_flags_then_searches_evaluates_and_stores(monkeypatch):
    client = _Client([{"title": "How to do a Plank", "source_url": YT, "kind": "video", "views": None, "likes": None, "comments": None},
                      {"title": "Random", "source_url": "https://evil.example.com/x", "kind": "video", "views": 10 ** 7, "likes": None, "comments": None}])
    fetch = _fetch({YT: _page(GOOD_HTML)})
    db = FakeDB()
    monkeypatch.setattr(em, "stored_count", lambda d, m: len([k for k in d.rows.get(models.KnowledgeUnit, []) if k.topic_taxonomy == f"exercise_media/{m}"]))
    assert em.run_weekly_growth(db, client, fetch, ["plank"])["searched"] == 0  # growth flag off
    monkeypatch.setenv(em.GROWTH_FLAG, "1")
    report = em.run_weekly_growth(db, client, fetch, ["plank"])
    assert report["searched"] == 1 and report["found"] == 2 and report["stored"] == 1 and report["rejected"] == {"host": 1}
    assert report["moves"] == [{"move": "plank", "stored": 1}]
    assert em.run_weekly_growth(db, client, fetch, ["plank"])["stored"] == 0  # nothing new the second time


def test_weekly_growth_serves_the_moves_with_the_fewest_items_physiotherapy_first(monkeypatch):
    monkeypatch.setenv(em.GROWTH_FLAG, "1")
    monkeypatch.setenv(em.PER_RUN_ENV, "3")
    seen: list = []
    monkeypatch.setattr(em, "search", lambda mid, client=None: seen.append(mid) or [])
    monkeypatch.setattr(em, "stored_count", lambda d, m: 5 if m == "plank" else 0)
    report = em.run_weekly_growth(FakeDB(), None, None)
    assert report["searched"] == 3 and "plank" not in seen
    assert all(ml.CATEGORY[m] == "physio" for m in seen)


def test_the_weekly_hook_is_silent_without_flags_and_never_raises(monkeypatch):
    assert em.maybe_run_weekly_growth(FakeDB()) is None
    monkeypatch.setenv(em.GROWTH_FLAG, "1")
    monkeypatch.setattr(em, "run_weekly_growth", lambda db, *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert em.maybe_run_weekly_growth(FakeDB()) is None


# ---------------------------------------------------------------- CI only (real Postgres): the CHECK constraints accept the stored pointers
def test_real_database_accepts_media_pointers_and_serves_them(db):
    assert em.store(db, _verdict("plank")) is True and em.store(db, _verdict("quad_set", url="https://www.youtube.com/watch?v=q1")) is True
    db.commit()
    rows = db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.domain == em.DOMAIN).all()
    assert len(rows) == 2 and all(r.runtime_eligibility == "NOT_ELIGIBLE" for r in rows)
    assert {r.review_state for r in rows} == {"APPROVED", "IN_REVIEW"}
    cards = em.media_links(db, ["plank"], "en")
    assert cards and cards[0]["url"] == YT and cards[0]["kind"] == "video"
    assert em.stored_count(db, "plank") == 1


def test_moves_that_found_nothing_rotate_out_of_the_weekly_batch(monkeypatch):
    from datetime import datetime as real

    monkeypatch.setenv(em.GROWTH_FLAG, "1")
    monkeypatch.setenv(em.PER_RUN_ENV, "5")
    monkeypatch.setattr(em, "stored_count", lambda d, m: 0)
    batches: list = []
    for week in ("2026-10", "2026-11", "2026-12"):
        seen: list = []
        monkeypatch.setattr(em, "search", lambda mid, client=None, seen=seen: seen.append(mid) or [])

        class _D(real):
            @classmethod
            def utcnow(cls, week=week):
                y, w = week.split("-")
                return real.fromisocalendar(int(y), int(w), 3)

        monkeypatch.setattr(em, "datetime", _D)
        em.run_weekly_growth(FakeDB(), None, None)
        batches.append(tuple(seen))
    assert len(set(batches)) == 3  # a different batch every week, not the same five forever
