"""R-172 B1: the PURPOSE of a medicine-pack photo (Javad, phone test of a GELOPAIN 400 blister).

A pack has no prescription, so nothing tells Sedi whether the user is ill. After the card (package A) the user answers «why did you send this pack?» - by one of
the quick answers or in his own words - and Sedi ACTS by the answer, in the chat, with the memory and the notifications joined:
  * ``take``  - «I take it»: ONE cluster question (why + which hours), then the REAL reminder through the one medication owner (``user_medication_service``),
                the ``medication_care`` companionship commitment (I10) and a line in I6 ``medical.medicine_use``; the name is known, so «which pill?» is never asked;
  * ``sick``  - «I am ill and want to take it»: ONE question (which sign, since when), plain care suggestions beside the medicine (fluids, rest, warmth ...),
                ONE tracked follow-up about 12 hours later (I10 journey chain) and, when the user then says he is not better, one direct offer of a general
                practitioner (the R-033 yes-routing understands it); a real emergency sign is left to the safety layer first;
  * ``info`` / pharmacy / similar medicines / harms / how to use - left to the normal conversation for now (package B2 adds the researched answers; this
                module only recognises the user's words), never a dose or a diagnosis here;
  * ``other`` - the pack is for another person: nothing is planned for the user.
Deterministic, no model call, fail-open (any error = ``None`` and the normal chat continues), consent-gated I6, copy catalog only."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am

logger = logging.getLogger(__name__)

SHOWN_DOMAIN, SHOWN_KEY = "medical", "medicines_shown"
USE_DOMAIN, USE_KEY = "medical", "medicine_use"
DRAFT_DOMAIN, DRAFT_KEY = "preferences", "medicine_draft"
IDLE = timedelta(hours=24)  # an open question
STATUS_WINDOW = timedelta(hours=48)  # after the 12 h follow-up: the user's «how are you» answer is read within two days
FOLLOWUP_HOURS = 12
MAX_USE_LINES = 12
MAX_REASON = 120

_f = am._f


def _rx(*parts: str) -> re.Pattern:
    return re.compile(_f("|".join(parts)), re.I)


def _digits(n: int, lang: str) -> str:
    """R-064 / DEBT-PT6-7: a number put into a catalog sentence is written in the digits of the language (۱۲ / ١٢ / 12)."""
    table = {"fa": "۰۱۲۳۴۵۶۷۸۹", "ar": "٠١٢٣٤٥٦٧٨٩"}.get(lang)
    return str(n).translate(str.maketrans("0123456789", table)) if table else str(n)


# ---- the user's words (folded: ي->ی, ك->ک, ة->ه, أ/إ/آ->ا, digits -> latin) ------------------------------------------------------------------------------
_SENT = _rx(r"(?:عکس|تصویر) بسته.{0,60}(?:فرستادم|فرستاده ام)", r"i sent you the pack", r"ارسلت لک صوره علبه")
_SICK = _rx(r"مریض", r"بیمار(?!ستان)", r"سرما ?خورد", r"حالم (?:بد|خوب نیست)", r"تب (?:دارم|کرده)", r"\bsick\b", r"\bill\b", r"unwell", r"i (?:have|caught) (?:a )?(?:cold|flu|fever)", r"مرضت", r"مریضه", r"تعبان", r"عندی (?:حمی|زکام)")
_TAKE = _rx(r"مصرف(?: ?ش)? (?:می ?کنم|کنم)", r"می ?خورمش", r"می ?خورم", r"بخورم", r"مصرفش", r"want to (?:take|use)", r"برنامه و یادآور", r"یادآور.{0,20}بساز", r"\bi take\b", r"i am taking", r"i'm taking", r"taking it", r"استعمل", r"اتناول")
_INFO = _rx(r"اطلاعات", r"بدانم", r"بدونم", r"چیست", r"چی هست", r"برای چیه", r"معرفی", r"\binformation\b", r"what is", r"tell me about", r"معلومات", r"ما هو")
_PHARMACY = _rx(r"داروخانه", r"pharmacy", r"صیدلیه", r"کجا.{0,15}بخرم", r"where.{0,20}buy")
_SIMILAR = _rx(r"مشابه", r"جایگزین", r"similar", r"alternative", r"بدیل", r"مماثل")
_ASK_MORE = _rx(r"مضرات", r"عوارض", r"نحوه مصرف", r"چطور (?:باید )?مصرف", r"چگونه مصرف", r"side effects?", r"how (?:do i|to) take", r"اضرار", r"کیف (?:اتناول|استعمل)")
_NOT_BETTER = _rx(r"بهتر نشد", r"بهتر نیست", r"بهتر نمی ?شو", r"خوب نیستم", r"خوب نشد", r"not (?:getting |feeling )?(?:any )?better", r"(?:don'?t|do not|doesn'?t|isn'?t|am not|aren'?t) (?:feel |getting )?(?:any )?better", r"لم (?:أتحسن|اتحسن|يتحسن)", r"ما تحسنت", r"لست (?:أفضل|افضل)")
_BETTER = _rx(r"بهترم", r"بهتر شدم", r"خوب شدم", r"خوبم", r"\bbetter\b", r"improved", r"recovered", r"احسن", r"تحسنت")
_WORSE = _rx(r"بدترم", r"بدتر", r"همان طور", r"همان ?جور", r"تغییری نکرد", r"هنوز", r"\bworse\b", r"same", r"no change", r"not better", r"still", r"اسوا", r"لم یتحسن", r"ما تحسنت")
# DEBT-R172-5: «only Mondays / only once / only today» is NOT a daily medicine - the daily-pill owner must not make one
_LIMITED = _rx(r"فقط (?:روزهای |روز )?(?:شنبه|یکشنبه|یک ?شنبه|دوشنبه|دو ?شنبه|سه ?شنبه|چهارشنبه|چهار ?شنبه|پنجشنبه|پنج ?شنبه|جمعه)", r"(?:شنبه|یکشنبه|دوشنبه|سه ?شنبه|چهارشنبه|پنجشنبه|جمعه)(?: ?ها)? فقط", r"فقط (?:یک ?بار|یکبار|امروز|فردا|همین ?یک)", r"\bonly (?:on )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b", r"\b(?:just|only) (?:once|today|tomorrow|one time)\b", r"\bonce only\b", r"\bone[- ]?time\b", r"فقط (?:يوم )?(?:السبت|الأحد|الاثنين|الإثنين|الثلاثاء|الأربعاء|الخميس|الجمعة)", r"مرة واحدة فقط|فقط مرة واحدة|اليوم فقط")
# Codex P2, PR 301: «only once A DAY» / «once daily» is the ordinary daily schedule, not a one-off
_DAILY = _rx(r"(?:هر ?روز|روزی|در روز|هرروز|روزانه)", r"\b(?:a|per|each|every) day\b", r"\bdaily\b", r"\bevery (?:morning|evening|night)\b", r"يوميا|كل يوم|في اليوم|مرة في اليوم")
_WITHDRAW = _rx(r"نساز", r"نسازی", r"بدون یادآور")  # imperative forms the reminder owner's withdrawal pattern does not list


def purpose_of(text: str) -> Optional[str]:
    """sent | sick | take | info | pharmacy | similar | ask_more | other | None - by the words, in the order of what matters most."""
    t = am.norm(text)
    if not t:
        return None
    if _SENT.search(t):
        return "sent"
    if am.mentions_other_person(text):
        return "other"
    if _PHARMACY.search(t):
        return "pharmacy"
    if _SICK.search(t):
        return "sick"
    if _ASK_MORE.search(t):
        return "ask_more"  # «how do I take it?» asks the usage; it is not «I take it»
    if _TAKE.search(t):
        return "take"
    if _SIMILAR.search(t):
        return "similar"
    if _INFO.search(t):
        return "info"
    return None


# ---- the user's packs (I6 medical.medicines_shown: «NAME (generic), strength form [date]; ...») ---------------------------------------------------------------
def _raw(db: Any, user_id: int, domain: str, key: str) -> str:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=domain):
            if row.key == key:
                raw = row.value_json
                val = json.loads(raw) if isinstance(raw, str) else raw
                return val if isinstance(val, str) else ""
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_read_failed")
    return ""


def packs(db: Any, user_id: int) -> list[dict[str, str]]:
    out = []
    for item in _raw(db, user_id, SHOWN_DOMAIN, SHOWN_KEY).split("؛ "):
        item = item.strip()
        if not item:
            continue
        head = re.split(r"\s*\[|,\s", item, maxsplit=1)[0].strip()
        m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", head)
        name, generic = (m.group(1).strip(), m.group(2).strip()) if m else (head, "")
        tail = re.split(r"\s*\[", item.split(", ", 1)[1], maxsplit=1)[0].strip() if ", " in item else ""  # «strength form» printed on the pack
        stamp = re.search(r"\[(\d{4}-\d{2}-\d{2})\]", item)  # DEBT-R172-6: when the pack was shown (to tell «the pack we just talked about»)
        if name:
            out.append({"name": name, "generic": generic, "form": tail, "date": stamp.group(1) if stamp else ""})
    return out


def find_pack(text: str, known: list[dict[str, str]]) -> Optional[dict[str, str]]:
    t = am.norm(text)
    best: Optional[dict[str, str]] = None
    for p in known:  # the longest name found wins (the newest pack comes first in the list)
        for cand in (p["name"], p["generic"]):
            c = am.norm(cand)
            if c and c in t and (best is None or len(c) > len(am.norm(best["name"]))):
                best = p
    return best


# ---- the open question (I6 draft) -----------------------------------------------------------------------------------------------------------------------
def _read_draft(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("step") and data.get("at"):
                    ttl = STATUS_WINDOW if data["step"] in ("status", "detail") else IDLE
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= ttl:
                        return data
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_draft_read_failed")
    return {}


def _write_draft(db: Any, user_id: int, draft: dict) -> None:
    from backend.app.services.i6.memory_writes import write_fact

    draft = dict(draft)
    draft["at"] = datetime.utcnow().replace(microsecond=0).isoformat()
    write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, draft, commit=True)


def _clear_draft(db: Any, user_id: int) -> None:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, {}, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_draft_clear_failed")


def _record_use(db: Any, user_id: int, line: str) -> bool:
    """One readable line per decision / outcome in I6 ``medical.medicine_use`` (newest 12): what the user said he does with the medicine, and how it went."""
    try:
        from backend.app.services.i6.memory_writes import write_fact

        old = [x for x in _raw(db, user_id, USE_DOMAIN, USE_KEY).split("؛ ") if x.strip()]
        rows = (old + [line])[-MAX_USE_LINES:]
        write_fact(db, int(user_id), USE_DOMAIN, USE_KEY, "؛ ".join(rows), source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_use_write_failed")
        return False


# ---- the flows ---------------------------------------------------------------------------------------------------------------------------------------
def _today(db: Any, user_id: int) -> date:
    from backend.app.services.i8 import today as td

    return td._local_today(db, int(user_id), None)


def _join(items: list[str], lang: str) -> str:
    return ("، " if lang in ("fa", "ar") else ", ").join(items)


def _ask_purpose(db: Any, uid: int, pack: dict, lang: str) -> str:
    _write_draft(db, uid, {"step": "purpose", "name": pack["name"], "generic": pack.get("generic", ""), "form": pack.get("form", "")})
    return sedi_copy.t("medpack.ask.purpose", lang, name=pack["name"])


def open_purpose(db: Any, user_id: Optional[int], name: str, generic: str = "", form: str = "") -> None:
    """The pack card was just shown: its question is now open (I6 draft, 24 h), so the user's next sentence is read as the answer."""
    if db is not None and user_id and (name or "").strip():
        running = _read_draft(db, int(user_id))
        if (running and running.get("step") in ("purpose", "take", "sick", "sick_q")
                and am.norm(str(running.get("name") or "")) == am.norm(name)):  # Codex P2, PR 290: re-reading the SAME pack never overwrites a RUNNING question;
            return  # a NEW pack (another name) replaces the old draft, so «I take it» can never start the previous medicine
        # phone test 2026-12-10: a finished answer (status / detail, kept 48 h for the outcome) must NOT swallow the new photo - the card asks its purpose again
        draft = {"step": "purpose", "name": " ".join(name.split()), "generic": " ".join((generic or "").split())}
        if (form or "").strip():
            draft["form"] = " ".join(form.split())  # the printed «strength form» decides whether the with-food guidance may be said (Codex P2, PR 293)
        _write_draft(db, int(user_id), draft)


def _start_take(db: Any, uid: int, pack: dict, lang: str) -> str:
    _write_draft(db, uid, {"step": "take", "name": pack["name"], "generic": pack.get("generic", ""), "form": pack.get("form", "")})
    return sedi_copy.t("medpack.take.ask", lang, name=pack["name"])


def _start_sick(db: Any, uid: int, pack: dict, lang: str, said: str = "") -> Optional[str]:
    draft = {"step": "sick", "name": pack["name"], "generic": pack.get("generic", ""), "form": pack.get("form", "")}
    from backend.app.services.medication_care import medicine_answer as ma

    if said and ma.category_of(said) != "general":  # R-066 / R-174: the symptom is already in the sentence («my head hurts and I want to take this») - no second question
        return _sick_answer(db, uid, draft, said, lang, direct=True)
    _write_draft(db, uid, draft)
    return sedi_copy.t("medpack.sick.ask", lang, name=pack["name"])


def _reason_of(text: str) -> str:
    t = re.sub(r"\d{1,2}(?::\d{2})?", " ", am.norm(text))
    t = re.sub(r"\b(?:ساعت|صبح|ظهر|عصر|شب|هر روز|روزی|بار|at|am|pm|every day|daily|morning|evening|night)\b", " ", t)
    return " ".join(t.split())[:MAX_REASON].strip(" ,.;،")


def _take_answer(db: Any, uid: int, draft: dict, text: str, lang: str) -> Optional[str]:
    from backend.app.services.medication_care import chat_reminder as cr

    name = str(draft["name"])
    if cr._CANCEL.search(cr._fold(text)) or _WITHDRAW.search(am.norm(text)):  # Codex P2, PR 290: a withdrawal ends the flow before any schedule is read
        _clear_draft(db, uid)
        return sedi_copy.t("medpack.take.no_reminder", lang, name=name)
    if _LIMITED.search(am.norm(text)) and not _DAILY.search(am.norm(text)):  # DEBT-R172-5: a limited schedule is the reminder owner's (day / one-off), never a daily medicine here
        _clear_draft(db, uid)
        _record_use(db, uid, f"{name}: take, limited schedule [{_today(db, uid).isoformat()}]")
        return None
    pending = str(draft.get("pending") or "")
    if pending:  # the answer to «morning or evening?» completes the hour said before
        text = f"{pending} {text}"
    times, explicit = cr._request_times_info(text)
    reason = _reason_of(text)
    if times and not explicit and not pending:  # Codex P2, PR 290: «ساعت ۹» alone is ambiguous - ask once, never guess a 12 h shift
        _write_draft(db, uid, {**draft, "step": "take", "pending": text, "reason": reason or draft.get("reason", "")})
        return sedi_copy.t("medpack.take.ask_period", lang, name=name)
    if not times:
        if not draft.get("asked_times"):
            _write_draft(db, uid, {**draft, "step": "take", "asked_times": True, "pending": "", "reason": reason or draft.get("reason", "")})
            return sedi_copy.t("medpack.take.ask_times", lang, name=name)
        _clear_draft(db, uid)
        _record_use(db, uid, f"{name}: take ({reason or draft.get('reason', '') or '-'}), no reminder [{_today(db, uid).isoformat()}]")
        return sedi_copy.t("medpack.take.no_reminder", lang, name=name)
    reason = reason or str(draft.get("reason") or "")
    _clear_draft(db, uid)
    from backend.app.schemas.medical import UserMedicationCreateIn
    from backend.app.services import user_medication_service as svc
    from backend.app.services.gate4.policy_prefs_bridge import resolve_validated_user_timezone

    try:
        tz = resolve_validated_user_timezone(db, uid)
    except Exception:  # noqa: BLE001
        tz = None
    clock = _join(times, lang)
    try:
        svc.create_user_medication(db, uid, UserMedicationCreateIn(name=name, reminder_times=times, timezone=tz or None))
    except svc.DuplicateUserMedicationError:
        _record_use(db, uid, f"{name}: take ({reason or '-'}), already tracked [{_today(db, uid).isoformat()}]")
        return sedi_copy.t("medpack.take.exists", lang, name=name)
    _record_use(db, uid, f"{name}: take ({reason or '-'}), {', '.join(times)} [{_today(db, uid).isoformat()}]")
    followed = bool(reason) and cr._accompany(db, uid, lang, name, f"{name} {reason}")
    parts = [sedi_copy.t("medpack.take.done", lang, name=name, times=clock)]
    if followed:
        parts.append(sedi_copy.t("medpack.take.followup", lang))
    return "\n\n".join(parts)


def _finish_sick(db: Any, uid: int, name: str, body: str, lang: str, urls: tuple = (), *, asks_question: bool = False) -> str:
    """The answer is complete: keep its sources, create the ~12 h follow-up task and open the outcome window (R-068 / R-103)."""
    from backend.app.services.medication_care import medicine_answer as ma

    if urls:
        ma.remember_sources(db, uid, name, urls)
    parts = [body]
    task = None
    try:
        from backend.app.services.i10 import commitment_followup as cf

        task = cf.create_journey_followup(db, uid, sedi_copy.t("medpack.sick.step", lang, name=name), "soon", first_hours=FOLLOWUP_HOURS)
        if task is not None:
            db.commit()
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_followup_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    if task is not None:
        # Codex P2 round 3, PR 291: an answer that ends with a clinical question has its reply read as a DETAIL, never an outcome report; the R-178 interview
        # answer ends without a question, so the next message may already report the outcome
        _write_draft(db, uid, {"step": "detail" if asks_question else "status", "name": name})
        parts.append(sedi_copy.t("medpack.sick.followup", lang, hours=_digits(FOLLOWUP_HOURS, lang)))
    return "\n\n".join(parts)


def _after_turn(db: Any, uid: int, draft: dict, turn: Any, lang: str) -> str:
    """R-178: an interview turn either keeps the interview open (the state lives in the pack draft) or is the finished answer."""
    name = str(draft["name"])
    if turn.state is not None:
        _write_draft(db, uid, {"step": "sick_q", "name": name, "generic": str(draft.get("generic") or ""), "form": str(draft.get("form") or ""), "dlg": turn.state})
        return turn.text
    return _finish_sick(db, uid, name, turn.text, lang)


def _interview_on() -> bool:
    from backend.app.services.interview import symptom_interview as si

    return si.enabled()


def _sick_answer(db: Any, uid: int, draft: dict, text: str, lang: str, *, direct: bool = False) -> Optional[str]:
    from backend.app.services.care_navigation.symptom_triage import triage

    if triage(text, lang).red_flag:
        _clear_draft(db, uid)
        return None  # a real emergency sign is the safety layer's turn
    name = str(draft["name"])
    from backend.app.services.medication_care import medicine_answer as ma

    _clear_draft(db, uid)
    _record_use(db, uid, f"{name}: sick, wants to take it ({_reason_of(text) or '-'}) [{_today(db, uid).isoformat()}]")
    if _interview_on():  # R-178: a specialist interview on the shared engine (kill switch SEDI_SYMPTOM_INTERVIEW_DISABLED = the old one-shot answer below)
        try:
            from backend.app.services.medication_care import symptom_dialogue as sd

            return _after_turn(db, uid, draft, sd.begin(db, uid, draft, text, lang, direct=direct), lang)
        except Exception:  # noqa: BLE001 - fail-open: the old answer is still a good answer
            logger.info("pack_purpose_dialogue_failed")
    answer = ma.compose_sick(db, uid, name, str(draft.get("generic") or ""), text, lang, form=str(draft.get("form") or ""))  # R-174: the symptom understood in relation to THIS medicine
    return _finish_sick(db, uid, name, answer.text, lang, tuple(answer.urls), asks_question=True)


def _sick_turn(db: Any, uid: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """R-178: the user's reply to an interview question (the open state is ``draft['dlg']``)."""
    from backend.app.services.care_navigation.symptom_triage import triage
    from backend.app.services.interview import symptom_interview as si

    if si.asks_new_topic(text):
        _clear_draft(db, uid)
        return None
    if triage(text, lang).red_flag:
        _clear_draft(db, uid)
        return None
    try:
        from backend.app.services.medication_care import symptom_dialogue as sd

        turn = sd.step(db, uid, dict(draft.get("dlg") or {}), text, lang)
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_dialogue_step_failed")
        _clear_draft(db, uid)
        return None
    if turn is None:
        return None  # not an answer: the normal chat replies, the interview stays open (24 h)
    return _after_turn(db, uid, draft, turn, lang)


def _status_answer(db: Any, uid: int, draft: dict, text: str, lang: str) -> Optional[str]:
    t = am.norm(text)
    name = str(draft["name"])
    worse = bool(_WORSE.search(t)) or bool(_NOT_BETTER.search(t))  # Codex P2, PR 290: «not better» is a negative answer, never recovery
    better = bool(_BETTER.search(t)) and not worse
    if not (worse or better):
        return None  # not a status answer: the draft stays for the real answer, the chat goes on
    _clear_draft(db, uid)
    _record_use(db, uid, f"{name}: outcome {'better' if better else 'not better'} [{_today(db, uid).isoformat()}]")
    try:
        from backend.app.services.i7 import health_episodes as _he

        _he.set_outcome(db, uid, name, "better" if better else "not_better")  # R-178: the episode learns how it ended (the «prolonged» signal reads it)
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_episode_outcome_failed")
    if better:
        try:
            from backend.app.services.i10 import commitment_followup as cf

            cf.resolve_journey(db, uid)
            db.commit()
        except Exception:  # noqa: BLE001
            logger.info("pack_purpose_resolve_failed")
        return sedi_copy.t("medpack.status.better", lang)
    return sedi_copy.t("medpack.status.worse", lang)


def _names_other_medicine(text: str, pack: dict) -> bool:
    """The sentence names a registry medicine that is not the open pack's own (so the open pack must not answer it)."""
    from backend.app.services.medication_care import otc_knowledge

    own = otc_knowledge.find(pack.get("generic"), pack.get("name"))
    hits = otc_knowledge._entries_in(am.norm(text))
    return bool(hits) and (own is None or any(h.key != own.key for h in hits))


RECENT_DAYS = 2
RECENT_MAX_WORDS = 8


# «it / its / this» in the three languages: only a question that REFERS to the pack (instead of naming something) is about the pack just shown.
_ANAPHORA = _rx(r"(?:مصرف|مضرات|عوارض|عارضه|دوز|مشابه|اثر|اثرات|فایده|خواص|ساعت|زمان|قیمت|نحوه|طریقه)ش(?!\w)", r"(?:^|\s)(?:این|آن|اون|همین)(?:\s|$)", r"\b(?:it|its|this|that|them|these)\b", r"\w+ها(?!\w)", r"هذا|هذه|هذي")


def _recent_pack(db: Any, uid: int, text: str, known: list) -> Optional[dict]:
    """A SHORT question that names no medicine, asked within two days of the newest pack being shown, is about that pack. Anything that names another
    registry medicine, is long (a different subject), or follows an old pack is left to the normal conversation."""
    try:
        if not known or len(text.split()) > RECENT_MAX_WORDS or not _ANAPHORA.search(text):
            return None
        newest = known[0]
        shown = date.fromisoformat(str(newest.get("date") or ""))
        if not 0 <= (_today(db, uid) - shown).days <= RECENT_DAYS or _names_other_medicine(text, newest):
            return None
        return newest
    except Exception:  # noqa: BLE001 - no date / bad date / any problem: not recent
        return None


def _question(db: Any, uid: int, pack: dict, text: str, purpose: str, lang: str) -> Optional[str]:
    from backend.app.services.medication_care import medicine_question as mq

    return mq.answer(db, uid, pack, text, purpose, lang)


def handle(db: Any, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    """The pack-purpose answer, or None (not this subject / not a pack user / an emergency / any error)."""
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        uid = int(user_id)
        msg = " ".join(text.split())
        from backend.app.services.medication_care import medicine_answer as _ma

        source = _ma.source_reply(db, uid, msg, lang)  # R-174: «how do you know?» -> the kept pages as independent openable bubbles
        if source is not None:
            return source
        draft = _read_draft(db, uid)
        shown: Optional[dict] = None
        if draft and draft.get("step") in ("status", "detail"):
            # phone test 2026-12-10: a sentence that names the medicine and says WHY the user takes it is a new purpose answer, not a report on the old treatment
            named = {"name": str(draft.get("name") or ""), "generic": str(draft.get("generic") or "")}
            tn = am.norm(msg)
            reports_outcome = bool(_WORSE.search(tn) or _NOT_BETTER.search(tn) or _BETTER.search(tn))  # Codex P2, PR 292: «I take it but I am not better» is an OUTCOME
            if not reports_outcome and find_pack(msg, [named]) is not None and purpose_of(msg) in ("take", "sick", "other", "sent"):
                _clear_draft(db, uid)
                draft, shown = {}, named
        if draft:
            step = draft.get("step")
            if step == "lab_why":
                from backend.app.services.i7 import lab_why  # R-178 am.1: the reply to the question under a lab card (what changed before the test / was it out of range before)

                return lab_why.answer(db, uid, draft, msg, lang)
            if step == "detail":
                _write_draft(db, uid, {"step": "status", "name": str(draft["name"])})  # the next messages may report the outcome
                return None  # the detail goes to the normal chat (it is the user's answer to Sedi's question)
            if step == "status":
                return _status_answer(db, uid, draft, msg, lang)
            if step == "purpose":
                purpose = purpose_of(msg)
                _clear_draft(db, uid)
                pack = {"name": str(draft["name"]), "generic": str(draft.get("generic") or ""), "form": str(draft.get("form") or "")}
                if purpose == "take":
                    return _start_take(db, uid, pack, lang)
                if purpose == "sick":
                    return _start_sick(db, uid, pack, lang, msg)
                if purpose == "other":
                    return sedi_copy.t("medpack.other", lang, name=pack["name"])
                if purpose in ("ask_more", "similar"):
                    # B2: usage / harms / similar, on the user's own question. Codex P1, PR 301: a question that NAMES another medicine is not about the open pack
                    named = find_pack(msg, packs(db, uid) + [pack])
                    if named is not None and named is not pack:
                        return _question(db, uid, named, msg, purpose, lang)
                    if named is None and _names_other_medicine(msg, pack):
                        return None
                    return _question(db, uid, pack, msg, purpose, lang)
                return None  # info / pharmacy / anything else: the normal conversation answers it
            if step == "take":
                return _take_answer(db, uid, draft, msg, lang)
            if step == "sick":
                return _sick_answer(db, uid, draft, msg, lang)
            if step == "sick_q":
                return _sick_turn(db, uid, draft, msg, lang)
        known = [shown] if shown else packs(db, uid)
        if not known:
            return None
        pack = find_pack(msg, known)
        purpose = purpose_of(msg)
        if pack is None and purpose in ("ask_more", "similar"):
            pack = _recent_pack(db, uid, msg, known)  # DEBT-R172-6: «how do I take it?» / «its side effects?» right after a pack is about THAT pack
        if pack is None:
            return None
        if purpose == "sent":
            return _ask_purpose(db, uid, pack, lang)
        if purpose == "take":
            return _start_take(db, uid, pack, lang)
        if purpose == "sick":
            return _start_sick(db, uid, pack, lang, msg)
        if purpose == "other":
            return sedi_copy.t("medpack.other", lang, name=pack["name"])
        if purpose in ("ask_more", "similar"):
            return _question(db, uid, pack, msg, purpose, lang)
        return None
    except Exception:  # noqa: BLE001
        logger.info("pack_purpose_failed")
        return None
