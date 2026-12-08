"""R-163 (Javad 2026-12-08): JOB-AWARE and PAIN-AWARE exercise sessions - Sedi chooses the moves of a light / daily home programme from the user's WORK (a desk
job shortens the neck, shoulders and hip flexors; standing work loads calves and the lower back; driving, heavy manual work, shift work, housework each have their
own pattern) and, when a sore area is known, from the library's gentle REGIONAL moves of that area. No sore area is needed.

Deterministic, no model call, no storage of its own (the job answer is an ordinary I6 fact ``work.occupation``, consent-gated). The moves are ids of the existing
move library (``move_library.MOVES``; R-158) - their how-to texts, cautions and picture / video references are reused, never duplicated (R-005). The
«why for your job / your area» sentences live in the copy catalog (programme.job.why.* / programme.area.why.*; R-043). It gives movement knowledge only -
never a diagnosis, a drug or a treatment promise (R-033, R-134)."""
from __future__ import annotations

import re
from typing import Iterable, Optional

# job id -> words (fa / ar / en). Order = priority when a text names more than one kind of work.
_JOB_WORDS: dict = {
    "heavy": r"(?:ساختمان|بنایی|بنّایی|\bبنا\b|باربر|حمال|کشاورز|باغبان|کار\s*(?:بدنی|سنگین)|جابجایی|جابه\s*جایی|\bconstruction|labou?rer|\bfarm(?:er|ing)|\bmover\b|heavy\s+(?:work|lifting)|manual\s+(?:work|labou?r)|\bbuilder\b|عامل\s*بناء|بناء|فلاح|حمّال|حمال|عمل\s*شاق|عمل\s*يدوي)",
    "driver": r"(?:راننده|رانندگی|تاکسی|اسنپ|تپسی|کامیون|اتوبوس|پیک|موتور\s*سوار|\bdriver\b|\bdriving\b|\btaxi\b|\buber\b|\btruck|\bdelivery\b|\bcourier\b|سائق|سواقة|سياقة|توصيل|تاكسي)",
    "shift": r"(?:شیفت|شب\s*کار|شب‌کار|پرستار|نگهبان|اورژانس|آتش\s*نشان|آتش‌نشان|پلیس|\bnight\s+shift|\bshift\s*(?:work|s)?\b|\bnurse\b|security\s+guard|paramedic|ممرض|ورديات|مناوبة|حارس)",
    "home": r"(?:خانه\s*دار|خانه‌دار|بچه\s*داری|بچه‌داری|کار\s*خانه|کارهای\s*خانه|housewife|homemaker|stay[- ]at[- ]home|housework|ربة\s*منزل|ربه\s*منزل|أعمال\s*المنزل)",
    "standing": r"(?:فروشنده|مغازه|آرایشگر|کارخانه|خط\s*تولید|معلم|آشپز|نانوا|کافه|گارسون|رستوران|صندوق\s*دار|مکانیک|جوشکار|سرپا|ایستاده|\bshop\b|\bretail\b|\bcashier\b|\bwaiter\b|\bchef\b|\bcook\b|\bteacher\b|hairdresser|\bbarista\b|\bfactory\b|on\s+my\s+feet|stand(?:ing)?\s+(?:all|most)|بائع|محل\s*تجاري|حلاق|طباخ|نادل|معلم|مصنع|واقف)",
    "desk": r"(?:پشت\s*میز|کارمند|اداری|کامپیوتر|رایانه|برنامه\s*نویس|برنامه‌نویس|حسابدار|منشی|دانشجو|دانش\s*آموز|دانش‌آموز|مهندس|وکیل|طراح|نویسنده|دورکار|می\s*نشینم|می‌نشینم|\bdesk\b|\boffice\b|\bcomputer\b|\blaptop\b|\bdeveloper\b|\bprogrammer\b|\bsoftware\b|\baccountant\b|\bstudent\b|\bdesigner\b|\bwriter\b|\bengineer\b|\bsit(?:ting)?\b|مكتب|موظف|حاسوب|مبرمج|محاسب|طالب|مهندس|جالس)",
}
_JOB_RX = {k: re.compile(v, re.I) for k, v in _JOB_WORDS.items()}
JOBS = tuple(_JOB_WORDS)
_NO_PREFERENCE = re.compile(r"(?:فرقی\s*(?:نمی\s*کند|نمی‌کند|ندارد|نداره)|مهم\s*نیست|نمی\s*خوام\s*بگم|نمی‌خواهم\s*بگویم|ترجیح\s*می\s*دم\s*نگم|هیچ(?:کدام|کدوم)?\b|\bdoes(?:n'?t|\s+not)\s+matter|\bno\s+matter|\bprefer\s+not|\bnone\b|لا\s*يهم|لا\s*فرق)", re.I)

# job id -> candidate move ids in rank order (all are keys of ``move_library.MOVES``; the library filters by the user's limit and gentleness).
JOB_MOVES: dict = {
    "desk": ("chin_tuck", "neck_side_stretch", "chest_stretch", "scapula_squeeze", "shoulder_circles", "hip_flexor_stretch", "glute_bridge", "cat_cow"),
    "standing": ("calf_stretch", "hamstring_stretch", "pelvic_tilt", "cat_cow", "child_pose", "calf_raise", "glute_bridge", "chair_squat"),
    "driver": ("hip_flexor_stretch", "neck_side_stretch", "chin_tuck", "pelvic_tilt", "glute_bridge", "shoulder_circles", "cat_cow", "hamstring_stretch"),
    "heavy": ("child_pose", "pelvic_tilt", "knee_to_chest", "cat_cow", "chest_stretch", "cross_body_shoulder_stretch", "hamstring_stretch", "bird_dog"),
    "shift": ("calf_stretch", "hamstring_stretch", "chin_tuck", "pelvic_tilt", "march_in_place", "child_pose", "chest_stretch", "glute_bridge"),
    "home": ("cat_cow", "child_pose", "hamstring_stretch", "chest_stretch", "glute_bridge", "chair_squat", "scapula_squeeze", "wall_push_up"),
}

# sore-area key (``programme_interview._AREA_WORDS``) -> library regions whose gentle moves serve it. «joints» (a general joint pain) = the weight-bearing joints.
AREA_REGIONS: dict = {"knee": ("knee",), "back": ("back",), "neck": ("neck",), "shoulder": ("shoulders",), "hip": ("hips",), "ankle": ("ankle",), "foot": ("ankle",),
                      "wrist": ("wrist",), "elbow": ("wrist",), "joints": ("knee", "hips")}
# the region whose «why» sentence explains the moves (copy key programme.area.why.<id>)
AREA_WHY = {"knee": "knee", "back": "back", "neck": "neck", "shoulder": "shoulders", "hip": "hips", "joints": "joints"}


def job_of(text: str) -> Optional[str]:
    """The job group a free text names (fa / ar / en), else None."""
    t = " ".join(str(text or "").lower().split())
    if not t:
        return None
    for job in JOBS:
        if _JOB_RX[job].search(t):
            return job
    return None


def no_preference(text: str) -> bool:
    return bool(_NO_PREFERENCE.search(" ".join(str(text or "").split())))


def parse_job(text: str) -> Optional[tuple]:
    """(job, kept_text) from the answer to «what is your work like?». Any plain answer is accepted: a known group -> that group, anything else -> «general»
    (the generic session) with the user's own words kept for memory; «no preference» -> general without text. None only for an empty reply."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    job = job_of(t)
    if job:
        return job, t[:120]
    if no_preference(t):
        return "general", ""
    return "general", t[:120]


def regional_moves(areas: Iterable[str], *, per_region: int = 2, limit_areas: Optional[set] = None) -> list:
    """Gentle library moves of the sore areas: rehabilitation moves first, then the gentle home moves of the same region. Never a move that loads a sensitive area."""
    from backend.app.services.i8 import move_library as ml

    avoid = set(limit_areas or ())
    regions: list = []
    for area in sorted(set(areas)):
        for region in AREA_REGIONS.get(area, ()):
            if region not in regions:
                regions.append(region)
    pools: list = []
    for region in regions[:3]:
        pool = [m for m in ml.MOVES if ml.REGION.get(m) == region and ml.MOVES[m][5] and not (set(ml.MOVES[m][4]) & avoid)]
        pool.sort(key=lambda m: ml.CATEGORY.get(m) != "physio")
        pools.append(pool[:per_region])
    picked: list = []
    for rank in range(per_region):  # round-robin: every sore region gets its first move before any region gets its second
        for pool in pools:
            if rank < len(pool) and pool[rank] not in picked:
                picked.append(pool[rank])
    return picked


def job_moves(job: Optional[str], *, gentle: bool, limit_areas: Optional[set] = None) -> list:
    """The job's candidate moves the user can do (library filter); [] for «general» / unknown."""
    from backend.app.services.i8 import move_library as ml

    return [m for m in JOB_MOVES.get(job or "", ()) if ml.suitable(m, bool(gentle), set(limit_areas or ()))]


def why_keys(job: Optional[str], areas: Iterable[str]) -> list:
    """Catalog keys of the «why» sentences: the job's, then each sore area's (once each)."""
    keys = []
    if job in JOB_MOVES:
        keys.append(f"programme.job.why.{job}")
    seen: list = []
    for area in sorted(set(areas)):
        why = AREA_WHY.get(area)
        if why and why not in seen:
            seen.append(why)
            keys.append(f"programme.area.why.{why}")
    return keys
