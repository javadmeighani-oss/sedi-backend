"""R-150: the INTERNAL interview engine - what makes Sedi's questions smart without a model deciding anything.

A deterministic, table-driven planner (pure functions, no I/O except the one fail-open memory reader):

* a **slot table** per interview (``Slot(key, when)``): the next question is always the first slot, in table order, whose condition holds and whose answer
  is not yet known - so a question is skipped when memory already has the answer (R-115) or when it no longer changes the advice;
* **multi-slot extraction**: ONE answer («سه روز، یک ساعت، عصرها») fills every slot whose STRICT extractor recognises its words, not only the awaited one;
* **memory prefill**: facts the user already told Sedi (I6: pain / conditions / previous training profile / meal times) fill slots with the source
  recorded as «memory», and Sedi says what she remembers instead of asking again;
* **adaptive rules** live in the table conditions of the interview that owns them (e.g. an injury opens the «did your doctor clear it» question).

It owns no data and no schema: the open interview state stays in the I6 draft, programmes in the I8 store, the dialogue in I7 (R-005). Any other interview
(medicine, provider, pool) can reuse it by declaring its own table. Never raises."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)


def _always(_answers: dict) -> bool:
    return True


@dataclass(frozen=True)
class Slot:
    """One thing the interview wants to know. ``when`` decides from the answers so far whether it is worth asking."""

    key: str
    when: Callable[[dict], bool] = _always


def next_slot(table: Iterable[Slot], answers: dict) -> Optional[str]:
    """The key of the first slot that is not answered yet and whose condition holds; None = Sedi knows enough to propose."""
    for slot in table:
        try:
            if slot.key not in answers and slot.when(answers):
                return slot.key
        except Exception:  # noqa: BLE001 - a broken condition must never stop the conversation: ask the slot
            if slot.key not in answers:
                return slot.key
    return None


def extract_extra(text: str, answers: dict, extractors: dict, *, skip: Iterable[str] = ()) -> list:
    """Fill EVERY other open slot whose strict extractor recognises something in ``text``. ``extractors`` maps slot key -> ``fn(text) -> {key: value, ...} | None``
    (the dict is merged into ``answers``). Slots already known or in ``skip`` (the awaited one, handled by its own parser) are left alone.
    Returns the keys that were filled, in order."""
    filled = []
    for key, fn in extractors.items():
        if key in answers or key in set(skip):
            continue
        try:
            got = fn(text)
        except Exception:  # noqa: BLE001
            got = None
        if got:
            answers.update(got)
            filled.append(key)
    return filled


def memory_texts(db: Any, user_id: int, wanted: Iterable[tuple]) -> dict:
    """{(domain, key): readable text} of the I6 facts the user already told Sedi (consent-gated read; {} on any problem)."""
    out: dict = {}
    if db is None or not user_id:
        return out
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for domain in {d for d, _k in wanted}:
            keys = {k for d, k in wanted if d == domain}
            for row in list_facts_readonly_or_empty(db, int(user_id), domain=domain):
                if row.key in keys and (domain, row.key) not in out:
                    text = _value_text(row)
                    if text:
                        out[(domain, row.key)] = text
    except Exception:  # noqa: BLE001
        logger.info("interview_engine_memory_failed")
    return out


def _value_text(row: Any) -> str:
    """The readable text of a fact's JSON value (a string, or a dict's text-like field); '' when it is not text."""
    try:
        import json

        data = json.loads(getattr(row, "value_json", None) or "null")
    except Exception:  # noqa: BLE001
        return ""
    if isinstance(data, dict):
        data = data.get("text") or data.get("value") or data.get("summary")
    return " ".join(str(data).split())[:200] if isinstance(data, str) else ""
