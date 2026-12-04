"""R-134 F1 (Javad 2026-12-05, D-648/D-651): Sedi's ANATOMY model of the musculoskeletal regions - the structured body knowledge the physiotherapy
section (home programmes, centre sessions, reports) stands on.

What it holds (static, deterministic, no model call, no storage; the physiotherapy twin of ``body_model``):
  * the four first REGIONS (knee, low back, neck, shoulder) with their bones, joints, ligaments / discs / cartilage and muscle groups;
  * what changes with the LIFE STAGE (child ... senior) and the SEX (growth plates, joint alignment, peak bone mass, cartilage wear, menopause
    bone loss, muscle loss) as short care notes - the same five stages as ``body_model``;
  * ``find_region(text)`` (free text in fa / ar / en -> region) and ``brief(region, language, stage, sex)`` (a compact, certain, jargon-light
    paragraph: what the region is made of + what matters at this age and sex).

Names and sentences live in the copy catalog (anatomy.* keys, fa / ar / en; R-043). Owners: I8 (this module; read by the physiotherapy programme,
the coach voice and the report section). It gives KNOWLEDGE only - never a diagnosis, a drug or a prescription change (R-033, R-134)."""
from __future__ import annotations

import re
from typing import Optional

from backend.app import sedi_copy
from backend.app.services.i8 import body_model

# ---- regions and their structures --------------------------------------------------------------------------------------------------------------
REGIONS = ("knee", "low_back", "neck", "shoulder")

# region -> kind -> structure ids. Names: anatomy.structure.{id}; the muscle groups reuse body.muscle.{id} (body_model.MUSCLES).
STRUCTURES: dict[str, dict[str, tuple[str, ...]]] = {
    "knee": {
        "bones": ("femur", "tibia", "patella", "fibula"),
        "joints": ("tibiofemoral_joint", "patellofemoral_joint"),
        "soft": ("acl", "pcl", "mcl", "lcl", "meniscus"),
        "muscles": ("quads", "hamstrings", "calves"),
    },
    "low_back": {
        "bones": ("lumbar_vertebrae", "sacrum"),
        "joints": ("facet_joints",),
        "soft": ("intervertebral_disc",),
        "muscles": ("erector_spinae", "multifidus", "core", "glutes"),
    },
    "neck": {
        "bones": ("cervical_vertebrae",),
        "joints": ("facet_joints",),
        "soft": ("intervertebral_disc",),
        "muscles": ("upper_trapezius", "sternocleidomastoid", "deep_neck_flexors"),
    },
    "shoulder": {
        "bones": ("humerus", "scapula", "clavicle"),
        "joints": ("glenohumeral_joint", "ac_joint"),
        "soft": ("rotator_cuff",),
        "muscles": ("deltoid", "upper_back", "chest"),
    },
}
KINDS = ("bones", "joints", "soft", "muscles")

# ---- life stage x sex: what changes in the body (catalog: anatomy.note.{key}) ---------------------------------------------------------------------
STAGE_SEX_NOTES: dict[tuple[str, str], tuple[str, ...]] = {
    ("child", "any"): ("growth_plates",),
    ("teen", "any"): ("growth_plates",),
    ("teen", "female"): ("female_alignment",),
    ("adult", "any"): ("peak_bone",),
    ("adult", "female"): ("female_alignment",),
    ("middle", "any"): ("cartilage_wear",),
    ("middle", "female"): ("menopause_bone", "female_alignment"),
    ("senior", "any"): ("cartilage_wear", "muscle_loss_balance"),
    ("senior", "female"): ("menopause_bone",),
}


def notes_for(stage: Optional[str], sex: Optional[str]) -> tuple[str, ...]:
    """The anatomy-note keys for this life stage and sex (unknown sex = the notes of both sexes without duplicates); () when the stage is unknown."""
    if stage not in body_model.STAGES:
        return ()
    sexes = [sex] if sex in ("male", "female") else ["male", "female"]
    out: list[str] = []
    for s in [*sexes, "any"]:
        for note in STAGE_SEX_NOTES.get((stage, s), ()):
            if note not in out:
                out.append(note)
    return tuple(out)


# ---- finding the region in free text ----------------------------------------------------------------------------------------------------------
# words that name a region (folded at compile time: lower-case, half-space = space, Arabic letters unified); the longest match wins
_ALIASES: dict[str, tuple[str, ...]] = {
    "knee": ("زانو", "زانوی", "زانو درد", "زانوم", "زانوهام", "knee", "knees", "الركبة", "ركبة", "ركبتي"),
    "low_back": ("کمر", "کمر درد", "کمردرد", "کمرم", "ستون فقرات کمری", "مهره های کمر", "دیسک کمر", "lower back", "low back", "lumbar",
                 "back pain", "أسفل الظهر", "اسفل الظهر", "الظهر", "ألم الظهر", "الفقرات القطنية", "القطنية"),
    "neck": ("گردن", "گردن درد", "گردنم", "مهره های گردن", "دیسک گردن", "neck", "cervical", "الرقبة", "العنق", "رقبتي", "الفقرات العنقية"),
    "shoulder": ("شانه", "شانه ام", "کتف", "کتفم", "روتاتور کاف", "shoulder", "shoulders", "rotator cuff", "الكتف", "كتفي"),
}


def _compile() -> list[tuple[str, re.Pattern]]:
    from backend.app.services.i5.specialty_lexicon import fold

    letters = "ء-غف-يٮ-ۓ"
    out = []
    for region, words in _ALIASES.items():
        folded = sorted({fold(w) for w in words}, key=len, reverse=True)
        body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)
        out.append((region, re.compile(r"(?<![a-z" + letters + r"])(?:" + body + r")(?![a-z" + letters + r"])")))
    return out


_RX: Optional[list] = None


def find_region(text: str) -> Optional[str]:
    """The region a free text names («زانوم درد می‌کند», "my lower back", «ألم الكتف»; the longest alias wins), or None. Never raises."""
    global _RX
    try:
        if _RX is None:
            _RX = _compile()
        from backend.app.services.i5.specialty_lexicon import fold

        t = fold(text or "")
        best: tuple[int, Optional[str]] = (0, None)
        for region, rx in _RX:
            for m in rx.finditer(t):
                if len(m.group(0)) > best[0]:
                    best = (len(m.group(0)), region)
        return best[1]
    except Exception:  # noqa: BLE001
        return None


# ---- names and the brief (copy catalog) ---------------------------------------------------------------------------------------------------------
def _lang(language: Optional[str]) -> str:
    raw = (language or "fa").lower()[:2]
    return raw if raw in ("fa", "ar", "en") else "fa"


def region_name(region: str, language: Optional[str]) -> str:
    key = f"anatomy.region.{region}"
    return sedi_copy.t(key, _lang(language)) if sedi_copy.has(key) else region


def structure_name(structure: str, language: Optional[str]) -> str:
    """The localized name of a structure («anatomy.structure.acl») or, for a muscle group of the body model, «body.muscle.quads»."""
    lang = _lang(language)
    for key in (f"anatomy.structure.{structure}", f"body.muscle.{structure}"):
        if sedi_copy.has(key):
            return sedi_copy.t(key, lang)
    return structure


def structures(region: str, kind: str, language: Optional[str]) -> list[str]:
    """The localized names of one kind of structures of a region (bones, joints, soft, muscles); [] for an unknown region / kind."""
    return [structure_name(s, language) for s in STRUCTURES.get(region, {}).get(kind, ())]


def brief(region: Optional[str], language: Optional[str], stage: Optional[str] = None, sex: Optional[str] = None) -> str:
    """A compact paragraph about the region: what it is, what it is made of (bones, joints, soft structures, muscles) and - when the age / sex
    are known - what matters at this stage. "" for an unknown region. Plain statements only (no diagnosis, no advice to change treatment)."""
    if region not in STRUCTURES:
        return ""
    lang = _lang(language)
    comma = "، " if lang in ("fa", "ar") else ", "
    parts = [sedi_copy.t(f"anatomy.overview.{region}", lang)]
    lines = []
    for kind in KINDS:
        names = structures(region, kind, lang)
        if names:
            lines.append(sedi_copy.t(f"anatomy.kind.{kind}", lang, items=comma.join(names)))
    if lines:
        parts.append("\n".join(lines))
    notes = [sedi_copy.t(f"anatomy.note.{k}", lang) for k in notes_for(stage, sex) if sedi_copy.has(f"anatomy.note.{k}")]
    if notes:
        parts.append(" ".join(notes))
    return "\n\n".join(parts)
