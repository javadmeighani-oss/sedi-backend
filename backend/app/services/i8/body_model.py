"""R-126 / R-126 am.3 + am.5 (Javad 2026-11-29, D-579..D-581): Sedi's BODY MODEL - the structured knowledge a smart coach stands on.

What it holds (static, deterministic, no model call, no storage; P1a of the lifestyle programme «مسیر سلامت»):
  * the five LIFE STAGES (child, teen, adult, middle, senior) with the weekly movement targets of each (WHO 2020 physical-activity guidelines),
    sex- and age-specific care notes (what matters at each stage and for each sex);
  * the MUSCLE GROUPS and, per ACTIVITY (walking, football, martial arts, yoga, swimming, gym…), which groups it works and its approximate MET
    value (rounded, after the 2011 Compendium of Physical Activities) - so a free report such as «یک ساعت فوتبال» becomes an approximate ENERGY
    figure and a MUSCLE-coverage story (the coach speaks of a daily target and coverage, never of a list of moves);
  * the SAFETY rules: activity energy is approximate; a daily calorie RANGE exists only behind the R-133 guard (energy_budget.py), and no restriction is ever offered
    and never to a child, a teenager, an older adult, a pregnant woman or when eating-disorder signs appear (Javad's energy boundary, D-581).

Names come from the copy catalog (body.stage.* / body.muscle.* / body.activity.*, fa / ar / en). Owners: I8 (this module), read by the «امروز» engine
(P2), the coach voice and the report section (P7). Nothing here stores or sends anything."""
from __future__ import annotations

import re
from typing import Any, Optional

from backend.app import sedi_copy

# ---- life stages ---------------------------------------------------------------------------------------------------------------------------------
STAGES = ("child", "teen", "adult", "middle", "senior")
_STAGE_MAX_AGE = (("child", 12), ("teen", 17), ("adult", 39), ("middle", 64))


def life_stage(age: Optional[int]) -> Optional[str]:
    """The life stage of an age in whole years (None when unknown / impossible)."""
    if age is None or not isinstance(age, int) or age < 0 or age > 120:
        return None
    for stage, top in _STAGE_MAX_AGE:
        if age <= top:
            return stage
    return "senior"


def age_from_birth_year(birth_year: Optional[int], current_year: int) -> Optional[int]:
    if not birth_year or not isinstance(birth_year, int) or birth_year > current_year or birth_year < current_year - 120:
        return None
    return current_year - birth_year


# WHO 2020 guidelines on physical activity and sedentary behaviour (rounded, per stage). Minutes per WEEK unless stated; null = not a target.
TARGETS: dict[str, dict[str, Any]] = {
    "child": {"daily_min": 60, "vigorous_days": 3, "strength_days": 3, "balance_days": 0, "play_based": True},
    "teen": {"daily_min": 60, "vigorous_days": 3, "strength_days": 3, "balance_days": 0, "play_based": False},
    "adult": {"moderate_week": (150, 300), "vigorous_week": (75, 150), "strength_days": 2, "balance_days": 0},
    "middle": {"moderate_week": (150, 300), "vigorous_week": (75, 150), "strength_days": 2, "balance_days": 0},
    "senior": {"moderate_week": (150, 300), "vigorous_week": (75, 150), "strength_days": 2, "balance_days": 3},
}

# what matters at each stage / for each sex (keys of the care notes; the sentence lives in the catalog: body.focus.{stage} / body.note.{key})
STAGE_FOCUS = {"child": "play_growth", "teen": "form_growth", "adult": "fitness_strength", "middle": "prevention_strength", "senior": "balance_muscle_bones"}
# (stage, sex) -> extra care notes; "any" = both sexes
SEX_STAGE_NOTES: dict[tuple[str, str], tuple[str, ...]] = {
    ("teen", "female"): ("energy_availability",),
    ("teen", "male"): ("form_not_max_loads",),
    ("adult", "female"): ("pregnancy_ask_doctor", "iron_bone"),
    ("middle", "female"): ("menopause_bones", "pregnancy_ask_doctor"),
    ("middle", "male"): ("heart_check_start",),
    ("senior", "female"): ("bone_density", "fall_prevention"),
    ("senior", "male"): ("fall_prevention", "muscle_loss"),
    ("child", "any"): ("no_heavy_max_loads",),
    ("senior", "any"): ("start_slow_clear_with_doctor",),
}


def care_notes(stage: Optional[str], sex: Optional[str]) -> tuple[str, ...]:
    """The care-note keys for this stage and sex (unknown sex = the notes of both sexes without duplicates); () when the stage is unknown."""
    if stage not in STAGES:
        return ()
    sexes = [sex] if sex in ("male", "female") else ["male", "female"]
    out: list[str] = []
    for s in [*sexes, "any"]:
        for note in SEX_STAGE_NOTES.get((stage, s), ()):
            if note not in out:
                out.append(note)
    return tuple(out)


# ---- muscle groups + activities ------------------------------------------------------------------------------------------------------------------
MUSCLES = ("shoulders", "chest", "upper_back", "lower_back", "core", "glutes", "quads", "hamstrings", "calves", "arms", "heart_lungs")

_LEGS = ("quads", "hamstrings", "glutes", "calves")
# activity -> (approximate MET after the 2011 Compendium, groups it works)
ACTIVITIES: dict[str, tuple[float, tuple[str, ...]]] = {
    "walking": (3.5, (*_LEGS, "heart_lungs")),
    "brisk_walking": (4.5, (*_LEGS, "core", "heart_lungs")),
    "jogging": (7.0, (*_LEGS, "core", "heart_lungs")),
    "running": (9.8, (*_LEGS, "core", "heart_lungs")),
    "cycling": (6.0, ("quads", "hamstrings", "glutes", "calves", "heart_lungs")),
    "swimming": (6.0, ("shoulders", "upper_back", "chest", "core", "arms", "quads", "heart_lungs")),
    "yoga": (2.5, ("core", "lower_back", "shoulders", "hamstrings", "glutes")),
    "pilates": (3.0, ("core", "lower_back", "glutes", "shoulders")),
    "stretching": (2.3, ("hamstrings", "lower_back", "shoulders", "calves")),
    "weights": (4.5, ("chest", "upper_back", "shoulders", "arms", "quads", "glutes", "core")),
    "home_workout": (3.8, ("core", "chest", "shoulders", "quads", "glutes", "arms")),
    "football": (7.0, (*_LEGS, "core", "heart_lungs")),
    "basketball": (6.5, (*_LEGS, "shoulders", "arms", "core", "heart_lungs")),
    "volleyball": (4.0, ("shoulders", "arms", "quads", "calves", "core")),
    "martial_arts": (10.3, ("core", "shoulders", "arms", "quads", "glutes", "calves", "heart_lungs")),
    "boxing": (5.5, ("shoulders", "arms", "core", "chest", "quads", "heart_lungs")),
    "dance": (5.0, (*_LEGS, "core", "heart_lungs")),
    "stairs": (4.0, ("quads", "glutes", "calves", "heart_lungs")),
    "housework": (3.3, ("core", "arms", "quads", "lower_back")),
    "gardening": (3.8, ("lower_back", "arms", "quads", "glutes", "shoulders")),
    "hiking": (6.0, (*_LEGS, "core", "heart_lungs")),
    "table_tennis": (4.0, ("arms", "shoulders", "quads", "calves")),
    "badminton": (4.5, ("shoulders", "arms", "quads", "calves", "core")),
    "tennis": (7.3, ("shoulders", "arms", "core", "quads", "calves", "heart_lungs")),
    "jump_rope": (11.0, ("calves", "quads", "shoulders", "core", "heart_lungs")),
}

# words that name an activity in a free report (folded: lower-case, half-space = space, Arabic letters unified); the longest match wins
_ALIASES: dict[str, tuple[str, ...]] = {
    "walking": ("پیاده روی", "قدم زدن", "قدم", "راه رفتن", "walk", "walking", "walked", "المشي", "مشي", "مشيت"),
    "brisk_walking": ("پیاده روی تند", "پیاده روی سریع", "brisk walk", "brisk walking", "power walk", "المشي السريع"),
    "jogging": ("دو آهسته", "دویدن آهسته", "جاگینگ", "jog", "jogged", "jogging", "الركض الخفيف", "هرولة"),
    "running": ("دویدن", "دو صبحگاهی", "run", "ran", "running", "الجري", "ركض", "ركضت", "جريت"),
    "cycling": ("دوچرخه", "دوچرخه سواری", "cycling", "bike", "bicycle", "الدراجة", "ركوب الدراجة"),
    "swimming": ("شنا", "استخر", "swim", "swimming", "السباحة", "سباحة"),
    "yoga": ("یوگا", "yoga", "اليوغا", "يوغا"),
    "pilates": ("پیلاتس", "pilates", "البيلاتس", "بيلاتس"),
    "stretching": ("کشش", "حرکات کششی", "انعطاف", "stretch", "stretching", "الإطالة", "تمارين الإطالة"),
    "weights": ("وزنه", "بدنسازی", "باشگاه", "تمرین با وزنه", "weights", "weight training", "gym", "lifting", "الأثقال", "تمارين الأثقال", "نادي رياضي"),
    "home_workout": ("تمرین در خانه", "ورزش در خانه", "تمرین خانگی", "home workout", "bodyweight", "تمرين منزلي"),
    "football": ("فوتبال", "فوتسال", "football", "soccer", "futsal", "كرة القدم"),
    "basketball": ("بسکتبال", "basketball", "كرة السلة"),
    "volleyball": ("والیبال", "volleyball", "الكرة الطائرة"),
    "martial_arts": ("رزمی", "کاراته", "تکواندو", "جودو", "کیک بوکس", "کشتی", "karate", "taekwondo", "judo", "kickboxing", "martial arts", "wrestling",
                     "الفنون القتالية", "كاراتيه", "تايكوندو"),
    "boxing": ("بوکس", "مشت زنی", "boxing", "الملاكمة"),
    "dance": ("رقص", "زومبا", "dance", "dancing", "zumba", "الرقص"),
    "stairs": ("پله", "پله نوردی", "stairs", "stair climbing", "الدرج", "صعود الدرج"),
    "housework": ("کار خانه", "کار خونه", "نظافت خانه", "خانه تکانی", "خونه تکانی", "housework", "cleaning the house", "الأعمال المنزلية"),
    "gardening": ("باغبانی", "gardening", "البستنة"),
    "hiking": ("کوه", "کوهنوردی", "کوهپیمایی", "hiking", "mountain", "تسلق الجبال", "الجبل"),
    "table_tennis": ("پینگ پنگ", "تنیس روی میز", "table tennis", "ping pong", "كرة الطاولة"),
    "badminton": ("بدمینتون", "badminton", "الريشة الطائرة"),
    "tennis": ("تنیس", "tennis", "التنس"),
    "jump_rope": ("طناب زنی", "طناب", "jump rope", "skipping", "نط الحبل"),
}


def _compile() -> list[tuple[str, re.Pattern]]:
    from backend.app.services.i5.specialty_lexicon import fold

    letters = "ء-غف-يٮ-ۓ"
    out = []
    for act, words in _ALIASES.items():
        folded = sorted({fold(w) for w in words}, key=len, reverse=True)
        body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)
        out.append((act, re.compile(r"(?<![a-z" + letters + r"])(?:" + body + r")(?![a-z" + letters + r"])")))
    return out


_RX: Optional[list] = None


def find_activity(text: str) -> Optional[str]:
    """The activity a free report names («یک ساعت فوتبال بازی کردم» -> football; the longest alias wins), or None. Never raises."""
    global _RX
    try:
        if _RX is None:
            _RX = _compile()
        from backend.app.services.i5.specialty_lexicon import fold

        t = fold(text or "")
        best: tuple[int, Optional[str]] = (0, None)
        for act, rx in _RX:
            for m in rx.finditer(t):
                if len(m.group(0)) > best[0]:
                    best = (len(m.group(0)), act)
        return best[1]
    except Exception:  # noqa: BLE001
        return None


def met(activity: Optional[str]) -> Optional[float]:
    item = ACTIVITIES.get(activity or "")
    return item[0] if item else None


def muscles(activity: Optional[str]) -> tuple[str, ...]:
    item = ACTIVITIES.get(activity or "")
    return item[1] if item else ()


def intensity_level(met_value: Optional[float]) -> Optional[str]:
    """«light» (< 3 MET), «moderate» (3 - 5.9), «vigorous» (>= 6) - the standard bands; None when unknown."""
    if met_value is None:
        return None
    return "light" if met_value < 3.0 else ("moderate" if met_value < 6.0 else "vigorous")


def energy_kcal(activity: Optional[str], minutes: Optional[float], weight_kg: Optional[float]) -> Optional[int]:
    """APPROXIMATE energy of the activity in kcal = MET x weight (kg) x hours, rounded to 10; None when any input is unknown / absurd.
    (Activity energy only - food is never converted into a calorie figure or target.)"""
    m = met(activity)
    try:
        if m is None or minutes is None or weight_kg is None or not (0 < float(minutes) <= 24 * 60) or not (20 <= float(weight_kg) <= 350):
            return None
        return int(round(m * float(weight_kg) * float(minutes) / 60.0, -1))
    except (TypeError, ValueError):
        return None


def coverage(activities: list[str]) -> dict[str, int]:
    """How many of the given (reported) activities worked each muscle group - the raw material of the weekly coverage story."""
    out: dict[str, int] = {m: 0 for m in MUSCLES}
    for a in activities or []:
        for g in muscles(a):
            out[g] += 1
    return out


def uncovered(activities: list[str]) -> tuple[str, ...]:
    """Muscle groups NO reported activity worked (what the coach can suggest to move next)."""
    cov = coverage(activities)
    return tuple(m for m in MUSCLES if cov[m] == 0)


# ---- safety (the energy boundary) --------------------------------------------------------------------------------------------------------------
# The cues are written in FOLDED letters (specialty_lexicon.fold: Arabic yeh/kaf/teh-marbuta/hamza variants and diacritics unified, half-space = space), and
# the input is folded the same way, so «لا اريد ان اكل» and «لا أريد أن آكل», «ميترسم» and «می‌ترسم» are one phrase (Codex P2, PR 238).
_ED_CUES = re.compile(
    r"نمی\s*خوام\s*غذا\s*بخورم|از\s*خوردن\s*(?:می\s*ترسم|میترسم|متنفرم)|بعد\s*(?:از\s*)?غذا\s*(?:استفراغ|قی)|خودم\s*رو\s*گرسنه|روزها\s*چیزی\s*نمی\s*خورم|"
    r"چاق\s*شدن\s*می\s*ترسم|بی\s*اشتهایی\s*عصبی|پرخوری\s*عصبی|"
    r"\banorexi|\bbulimi|\bbinge[\s-]?eat|\bpurg(?:e|ing)\b|\bstarv(?:e|ing)\s+myself\b|\bafraid\s+of\s+(?:eating|gaining\s+weight)\b|\bmake\s+myself\s+(?:throw\s+up|vomit)\b|"
    r"لا\s*ارید\s*ان\s*اکل|اخاف\s*من\s*الاکل|اتقیا\s*بعد\s*الاکل|فقدان\s*الشهیه\s*العصبی",
    re.I,
)


def eating_disorder_signs(text: Optional[str]) -> bool:
    """The user's own words carry signs of an eating disorder (cautious; a hit stops every restriction and opens a supportive talk, never a diet)."""
    if not text:
        return False
    from backend.app.services.i5.specialty_lexicon import fold

    return bool(_ED_CUES.search(fold(str(text))))


def restriction_allowed(stage: Optional[str], *, pregnant: bool = False, eating_disorder: bool = False) -> bool:
    """May Sedi even SPEAK of eating less / a reduced intake for this person? Never for a child, a teenager, an older adult, a pregnant woman,
    anyone with eating-disorder signs, or when the stage is unknown (R-014 safety: no diet advice by guess)."""
    return stage in ("adult", "middle") and not pregnant and not eating_disorder


# ---- names (copy catalog) ------------------------------------------------------------------------------------------------------------------------
def name(kind: str, key: str, language: Optional[str]) -> str:
    """The localized name of a stage / muscle / activity («body.stage.senior», «body.muscle.core», «body.activity.football»)."""
    raw = (language or "fa").lower()[:2]
    lang = raw if raw in ("fa", "ar", "en") else "fa"
    full = f"body.{kind}.{key}"
    return sedi_copy.t(full, lang) if sedi_copy.has(full) else key
