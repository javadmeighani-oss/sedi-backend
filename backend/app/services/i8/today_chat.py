"""R-126 P3a (Javad 2026-12-04, «به ترتیب اجرا کن»): the «امروز» model reaches the CHAT - report-first and «what is my target today?».

Deterministic (no model), before the orchestrator, fail-open (anything unclear = None, the normal answer runs):
  * REPORT  - «امروز یک ساعت فوتبال بازی کردم» / "I played football for an hour" / «لعبت كرة القدم ساعة»: a first-person, PAST, TODAY report that names an
    activity AND a duration is recorded ONCE in the ledger (``i8.today.log_activity``, channel ``chat``) and Sedi answers with what she recorded + the
    updated coach line (what is still due today). A wish, a plan, a question, a negation, another day, «watched», a reminder request are never reports.
  * ASK     - «امروز چقدر باید ورزش کنم؟» / "what is my target today?" / «ما هدف اليوم؟»: the coach line of the same read model the Lifestyle page shows.
No parallel logic: the engine is ``i8/today.py``; the texts are the catalog (``today.chat.*``, ``today.coach.*``)."""
from __future__ import annotations

import logging
import re
from typing import Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

# SELF-reported PAST participation (Codex P2, PR 246): «بازی کردم / رفتم / دویدم / زدم / داشتم / انجام دادم», "I played / we went ...", an elliptical "did yoga
# for half an hour" (the verb OPENS the message), «لعبت / مشيت / ركضت / ذهبت». A bare "played" inside a sentence about someone else is NOT enough.
_VERBS_EN = r"(?:played|walked|ran|swam|did|went|cycled|rode|jogged|trained|worked\s+out|hiked|practi[cs]ed|had|completed|finished|danced|stretched)"
_PAST = re.compile(
    r"(?:کردم|کردیم|رفتم|رفتیم|دویدم|زدم|زدیم|پیمودم|داشتم|انجام\s*دادم|"
    r"\b(?:i|we)(?:'ve|\s+have|\s+just)?\s+(?:just\s+)?" + _VERBS_EN + r"\b|"
    r"^\s*(?:today\s+|just\s+)?" + _VERBS_EN + r"\b|"
    r"لعبت|لعبنا|مشيت|مشينا|ركضت|سبحت|مارست|تمرنت|ذهبت|قمت\s+ب)",
    re.I,
)
# somebody else did it («my son played ...», «پسرم ...», «ابني ...»)
_OTHER = re.compile(
    r"(?:\b(?:he|she|they|his|her|their)\b|\bmy\s+(?:son|daughter|wife|husband|friend|friends|kid|kids|brother|sister|dad|mom|father|mother|child|team|colleague)\b|"
    r"پسرم|دخترم|همسرم|بچه\s*[‌ ]?ها|بچه|دوستم|دوستان|برادرم|خواهرم|پدرم|مادرم|همکارم|"
    r"ابني|ابنتي|زوجي|زوجتي|صديقي|أخي|أختي|أبي|أمي)",
    re.I,
)
# never a report: wish / plan / question / negation (any form) / another day or a longer period / watching / a reminder request
_NOT_REPORT = re.compile(
    r"(?:می\s*[‌ ]?خوا(?:ه|ا)م|میخوام|قراره|فردا|دیروز|پریروز|هفته|ماه|سال|پیش|قبل|گذشته|پارسال|"
    r"شنبه|یکشنبه|دوشنبه|سه\s*شنبه|چهارشنبه|پنجشنبه|جمعه|نکردم|نرفتم|نتونستم|نتوانستم|"
    r"نمی\s*[‌ ]?(?:تونم|توانم)|یادم|یادآور|دیدم|تماشا|ببینم|کنم\b|بروم\b|"
    r"\bwant\s+to\b|\bgoing\s+to\b|\bwill\b|\bgonna\b|\btomorrow\b|\byesterday\b|\bago\b|\bearlier\b|\bthe\s+other\s+day\b|"
    r"\blast\b|\bweek\b|\bmonth\b|\byear\b|\bon\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|"
    r"n['’]t\b|\bnot\b|\bnever\b|\bno\b|\bwatched\b|\bremind\b|\bshould\s+i\b|\bcan\s+i\b|\bplanning\b|"
    r"أريد|اريد|سأ|سوف|غدا|غداً|أمس|امس|منذ|قبل|الماضي|الأسبوع|الشهر|السنة|\bلم\b|\bلا\b|\bما\b|شاهدت|تذكير|ذكرني)",
    re.I,
)
_REMINDER = re.compile(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", re.I)
# «what is my movement target / plan today?» (a question about TODAY's movement, never a report)
_NOUN_EN = r"(?:exercise|workout|move|movement|activity|target|goal|plan)"
_ASK_TODAY = re.compile(
    r"(?:امروز.{0,30}(?:ورزش|تمرین|حرکت|فعالیت|پیاده).{0,30}(?:چی|چه|چقدر|چند|برنامه|هدف|باید)|"
    r"امروز.{0,20}(?:چی|چه|چقدر|چند|باید).{0,30}(?:ورزش|تمرین|حرکت|فعالیت)|"
    r"(?:چی|چه|چقدر|چند|برنامه|هدف).{0,30}(?:ورزش|تمرین|حرکت|فعالیت).{0,20}امروز|هدف\s*امروز|"
    r"\btoday(?:'s|s)?\b.{0,30}" + _NOUN_EN + r"|"
    r"(?:what|how\s+much|how\s+many|which).{0,40}" + _NOUN_EN + r".{0,30}\btoday\b|"
    r"اليوم.{0,30}(?:تمرين|رياضة|حركة|نشاط|هدف)|(?:ماذا|كم|ما\s+هو).{0,30}(?:تمرين|رياضة|حركة|هدف).{0,20}اليوم)",
    re.I,
)


# «how many calories should I eat today?» (R-133): a question about the daily energy, answered by the budget with its safety guard
_ASK_CAL = re.compile(
    r"(?:کالری|کیلوکالری|انرژی\s*غذا|\bcalories?\b|\bkcal\b|\bcaloric\b|سعرات|سعرة)",
    re.I,
)
# a question about ONE FOOD's energy («این غذا چند کالری دارد؟», "how many calories does an apple have") is not the user's own budget
_FOOD_CAL = re.compile(r"(?:دارد|داره|دارن|دارند|\bhas\b|\bhave\b|\bdoes\b|\bin\s+(?:a|an|the|this|one)\b|یحتوي|تحتوي)", re.I)
# the user's OWN need: «باید / لازم / نیاز / روزانه / امروز / هدف / من», "should / need / daily / target / my", «يجب / أحتاج / اليومي / هدف / لي»
_ASK_CAL_QUESTION = re.compile(
    r"(?:باید|لازم|نیاز|روزانه|امروز|هدف|\bمن\b|\bshould\b|\bneed\b|\bdaily\b|\btarget\b|\bmy\b|يجب|ينبغي|أحتاج|احتاج|اليومي|اليوم|هدف|لي\b)",
    re.I,
)


def _is_report(text: str) -> bool:
    return (bool(_PAST.search(text)) and not _OTHER.search(text) and not _NOT_REPORT.search(text)
            and "?" not in text and "؟" not in text)


def handle(db, user_id: Optional[int], message: str, language: Optional[str]) -> Optional[str]:
    """Sedi's deterministic answer, or None (not an «امروز» turn / unclear / error)."""
    try:
        if db is None or not user_id or not message or not message.strip():
            return None
        from backend.app.services.i8 import body_model as bm
        from backend.app.services.i8 import today as td

        lang = td._lang(language)
        text = " ".join(message.split())
        from backend.app.services.i8 import energy_budget as eb

        eb.note_eating_disorder_signal(db, int(user_id), text)  # R-133: signs seen in the user's own words stop every calorie number (cheap regex first)
        if (_ASK_CAL.search(text) and _ASK_CAL_QUESTION.search(text) and not _FOOD_CAL.search(text) and not _REMINDER.search(text)
                and not _is_report(text)):
            if bm.eating_disorder_signs(text):  # Codex P1 (PR 249): the current message's own signal withholds the number even if it cannot be stored
                return sedi_copy.t("today.energy.withheld.ed", lang)
            state = td.today_state(db, int(user_id), lang)
            return state.get("energy_line") or None
        if _is_report(text):
            parsed = td.parse_report(text)
            if not parsed or not parsed.get("minutes"):
                return None  # no activity or no duration: the normal conversation asks / understands
            report = td.log_activity(db, int(user_id), parsed["activity"], int(parsed["minutes"]), channel="chat")
            state = td.today_state(db, int(user_id), lang)
            head = sedi_copy.t("today.chat.logged", lang, activity=bm.name("activity", parsed["activity"], lang), minutes=int(parsed["minutes"]))
            if report.get("energy_kcal"):
                head += " " + sedi_copy.t("today.chat.energy", lang, kcal=int(report["energy_kcal"]))
            coach = state.get("coach") or ""
            return head + (chr(10) * 2 + coach if coach else "")
        if _ASK_TODAY.search(text) and not _REMINDER.search(text):
            state = td.today_state(db, int(user_id), lang)
            return state.get("coach") or None
        return None
    except Exception:  # noqa: BLE001
        logger.info("today_chat_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
