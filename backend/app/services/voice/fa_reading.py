# backend.app.services.voice.fa_reading
"""R-187: how Sedi's OWN Persian voice READS a finished text (never changes the words the user sees).

1. ``plan`` (ported unchanged from the D-921 listening rig, Javad's ear approved fit1-zaman / ke-softer): marks a few high-confidence
   grammatical places - a true ezafe inside a noun phrase gets a kasra cue, the end of a subject noun phrase before an adverb / predicate gets
   a pause cue - and abstains everywhere else (numbers, drugs, negation, links ... stay untouched).
2. ``number_nine``: «نه» meaning NINE (after «ساعت», before «و ربع / و نیم / دقیقه / صبح ...») is written «نُه», so it is never read as «no».
3. ``LEXICON``: phoneme fixes for words eSpeak reads wrongly (the name «صدی», «لغو»), from the approved local samples.
Deterministic, idempotent, Persian only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TOKEN = re.compile(r"[آ-غف-يپچژگکیۀ\u200c\u064b-\u0654]+")
MARK = re.compile(r"[\u064b-\u0654]")
# Prototype scope. Ambiguous phrases and sensitive content keep their baseline.
EXCLUDE = re.compile(r"\d|[A-Za-z:/@«»\[\]{}()\n]|(?:^|\s)(?:نه|لغو|قرص|دارو|دوز|فشار|نبض|پزشک|ساعت|نمی\S*|نشد\S*)(?=\s|$|[.،!؟])")
TIME = set("زمان وقت موعد تاریخ هنگام".split())
EVENT = set("جلسه کلاس دیدار ملاقات سفر بازی کار تمرین استراحت پرواز مسابقه برنامه نمایش مراسم گفتگو آزمون گردش آموزش".split())
PHASE = set("شروع پایان آغاز برگزاری اجرا حرکت".split())
TRANSIT = set("قطار پرواز اتوبوس ماشین".split())
WEATHER = set("باران باد برف نسیم طوفان".split())
SUBJECT = TIME | EVENT | TRANSIT | WEATHER | set("زمستان تابستان بهار پاییز روز شب روزها سال هفته ماه مسیر راه مهمان نامه خورشید".split())
WHEN = set("زود دیر سریع ناگهان آرام آهسته".split())
# A finite predicate is required. In «آرام است» the adjective is predicative.
SIMPLE = set("می‌گذرد می‌گذرند گذشت گذشتند می‌بارد بارید می‌وزد وزید رسید رسیدند می‌رسد می‌رسند می‌آید آمد رفت می‌رود برگشت می‌تابد می‌گذشت می‌رسید".split())
COMPOUND = set("شروع تمام آغاز روشن خاموش بلند عوض مشخص اعلام برگزار متوقف آماده".split())
AUX = set("شد شدند می‌شود می‌شوند".split())
MOVE = set("حرکت تغییر".split())
DO = set("کرد کردند می‌کند می‌کنند".split())
PLACE = set("خانه مدرسه دانشگاه پارک شهر روستا کتابخانه".split())
CAL = set("امروز فردا دیروز امشب".split())

@dataclass(frozen=True)
class Plan:
    text: str
    cue: str
    ezafe: tuple = ()
    pause_ordinals: tuple = ()

    @property
    def breaks(self):
        return len(self.pause_ordinals)


# Match joined and half-spaced verb spellings without rewriting chat text.
SIMPLE |= {s.replace("‌","") for s in SIMPLE}
AUX |= {s.replace("‌","") for s in AUX}
DO |= {s.replace("‌","") for s in DO}


def verb(w, i):
    if i>=len(w):
        return False
    if w[i]=="می" and i+1<len(w) and "می"+w[i+1] in SIMPLE:
        return True
    if w[i] in SIMPLE:
        return True
    if i+1>=len(w):
        return False
    tail=w[i+1]
    if tail=="می" and i+2<len(w):
        tail+=w[i+2]
    return ((w[i] in COMPOUND and tail in AUX)
            or (w[i] in MOVE and tail in DO))


def relation(head, tail):
    if head in TIME:
        return tail in (EVENT | PHASE | {"سفر","رفتن","بازگشت","رسیدن","خواب"})
    if head in PHASE or head in {"برنامه","محل","موضوع"}:
        return tail in (EVENT | TRANSIT)
    if head in {"مسیر","راه"}:
        return tail in PLACE
    if head in WEATHER:
        return tail in {"بهاری","پاییزی","زمستانی","شدید","سرد","گرم","ملایم"}
    if head in EVENT:
        return tail in CAL
    return False


def plan(text, language="fa", *, refine=True):
    unchanged=Plan(text,text)
    if language not in {"fa","fa-IR"} or len(text)>300 or EXCLUDE.search(MARK.sub("",text)):
        return unchanged
    edits, links, pauses = {}, [], []
    # Inspect bounded clauses. Never connect across existing punctuation.
    for clause in re.finditer(r"[^،,؛;.!؟?]+",text):
        tokens=list(TOKEN.finditer(text,clause.start(),clause.end()))
        if not tokens or any(not text[a.end():b.start()].isspace() for a,b in zip(tokens,tokens[1:])):
            continue
        w=[MARK.sub("",m.group()).replace("ي","ی").replace("ك","ک") for m in tokens]
        if (refine and len(w)>=4 and w[0]=="هر" and w[1] in {"بار","دفعه","زمان"}
                and w[2]=="که" and not MARK.search(tokens[1].group())):
            edits[tokens[1].end()]="،"
            pauses.append(tokens[1].end())
        i=0
        # The trials cover noun phrases at clause start and after an initial time adverb.
        if len(w)>1 and w[0] in CAL:
            i=1
        root=i
        while i+1<len(w) and relation(w[i],w[i+1]) and not verb(w,i+1):
            if w[i] in WEATHER and i+2<len(w) and w[i+2] in {"است","بود","شد","می‌شود"}:
                break
            if w[i+1] in CAL and (i+2>=len(w) or w[i+2]!="را"):
                break
            head=tokens[i].group()
            if head.endswith(("ِ","ٔ","ۀ","‌ی")):
                pass
            elif MARK.search(head) or head.endswith(("ا","ی","و")):
                break
            else:
                edits[tokens[i].end()]="ٔ" if head.endswith("ه") else "ِ"
                links.append(w[i])
            i+=1
        if (refine and i>root and i+2<len(w) and w[i+1] in COMPOUND | MOVE
                and verb(w,i+1) and not MARK.search(tokens[i].group())
                and not tokens[i].group().endswith("‌ی")):
            # Close the complete noun phrase. Its internal ezafe stays intact.
            edits[tokens[i].end()]="،"
            pauses.append(tokens[i].end())
        elif (i+2<len(w) and (w[root] in SUBJECT or i>root)
                and w[i+1] in WHEN and verb(w,i+2)
                and not MARK.search(tokens[i].group()) and not tokens[i].group().endswith("‌ی")):
            edits[tokens[i].end()]="،"
            pauses.append(tokens[i].end())
            # A cue only, not a second timed pause. Do not bind an adverb
            # to the first half of a compound verb as if it were a noun.
            if w[i+2] in COMPOUND | MOVE:
                edits[tokens[i+1].end()]="،"
        elif (i>root and i+2<len(w) and w[i+1] in {"کوتاه","طولانی","نزدیک","دور","آماده","مشخص"}
              and w[i+2] in {"است","بود"} and not MARK.search(tokens[i].group())):
            # Separate the complete noun phrase from a predicate adjective.
            edits[tokens[i].end()]="،"
    ordinals=[len(re.findall("[،,]",text[:pos]))+sum(k<pos and s=="،" for k,s in edits.items())
              for pos in pauses]
    cue=text
    for pos,suffix in sorted(edits.items(),reverse=True):
        cue=cue[:pos]+suffix+cue[pos:]
    return Plan(text,cue,tuple(links),tuple(ordinals))



_NINE_AFTER = re.compile(r"(?<=ساعت )نه(?=[\s،.؟!]|$)")
_NINE_BEFORE = re.compile(
    r"(?<![\w\u200c])نه(?= (?:و (?:ربع|نیم|[^\s]+ دقیقه)|صبح|شب|عصر|ظهر|بعدازظهر|دقیقه|ساعت|روز|هفته|ماه|سال|بار|نفر|عدد|قرص|کیلو|سانت|میلی‌گرم|میلی))"
)


def number_nine(text: str) -> str:
    """«نه» used as the number nine is written «نُه» (eSpeak reads a bare «نه» as «na», no)."""
    return _NINE_BEFORE.sub("نُه", _NINE_AFTER.sub("نُه", text))


# eSpeak NG (fa) phoneme -> the pronunciation Javad approved in the local samples (D-911/D-912). Whole-word matches only.
LEXICON = {
    "sˈadi": "sedˈi",  # «صدی»
    "lˈaq1v": "lˈaq1ɣv",  # «لغو»
}
_LEX = re.compile(r"(?<![^\s,.?!])(" + "|".join(re.escape(k) for k in LEXICON) + r")(?![^\s,.?!])")


def fix_phonemes(phonemes: str) -> str:
    return _LEX.sub(lambda m: LEXICON[m.group(1)], phonemes)


def reading(text: str) -> str:
    """The Persian text the local engine speaks: number nine marked, then the grammatical cues of ``plan``."""
    text = number_nine(text)
    # Sentence by sentence: one sentence with a number or a drug name never switches off the cues of the next one.
    return "".join(plan(piece).cue if piece.strip() else piece for piece in _SENTENCE.split(text))


_SENTENCE = re.compile(r"(?<=[.!؟?؛])(\s+)")
