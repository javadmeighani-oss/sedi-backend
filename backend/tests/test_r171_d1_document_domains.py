"""R-171 D1: domain-aware document analysis. Lab tests and imaging reports are recognised in fa/ar/en, each flagged test says what it is about, flagged groups are
counted, the printed conclusion of an imaging report is shown as printed, imaging reports reach the I6 picture - and nothing is invented (unknown names get the
plain line, no ranges of our own, no diagnosis). DB-less: the earlier-documents read and the I6 writes are replaced by small fakes."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i7 import attachments as att
from backend.app.services.i7 import document_domains as dd
from backend.app.services.i7 import health_documents as hd

LANGS = ["fa", "ar", "en"]


# ---- the catalog -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name, want", [
    ("LDL", "ldl"), ("LDL-C", "ldl"), ("LDL Cholesterol", "ldl"), ("ال دی ال", "ldl"),
    ("HDL", "hdl"), ("HDL cholesterol", "hdl"),
    ("Total Cholesterol", "cholesterol"), ("کلسترول", "cholesterol"), ("كوليسترول", "cholesterol"),
    ("Triglycerides", "triglyceride"), ("TG", "triglyceride"), ("تری گلیسرید", "triglyceride"),
    ("HbA1c", "hba1c"), ("Hb A1c", "hba1c"), ("A1C", "hba1c"), ("هموگلوبین گلیکوزیله", "hba1c"),
    ("FBS", "fbs"), ("Fasting Blood Sugar", "fbs"), ("قند ناشتا", "fbs"), ("قند خون ناشتا", "fbs"), ("Glucose", "glucose"), ("Random Blood Glucose", "glucose"), ("سكر الدم", "glucose"), ("قند خون", "glucose"),
    ("Hemoglobin", "hemoglobin"), ("Hb", "hemoglobin"), ("هموگلوبین", "hemoglobin"), ("هيموغلوبين", "hemoglobin"),
    ("WBC", "wbc"), ("White Blood Cells", "wbc"), ("گلبول‌های سفید", "wbc"), ("كريات الدم البيضاء", "wbc"),
    ("Platelet count", "platelet"), ("PLT", "platelet"), ("پلاکت", "platelet"),
    ("MCV", "mcv"),
    ("TSH", "tsh"), ("تی اس اچ", "tsh"), ("Free T4", "t4"), ("FT4", "t4"), ("تیروکسین", "t4"),
    ("Vitamin D", "vitd"), ("25-OH Vitamin D", "vitd"), ("ویتامین D", "vitd"), ("فيتامين د", "vitd"),
    ("Vitamin B12", "b12"), ("B12", "b12"), ("ویتامین ب۱۲", "b12"),
    ("Ferritin", "ferritin"), ("فریتین", "ferritin"),
    ("Calcium", "calcium"), ("کلسیم", "calcium"), ("كالسيوم", "calcium"),
    ("Creatinine", "creatinine"), ("Cr", "creatinine"), ("کراتینین", "creatinine"),
    ("Urea", "urea"), ("BUN", "urea"), ("اوره", "urea"),
    ("eGFR", "egfr"), ("GFR", "egfr"),
    ("ALT", "alt"), ("SGPT", "alt"), ("AST", "ast"), ("SGOT", "ast"),
    ("Alkaline Phosphatase", "alp"), ("ALP", "alp"),
    ("CRP", "crp"), ("hs-CRP", "crp"), ("ESR", "esr"), ("سرعت سدیمانتاسیون", "esr"),
])
def test_a_printed_test_name_maps_to_its_test(name, want):
    assert dd.match_test(name) == want


@pytest.mark.parametrize("name", ["", "Salt intake", "Sodium", "Potassium", "Colour of urine sample report page", "Urine glucose", "گلوکز ادرار", "Stool occult blood", "یک چیز ناشناس", None, "x" * 200])
def test_an_unknown_name_is_never_guessed(name):
    assert dd.match_test(name) is None


def test_every_test_has_a_domain_and_every_text_in_three_languages():
    assert set(dd.TEST_IDS) == {tid for tid in dd.TEST_IDS}
    for tid in dd.TEST_IDS:
        assert dd.domain_of(tid) in dd.DOMAIN_IDS
        for lang in LANGS:
            assert sedi_copy.t(f"doc.test.{tid}", lang).strip() and "{" not in sedi_copy.t(f"doc.test.{tid}", lang)
    for did in dd.DOMAIN_IDS:
        for lang in LANGS:
            assert sedi_copy.t(f"doc.domain.{did}", lang).strip()
    for mid in dd.MODALITY_IDS:
        for lang in LANGS:
            assert sedi_copy.t(f"doc.modality.{mid}", lang).strip()


@pytest.mark.parametrize("parsed, want", [
    ({"document_type": "imaging", "summary": "Screening mammography both breasts", "impression": "BI-RADS 2"}, "mammography"),
    ({"document_type": "imaging", "summary": "ماموگرافی دو طرفه"}, "mammography"),
    ({"document_type": "imaging", "summary": "قياس كثافة العظام DEXA"}, "bone_density"),
    ({"document_type": "imaging", "summary": "تراکم استخوان ستون فقرات"}, "bone_density"),
    ({"document_type": "imaging", "summary": "سونوگرافی شکم و لگن"}, "sonography"),
    ({"document_type": "imaging", "summary": "Pelvic ultrasound"}, "sonography"),
    ({"document_type": "report", "summary": "نوار قلب با ریتم سینوسی"}, "ecg"),
    ({"document_type": "imaging", "summary": "MRI of the lumbar spine"}, "mri_ct"),
    ({"document_type": "imaging", "summary": "رادیوگرافی زانو"}, "xray"),
    ({"document_type": "imaging", "summary": "a scan", "modality": "xray"}, "xray"),
    ({"document_type": "imaging", "summary": "Breast ultrasound", "impression": "BI-RADS 2", "modality": "sonography"}, "sonography"),  # explicit wins (Codex P2)
    ({"document_type": "imaging", "summary": "Echocardiography: normal EF"}, "sonography"),
    ({"document_type": "imaging", "summary": "اکوکاردیوگرافی قلب"}, "sonography"),
    ({"document_type": "imaging", "summary": "Resting ECG, sinus rhythm"}, "ecg"),
    ({"document_type": "imaging", "summary": "ماموگرافی", "modality": "other"}, "mammography"),
    ({"document_type": "imaging", "summary": "a picture of something"}, "other"),
    ({"document_type": "lab_result", "summary": "آزمایش خون"}, None),
    ({"document_type": "other", "summary": "a photo of a cat"}, None),
])
def test_the_imaging_kind_is_recognised(parsed, want):
    assert dd.modality_of(parsed) == want


# ---- the analysis ---------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def no_history(monkeypatch):
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])


LAB = {
    "document_type": "lab_result", "summary": "x", "date": "2026-09-01", "medications": [],
    "findings": [
        {"name": "LDL", "value": "160", "unit": "mg/dL", "flag": "high"},
        {"name": "Hemoglobin", "value": "11.2", "unit": "g/dL", "flag": "low"},
        {"name": "Ferritin", "value": "9", "unit": "ng/mL", "flag": "low"},
        {"name": "HbA1c", "value": "6.4", "unit": "%", "flag": "normal"},
        {"name": "Mystery marker", "value": "3", "unit": "u", "flag": "high"},
    ],
}


@pytest.mark.parametrize("lang", LANGS)
def test_each_flagged_known_test_says_what_it_is_about(no_history, lang):
    out = hd.analyse(None, 1, LAB, attachment_id=None, language=lang, confirmed=True)
    text = out["text"]
    assert sedi_copy.t("doc.test.ldl", lang) in text and sedi_copy.t("doc.test.hemoglobin", lang) in text and sedi_copy.t("doc.test.ferritin", lang) in text
    assert sedi_copy.t("doc.test.hba1c", lang) not in text  # not flagged -> not listed
    unknown = [ln for ln in text.splitlines() if "Mystery marker" in ln]
    assert len(unknown) == 1 and "—" not in unknown[0]  # an unknown name keeps the plain line, nothing invented
    assert sedi_copy.t("doc.analysis.lab.see_doctor", lang) in text
    ids = {d["id"]: d["count"] for d in out["domains"]}
    assert ids == {"lipids": 1, "blood": 1, "vitamins": 1}


@pytest.mark.parametrize("lang", LANGS)
def test_the_groups_line_names_each_group_with_its_count(no_history, lang):
    out = hd.analyse(None, 1, LAB, attachment_id=None, language=lang, confirmed=True)
    for d in ("lipids", "blood", "vitamins"):
        assert sedi_copy.t(f"doc.domain.{d}", lang) in out["text"]


def test_nothing_flagged_means_no_doctor_line_and_no_groups(no_history):
    doc = {**LAB, "findings": [{"name": "LDL", "value": "90", "unit": "mg/dL", "flag": "normal"}]}
    out = hd.analyse(None, 1, doc, attachment_id=None, language="fa", confirmed=True)
    assert sedi_copy.t("doc.analysis.lab.see_doctor", "fa") not in out["text"] and out["domains"] == []


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("confirmed", [True, False])
def test_an_imaging_report_shows_the_kind_and_the_printed_conclusion(no_history, lang, confirmed):
    doc = {"document_type": "imaging", "summary": "Screening mammography", "date": "2026-10-01", "findings": [], "medications": [],
           "modality": "mammography", "impression": "BI-RADS 2, benign finding"}
    out = hd.analyse(None, 1, doc, attachment_id=None, language=lang, confirmed=confirmed)
    text = out["text"]
    assert sedi_copy.t("doc.modality.mammography", lang) in text and "BI-RADS 2, benign finding" in text
    assert sedi_copy.t("doc.analysis.img.see_doctor", lang) in text
    assert sedi_copy.t("doc.analysis.img.saved" if confirmed else "doc.analysis.img.saved_pending", lang) in text
    assert out["modality"] == "mammography"


def test_an_imaging_report_without_a_conclusion_does_not_invent_one(no_history):
    doc = {"document_type": "imaging", "summary": "سونوگرافی شکم", "date": "", "findings": [], "medications": []}
    out = hd.analyse(None, 1, doc, attachment_id=None, language="fa", confirmed=True)
    assert "نتیجهٔ چاپ‌شده" not in out["text"] and out["modality"] == "sonography"


def test_a_prescription_is_unchanged(no_history):
    doc = {"document_type": "prescription", "summary": "x", "date": "2026-11-02", "findings": [], "medications": ["Metformin 500", "Atorvastatin"]}
    out = hd.analyse(None, 1, doc, attachment_id=None, language="en", confirmed=True)
    assert "Metformin 500" in out["text"] and out["modality"] == "" and out["domains"] == []


# ---- the reading contract + the picture ---------------------------------------------------------------------------------------------------------------------
def test_the_reader_keeps_a_valid_modality_and_the_printed_conclusion_and_drops_the_rest():
    ok = att.validate_document_findings('{"document_type":"imaging","summary":"s","modality":"mammography","impression":"BI-RADS 1","findings":[],"medications":[]}')
    assert ok["modality"] == "mammography" and ok["impression"] == "BI-RADS 1"
    bad = att.validate_document_findings('{"document_type":"imaging","summary":"s","modality":"astrology","findings":[],"medications":[]}')
    assert bad["modality"] == "" and bad["impression"] == ""
    lab = att.validate_document_findings('{"document_type":"lab_result","summary":"s","findings":[],"medications":[]}')
    assert lab["modality"] == ""


class _Facts:
    def __init__(self):
        self.written, self.deleted = {}, []


@pytest.fixture()
def facts(monkeypatch):
    f = _Facts()
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, **kw: f.written.__setitem__(key, value))
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: f.deleted.append(key))
    return f


def test_an_imaging_report_goes_to_the_picture_newest_first(facts):
    docs = [
        {"date": "2025-01-10", "type": "imaging", "findings": [], "medications": [], "modality": "mammography", "impression": "BI-RADS 1", "summary": ""},
        {"date": "2026-06-10", "type": "imaging", "findings": [], "medications": [], "modality": "bone_density", "impression": "T-score -1.2", "summary": ""},
    ]
    done = hd._sync_picture(None, 1, docs)
    assert done["imaging_reports"] is True
    line = facts.written["imaging_reports"]
    assert line.index("bone_density") < line.index("mammography") and "T-score -1.2" in line
    assert "lab_results" in facts.deleted and "prescribed_medications" in facts.deleted  # nothing else is invented


def test_forgetting_the_last_report_forgets_the_imaging_fact(facts):
    done = hd._sync_picture(None, 1, [])
    assert done["imaging_reports"] is False and "imaging_reports" in facts.deleted


def test_the_new_key_is_part_of_the_memory_contract_and_the_chat_context():
    from backend.app.services.intelligence import adapters
    from backend.app.services.memory import memory_contract as mc

    assert ("medical", "imaging_reports") in mc.I6_USER_STATED_HEALTH_KEYS
    assert adapters._STATED_HEALTH_LABELS["imaging_reports"] == "documented_imaging_reports"


@pytest.mark.parametrize("lang", LANGS)
def test_the_structured_flagged_list_carries_the_test_and_its_sentence_for_the_app(no_history, lang):
    out = hd.analyse(None, 1, LAB, attachment_id=None, language=lang, confirmed=True)
    by = {f["name"]: f for f in out["flagged"]}
    assert by["LDL"]["test"] == "ldl" and by["LDL"]["what"] == sedi_copy.t("doc.test.ldl", lang)
    assert "test" not in by["Mystery marker"] and "what" not in by["Mystery marker"]  # an unknown name stays plain


@pytest.mark.parametrize("lang", LANGS)
def test_the_lab_result_is_also_given_as_head_and_notes_for_the_card(no_history, lang):
    out = hd.analyse(None, 1, LAB, attachment_id=None, language=lang, confirmed=False)
    assert out["head"] and out["head"] in out["text"]
    assert sedi_copy.t("doc.analysis.lab.see_doctor", lang) in out["notes"]
    assert sedi_copy.t("doc.analysis.lab.saved_pending", lang) in out["notes"] and len(out["notes"]) == 3  # groups + doctor + saved
    plain = hd.analyse(None, 1, {**LAB, "document_type": "prescription", "medications": ["A"]}, attachment_id=None, language=lang, confirmed=True)
    assert plain["head"] == "" and plain["notes"] == [sedi_copy.t("doc.analysis.rx.saved", lang)]  # a prescription has no lab head; its only note is the saved line
