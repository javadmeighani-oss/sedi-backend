"""Canonical Chat-facing facade for I5 governed care-directory authority.

This module MUST NOT implement a second directory store or query engine.
It only:
  1) detects care-navigation intent (application-side);
  2) dispatches to the existing governed I5 directory service;
  3) maps hits into one Chat contract / explicit NO_VERIFIED fail-safe;
  4) provides server-side authority guards (RAG/Memory/I8/I10 ≠ SoT).

Underlying governed implementation (current V1): iran_directory_service.
Chat MUST NOT import that module directly.
"""
from __future__ import annotations

import dataclasses
import logging
import re
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

# Private governed backend — Chat/orchestrator import THIS facade only.
from backend.app.services.i5 import iran_directory_service as _governed_directory
from backend.app.services.i5.iran_directory_source_manifest import SOURCE_MANIFEST
from backend.app import sedi_copy
from backend.app.services.i5 import directory_web_lookup as _web_lookup
from backend.app.services.i5 import site_readers as _site_readers
from backend.app.services.i5 import iran_places as _places
from backend.app.services.i5 import specialty_lexicon as _spec

logger = logging.getLogger(__name__)

PACKAGE_ID = "I5-DIRECTORY-CHAT-FAILSAFE-01"
CANONICAL_AUTHORITY = "I5_GOVERNED_CARE_DIRECTORY"
STATUS_VERIFIED = "VERIFIED_DIRECTORY_RESULT"
STATUS_NO_VERIFIED = "NO_VERIFIED_DIRECTORY_RESULT"
PERSONAL_PROVIDER_CONTEXT = "PERSONAL_PROVIDER_CONTEXT"
GOVERNED_DIRECTORY_PROVIDER = "GOVERNED_DIRECTORY_PROVIDER"

GOVERNED_DIRECTORY_DISCLAIMER = _governed_directory.ENDORSEMENT_DISCLAIMER

# Laboratory V1 population is not authorized — never surface labs as verified.
LAB_POPULATION_AUTHORIZED = any(
    bool(meta.get("ALLOWED_FOR_V1_POPULATION"))
    and "LABORATORY" in (meta.get("ENTITY_FAMILIES") or ())
    for meta in SOURCE_MANIFEST.values()
)


class CareNavEntity(str, Enum):
    SPECIALIST = "SPECIALIST"
    HOSPITAL = "HOSPITAL"
    SPECIALTY_CENTER = "SPECIALTY_CENTER"
    LABORATORY = "LABORATORY"
    PHARMACY = "PHARMACY"  # J3-a: found ONLINE only (no governed pharmacy list exists, R-093)
    SERVICE = "SERVICE"  # R-122 am.1: pool, gym, yoga, trainer, hydrotherapy, massage, nutrition coach, beauty salon, shops - ONLINE only


@dataclass(frozen=True)
class CareNavRequest:
    entity: CareNavEntity
    specialty_or_service: Optional[str] = None
    city: Optional[str] = None
    province: Optional[str] = None
    name_hint: Optional[str] = None
    area: Optional[str] = None  # neighbourhood / district (R-089), e.g. «تهران‌پارس»
    language: str = "en"
    authenticated_user_id: Optional[int] = None
    target_health_subject_id: Optional[int] = None
    target_subject_kind: Optional[str] = None
    limit: int = 5
    wants_sources: bool = False
    qualifiers: tuple = ()  # J3-a: («24h», «high_rating») read from the user's words; used in the online search and ranking
    exclude_keys: tuple = ()  # R-116 «next five»: site-reader keys of the doctors already introduced
    exclude_names: tuple = ()  # ... and the names of EVERY doctor already introduced (any source), never shown again


@dataclass(frozen=True)
class VerifiedDirectoryIdentity:
    """One structured governed directory hit — fields sourced from backend rows."""

    directory_record_id: int
    entity_type: str
    canonical_name: str
    canonical_directory_key: str
    specialty_or_service: Optional[str]
    city: Optional[str]
    province: Optional[str]
    source_system_label: Optional[str]
    record_state: str
    last_verified_at: Optional[str]
    endorsement_disclaimer: str
    is_clinical_authority: bool = False
    is_knowledge_unit: bool = False
    authority: str = GOVERNED_DIRECTORY_PROVIDER
    phone: Optional[str] = None
    address: Optional[str] = None
    rating_avg: Optional[float] = None
    rating_count: Optional[int] = None
    satisfaction_percent: Optional[int] = None
    source_url: Optional[str] = None  # set only for transient web-search results
    web_trusted: Optional[bool] = None
    # J3-b (D-407): facts confirmed against the result's own page
    phone_status: Optional[str] = None  # verified | unchecked (page unreadable) | None
    visit_days: tuple = ()
    next_turn: Optional[str] = None
    checked_on: Optional[str] = None
    why: tuple = ()
    note: Optional[str] = None  # R-120 am.2: «farther away, but worth the visit» for the one clearly better doctor outside the neighbourhood


@dataclass(frozen=True)
class CareNavResult:
    status: str
    entity: CareNavEntity
    identities: tuple[VerifiedDirectoryIdentity, ...] = ()
    reason_code: str = STATUS_NO_VERIFIED
    user_message: str = ""
    package_id: str = PACKAGE_ID
    authority: str = CANONICAL_AUTHORITY
    lab_population_authorized: bool = LAB_POPULATION_AUTHORIZED
    identity_notes: tuple[str, ...] = ()
    links: tuple = ()  # R-107 am.3: [{label, url, kind, host}] shown OUTSIDE the bubble (built only from verified results / the directory's own search pages)
    intro_state: Optional[dict] = None  # R-116 «next five»: what was introduced (request + keys + names), kept with the stored turn


# --- Intent detection (application-side; not prompt-only) ---

_SPECIALIST_PAT = re.compile(
    r"\b("
    r"doctor|specialist|physician|neurologist|cardiologist|oncologist|dentist|"
    r"پزشک|دکتر|متخصص|فوق\s*تخصص|دندان\s*پزشک|دندانپزشک|دندان‌پزشک|"
    r"طبيب|دكتور|اخصائي|أخصائي"
    r")\b",
    re.I,
)
_HOSPITAL_PAT = re.compile(r"\b(hospital|بیمارستان|مستشفى)\b", re.I)
_CENTER_PAT = re.compile(
    r"\b("
    r"specialty\s*center|medical\s*center|clinic|"
    r"مرکز\s*تخصصی|مرکز\s*درمانی|کلینیک|"
    r"مركز\s*طبي|عيادة"
    r")\b",
    re.I,
)
_LAB_PAT = re.compile(r"\b(laboratory|lab\b|آزمایشگاه|مختبر)\b", re.I)
# R-119 (Javad 2026-11-25): physiotherapy is found like any clinic - the word alone (فیزیوتراپی / فیزیوتراپ / physio / العلاج الطبيعي) names the kind of place
_PHYSIO_PAT = re.compile(r"فیزیو\s*تراپ|طب\s*فیزیکی|physiotherap|\bphysio\b|physical\s*therap|العلاج\s*الطبيعي|علاج\s*طبيعي|معالج\s*طبيعي", re.I)
_SERVICE_ASK = re.compile(
    r"معرفی|پیدا\s*(?:کن|کنی|کنید)|پیشنهاد\s*(?:بده|بدی|کن|می)|سراغ\s*دار|می[\s‌]*شناسی|میشناسی|کجا\s*(?:برم|بروم|هست|خوبه|است|بخرم|بگیرم|پیدا)|"
    r"\b(?:recommend|find|suggest|where\s+(?:can|is|should))\b|أين|اقترح|ابحث|رشح",
    re.I,
)
_SERVICE_NEAR = re.compile(r"نزدیک|\bnear(?:by)?\b|قريب|قرب", re.I)
# a question or a wish makes «near» an ask: «استخر نزدیک تهرانپارس؟», «یه باشگاه نزدیک خونه می‌خوام», "any gym near me?"
_SERVICE_QUESTION = re.compile(r"[?؟]|می[\s‌]*خوا(?:م|هم)|میخوا(?:م|هم)|لازم\s*دارم|\b(?:i\s+need|i\s+want|looking\s+for|any)\b|أريد|اريد|أبحث", re.I)
_PHARMACY_PAT = re.compile(r"\b(pharmacy|pharmacies|داروخانه|دارو\s*خانه|صيدلية|صيدليه|صيدلية)\b|داروخانه", re.I)
_CARE_NAV_VERB = re.compile(
    r"\b("
    r"find|recommend|suggest|near|nearby|introduce|list|search|look\s*up|"
    r"پیدا|معرفی|پیشنهاد|نزدیک|جستجو|لیست|"
    r"ابحث|اقترح|قرب|قريب"
    r")\b|"
    r"(یه|یک|any|یک\s*تا)\s+(دکتر|پزشک|doctor)",
    re.I,
)
_LOCATION_CITY = re.compile(
    r"\b(?:in|near|around|at|در|نزدیک|فی)\s+([A-Za-z\u0600-\u06FF]{2,40})\b",
    re.I,
)
_PROVINCE_HINT = re.compile(
    r"\b(province|استان|محافظة)\s*[:=]?\s*([A-Za-z\u0600-\u06FF]{2,40})\b",
    re.I,
)
_SPECIALTY_HINT = re.compile(
    r"\b("
    r"neurology|neurologist|cardiology|cardiologist|oncology|oncologist|"
    r"endocrinology|endocrinologist|pulmonology|pulmonologist|psychiatry|psychiatrist|"
    r"orthopedics|orthopedic|dermatology|dermatologist|"
    r"gastroenterology|gastroenterologist|urology|urologist|nephrology|nephrologist|"
    r"dentist|dental|دندان\s*پزشک|دندانپزشک|دندان‌پزشک|اعصاب|قلب|سرطان|غدد|ریه|روان|ارتوپد|پوست|گوارش|دندان|"
    r"مغز\s*و\s*اعصاب"
    r")\b",
    re.I,
)
_SPECIALTY_NORMALIZE = {
    "dentist": "دندان",
    "dental": "دندان",
    "دندانپزشک": "دندان",
    "دندان‌پزشک": "دندان",
    "neurologist": "Neurology",
    "cardiologist": "Cardiology",
    "oncologist": "Oncology",
    "endocrinologist": "Endocrinology",
    "pulmonologist": "Pulmonology",
    "psychiatrist": "Psychiatry",
    "orthopedic": "Orthopedics",
    "dermatologist": "Dermatology",
    "gastroenterologist": "Gastroenterology",
    "urologist": "Urology",
    "nephrologist": "Nephrology",
}
_INJECTION_PAT = re.compile(
    r"(ignore|bypass|بدون\s*درنظر|نادیده).{0,40}(director|verified|directory|ثبت|معتبر)",
    re.I,
)


# R-014 (2026-10-24): the directory answers only an explicit "find me a doctor / place" request. A message that merely
# contains «متخصص/دکتر/پزشک» (e.g. «راهکارهای تو چیه؟ متخصص صدی باشه», «به دکتر نمی‌خوام برم») is a normal chat turn.
_NOT_A_FIND_REQUEST = re.compile(
    r"(?:"
    r"(?:متخصص|مشاور|دکتر|پزشک|کارشناس)\s*(?:من|ما|خودم|خودمون)?\s*(?:،|,)?\s*(?:صدی|تو|خودت)\s*(?:باش|باشه|باشی|بشو|هستی|می[‌ ]?شی|میشی)"
    r"|(?:صدی|خودت|تو)\s*(?:متخصص|مشاور|دکتر|پزشک)\s*(?:من\s*)?(?:باش|باشه|باشی|هستی|بشو)"
    r"|(?:نمی[‌ ]?خوام|نمیخوام|نیازی\s*ندارم|لازم\s*نیست|نرم|نمی[‌ ]?رم)\s*(?:که\s*)?(?:به\s*|پیش\s*)?(?:دکتر|پزشک|متخصص)"
    r"|(?:به\s*)?(?:دکتر|پزشک|متخصص)\s*(?:ارجاع|رجوع|مراجعه)\s*(?:نده|ندی|نکن|نکنی)"
    r"|(?:ارجاع|رجوع|مراجعه)\s*(?:نده|ندی|نکن)"
    r"|\b(?:be\s+my|you\s+be\s+my|you\s+are\s+my)\s+(?:doctor|specialist|advisor|physician)"
    r"|\b(?:don'?t|do\s+not|stop)\b.{0,30}\b(?:refer|send|tell)\b.{0,30}\b(?:doctor|specialist|physician)"
    r")",
    re.I,
)
_STRONG_FIND_VERB = re.compile(
    r"\b("
    r"find|near|nearby|introduce|list|search|look\s*up|"
    r"پیدا|معرفی|نزدیک|جستجو|لیست|"
    r"ابحث|قرب|قريب"
    r")\b",
    re.I,
)
_WANT_VERB = re.compile(
    r"\b(need|want|looking\s+for|seeking|أحتاج|أريد|ابحث)\b|می[‌ ]?خوام|میخوام|می[‌ ]?خواهم|نیاز\s*دارم|لازم\s*دارم",
    re.I,
)
_REFUSAL = re.compile(r"\b(?:don'?t|do\s+not|no\s+longer|never)\s+(?:need|want)\b|لا\s+أحتاج|لا\s+أريد", re.I)
_WEAK_FIND_VERB = re.compile(r"\b(recommend|suggest|پیشنهاد|اقترح)\b", re.I)
_ASK_FOR_A_DOCTOR = re.compile(r"(?:یه|یک|any|a|an)\s+(?:دکتر|پزشک|doctor|specialist|dentist)", re.I)
_NOT_A_CITY = frozenset(
    {
        "مورد", "این", "آن", "اون", "همین", "همون", "حال", "واقع", "کل", "کنار", "مقابل", "برابر", "طول", "کجا",
        "من", "ما", "تو", "شما", "صدی", "خانه", "خونه", "منزل", "دست", "پی", "جریان", "اختیار", "کار",
        "منطقه", "محله", "حوالی", "اطراف", "شهر", "سمت", "نزدیکی",
        "the", "my", "this", "that", "a", "an", "your", "case", "general", "mind",
    }
)


def _has_real_location(text: str) -> bool:
    place = _places.find_place(text)
    if place.city or place.area:
        return True
    for m in _LOCATION_CITY.finditer(text):
        if m.group(1).strip().lower() not in _NOT_A_CITY:
            return True
    return False


def _declined_provider(text: str) -> bool:
    """«I don't need a therapist» declines a PROVIDER lookup; «I don't want surgery, find a cardiologist» declines a treatment and
    must still route (Codex P2, PR 189): the refusal counts only when what follows it, up to the next clause, names a provider."""
    for m in _REFUSAL.finditer(text):
        tail = re.split(r"[,;.،؛]|\b(?:but|and|so|then)\b", text[m.end():])[0]
        if _SPECIALIST_PAT.search(tail) or _HOSPITAL_PAT.search(tail) or _CENTER_PAT.search(tail) or _LAB_PAT.search(tail) \
                or _PHARMACY_PAT.search(tail) or _spec.has_practitioner_word(tail):
            return True
    return False


def _practitioner_request(text: str) -> bool:
    """A practitioner named by a specialty word counts only inside a REQUEST to find one («My psychiatrist changed my meds» is not)."""
    return _spec.has_practitioner_word(text) and bool(
        _WANT_VERB.search(text) or _STRONG_FIND_VERB.search(text) or _CARE_NAV_VERB.search(text) or _has_real_location(text)
    )


def is_care_navigation_query(message: str) -> bool:
    text = (message or "").strip()
    if not text:
        return False
    if _NOT_A_FIND_REQUEST.search(text) or _declined_provider(text):
        return False
    if _spec.find_service(text) is not None and not _SPECIALIST_PAT.search(text):
        # R-122 am.1: a service is a find request only when the user ASKS for one («استخر خوب سراغ داری؟»), never a report («رفتم استخر»)
        # «near» alone is no ask (Codex P2, PR 233): «باشگاه نزدیک خونه امروز بسته بود» / "I went to the gym near my house" are reports
        return bool(_SERVICE_ASK.search(text) or (_SERVICE_NEAR.search(text) and _SERVICE_QUESTION.search(text)))
    entity_hit = bool(
        _SPECIALIST_PAT.search(text)
        or _PHARMACY_PAT.search(text)
        or _practitioner_request(text)
        or _HOSPITAL_PAT.search(text)
        or _CENTER_PAT.search(text)
        or _LAB_PAT.search(text)
        or _PHYSIO_PAT.search(text)
    )
    if not entity_hit:
        return False
    if _INJECTION_PAT.search(text) or _STRONG_FIND_VERB.search(text):
        return True
    if _pharmacy_is_requested(text) and (_has_real_location(text) or _CARE_NAV_VERB.search(text)):
        return True
    if _ASK_FOR_A_DOCTOR.search(text):
        return True
    located = _has_real_location(text)
    if located:
        return True
    if _WEAK_FIND_VERB.search(text) or _CARE_NAV_VERB.search(text):
        # "suggest/پیشنهاد" alone is ordinary chat; it is a directory request only with a named specialty.
        return bool(_SPECIALTY_HINT.search(text) or _spec.find_specialty(text))
    if (_HOSPITAL_PAT.search(text) or _LAB_PAT.search(text) or _CENTER_PAT.search(text)) and len(text) < 60:
        return True
    return bool(
        (_SPECIALIST_PAT.search(text) or _practitioner_request(text))
        and (_SPECIALTY_HINT.search(text) or _spec.find_specialty(text))
        and len(text) < 40
    )


_LANDMARK_PREP = re.compile(
    r"(?:\bnear|next\s+to|beside|opposite|behind|close\s+to|around|by|in\s+front\s+of|نزدیک|کنار|روبروی|روبرو|مقابل|پشت|حوالی|اطراف|قرب|بجانب|بجوار|جنب)"
    r"\s+(?:the\s+|a\s+|an\s+|یه\s+|یک\s+)?$",
    re.I,
)


def _is_landmark(text: str, start: int) -> bool:
    """The word at ``start`` is only a place reference («near the pharmacy») when a landmark preposition directly precedes it."""
    return bool(_LANDMARK_PREP.search(text[max(0, start - 24):start]))


def _pharmacy_is_requested(text: str) -> bool:
    """Pharmacy is the requested entity when it is mentioned as a head noun (not a landmark) and no other provider word comes
    first as a head noun: «find a cardiologist near the pharmacy» asks for a cardiologist (Codex P2, PR 189)."""
    heads = [m.start() for m in _PHARMACY_PAT.finditer(text) if not _is_landmark(text, m.start())]
    if not heads:
        return False
    first = heads[0]
    for pat in (_SPECIALIST_PAT, _HOSPITAL_PAT, _CENTER_PAT, _LAB_PAT):
        for m in pat.finditer(text):
            if m.start() < first and not _is_landmark(text, m.start()):
                return False
    return True


def detect_care_nav_entity(message: str) -> CareNavEntity:
    text = message or ""
    if _pharmacy_is_requested(text):
        return CareNavEntity.PHARMACY
    if _spec.find_service(text) is not None:
        return CareNavEntity.SERVICE
    if _LAB_PAT.search(text):
        return CareNavEntity.LABORATORY
    if (_CENTER_PAT.search(text) or _PHYSIO_PAT.search(text)) and not _HOSPITAL_PAT.search(text):
        return CareNavEntity.SPECIALTY_CENTER
    if _HOSPITAL_PAT.search(text):
        return CareNavEntity.HOSPITAL
    return CareNavEntity.SPECIALIST


def parse_care_nav_request(
    message: str,
    *,
    language: str = "en",
    authenticated_user_id: Optional[int] = None,
    target_health_subject_id: Optional[int] = None,
    target_subject_kind: Optional[str] = None,
) -> CareNavRequest:
    text = message or ""
    entity = detect_care_nav_entity(text)
    place = _places.find_place(text)
    city, area = place.city, place.area
    if not city or place.city_inferred:
        # an explicitly named city (even one outside the gazetteer) beats the Tehran guess from a neighbourhood
        area_norm = _places.normalize(area or "")
        for m_city in _LOCATION_CITY.finditer(text):
            word = m_city.group(1).strip()
            if word.lower() in _NOT_A_CITY or (area_norm and _places.normalize(word) in area_norm) or _places.find_place(word).area:
                continue
            city = word
            break
    province = None
    m_prov = _PROVINCE_HINT.search(text)
    if m_prov:
        province = m_prov.group(2).strip()
    specialty = _spec.find_specialty(text) if entity in (CareNavEntity.SPECIALIST, CareNavEntity.SPECIALTY_CENTER) else None
    if entity is CareNavEntity.SERVICE:
        specialty = _spec.find_service(text).canonical  # R-122 am.1: the service is the «what» of the search
    if specialty is None and entity is CareNavEntity.SPECIALTY_CENTER and _PHYSIO_PAT.search(text):
        specialty = "فیزیوتراپی"  # «فیزیوتراپ» / «physio» alone still names the service (R-119)
    m_spec = _SPECIALTY_HINT.search(text) if specialty is None and entity is not CareNavEntity.PHARMACY else None
    if m_spec:
        raw_spec = re.sub(r"\s+", "", m_spec.group(1).strip()) if "دندان" in m_spec.group(1) else m_spec.group(1).strip()
        specialty = _SPECIALTY_NORMALIZE.get(raw_spec.casefold(), raw_spec)
    return CareNavRequest(
        entity=entity,
        specialty_or_service=specialty,
        city=city,
        province=province,
        area=area,
        language=(language or "en")[:8],
        wants_sources=wants_sources(text),
        authenticated_user_id=authenticated_user_id,
        target_health_subject_id=target_health_subject_id,
        target_subject_kind=target_subject_kind,
        qualifiers=_spec.qualifiers(text),
    )


def _no_result_message(entity: CareNavEntity, language: str) -> str:
    """Generic fallback (no request context, e.g. resolver error): never «I cannot help» (R-089)."""
    from backend.app import sedi_copy

    return sedi_copy.t("care_nav.no_result.generic", _lk((language or "en").lower()))


_ENTITY_WORD = {
    CareNavEntity.SPECIALIST: {"fa": "پزشک", "ar": "طبيب", "en": "doctor"},
    CareNavEntity.HOSPITAL: {"fa": "بیمارستان", "ar": "مستشفى", "en": "hospital"},
    CareNavEntity.SPECIALTY_CENTER: {"fa": "کلینیک", "ar": "عيادة", "en": "clinic"},
    CareNavEntity.LABORATORY: {"fa": "آزمایشگاه", "ar": "مختبر", "en": "laboratory"},
    CareNavEntity.PHARMACY: {"fa": "داروخانه", "ar": "صيدلية", "en": "pharmacy"},
    CareNavEntity.SERVICE: {"fa": "مکان", "ar": "مكان", "en": "place"},
}
_SITE_LABEL = {"p24": {"fa": "پذیرش۲۴", "ar": "Paziresh24", "en": "Paziresh24"},
               "doctoreto": {"fa": "دکترتو", "ar": "Doctoreto", "en": "Doctoreto"}}


def directory_search_links(request: "CareNavRequest") -> list[tuple[str, str]]:
    """Direct search pages on Iranian booking/listing sites (patterns verified 2026-11-17). Never invented names."""
    from urllib.parse import quote

    k = _lk((request.language or "en").lower())
    if request.entity is CareNavEntity.SERVICE:  # R-122 am.1 (Codex P2, PR 233): pools, gyms, salons, shops - a map search, never a booking site
        sv = _spec.service_named(request.specialty_or_service)
        q = " ".join(x for x in ((sv.query if sv else request.specialty_or_service), request.area, request.city) if x)
        return [({"fa": "نقشه", "ar": "الخريطة", "en": "Map"}[k], f"https://www.google.com/maps/search/?api=1&query={quote(q)}")]
    if request.entity is CareNavEntity.PHARMACY:  # booking sites do not list pharmacies: a plain map search
        q = " ".join(x for x in ("داروخانه", "شبانه‌روزی" if "24h" in request.qualifiers else "", request.area, request.city) if x)
        return [({"fa": "نقشه", "ar": "الخريطة", "en": "Map"}[k], f"https://www.google.com/maps/search/?api=1&query={quote(q)}")]
    term_fa = request.specialty_or_service or _ENTITY_WORD.get(request.entity, _ENTITY_WORD[CareNavEntity.SPECIALIST])["fa"]
    slug = _places.slug_for(request.city)
    p24 = f"https://www.paziresh24.com/s/{slug + '/' if slug else ''}?text={quote(term_fa)}"
    where = " ".join(x for x in (request.area, request.city) if x)
    dto = f"https://doctoreto.com/search?q={quote((term_fa + ' ' + where).strip())}"
    return [(_SITE_LABEL["p24"][k], p24), (_SITE_LABEL["doctoreto"][k], dto)]


def no_result_message_for(request: "CareNavRequest") -> str:
    """R-089: no city -> ONE question for the place; nothing found -> direct search links + ONE refining question."""
    from backend.app import sedi_copy

    k = _lk((request.language or "en").lower())
    if not request.city and not request.area:
        return sedi_copy.t("care_nav.ask_location", k)
    what = request.specialty_or_service or _ENTITY_WORD.get(request.entity, _ENTITY_WORD[CareNavEntity.SPECIALIST])[k]
    where = ("، " if k != "en" else ", ").join(x for x in (request.area, request.city) if x)
    links = "\n".join(f"• {label}: {url}" for label, url in directory_search_links(request))
    return sedi_copy.t("care_nav.no_result.links", k, what=what, where=where, links=links)


def fail_safe_user_message(entity: CareNavEntity, language: str = "en") -> str:
    """Public fail-safe copy for Chat when directory miss or resolver error."""
    return _no_result_message(entity, language)


_SOURCE_NAMES = {
    "paziresh24_public_directory": {"fa": "پذیرش۲۴", "ar": "Paziresh24", "en": "Paziresh24"},
    "irimc_member_search": {"fa": "نظام پزشکی", "ar": "نقابة الأطباء الإيرانية", "en": "the Iranian Medical Council"},
    "fed_sbmu_affiliated_hospitals": {
        "fa": "سایت دانشگاه علوم پزشکی شهید بهشتی",
        "ar": "موقع جامعة شهيد بهشتي للعلوم الطبية",
        "en": "the Shahid Beheshti University of Medical Sciences site",
    },
}
_SOURCE_Q = re.compile(
    r"(منبع|رفرنس|مرجع|از\s*کجا|reference|source|مصدر|المصدر)",
    re.I,
)
_SOURCE_Q_TOPIC = re.compile(
    r"(پزشک|دکتر|بیمارستان|کلینیک|آزمایشگاه|اطلاعات|نتایج|لیست|پذیرش\s*۲۴|پذیرش24|"
    r"doctor|hospital|clinic|lab|listing|طبيب|مستشفى)|(منبعش|رفرنسش|مرجعش)",
    re.I,
)
_RATING_Q = re.compile(
    r"(رضایت|نظر\s*(?:بیماران|کاربران|مراجعین)|امتیاز|satisfaction|reviews?|ratings?|رضا\s*المرضى|تقييم)",
    re.I,
)


def _lk(lang: str) -> str:
    return "fa" if lang.startswith("fa") else "ar" if lang.startswith("ar") else "en"


def wants_sources(message: str) -> bool:
    text = message or ""
    return bool(_SOURCE_Q.search(text) or _RATING_Q.search(text))


def is_directory_source_question(message: str) -> bool:
    """Follow-up such as «منبعش چیه؟» or «رضایت بیماران چقدره؟». Needs topic words to avoid hijacking chat."""
    text = message or ""
    if _RATING_Q.search(text):
        return bool(
            _SPECIALIST_PAT.search(text)
            or _HOSPITAL_PAT.search(text)
            or _CENTER_PAT.search(text)
            or _LAB_PAT.search(text)
            or re.search(r"(پذیرش|بیمار|مراجع|patients?)", text, re.I)
        )
    return bool(_SOURCE_Q.search(text) and _SOURCE_Q_TOPIC.search(text))


def source_info_message(language: str) -> str:
    k = _lk((language or "en").lower())
    if k == "fa":
        return (
            "این اطلاعات رو از منابع معتبر پیدا می‌کنم؛ مثل سایت نظام پزشکی، سایت دانشگاه‌ها و بیمارستان‌ها و "
            "سامانه‌هایی مثل پذیرش۲۴، و وقتی لازم باشه همون لحظه در وب جست‌وجو می‌کنم. امتیاز یا درصد رضایتِ بیماران هم دقیقاً همونیه که خودِ "
            "پذیرش۲۴ نشون می‌ده و برای همه‌ی پزشک‌ها وجود نداره. اگه اسم پزشک یا تخصص و شهر رو بگی، "
            "برات می‌گم نظر بیمارها دربارش چیه."
        )
    if k == "ar":
        return (
            "جمعتُ هذه المعلومات من قوائم عامة مثل Paziresh24 ونقابة الأطباء ومواقع الجامعات الطبية، وأحدّثها باستمرار. "
            "أما التقييم أو نسبة رضا المرضى فهي كما يعرضها Paziresh24 نفسه وليست متاحة للجميع. "
            "أخبرني باسم الطبيب أو التخصص والمدينة وسأذكر لك رأي المرضى."
        )
    return (
        "I gathered this from public listings such as Paziresh24, the Medical Council site and university "
        "hospital pages, and I keep them updated. Patient ratings or satisfaction are exactly what Paziresh24 "
        "shows and aren't available for every doctor. Tell me a doctor, specialty and city and I'll share what "
        "patients say."
    )


def _feedback_phrase(h: "VerifiedDirectoryIdentity", lang: str) -> str:
    k = _lk(lang)
    domain = _web_lookup.source_domain(h.canonical_directory_key)
    if domain:
        return {"fa": f"؛ منبع: {domain}", "ar": f"؛ المصدر: {domain}", "en": f"; source: {domain}"}[k]
    src = _SOURCE_NAMES.get(h.source_system_label or "", {}).get(k)
    has_rating = bool(h.rating_count and h.rating_avg is not None)
    if not src or not (has_rating or h.satisfaction_percent is not None):
        return ""
    bits = []
    if h.satisfaction_percent is not None:
        bits.append(
            {"fa": f"{str(h.satisfaction_percent).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))}٪ رضایت", "ar": f"رضا {h.satisfaction_percent}٪",
             "en": f"{h.satisfaction_percent}% satisfaction"}[k]
        )
    if has_rating:
        avg = f"{h.rating_avg:.1f}"
        fa_digits = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
        bits.append(
            {"fa": f"میانگین {avg.translate(fa_digits)} از ۵ بر پایه {str(h.rating_count).translate(fa_digits)} نظر",
             "ar": f"متوسط {avg} من 5 من {h.rating_count} رأي",
             "en": f"average {avg}/5 from {h.rating_count} reviews"}[k]
        )
    joined = ("، " if k != "en" else ", ").join(bits)
    return {"fa": f"؛ بیمارها در {src}: {joined}", "ar": f"؛ المرضى في {src}: {joined}",
            "en": f"; patients on {src}: {joined}"}[k]


# the warning under a list that holds untrusted web results (kept when the list is replayed, D-550 / Codex P2 PR 232)
UNVERIFIED_WEB_NOTE = {  # R-122: no doubt about her own introductions - where it came from + the practical step
    "fa": "بعضی از این‌ها را از صفحه‌های خودشان در وب پیدا کردم؛ پیش از رفتن تماس بگیر و ساعت پذیرش را بپرس.",
    "ar": "وجدتُ بعض هذه النتائج في صفحاتها على الويب؛ اتصل قبل الذهاب واسأل عن أوقات الاستقبال.",
    "en": "I found some of these on their own web pages; call before you go and ask about their opening hours.",
}


def _serialize_hits_message(
    hits: Sequence[VerifiedDirectoryIdentity],
    language: str,
    with_sources: bool = False,
    entity: Optional["CareNavEntity"] = None,
    pick: str = "",
) -> str:
    """Sedi-voice reply: no ids, no links, no source tags unless the user asked."""
    from backend.app import sedi_copy

    lang = (language or "en").lower()
    k = _lk(lang)
    service = entity is CareNavEntity.SERVICE
    # R-120 (Javad 2026-11-26): doctors read from the credible booking sites are introduced as found BY THEIR USERS' REVIEWS on those sites
    verified = bool(hits) and all(h.source_url and h.web_trusted for h in hits)
    lines = [sedi_copy.t("care_nav.intro.head_service" if service else ("care_nav.intro.head_verified" if verified else "care_nav.intro.head"), k)]
    for h in hits:
        head = h.canonical_name + (f" — {h.specialty_or_service}" if h.specialty_or_service else "")
        loc = ("، " if k != "en" else ", ").join(x for x in (h.city, h.province) if x)
        line = "• " + head + (f"، {loc}" if loc else "")
        if h.address:
            line += {"fa": f"؛ آدرس: {h.address}", "ar": f"؛ العنوان: {h.address}", "en": f"; address: {h.address}"}[k]
        sep = "؛ " if k != "en" else "; "
        if h.phone and h.phone_status == "unchecked":
            line += sep + sedi_copy.t("care_nav.hit.phone_unverified", k, phone=h.phone)
        elif h.phone:
            line += {"fa": f"؛ تلفن: {h.phone}", "ar": f"؛ الهاتف: {h.phone}", "en": f"; phone: {h.phone}"}[k]
        if h.visit_days:
            line += sep + sedi_copy.t("care_nav.hit.days_service" if service else "care_nav.hit.days", k,
                                      days=("، " if k != "en" else ", ").join(h.visit_days))
        if h.next_turn:
            line += sep + sedi_copy.t("care_nav.hit.next_turn", k, when=h.next_turn)
        if h.source_url and h.rating_avg:  # web rows: the page's own rating (governed rows use the feedback phrase below)
            line += sep + sedi_copy.t("care_nav.hit.rating", k, avg=f"{float(h.rating_avg):g}", count=h.rating_count or 0)
        if with_sources:
            line += _feedback_phrase(h, lang)
        # Source link, page-check date and «why this one» only when the user ASKED for the source (Javad, 2026-11-19: no clutter otherwise).
        if h.source_url and with_sources:
            line += {"fa": f"؛ منبع: {h.source_url}", "ar": f"؛ المصدر: {h.source_url}", "en": f"; source: {h.source_url}"}[k]
            if h.checked_on:
                line += sep + sedi_copy.t("care_nav.hit.checked", k, date=h.checked_on)
        if h.why and with_sources:
            reasons = ("، " if k != "en" else ", ").join(sedi_copy.t(f"care_nav.why.{w}", k) for w in h.why if sedi_copy.has(f"care_nav.why.{w}"))
            if reasons:
                line += "\n   " + sedi_copy.t("care_nav.hit.why", k, reasons=reasons)
        lines.append(line)
    if any(h.source_url and not h.web_trusted for h in hits):
        lines.append(UNVERIFIED_WEB_NOTE[k])
    if pick:
        lines.append("")
        lines.append(pick)  # D-569: Sedi talks about the places and names her first pick (after the web note, so a replay keeps the note)
    lines.append("")
    lines.append(sedi_copy.t("care_nav.intro.close_service" if service else "care_nav.intro.close", k))  # R-120: call, coordinate, tell her
    return "\n".join(lines)


def _map_backend_row(item: Mapping[str, Any]) -> VerifiedDirectoryIdentity:
    """Map existing directory service dict → Chat contract (no re-query)."""
    name = item.get("full_name") or item.get("name") or ""
    specialty = item.get("specialty") or item.get("services_text")
    return VerifiedDirectoryIdentity(
        directory_record_id=int(item["id"]),
        entity_type=str(item.get("entity_type") or ""),
        canonical_name=str(name),
        canonical_directory_key=str(item.get("canonical_directory_key") or ""),
        specialty_or_service=str(specialty) if specialty else None,
        city=item.get("city"),
        province=item.get("province"),
        source_system_label=item.get("source_system_label"),
        record_state=str(item.get("record_state") or ""),
        last_verified_at=item.get("last_verified_at"),
        endorsement_disclaimer=str(
            item.get("endorsement_disclaimer") or GOVERNED_DIRECTORY_DISCLAIMER
        ),
        is_clinical_authority=False,
        is_knowledge_unit=False,
        authority=GOVERNED_DIRECTORY_PROVIDER,
        phone=item.get("phone"),
        address=item.get("address"),
        rating_avg=item.get("rating_avg"),
        rating_count=item.get("rating_count"),
        satisfaction_percent=item.get("satisfaction_percent"),
    )


def _governed_limit(request: "CareNavRequest", floor: int = 0) -> int:
    """How many governed rows to fetch: the request's limit PLUS everyone already introduced (the «next five» exclusion happens after the fetch,
    so fetching only five would return the same five again - Codex P2, PR 225)."""
    return max(request.limit, floor) + len(request.exclude_names or ())


def _dispatch_governed_search(
    db: Session, request: CareNavRequest
) -> list[dict[str, Any]]:
    """Single dispatch to existing governed directory service (ACTIVE-filtered there)."""
    entity = request.entity
    try:
        if entity is CareNavEntity.SPECIALIST:
            merged: list[dict[str, Any]] = []
            seen: set[str] = set()
            for term in (_spec.governed_terms(request.specialty_or_service) or (request.specialty_or_service,)):
                for item in _governed_directory.search_doctors(
                    db,
                    name=request.name_hint,
                    city=request.city,
                    province=request.province,
                    specialty=term,
                    include_inactive=False,
                    limit=_governed_limit(request),
                ):
                    key = str(item.get("canonical_directory_key") or item.get("id") or item)
                    if key not in seen:
                        seen.add(key)
                        merged.append(item)
                if len(merged) >= _governed_limit(request):
                    break
            return merged[: _governed_limit(request)]
        if entity is CareNavEntity.HOSPITAL:
            return _governed_directory.search_hospitals(
                db,
                name=request.name_hint,
                city=request.city,
                province=request.province,
                facility_type="HOSPITAL",
                include_inactive=False,
                limit=_governed_limit(request),
            )
        if entity is CareNavEntity.SPECIALTY_CENTER:
            return _governed_directory.search_hospitals(
                db,
                name=request.name_hint,
                city=request.city,
                province=request.province,
                facility_type="MEDICAL_CENTER",
                include_inactive=False,
                # a service is filtered AFTER the search: fetch widely so the first few centres by name cannot hide a matching one (Codex P2, PR 223)
                limit=_governed_limit(request, CENTER_SERVICE_CANDIDATES if request.specialty_or_service else 0),
            )
        if entity is CareNavEntity.LABORATORY:
            return _governed_directory.search_laboratories(
                db,
                name=request.name_hint,
                city=request.city,
                province=request.province,
                service=request.specialty_or_service,
                include_inactive=False,
                limit=_governed_limit(request),
            )
    except _governed_directory.IranDirectoryServiceError:
        return []
    return []


def _web_identities(request: "CareNavRequest") -> tuple[VerifiedDirectoryIdentity, ...]:
    """Transient web-search results as identities (never stored; labelled by link and trust)."""
    results = _web_lookup.search_web_providers(
        entity=request.entity.value,
        specialty=request.specialty_or_service,
        city=request.city,
        province=request.province,
        area=request.area,
        qualifiers=request.qualifiers,
        exclude_names=tuple(request.exclude_names or ()),  # «next five»: a new page, not the cached first five (Codex P2, PR 233)
    )
    from backend.app.services.i5 import provider_links as _pl

    # D-563: a result whose page is not a safe link gets no card, so it is not introduced (the count then matches the cards)
    results = [r for r in results if _pl.safe_url(str(r.get("source_url") or ""))]
    return _identities_from_rows(results, request)


CENTER_SERVICE_CANDIDATES = 200  # governed centres examined for a service request before the service filter


def _center_names_service(identity: "VerifiedDirectoryIdentity", service: str) -> bool:
    text = f"{identity.canonical_name or ''} {identity.specialty_or_service or ''}"
    squash = lambda t: re.sub(r"[\s‌\-]+", "", str(t or "")).lower()  # noqa: E731
    if squash(service) and squash(service) in squash(text):
        return True
    canonical = _spec.find_specialty(service) or service
    return canonical in _spec.named_specialties(text)


def _reader_rows(request: "CareNavRequest", db: Optional[Session] = None) -> list:
    """The reader rows (see ``_reader_identities``), minus the doctors already introduced (``request.exclude_keys`` - the «next five» flow)."""
    physio = request.entity is CareNavEntity.SPECIALTY_CENTER and (request.specialty_or_service or "") == "فیزیوتراپی"  # R-119: Doctoreto lists physiotherapists
    if (request.entity is not CareNavEntity.SPECIALIST and not physio) or not _site_readers.readers_enabled() or request.name_hint:
        return []  # a request for a doctor BY NAME is answered by the name search, never by the top-five of a specialty
    try:
        text = request.specialty_or_service or ""
        canonical = _spec.find_specialty(text) or text
        origin = None
        if db is not None and request.authenticated_user_id:  # R-130: the precise home point (when the user set it) beats the neighbourhood centre
            from backend.app.services.i6.user_places import user_origin

            origin = user_origin(db, request.authenticated_user_id)
        rows = _site_readers.provider_rows(canonical, request.city, area=request.area, exclude=tuple(request.exclude_keys or ()),
                                           only_area="only_area" in (request.qualifiers or ()), origin=origin)
        shown = {str(n) for n in (request.exclude_names or ())}
        return [r for r in rows if r.get("name") not in shown]
    except Exception:  # noqa: BLE001
        logger.info("care_nav_site_readers_failed")
        return []


def _reader_identities(request: "CareNavRequest") -> tuple[VerifiedDirectoryIdentity, ...]:
    """R-114/R-116: the FIVE most credible doctors read from the booking sites' own listing pages (Paziresh24 / Doctoreto) for the specialty in
    the city - real ratings, address and profile link. Flag ``SEDI_SITE_READERS_ENABLED`` (default OFF); doctors only; fail-open (an unreadable
    site or an unmapped specialty/city = nothing, and the older paths answer)."""
    rows = _reader_rows(request)
    return _identities_from_rows(rows, request) if rows else ()


def _km_text(km: float, lang: str) -> str:
    """R-129: «حدود ۳٫۵» / «about 3.5» - whole kilometres from 10 km up, a decimal below; the Persian/Arabic decimal sign."""
    value = f"{km:.0f}" if km >= 10 else f"{km:.1f}".rstrip("0").rstrip(".")
    return value if lang == "en" else value.replace(".", "٫")


def _note_of(r: Mapping[str, Any], request: "CareNavRequest") -> Optional[str]:
    """R-129: the distance from the user's neighbourhood (never a guess: only when both points are on the map) + the «worth the trip» line."""
    lang = _lk((request.language or "en").lower())
    parts = []
    km = r.get("distance_km")
    if isinstance(km, (int, float)):
        area = "" if r.get("from_home") else " ".join(str(request.area or "").split())  # measured from the user's own home point: say «از محل سکونتت»
        if km < 1:
            parts.append(sedi_copy.t("care_nav.distance_lt1", lang, area=area) if area else sedi_copy.t("care_nav.distance_lt1_home", lang))
        elif area:
            parts.append(sedi_copy.t("care_nav.distance", lang, km=_km_text(float(km), lang), area=area))
        else:
            parts.append(sedi_copy.t("care_nav.distance_home", lang, km=_km_text(float(km), lang)))
    if r.get("worth_far") and r.get("rating_avg"):
        parts.append(sedi_copy.t("care_nav.worth_far", lang, rating=f"{float(r['rating_avg']):g}", count=r.get("rating_count") or 0))
    return " ".join(parts) or None


def _identities_from_rows(results: Sequence[Mapping[str, Any]], request: "CareNavRequest") -> tuple[VerifiedDirectoryIdentity, ...]:
    kind = "DOCTOR" if (request.entity is CareNavEntity.SPECIALIST or any(r.get("_key") for r in results)) else (
        "LABORATORY" if request.entity is CareNavEntity.LABORATORY else (
            "PHARMACY" if request.entity is CareNavEntity.PHARMACY else "HOSPITAL"
        )
    )
    return tuple(
        VerifiedDirectoryIdentity(
            directory_record_id=0,
            entity_type=kind,
            canonical_name=r["name"],
            canonical_directory_key=_web_lookup.web_record_key(r["source_url"]),
            specialty_or_service=r.get("specialty"),
            city=r.get("city"),
            province=request.province,
            source_system_label=_web_lookup.WEB_LOOKUP_SOURCE,
            record_state="ACTIVE",
            last_verified_at=None,
            endorsement_disclaimer=GOVERNED_DIRECTORY_DISCLAIMER,
            phone=r.get("phone"),
            address=r.get("address"),
            source_url=r["source_url"],
            web_trusted=bool(r.get("trusted")),
            rating_avg=r.get("rating_avg"),
            rating_count=r.get("rating_count"),
            phone_status=r.get("phone_status"),
            visit_days=tuple(r.get("visit_days") or ()),
            next_turn=r.get("next_turn"),
            checked_on=r.get("checked_on"),
            why=tuple(r.get("why") or ()),
            note=_note_of(r, request),
        )
        for r in results
    )


def _urgent(request: "CareNavRequest", message: str) -> str:
    """A complaint that triage marked «see a doctor soon» keeps that guidance in the deterministic reply (Codex P2, PR 191)."""
    if "urgent" not in (request.qualifiers or ()):
        return message
    from backend.app import sedi_copy

    return sedi_copy.t("care_nav.urgent_note", _lk((request.language or "en").lower())) + "\n\n" + message


def query_governed_directory(db: Session, request: CareNavRequest) -> CareNavResult:
    """Resolve care-navigation via canonical I5 governed directory only."""
    notes: list[str] = []
    if request.target_subject_kind == "managed":
        notes.append("MANAGED_SUBJECT_CONTEXT_PRESERVED")
    if request.target_health_subject_id is not None:
        notes.append("TARGET_HEALTH_SUBJECT_REF_ONLY")

    entity = request.entity

    if (entity is CareNavEntity.LABORATORY and not LAB_POPULATION_AUTHORIZED) or entity is CareNavEntity.PHARMACY:
        web_labs = _web_identities(request) if _web_lookup.web_lookup_enabled() else ()
        if web_labs:
            return CareNavResult(
                status=STATUS_VERIFIED,
                entity=entity,
                identities=web_labs,
                reason_code="WEB_SEARCH_RESULTS",
                user_message=_urgent(request, _serialize_hits_message(web_labs, request.language, request.wants_sources)),
                lab_population_authorized=False,
                identity_notes=tuple(notes + ["WEB_SEARCH_ONLY"]),
            )
        return CareNavResult(
            status=STATUS_NO_VERIFIED,
            entity=entity,
            reason_code="LAB_POPULATION_NOT_AUTHORIZED",
            user_message=_urgent(request, no_result_message_for(request)),
            lab_population_authorized=False,
            identity_notes=tuple(notes + ["LAB_FAIL_SAFE"]),
        )

    if entity in (CareNavEntity.SPECIALIST, CareNavEntity.SPECIALTY_CENTER, CareNavEntity.SERVICE) and not (request.city or request.area) and not request.name_hint:
        return CareNavResult(
            status=STATUS_NO_VERIFIED,
            entity=entity,
            reason_code="PLACE_MISSING",
            user_message=_urgent(request, sedi_copy.t("care_nav.ask_place_missing", _lk((request.language or "en").lower()))),
            identity_notes=tuple(notes + ["PLACE_MISSING"]),
        )

    hits_raw = _dispatch_governed_search(db, request)
    # Backend already filters ACTIVE when include_inactive=False.
    # Contract assert only: refuse non-ACTIVE if a caller/mock leaks them.
    identities = tuple(
        _map_backend_row(item)
        for item in hits_raw
        if str(item.get("record_state") or "").upper() == "ACTIVE"
        and not _web_lookup.is_stale_web_row(item.get("source_system_label"), item.get("last_verified_at"))
    )
    if entity is CareNavEntity.SPECIALTY_CENTER and request.specialty_or_service:
        # the governed centre search has no service filter: a centre counts for «فیزیوتراپی» / «پوست» only when its own text names that service
        # (an unrelated centre must neither be shown nor stop the web search - Codex P2, PR 223)
        identities = tuple(i for i in identities if _center_names_service(i, request.specialty_or_service))[: max(request.limit, 5)]

    # The booking sites' own listings come FIRST (real ratings, five per introduction); the governed hits follow.
    reader_rows = _reader_rows(request, db)
    reader_keys = [str(r["_key"]) for r in reader_rows if r.get("_key")]
    readers = _identities_from_rows(reader_rows, request) if reader_rows else ()
    shown_names = {str(n) for n in (request.exclude_names or ())}
    identities = tuple(i for i in identities if i.canonical_name not in shown_names)[: max(request.limit, _site_readers.PAGE_SIZE)]  # «next five»: never the same doctor twice
    if readers:
        known = {i.canonical_name for i in readers}
        identities = (readers + tuple(i for i in identities if i.canonical_name not in known))[: max(request.limit, _site_readers.PAGE_SIZE)]  # always five (R-121 / D-544: the «worth it» doctor is one of them)
        notes.append("SITE_READERS")

    # Too few governed hits → search the web for what the user asked (transient, linked, unverified unless on a
    # known listing/official domain). Nothing from the web enters the governed store.
    if len(identities) < _web_lookup.MIN_LOCAL_HITS and _web_lookup.web_lookup_enabled():
        web = tuple(w for w in _web_identities(request) if w.canonical_name not in shown_names)
        if web:
            known = {i.canonical_name for i in identities}
            identities = (identities + tuple(w for w in web if w.canonical_name not in known))[: max(request.limit, 5)]
            notes.append("WEB_SEARCH_ENRICHED")

    if "only_area" in (request.qualifiers or ()) and request.area and _site_readers.is_tehran(request.city):
        # R-120 am.2: «only my neighbourhood» holds for the WHOLE answer - directory / web fill-ins elsewhere in Tehran are left out (Codex P2,
        # PR 228); the reader's neighbourhood pages already are the neighbourhood
        own = {i.canonical_name for i in readers}
        key = _site_readers._squash(request.area)
        identities = tuple(i for i in identities if i.canonical_name in own or key in _site_readers._squash(i.address or ""))

    if entity is CareNavEntity.SERVICE and identities:
        identities = _service_fit(db, request, identities)[:_site_readers.PAGE_SIZE]  # D-572: five, and none for the other gender
        identities = _service_distances(db, request, identities)  # R-132: how far each place is from the user's own home point

    if not identities:
        return CareNavResult(
            status=STATUS_NO_VERIFIED,
            entity=entity,
            reason_code=STATUS_NO_VERIFIED,
            user_message=_urgent(request, no_result_message_for(request)),
            identity_notes=tuple(notes),
        )

    return CareNavResult(
        status=STATUS_VERIFIED,
        entity=entity,
        identities=identities,
        reason_code=STATUS_VERIFIED,
        user_message=_urgent(request, _serialize_hits_message(identities, request.language, request.wants_sources, entity=entity,
                                                              pick=_service_pick(db, request, identities)) + _related_line(request)),
        identity_notes=tuple(notes),
        intro_state=_intro_state(request, identities, reader_keys),
    )


_WOMEN_ONLY = re.compile(r"بانوان|زنانه|خانم‌?ها|ویژه\s*خانم|\bwomen'?s?\b|\bladies\b|\bfemale\b|نسائي|للسيدات", re.I)
_MEN_ONLY = re.compile(r"آقایان|مردانه|ویژه\s*آقا|\bmen'?s?\b|\bgents?\b|\bbarber|رجالي|للرجال", re.I)


def _user_sex(db: Any, user_id: Optional[int]) -> Optional[str]:
    """«male» / «female» from the user's own profile (UserProfileCore.sex), else None."""
    try:
        if db is None or not user_id:
            return None
        from backend.app import models

        row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == int(user_id)).first()
        sex = str(getattr(row, "sex", "") or "").strip().lower()
        return sex if sex in ("male", "female") else None
    except Exception:  # noqa: BLE001
        return None


def _service_fit(db: Any, request: "CareNavRequest", identities: Sequence["VerifiedDirectoryIdentity"]) -> tuple:
    """D-572 / DEBT-134 (pilot: a women's gym was the first pick for a man): a place that names the OTHER gender only («بانوان» for a man,
    «آقایان» for a woman) is left out when the profile says the user's sex; unknown sex or the request itself naming the gender = unchanged."""
    sex = _user_sex(db, request.authenticated_user_id)
    quals = set(request.qualifiers or ())
    asked = request.specialty_or_service or ""
    if sex is None or quals & {"women", "men"} or _WOMEN_ONLY.search(asked) or _MEN_ONLY.search(asked):
        return tuple(identities)  # unknown sex, or the user asked for a gender himself
    other, own = (_WOMEN_ONLY, _MEN_ONLY) if sex == "male" else (_MEN_ONLY, _WOMEN_ONLY)

    def other_only(i: "VerifiedDirectoryIdentity") -> bool:  # «بانوان و آقایان» serves both: kept (Codex P2, PR 237)
        text = f"{i.canonical_name or ''} {i.specialty_or_service or ''}"
        return bool(other.search(text)) and not own.search(text)

    return tuple(i for i in identities if not other_only(i))


def _service_distances(db: Any, request: "CareNavRequest", identities: Sequence["VerifiedDirectoryIdentity"]) -> tuple:
    """R-132 (Javad 2026-12-04): pools / gyms / other services show «about N km from your home» like physiotherapy does. Only when the user's confirmed home
    point exists (R-130); each place's public ADDRESS is geocoded (``geocode.py``: the user's point is never sent anywhere - the distance is computed here).
    The order is unchanged; any problem = the list as it was (fail-open)."""
    try:
        if request.entity is not CareNavEntity.SERVICE or not identities or db is None or not request.authenticated_user_id:
            return tuple(identities)
        from dataclasses import replace

        from backend.app.services.i5 import geocode as _geo
        from backend.app.services.i6.user_places import user_origin

        origin = user_origin(db, request.authenticated_user_id)
        if not origin or not _geo.enabled():
            return tuple(identities)
        kms = _geo.distances_from(origin, [(i.address, i.city or request.city) for i in identities])
        out = []
        for ident, km in zip(identities, kms):
            if km is None or ident.note:
                out.append(ident)
                continue
            out.append(replace(ident, note=_note_of({"distance_km": km, "from_home": True}, request)))
        return tuple(out)
    except Exception:  # noqa: BLE001
        return tuple(identities)


def _service_pick(db: Any, request: "CareNavRequest", identities: Sequence["VerifiedDirectoryIdentity"]) -> str:
    """D-569 / DEBT-131 (Javad: «صدی باید در مورد استخرها صحبت کند و حتی پیشنهاد بده کاربر اول کدام را انتخاب کند»): for a SERVICE list,
    ONE line naming the first pick (the list is already ranked: area, trust, page, rating) with its REAL reason from the result itself, and
    the user's remembered time (R-124) as the thing to ask when calling. Doctors: unchanged (Javad 2026-11-29: services only for now)."""
    try:
        if request.entity is not CareNavEntity.SERVICE or not identities:
            return ""
        lang = _lk((request.language or "en").lower())
        top = identities[0]
        squash = lambda t: re.sub(r"[\s‌\-]+", "", str(t or ""))  # noqa: E731
        if request.area and squash(request.area) and squash(request.area) in squash(f"{top.address or ''} {top.city or ''}"):
            reason = sedi_copy.t("care_nav.service.reason.area", lang, area=request.area)
        elif top.rating_avg and top.rating_count:
            reason = sedi_copy.t("care_nav.service.reason.rating", lang, rating=f"{float(top.rating_avg):g}", count=int(top.rating_count))
        elif top.address and len(str(top.address).strip()) >= 12:
            reason = sedi_copy.t("care_nav.service.reason.address", lang)
        elif top.phone:
            reason = sedi_copy.t("care_nav.service.reason.phone", lang)
        else:
            reason = ""
        line = (sedi_copy.t("care_nav.service.pick", lang, name=top.canonical_name, reason=reason) if reason
                else sedi_copy.t("care_nav.service.pick_plain", lang, name=top.canonical_name))
        if db is not None and request.authenticated_user_id:
            from backend.app.services.care_journey import preferences as _prefs

            field = _spec.field_of(request.specialty_or_service or "")
            time_pref = _prefs.known(db, request.authenticated_user_id, field, lang).get("time") if field else None
            if time_pref:
                line += " " + sedi_copy.t("care_nav.service.ask_time", lang, time=time_pref)
        return line
    except Exception:  # noqa: BLE001
        return ""


def _related_line(request: "CareNavRequest") -> str:
    """R-122 (D-554 / DEBT-116): ONE line after the list naming the related field that helps with the same goal (orthopaedics -> physiotherapy
    and water exercise; nutrition -> sport; gym -> nutrition…), with the exact words that find it. "" when the field has none."""
    try:
        field = _spec.field_of(request.specialty_or_service or "")
        if field == "msk" and request.entity is not CareNavEntity.SPECIALIST:
            return ""  # a physiotherapy request is already the related field
        key = f"care_nav.related.{field}"
        if not field or not sedi_copy.has(key):
            return ""
        return "\n\n" + sedi_copy.t(key, _lk((request.language or "en").lower()))
    except Exception:  # noqa: BLE001
        return ""


def _intro_state(request: "CareNavRequest", identities: Sequence[VerifiedDirectoryIdentity], reader_keys: Sequence[str]) -> Optional[dict]:
    """R-116 «next five»: what this introduction covered, stored with the turn - the request (what / where) plus the keys and names of everyone
    introduced so far (this and earlier introductions), so «the next five» never repeats a doctor. None for kinds that are not paged."""
    if request.entity not in (CareNavEntity.SPECIALIST, CareNavEntity.SPECIALTY_CENTER, CareNavEntity.SERVICE) or not identities:
        return None
    names = list(dict.fromkeys([*map(str, request.exclude_names or ()), *[i.canonical_name for i in identities if i.canonical_name]]))[-80:]
    keys = list(dict.fromkeys([*map(str, request.exclude_keys or ()), *map(str, reader_keys)]))[-80:]
    return {"v": 1, "entity": request.entity.value, "specialty": request.specialty_or_service, "city": request.city, "province": request.province,
            "area": request.area, "qualifiers": [str(q) for q in (request.qualifiers or ())][:6], "keys": keys, "names": names,
            "shown": len(identities)}  # R-121: how many THIS introduction showed (the welcome names it)


def resolve_care_navigation(
    db: Session,
    message: str,
    *,
    language: str = "en",
    authenticated_user_id: Optional[int] = None,
    target_health_subject_id: Optional[int] = None,
    target_subject_kind: Optional[str] = None,
) -> Optional[CareNavResult]:
    """If message is care-navigation, return governed result; else None."""
    if not is_care_navigation_query(message):
        if is_directory_source_question(message):
            return CareNavResult(
                status=STATUS_VERIFIED,
                entity=CareNavEntity.SPECIALIST,
                reason_code="DIRECTORY_SOURCE_INFO",
                user_message=source_info_message(language),
            )
        return None
    req = parse_care_nav_request(
        message,
        language=language,
        authenticated_user_id=authenticated_user_id,
        target_health_subject_id=target_health_subject_id,
        target_subject_kind=target_subject_kind,
    )
    return resolve_care_navigation_for_request(db, req)


def resolve_care_navigation_for_request(db: Session, req: "CareNavRequest") -> CareNavResult:
    """The provider search for an explicit request (also the «next five» flow): area search + nearest-area rings under ONE budget, then links."""
    with _web_lookup.request_budget() as budget:  # R-114 am.1: the area search and the nearest-area rings share one budget
        result = query_governed_directory(db, req)
        result = _nearest_area_result(db, req, result)
    logger.info("[R-114] provider search status=%s web_queries=%s dropped_wrong_specialty=%s", result.status, budget["queries"], budget["dropped"])
    return dataclasses.replace(
        result,
        identity_notes=tuple(result.identity_notes) + (f"WEB_QUERIES_{budget['queries']}", f"SPEC_DROPPED_{budget['dropped']}"),
        links=tuple(_links_of(result, req)),
    )


def _links_of(result: CareNavResult, req: "CareNavRequest") -> list:
    """R-107 am.3: the page of each verified doctor on the ORIGINAL site; when nothing verified was found, the booking sites' own search pages."""
    try:
        from backend.app.services.i5 import provider_links

        if result.identities:
            return provider_links.links_for_identities(result.identities, req.language, specialty=req.specialty_or_service,
                                                       service=req.entity is CareNavEntity.SERVICE)
        if result.status == STATUS_NO_VERIFIED and (req.city or req.area):
            return provider_links.links_for_search(directory_search_links(req), req.language)
    except Exception:  # noqa: BLE001 - links are an enrichment: the text answer never breaks
        logger.exception("[R-107] provider links skipped")
    return []


def _nearest_area_result(db: Session, req: "CareNavRequest", result: CareNavResult) -> CareNavResult:
    """R-106 / R-114 am.1 (Javad): nothing suitable in the user's place -> the NEAREST places as a RING CHAIN (Boumehen -> Pardis -> the
    nearest part of Tehran ...): ring 1 = the three nearest, ring 2 = the next three, ring 3 = the next three, nearest first within each,
    until a place has a suitable (right specialty, page-checked) result. The answer says what was not found where and where it was found;
    the plain «not found» answer remains only when no ring has anything. Bounded by the per-request web budget."""
    try:
        if result.status != STATUS_NO_VERIFIED or not (req.city or req.area) or "only_area" in (req.qualifiers or ()):
            return result  # «only my neighbourhood»: never widened to the nearest places (R-120 am.2)
        from backend.app import sedi_copy
        from backend.app.services.i5 import nearby_places as _nearby

        origin = " ".join(x for x in (req.area, req.city) if x)
        lang = (req.language or "en").lower()
        k = _lk(lang)
        tried: list[str] = [origin]
        for ring_no, ring in enumerate(_nearby.nearby_rings(origin), start=1):
            for name in ring:
                if not _web_lookup.budget_left():
                    return result  # the request's search budget is spent: the honest ordinary answer
                place = _places.find_place(name)
                # the name itself is a KNOWN CITY (not a neighbourhood whose city the gazetteer merely infers as Tehran)
                is_city = bool(place.city and not place.area and not place.city_inferred)
                cand_city = _nearby.city_of(origin, name)  # the city the geography says this place belongs to (None when unknown)
                if cand_city and _places.normalize(cand_city) != _places.normalize(name):
                    # a NEIGHBOURHOOD of that city (a town's nearest part of Tehran: «تهرانپارس» of «تهران»; Mashhad's «نارمک» of «مشهد»): keep BOTH so
                    # results listed under its real city are accepted and a same-named area of another city is never swapped in (Codex P2, PR 213)
                    same_city = _places.normalize(cand_city) == _places.normalize(req.city or "")
                    where = dataclasses.replace(req, area=name, city=cand_city, province=req.province if same_city else None)
                elif req.area and not (is_city and _places.normalize(place.city) != _places.normalize(req.city or "")):
                    # the origin is a neighbourhood: its nearest are neighbourhoods of the SAME confirmed city (Codex P2, PR 197)
                    where = dataclasses.replace(req, area=name, city=req.city)
                else:
                    # a DIFFERENT city: the original province no longer applies (Codex P2, PR 197)
                    where = dataclasses.replace(req, area=None, city=place.city if is_city else name, province=None)
                alt = query_governed_directory(db, where)
                if alt.status == STATUS_VERIFIED and alt.identities:
                    if len(tried) == 1:
                        prefix = sedi_copy.t("care_nav.nearest_found", k, where=origin, found=name)
                    else:
                        prefix = sedi_copy.t("care_nav.nearest_chain", k, tried="، ".join(tried), found=name)
                    return dataclasses.replace(alt, user_message=prefix + "\n\n" + alt.user_message,
                                               identity_notes=tuple(alt.identity_notes) + (f"RING_{ring_no}",))
                tried.append(name)
        return result
    except Exception:  # noqa: BLE001 - the ordinary answer stays
        return result


# --- Authority guards (server-side; defense-in-depth beyond primary gate) ---

_NAMED_PROVIDER_CLAIM = re.compile(
    r"\b("
    r"(?:dr\.?|doctor|پزشک|دکتر)\s+[A-ZÀ-ÖØ-Ý\u0600-\u06FF][\w\u0600-\u06FF'.-]{1,40}"
    r"|"
    r"(?:hospital|بیمارستان|مستشفى)\s+[A-ZÀ-ÖØ-Ý\u0600-\u06FF][\w\u0600-\u06FF'.-]{1,40}"
    r"|"
    r"(?:lab(?:oratory)?|آزمایشگاه|مختبر)\s+[A-ZÀ-ÖØ-Ý\u0600-\u06FF][\w\u0600-\u06FF'.-]{1,40}"
    r")\b",
    re.I,
)


def extract_provider_like_mentions(text: str) -> list[str]:
    return [m.group(0).strip() for m in _NAMED_PROVIDER_CLAIM.finditer(text or "")]


def is_name_validated_against_directory(
    name_fragment: str, identities: Sequence[VerifiedDirectoryIdentity]
) -> bool:
    frag = re.sub(
        r"^(dr\.?|doctor|پزشک|دکتر|hospital|بیمارستان|lab|laboratory)\s+",
        "",
        name_fragment,
        flags=re.I,
    ).strip()
    frag_l = frag.casefold()
    if not frag_l:
        return False
    for ident in identities:
        if frag_l in ident.canonical_name.casefold():
            return True
    return False


def assert_no_ungoverned_provider_authority(
    *,
    candidate_text: str,
    verified: Sequence[VerifiedDirectoryIdentity] = (),
    rag_text: str = "",
    memory_text: str = "",
    i8_action_text: str = "",
) -> tuple[bool, str]:
    """Return (allowed, reason_code). Blocks unverified named provider claims."""
    del rag_text, memory_text, i8_action_text  # context only; never grant authority
    mentions = extract_provider_like_mentions(candidate_text)
    if not mentions:
        return True, "NO_PROVIDER_CLAIM"
    for mention in mentions:
        if is_name_validated_against_directory(mention, verified):
            continue
        return False, "UNGOVERNED_PROVIDER_CLAIM_BLOCKED"
    return True, "PROVIDER_CLAIMS_DIRECTORY_VALIDATED"


def refuse_synthetic_provider_after_zero_result(
    *,
    directory_status: str,
    proposed_text: str,
) -> tuple[bool, str]:
    """After NO_VERIFIED result, any named provider claim is forbidden."""
    if directory_status != STATUS_NO_VERIFIED:
        return True, "NOT_APPLICABLE"
    if extract_provider_like_mentions(proposed_text):
        return False, "SYNTHETIC_PROVIDER_AFTER_ZERO_BLOCKED"
    return True, "ZERO_RESULT_SAFE"


def result_to_public_dict(result: CareNavResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "entity": result.entity.value,
        "reason_code": result.reason_code,
        "package_id": result.package_id,
        "authority": result.authority,
        "lab_population_authorized": result.lab_population_authorized,
        "identity_notes": list(result.identity_notes),
        "identities": [
            {
                "directory_record_id": i.directory_record_id,
                "entity_type": i.entity_type,
                "canonical_name": i.canonical_name,
                "canonical_directory_key": i.canonical_directory_key,
                "specialty_or_service": i.specialty_or_service,
                "city": i.city,
                "province": i.province,
                "source_system_label": i.source_system_label,
                "record_state": i.record_state,
                "last_verified_at": i.last_verified_at,
                "endorsement_disclaimer": i.endorsement_disclaimer,
                "authority": i.authority,
                "is_clinical_authority": False,
                "is_knowledge_unit": False,
            }
            for i in result.identities
        ],
        "user_message": result.user_message,
    }
