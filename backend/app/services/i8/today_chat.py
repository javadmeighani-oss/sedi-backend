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

# first-person PAST participation: «بازی کردم / رفتم / دویدم / زدم / داشتم / انجام دادم», "played / walked / went / did", «لعبت / مشيت / ركضت / ذهبت»
_PAST = re.compile(
    r"(?:کردم|کردیم|رفتم|رفتیم|دویدم|زدم|زدیم|پیمودم|داشتم|انجام\s*دادم|"
    r"\b(?:i|we)\s+(?:played|walked|ran|swam|did|went|cycled|rode|jogged|trained|worked\s+out|hiked|practi[cs]ed|had|completed|finished|danced|stretched)\b|"
    r"\b(?:played|walked|jogged|swam|cycled|hiked|did|went|ran|rode|trained|practi[cs]ed|completed|finished|danced|stretched)\b|"
    r"لعبت|لعبنا|مشيت|مشينا|ركضت|سبحت|مارست|تمرنت|ذهبت|قمت\s+ب)",
    re.I,
)
# never a report: wish / plan / question / negation / another day / watching / a reminder request
_NOT_REPORT = re.compile(
    r"(?:می\s*[‌ ]?خوا(?:ه|ا)م|میخوام|قراره|فردا|دیروز|پریروز|هفته\s*(?:پیش|گذشته)|ماه\s*پیش|نکردم|نرفتم|نتونستم|نتوانستم|"
    r"نمی\s*[‌ ]?(?:تونم|توانم)|یادم|یادآور|دیدم|تماشا|ببینم|کنم\b|بروم\b|"
    r"\bwant\s+to\b|\bgoing\s+to\b|\bwill\b|\bgonna\b|\btomorrow\b|\byesterday\b|\blast\s+(?:night|week|month)\b|didn'?t|did\s+not|\bnever\b|"
    r"\bwatched\b|\bremind\b|\bshould\s+i\b|\bcan\s+i\b|\bplanning\b|"
    r"أريد|اريد|سأ|سوف|غدا|غداً|أمس|امس|\bلم\b|شاهدت|تذكير|ذكرني)",
    re.I,
)
_REMINDER = re.compile(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", re.I)
# «what is my movement target / plan today?» (a question about TODAY's movement, never a report)
_ASK_TODAY = re.compile(
    r"(?:امروز.{0,30}(?:ورزش|تمرین|حرکت|فعالیت|پیاده).{0,30}(?:چی|چه|چقدر|چند|برنامه|هدف|باید)|"
    r"امروز.{0,20}(?:چی|چه|چقدر|چند|باید).{0,30}(?:ورزش|تمرین|حرکت|فعالیت)|"
    r"(?:چی|چه|چقدر|چند|برنامه|هدف).{0,30}(?:ورزش|تمرین|حرکت|فعالیت).{0,20}امروز|هدف\s*امروز|"
    r"\btoday(?:'s|s)?\b.{0,30}(?:workout|exercise|movement|activity|target|goal)|"
    r"(?:what|how\s+much|how\s+many|which).{0,40}(?:exercise|workout|move|movement|activity).{0,30}\btoday\b|"
    r"اليوم.{0,30}(?:تمرين|رياضة|حركة|نشاط|هدف)|(?:ماذا|كم|ما\s+هو).{0,30}(?:تمرين|رياضة|حركة|هدف).{0,20}اليوم)",
    re.I,
)


def _is_report(text: str) -> bool:
    return bool(_PAST.search(text)) and not _NOT_REPORT.search(text) and "?" not in text and "؟" not in text


def handle(db, user_id: Optional[int], message: str, language: Optional[str]) -> Optional[str]:
    """Sedi's deterministic answer, or None (not an «امروز» turn / unclear / error)."""
    try:
        if db is None or not user_id or not message or not message.strip():
            return None
        from backend.app.services.i8 import body_model as bm
        from backend.app.services.i8 import today as td

        lang = td._lang(language)
        text = " ".join(message.split())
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
