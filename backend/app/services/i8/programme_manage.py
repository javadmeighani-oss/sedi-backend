"""R-168 (Javad 2026-12-09): the chat MANAGES the user's programmes. «پاکش کن» / «delete my plan» deletes it (soft: history stays, «bring it back» restores), «اسمش را ... بگذار»
renames it, «ساعتش را ۸ کن» / «فقط شنبه و دوشنبه» changes its time or days, «موقتاً متوقفش کن» / «ادامه بده» pauses / resumes it, and «اصلاحش کنیم» opens an edit conversation.

One owner (R-005): every change goes through ``programmes`` (rename / delete / restore / retime / set_status) - the same door as the programme card's own buttons - so the card, the
reminders, the ledger and the I7 timeline all tell the same story. Detection is deterministic and conservative (a programme word + a management verb, no plain question);
anything else returns None and the normal conversation goes on. A change that really failed says so (never a silent «done»); any other problem = None (fail-open).

The target is found by name, by domain word («برنامهٔ غذایی»), by «همین» (the most recently touched) or - when several remain - Sedi asks ONCE which one (small I6 pending
state, 30 minutes) and understands a number or a name as the answer."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

PENDING_DOMAIN, PENDING_KEY = "preferences", "programme_manage_pending"
PENDING_TTL = timedelta(minutes=30)

_PROGRAMME = re.compile(r"(?:برنامه|پلن|رژیم|تمرین|تمرینات|تمرینا|ورزش|\bplan\b|\bprogramme?\b|\bworkouts?\b|\broutine\b|\bdiet\b|\bregimen\b|برنامج|خطة|نظام|تمارين|تمرين)", re.I)
_DELETE = re.compile(
    r"(?:پاک|حذف|دور\s*بریز|دور\s*بنداز|دورش\s*بریز|لغو|کنسل|از\s*بین\s*ببر|بی\s*خیالش|"
    r"\b(?:delete|remove|erase|cancel|drop|discard|scrap|trash)\b|get\s+rid\s+of|"
    r"احذف|امسح|الغ|ألغ|الغي|ألغي|تخلص\s+من)", re.I)
_RESTORE = re.compile(
    r"(?:برگردان|برش\s*گردان|بازگردان|بازش\s*گردان|برگرد\b|دوباره\s*فعال|پشیمان\s*شدم|پشیمون\s*شدم|"
    r"\b(?:restore|undelete|undo|reinstate)\b|bring\s+(?:it|that|them|the\s+\w+(?:\s+\w+)?)\s+back|"
    r"استرجع|أعد\b|اعد\b|أعده|اعده|تراجعت)", re.I)
_PAUSE = re.compile(r"(?:متوقف|موقتا|موقتاً|فعلا\s*نمی|فعلاً\s*نمی|معلق|\bpause\b|\bsuspend\b|hold\s+off|أوقف|اوقف|إيقاف|ايقاف|مؤقتا|مؤقتًا)", re.I)
_RESUME = re.compile(r"(?:ادامه\s*بده|ادامه\s*بدیم|دوباره\s*شروع|فعالش\s*کن|فعال\s*کن|\bresume\b|\bcontinue\b|\breactivate\b|\bunpause\b|استأنف|استانف|فعّل|فعل\b)", re.I)
_RENAME = re.compile(r"(?:(?<![\w؀-ۿ])(?:اسم|نام|عنوان)(?:ش|شو|اش|ی)?(?![\w؀-ۿ])|\bname\b|\btitle\b|\brename\b|الاسم)", re.I)
_SET_VERB = re.compile(r"(?:کن\b|بکن|بذار|بزار|بگذار|ببر|\bset\b|\bmake\b|\bmove\b|\bput\b|اجعل|خلي)", re.I)
_DAYS_HINT = re.compile(r"(?:روز|\bdays?\b|فقط|\bonly\b|يوم|أيام|ايام)", re.I)
_HALF = re.compile(r"(\d{1,2})\s*(?:و\s*نیم|و\s*نصف)")
_QUARTER = re.compile(r"(\d{1,2})\s*و\s*ربع")
_RENAME_VERB = re.compile(r"(?:عوض|تغییر|بذار|بگذار|بزار|بنویس|بگذاریم|بذاریم|\bchange\b|\brename\b|\bcall\b|\bset\b|\bto\b|غيّر|غير|سمّ|سم\b)", re.I)
_EDIT = re.compile(r"(?:اصلاح|ویرایش|ادیت|تغییر\s*بده|عوض\s*کن|تغییرش|\bedit\b|\bmodify\b|\bchange\b|\badjust\b|\bupdate\b|\brevise\b|تعديل|عدّل|عدل|غيّر|غير)", re.I)
_THIS = re.compile(r"(?:همین|این\s*(?:یکی|برنامه)|آخری|آخرین|\bthis\b|\bthat\b|\bit\b|\bthe\s+last\b|هذا|هذه|الأخير|الاخير)", re.I)
_MODAL = re.compile(r"(?:می\s*[‌ ]?تون[یم]|می\s*[‌ ]?توان[یم]|میشه|می\s*[‌ ]?شود|\bcan\s+you\b|\bcould\s+you\b|\bwould\s+you\b|هل\s+يمكن|هل\s+تستطيع|ممكن)", re.I)
_TIME_HINT = re.compile(r"(?:ساعت|\bat\b|\btime\b|الساعة|وقت|صبح|عصر|شب|ظهر|\bam\b|\bpm\b|morning|evening|night)", re.I)
_NUTRITION = re.compile(r"(?:غذا|تغذیه|رژیم|\bdiet\b|\bnutrition\b|\bmeals?\b|غذائ|تغذية|وجبات)", re.I)
_EXERCISE = re.compile(r"(?:ورزش|تمرین|تمرينات|تمرينا|حرکات|باشگاه|فیزیوتراپی|\bexercise\b|\bworkouts?\b|\btraining\b|\bgym\b|رياض|تمرين|تمارين)", re.I)
_GENERIC = {"برنامه", "برنامهٔ", "برنامه‌ی", "تمرین", "تمرینات", "ورزشی", "غذایی", "plan", "programme", "program", "workout", "diet", "نظام", "برنامج"}
_SLOT = {
    "breakfast": re.compile(r"(?:صبحانه|إفطار|افطار|breakfast)", re.I),
    "lunch": re.compile(r"(?:ناهار|غداء|lunch)", re.I),
    "dinner": re.compile(r"(?:شام|عشاء|dinner|supper)", re.I),
    "snack": re.compile(r"(?:میان\s*وعده|میان‌وعده|میانوعده|وجبة خفيفة|snack)", re.I),
}
_ORDINAL = (re.compile(r"(?:اولی|اول\b|یکم|first|الأول|الاول)", re.I), re.compile(r"(?:دومی|دوم\b|دومین|second|الثاني)", re.I),
            re.compile(r"(?:سومی|سوم\b|سومین|third|الثالث)", re.I))


# ------------------------------------------------------------------------------------------------------------------------------------ small helpers
def _lang(lang: str) -> str:
    return lang if lang in ("fa", "ar", "en") else "fa"


def _fold(text: str) -> str:
    from backend.app.services.i8 import programme_interview as pi

    return pi.fold(text)


def _title(programme: dict) -> str:
    return str(programme.get("title") or "")


def _numbers(text: str) -> list:
    from backend.app.services.i8 import programme_interview as pi

    return [int(x) for x in re.findall(r"\d+", str(text or "").translate(pi._DIGITS))]


def _read_pending(db, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=PENDING_DOMAIN):
            if row.key == PENDING_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("action") and data.get("at"):
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= PENDING_TTL:
                        return data
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_pending_read_failed")
    return {}


def _write_pending(db, user_id: int, data: dict) -> None:
    from backend.app.services.i6.memory_writes import write_fact

    data = dict(data)
    data["at"] = datetime.utcnow().replace(microsecond=0).isoformat()
    write_fact(db, int(user_id), PENDING_DOMAIN, PENDING_KEY, data, commit=True)


def _clear_pending(db, user_id: int) -> None:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), PENDING_DOMAIN, PENDING_KEY, {}, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_pending_clear_failed")


def _candidates(db, user_id: int, *, archived: bool = False) -> list:
    from backend.app.services.i8 import programmes as pg

    rows = [p for p in pg._items(db, user_id) if (p.get("status") == "archived") == archived]
    rows.sort(key=lambda p: str(p.get("updated_at") or p.get("created_at") or ""), reverse=True)
    return rows


def _by_name(rows: list, text: str) -> list:
    """The programmes whose own words appear in the sentence (the best score only)."""
    f = _fold(text)
    scored = []
    for p in rows:
        title = _fold(_title(p))
        words = [w for w in title.split() if len(w) >= 3 and w not in _GENERIC]
        score = 100 if title and title in f else sum(1 for w in words if w in f.split() or w in f)
        if score:
            scored.append((score, p))
    if not scored:
        return []
    top = max(s for s, _ in scored)
    return [p for s, p in scored if s == top]


def _resolve(rows: list, text: str) -> list:
    """The programmes the sentence can mean (1 = decided, several = ask, 0 = none)."""
    if len(rows) <= 1:
        return rows
    named = _by_name(rows, text)
    if len(named) == 1:
        return named
    pool = named or rows
    nutrition, exercise = bool(_NUTRITION.search(text)), bool(_EXERCISE.search(text))
    if nutrition != exercise:
        narrowed = [p for p in pool if p.get("domain") == ("nutrition" if nutrition else "exercise")]
        if narrowed:
            pool = narrowed
    if len(pool) == 1:
        return pool
    if _THIS.search(text) and not named:
        return pool[:1]  # «همین» = the one touched last
    return pool


def _numbered(rows: list) -> str:
    return "\n".join(f"{i}) {_title(p)}" for i, p in enumerate(rows, 1))


def _fail(lang: str) -> str:
    return sedi_copy.t("programme.manage.failed", lang)


def _days_text(days: list, lang: str) -> str:
    names = sedi_copy.t("programme.manage.weekdays", lang).split("|")
    return ("، " if lang != "en" else ", ").join(names[d - 1] for d in days)


_NEGATED = re.compile(
    r"(?:نکن(?:ی|ید|م)?\b|نکردی|ننداز|نریز|نگذار|نذار|نزار|نبر\b|نشو\b|نمی ?خو(?:ا|اه)م|\bdon'?t\b|\bdo not\b|\bnever\b|\bdont\b|\bwithout\b|"
    r"لا (?:تحذف|تمسح|تلغ|تغير|تغيّر|تعدل|تعدّل|توقف|تجعل|ت\S+)|لا (?:اريد|أريد) (?:ان|أن)?)", re.I)
_START = re.compile(r"(?:شروع|\bstart\b|\bbegin\b|ابدأ|ابدا)", re.I)
_CLOCK_WORD = re.compile(r"(?:ساعت|\btime\b|\bat\b|الساعة)", re.I)


def _times(text: str) -> list:
    """Clock times of a sentence, «۷ و نیم صبح» / «۶ و ربع» included (HH:MM, at most two)."""
    from backend.app.services.i8 import programme_interview as pi

    t = str(text or "").translate(pi._DIGITS)
    t = _QUARTER.sub(r"\1:15", _HALF.sub(r"\1:30", t))
    return pi.parse_times(t, 2)


# ------------------------------------------------------------------------------------------------------------------------------------ intent
def _intent(text: str, has_draft: bool) -> Optional[str]:
    """delete | restore | pause | resume | rename | edit | None."""
    from backend.app.services.i8 import programme_interview as pi

    t = " ".join((text or "").split())
    if not t or len(t) > 220:
        return None
    asking = "?" in t or "؟" in t
    if asking and not _MODAL.search(t):
        return None
    if not _PROGRAMME.search(t) and not _RESTORE.search(t):
        return None
    f = _fold(t)
    if _NEGATED.search(f):
        return None  # Codex P1: «برنامه را حذف نکن» / «don't delete my plan» forbids the action - never run it
    build = pi.start_domain(t)
    if _RESTORE.search(f) and not build:
        return "restore"
    if not _PROGRAMME.search(f):
        return None
    if _DELETE.search(f):
        return "delete"
    if _PAUSE.search(f) and not has_draft:
        return "pause"
    if _RESUME.search(f) and not build and not has_draft:
        return "resume"
    if _RENAME.search(f) and _RENAME_VERB.search(f) and not has_draft:
        return "rename"
    if not has_draft and not build and not _START.search(f) and (_SET_VERB.search(f) or _EDIT.search(f)):
        if (_times(t) and _CLOCK_WORD.search(f)) or (pi.parse_weekdays(t) and _DAYS_HINT.search(f)):
            return "edit"  # «ساعتش را ۸ کن» / «فقط شنبه و دوشنبه کن»
    if _EDIT.search(f) and not build and not has_draft:
        return "edit"
    return None


_QUOTED = re.compile(r"[«\"“]\s*([^»\"”]{1,60}?)\s*[»\"”]")
_AFTER_TO = re.compile(r"(?:\bبه\s+|\bto\s+|\bإلى\s+|\bالى\s+)(.{2,60}?)(?:\s+(?:تغییر|عوض|بذار|بگذار|بزار|کن|بده|change|please)\b|$)", re.I)
_BEFORE_VERB = re.compile(r"(?:را|رو|\bas\b)\s+(.{2,60}?)\s+(?:بذار|بگذار|بزار|بذاریم|بگذاریم)", re.I)


def _new_name(text: str) -> Optional[str]:
    from backend.app.services.i8 import programme_interview as pi

    t = " ".join((text or "").split())
    for rx in (_QUOTED, _BEFORE_VERB, _AFTER_TO):
        m = rx.search(t)
        if m:
            name = pi._clean_name(m.group(1))
            if name and not _RENAME_VERB.fullmatch(name) and not _PROGRAMME.fullmatch(name):
                return name
    return None


# ------------------------------------------------------------------------------------------------------------------------------------ actions
def _do_delete(db, user_id: int, programme: dict, lang: str, *, then_build: Optional[str] = None, text: str = "") -> str:
    from backend.app.services.i8 import programme_interview as pi
    from backend.app.services.i8 import programmes as pg

    try:
        pg.delete(db, user_id, programme["id"], lang=lang)
    except Exception:  # noqa: BLE001 - said plainly, never a silent «done»
        logger.info("programme_manage_delete_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return _fail(lang)
    draft = pi._read(db, user_id)
    if draft and draft.get("await"):
        pi._clear(db, user_id)  # the draft that was open belonged to a programme the user no longer wants
    reply = sedi_copy.t("programme.manage.deleted", lang, title=_title(programme))
    if then_build:
        started = pi._begin(db, user_id, then_build, text, lang)  # «پاک کن و یکی دیگر بساز»: the new interview starts in the same reply
        if started:
            return reply + "\n\n" + started
    return reply


def _do_rename(db, user_id: int, programme: dict, name: str, lang: str) -> str:
    from backend.app.services.i8 import programmes as pg

    try:
        pg.rename(db, user_id, programme["id"], name, lang=lang)
    except pg.ProgrammeError as exc:
        if exc.args and exc.args[0] == "TITLE_TAKEN":
            return sedi_copy.t("programme.manage.rename.taken", lang, title=name)
        return _fail(lang)
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_rename_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return _fail(lang)
    return sedi_copy.t("programme.manage.renamed", lang, title=name)


def _do_status(db, user_id: int, programme: dict, status: str, lang: str) -> str:
    from backend.app.services.i8 import programmes as pg

    try:
        pg.set_status(db, user_id, programme["id"], status, lang=lang)
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_status_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return _fail(lang)
    return sedi_copy.t("programme.manage.paused" if status == "paused" else "programme.manage.resumed", lang, title=_title(programme))


def _do_restore(db, user_id: int, programme: dict, lang: str) -> str:
    from backend.app.services.i8 import programmes as pg

    try:
        pg.restore(db, user_id, programme["id"], lang=lang)
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_restore_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return _fail(lang)
    return sedi_copy.t("programme.manage.restored", lang, title=_title(programme))


def _do_edit(db, user_id: int, programme: dict, text: str, lang: str, *, asked: bool = False) -> Optional[str]:
    """A targeted change (name / time / days) is applied at once; otherwise Sedi asks what to change, and a second unclear answer rebuilds the programme WITH the user."""
    from backend.app.services.i8 import programme_interview as pi
    from backend.app.services.i8 import programmes as pg

    f = _fold(text)
    name = _new_name(text) if _RENAME.search(f) else None
    if name:
        return _do_rename(db, user_id, programme, name, lang)
    days = pi.parse_weekdays(text)
    times = _times(text) if _TIME_HINT.search(f) else []
    if days or times:
        slot = next((k for k, rx in _SLOT.items() if rx.search(f)), None) if programme.get("domain") == "nutrition" else None
        if times and not slot:
            distinct = {it.get("time") for it in programme.get("items") or [] if it.get("time")}
            if len(distinct) > 1:
                # Codex P2: keep the requested time (and days) so the answer to «which meal / which time?» completes the change
                _write_pending(db, user_id, {"action": "edit", "stage": "slot", "ids": [programme["id"]], "time": times[0], "days": days})
                return sedi_copy.t("programme.manage.time.which", lang)
        try:
            pg.retime(db, user_id, programme["id"], time=times[0] if times else None, days=days or None, slot=slot, lang=lang)
        except pg.ProgrammeError:
            return sedi_copy.t("programme.manage.edit.ask", lang, title=_title(programme)) if not asked else _rebuild(db, user_id, programme, text, lang)
        except Exception:  # noqa: BLE001
            logger.info("programme_manage_retime_failed")
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
            return _fail(lang)
        parts = []
        if times:
            parts.append(sedi_copy.t("programme.manage.time.changed", lang, title=_title(programme), time=times[0]))
        if days:
            parts.append(sedi_copy.t("programme.manage.days.changed", lang, title=_title(programme), days=_days_text(days, lang)))
        return "\n\n".join(parts)
    if not asked:
        _write_pending(db, user_id, {"action": "edit", "ids": [programme["id"]]})
        return sedi_copy.t("programme.manage.edit.ask", lang, title=_title(programme))
    return _rebuild(db, user_id, programme, text, lang)


def _rebuild(db, user_id: int, programme: dict, text: str, lang: str) -> Optional[str]:
    """The change is about the moves / meals themselves: the interview starts again for the same kind, and the old programme gives way when the new one is saved."""
    from backend.app.services.i8 import programme_interview as pi

    started = pi._begin(db, user_id, "nutrition" if programme.get("domain") == "nutrition" else "exercise", text, lang)
    if not started:
        return None
    try:
        draft = pi._read(db, user_id)
        if draft:
            draft["replaces"] = programme["id"]
            pi._write(db, user_id, draft)
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_replaces_failed")
    return sedi_copy.t("programme.manage.rebuild", lang) + "\n\n" + started


def _apply(db, user_id: int, action: str, programme: dict, text: str, lang: str, *, asked: bool = False) -> Optional[str]:
    from backend.app.services.i8 import programme_interview as pi

    if action == "delete":
        build = pi.start_domain(text)
        return _do_delete(db, user_id, programme, lang, then_build=build if build in ("exercise", "nutrition") else None, text=text)
    if action == "pause":
        return _do_status(db, user_id, programme, "paused", lang)
    if action == "resume":
        return _do_status(db, user_id, programme, "active", lang)
    if action == "restore":
        return _do_restore(db, user_id, programme, lang)
    if action == "rename":
        name = _new_name(text)
        if name:
            return _do_rename(db, user_id, programme, name, lang)
        _write_pending(db, user_id, {"action": "rename", "ids": [programme["id"]]})
        return sedi_copy.t("programme.manage.rename.ask", lang, title=_title(programme))
    if action == "edit":
        return _do_edit(db, user_id, programme, text, lang, asked=asked)
    return None


# ------------------------------------------------------------------------------------------------------------------------------------ entry point
def _answer_slot(db, user_id: int, pending: dict, programme: dict, text: str, lang: str) -> Optional[str]:
    """The meal (or the old clock time) the user names completes the time change that was asked for before; anything else is not an answer."""
    from backend.app.services.i8 import programmes as pg

    f = _fold(text)
    slot = next((k for k, rx in _SLOT.items() if rx.search(f)), None) if programme.get("domain") == "nutrition" else None
    old = None if slot else (_times(text) or [None])[0]
    if slot is None and old is None:
        return None
    time, days = pending.get("time"), list(pending.get("days") or []) or None
    try:
        pg.retime(db, user_id, programme["id"], time=time, days=days, slot=slot, only_time=old, lang=lang)
    except pg.ProgrammeError:
        return None
    except Exception:  # noqa: BLE001
        logger.info("programme_manage_slot_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return _fail(lang)
    parts = []
    if time:
        parts.append(sedi_copy.t("programme.manage.time.changed", lang, title=_title(programme), time=time))
    if days:
        parts.append(sedi_copy.t("programme.manage.days.changed", lang, title=_title(programme), days=_days_text(days, lang)))
    return "\n\n".join(parts)


def _answer_pending(db, user_id: int, pending: dict, text: str, lang: str) -> Optional[str]:
    """The reply to Sedi's own question («which one?», «what name?», «what to change?»). None = it was not an answer (the message flows on)."""
    from backend.app.services.i8 import programme_interview as pi
    from backend.app.services.i8 import programmes as pg

    action, ids = str(pending.get("action")), list(pending.get("ids") or [])
    _clear_pending(db, user_id)
    rows = [p for p in (pg.find(db, user_id, i) for i in ids) if p]
    if not rows:
        return None
    if pending.get("stage") == "slot":  # Codex P2: «which meal / which time?» - the answer completes the time change that was asked for
        return _answer_slot(db, user_id, pending, rows[0], text, lang)
    which = pending.get("stage") == "which"  # Codex P2: the answer to «which programme?» is a CHOICE, whatever the action is
    if action == "rename" and not which:
        name = pi._clean_name(_new_name(text) or text)
        if not name or len(name.split()) > 8 or "?" in text or "؟" in text:
            return None
        return _do_rename(db, user_id, rows[0], name, lang)
    if action == "edit" and not which:
        if len(" ".join(text.split()).split()) > 40:
            return None
        return _do_edit(db, user_id, rows[0], text, lang, asked=True)
    # choice among several programmes
    chosen = None
    nums = _numbers(text)
    if nums and 1 <= nums[0] <= len(rows):
        chosen = rows[nums[0] - 1]
    if chosen is None:
        for i, rx in enumerate(_ORDINAL):
            if i < len(rows) and rx.search(text):
                chosen = rows[i]
                break
    if chosen is None:
        named = _by_name(rows, text)
        chosen = named[0] if len(named) == 1 else None
    if chosen is None:
        return None
    return _apply(db, user_id, action, chosen, str(pending.get("text") or text), lang)


def handle(db, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        from backend.app.services.i8 import programme_interview as pi
        from backend.app.services.i8 import programmes as pg

        lang = _lang(lang)
        text = " ".join(text.split())
        pending = _read_pending(db, user_id)
        if pending:
            reply = _answer_pending(db, user_id, pending, text, lang)
            if reply:
                return reply
        draft = pi._read(db, user_id)
        has_draft = bool(draft and draft.get("await"))
        if has_draft and draft.get("await") == "name":
            return None  # the user is naming the NEW programme right now: «اسمش را ... بگذار» belongs to the interview
        action = _intent(text, has_draft)
        if action is None:
            return None
        if action == "restore":
            gone = _candidates(db, user_id, archived=True)
            gone = [p for p in gone if p.get("deleted_at")] or gone
            recent = pg.deleted_recently(db, user_id)
            if not _PROGRAMME.search(text) and (recent is None or len(text.split()) > 6):
                return None  # «برگردان» alone is no programme request (a translation, a photo ...) unless a programme was just deleted
            if not gone:
                return sedi_copy.t("programme.manage.restore.none", lang)
            named = _by_name(gone, text)
            target = named[0] if len(named) == 1 else (recent or gone[0])
            return _do_restore(db, user_id, target, lang)
        rows = _candidates(db, user_id)
        if action == "resume":
            rows = [p for p in _candidates(db, user_id) if p.get("status") == "paused"] or rows
        if action == "pause":
            rows = [p for p in rows if p.get("status") == "active"] or rows
        if not rows:
            return sedi_copy.t("programme.manage.none", lang) if action in ("delete", "pause", "resume", "rename", "edit") else None
        pool = _resolve(rows, _QUOTED.sub(" ", text))  # the new name inside «...» is not the programme's own name
        if len(pool) > 1:
            pool = pool[:5]
            _write_pending(db, user_id, {"action": action, "stage": "which", "ids": [p["id"] for p in pool], "text": text})
            return sedi_copy.t("programme.manage.which", lang, names=_numbered(pool))
        return _apply(db, user_id, action, pool[0], text, lang)
    except Exception:  # noqa: BLE001 - never break the chat
        logger.info("programme_manage_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
