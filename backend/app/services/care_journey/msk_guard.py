"""R-134 F1 (Javad 2026-12-05, D-648/D-651): the MUSCULOSKELETAL RED-FLAG guard of the physiotherapy / orthopaedic care journey.

A joint, back or neck complaint is usually managed with rest from the load and a cold pack - but a few signs mean the person must NOT wait and
must NOT be given routine «until the visit» advice (R-122: a real life-threatening sign keeps one field-specific urgent line). This module reads the
user's own words (the doctor request and the explanation they gave) and answers with a LEVEL:
  * ``urgent`` - go to the emergency room now: loss of bladder / bowel control, numbness between the legs (saddle area), sudden weakness or
    numbness of a limb, a deformed limb or being unable to bear weight after a fall or accident;
  * ``soon``  - be seen today / within a day: a hot red swollen joint with fever, pain that wakes the person at night together with weight loss;
  * ``None``   - nothing unusual: the routine care of the field applies.
It is deterministic (no model call), cautious (a flag needs a COMBINATION of facts inside ONE clause - never a lone word), trilingual, and fail-open
(an error = None, the routine block stays). It never diagnoses; the line it selects is a fixed catalog text (journey.care.redflag.msk.*).
General emergencies (chest pain, stroke signs, self-harm...) stay with the I4 safety layer - this module only guards THIS field's routine advice."""
from __future__ import annotations

import re
from typing import Iterable, Optional

from backend.app import sedi_copy

_LETTERS = "ء-غف-يٮ-ۓ"
_CLAUSE_SPLIT = re.compile(r"[.!?؟؛;\n]+")


def _alt(words: Iterable[str]) -> str:
    """Alternation of whole words, folded exactly as the input is (specialty_lexicon.fold; spaces = any whitespace). A leading «و» (Arabic /
    Persian conjunction written attached: «ولا أستطيع») does not hide the word."""
    from backend.app.services.i5.specialty_lexicon import fold

    folded = sorted({fold(w) for w in words}, key=len, reverse=True)
    body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)
    return r"(?<![a-z" + _LETTERS + r"])(?:و)?(?:" + body + r")(?![a-z" + _LETTERS + r"])"


def _gap(n: int) -> str:
    return r"(?:\s+\S+){0," + str(n) + r"}\s+"


def _n(pattern: str) -> tuple:
    """A SYMPTOM component: when the user denies it («no fever», «تب ندارم», «not deformed») it does not count (Codex P2, PR 254)."""
    return (pattern, True)


# a denial right BEFORE the symptom word («no saddle numbness», «without fever», «not deformed», «بدون تب», «لا يوجد خدر») or right AFTER it
# («تب ندارم», «بی‌حسی نیست», «کج نشده»). Loss-of-ability phrases («can't control», «نمی‌توانم»…) are never denials of a symptom.
_PRE_DENY_WORDS = ("not", "no", "without", "never", "isn't", "isn’t", "isn t", "aren't", "aren’t", "wasn't", "wasn’t", "doesn't", "doesn’t", "don't have",
                   "don’t have", "dont have", "didn't have", "didn’t have", "neither", "nor", "بدون", "هیچ", "نه", "لا", "لا يوجد", "ليس", "ليست", "بلا", "لم", "ما فيش")
_POST_DENY_WORDS = ("ندارم", "ندارد", "نیست", "نیستم", "نشده", "نشد", "نبود", "نداشتم", "ندارد", "لا يوجد", "غير موجود", "ليس موجودا")
_PRE_WINDOW = 18
_POST_WINDOW = 16


def _build() -> dict:
    bladder = _alt(("ادرار", "ادرارم", "مدفوع", "مدفوعم", "مثانه", "مثانم", "روده", "bladder", "bowel", "bowels", "urine", "stool", "البول", "البراز", "المثانة",
                    "الامعاء", "الأمعاء"))
    ctrl = _alt(("کنترل", "control", "التحكم", "السيطرة"))
    neg = _alt(("ندارم", "از دست دادم", "از دست رفته", "نمی تونم", "نمیتونم", "نمی توانم", "نمیتوانم", "نمی کنم", "نمیکنم", "lost", "loss of", "loss", "can't",
                "cant", "can t", "can’t", "cannot", "unable", "no", "لا استطيع", "لا أستطيع", "فقدت", "فقدان", "لا يمكنني"))
    incont = _alt(("بی اختیار", "بی اختیاری", "سلس", "نشت", "incontinence", "incontinent", "leaking", "leak", "تسرب"))
    g2 = _gap(2)
    bladder_bowel = "|".join((
        ctrl + g2 + bladder + g2 + neg,          # «کنترل ادرار ندارم»
        neg + g2 + ctrl + g2 + bladder,          # «نمی‌توانم ادرارم را کنترل کنم» (bladder between), «can't control my bladder»
        neg + g2 + bladder + g2 + ctrl,          # «loss of bowel control»
        bladder + g2 + ctrl + g2 + neg,          # «ادرارم را کنترل نمی‌کنم»
        bladder + g2 + incont,                   # «ادرارم بی‌اختیار شده»
        incont + g2 + bladder,                   # «سلس ادرار»
    ))
    saddle = _alt(("بی حسی بین پا", "بی حسی بین پاها", "بی حسی ناحیه نشیمن", "بی حسی کشاله", "بی حسی اطراف مقعد", "saddle numbness", "numb between my legs",
                   "numbness between my legs", "numb in the groin", "numbness around the anus", "خدر بين الساقين", "خدر في منطقة الجلوس", "خدر حول الشرج"))
    sudden = _alt(("ناگهان", "ناگهانی", "یهو", "یهویی", "suddenly", "sudden", "فجاة", "فجأة", "مفاجئ", "مفاجيء"))
    weakness = _alt(("ضعیف", "ضعف", "بی حس", "بی حسی", "کرخت", "فلج", "numb", "numbness", "weak", "weakness", "paralysed", "paralyzed", "can't feel", "cant feel",
                     "can’t feel", "خدر", "ضعف", "شلل", "تنميل", "لا اشعر", "لا أشعر"))
    limb = _alt(("پا", "پام", "پایم", "پاهام", "پاهایم", "دست", "دستم", "دستام", "دستهایم", "بازو", "بازوم", "ران", "رانم", "ساق", "leg", "legs", "arm", "arms", "foot",
                 "hand", "thigh", "الساق", "الرجل", "رجلي", "اليد", "يدي", "الذراع", "ذراعي", "القدم", "الفخذ"))
    foot_drop = _alt(("افتادگی پا", "foot drop", "پام خالی شد", "leg gave way", "leg gave out"))
    trauma = _alt(("زمین خوردم", "زمین خوردن", "زمین خورد", "افتادم", "افتاد", "سقوط", "تصادف", "ضربه سختی", "از بلندی", "پرت شدم", "fell", "fall", "accident", "crash",
                   "hit by", "سقطت", "حادث", "حادثة", "اصطدام"))
    deform_words = _alt(("کج شده", "کج شد", "شکل عجیب", "شکلش عوض", "بیرون زده", "بیرون زد", "استخوانم بیرون", "deformed", "bent wrong", "bone sticking out",
                         "bone is sticking out", "مشوهة", "مشوه", "عظم بارز", "عظم ظاهر"))
    unable = _alt(("نمی تونم", "نمیتونم", "نمی توانم", "نمیتوانم", "cant", "can t", "can't", "can’t", "cannot", "unable to", "لا استطيع", "لا أستطيع"))
    stand = _alt(("بایستم", "وایسم", "وایستم", "راه بروم", "راه برم", "stand", "walk", "put weight", "bear weight", "الوقوف", "المشي", "الاستناد", "وزن"))
    unable_stand = unable + _gap(4) + stand
    joint = _alt(("مفصل", "مفاصل", "زانو", "زانویم", "زانوم", "شانه", "شانم", "مچ", "آرنج", "آرنجم", "ران", "لگن", "joint", "knee", "shoulder", "ankle", "elbow", "hip",
                  "wrist", "المفصل", "الركبة", "ركبتي", "الكتف", "كتفي", "الكاحل", "المرفق"))
    hot = _alt(("داغ", "قرمز", "ورم", "متورم", "ورم کرده", "red", "hot", "swollen", "warm", "احمر", "ساخن", "منتفخ", "حار"))
    fever = _alt(("تب", "fever", "feverish", "chills", "حمی", "حمى", "سخونة", "حرارة مرتفعة"))
    night = _alt(("شب ها", "شبها", "شب بیدارم", "از خواب بیدارم", "بیدارم می کند", "بیدارم میکند", "بیدارم می کنه", "بیدارم میکنه", "wakes me", "waking me", "at night",
                  "night pain", "ليلا", "ليلاً", "يوقظني", "في الليل", "الم ليلي"))
    wloss = _alt(("کاهش وزن", "وزنم کم", "وزن کم", "لاغر", "weight loss", "losing weight", "lost weight", "unexplained weight", "نقص الوزن", "فقدان الوزن",
                  "نزول الوزن", "انخفاض الوزن"))
    f = re.I
    return {
        "_combos": {
            "sudden_weakness": [[sudden, _n(weakness), limb]],
            "foot_drop": [[foot_drop]],
            "trauma_deformity": [[trauma, _n(deform_words)], [trauma, unable_stand]],
            "hot_joint_fever": [[_n(fever), joint, hot]],
            "night_weight_loss": [[night, _n(wloss)]],
        },
        "_single": {"bladder_bowel": (re.compile(bladder_bowel, f), False), "saddle": (re.compile(saddle, f), True)},
        "_deny": (re.compile(_alt(_PRE_DENY_WORDS) + r"\s*$", f), re.compile(r"^\s*" + _alt(_POST_DENY_WORDS), f)),
    }


_URGENT = ("bladder_bowel", "saddle", "sudden_weakness", "trauma_deformity")
_SOON = ("hot_joint_fever", "night_weight_loss")
_RX: Optional[dict] = None
_ALIAS = {"foot_drop": "sudden_weakness"}


def _compiled() -> dict:
    global _RX
    if _RX is None:
        built = _build()
        combos = {}
        for name, groups in built["_combos"].items():
            combos[name] = [[(re.compile(c[0] if isinstance(c, tuple) else c, re.I), isinstance(c, tuple)) for c in group] for group in groups]
        _RX = {"single": built["_single"], "combos": combos, "deny": built["_deny"]}
    return _RX


def _present(pattern: "re.Pattern", negatable: bool, t: str, deny: tuple) -> bool:
    """Does the (folded) clause report this component? A SYMPTOM component that is denied everywhere it appears does not count."""
    for m in pattern.finditer(t):
        if not negatable:
            return True
        before = t[max(0, m.start() - _PRE_WINDOW):m.start()]
        after = t[m.end():m.end() + _POST_WINDOW]
        if not (deny[0].search(before) or deny[1].search(after)):
            return True
    return False


def flags(text: Optional[str]) -> tuple[str, ...]:
    """The red-flag ids found in the user's words (``bladder_bowel``, ``saddle``, ``sudden_weakness``, ``trauma_deformity``, ``hot_joint_fever``,
    ``night_weight_loss``); () when none or on any error. Every combination must hold inside ONE clause (a sentence)."""
    try:
        if not text or not str(text).strip():
            return ()
        rx = _compiled()
        from backend.app.services.i5.specialty_lexicon import fold

        found: list[str] = []
        for clause in _CLAUSE_SPLIT.split(str(text)):
            t = fold(clause)
            if not t:
                continue
            for name, (pattern, negatable) in rx["single"].items():
                if name not in found and _present(pattern, negatable, t, rx["deny"]):
                    found.append(name)
            for name, groups in rx["combos"].items():
                flag = _ALIAS.get(name, name)
                if flag not in found and any(all(_present(p, n, t, rx["deny"]) for p, n in group) for group in groups):
                    found.append(flag)
        return tuple(found)
    except Exception:  # noqa: BLE001
        return ()


def level(*texts: Optional[str]) -> Optional[str]:
    """``urgent`` / ``soon`` / None for the user's words (all the given texts; each text is read on its own, clause by clause). Urgent wins."""
    found: set[str] = set()
    for x in texts:
        if x:
            found.update(flags(str(x)))
    if found & set(_URGENT):
        return "urgent"
    if found & set(_SOON):
        return "soon"
    return None


def care_text(level_: Optional[str], language: Optional[str]) -> Optional[str]:
    """The fixed catalog line for a level (None for no level): what to do now, in the user's language."""
    if level_ not in ("urgent", "soon"):
        return None
    raw = (language or "fa").lower()[:2]
    lang = raw if raw in ("fa", "ar", "en") else "fa"
    key = f"journey.care.redflag.msk.{level_}"
    return sedi_copy.t(key, lang) if sedi_copy.has(key) else None
