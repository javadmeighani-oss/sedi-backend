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


class LinkedText(str):
    """A chat reply that also carries cards (R-158 am.2: pictures / videos of the explained move, each shown in its own bubble with a blue link)."""

    links: list = []


def _with_media(db, user_id: int, message: str, reply: str, lang: str):
    try:
        from backend.app.services.i5 import exercise_media as em
        from backend.app.services.i8 import move_library as ml

        links = em.media_links(db, ml.media_targets(db, user_id, message), lang)
        if links:
            out = LinkedText(reply)
            out.links = links
            return out
    except Exception:  # noqa: BLE001 - media is an extra
        pass
    return reply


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
        from backend.app.services.i8 import energy_intake as _ei_weight

        _ei_weight.watch_weight(db, int(user_id), text, lang)  # R-170 am.1: a weight the user mentions inside ANY message is recorded (profile + dated history); silent, fail-open
        from backend.app.services.i8 import move_library as ml

        how_to = ml.handle(db, int(user_id), text, lang)  # R-158: «how do I do a plank / push-up?» - the library answer (steps, mistake, easier version, care for a known sore area)
        if how_to:
            return _with_media(db, int(user_id), text, how_to, lang)
        from backend.app.services.i8 import programme_manage as pmg

        managed = pmg.handle(db, int(user_id), text, lang)  # R-168: delete / rename / pause / restore / change the time or days of an EXISTING programme by chat (before a new interview can hijack the sentence)
        if managed:
            return managed
        from backend.app.services.medication_care import pack_purpose as pk

        pack_reply = pk.handle(db, int(user_id), text, lang)  # R-172 B: the purpose of a medicine-pack photo (take / ill / info) - an open question of the pack or a sentence naming a pack the user showed
        if pack_reply:
            return pack_reply
        from backend.app.services.i8 import womens_care as wc

        womens =wc.handle(db, int(user_id), text, lang)  # R-171 W1: a woman of 40+ asks about menopause / bones / mammography / pap smear / pelvic floor, or names a red-flag sign (before the programme interview, which never owns these words)
        if womens:
            return womens
        from backend.app.services.i8 import pain_log as pl

        pain = pl.handle(db, int(user_id), text, lang)  # R-171 P3a: a pain number 0-10 is recorded + its trend read back (a first complaint stays with the care journey)
        if pain:
            return pain
        from backend.app.services.i8 import programme_interview as pi

        from backend.app.services.i5 import health_research as _hr

        explicit_search = _hr.enabled() and _hr.is_explicit_request(text)  # Codex P2, PR 270: «search for how to do a plank» reaches the research lane, not the name slot
        interview = None if explicit_search else pi.handle(db, int(user_id), text, lang)  # R-149: a programme is built WITH the user, by questions (I6 draft, real reminders, the card on the Lifestyle icon)
        if interview:
            return interview
        from backend.app.services.i8 import programme_chat as pc

        tick_reply = pc.handle(db, int(user_id), text, lang)  # R-162: «I did today's workout / I did not, I was tired / I had my planned lunch» ticks the programme (card, chart, ledger, I7)
        if tick_reply:
            return tick_reply
        ask_reply = pc.ask(db, int(user_id), text, lang)  # R-166: «what is my programme?» is answered from the recorded content (memory is always available)
        if ask_reply:
            return ask_reply
        from backend.app.services.i8 import energy_intake as ei

        from backend.app.services.i8 import food_chat as fc

        food_reply = fc.handle(db, int(user_id), text, lang)  # R-133 P2b: a meal report / «what should I eat?» (real foods from the table)
        if food_reply:
            if _is_report(text):  # Codex P2, PR 251: «I walked for 30 minutes and I had a banana» - the movement is recorded too, one combined answer
                parsed = td.parse_report(text)
                if parsed and parsed.get("minutes"):
                    td.log_activity(db, int(user_id), parsed["activity"], int(parsed["minutes"]), channel="chat")
                    head = sedi_copy.t("today.chat.logged", lang, activity=bm.name("activity", parsed["activity"], lang), minutes=int(parsed["minutes"]))
                    return head + chr(10) * 2 + food_reply
            return food_reply
        energy_reply = ei.handle(db, int(user_id), text, lang)  # R-133: the calorie question / the answers to Sedi's questions (understood in the chat)
        if energy_reply:
            return energy_reply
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
        if _ASK_TODAY.search(text) and not _REMINDER.search(text) and not pi._TELL_ME.search(pi.fold(text)):  # D-731: «what should I tell you?» is not the target question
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
