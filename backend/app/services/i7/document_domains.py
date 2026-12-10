"""R-171 D1 - which FIELD a read document belongs to (lab panel / imaging modality), so the plain-words analysis can say what a test is about.

Pure mapping, no model call, no diagnosis, no reference ranges of our own: «out of range» stays exactly what the document printed
(`health_documents.analyse`). The user-facing sentences live in the copy catalog (`doc.test.*`, `doc.domain.*`, `doc.modality.*`; R-043).
Names are matched on the normalised test name in Persian, Arabic and English; an unknown name simply gets no explanation (fail-open)."""
from __future__ import annotations

import re
from typing import Any, Optional

_L = r"(?<![a-z0-9])"  # latin word start
_R = r"(?![a-z0-9])"  # latin word end


def _latin(*words: str) -> str:
    return "|".join(_L + w + _R for w in words)


# (test id, domain id, pattern on the normalised lower-case name). ORDER MATTERS: the first match wins (specific before generic).
_TESTS: tuple = (
    ("hba1c", "sugar", re.compile(_latin("hba1c", "a1c", "hb a1c", "glycated hemoglobin", "glycosylated hemoglobin", "glycohemoglobin") + r"|گلیکوزیله|گلیکوزیلات|هموگلوبین گلیکه|الهيموغلوبين السكري|الهيموجلوبين السكري")),
    ("fbs", "sugar", re.compile(_latin("fbs", "fbg", "fasting glucose", "fasting blood sugar", "fasting blood glucose", "fasting plasma glucose") + r"|قند ناشتا|قند خون ناشتا|گلوکز ناشتا|سكر صائم|سكر الدم الصائم|سكر الدم صائم")),
    ("glucose", "sugar", re.compile(_latin("glucose", "blood sugar", "random glucose", "random blood sugar", "random blood glucose", "rbs", "bs") + r"|قند خون|قند|گلوکز|سكر|جلوكوز|غلوكوز")),
    ("ldl", "lipids", re.compile(_latin("ldl", "ldl c", "ldl cholesterol") + r"|ال دی ال|ال\.دی\.ال|الدي ال")),
    ("hdl", "lipids", re.compile(_latin("hdl", "hdl c", "hdl cholesterol") + r"|اچ دی ال|اچ\.دی\.ال|اتش دی ال")),
    ("triglyceride", "lipids", re.compile(_latin("tg", "tgs", "triglyceride", "triglycerides", "trigs") + r"|تری گلیسرید|تری گلیسیرید|ثلاثي|الدهون الثلاثية")),
    ("cholesterol", "lipids", re.compile(_latin("cholesterol", "chol", "total cholesterol") + r"|کلسترول|کلسترل|كوليسترول")),
    ("tsh", "thyroid", re.compile(_latin("tsh", "thyrotropin") + r"|تی اس اچ|تيروتروبين|الهرمون المنبه للدرقية")),
    ("t4", "thyroid", re.compile(_latin("t4", "ft4", "free t4", "thyroxine", "thyroxin") + r"|تیروکسین|ثيروكسين|تی ۴|تي 4")),
    ("vitd", "vitamins", re.compile(_latin("vitamin d", "vit d", "25 oh", "25 oh vitamin d", "25 hydroxy vitamin d", "25ohd", "25 oh d") + r"|ویتامین (?:د|دی|d)(?![a-z0-9])|فيتامين (?:د|d)(?![a-z0-9])")),
    ("b12", "vitamins", re.compile(_latin("b12", "vitamin b12", "vit b12", "cobalamin") + r"|(?:ویتامین|فيتامين) (?:ب|b) ?(?:12|۱۲|١٢)")),
    ("ferritin", "vitamins", re.compile(_latin("ferritin") + r"|فریتین|فيريتين")),
    ("calcium", "vitamins", re.compile(_latin("calcium", "ca") + r"|کلسیم|كالسيوم")),
    ("egfr", "kidney", re.compile(_latin("egfr", "gfr") + r"|فیلتراسیون گلومرولی|معدل الترشيح")),
    ("creatinine", "kidney", re.compile(_latin("creatinine", "cr", "creat") + r"|کراتینین|كرياتينين")),
    ("urea", "kidney", re.compile(_latin("urea", "bun", "blood urea nitrogen") + r"|اوره|يوريا|اليوريا")),
    ("alt", "liver", re.compile(_latin("alt", "sgpt", "alanine aminotransferase", "alanine transaminase") + r"|آلانین|الانین|ای ال تی")),
    ("ast", "liver", re.compile(_latin("ast", "sgot", "aspartate aminotransferase", "aspartate transaminase") + r"|آسپارتات|اسپارتات|ای اس تی")),
    ("alp", "liver", re.compile(_latin("alp", "alk phos", "alkaline phosphatase") + r"|آلکالین|الکالین|فسفاتاز قلیایی|الفوسفاتاز القلوية")),
    ("hemoglobin", "blood", re.compile(_latin("hemoglobin", "haemoglobin", "hgb", "hb") + r"|هموگلوبین|هموغلوبين|هيموغلوبين|هيموجلوبين")),
    ("wbc", "blood", re.compile(_latin("wbc", "white blood cell", "white blood cells", "leukocyte", "leukocytes", "white cell count") + r"|گلبول سفید|گلبول های سفید|لکوسیت|كريات الدم البيضاء|كريات بيض")),
    ("platelet", "blood", re.compile(_latin("plt", "platelet", "platelets", "platelet count") + r"|پلاکت|الصفائح")),
    ("mcv", "blood", re.compile(_latin("mcv", "mean corpuscular volume") + r"|حجم متوسط گلبول|متوسط حجم")),
    ("crp", "inflammation", re.compile(_latin("crp", "c reactive protein", "c reactive", "hs crp") + r"|سی آر پی|پروتئین واکنشی|بروتين سي التفاعلي")),
    ("esr", "inflammation", re.compile(_latin("esr", "erythrocyte sedimentation rate", "sed rate") + r"|سدیمانتاسیون|ای اس آر|سرعت ترسیب|سرعة الترسيب")),
)

TEST_IDS = tuple(t[0] for t in _TESTS)
DOMAIN_IDS = ("blood", "sugar", "lipids", "thyroid", "vitamins", "kidney", "liver", "inflammation")

_URINE = re.compile(_latin("urine", "urinary", "stool", "csf", "sputum") + r"|(?<![\u0600-\u06ff])(?:ادرار|مدفوع|بول|البراز)(?![\u0600-\u06ff])")
_SEP = re.compile(r"[\s‌\-_/().,:;]+")


def _norm(name: Any) -> str:
    return _SEP.sub(" ", str(name or "").lower()).strip()


def match_test(name: Any) -> Optional[str]:
    """The test id a printed test name stands for, or None (unknown names get no explanation and are never guessed)."""
    n = _norm(name)
    if not n or len(n) > 80 or _URINE.search(n):  # a urine / stool / other specimen is not explained as a blood test
        return None
    for test_id, _domain, pattern in _TESTS:
        if pattern.search(n):
            return test_id
    return None


def domain_of(test_id: Optional[str]) -> Optional[str]:
    for tid, domain, _p in _TESTS:
        if tid == test_id:
            return domain
    return None


# ---- imaging ---------------------------------------------------------------------------------------------------------------------------------
_MODALITIES: tuple = (
    ("mammography", re.compile(_latin("mammography", "mammogram", "mammo", "breast imaging", "birads", "bi rads") + r"|ماموگرافی|ماموگرام|ماموغرافي|ماموجرام|تصوير الثدي|بی ?رادز")),
    ("bone_density", re.compile(_latin("dexa", "dxa", "bmd", "bone density", "bone mineral density", "densitometry") + r"|تراکم استخوان|دانسیتومتری|بونه دنسیتومتری|كثافة العظام|قياس كثافة")),
    ("ecg", re.compile(_latin("ecg", "ekg", "electrocardiogram", "electrocardiography") + r"|نوار قلب|الکتروکاردیوگرافی|تخطيط القلب")),
    ("sonography", re.compile(_latin("ultrasound", "ultrasonography", "sonography", "sono", "doppler", "echocardiography", "echocardiogram", "echo") + r"|سونوگرافی|سونوگرافي|اولتراسوند|دوپلر|دابلر|الموجات فوق الصوتية|سونار|اکوکاردیوگرافی|اکو قلب|ايكو القلب|إيكو")),
    ("mri_ct", re.compile(_latin("mri", "ct", "ct scan", "cat scan", "magnetic resonance", "computed tomography") + r"|ام آر آی|سی تی اسکن|سی تی|الرنين المغناطيسي|المقطعي|الطبقي")),
    ("xray", re.compile(_latin("x ray", "xray", "radiograph", "radiography") + r"|رادیوگرافی|عکس رادیولوژی|عکس ساده|اشعه ایکس|الأشعة السينية|اشعة سينية")),
)

MODALITY_IDS = tuple(m[0] for m in _MODALITIES) + ("other",)


def modality_of(parsed: dict) -> Optional[str]:
    """The imaging kind of a read document (from the vision model's own `modality`, else words in its summary/impression); None when it is not imaging."""
    doc_type = str(parsed.get("document_type") or "")
    explicit = str(parsed.get("modality") or "").strip()
    if explicit in MODALITY_IDS and explicit != "other":  # the reader's own answer wins over incidental words («BI-RADS» in a breast ultrasound)
        return explicit
    text = " ".join(_norm(parsed.get(k)) for k in ("modality", "summary", "impression"))
    for mid, pattern in _MODALITIES:
        if pattern.search(text):
            return mid
    if explicit == "other":
        return "other"
    if doc_type == "imaging":
        return "other"
    return None
