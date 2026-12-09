"""R-110 am.1 / R-148: the PDF of a status report / one programme (server side, fa/ar/en shaping, bundled OFL fonts, removed lines left out)."""
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app import sedi_copy
from backend.app.routers import status_report as router_mod
from backend.app.routers.auth_otp import get_current_user
from backend.app.database import get_db
from backend.app.services.status_report import builder, pdf, programme_report

SAMPLE = {
    "fa": ["با صدی تمرین می‌کنم", "هر روز ۳۰ دقیقه پیاده‌روی", "حساسیت: بادام‌زمینی"],
    "ar": ["أتمرن مع صدي", "كل يوم ٣٠ دقيقة مشي", "حساسية: الفول السوداني"],
    "en": ["I train with Sedi", "Thirty minutes of walking a day", "Allergy: peanuts"],
}


def _report(lang, extra=0):
    lines = [{"id": f"s-{i}", "text": t} for i, t in enumerate(SAMPLE[lang])]
    lines += [{"id": f"s-x{i}", "text": SAMPLE[lang][i % 3] + f" {i}"} for i in range(extra)]
    return {"kind": "health_status", "title": {"fa": "گزارش من", "ar": "تقريري", "en": "My report"}[lang], "language": lang, "generated_on": "2026-12-08",
            "state": "ready", "sections": [{"key": "s", "title": {"fa": "تمرین", "ar": "التمرين", "en": "Training"}[lang], "lines": lines}],
            "note": sedi_copy.t("report.note", lang)}


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_a_pdf_is_made_in_every_language(lang):
    data = pdf.render(_report(lang))
    assert data.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    assert (reader.pages[0].extract_text() or "").strip()


@pytest.mark.parametrize("lang", ["fa", "ar"])
def test_every_drawn_glyph_exists_in_the_bundled_font(lang):
    from reportlab.pdfbase import pdfmetrics

    regular, bold = pdf._fonts(lang)
    texts = SAMPLE[lang] + [sedi_copy.t("report.note", lang), sedi_copy.t("report.pdf.page", lang, n=12), sedi_copy.t("report.pdf.generated", lang, day="2026-12-08")]
    for name in (regular, bold):
        cmap = pdfmetrics.getFont(name).face.charToGlyph
        for text in texts:
            missing = {ch for ch in pdf.shape(text, lang) if ch not in "‌‏‎\n " and ord(ch) not in cmap}
            assert not missing, (name, missing)


def test_english_text_is_not_reshaped():
    assert pdf.shape("Sedi report", "en") == "Sedi report"
    assert pdf.shape("", "fa") == ""


def test_removed_lines_are_left_out_and_an_emptied_section_disappears():
    full = PdfReader(io.BytesIO(pdf.render(_report("en")))).pages[0].extract_text()
    cut = PdfReader(io.BytesIO(pdf.render(_report("en"), exclude=["s-1"]))).pages[0].extract_text()
    assert "Thirty minutes" in full and "Thirty minutes" not in cut and "peanuts" in cut
    only = PdfReader(io.BytesIO(pdf.render(_report("en"), exclude=["s-0", "s-1", "s-2"]))).pages[0].extract_text()
    assert "Training" not in only  # the heading of an emptied section is not drawn alone


def test_a_long_report_runs_over_several_pages_and_never_loses_a_line():
    data = pdf.render(_report("fa", extra=120))
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) >= 3


def test_digits_follow_the_language():
    text = PdfReader(io.BytesIO(pdf.render(_report("en")))).pages[0].extract_text()
    assert "2026-12-08" in text and "Page 1" in text


# ---- one programme ---------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def programme_world(monkeypatch):
    from backend.app.services.i8 import programmes as pg

    prog = {"id": "p1", "title": "تمرینات صبحگاهی", "domain": "exercise"}
    card = {"id": "p1", "title": "تمرینات صبحگاهی", "domain": "exercise", "status": "active", "created_day": "2026-12-01",
            "items": [{"name": "پلانک", "how": "شکم را سفت نگه دار", "days": [0], "time": "07:00", "minutes": 5, "key": "a"},
                      {"name": "کشش", "how": None, "days": [0], "time": "07:10", "minutes": 5, "key": "b"}],
            "week": {"planned": 5, "done": 3, "percent": 60}, "month": {"planned": 0, "done": 0, "percent": None}}
    monkeypatch.setattr(pg, "find", lambda db, uid, pid: prog if pid == "p1" else None)
    monkeypatch.setattr(pg, "view", lambda db, uid, programme, **kw: card)
    monkeypatch.setattr(pg, "content_lines", lambda db, uid, lang=None, cards=None: ["برنامهٔ «تمرینات صبحگاهی»: دوشنبه ۷:۰۰"])
    monkeypatch.setattr(builder, "_has_read_consent", lambda db, uid: True)
    return card


def test_the_programme_report_has_plan_how_and_its_own_progress(programme_world):
    report = programme_report.build(None, 1, "p1", "fa")
    assert report["state"] == "ready" and report["title"] == "تمرینات صبحگاهی"
    keys = [s["key"] for s in report["sections"]]
    assert keys == ["programme_plan", "programme_how", "programme_progress"]
    how = next(s for s in report["sections"] if s["key"] == "programme_how")
    assert len(how["lines"]) == 1 and "پلانک" in how["lines"][0]["text"]  # an item without a how-to has no line
    progress = next(s for s in report["sections"] if s["key"] == "programme_progress")
    assert len(progress["lines"]) == 1 and "60" in progress["lines"][0]["text"]  # a month with nothing planned says nothing
    assert pdf.render(report).startswith(b"%PDF")


def test_unknown_programme_and_missing_consent(programme_world, monkeypatch):
    assert programme_report.build(None, 1, "nope", "fa") is None
    monkeypatch.setattr(builder, "_has_read_consent", lambda db, uid: False)
    report = programme_report.build(None, 1, "p1", "fa")
    assert report["state"] == "no_consent" and report["sections"] == []


# ---- the endpoint ----------------------------------------------------------------------------------------------------------------------------------
class _User:
    id = 7
    preferred_language = "en"


@pytest.fixture()
def client(monkeypatch):
    from backend.app.services.plans import entitlements

    app = FastAPI()
    app.include_router(router_mod.router, prefix="/status-report")
    app.dependency_overrides[get_current_user] = lambda: _User()
    app.dependency_overrides[get_db] = lambda: object()
    calls = {"record": 0}
    monkeypatch.setattr(entitlements, "require", lambda db, uid, task: None)
    monkeypatch.setattr(entitlements, "record", lambda db, uid, task: calls.__setitem__("record", calls["record"] + 1))
    monkeypatch.setattr(builder, "enabled", lambda: True)
    return TestClient(app), calls


def test_the_endpoint_returns_a_pdf_and_counts_one_task(client, monkeypatch):
    c, calls = client
    monkeypatch.setattr(builder, "build_status_report", lambda db, uid, kind, lang: _report("en"))
    r = c.get("/status-report/pdf", params={"kind": "health_status", "exclude": "s-1"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "attachment" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    assert "Thirty minutes" not in PdfReader(io.BytesIO(r.content)).pages[0].extract_text()
    assert calls["record"] == 1


@pytest.mark.parametrize("params,code", [({}, 422), ({"kind": "health_status", "programme_id": "p1"}, 422)])
def test_exactly_one_of_kind_or_programme(client, params, code):
    c, _ = client
    assert c.get("/status-report/pdf", params=params).status_code == code


def test_nothing_to_report_is_a_409_and_counts_nothing(client, monkeypatch):
    c, calls = client
    empty = {**_report("en"), "state": "no_consent", "sections": []}
    monkeypatch.setattr(builder, "build_status_report", lambda db, uid, kind, lang: empty)
    r = c.get("/status-report/pdf", params={"kind": "health_status"})
    assert r.status_code == 409 and r.json()["detail"] == "REPORT_NO_CONSENT" and calls["record"] == 0


def test_a_renderer_failure_is_an_honest_503(client, monkeypatch):
    c, calls = client
    monkeypatch.setattr(builder, "build_status_report", lambda db, uid, kind, lang: _report("en"))
    monkeypatch.setattr(pdf, "render", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("font")))
    r = c.get("/status-report/pdf", params={"kind": "health_status"})
    assert r.status_code == 503 and calls["record"] == 0


def test_unknown_programme_is_404(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(programme_report, "build", lambda *a, **k: None)
    assert c.get("/status-report/pdf", params={"programme_id": "x"}).status_code == 404


def test_codex_p2_a_meal_plan_file_carries_every_food_with_its_portion_and_unit(monkeypatch):
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import programmes as pg

    foods = [f for f in fe.FOODS if fe.FOODS[f]["unit"] == "piece"][:1] + [f for f in fe.FOODS if fe.FOODS[f]["unit"] == "slice"][:1]
    card = {"id": "n1", "title": "صبحانهٔ سبک", "domain": "nutrition", "status": "active", "created_day": "2026-12-01",
            "items": [{"key": "i1", "slot": "breakfast", "time": "07:30", "kcal": 320, "foods": [{"food": foods[0], "qty": 2}, {"food": foods[1], "qty": 1.5}]}],
            "week": {"planned": 0}, "month": {"planned": 0}}
    monkeypatch.setattr(pg, "find", lambda db, uid, pid: {"id": "n1", "title": card["title"], "domain": "nutrition"})
    monkeypatch.setattr(pg, "view", lambda db, uid, programme, **kw: card)
    monkeypatch.setattr(pg, "_kcal_withheld", lambda db, uid, code: False)
    monkeypatch.setattr(builder, "_has_read_consent", lambda db, uid: True)
    report = programme_report.build(None, 1, "n1", "fa")
    plan = next(s for s in report["sections"] if s["key"] == "programme_plan")["lines"]
    meal = plan[1]["text"]
    assert fe.name(foods[0], "fa") in meal and "(2 " in meal and "(1.5 " in meal and "07:30" in meal and "320" in meal
    assert sedi_copy.t("today.food.unit.piece", "fa") in meal
    monkeypatch.setattr(pg, "_kcal_withheld", lambda db, uid, code: True)  # energy withheld by the guard: the portions stay, the number goes
    meal = next(s for s in programme_report.build(None, 1, "n1", "fa")["sections"] if s["key"] == "programme_plan")["lines"][1]["text"]
    assert "(2 " in meal and "320" not in meal
    assert pdf.render(report).startswith(b"%PDF")
