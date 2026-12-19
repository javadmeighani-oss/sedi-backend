# backend.app.sedi_copy
"""
Sedi copy catalog - the ONE place where Sedi's deterministic user-facing text lives (R-043).

What lives here: notification / reminder / follow-up / digest / opener / recap wording and the small labels
around them, in Persian (fa), Arabic (ar) and English (en).
What does NOT live here: LLM prompts and the persona (persona_policy_v1), the knowledge base, parsing regexes
and keyword lists, and log lines. Those are logic or model input, not text the user is shown.

Rules for adding or changing a text (enforced by backend/tests/test_sedi_copy_quality.py):
  * one stable, hierarchical key (``family.name[.part]``); keys are the interface - never rename one casually;
  * give all three languages, written for the language (not translated word by word);
  * the same ``{placeholders}`` in every language of a key;
  * Persian: half-space (ZWNJ) in می‌/نمی‌ and «‌ها», one Yeh/Kaf, brand «صدی» (never «سدی»); Arabic: Arabic letters;
  * Sedi's voice: warm, colloquial, friend-like (R-008/R-011) - no stiff «لطفاً ... کنید», no internal jargon;
  * a value may be a string, a tuple of VARIANTS (deterministically rotated by the caller), pairs or a small dict.

This module is a leaf: it imports nothing from the app (no import cycles, no I/O, no database).
"""

from __future__ import annotations

import copy as _copy
import re
from typing import Any, Dict, List, Optional

LANGS = ("fa", "ar", "en")
DEFAULT_LANG = "en"

_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def norm_lang(raw: Optional[str], default: str = DEFAULT_LANG) -> str:
    """'fa-IR' / ' FA ' -> 'fa'; anything unsupported -> ``default``."""
    code = (raw or "").strip().lower().replace("_", "-").split("-")[0]
    return code if code in LANGS else default


def _entry(key: str) -> Dict[str, Any]:
    try:
        return CATALOG[key]
    except KeyError:
        raise KeyError(f"unknown copy key: {key}") from None


def by_lang(key: str) -> Dict[str, Any]:
    """The whole entry as ``{lang: value}`` (a private deep copy - callers may keep or mutate it)."""
    return _copy.deepcopy(_entry(key))


def nested_by_lang(prefix: str) -> Dict[str, Dict[str, Any]]:
    """``{sub: {lang: value}}`` for every key ``prefix.sub`` (catalog order)."""
    head = prefix + "."
    return {
        key[len(head):]: _copy.deepcopy(value)
        for key, value in CATALOG.items()
        if key.startswith(head) and "." not in key[len(head):]
    }


def raw(key: str, lang: Optional[str], default: str = DEFAULT_LANG) -> Any:
    """Value for ``lang``; falls back ``lang -> default -> en -> fa -> any`` (never raises for a missing language)."""
    entry = _entry(key)
    for code in (norm_lang(lang, default), default, "en", "fa"):
        if code in entry:
            return _copy.deepcopy(entry[code])
    return _copy.deepcopy(next(iter(entry.values())))


def variants(key: str, lang: Optional[str], default: str = DEFAULT_LANG) -> tuple:
    """The text variants of a key for ``lang`` (a single string becomes a one-item tuple)."""
    value = raw(key, lang, default)
    return (value,) if isinstance(value, str) else tuple(value)


def t(key: str, lang: Optional[str], *, pick: int = 0, default: str = DEFAULT_LANG, **fmt: Any) -> str:
    """One formatted text. ``pick`` selects a variant (modulo the count); a missing placeholder never breaks the caller."""
    options = variants(key, lang, default)
    text = options[pick % len(options)]
    if not fmt:
        return text
    try:
        return text.format(**fmt)
    except (KeyError, IndexError, ValueError):
        return text


def placeholders(text: str) -> set:
    return set(_PLACEHOLDER.findall(text))


def has(key: str) -> bool:
    return key in CATALOG


def keys() -> List[str]:
    return list(CATALOG)


def iter_strings():
    """Yield ``(key, lang, text)`` for every string in the catalog (variants, pairs and small dicts flattened)."""

    def walk(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from walk(item)
        elif isinstance(value, (tuple, list)):
            for item in value:
                yield from walk(item)

    for key, entry in CATALOG.items():
        for lang, value in entry.items():
            for text in walk(value):
                yield key, lang, text


# ----------------------------------------------------------------------------------------------------------------
# CATALOG
# ----------------------------------------------------------------------------------------------------------------
CATALOG: Dict[str, Dict[str, Any]] = {

    'voice.public.greeting': {
        'fa': 'سلام، خوشحالم که صحبت می‌کنیم.',
        'ar': 'أهلاً، يسعدني أن نتحدث.',
        'en': 'Hello, I am glad we are talking.',
    },
    'voice.public.checking': {
        'fa': 'یک لحظه، بررسی می‌کنم.',
        'ar': 'لحظة من فضلك، سأتحقق من ذلك.',
        'en': 'One moment, I am checking.',
    },
    'voice.public.understood': {
        'fa': 'متوجه شدم.',
        'ar': 'فهمت.',
        'en': 'I understand.',
    },
    'voice.brief.sources': {
        'fa': 'منابع را در متن پیام می‌بینی.',
        'ar': 'تجد المصادر في نص الرسالة.',
        'en': 'The sources are in the written message.',
    },

    # ---- reminder --------------------------------------------------------------
    'reminder.event.title': {
        'fa': 'یادآوری از صدی',
        'ar': 'تذكير من صدي',
        'en': 'Reminder from Sedi',
    },
    'reminder.plan.nutrition': {
        'fa': (
            'وقت {slot}',
            '{name}{title}{when}. وقتی خوردی بگو «انجام شد» تا ثبت کنم.',
        ),
        'ar': (
            'وقت {slot}',
            '{name}{title}{when}. قل لي «تم» عندما تنتهي.',
        ),
        'en': (
            'Time for {slot}',
            '{name}{title}{when}. Tell me "done" when you\'ve had it.',
        ),
    },
    'reminder.plan.exercise': {
        'fa': (
            'وقت حرکت',
            '{name}{title}{when}. بعد از انجام بگو «انجام شد» یا اگه نشد بگو چرا.',
        ),
        'ar': (
            'وقت الحركة',
            '{name}{title}{when}. قل لي «تم» بعد الانتهاء أو السبب إن لم تستطع.',
        ),
        'en': (
            'Time to move',
            '{name}{title}{when}. Tell me "done" afterwards, or why if you couldn\'t.',
        ),
    },
    'reminder.plan_slot_word': {
        'fa': {
            'breakfast': 'صبحانه',
            'lunch': 'ناهار',
            'dinner': 'شام',
            'snack': 'میان\u200cوعده',
        },
        'ar': {
            'breakfast': 'الفطور',
            'lunch': 'الغداء',
            'dinner': 'العشاء',
            'snack': 'وجبة خفيفة',
        },
        'en': {
            'breakfast': 'breakfast',
            'lunch': 'lunch',
            'dinner': 'dinner',
            'snack': 'a snack',
        },
    },

    # ---- followup --------------------------------------------------------------
    'followup.initiative.mood': {
        'fa': '{who}امروز حالت چطوره؟ هر چی تو دلته بگو، من گوش می\u200cدم.',
        'ar': '{who}كيف حالك اليوم؟ قل ما في قلبك، أنا أُصغي.',
        'en': '{who}how are you today? Tell me whatever is on your heart, I am listening.',
    },
    'followup.initiative.suggestion': {
        'fa': '{who}راستی، اون پیشنهادی که دادم چطور پیش رفت؟ دلم می\u200cخواد بدونم.',
        'ar': '{who}كيف سار اقتراحي الذي قدّمته؟ أحب أن أعرف.',
        'en': '{who}how did that suggestion of mine go? I would love to know.',
    },
    'followup.initiative.health': {
        'fa': '{who}یه سر زدم ببینم امروز بدن و حالت چطوره؛ بیا با هم یه کار کوچیک برای مراقبت از خودت انجام بدیم.',
        'ar': '{who}مررت لأطمئن على جسدك ومزاجك اليوم؛ إن أردت نقوم بشيء صغير للعناية بك.',
        'en': '{who}I stopped by to see how your body and mood are today; let us do one small thing to look after you together.',
    },
    # followup.general: item 0 = continue with the topic; item 1 = fa/ar: gentle wording without the topic (P7),
    # en: wording for a manually created general follow-up.
    'followup.general': {
        'fa': (
            '{who}گفته بودی بعداً درباره\u200cی «{topic}» ادامه بدیم. الان وقت داری؟',
            '{who}دلم خواست ادامه\u200cی حرف\u200cهامون رو بگیریم. هر وقت وقت داشتی، من اینجام.',
        ),
        'ar': (
            '{who}طلبتَ أن نكمل لاحقاً حديثنا عن «{topic}». هل لديك وقت الآن؟',
            '{who}أحببت أن نكمل حديثنا. في أي وقت يناسبك، أنا هنا.',
        ),
        'en': (
            "{who}you asked to continue later about '{topic}'. Do you have time to talk now?",
            "{who}you asked to follow up later about '{topic}'. Do you have time now?",
        ),
    },

    'followup.post_event': {
        'fa': '{who}موعدت چطور پیش رفت؟ برام تعریف کن.',
        'ar': '{who}كيف سار موعدك؟ إن أردت نتحدث عنه.',
        'en': "{who}how did your appointment go? Tell me about it.",
    },

    # ---- weekly_review ---------------------------------------------------------
    'weekly_review.title.nutrition': {
        'fa': 'مرور هفته\u200cی برنامه\u200cی غذایی',
        'ar': 'مراجعة أسبوع الخطة الغذائية',
        'en': 'Your meal-plan week',
    },
    'weekly_review.title.exercise': {
        'fa': 'مرور هفته\u200cی ورزشت',
        'ar': 'مراجعة أسبوع التمرين',
        'en': 'Your exercise week',
    },

    # ---- weekly_report (R-074 step 5b: one weekly progress report from what the user marked) -----------------
    'weekly_report.summary.active': {
        'fa': 'این هفته {done} کار را انجام دادی و {not_done} مورد انجام نشد. از همین‌جا ادامه می‌دهیم.',
        'ar': 'هذا الأسبوع أنجزتَ {done} مهمة و{not_done} لم تُنجَز. نكمل من هنا.',
        'en': 'This week you did {done} things and {not_done} did not happen. We carry on from here.',
    },
    'weekly_report.summary.quiet': {
        'fa': 'این هفته هنوز کاری را علامت نزده‌ای. از امروز با یک کار کوچک شروع می‌کنیم.',
        'ar': 'لم تضع علامة على أي مهمة هذا الأسبوع بعد. نبدأ اليوم بمهمة صغيرة.',
        'en': 'You have not marked anything this week yet. We start today with one small task.',
    },

    # ---- motivation ------------------------------------------------------------
    'motivation.title': {
        'fa': {
            'workout_day': 'امروز روز حرکته',
            'comeback': 'من اینجام',
            'milestone': 'آفرین!',
        },
        'ar': {
            'workout_day': 'اليوم يوم حركة',
            'comeback': 'أنا هنا',
            'milestone': 'أحسنت!',
        },
        'en': {
            'workout_day': 'Today is a move day',
            'comeback': 'I am here',
            'milestone': 'Well done!',
        },
    },

    # ---- digest ----------------------------------------------------------------
    'digest.titles': {
        'fa': (
            'چک\u200cاین روزانه سلامتی',
            'پیگیری روزانه صدی',
            'امروز با صدی',
        ),
        'ar': (
            'متابعة الصحة اليومية',
            'تفقدك اليومي مع صدي',
            'اليوم مع صدي',
        ),
        'en': (
            'Daily wellness check-in',
            'Your daily Sedi check-in',
            'Today with Sedi',
        ),
    },
    'digest.general_checkin.pairs': {
        'fa': (
            (
                'صبح بخیر از صدی',
                'امروز چطوری عزیزم؟ دلم می\u200cخواست یه احوالی ازت بپرسم. هر وقت حال داشتی، با هم حرف بزنیم.',
            ),
            (
                'یه سر زدم',
                'فقط اومدم بگم کنارتم. امروز چه خبر؟ اگه دلت خواست، برام تعریف کن.',
            ),
            (
                'حال و روزت چطوره؟',
                'یادم افتاد ازت بپرسم امروز حالت چطوره. هر چی تو دلته بگو، من گوش می\u200cدم.',
            ),
            (
                'یه قدم کوچیک برای امروز',
                'امروز یه کار کوچیک برای خودت بکن؛ یه لیوان آب، چند نفس عمیق یا یه کم قدم\u200cزدن. بیا با هم برنامه\u200cاش رو بچینیم.',
            ),
            (
                'صدی اینجاست',
                'هر وقت دلت خواست حرف بزنی یا فقط یکی گوش بده، من اینجام. امروز چطور گذشت؟',
            ),
            (
                'مراقب خودت باش',
                'امیدوارم امروز بهت خوش بگذره. اگه چیزی ناراحتت کرده یا خسته\u200cای، بگو تا با هم ببینیم چی کمکت می\u200cکنه.',
            ),
        ),
        'ar': (
            (
                'صباح الخير من صدي',
                'كيف حالك اليوم؟ أحببت أن أطمئن عليك. لنتحدث معاً.',
            ),
            (
                'مررتُ لأطمئن',
                'أردت فقط أن أقول إني بجانبك. احكِ لي كيف كان يومك.',
            ),
            (
                'كيف حالك فعلاً؟',
                'تساءلتُ كيف تشعر اليوم. قل لي ما في قلبك، أنا أُصغي.',
            ),
            (
                'خطوة صغيرة اليوم',
                'افعل شيئاً صغيراً لنفسك اليوم: كوب ماء أو بعض الأنفاس العميقة أو مشياً قصيراً. هل نخطط لذلك معاً؟',
            ),
            (
                'صدي هنا',
                'متى أردت أن تتحدث أو تجد من يُصغي، أنا هنا. كيف مرّ يومك؟',
            ),
            (
                'اعتنِ بنفسك',
                'أتمنى أن يكون يومك لطيفاً. إن كان شيء يضايقك أو كنت متعباً، أخبرني لنرى ما يساعدك.',
            ),
        ),
        'en': (
            (
                'Good morning from Sedi',
                "How is your day going? I wanted to check in on you. Whenever you feel like it, let's talk.",
            ),
            (
                'Just dropping by',
                "I only wanted to say I'm right here with you. Tell me about your day.",
            ),
            (
                'How are you really?',
                "I wondered how you're feeling today. Tell me whatever is on your heart, I'm listening.",
            ),
            (
                'One small step today',
                'Do one small thing for yourself today: a glass of water, a few deep breaths or a short walk. Want to plan it together?',
            ),
            (
                'Sedi is here',
                "Whenever you want to talk, or just have someone listen, I'm here. How did today go?",
            ),
            (
                'Take care of you',
                "I hope today is kind to you. If something is bothering you or you're tired, tell me and let's see what helps.",
            ),
        ),
    },
    'digest.no_data.bodies': {
        'fa': (
            'امروز هنوز خبر تازه\u200cای از دستگاهت نرسیده. اشکالی نداره؛ هر وقت دوست داشتی بیا با هم حرف بزنیم.',
            'هنوز داده\u200cی کافی برای یه جمع\u200cبندی کامل از امروزت ندارم. ولی من اینجام؛ بیا حرف بزنیم.',
            'تصویر امروز هنوز کامل نیست. هر وقت دلت خواست، یه چک\u200cاین آرام کنارتم.',
        ),
        'ar': (
            'لم تصلني قراءات جديدة من جهازك اليوم. لا بأس، متى أحببت لنتحدث.',
            'لا أملك بيانات كافية لصورة كاملة عن يومك بعد، لكني هنا متى أردت أن نتحدث.',
            'صورة اليوم لم تكتمل بعد. أنا بجانبك لتفقد لطيف.',
        ),
        'en': (
            "No fresh readings from your device yet today. That's okay. Whenever you like, let's just talk.",
            "I don't have enough data for a full picture of today yet, but I'm here whenever you want to talk.",
            "Today's picture isn't complete yet. Whenever you feel like it, I'm here for a gentle check-in.",
        ),
    },
    'digest.safety.bodies': {
        'fa': (
            'یه موضوع مربوط به سلامتت هست که می\u200cخوام آروم باهات مرورش کنم. بیا با هم ببینیم.',
            'امروز یه چک\u200cاین ایمنی برات دارم؛ نگران نباش، فقط می\u200cخوام مطمئن بشم حالت خوبه. بیا حرف بزنیم.',
        ),
        'ar': (
            'هناك تحديث متعلق بالسلامة بانتظارك. افتح صدي لمراجعته بهدوء.',
            'لدى صدي تفقد سلامة لك اليوم. اضغط للمتابعة في المحادثة.',
        ),
        'en': (
            'There is a safety-related update waiting for you. Open Sedi to review it calmly.',
            'Sedi has a safety check-in for you today. Tap to continue in chat.',
        ),
    },
    'digest.i9_sufficient.bodies': {
        'fa': (
            'دادهٔ مشاهده\u200cشدهٔ دستگاه برای بازهٔ امروز دریافت شد. برای چک\u200cاین کوتاه صدی را باز کن.',
            'مشاهدات اخیر دستگاه در دسترس است. برای مرور محدود روزانه در صدی ادامه بده.',
        ),
        'ar': (
            'تم استلام بيانات الجهاز المرصودة لنافذة اليوم. افتح صدي لتفقد واقعي قصير.',
            'ملاحظات جهازك الأخيرة متاحة. تابع في صدي لمراجعة يومية محدودة.',
        ),
        'en': (
            "Observed device data was received for today's window. Open Sedi for a short factual check-in.",
            'Your recent device observations are available. Continue in Sedi for a bounded daily review.',
        ),
    },
    'digest.i9_partial.bodies': {
        'fa': (
            'دادهٔ امروز ناقص است؛ مقایسهٔ کامل ممکن نیست. برای ادامه صدی را باز کن.',
            'پوشش مشاهده\u200cشده برای امروز جزئی است. صدی می\u200cتواند یک چک\u200cاین آرام کمک کند.',
        ),
        'ar': (
            'بيانات اليوم غير مكتملة، لذا المقارنة الكاملة غير متاحة. افتح صدي للمتابعة.',
            'التغطية المرصودة جزئية لليوم. يمكن لصدي المساعدة بتفقد لطيف.',
        ),
        'en': (
            "Today's available data is incomplete, so a full comparison is not available. Open Sedi to continue.",
            'Observed coverage is partial for today. Sedi can help with a gentle check-in.',
        ),
    },
    'digest.i9_stale.bodies': {
        'fa': (
            'دادهٔ مشاهده\u200cشده هست اما از حد انتظار امروز قدیمی\u200cتر است. برای چک\u200cاین کوتاه صدی را باز کن.',
            'آخرین خلاصه\u200cی دستگاه قدیمی\u200cتر از معمول است. هر وقت آماده بودی در صدی ادامه بده.',
        ),
        'ar': (
            'توجد بيانات مرصودة لكنها أقدم مما هو متوقع لليوم. افتح صدي لتفقد قصير.',
            'أحدث ملخص أقدم من المعتاد. تابع في صدي عندما تكون مستعدًا.',
        ),
        'en': (
            'Observed data exists but is older than expected for today. Open Sedi for a short check-in.',
            'The latest device summary is older than usual. Continue in Sedi when ready.',
        ),
    },
    'digest.i8.bodies': {
        'fa': (
            'یه کار از برنامه\u200cات برای امروز مونده. هر وقت آماده بودی، بیا با هم ادامه\u200cاش بدیم.',
            'یکی از قدم\u200cهای برنامه\u200cات منتظرته. من کنارتم؛ هر وقت خواستی شروع کنیم.',
        ),
        'ar': (
            'لديك عنصر خطة نشط لليوم. افتح صدي للمتابعة.',
            'إجراء حالي من خطتك بانتظارك. تابع في صدي عندما تكون مستعدًا.',
        ),
        'en': (
            'You have an active plan item for today. Open Sedi to continue with it.',
            'A current action from your plan is waiting. Continue in Sedi when ready.',
        ),
    },
    'digest.i6_i7.bodies': {
        'fa': (
            'یادم نرفته دنبال چی هستی. بیا امروز یه قدم کوچیک بهش نزدیک\u200cتر بشیم.',
            'یه فکر کوچیک برای امروزت دارم. هر وقت خواستی، بیا با هم ببینیمش.',
        ),
        'ar': (
            'ملاحظة قصيرة عن نمط الحياة أو الهدف جاهزة لتفقد يومي لطيف. افتح صدي للمتابعة.',
            'سياقك اليومي المسموح يقترح متابعة خفيفة. تابع في صدي.',
        ),
        'en': (
            'A short lifestyle or goal note is ready for a gentle daily check-in. Open Sedi to continue.',
            'Your permitted daily context suggests a light follow-up. Continue in Sedi.',
        ),
    },
    'digest.general.bodies': {
        'fa': (
            'صبح بخیر — یک چک\u200cاین روزانهٔ آرام از صدی هر وقت بخواهی آماده است.',
            'صدی برای یک سلام کوتاه روزانه اینجاست. هر وقت خواستی گفتگو را باز کن.',
            'یک لمس آرام برای امروز. هر وقت آماده بودی با صدی ادامه بده.',
        ),
        'ar': (
            'صباح الخير — تفقد يومي لطيف من صدي بانتظارك.',
            'صدي هنا لسلام يومي قصير. افتح المحادثة متى أحببت.',
            'لمسة هادئة واحدة لليوم. تابع مع صدي عندما تكون مستعدًا.',
        ),
        'en': (
            'Good morning — a gentle daily check-in from Sedi is ready when you are.',
            'Sedi is here for a short daily hello. Open chat whenever you like.',
            'One calm touchpoint for today. Continue with Sedi when ready.',
        ),
    },
    'digest.plan_title.morning': {
        'fa': 'برنامه\u200cی امروزت',
        'ar': 'خطتك لليوم',
        'en': 'Your plan for today',
    },
    'digest.plan_title.evening': {
        'fa': 'مرور برنامه\u200cی امروز',
        'ar': 'مراجعة خطة اليوم',
        'en': "Today's plan review",
    },

    # ---- companion -------------------------------------------------------------
    'companion.engagement.pairs': {
        'fa': (
            (
                'سلام از صدی',
                '{p}امروز چطوری؟ دلم می\u200cخواست یه احوالی ازت بپرسم. هر وقت حال داشتی، با هم حرف بزنیم.',
            ),
            (
                'یه سر زدم',
                '{p}فقط اومدم بگم کنارتم. اگه دلت می\u200cخواد، برام تعریف کن امروز چه خبر.',
            ),
            (
                'حالت چطوره؟',
                '{p}حس کردم یه مدتیه ازت خبر ندارم. همه\u200cچیز خوبه؟ من همین\u200cجام.',
            ),
            (
                'صدی کنارته',
                '{p}هر وقت دلت خواست درد و دل کنی یا فقط یکی گوش بده، من اینجام.',
            ),
        ),
        'ar': (
            (
                'تحية من صدي',
                '{p}كيف حالك اليوم؟ أحببت أن أطمئن عليك. لنتحدث معاً.',
            ),
            (
                'مررتُ لأطمئن',
                '{p}أردت فقط أن أقول إني بجانبك. احكِ لي كيف كان يومك.',
            ),
            (
                'كيف حالك؟',
                '{p}شعرتُ أنني لم أسمع منك منذ فترة. هل كل شيء بخير؟ أنا هنا.',
            ),
            (
                'صدي بجانبك',
                '{p}متى أردت أن تفضفض أو تجد من يُصغي، أنا هنا.',
            ),
        ),
        'en': (
            (
                'Hello from Sedi',
                "{p}how is your day going? I wanted to check in on you. Whenever you feel like it, let's talk.",
            ),
            (
                'Just dropping by',
                "{p}I only wanted to say I'm right here with you. Tell me about your day.",
            ),
            (
                'How are you?',
                "{p}it's been a little while since I heard from you. Is everything okay? I'm here.",
            ),
            (
                'Sedi is with you',
                "{p}whenever you want to talk it out, or just have someone listen, I'm here.",
            ),
        ),
    },
    'companion.engagement_low.pairs': {
        'fa': (
            (
                'فکرم پیشته',
                '{p}این روزها شاید کمی سخت می\u200cگذره. بیا درباره\u200cاش حرف بزنیم؛ من گوش می\u200cدم و کنارتم.',
            ),
        ),
        'ar': (
            (
                'أفكر بك',
                '{p}ربما تمرّ عليك أيام ثقيلة. لنتحدث عنها؛ أنا أُصغي وبجانبك.',
            ),
        ),
        'en': (
            (
                'Thinking of you',
                "{p}these days may be a bit heavy. Let's talk about it; I'm listening and I'm with you.",
            ),
        ),
    },
    'companion.engagement_topic.body': {
        'fa': '{p}آخرین بار درباره\u200cی {t} حرف می\u200cزدیم و فکرم پیشت بود. می\u200cخوای همون رو ادامه بدیم، یا یه موضوع دیگه تو ذهنته؟',
        'ar': '{p}آخر مرة تحدثنا عن {t} وكنتُ أفكر بك. هل تحب أن نكمل، أم عندك موضوع آخر؟',
        'en': '{p}last time we talked about {t} and you stayed on my mind. Want to pick it up again, or is something else on your mind?',
    },

    # ---- action ----------------------------------------------------------------
    'action.label.ACK_THANKS': {
        'fa': 'متوجه شدم، ممنون',
        'ar': 'فهمت، شكرًا',
        'en': 'Got it, thanks',
    },
    'action.label.NOT_NOW': {
        'fa': 'الان نیازی نیست',
        'ar': 'ليس الآن',
        'en': 'Not now',
    },
    'action.label.TALK_LATER': {
        'fa': 'بعداً صحبت می\u200cکنیم',
        'ar': 'نتحدث لاحقًا',
        'en': "Let's talk later",
    },
    'action.label.OPEN_CHAT': {
        'fa': 'صحبت کنیم',
        'ar': 'لنتحدث',
        'en': "Let's talk",
    },
    'action.label.like': {
        'fa': 'پسندیدم',
        'ar': 'أعجبني',
        'en': 'Like',
    },
    'action.label.dislike': {
        'fa': 'فعلاً نه',
        'ar': 'ليس الآن',
        'en': 'Not now',
    },
    'action.label.open_chat': {
        'fa': 'صحبت با صدی',
        'ar': 'لنتحدث مع صدي',
        'en': 'Talk to Sedi',
    },
    'action.label.done': {
        'fa': 'آره، انجام شد',
        'ar': 'تم',
        'en': 'Done',
    },
    'action.label.plan_not_done': {
        'fa': 'نشد',
        'ar': 'لم يتم',
        'en': 'Not done',
    },
    'action.label.later': {
        'fa': 'بعداً',
        'ar': 'لاحقًا',
        'en': 'Later',
    },

    # ---- reminder --------------------------------------------------------------
    'reminder.talk_title': {
        'fa': 'صحبت درباره\u200cی {t}',
        'ar': 'الحديث عن {t}',
        'en': 'talk about {t}',
    },
    'reminder.title_default.lab_test': {
        'fa': 'آزمایش خون',
        'ar': 'تحليل الدم',
        'en': 'Lab test',
    },
    'reminder.title_default.doctor_visit': {
        'fa': 'نوبت دکتر',
        'ar': 'موعد الطبيب',
        'en': 'Doctor visit',
    },
    'reminder.title_default.exam': {
        'fa': 'امتحان',
        'ar': 'اختبار',
        'en': 'Exam',
    },
    'reminder.title_default.work_meeting': {
        'fa': 'جلسه',
        'ar': 'اجتماع',
        'en': 'Meeting',
    },
    'reminder.title_default.deadline': {
        'fa': 'مهلت کار',
        'ar': 'موعد التسليم',
        'en': 'Deadline',
    },
    'reminder.title_default.other': {
        'fa': 'یادآوری',
        'ar': 'تذكير',
        'en': 'Reminder',
    },
    'reminder.answer_prefix': {
        'fa': 'یادم بنداز ',
        'ar': 'ذكرني ',
        'en': 'remind me ',
    },

    # ---- recap -----------------------------------------------------------------
    'recap.phrase_in_app.nutrition': {
        'fa': 'برنامه\u200cی غذایی و تغذیه\u200cات',
        'ar': 'تغذيتك وخطتك الغذائية',
        'en': 'your eating and meal plan',
    },
    'recap.phrase_in_app.exercise': {
        'fa': 'ورزش و تحرکت',
        'ar': 'الرياضة والحركة',
        'en': 'exercise and staying active',
    },
    'recap.phrase_in_app.sleep': {
        'fa': 'خوابت',
        'ar': 'نومك',
        'en': 'your sleep',
    },
    'recap.phrase_in_app.work': {
        'fa': 'کار و دغدغه\u200cهات',
        'ar': 'العمل وما يشغلك',
        'en': "work and what's on your plate",
    },
    'recap.phrase_in_app.family': {
        'fa': 'خانواده\u200cات',
        'ar': 'عائلتك',
        'en': 'your family',
    },
    'recap.phrase_in_app.hair': {
        'fa': 'مراقبت از موهات',
        'ar': 'العناية بشعرك',
        'en': 'taking care of your hair',
    },
    'recap.phrase_in_app.skin': {
        'fa': 'مراقبت از پوستت',
        'ar': 'العناية ببشرتك',
        'en': 'taking care of your skin',
    },
    'recap.phrase_in_app.weight': {
        'fa': 'وزن و تناسب اندامت',
        'ar': 'وزنك ولياقتك',
        'en': 'your weight and fitness',
    },
    'recap.phrase_in_app.feelings': {
        'fa': 'حال و روحیه\u200cات',
        'ar': 'مزاجك وحالك',
        'en': "how you've been feeling",
    },
    'recap.phrase_in_app.reminders': {
        'fa': 'یادآورها و اعلان\u200cهات',
        'ar': 'تذكيراتك وإشعاراتك',
        'en': 'your reminders and notifications',
    },
    'recap.phrase_in_app.doctor': {
        'fa': 'پیدا کردن پزشک مناسب برایت',
        'ar': 'إيجاد الطبيب المناسب لك',
        'en': 'finding the right doctor for you',
    },
    'recap.phrase_in_app.medication': {
        'fa': 'داروهایت',
        'ar': 'أدويتك',
        'en': 'your medicines',
    },
    'recap.phrase_in_app.symptoms': {
        'fa': 'حال جسمی‌ات',
        'ar': 'حالتك الجسدية',
        'en': 'how you have been feeling physically',
    },
    'recap.phrase_in_app.tone': {
        'fa': 'لحن و سبک حرف زدنمون',
        'ar': 'أسلوب حديثنا',
        'en': 'how we talk to each other',
    },
    'recap.phrase_in_app.disease_generic': {
        'fa': 'موضوع سلامتت',
        'ar': 'موضوع صحي يهمك',
        'en': 'a health topic of yours',
    },
    'recap.phrase_lock.nutrition': {
        'fa': 'برنامه\u200cی غذایی و تغذیه\u200cات',
        'ar': 'تغذيتك وخطتك الغذائية',
        'en': 'your eating and meal plan',
    },
    'recap.phrase_lock.exercise': {
        'fa': 'ورزش و تحرکت',
        'ar': 'الرياضة والحركة',
        'en': 'exercise and staying active',
    },
    'recap.phrase_lock.sleep': {
        'fa': 'خوابت',
        'ar': 'نومك',
        'en': 'your sleep',
    },
    'recap.phrase_lock.work': {
        'fa': 'کار و دغدغه\u200cهات',
        'ar': 'العمل وما يشغلك',
        'en': "work and what's on your plate",
    },
    'recap.phrase_lock.hair': {
        'fa': 'مراقبت از موهات',
        'ar': 'العناية بشعرك',
        'en': 'taking care of your hair',
    },
    'recap.phrase_lock.skin': {
        'fa': 'مراقبت از پوستت',
        'ar': 'العناية ببشرتك',
        'en': 'taking care of your skin',
    },
    'recap.phrase_lock.reminders': {
        'fa': 'یادآورها و اعلان\u200cهات',
        'ar': 'تذكيراتك وإشعاراتك',
        'en': 'your reminders and notifications',
    },
    'recap.phrase_lock.disease': {
        'fa': 'موضوع سلامتت',
        'ar': 'موضوع صحي يهمك',
        'en': 'a health topic of yours',
    },

    # ---- session ---------------------------------------------------------------
    'session.intro': {
        'fa': 'سلام{name_part}، من صدی هستم، همراه و مشاور سلامت تو. وضعیت جسم و روانت را همراه با گفت‌وگوهایمان با دقت به خاطر می‌سپارم تا توصیه‌های من هر روز به شرایط تو نزدیک‌تر شود؛ برایت برنامه می‌نویسم و تا اجرای آن کنارت می‌مانم. هر چه بیشتر با من در میان بگذاری، دقیق‌تر کنارت خواهم بود. برای شروع بگو دقیقاً چه چیزی را می‌خواهی در سلامتت یا زندگی‌ات تغییر بدهی؟',
        'ar': 'مرحباً{name_part}. أنا صدي، رفيقتك ومستشارتك الصحية. أسجّل حال جسدك ونفسك مع أحاديثنا بدقة وأحفظها في الذاكرة لتقترب نصائحي كل يوم من وضعك؛ وأكتب لك خطة وأبقى بجانبك حتى تنفيذها. وكلما شاركتني أكثر كنت أقرب إليك وأدق. وللبدء، قل لي بالضبط ما الذي تريد تغييره في صحتك أو حياتك؟',
        'en': "Hello{name_part}. I'm Sedi, your health companion and adviser. I carefully keep the state of your body and mind in memory together with our conversations, so my advice grows closer to your situation every day; I write you a plan and stay beside you until it is done. The more you share with me, the more precisely I can be there for you. To begin, tell me exactly what you want to change in your health or your life?",
    },
    'session.openers': {
        'fa': ['{hello} می\u200cخواهم امروز با هم قدم مشخصی برداریم. دقیقاً چه چیزی را می\u200cخواهی در سلامتت یا زندگی\u200cات تغییر بدهی؟', '{hello} امروز بدن و روانت چطور است؟ از همان\u200cجا شروع کنیم.'],
        'ar': ['{hello} أريد أن نخطو اليوم خطوة محددة معاً. ما الذي تريد تغييره بالضبط في صحتك أو حياتك؟', '{hello} كيف حال جسدك ونفسك اليوم؟ لنبدأ من هنا.'],
        'en': ['{hello} I want us to take one concrete step today. What exactly do you want to change in your health or your life?', '{hello} How are your body and mind today? Let us start there.'],
    },

    # ---- inline sites (moved out of function bodies) --------------------
    'reminder.lead.now': {
        'fa': 'الان',
        'ar': 'الآن',
        'en': 'Now',
    },
    'notification.morning.title': {
        'fa': 'صبح بخیر',
        'ar': 'صباح الخير',
        'en': 'Good Morning',
    },
    'notification.morning.cta': {
        'fa': ' روز خوبی داشته باشی.',
        'ar': ' أتمنى لك يوماً جميلاً.',
        'en': ' Have a good day.',
    },
    'notification.health_alert.title': {
        'fa': 'هشدار سلامت',
        'ar': 'تنبيه صحي',
        'en': 'Health Alert',
    },
    'notification.health_alert.unusual': {
        'fa': 'یک قرائت غیرمعمول ثبت شد.',
        'ar': 'تم تسجيل قراءة غير عادية.',
        'en': 'An unusual reading was detected.',
    },
    'notification.health_alert.cta': {
        'fa': 'برای بررسی، صدی رو باز کن.',
        'ar': 'افتح التطبيق للمراجعة.',
        'en': 'Open Sedi to review.',
    },
    'notification.health_alert.emergency': {
        'fa': 'اگر وضعیت جدی است، به پزشک مراجعه کنید.',
        'ar': 'إذا كان الأمر عاجلاً، استشر طبيباً.',
        'en': 'If urgent, seek professional care.',
    },
    'engine.hint.sleep_low': {
        'fa': 'امشب بیشتر استراحت کن',
        'ar': 'احصل على مزيد من الراحة الليلة',
        'en': 'Try to get more rest tonight',
    },
    'engine.hint.sleep_ok': {
        'fa': 'خواب خوبی داشتی',
        'ar': 'كان نومك جيداً',
        'en': 'You had good sleep',
    },
    'engine.hint.water': {
        'fa': 'یادت نره آب بخوری',
        'ar': 'لا تنس شرب الماء',
        'en': 'Remember to drink water',
    },
    'engine.hint.activity': {
        'fa': 'فعالیت خوبی داشتی',
        'ar': 'كان نشاطك جيداً',
        'en': 'You had good activity',
    },
    'engine.title.morning_brief': {
        'fa': 'صبح بخیر',
        'ar': 'صباح الخير',
        'en': 'Good Morning',
    },
    'engine.title.connection_ping': {
        'fa': 'سلام',
        'ar': 'مرحباً',
        'en': 'Hello',
    },
    'engine.title.health_alert': {
        'fa': 'هشدار سلامت',
        'ar': 'تنبيه صحي',
        'en': 'Health Alert',
    },
    'engine.title.device_disconnected': {
        'fa': 'قطع اتصال دستگاه',
        'ar': 'انقطع الاتصال بالجهاز',
        'en': 'Device Disconnected',
    },
    'engine.default_body.health_alert': {
        'fa': 'هشدار سلامت ثبت شد. بهتره وضعیتت رو بررسی کنی.',
        'ar': 'تم اكتشاف تنبيه صحي. يرجى التحقق من قراءاتك.',
        'en': 'Health alert detected. Please review your readings.',
    },
    'engine.default_body.device_disconnected': {
        'fa': 'اتصال دستگاه قطع شده. دوباره وصلش کن.',
        'ar': 'فُقد اتصال الجهاز. يرجى إعادة توصيل جهازك.',
        'en': 'Device connection lost. Please reconnect your device.',
    },
    'engine.default_body.morning_brief': {
        'fa': 'صبح بخیر. روز خوبی داشته باشی.',
        'ar': 'صباح الخير. أتمنى لك يوماً سعيداً.',
        'en': 'Good morning. Have a wonderful day.',
    },
    'engine.default_body.connection_ping': {
        'fa': 'سلام. امیدوارم حالت خوب باشه.',
        'ar': 'مرحباً. أتمنى أن تكون بخير.',
        'en': "Hello. Hope you're doing well.",
    },
    'engine.default_body.companion_ping': {
        'fa': 'سلام، دلم برات تنگ شده. بگو امروز چطوری 🌿',
        'ar': 'مرحباً، كنت أفكر بك. أخبرني كيف يومك 🌿',
        'en': "Hi, I was thinking of you. Tell me how today is going 🌿",
    },
    'recap.aspect.prevention': {
        'fa': 'پیشگیری از {l}',
        'ar': 'الوقاية من {l}',
        'en': 'preventing {l}',
    },
    'recap.aspect.diet': {
        'fa': 'تغذیه\u200cی مناسب برای {l}',
        'ar': 'التغذية المناسبة مع {l}',
        'en': 'eating well with {l}',
    },
    'recap.aspect.exercise': {
        'fa': 'ورزش برای {l}',
        'ar': 'الرياضة مع {l}',
        'en': 'exercise with {l}',
    },
    'recap.aspect.medication': {
        'fa': 'داروهای {l}',
        'ar': 'أدوية {l}',
        'en': 'medication for {l}',
    },
    'recap.aspect.symptoms': {
        'fa': 'علائم {l}',
        'ar': 'أعراض {l}',
        'en': 'the symptoms of {l}',
    },
    'session.continuity': {
        'fa': '{hello} آخرین بار درباره\u200cی {topic} صحبت کردیم. از آن زمان تا امروز در این مورد چه تغییری کرده است؟',
        'ar': '{hello} آخر مرة تحدثنا عن {topic}. ما الذي تغيّر في هذا الأمر منذ ذلك الحين؟',
        'en': '{hello} Last time we talked about {topic}. What has changed on that since then?',
    },
    'session.presence_continuation': {
        'fa': '{prefix}آخرین بار درباره\u200cی {topic} حرف می\u200cزدیم. می\u200cخوای همون رو ادامه بدیم، یا یه موضوع دیگه تو ذهنته؟',
        'ar': '{prefix}آخر مرة تحدثنا عن {topic}. هل تحب أن نكمل، أم عندك موضوع آخر؟',
        'en': '{prefix}last time we talked about {topic}. Want to pick that up again, or is something else on your mind?',
    },

    # ---- event reminder wording --------------------------------------------
    'reminder.lead.tomorrow': {
        'fa': 'فردا',
        'ar': 'غداً',
        'en': 'Tomorrow',
    },
    'reminder.lead.days': {
        'fa': '{n} روز دیگه',
        'ar': 'بعد {n} أيام',
        'en': 'In {n} days',
    },
    'reminder.lead.one_hour': {
        'fa': 'یه ساعت دیگه',
        'ar': 'بعد ساعة',
        'en': 'In 1 hour',
    },
    'reminder.lead.hours': {
        'fa': '{n} ساعت دیگه',
        'ar': 'بعد {n} ساعات',
        'en': 'In {n} hours',
    },
    'reminder.lead.minutes': {
        'fa': '{n} دقیقه دیگه',
        'ar': 'بعد {n} دقيقة',
        'en': 'In {n} minutes',
    },
    'reminder.event.generic': {
        'fa': '{lead} یادآوری تو: «{label}» 🌿',
        'ar': '{lead} تذكيرك: «{label}» 🌿',
        'en': '{lead}: {label} 🌿',
    },
    'reminder.event.generic_nolabel': {
        'fa': '{lead} وقت یادآوری\u200cته 🌿',
        'ar': '{lead} موعد تذكيرك 🌿',
        'en': "{lead} it's time for your reminder 🌿",
    },
    'reminder.event.doctor': {
        'fa': '{lead} وقت نوبت دکترته 🌿',
        'ar': '{lead} موعد زيارة طبيبك 🌿',
        'en': '{lead}: your doctor visit 🌿',
    },
    'reminder.event.lab': {
        'fa': '{lead} وقت آزمایشته 🌿',
        'ar': '{lead} موعد تحليلك 🌿',
        'en': '{lead}: your lab test 🌿',
    },
    'reminder.event.medical': {
        'fa': '{lead} یه برنامه\u200cی پزشکی داری 🌿',
        'ar': '{lead} لديك موعد طبي 🌿',
        'en': '{lead}: you have a medical event 🌿',
    },

    # ---- addressing the user by name ---------------------------------------
    'address.plain': {
        'fa': '{name}، ',
        'ar': '{name}، ',
        'en': '{name}, ',
    },
    'address.followup': {
        'fa': '{name} جان، ',
        'ar': '{name}، ',
        'en': '{name}, ',
    },
    'address.initiative': {
        'fa': '{name} جان، ',
        'ar': '{name}، ',
        'en': '{name}, ',
    },

    # ---- follow-up wording -------------------------------------------------
    'followup.title.brand': {
        'fa': 'صدی',
        'ar': 'صدي',
        'en': 'Sedi',
    },
    'followup.title.post_event': {
        'fa': 'صدی',
        'ar': 'صدي',
        'en': 'Follow-up on your appointment',
    },
    'followup.title.general': {
        'fa': 'صدی',
        'ar': 'صدي',
        'en': 'Continuing our conversation',
    },
    'followup.care_checkin.body': {
        'fa': '{who}دلم خواست حالت رو بپرسم. هر وقت وقت داشتی بیا کمی با هم حرف بزنیم؛ من اینجام.',
        'ar': '{who}أحببت أن أطمئن عليك. تعال نتحدث قليلاً عندما يناسبك؛ أنا هنا.',
        'en': "{who}I wanted to check in on you. Come talk for a bit whenever you have time; I'm here.",
    },

    # ---- companion wording (renderer) --------------------------------------
    'address.title_only': {
        'fa': '{name} جان',
        'ar': 'يا {name}',
        'en': '{name}',
    },
    'address.companion_text': {
        'fa': '{name} جان، ',
        'ar': 'يا {name}، ',
        'en': 'Hey {name}, ',
    },
    'address.companion': {
        'fa': '{name} جان، ',
        'ar': 'يا {name}، ',
        'en': '{name}, ',
    },
    'companion.goals_hint': {
        'fa': 'یادم نرفته دنبال «{goal}» هستی؛ قدم\u200cهای کوچیک هم حساب می\u200cشه.',
        'ar': 'لم أنسَ أنك تسعى إلى «{goal}»؛ الخطوات الصغيرة تُحسب أيضاً.',
        'en': "I haven't forgotten you're working on {goal}; small steps count too.",
    },
    'notification.morning.greeting': {
        'fa': 'صبح بخیر {name}',
        'ar': 'صباح الخير {name}',
        'en': 'Good morning {name}',
    },

    # ---- fallback text (used when no template renders) ---------------------
    'fallback.morning.base': {
        'fa': 'صبح بخیر {name}',
        'ar': 'صباح الخير {name}',
        'en': 'Good morning {name}',
    },
    'fallback.morning.cta': {
        'fa': 'روز خوبی داشته باشی.',
        'ar': 'أتمنى لك يوماً جميلاً.',
        'en': 'Have a wonderful day.',
    },
    'fallback.joiner': {
        'fa': '، ',
        'ar': '، ',
        'en': ', ',
    },
    'fallback.hint.sleep_low': {
        'fa': 'امشب بیشتر استراحت کن',
        'ar': 'احصل على مزيد من الراحة الليلة',
        'en': 'try to get more rest tonight',
    },
    'fallback.hint.sleep_ok': {
        'fa': 'خواب خوبی داشتی',
        'ar': 'كان نومك جيداً',
        'en': 'you had good sleep',
    },
    'fallback.hint.water': {
        'fa': 'یادت نره آب بخوری',
        'ar': 'لا تنس شرب الماء',
        'en': 'remember to drink water',
    },
    'fallback.hint.activity': {
        'fa': 'فعالیت خوبی داشتی',
        'ar': 'كان نشاطك جيداً',
        'en': 'you had good activity',
    },
    'fallback.ping.activity': {
        'fa': 'حالت چطوره؟ یه کم حرکت هم حالت رو بهتر می\u200cکنه؛ بیا با هم برنامه\u200cاش رو بچینیم',
        'ar': 'كيف حالك؟ القليل من الحركة يحسّن مزاجك؛ لنخطط لذلك معاً',
        'en': 'how are you? A little movement can lift your mood; want to plan it together',
    },
    'fallback.ping.plain': {
        'fa': 'امروز چطوری؟ دلم می\u200cخواست یه احوالی ازت بپرسم. هر وقت حال داشتی، با هم حرف بزنیم',
        'ar': 'كيف حالك اليوم؟ أحببت أن أطمئن عليك. لنتحدث معاً',
        'en': "how is your day? I wanted to check in on you. Whenever you feel like it, let's talk",
    },
    'fallback.health.base': {
        'fa': 'سلام {name}، یه نکته\u200cی مهم',
        'ar': 'مرحباً {name}، ملاحظة مهمة',
        'en': 'Hello {name}, an important note',
    },
    'fallback.health.reason.heart_rate_high': {
        'fa': 'ضربان قلبت بالاست',
        'ar': 'نبضك مرتفع',
        'en': 'your heart rate is elevated',
    },
    'fallback.health.reason.heart_rate_low': {
        'fa': 'ضربان قلبت پایینه',
        'ar': 'نبضك منخفض',
        'en': 'your heart rate is low',
    },
    'fallback.health.reason.low_spo2': {
        'fa': 'اکسیژن خونت پایینه',
        'ar': 'الأكسجين في دمك منخفض',
        'en': 'your blood oxygen is low',
    },
    'fallback.health.reason.temperature_high': {
        'fa': 'دمای بدنت بالاست',
        'ar': 'درجة حرارتك مرتفعة',
        'en': 'your temperature is elevated',
    },
    'fallback.health.reason.irregular': {
        'fa': 'یه تغییر در وضعیت سلامتت دیده شده',
        'ar': 'تم ملاحظة تغيير في حالتك الصحية',
        'en': 'a change in your health status was detected',
    },
    'fallback.health.check': {
        'fa': 'بهتره بررسی کنی',
        'ar': 'من الأفضل أن تتحقق',
        'en': 'You should check',
    },
    'fallback.health.check_status': {
        'fa': 'بهتره وضعیت سلامتت رو بررسی کنی',
        'ar': 'من الأفضل أن تتحقق من حالتك الصحية',
        'en': 'you should check your health status',
    },
    'fallback.device.disconnected': {
        'fa': 'سلام {name}، اتصال دستگاه ({device}) قطع شده. وقتی می\u200cتونی دوباره وصلش کن',
        'ar': 'مرحباً {name}، انقطع اتصال الجهاز ({device}). أعد الاتصال عندما تستطيع',
        'en': 'Hello {name}, your device ({device}) has been disconnected. Reconnect when you can',
    },
    'fallback.greeting': {
        'fa': 'سلام {name}، امیدوارم حالت خوب باشه',
        'ar': 'مرحباً {name}، أتمنى أن تكون بخير',
        'en': "Hello {name}, I hope you're doing well",
    },

    # ---- push templates (templates_v1) -------------------------------------
    'template.companion_daily_checkin_v1': {
        'fa': {
            'title': 'سلام از صدی',
            'message': 'امروز چطوری؟ دلم می\u200cخواست یه احوالی ازت بپرسم. هر وقت حال داشتی، با هم حرف بزنیم.',
        },
        'ar': {
            'title': 'تحية من صدي',
            'message': 'كيف حالك اليوم؟ أحببت أن أطمئن عليك. لنتحدث معاً.',
        },
        'en': {
            'title': 'Hello from Sedi',
            'message': "How is your day going? I wanted to check in on you. Whenever you feel like it, let's talk.",
        },
    },
    'template.companion_encourage_move_v1': {
        'fa': {
            'title': 'تحرک',
            'message': 'یه قدم کوچیک بردار؛ بدنت ازت ممنون می\u200cشه. من کنارتم.',
        },
        'ar': {
            'title': 'تحرك قليلاً',
            'message': 'خذ خطوة صغيرة عندما تستطيع.',
        },
        'en': {
            'title': 'Move a little',
            'message': 'Take a small step when you can.',
        },
    },
    'template.companion_breathing_break_v1': {
        'fa': {
            'title': 'وقت نفس',
            'message': 'یه دقیقه نفس عمیق بکش؛ آروم می\u200cشی. 🌬',
        },
        'ar': {
            'title': 'استراحة تنفس',
            'message': 'خذ دقيقة للتنفس بعمق؛ ستشعر بالهدوء. 🌬',
        },
        'en': {
            'title': 'Breathing break',
            'message': "Take a minute to breathe deeply; you'll feel calmer. 🌬",
        },
    },
    'template.health_alert_generic_v1': {
        'fa': {
            'title': 'هشدار سلامت',
            'message': 'یک قرائت غیرمعمول ثبت شد. برای بررسی، صدی رو باز کن.',
        },
        'ar': {
            'title': 'تنبيه صحي',
            'message': 'تم تسجيل قراءة غير معتادة. افتح صدي للمراجعة.',
        },
        'en': {
            'title': 'Health Alert',
            'message': 'An unusual reading was detected. Open Sedi to review.',
        },
    },

    # ---- session openers (a3_session_open) ---------------------------------
    'session.hello': {
        'fa': 'سلام{name_part}.',
        'ar': 'أهلاً{name_part}.',
        'en': 'Hello{name_part}.',
    },
    'session.hello_noname': {
        'fa': 'سلام.',
        'ar': 'أهلاً.',
        'en': 'Hello.',
    },
    'session.name_part': {
        'fa': ' {name}',
        'ar': ' {name}',
        'en': ', {name}',
    },
    'session.presence_checkin': {
        'fa': '{prefix}پیامم رو دیدی؛ می‌خواستم بدونم امروز حالت چطوره. هرچی تو دلته بگو.',
        'ar': '{prefix}رأيتَ رسالتي؛ أردتُ أن أعرف كيف حالك اليوم. قل لي ما في قلبك.',
        'en': '{prefix}you saw my message; I wanted to know how you are today. Tell me whatever is on your heart.',
    },
    'session.presence_checkin_low': {
        'fa': '{prefix}می‌خواستم بیشتر کنارت باشم. امروز چه حالی داری؟ آروم برام تعریف کن.',
        'ar': '{prefix}أردتُ أن أكون إلى جانبك أكثر. كيف تشعر اليوم؟ أخبرني بهدوء.',
        'en': '{prefix}I wanted to be a little closer to you. How are you feeling today? Tell me gently.',
    },
    'session.presence_generic': {
        'fa': '{prefix}حالت چطوره؟ می\u200cتونیم از همون\u200cجا که موندیم ادامه بدیم یا درباره\u200cی یه چیز تازه حرف بزنیم.',
        'ar': '{prefix}كيف حالك؟ يمكننا أن نتابع من حيث توقفنا أو نتحدث عن شيء جديد.',
        'en': '{prefix}how are you? We can pick up where we left off, or talk about something new.',
    },
    'session.daily_digest': {
        'fa': '{prefix}امروز چطوری؟ از حال و خوابت بگو یا از هر چیزی که دوست داری.',
        'ar': '{prefix}كيف حالك اليوم؟ حدثني عن حالك ونومك أو عن أي شيء تحب.',
        'en': "{prefix}How are you today? Tell me about your mood and sleep, or anything you like.",
    },
    'session.digest.general_checkin': {
        'fa': '{prefix}ممنون که اومدی. امروز حال بدن و حال دلت چطور بود؟',
        'ar': '{prefix}شكراً لأنك جئت. كيف كان جسدك وقلبك اليوم؟',
        'en': '{prefix}Thanks for coming. How were your body and your mood today?',
    },
    'session.digest.i8_action': {
        'fa': '{prefix}خوب شد اومدی. برنامه‌ی امروزت رو با هم مرور کنیم؟ بگو کدوم کار انجام شد.',
        'ar': '{prefix}جميل أنك جئت. هل نراجع خطة اليوم معاً؟ أخبرني أي بند أُنجز.',
        'en': "{prefix}Good that you came. Shall we go over today's plan? Tell me which items are done.",
    },
    'session.digest.i6_i7_context': {
        'fa': '{prefix}خوشحالم که اومدی. از همون جایی که صحبتمون مونده ادامه بدیم یا امروز درباره‌ی چیز دیگه‌ای حرف بزنیم؟',
        'ar': '{prefix}سعيدة أنك جئت. نكمل من حيث توقفنا أم نتحدث اليوم عن شيء آخر؟',
        'en': "{prefix}I'm glad you came. Shall we continue where we left off, or talk about something else today?",
    },
    'session.digest.safety': {
        'fa': '{prefix}ممنون که اومدی. الان حالت چطوره؟ من همین‌جا کنارتم.',
        'ar': '{prefix}شكراً لأنك جئت. كيف حالك الآن؟ أنا هنا بجانبك.',
        'en': "{prefix}Thanks for coming. How are you feeling right now? I'm right here with you.",
    },
    'session.digest.i9_observation': {
        'fa': '{prefix}ممنون که اومدی. امروز چه حسی داری و بدنت چطوره؟',
        'ar': '{prefix}شكراً لأنك جئت. كيف تشعر اليوم وكيف جسدك؟',
        'en': '{prefix}Thanks for coming. How do you feel today, and how is your body?',
    },
    'session.origin_generic': {
        'fa': '{prefix}ممنون که از پیام صدی اومدی. می‌خوای همون موضوع رو ادامه بدیم یا درباره‌ی چیز دیگه‌ای حرف بزنیم؟',
        'ar': '{prefix}شكراً لأنك جئت من رسالة صدي. هل نكمل الموضوع نفسه أم نتحدث عن شيء آخر؟',
        'en': '{prefix}Thanks for coming from my message. Shall we continue that topic, or talk about something else?',
    },
    'session.care_checkin': {
        'fa': '{who}خوشحالم که اومدی. دلم می\u200cخواست بدونم این روزها چطوری؛ هرچی تو دلته بگو، من گوش می\u200cدم.',
        'ar': '{who}سعيدة أنك جئت. أردت أن أعرف كيف حالك هذه الأيام؛ قل ما في قلبك، أنا أُصغي.',
        'en': "{who}I'm glad you came. I wanted to know how you've been these days; tell me whatever is on your heart, I'm listening.",
    },

    # ---- reminder confirmation and clarification ---------------------------
    'reminder.lead_text.day_one': {
        'fa': 'یه روز',
        'ar': 'يوم',
        'en': 'a day',
    },
    'reminder.lead_text.days': {
        'fa': '{n} روز',
        'ar': '{n} أيام',
        'en': '{n} days',
    },
    'reminder.lead_text.hour_one': {
        'fa': 'یه ساعت',
        'ar': 'ساعة',
        'en': 'an hour',
    },
    'reminder.lead_text.hours': {
        'fa': '{n} ساعت',
        'ar': '{n} ساعات',
        'en': '{n} hours',
    },
    'reminder.lead_text.minutes': {
        'fa': '{n} دقیقه',
        'ar': '{n} دقيقة',
        'en': '{n} minutes',
    },
    'reminder.confirm.with_lead': {
        'fa': 'حله، «{title}» برای {when} ثبت شد و {lead} قبلش یادت می\u200cندازم 🌿 توی «برنامه\u200cی من» هم می\u200cبینیش.',
        'ar': 'تم، سجّلتُ «{title}» لـ{when} وسأذكّرك قبله بـ{lead} 🌿 وستجده في «جدولي».',
        'en': "Done - “{title}” is set for {when} and I'll remind you {lead} before 🌿 You'll see it in My Schedule.",
    },
    'reminder.when.now': {
        'fa': 'همین الان',
        'ar': 'الآن',
        'en': 'right now',
    },
    'reminder.confirm.at_time_nolabel': {
        'fa': 'انجام شد؛ {when} یادآور را برایت می‌فرستم 🌿 در «برنامه‌ی من» هم می‌بینی.',
        'ar': 'تم؛ أرسل لك التذكير {when} 🌿 وستجده في «جدولي».',
        'en': "Done - I'll send your reminder {when} 🌿 You'll see it in My Schedule.",
    },
    'reminder.confirm.at_time': {
        'fa': 'حله، {when} یادت می\u200cندازم: «{title}» 🌿 توی «برنامه\u200cی من» هم می\u200cبینیش.',
        'ar': 'تم، سأذكّرك {when}: «{title}» 🌿 وستجده في «جدولي».',
        'en': "Done - I'll remind you {when}: “{title}” 🌿 You'll see it in My Schedule.",
    },
    'doc.analysis.lab.head': {
        'fa': '{n} نتیجه‌ی آزمایش خوانده شد و {k} مورد در سند خارج از محدوده علامت خورده است.',
        'ar': 'قُرئت {n} نتيجة تحليل، و{k} منها خارج النطاق في المستند.',
        'en': '{n} test results were read, and {k} are marked out of range in the document.',
    },
    'doc.analysis.lab.none_flagged': {
        'fa': '{n} نتیجه‌ی آزمایش خوانده شد و سند هیچ موردی را خارج از محدوده علامت نزده است.',
        'ar': 'قُرئت {n} نتيجة تحليل ولم يشر المستند إلى أي قيمة خارج النطاق.',
        'en': '{n} test results were read and the document marks none as out of range.',
    },
    'doc.analysis.lab.flag_line': {
        'fa': '• {name}: {value} {unit} ({dir})',
        'ar': '• {name}: {value} {unit} ({dir})',
        'en': '• {name}: {value} {unit} ({dir})',
    },
    'doc.analysis.lab.trend_line': {
        'fa': '• {name}: از {prev} به {cur} {unit} رسیده ({dir} {date})',
        'ar': '• {name}: من {prev} إلى {cur} {unit} ({dir} {date})',
        'en': '• {name}: {prev} → {cur} {unit} ({dir} {date})',
    },
    'doc.analysis.dir.high': {'fa': 'بالا', 'ar': 'مرتفع', 'en': 'high'},
    'doc.analysis.dir.low': {'fa': 'پایین', 'ar': 'منخفض', 'en': 'low'},
    'doc.analysis.trend.up': {'fa': 'بالاتر از', 'ar': 'أعلى من', 'en': 'higher than'},
    'doc.analysis.trend.down': {'fa': 'پایین‌تر از', 'ar': 'أقل من', 'en': 'lower than'},
    'doc.analysis.trend.same': {'fa': 'تقریباً برابر با', 'ar': 'مقارب لـ', 'en': 'about the same as'},
    'doc.analysis.lab.saved_pending': {
        'fa': 'با تأیید تو، این نتیجه‌ها در تصویر کلی‌ات ثبت می‌شود و برنامه‌ی مراقبتت بر پایه‌ی آن‌ها تنظیم می‌شود.',
        'ar': 'بعد تأكيدك تُسجَّل هذه النتائج في صورتك العامة ويُبنى برنامج رعايتك عليها.',
        'en': 'Once you confirm, these results are recorded in your overall picture and your care plan is built on them.',
    },
    'doc.analysis.lab.saved': {
        'fa': 'این نتیجه‌ها در تصویر کلی‌ات ثبت شد و برنامه‌ی مراقبتت بر پایه‌ی آن‌ها تنظیم می‌شود.',
        'ar': 'سُجّلت هذه النتائج في صورتك العامة ويُبنى برنامج رعايتك عليها.',
        'en': 'These results are recorded in your overall picture and your care plan is built on them.',
    },
    'doc.analysis.rx': {
        'fa': 'در نسخه {n} دارو ثبت شده است: {names}.',
        'ar': 'تتضمن الوصفة {n} دواء: {names}.',
        'en': 'The prescription lists {n} medicines: {names}.',
    },
    'doc.analysis.rx.pending': {
        'fa': 'با تأیید تو، این داروها در تصویر کلی‌ات ثبت می‌شود تا پیگیری دارویی‌ات را با هم تنظیم کنیم.',
        'ar': 'بعد تأكيدك تُسجَّل هذه الأدوية في صورتك العامة لنضبط متابعة أدويتك معاً.',
        'en': 'Once you confirm, these medicines are recorded in your overall picture so we can set up your medication follow-up together.',
    },
    'doc.analysis.rx.saved': {
        'fa': 'این داروها در تصویر کلی‌ات ثبت شد؛ برای هر کدام بگو چه ساعتی مصرف می‌شود تا یادآور بگذارم.',
        'ar': 'سُجّلت هذه الأدوية في صورتك العامة؛ أخبرني بوقت كل دواء لأضع لك تذكيراً.',
        'en': 'These medicines are recorded in your overall picture; tell me when you take each one and I will set the reminders.',
    },
    'doc.analysis.next_visit': {
        'fa': 'توی مدرک، نوبت یا پیگیری بعدی روز {date} نوشته شده؛ بعد از تأیید مدرک، در برنامه‌ات ثبتش می‌کنم.',
        'ar': 'ورد في المستند موعد أو متابعة بتاريخ {date}؛ بعد تأكيد المستند أسجّله في جدولك.',
        'en': 'The document mentions the next visit or follow-up on {date}; once you confirm it, I add it to your schedule.',
    },
    'doc.analysis.next_visit.ask': {
        'fa': 'نوبت یا پیگیری بعدی {when} نوشته شده. در برنامه‌ات ثبتش کنم و یک ساعت قبلش یادآوری بفرستم؟',
        'ar': 'ورد موعد أو متابعة في {when}. أسجّله في جدولك وأرسل تذكيراً قبله بساعة؟',
        'en': 'The next visit or follow-up is on {when}. Shall I add it to your schedule with a reminder an hour before?',
    },
    'doc.analysis.next_visit.ask_noremind': {
        'fa': 'نوبت یا پیگیری بعدی {when} نوشته شده. در برنامه‌ات ثبتش کنم؟',
        'ar': 'ورد موعد أو متابعة في {when}. أسجّله في جدولك؟',
        'en': 'The next visit or follow-up is on {when}. Shall I add it to your schedule?',
    },
    'doc.analysis.next_visit.ask_notime': {
        'fa': 'نوبت یا پیگیری بعدی روز {date} نوشته شده، اما ساعتش را ندیدم. ساعت چند است؟ با همان ساعت در برنامه‌ات ثبتش می‌کنم.',
        'ar': 'ورد موعد أو متابعة بتاريخ {date} لكن الساعة غير مكتوبة. في أي ساعة؟ أسجّله في جدولك بالساعة التي تذكرها.',
        'en': 'The next visit or follow-up is on {date}, but the time is not written. What time is it? I add it to your schedule with that time.',
    },
    'doc.analysis.instructions': {
        'fa': 'دستورهای چاپ‌شده در مدرک: {items}.',
        'ar': 'التعليمات المكتوبة في المستند: {items}.',
        'en': 'Instructions printed on the document: {items}.',
    },
    'doc.next_visit.title': {
        'fa': 'نوبت پزشک',
        'ar': 'موعد الطبيب',
        'en': 'Doctor visit',
    },
    'previsit.head': {
        'fa': 'پیش از ویزیت، اینها را همراه ببر:',
        'ar': 'قبل الزيارة، خذ معك:',
        'en': 'Before the visit, bring:',
    },
    'previsit.bring.labs': {
        'fa': 'آخرین نتایج آزمایش‌هایت',
        'ar': 'آخر نتائج تحاليلك',
        'en': 'your latest lab results',
    },
    'previsit.bring.meds': {
        'fa': 'داروهایت (یا فهرستشان): {names}',
        'ar': 'أدويتك (أو قائمتها): {names}',
        'en': 'your medicines (or their list): {names}',
    },
    'previsit.bring.generic': {
        'fa': 'نسخه و گزارش‌های ویزیت‌های قبلی',
        'ar': 'الوصفات وتقارير الزيارات السابقة',
        'en': 'previous prescriptions and visit reports',
    },
    'previsit.say': {
        'fa': 'به پزشک بگو:',
        'ar': 'أخبر الطبيب:',
        'en': 'Tell the doctor:',
    },
    'previsit.ask.change': {
        'fa': 'از ویزیت قبلی تا حالا چه چیزی در بدن یا حالت عوض شده است',
        'ar': 'ما الذي تغيّر في جسمك أو حالتك منذ الزيارة السابقة',
        'en': 'what has changed in your body or mood since the last visit',
    },
    'previsit.ask.meds': {
        'fa': 'داروها را چطور مصرف می‌کنی و آیا عارضه‌ای دیده‌ای',
        'ar': 'كيف تتناول أدويتك وهل لاحظت أعراضاً جانبية',
        'en': 'how you take your medicines and whether you noticed side effects',
    },
    'previsit.ask.questions': {
        'fa': 'سؤال‌هایی را که داری از قبل بنویس تا در مطب فراموش نشود',
        'ar': 'اكتب أسئلتك مسبقاً حتى لا تنساها في العيادة',
        'en': 'write your questions down beforehand so none is forgotten',
    },
    'doc.analysis.other': {
        'fa': 'مدرک خوانده شد. با تأیید تو در تصویر کلی‌ات ثبت می‌شود.',
        'ar': 'قُرئ المستند. بعد تأكيدك يُسجَّل في صورتك العامة.',
        'en': 'The document was read. Once you confirm, it is recorded in your overall picture.',
    },
    'doc.analysis.other.saved': {
        'fa': 'مدرک در تصویر کلی‌ات ثبت شد.',
        'ar': 'سُجّل المستند في صورتك العامة.',
        'en': 'The document is recorded in your overall picture.',
    },
    # R-089 (D-381): finding a doctor / lab never ends in «I cannot help».
    # ---- safety: country-specific help lines (F1, D-402). The I4 templates stay country-neutral; these lines are added by
    # ---- services/intelligence/emergency_lines.py only for a region whose numbers are verified.
    'safety.lines.self_harm': {
        'fa': 'اگر همین الان در خطر هستی، شماره‌ی اورژانس {emergency} و اورژانس اجتماعی {social} (رایگان و شبانه‌روزی) در دسترس است.',
        'ar': 'إذا كنت في خطر الآن، فرقم الطوارئ {emergency} وخط الطوارئ الاجتماعية {social} (مجاني وعلى مدار الساعة) متاحان.',
        'en': 'If you are in danger right now, the emergency number is {emergency} and the free 24-hour social emergency line is {social}.',
    },
    'safety.lines.medical': {
        'fa': 'شماره‌ی اورژانس {emergency} است.',
        'ar': 'رقم الطوارئ هو {emergency}.',
        'en': 'The emergency number is {emergency}.',
    },
    # ---- care navigation: completed from memory (R-114 / R-115, D-485)
    'care_nav.memory.place_used': {
        'fa': 'بر اساس محله‌ای که قبلاً گفته بودی ({place}) جست‌وجو کردم؛ اگر عوض شده، بگو.',
        'ar': 'بحثت بحسب المنطقة التي ذكرتها سابقاً ({place})؛ إن تغيّرت، أخبرني.',
        'en': 'I searched in the area you mentioned earlier ({place}); tell me if that has changed.',
    },
    'care_nav.memory.place_default': {
        'fa': 'چون شهر برایت مهم نبود، از {city} شروع کردم.',
        'ar': 'بما أن المدينة لا تهمّك، بدأت من {city}.',
        'en': 'Since the city does not matter to you, I started from {city}.',
    },
    'care_nav.memory.other_issue': {
        'fa': 'برای «{issue}» هم متخصص {specialty} مناسب است؛ بعد از این یکی سراغ آن می‌رویم.',
        'ar': 'بالنسبة إلى «{issue}» يناسبك أيضاً طبيب {specialty}؛ ننتقل إليه بعد هذا.',
        'en': 'For “{issue}” a {specialty} specialist fits too; we will take that one next.',
    },
    # ---- care navigation: the reason first (J3-c, D-410)
    'care_nav.ask_reason': {
        'fa': 'برای چه مشکل یا نیازی دنبال دکتر می‌گردی؟ اگر نوع تخصص را می‌دانی همان را بگو؛ اگر نه، فقط بگو چه چیزی آزارت می‌دهد تا دقیق‌ترین گزینه را پیدا کنم.',
        'ar': 'ما المشكلة أو الحاجة التي تبحث عن طبيب من أجلها؟ إن كنت تعرف التخصص فاذكره، وإن لم تكن تعرفه فقل لي ما الذي يزعجك لأجد لك الخيار الأنسب.',
        'en': 'What is the problem or need you are looking for a doctor for? If you know the specialty, name it; if not, tell me what is bothering you and I will find the right fit.',
    },
    'care_nav.urgent_note': {
        'fa': 'با توجه به آنچه گفتی، بهتر است همین یکی دو روز آینده توسط پزشک دیده شوی.',
        'ar': 'بناءً على ما ذكرته، من الأفضل أن يراك طبيب خلال اليوم أو اليومين القادمين.',
        'en': 'Based on what you told me, it is best that a doctor sees you within the next day or two.',
    },
    # ---- care navigation: facts confirmed against the provider's own page (J3-b, D-407)
    'care_nav.hit.phone_unverified': {  # R-122: the number as the page publishes it, no doubt in front of it
        'fa': 'تلفن: {phone}',
        'ar': 'الهاتف: {phone}',
        'en': 'phone: {phone}',
    },
    'care_nav.hit.days_service': {
        'fa': 'روزهای کاری طبق صفحه: {days}',
        'ar': 'أيام العمل حسب الصفحة: {days}',
        'en': 'open days on the page: {days}',
    },
    'care_nav.hit.days': {
        'fa': 'روزهای ویزیت طبق صفحه: {days}',
        'ar': 'أيام الزيارة حسب الصفحة: {days}',
        'en': 'visit days per the page: {days}',
    },
    'care_nav.hit.next_turn': {
        'fa': 'نزدیک‌ترین نوبت طبق صفحه: {when}',
        'ar': 'أقرب موعد حسب الصفحة: {when}',
        'en': 'next available slot per the page: {when}',
    },
    'care_nav.hit.rating': {
        'fa': 'امتیاز {avg} از ۵ ({count} نظر)',
        'ar': 'التقييم {avg} من 5 ({count} رأي)',
        'en': 'rating {avg} of 5 ({count} reviews)',
    },
    'care_nav.hit.checked': {
        'fa': 'بررسی صفحه: {date}',
        'ar': 'تاريخ فحص الصفحة: {date}',
        'en': 'page checked: {date}',
    },
    'care_nav.hit.why': {
        'fa': 'چرا این گزینه: {reasons}',
        'ar': 'لماذا هذا الخيار: {reasons}',
        'en': 'why this one: {reasons}',
    },
    'care_nav.why.spec': {
        'fa': 'تخصصش با درخواستت می‌خواند',
        'ar': 'تخصصه يطابق طلبك',
        'en': 'its specialty matches your request',
    },
    'care_nav.why.area': {
        'fa': 'در محله‌ی مورد نظرت است',
        'ar': 'في الحي الذي ذكرته',
        'en': 'it is in the area you named',
    },
    'care_nav.why.rating': {
        'fa': 'بیماران امتیاز بالایی داده‌اند',
        'ar': 'المرضى قيّموه تقييماً عالياً',
        'en': 'patients rate it highly',
    },
    'care_nav.why.open24': {
        'fa': 'شبانه‌روزی است',
        'ar': 'يعمل على مدار الساعة',
        'en': 'it is open 24 hours',
    },
    'care_nav.why.page_checked': {
        'fa': 'شماره یا آدرسش را روی صفحه‌ی خودش دیدم',
        'ar': 'رأيت رقمه أو عنوانه في صفحته',
        'en': 'I saw its number or address on its own page',
    },
    'care_nav.nearest_found': {
        'fa': 'نزدیک «{found}»، که نزدیک‌ترین منطقه به «{where}» است، این گزینه‌ها را پیدا کردم:',
        'ar': 'قرب «{found}»، أقرب منطقة إلى «{where}»، وجدت هذه الخيارات:',
        'en': 'Near “{found}”, the nearest area to “{where}”, I found these options:',
    },
    'care_nav.links.below': {
        'fa': 'لینک صفحهٔ هر مورد را زیر همین پیام گذاشتم؛ با لمس آن، سایت اصلی باز می‌شود.',
        'ar': 'وضعتُ رابط صفحة كل نتيجة تحت هذه الرسالة؛ بلمسه يُفتح الموقع الأصلي.',
        'en': 'I put the link to each result below this message; tap it to open the original site.',
    },
    'care_nav.next.intro': {
        'fa': 'این‌ها پزشکان بعدی هستند و هیچ‌کدام در فهرست قبلی نبودند.',
        'ar': 'هؤلاء هم الأطباء التاليون، ولم يكن أي منهم في القائمة السابقة.',
        'en': 'These are the next doctors, none of them from the previous list.',
    },
    'care_nav.again.intro': {
        'fa': 'این همان پزشکانی است که معرفی کردم:',
        'ar': 'هؤلاء هم الأطباء أنفسهم الذين عرّفتك بهم:',
        'en': 'These are the same doctors I introduced:',
    },
    'care_nav.again.not_yet': {
        'fa': 'اشکالی ندارد؛ این همان پزشکانی است که معرفی کردم:',
        'ar': 'لا بأس؛ هؤلاء هم الأطباء أنفسهم الذين عرّفتك بهم:',
        'en': 'That is fine; these are the doctors I introduced:',
    },
    'care_nav.booking.encourage': {
        'fa': 'با یکی از پزشکانی که معرفی کردم تماس بگیر و وقت ویزیت را با من هماهنگ کن. اگر هیچ‌کدام مناسب نبود، بگو تا پنج پزشک بعدی را بیاورم.',
        'ar': 'اتصل بأحد الأطباء الذين عرّفتك بهم ونسّق موعد الزيارة معي. وإذا لم يناسبك أي منهم فقل لي لأحضر الخمسة التالين.',
        'en': 'Call one of the doctors I introduced and plan the visit with me. If none of them suits you, say so and I will bring the next five.',
    },
    'care_nav.again.close': {
        'fa': 'با هر کدام تماس گرفتی یا وقت گرفتی، به من بگو. اگر هیچ‌کدام مناسب نبود، بگو تا پنج پزشک بعدی را بیاورم.',
        'ar': 'إذا اتصلت بأحدهم أو حجزت موعداً فأخبرني. وإذا لم يناسبك أي منهم فقل لي لأحضر لك الأطباء الخمسة التاليين.',
        'en': 'Tell me when you call one of them or book a visit. If none of them suits you, say so and I will bring the next five doctors.',
    },
    'care_nav.no_access.redirect': {
        'fa': 'جست‌وجو را خودم در سایت‌های نوبت‌دهی انجام می‌دهم. بنویس «پنج پزشک بعدی» تا پزشکان تازه را بیاورم، یا «دوباره معرفی کن» تا همان فهرست را ببینی.',
        'ar': 'أنا أبحث بنفسي في مواقع حجز المواعيد. اكتب «الخمسة التالية» لأحضر أطباء جدداً، أو «أعد القائمة» لترى القائمة نفسها.',
        'en': 'I search the booking sites myself. Write «next five doctors» and I will bring new ones, or «send the list again» to see the same list.',
    },
    'care_nav.next.none': {
        'fa': 'در همان فهرست‌ها پزشک دیگری با این مشخصات نمانده است. نام شهر یا محلهٔ نزدیک را بگو تا همان‌جا بگردم.',
        'ar': 'لم يبقَ في هذه القوائم طبيب آخر بهذه المواصفات. اذكر اسم مدينة أو حي قريب وسأبحث هناك.',
        'en': 'No other doctor with these details is left in those lists. Tell me a nearby city or neighbourhood and I will search there.',
    },
    'care_nav.distance': {
        'fa': 'حدود {km} کیلومتر تا {area}.',
        'ar': 'حوالي {km} كم من {area}.',
        'en': 'About {km} km from {area}.',
    },
    'care_nav.distance_home': {
        'fa': 'حدود {km} کیلومتر تا محل سکونتت.',
        'ar': 'حوالي {km} كم من مكان سكنك.',
        'en': 'About {km} km from where you live.',
    },
    'care_nav.distance_lt1': {
        'fa': 'کمتر از یک کیلومتر تا {area}.',
        'ar': 'أقل من كيلومتر واحد من {area}.',
        'en': 'Less than a kilometre from {area}.',
    },
    'care_nav.distance_lt1_home': {
        'fa': 'کمتر از یک کیلومتر تا محل سکونتت.',
        'ar': 'أقل من كيلومتر واحد من مكان سكنك.',
        'en': 'Less than a kilometre from where you live.',
    },
    # R-131 am.1 (Javad 2026-12-04): no confirmed home point -> ask the user to save it in the profile; after it is saved Sedi runs the precise search
    'places.ask_home': {
        'fa': 'برای اینکه فاصله‌ها را دقیق از خانهٔ تو حساب کنم، در پروفایل، بخش «مکان‌های من»، موقعیت خانه‌ات را ثبت و تأیید کن. بعد از ثبت، همین جست‌وجو را دقیق انجام می‌دهم.',
        'ar': 'لأحسب لك المسافات بدقة من بيتك، سجّل موقع بيتك وأكّده في الملف الشخصي، قسم «أماكني». بعد الحفظ أُجري البحث نفسه بدقة.',
        'en': 'To measure the distances precisely from your home, save and confirm your home location in Profile, under "My places". Once it is saved, I will run this same search precisely.',
    },
    'places.resumed': {
        'fa': 'موقعیت خانه‌ات ثبت شد و این جست‌وجوی دقیق از خانهٔ توست.',
        'ar': 'تم حفظ موقع بيتك، وهذا بحث دقيق انطلاقاً من بيتك.',
        'en': 'Your home location is saved, and this is the precise search from your home.',
    },
    'places.resume_request': {
        'fa': 'یک فیزیوتراپی خوب معرفی کن',
        'ar': 'عرّفني على أخصائي علاج طبيعي جيد',
        'en': 'Introduce a good physiotherapist',
    },
    'care_nav.worth_far': {
        'fa': 'از محله‌ات دورتر است، ولی با امتیاز {rating} از {count} نظر بیماران، ارزش ویزیت دارد.',
        'ar': 'أبعد عن حيّك، لكنه يستحق الزيارة بتقييم {rating} من {count} رأياً للمرضى.',
        'en': 'Farther from your neighbourhood, but worth the visit: rated {rating} by {count} patients.',
    },
    'health_research.link.read': {
        'fa': 'مطالعهٔ این مطلب در {site}',
        'ar': 'قراءة هذا المقال في {site}',
        'en': 'Read this article on {site}',
    },
    'care_nav.links.open_on': {
        'fa': 'صفحه‌ی پزشک در {site}',
        'ar': 'صفحة الطبيب في {site}',
        'en': 'Doctor page on {site}',
    },
    'journey.care.personal.lead': {
        'fa': 'تا رسیدن به پزشک، با توجه به چیزهایی که برایم گفتی:',
        'ar': 'حتى موعد الطبيب، وبحسب ما أخبرتني به:',
        'en': 'Until you see the doctor, based on what you told me:',
    },
    'journey.care.emergency.chest': {
        'fa': 'اگر درد شدید شد یا تنگی نفس، عرق سرد یا درد به دست و فک آمد، فوراً به اورژانس برو یا ۱۱۵ را بگیر.',
        'ar': 'إذا اشتد الألم أو ظهر ضيق نفس أو عرق بارد أو امتد الألم إلى الذراع والفك، اذهب فوراً إلى الطوارئ أو اتصل بالإسعاف.',
        'en': 'If the pain gets severe, or you get short of breath, a cold sweat or pain spreading to the arm or jaw, go to the emergency room at once or call emergency services.',
    },
    'journey.care.emergency.generic': {
        'fa': 'اگر حالت ناگهان بدتر شد، فوراً به اورژانس برو یا ۱۱۵ را بگیر.',
        'ar': 'إذا ساءت حالتك فجأة، اذهب فوراً إلى الطوارئ أو اتصل بالإسعاف.',
        'en': 'If you suddenly feel worse, go to the emergency room at once or call emergency services.',
    },
    'care_nav.links.search_on': {
        'fa': 'جست‌وجو در {site}',
        'ar': 'البحث في {site}',
        'en': 'Search on {site}',
    },
    'care_nav.nearest_chain': {
        'fa': 'در {tried} پزشک مناسبی پیدا نکردم؛ نزدیک «{found}» این گزینه‌ها را پیدا کردم:',
        'ar': 'لم أجد طبيباً مناسباً في {tried}؛ وجدت هذه الخيارات قرب «{found}»:',
        'en': 'I found no suitable doctor in {tried}; near “{found}” I found these options:',
    },
    'care_nav.ask_place': {
        'fa': '{place} را می‌گویی؟',
        'ar': 'هل تقصد {place}؟',
        'en': 'Do you mean {place}?',
    },
    'care_nav.markers.place': {
        'fa': ('یا جای دیگری', 'را می‌گویی', 'در کدام شهر و محله'),
        'ar': ('أم مكاناً آخر', 'هل تقصد', 'في أي مدينة وحي'),
        'en': ('or somewhere else', 'do you mean', 'which city and neighbourhood'),
    },
    'care_nav.ask_place_missing': {
        'fa': 'در کدام شهر و محله دنبال پزشک هستی؟',
        'ar': 'في أي مدينة وحي تبحث عن الطبيب؟',
        'en': 'Which city and neighbourhood should I search in?',
    },
    'care_nav.intro.head': {
        'fa': 'این پزشکان را برایت پیدا کردم:',
        'ar': 'وجدتُ لك هؤلاء الأطباء:',
        'en': 'I found these doctors for you:',
    },
    'care_nav.intro.head_verified': {
        'fa': 'با بررسی سایت‌های معتبر، این پزشکان تأییدشده را بر اساس نظر کاربران همان سایت‌ها برایت پیدا کردم:',
        'ar': 'بعد مراجعة مواقع موثوقة، وجدتُ لك هؤلاء الأطباء الموثّقين بحسب آراء مستخدمي تلك المواقع:',
        'en': 'After checking credible booking sites, I found these verified doctors for you based on the reviews of their users:',
    },
    'care_nav.intro.close': {
        'fa': 'تماس بگیر و وقت ویزیتت را با من هماهنگ کن و مرا در جریان قرار بده. بعد از ویزیت هم صحبت‌های پزشک و داروها یا آزمایش‌هایی را که برایت می‌نویسد به من بگو تا من هم بررسی کنم.',
        'ar': 'اتصل ونسّق موعد زيارتك معي وأبقني على اطلاع. وبعد الزيارة أخبرني بما قاله الطبيب وبالأدوية أو التحاليل التي يطلبها لأراجعها أنا أيضاً.',
        'en': 'Call, coordinate your visit time with me and keep me informed. After the visit, tell me what the doctor said and the medicines or tests prescribed, so I can review them too.',
    },
    'care_nav.ask_place_city': {
        'fa': '«{area}» در کدام شهر است؟',
        'ar': 'في أي مدينة يقع «{area}»؟',
        'en': 'Which city is “{area}” in?',
    },
    'care_nav.markers.place_city': {
        'fa': ('در کدام شهر است',),
        'ar': ('في أي مدينة يقع',),
        'en': ('which city is',),
    },
    'care_nav.ask_location': {
        'fa': 'برای اینکه پزشک یا مرکز نزدیک تو را پیدا کنم، در کدام شهر و چه محله‌ای هستی؟ مثلاً «تهران، نارمک».',
        'ar': 'لأجد لك طبيباً أو مركزاً قريباً، في أي مدينة وأي حيّ أنت؟ مثلاً «طهران، نارمك».',
        'en': 'To find a doctor or centre near you, which city and neighbourhood are you in? For example “Tehran, Narmak”.',
    },
    'care_nav.no_result.links': {
        'fa': 'در جست‌وجوی همین حالا، {what} با نشانی تأییدشده در {where} پیدا نشد. فهرست کامل و به‌روز را در این صفحه‌ها می‌بینی:\n{links}\nکدام خیابان یا محله‌ی نزدیک‌تر برایت مناسب‌تر است تا دقیق‌تر بگردم؟',
        'ar': 'في البحث الآن لم أجد {what} بعنوان مؤكَّد في {where}. القائمة الكاملة والمحدَّثة في هذه الصفحات:\n{links}\nأي شارع أو حيّ قريب يناسبك أكثر لأبحث بدقة أكبر؟',
        'en': 'In this search I found no {what} with a verified address in {where}. The full, up-to-date listings are on these pages:\n{links}\nWhich nearby street or neighbourhood suits you better, so I can search more precisely?',
    },
    'care_nav.no_result.generic': {
        'fa': 'برای پیدا کردن پزشک یا مرکز مناسب، شهر، محله و تخصص مورد نظرت را بگو؛ در سایت‌های نوبت‌دهی و فهرست‌های پزشکی برایت جست‌وجو می‌کنم و هیچ نامی را از خودم نمی‌سازم.',
        'ar': 'لأجد لك طبيباً أو مركزاً مناسباً، أخبرني بالمدينة والحيّ والتخصص؛ سأبحث في مواقع الحجز والقوائم الطبية ولن أختلق أي اسم.',
        'en': 'To find the right doctor or centre, tell me the city, neighbourhood and specialty; I will search the booking sites and medical listings and only share verified names, never invented ones.',
    },
    # R-088 / R-091 (D-382..D-384): a pill reminder asked in chat goes to the medication owner and asks WHICH pill.
    'medication.chat.provisional_name': {
        'fa': 'قرص (نام ثبت نشده)',
        'ar': 'دواء (الاسم غير مسجّل)',
        'en': 'Pill (name not recorded)',
    },
    'medication.chat.confirm_unnamed': {
        'fa': 'ثبت شد: {when} برای مصرف قرصت یادت می‌اندازم. کدام قرص را می‌خوری؟ اسمش را همان‌طور که روی جعبه نوشته بنویس؛ اگر مطمئن نیستی، عکس جعبه یا نسخه را بفرست تا دقیق ثبت کنم.',
        'ar': 'تم التسجيل: سأذكّرك {when} بتناول دوائك. أي دواء تتناول؟ اكتب اسمه كما هو على العلبة؛ وإن لم تكن متأكداً فأرسل صورة العلبة أو الوصفة لأسجّله بدقة.',
        'en': 'Done: I will remind you {when} to take your pill. Which pill is it? Write the name exactly as it appears on the box; if you are not sure, send a photo of the box or the prescription so I record it precisely.',
    },
    'medication.chat.confirm_named': {
        'fa': 'ثبت شد: {when} برای «{name}» یادت می‌اندازم. اسم دقیق روی جعبه همین است؟ اگر فرق دارد بنویس، یا عکس جعبه یا نسخه را بفرست تا دقیق ثبت کنم.',
        'ar': 'تم التسجيل: سأذكّرك {when} بـ«{name}». هل هذا هو الاسم الدقيق على العلبة؟ إن كان مختلفاً فاكتبه، أو أرسل صورة العلبة أو الوصفة لأسجّله بدقة.',
        'en': 'Done: I will remind you {when} about “{name}”. Is that the exact name on the box? If it differs, write it, or send a photo of the box or the prescription so I record it precisely.',
    },
    'medication.chat.q.ask_name': {
        'fa': 'برای اینکه ساعت را درست و هماهنگ با وضعیتت تنظیم کنم، اول بگو کدام دارو را مصرف می‌کنی؟ اسمش را همان‌طور که روی جعبه نوشته بنویس؛ اگر مطمئن نیستی، عکس جعبه یا نسخه را بفرست.',
        'ar': 'لأضبط الوقت بدقة وبما يناسب وضعك، أخبرني أولاً: أي دواء تتناول؟ اكتب اسمه كما هو على العلبة؛ وإن لم تكن متأكداً فأرسل صورة العلبة أو الوصفة.',
        'en': 'To set the time correctly and in harmony with your situation, which medicine do you take? Write its name exactly as on the box; if you are not sure, send a photo of the box or the prescription.',
    },
    'medication.chat.q.confirm_name': {
        'fa': '«{name}» را یادداشت کردم؛ برای اینکه ساعت را درست تنظیم کنم، اسم دقیق روی جعبه همین است؟ اگر فرق دارد بنویس، یا عکس جعبه یا نسخه را بفرست.',
        'ar': 'دوّنت «{name}»؛ ولأضبط الوقت بدقة، هل هذا هو الاسم الدقيق على العلبة؟ إن كان مختلفاً فاكتبه، أو أرسل صورة العلبة أو الوصفة.',
        'en': 'I noted “{name}”; to set the time correctly, is that the exact name on the box? If it differs, write it, or send a photo of the box or the prescription.',
    },
    'medication.chat.q.ask_reason': {
        'fa': '«{name}» را ثبت کردم. برای چه موضوعی مصرفش می‌کنی؟ هر چه درباره‌ی وضعیتت مهم است بگو تا ساعت و مراقبت‌هایش را هماهنگ با تو تنظیم کنم.',
        'ar': 'سجّلت «{name}». لأي سبب تتناوله؟ أخبرني بما يهم في وضعك لأضبط الوقت والرعاية بما يناسبك.',
        'en': 'I recorded “{name}”. What do you take it for? Tell me what matters about your situation so I can set the time and the care around it in harmony with you.',
    },
    'medication.chat.markers.ask_name': {
        'fa': ('کدام دارو را مصرف می‌کنی',),
        'ar': ('أي دواء تتناول',),
        'en': ('which medicine do you take',),
    },
    'medication.chat.markers.confirm_name': {
        'fa': ('اسم دقیق روی جعبه همین است',),
        'ar': ('هل هذا هو الاسم الدقيق',),
        'en': ('is that the exact name on the box',),
    },
    'medication.chat.markers.ask_reason': {
        'fa': ('برای چه موضوعی مصرفش می‌کنی',),
        'ar': ('لأي سبب تتناوله',),
        'en': ('what do you take it for',),
    },
    'medication.chat.brief.line': {
        'fa': '«{name}»: {summary} (منبع: {sources}؛ {date}).',
        'ar': '«{name}»: {summary} (المصدر: {sources}؛ {date}).',
        'en': '“{name}”: {summary} (sources: {sources}; {date}).',
    },
    'medication.chat.brief.single': {
        'fa': '«{name}»: {summary} (طبق {sources}؛ {date}).',
        'ar': '«{name}»: {summary} (وفق {sources}؛ {date}).',
        'en': '“{name}”: {summary} (according to {sources}; {date}).',
    },
    'medication.chat.q.ask_reason_after_brief': {
        'fa': 'در کنار این دارو، مراقبت و پیشگیری و پیگیری موضوعش را هم با تو جلو می‌برم و همراهت هستم. برای چه موضوعی مصرفش می‌کنی؟ هر چه درباره‌ی وضعیتت مهم است بگو تا ساعت و مراقبت‌هایش را هماهنگ با تو تنظیم کنم.',
        'ar': 'وبجانب هذا الدواء سأتابع معك الرعاية والوقاية ومتابعة موضوعه وأكون معك. لأي سبب تتناوله؟ أخبرني بما يهم في وضعك لأضبط الوقت والرعاية بما يناسبك.',
        'en': 'Alongside this medicine I will go through care, prevention and follow-up of its subject with you, and I am with you. What do you take it for? Tell me what matters about your situation so I can set the time and the care around it in harmony with you.',
    },
    'medication.chat.q.unrecognised': {
        'fa': '«{name}» را با اطمینان نشناختم. اسم دقیق روی جعبه همین است؟ اگر فرق دارد بنویس، یا عکس جعبه یا نسخه را بفرست.',
        'ar': 'لم أتعرف بثقة على «{name}». هل هذا هو الاسم الدقيق على العلبة؟ إن كان مختلفاً فاكتبه، أو أرسل صورة العلبة أو الوصفة.',
        'en': 'I could not recognise “{name}” with confidence. Is that the exact name on the box? If it differs, write it, or send a photo of the box or the prescription.',
    },
    'medication.chat.markers.unrecognised': {
        'fa': ('را با اطمینان نشناختم',),
        'ar': ('لم أتعرف بثقة',),
        'en': ('could not recognise',),
    },
    'medication.chat.created.after_reason': {
        'fa': 'ثبت شد: ساعت {time} برای «{name}» یادت می‌اندازم. موضوعت را در نظر گرفتم و در کنار این دارو، مراقبت و پیشگیری و پیگیری‌اش را با هم جلو می‌بریم تا مشکل برطرف شود؛ من همراهتم. اگر ساعت دیگری با روزت هماهنگ‌تر است، بگو تا عوضش کنم.',
        'ar': 'تم التسجيل: سأذكّرك الساعة {time} بـ«{name}». أخذت وضعك في الاعتبار، وبجانب هذا الدواء سنتابع معاً الرعاية والوقاية والمتابعة حتى تُحَلّ المشكلة؛ أنا معك. وإن كان وقت آخر يناسب يومك أكثر فأخبرني لأغيّره.',
        'en': 'Done: I will remind you at {time} about “{name}”. I have your situation in mind, and alongside this medicine we will go through care, prevention and follow-up together until the matter is resolved; I am with you. If another time fits your day better, tell me and I will change it.',
    },
    'medication.chat.created.after_reason_unnamed': {
        'fa': 'ثبت شد: ساعت {time} برای مصرف دارویت یادت می‌اندازم. موضوعت را در نظر گرفتم و در کنار این دارو، مراقبت و پیشگیری و پیگیری‌اش را با هم جلو می‌بریم؛ من همراهتم. اگر ساعت دیگری با روزت هماهنگ‌تر است، بگو تا عوضش کنم.',
        'ar': 'تم التسجيل: سأذكّرك الساعة {time} بتناول دوائك. أخذت وضعك في الاعتبار وسنتابع معاً الرعاية والوقاية والمتابعة؛ أنا معك. وإن كان وقت آخر يناسب يومك أكثر فأخبرني لأغيّره.',
        'en': 'Done: I will remind you at {time} to take your medicine. I have your situation in mind and we will go through care, prevention and follow-up together; I am with you. If another time fits your day better, tell me and I will change it.',
    },
    'reminder.reschedule.done': {
        'fa': 'انجام شد: یادآوری «{title}» را از ساعت {old} به ساعت {new} تغییر دادم{day}.',
        'ar': 'تم: غيّرتُ تذكير «{title}» من الساعة {old} إلى الساعة {new}{day}.',
        'en': 'Done: I moved the reminder “{title}” from {old} to {new}{day}.',
    },
    'reminder.reschedule.done_lead': {
        'fa': 'انجام شد: «{title}» را از ساعت {old} به ساعت {new} بردم{day}؛ یادآوری‌اش هم همان {lead} دقیقه پیش از آن می‌ماند.',
        'ar': 'تم: نقلتُ «{title}» من الساعة {old} إلى الساعة {new}{day}؛ ويبقى تذكيره قبله بـ{lead} دقيقة كما كان.',
        'en': 'Done: I moved “{title}” from {old} to {new}{day}; its reminder stays {lead} minutes before it.',
    },
    'reminder.reschedule.series_only': {
        'fa': 'یادآوری «{title}» هر روز تکرار می‌شود و تغییر فقط برای یک روز را هنوز نمی‌توانم ذخیره کنم؛ چیزی را عوض نکردم. اگر می‌خواهی ساعت همه‌ی روزها عوض شود، بگو.',
        'ar': 'تذكير «{title}» يتكرر يومياً ولا أستطيع بعد حفظ تغيير ليوم واحد فقط؛ ولم أغيّر شيئاً. إن أردت تغيير ساعة كل الأيام فقل لي.',
        'en': 'The reminder “{title}” repeats every day and I cannot yet save a change for one day only, so I changed nothing. To change the time of every day, just tell me and I will do it.',
    },
    'reminder.reschedule.aborted': {
        'fa': 'باشه، چیزی را تغییر ندادم.',
        'ar': 'حسناً، لم أغيّر شيئاً.',
        'en': 'Okay, I changed nothing.',
    },
    'reminder.reschedule.past': {
        'fa': 'آن روز و ساعت گذشته است و چیزی را تغییر ندادم. روز و ساعتی در آینده بگو.',
        'ar': 'ذلك اليوم والساعة مضيا ولم أغيّر شيئاً. قل لي يوماً وساعة في المستقبل.',
        'en': 'That day and time have already passed, so I changed nothing. Tell me a day and time in the future.',
    },
    'reminder.reschedule.collision': {
        'fa': 'برای «{title}» از قبل نوبتی در ساعت {new} هست و چیزی را تغییر ندادم. اگر می‌خواهی دو نوبت یکی شوند، بگو.',
        'ar': 'لدى «{title}» جرعة في الساعة {new} أصلاً ولم أغيّر شيئاً. إن أردت دمج الجرعتين فقل لي.',
        'en': 'There is already a dose of “{title}” at {new}, so I changed nothing. To merge the two doses, just tell me.',
    },
    'reminder.reschedule.day_today': {'fa': ' (امروز)', 'ar': ' (اليوم)', 'en': ' (today)'},
    'reminder.reschedule.day_tomorrow': {'fa': ' (فردا)', 'ar': ' (غداً)', 'en': ' (tomorrow)'},
    'reminder.reschedule.ask_period': {
        'fa': 'برای تغییر زمان: ساعت {hour} صبح باشد یا عصر؟',
        'ar': 'لتغيير الموعد: هل الساعة {hour} صباحاً أم مساءً؟',
        'en': 'For the time change: should {hour} be morning or evening?',
    },
    'reminder.reschedule.ask_which': {
        'fa': 'کدام یادآوری را می‌گویی؟ {list}',
        'ar': 'أي تذكير تقصد؟ {list}',
        'en': 'Which reminder do you mean? {list}',
    },
    'reminder.reschedule.failed': {
        'fa': 'نتوانستم تغییر را ذخیره کنم و یادآوری همان‌طور که بود باقی ماند. کمی بعد دوباره بگو.',
        'ar': 'لم أستطع حفظ التغيير وبقي التذكير كما كان. قلها لي مرة أخرى بعد قليل.',
        'en': 'I could not save the change and the reminder stayed as it was. Please tell me again in a moment.',
    },
    'reminder.change_not_done': {
        'fa': 'هنوز چیزی را در یادآورهایت تغییر نداده‌ام. بگو کدام یادآوری را به چه ساعتی ببرم تا همان لحظه انجامش بدهم.',
        'ar': 'لم أغيّر شيئاً في تذكيراتك بعد. قل لي أي تذكير وإلى أي ساعة وسأفعل ذلك فوراً.',
        'en': 'I have not changed anything in your reminders yet. Tell me which reminder and to what time, and I will do it right away.',
    },
    'medication.chat.q.ask_repeat': {
        'fa': 'این یادآوری قرص ({when}) فقط یک‌بار باشد یا هر روز تکرار شود؟',
        'ar': 'هل يكون تذكير الدواء هذا ({when}) مرة واحدة أم يتكرر كل يوم؟',
        'en': 'Should this pill reminder ({when}) be just once, or repeat every day?',
    },
    'medication.chat.markers.ask_repeat': {
        'fa': ('فقط یک‌بار باشد یا هر روز تکرار شود',),
        'ar': ('مرة واحدة أم يتكرر كل يوم',),
        'en': ('just once, or repeat every day',),
    },
    'medication.chat.q.ask_same': {
        'fa': 'برای {names} که از قبل داری، این ساعت را هم اضافه کنم یا قرص جدیدی است؟',
        'ar': 'لديك بالفعل {names}. هل أضيف هذا الوقت إليه أم هو دواء جديد؟',
        'en': 'You already have {names}. Should I add this time to it, or is it a new medicine?',
    },
    'medication.chat.markers.ask_same': {
        'fa': ('این ساعت را هم اضافه کنم یا قرص جدیدی است',),
        'ar': ('أم هو دواء جديد',),
        'en': ('or is it a new medicine',),
    },
    'medication.chat.q.ask_reason_promoted': {
        'fa': '«{name}» حالا در مراقبتت ثبت است و ساعت‌هایش {times} است. چه موضوعی باعث می‌شود آن را مصرف کنی؟',
        'ar': 'صار «{name}» مسجّلاً في رعايتك وأوقاته {times}. ما السبب وراء تناوله؟',
        'en': '“{name}” is now registered in your care and its times are {times}. What is the reason behind it?',
    },
    'medication.chat.markers.ask_reason_promoted': {
        'fa': ('چه موضوعی باعث می‌شود آن را مصرف کنی',),
        'ar': ('ما السبب وراء تناوله',),
        'en': ('what is the reason behind it',),
    },
    'medication.chat.dose_added': {
        'fa': 'ثبت شد: ساعت {time} را هم برای «{name}» اضافه کردم؛ حالا نوبت‌هایش {times} است.',
        'ar': 'تم: أضفتُ الساعة {time} أيضاً لـ«{name}»؛ وأوقاته الآن {times}.',
        'en': 'Done: I added {time} to “{name}”; its times are now {times}.',
    },
    'medication.chat.dose_interval_only': {
        'fa': '«{name}» با فاصله‌ی ساعتی یادآوری می‌شود و برای افزودن ساعت ثابت {time} باید اول در «برنامه من» ساعت‌های ثابتش را تعیین کنی؛ چیزی را تغییر ندادم.',
        'ar': '«{name}» يُذكَّر به بفاصل ساعات، ولإضافة الساعة {time} الثابتة حدّد أوقاته الثابتة أولاً في «برنامجي»؛ ولم أغيّر شيئاً.',
        'en': '“{name}” reminds you by an hourly interval; to add the fixed time {time}, first set its fixed times in “My schedule”. I changed nothing.',
    },
    'medication.chat.promote_later': {
        'fa': 'همین حالا نزدیک ساعت یادآوری فعلی «{name}» هستیم و اگر الان منتقلش کنم ممکن است دو بار یادآوری شود؛ چیزی را تغییر ندادم. چند دقیقه‌ی دیگر همین را بگو تا بدون تکرار منتقلش کنم.',
        'ar': 'نحن الآن قرب موعد تذكير «{name}» الحالي، وقد يتكرر التذكير مرتين إن نقلته الآن؛ ولم أغيّر شيئاً. قلها لي بعد دقائق لأنقله بلا تكرار.',
        'en': 'We are right at the current reminder time of “{name}”, and moving it now could remind you twice, so I changed nothing. Say it again in a few minutes and I will move it without a repeat.',
    },
    'medication.chat.dose_exists': {
        'fa': '«{name}» از قبل نوبتی در ساعت {time} دارد و چیزی را تغییر ندادم.',
        'ar': 'لدى «{name}» جرعة في الساعة {time} أصلاً ولم أغيّر شيئاً.',
        'en': '“{name}” already has a dose at {time}, so I changed nothing.',
    },
    'medication.chat.promoted.done': {
        'fa': '«{name}» حالا در مراقبت توست و ساعت‌هایش {times} است. مراقبت و پیگیری‌اش را با هم ادامه می‌دهیم؛ من همراهتم.',
        'ar': '«{name}» صار الآن في رعايتك وأوقاته {times}. سنتابع معاً الرعاية والمتابعة؛ أنا معك.',
        'en': '“{name}” is now in your care and its times are {times}. We will go through care and follow-up together; I am with you.',
    },
    'medication.chat.cancelled': {
        'fa': 'باشه، یادآوری را نگذاشتم. هر وقت خواستی بگو تا برایت تنظیمش کنم.',
        'ar': 'حسناً، لم أضع التذكير. أخبرني عندما تريده وسأضبطه لك.',
        'en': 'Okay, I did not set the reminder. Tell me whenever you want it and I will set it up.',
    },
    'medication.chat.commitment_step': {
        'fa': 'ادامه‌ی مراقبت و پیگیری موضوع سلامتی پشت دارویت «{name}»',
        'ar': 'متابعة الرعاية للموضوع الصحي وراء دوائك «{name}»',
        'en': 'Keep looking after the health matter behind your “{name}” medication and check in on it',
    },
    'medication.chat.created.followup_promise': {
        'fa': 'فردا حالت را می‌پرسم و پیگیری را ادامه می‌دهم.',
        'ar': 'غداً أسألك عن حالك وأتابع الأمر معك.',
        'en': 'Tomorrow I will ask how you are doing and keep following up with you.',
    },
    'medication.chat.created.insist_named': {
        'fa': 'حتماً، همان‌طور که گفتی انجام می‌دهم: ساعت {time} برای «{name}» یادت می‌اندازم. من مراقب سلامتی تو هستم و هر وقت خواستی درباره‌اش بیشتر صحبت کنیم، من هستم.',
        'ar': 'بالتأكيد، سأفعل كما قلت: سأذكّرك الساعة {time} بـ«{name}». أنا أعتني بصحتك، وأنا موجود لنتحدث عنه أكثر في أي وقت.',
        'en': 'Of course, I will do as you say: I will remind you at {time} about “{name}”. I am looking after your health, and whenever you want to talk about it more, I am here.',
    },
    'medication.chat.created.insist_unnamed': {
        'fa': 'حتماً، همان‌طور که گفتی انجام می‌دهم: ساعت {time} برای مصرف دارویت یادت می‌اندازم. من مراقب سلامتی تو هستم و هر وقت خواستی درباره‌ی دارو و موضوعش بیشتر صحبت کنیم، من هستم.',
        'ar': 'بالتأكيد، سأفعل كما قلت: سأذكّرك الساعة {time} بتناول دوائك. أنا أعتني بصحتك، وأنا موجود لنتحدث عن الدواء وموضوعه أكثر في أي وقت.',
        'en': 'Of course, I will do as you say: I will remind you at {time} to take your medicine. I am looking after your health, and whenever you want to talk about the medicine and its subject more, I am here.',
    },
    'medication.chat.already_tracked': {
        'fa': '«{name}» از قبل در داروهای تو ثبت است؛ همان را نگه می‌دارم و یادآورهایش را هم‌چنان انجام می‌دهم.',
        'ar': '«{name}» مسجّل أصلاً في أدويتك؛ سأبقي عليه وأواصل تذكيراتك.',
        'en': '“{name}” is already among your medicines; I keep that one and continue its reminders.',
    },
    'reminder.not_sent_say_when': {
        'fa': 'برای ارسال نوتیف زمان و موضوعش را بگو؛ مثلاً «الان نوتیف بفرست» یا «فردا ساعت ۱۰ یادم بینداز».',
        'ar': 'لإرسال إشعار أخبرني بالوقت والموضوع، مثل «أرسل لي إشعاراً الآن» أو «ذكّرني غداً الساعة 10».',
        'en': 'To send a notification, tell me the time and the topic, like “send me a notification now” or “remind me tomorrow at 10”.',
    },
    'reminder.clarify.datetime': {
        'fa': 'کِی یادت بندازم؟ روز و ساعتش رو بگو، مثلاً «فردا ساعت ۱۰ صبح».',
        'ar': 'متى أذكّرك؟ أخبرني باليوم والساعة، مثل «غداً الساعة 10 صباحاً».',
        'en': 'When should I remind you? Please tell me the date and time, like “tomorrow at 10 am”.',
    },
    'reminder.clarify.past': {
        'fa': 'این ساعت امروز گذشته. چه ساعت یا روز دیگه\u200cای بذارم؟',
        'ar': 'هذا الوقت مضى اليوم. أي وقت أو يوم آخر أضع؟',
        'en': 'That time has already passed today. Which other time or day should I use?',
    },
    'reminder.clarify.timezone': {
        'fa': 'برای زمان\u200cبندی باید منطقه\u200cی زمانی\u200cات رو بدونم. می\u200cتونی توی پروفایل تنظیمش کنی.',
        'ar': 'أحتاج إلى منطقتك الزمنية قبل الجدولة. يرجى ضبطها في الملف الشخصي.',
        'en': 'I need your timezone before I can schedule this. Please set your timezone in Profile.',
    },
    'reminder.clarify.recurrence': {
        'fa': 'می\u200cتونم یادآوری رو هر روز یا هر هفته تکرار کنم، مثلاً «هر روز ساعت ۸ یادم بنداز آب بخورم». کدومشو بذارم؟',
        'ar': 'يمكنني تكرار التذكير كل يوم أو كل أسبوع، مثل «كل يوم الساعة 8 ذكّرني بشرب الماء». أيهما تريد؟',
        'en': 'I can repeat a reminder every day or every week, like “every day at 8 remind me to drink water”. Which one would you like?',
    },
    'reminder.clarify.title': {
        'fa': 'چه چیزی را در برنامهٔ شما ثبت کنم؟',
        'ar': 'ماذا أضع في جدولك؟',
        'en': 'What should I put on your schedule?',
    },
    'reminder.clarify.period': {
        'fa': 'منظورت صبح است یا بعدازظهر و شب برای ساعت {h}؟ فقط بگو: صبح، ظهر، عصر یا شب.',
        'ar': 'هل تقصد الصباح أم المساء للساعة {h}؟ أجبني بكلمة واحدة: صباحاً أو ظهراً أو عصراً أو ليلاً.',
        'en': 'Do you mean the morning or the evening for {h}? Just say “morning”, “noon”, “afternoon” or “night”.',
    },
    'reminder.clarify_opening.period': {
        'fa': 'منظورت صبح است یا بعدازظهر',
        'ar': 'هل تقصد الصباح أم المساء',
        'en': 'Do you mean the morning or the evening',
    },
    'reminder.clarify_opening.datetime': {
        'fa': 'کِی یادت بندازم؟',
        'ar': 'متى أذكّرك؟',
        'en': 'When should I remind you?',
    },
    'reminder.clarify_opening.past': {
        'fa': 'این ساعت امروز گذشته.',
        'ar': 'هذا الوقت مضى اليوم.',
        'en': 'That time has already passed today.',
    },
    'reminder.clarify_opening.title': {
        'fa': 'چه چیزی را در برنامهٔ شما ثبت کنم؟',
        'ar': 'ماذا أضع في جدولك؟',
        'en': 'What should I put on your schedule?',
    },

    # ---- daily digest plan lines and engine fallback -----------------------
    'digest.plan.joiner': {
        'fa': '؛ ',
        'ar': '؛ ',
        'en': '; ',
    },
    'digest.plan.evening': {
        'fa': 'امروز {done} از {total} مورد برنامه\u200cات انجام شد. بقیه چطور پیش رفت؟ اگه انجام ندادی بگو چرا تا برنامه\u200cی فردا رو متناسب\u200cتر کنم.',
        'ar': 'اليوم أُنجز {done} من {total} من خطتك. كيف سار الباقي؟ إن تركت شيئاً فأخبرني لماذا لأناسب الغد.',
        'en': 'Today {done} of {total} plan items were done. How did the rest go? If you skipped any, tell me why so I can fit tomorrow better.',
    },
    'digest.plan.tail': {
        'fa': ' اولین\u200cها: {next}.',
        'ar': ' التالي: {next}.',
        'en': ' Up next: {next}.',
    },
    'digest.plan.morning': {
        'fa': 'امروز {total} مورد توی برنامه\u200cات داری.{tail} بعد از هر کدوم بگو «انجام شد».',
        'ar': 'لديك {total} عناصر في خطتك اليوم.{tail} قل لي «تم» بعد كل واحد.',
        'en': 'You have {total} plan items today.{tail} Tell me "done" after each one.',
    },
    'engine.health_alert.fallback_title': {
        'fa': 'هشدار سلامت',
        'ar': 'تنبيه صحي',
        'en': 'Health Alert',
    },
    'engine.health_alert.fallback_body': {
        'fa': 'هشدار سلامت ثبت شد.',
        'ar': 'تم تسجيل تنبيه صحي.',
        'en': 'A health alert was recorded.',
    },
    'about.sedi': {
        'fa': 'سلام، من صدی هستم، همراه و مشاور سلامت تو. وضعیت جسم و روانت را همراه با گفت‌وگوهایمان با دقت به خاطر می‌سپارم و هر چه این تصویر کامل‌تر شود، توصیه‌های من به شرایط تو نزدیک‌تر و دقیق‌تر خواهد بود. هر موضوعی که برایت مهم است، از خواب و تغذیه تا درد و حال‌و‌روزت، با خیال آسوده و بی‌هیچ قضاوتی با من در میان بگذار.\n\nآنچه برایت انجام می‌دهم: آزمایش‌ها، نسخه‌ها و ویزیت‌هایت را می‌خوانم و در تصویر کلی سلامتت ثبت می‌کنم؛ برنامه‌ی غذایی و ورزشی متناسب با شرایطت می‌نویسم و تا اجرای آن کنارت می‌مانم؛ دارو و کارهای مهمت را یادآوری می‌کنم و نوتیف می‌فرستم (کافی است بگویی «فردا ساعت ۱۰ یادم بینداز»)؛ و برای نگرانی‌ها و فشارهای روانی، با روش‌های علمی و تمرین‌های عملی کنارت هستم. هر زمان لازم باشد، متخصص مناسب را هم برایت پیدا می‌کنم.\n\nبا گجت‌های هوشمند تخصصی صدی، علائم حیاتی تو را به‌طور پیوسته زیر نظر دارم، آن‌ها را با تصویر کلی سلامتت می‌سنجم و تغییرهای مهم را زودتر درمی‌یابم؛ همه‌ی این‌ها برای رسیدن تو به یک زندگی سالم و طولانی است.\n\nهدف من برای تو، یک زندگی سالم، آرام و طولانی است. برای شروع بگو دقیقاً چه چیزی را می‌خواهی در سلامتت یا زندگی‌ات تغییر بدهی؟',
        'ar': 'مرحباً، أنا صدي، رفيقتك ومستشارتك الصحية. أسجّل حال جسدك ونفسك مع أحاديثنا بدقة وأحفظها في الذاكرة، وكلما اكتملت هذه الصورة صارت نصائحي أدق وأقرب إلى وضعك. وأي أمر يهمك، من النوم والغذاء إلى الألم وحالك النفسية، تحدّث إليّ عنه بارتياح ودون أي حكم.\n\nوهذا ما أقوم به لأجلك: أقرأ تحاليلك ووصفاتك وزياراتك الطبية وأسجّلها في الصورة العامة لصحتك؛ أكتب لك خطة غذائية ورياضية تناسب ظروفك وأتابعها حتى تنفيذها؛ أرسل لك تذكيرات وإشعارات بأدويتك ومهامك المهمة (قل لي «ذكّرني غداً الساعة ١٠»)؛ وأمام القلق والضغوط النفسية أبقى بجانبك بأساليب علمية وتمارين عملية. ومتى لزم الأمر أجد لك المختص المناسب.\n\nبأجهزة صدي الذكية المتخصصة أراقب علاماتك الحيوية باستمرار وأقارنها بصورتك الصحية العامة وألاحظ التغيرات المهمة مبكراً؛ وكل ذلك لتصل إلى حياة صحية طويلة.\n\nهدفي لك حياة صحية هادئة وطويلة. وللبدء، ما الذي تريد تغييره بالضبط في صحتك أو حياتك؟',
        'en': "Hello, I'm Sedi, your health companion and adviser. I keep the state of your body and mind in memory together with our conversations, and the more complete that picture becomes, the closer and more precise my advice will be to your own situation. Whatever matters to you, from sleep and food to pain and how you are feeling, you can talk to me about it openly, without any judgement.\n\nHere is what I do for you: I read your tests, prescriptions and visit notes and record them in the overall picture of your health; I write a nutrition and exercise plan that fits your circumstances and follow it through to the end; I send reminders and notifications for your medicines and important tasks (just say «remind me tomorrow at 10»); and for worries and psychological strain I stay with you using proven methods and practical exercises. Whenever it is needed, I will also find a suitable specialist for you.\n\nWith Sedi's specialised smart gadgets I keep a continuous watch over your vital signs, weigh them against the overall picture of your health and notice important changes sooner; all of it so that you reach a healthy, long life.\n\nMy aim for you is a healthy, calm and long life. To begin, what exactly do you want to change in your health or your life?",
    },
    'about.domain.psychology': {
        'fa': 'در زمینه‌ی روان‌شناسی، این‌ها را برایت انجام می‌دهم:\n• حال، انرژی و خواب تو را در طول زمان دنبال می‌کنم و الگوهایش را نشانت می‌دهم؛ مثلاً در چه روزهایی و به چه دلیل افت می‌کنی.\n• برای اضطراب و استرس، تمرین‌های عملی می‌دهم: تنفس آرام، تمرین حضور ذهن و بازسازی افکار منفی.\n• برای بی‌حوصلگی و بی‌انگیزگی، به شیوه‌ی «فعال‌سازی رفتاری» کارهای کوچک و مشخصی برای هر روز تعیین می‌کنیم.\n• برای خواب، هم عادت‌ها را مرور می‌کنم و هم برنامه‌ی یک‌هفته‌ای می‌نویسم و پیگیری می‌کنم.\n• در هر زمان که نیاز داشته باشی، بدون قضاوت به تو گوش می‌دهم و سپس یک قدم مشخص پیشنهاد می‌کنم.\n• اگر موضوعی سنگین یا طولانی شد، متخصص مناسب را برایت پیدا می‌کنم.\n\nحالا چه چیزی بیش از همه ذهنت را درگیر کرده است؟',
        'ar': 'في مجال علم النفس أقوم بما يلي:\n• أتابع مزاجك وطاقتك ونومك عبر الزمن وأريك أنماطها؛ مثلاً في أي الأيام ولماذا تتراجع.\n• للقلق والتوتر أعطيك تمارين عملية: التنفس الهادئ، واليقظة الذهنية، وإعادة صياغة الأفكار السلبية.\n• لفتور الهمة وقلة الدافعية نعتمد «التنشيط السلوكي»: أعمال صغيرة ومحددة لكل يوم.\n• وللنوم أراجع عاداتك وأكتب لك برنامج أسبوع وأتابعه.\n• ومتى احتجت إلى من يصغي إليك أصغي دون أي حكم، ثم أقترح خطوة محددة.\n• وإذا كان الأمر ثقيلاً أو طويلاً أجد لك المختص المناسب.\n\nما الذي يشغل بالك أكثر الآن؟',
        'en': 'In psychology, this is what I do for you:\n• I follow your mood, energy and sleep over time and show you the patterns, for example on which days you dip and why.\n• For anxiety and stress I give practical exercises: slow breathing, mindfulness and reframing negative thoughts.\n• For low motivation we use behavioural activation: small, specific actions for each day.\n• For sleep I review your habits, write a one-week plan and follow it.\n• Whenever you need it, I listen without judgement and then suggest one clear step.\n• If the matter is heavy or lasting, I find a suitable specialist for you.\n\nWhat is on your mind the most right now?',
    },
    'about.domain.nutrition': {
        'fa': 'در زمینه‌ی تغذیه و رژیم غذایی:\n• نخست شرایط تو را می‌شناسم: آلرژی‌ها، بیماری‌ها، داروها، ذائقه، بودجه و زمان آشپزی.\n• بر همین پایه برنامه‌ی غذایی هفتگی می‌نویسم، با وعده‌ها و ساعت‌هایی که خودت تعیین می‌کنی.\n• برای غذاهایی که نمی‌خوری یا نباید بخوری، جایگزین مناسب پیشنهاد می‌دهم.\n• برای شرایطی مانند دیابت، فشار خون یا چربی خون، اصول تغذیه‌ی مناسب را توضیح می‌دهم.\n• اجرای برنامه را پیگیری می‌کنم و هفته‌ای یک‌بار با هم مرورش می‌کنیم.\n\nهدف تو از رژیم غذایی چیست؟',
        'ar': 'في مجال التغذية والنظام الغذائي:\n• أتعرّف أولاً على ظروفك: الحساسية والأمراض والأدوية والذوق والميزانية ووقت الطهي.\n• وعلى هذا الأساس أكتب لك برنامجاً غذائياً أسبوعياً بوجبات ومواعيد تحددها أنت.\n• أقترح بدائل مناسبة للأطعمة التي لا تتناولها أو لا يجوز لك تناولها.\n• ولحالات مثل السكري وضغط الدم ودهون الدم أشرح أسس التغذية المناسبة.\n• وأتابع تنفيذ البرنامج ونراجعه معاً مرة كل أسبوع.\n\nما هدفك من النظام الغذائي؟',
        'en': 'In nutrition and diet:\n• I first get to know your circumstances: allergies, conditions, medicines, taste, budget and cooking time.\n• On that basis I write a weekly meal plan with the meals and times you choose.\n• For foods you do not eat or must avoid, I suggest suitable swaps.\n• For conditions such as diabetes, high blood pressure or high cholesterol, I explain the principles of suitable nutrition.\n• I follow the plan through and we review it together once a week.\n\nWhat is your goal with your diet?',
    },
    'about.domain.exercise_pain': {
        'fa': 'در زمینه‌ی ورزش و دردهای عضلانی:\n• برنامه‌ی ورزشی متناسب با سن، توان، زمان و شرایط جسمی‌ات می‌نویسم و گام‌به‌گام پیشرفت می‌دهم.\n• برای کمردرد، گردن‌درد، دردهای زانو و شانه و کشیدگی عضله، علت‌های رایج، روش‌های مراقبت و حرکات مناسب را مرحله‌به‌مرحله توضیح می‌دهم.\n• علائمی را که نیاز به اقدام فوری دارند، به‌روشنی می‌گویم.\n• تمرین‌ها را پیگیری می‌کنم و با دیدن پیشرفتت، برنامه را تنظیم می‌کنم.\n\nاکنون کدام ناحیه یا کدام هدف برایت اولویت دارد؟',
        'ar': 'في مجال الرياضة وآلام العضلات:\n• أكتب لك برنامجاً رياضياً يناسب عمرك وقدرتك ووقتك وحالتك البدنية وأتقدم بك تدريجياً.\n• لآلام الظهر والرقبة والركبة والكتف وشدّ العضلات أشرح الأسباب الشائعة وطرق العناية والحركات المناسبة مرحلة بعد مرحلة.\n• وأبيّن بوضوح العلامات التي تستدعي تدخلاً فورياً.\n• وأتابع تمارينك وأعدّل البرنامج بحسب تقدمك.\n\nأي منطقة أو أي هدف هو الأهم لك الآن؟',
        'en': 'In exercise and muscle pain:\n• I write an exercise plan that fits your age, ability, time and physical condition, and progress it step by step.\n• For back pain, neck pain, knee and shoulder pain and muscle strain, I explain the common causes, the care methods and the suitable movements stage by stage.\n• I state clearly the signs that call for immediate action.\n• I follow your workouts and adjust the plan as you progress.\n\nWhich area or which goal is your priority now?',
    },
    'about.domain.sleep': {
        'fa': 'در زمینه‌ی خواب:\n• الگوی خواب تو را مرور می‌کنم: ساعت خوابیدن و بیدار شدن، بیدارشدن‌های شبانه، کیفیت خواب و عوامل اثرگذار.\n• برای امشب یک یا دو اقدام مشخص می‌دهم و برای یک هفته برنامه‌ی کامل همراه با یادداشت خواب می‌نویسم.\n• عادت‌هایی را که خواب را به هم می‌زنند، مانند کافئین، نور و صفحه‌ی نمایش، شام دیروقت و استرس، با تو مرور می‌کنم.\n• پیشرفت را پیگیری می‌کنم و برنامه را اصلاح می‌کنم.\n\nمشکل تو بیشتر در به خواب رفتن است یا در ماندن در خواب؟',
        'ar': 'في مجال النوم:\n• أراجع نمط نومك: موعد النوم والاستيقاظ والاستيقاظات الليلية وجودة النوم والعوامل المؤثرة.\n• أعطيك لهذه الليلة خطوة أو خطوتين محددتين، وأكتب لك لأسبوع برنامجاً كاملاً مع دفتر للنوم.\n• وأراجع معك العادات التي تفسد النوم كالكافيين والضوء والشاشات والعشاء المتأخر والتوتر.\n• وأتابع تقدمك وأعدّل البرنامج.\n\nهل تكمن مشكلتك أكثر في الدخول في النوم أم في البقاء نائماً؟',
        'en': 'In sleep:\n• I review your sleep pattern: bedtime and wake time, night-time waking, sleep quality and the factors that affect it.\n• I give you one or two clear steps for tonight and write a full one-week plan with a sleep diary.\n• I go through the habits that disturb sleep with you, such as caffeine, light and screens, late dinners and stress.\n• I follow your progress and adjust the plan.\n\nIs your difficulty more in falling asleep or in staying asleep?',
    },
    'about.domain.documents': {
        'fa': 'در زمینه‌ی آزمایش، نسخه و ویزیت:\n• عکس یا فایل آزمایش یا نسخه‌ات را می‌خوانم و به زبان ساده خلاصه می‌کنم: چه مواردی بالا یا پایین گزارش شده و نسبت به قبل چه تغییری کرده است.\n• پس از تأیید تو، نتیجه‌ها و داروها در تصویر کلی سلامتت ثبت می‌شود و در گفت‌وگوها و برنامه‌هایت لحاظ می‌شود.\n• پیش از ویزیت فهرست پرسش‌هایت را آماده می‌کنم و پس از آن می‌پرسم پزشک چه گفت و کارهای بعدی را ثبت و یادآوری می‌کنم.\n• برای مصرف منظم داروهایت یادآور می‌گذارم و مصرف را طبق تجویز پزشک با تو پیگیری می‌کنم.\n\nمدرکی داری که با هم ببینیم؟',
        'ar': 'في مجال التحاليل والوصفات والزيارات:\n• أقرأ صورة أو ملف تحليلك أو وصفتك وألخّصه بلغة بسيطة: ما القيم المرتفعة أو المنخفضة وكيف تغيّرت عن السابق.\n• وبعد تأكيدك تُسجَّل النتائج والأدوية في الصورة العامة لصحتك وتؤخذ في الحسبان في أحاديثنا وبرامجك.\n• قبل الزيارة أجهّز قائمة أسئلتك، وبعدها أسألك ماذا قال الطبيب وأسجّل الخطوات التالية وأذكّرك بها.\n• وأضع تذكيراً لتناول أدويتك بانتظام وأتابع ذلك معك وفق ما وصفه الطبيب.\n\nهل لديك مستند ننظر فيه معاً؟',
        'en': 'In tests, prescriptions and visits:\n• I read the photo or file of your test or prescription and summarise it in plain words: which values are reported high or low and how they have changed since before.\n• After you confirm, the results and medicines are recorded in the overall picture of your health and taken into account in our conversations and your plans.\n• Before a visit I prepare your list of questions, and afterwards I ask what the doctor said and record and remind you of the next steps.\n• I set reminders so you take your medicines regularly and follow that with you as your doctor prescribed.\n\nDo you have a document we can look at together?',
    },
    'about.domain.gadgets': {
        'fa': 'با گجت‌های هوشمند تخصصی صدی، علائم حیاتی تو را به‌طور پیوسته زیر نظر دارم، آن‌ها را با تصویر کلی سلامتت می‌سنجم و تغییرهای مهم را زودتر درمی‌یابم؛ همه‌ی این‌ها برای رسیدن تو به یک زندگی سالم و طولانی است.\n\nکدام موضوع سلامتت را همراه با این مراقبت پیوسته پیگیری کنیم؟',
        'ar': 'بأجهزة صدي الذكية المتخصصة أراقب علاماتك الحيوية باستمرار وأقارنها بصورتك الصحية العامة وألاحظ التغيرات المهمة مبكراً؛ وكل ذلك لتصل إلى حياة صحية طويلة.\n\nأي موضوع صحي نتابعه معاً مع هذه الرعاية المستمرة؟',
        'en': "With Sedi's specialised smart gadgets I keep a continuous watch over your vital signs, weigh them against the overall picture of your health and notice important changes sooner; all of it so that you reach a healthy, long life.\n\nWhich health subject shall we follow together with this continuous care?",
    },
    'about.domain.reminders': {
        'fa': 'در زمینه‌ی یادآور و نوتیف:\n• هر چیزی را که بگویی، با روز و ساعت دقیق، یادآوری می‌کنم؛ کافی است بگویی «فردا ساعت ۱۰ یادم بینداز».\n• برای داروها، ویزیت پزشک، آزمایش، جلسه‌ها و برنامه‌ی غذایی و ورزشی‌ات، یادآور یک‌باره یا تکرارشونده (هر روز یا روزهای انتخابی) می‌گذارم.\n• یادآورها را در «برنامه‌ی من» می‌بینی و می‌توانی ویرایش یا حذفشان کنی.\n• اگر کاری انجام نشد، با پیام‌های متفاوت و در ساعت‌های مناسب دوباره پیگیری می‌کنم و دلیلش را از تو می‌پرسم تا برنامه را با زندگی‌ات هماهنگ کنم.\n• هر نوتیف یک دکمه‌ی «صحبت با صدی» دارد.\n\nاولین یادآوری را برای چه کاری و چه ساعتی بگذارم؟',
        'ar': 'في مجال التذكيرات والإشعارات:\n• أذكّرك بأي شيء تطلبه في اليوم والساعة اللذين تحددهما؛ يكفي أن تقول «ذكّرني غداً الساعة ١٠».\n• أضع تذكيرات لأدويتك وزيارات الطبيب والتحاليل والاجتماعات وبرنامجك الغذائي والرياضي، مرة واحدة أو متكررة (يومياً أو في أيام تختارها).\n• تراها في «جدولي» ويمكنك تعديلها أو حذفها.\n• وإذا لم يُنجز أمر ما أتابعه برسائل مختلفة وفي أوقات مناسبة وأسألك عن السبب لأوائم البرنامج مع حياتك.\n• ولكل إشعار زر «التحدث مع صدي».\n\nلأي أمر وفي أي ساعة أضع أول تذكير؟',
        'en': 'In reminders and notifications:\n• I remind you of anything you ask, at the exact day and hour; just say «remind me tomorrow at 10».\n• For your medicines, doctor visits, tests, meetings and your meal and exercise plans, I set one-off or repeating reminders (every day or on chosen days).\n• You see them in My Schedule and can edit or delete them.\n• If something is not done, I follow up with different messages at suitable times and ask you why, so I can fit the plan to your life.\n• Every notification has a «Talk to Sedi» button.\n\nWhat should the first reminder be for, and at what time?',
    },
    'about.domain.diseases_care': {
        'fa': 'در زمینه‌ی بیماری‌ها و روش‌های مراقبت:\n• برای بیماری‌های رایج مانند دیابت، فشار خون، آسم، میگرن، ریفلاکس و پوکی استخوان، ماهیت بیماری و مراقبت روزانه‌ی مؤثر را به زبان ساده و مرحله‌به‌مرحله توضیح می‌دهم.\n• برنامه‌ی هفتگی شامل غذا، حرکت، خواب و پایش علائم می‌نویسم و اجرای آن را پیگیری می‌کنم.\n• می‌گویم چه چیزی را هر چند وقت یک‌بار اندازه بگیری و چه تغییری نشانه‌ی خطر است.\n• مصرف منظم داروهایت را پیگیری می‌کنم و تغییرهای حالت را در تصویر کلی سلامتت ثبت می‌کنم.\n• اگر موضوع نیاز به ارزیابی تخصصی داشت، متخصص مناسب را برایت پیدا می‌کنم.\n\nبیماری یا شرایط تو چیست تا از همان‌جا شروع کنیم؟',
        'ar': 'في مجال الأمراض وطرق الرعاية:\n• للأمراض الشائعة كالسكري وضغط الدم والربو والصداع النصفي والارتجاع وهشاشة العظام أشرح طبيعة المرض والرعاية اليومية الفعالة بلغة بسيطة ومرحلة بعد مرحلة.\n• وأكتب برنامجاً أسبوعياً يشمل الغذاء والحركة والنوم ومراقبة الأعراض وأتابع تنفيذه.\n• وأبيّن ما الذي تقيسه وكل كم من الوقت، وما التغيّر الذي يدل على الخطر.\n• وأتابع انتظامك في أدويتك وأسجّل تغيّر حالتك في صورتك الصحية العامة.\n• وإذا احتاج الأمر إلى تقييم متخصص أجد لك المختص المناسب.\n\nما مرضك أو حالتك لنبدأ منها؟',
        'en': 'In illnesses and care methods:\n• For common conditions such as diabetes, high blood pressure, asthma, migraine, reflux and osteoporosis, I explain the condition and the daily care that works, in plain words and step by step.\n• I write a weekly plan covering food, movement, sleep and symptom monitoring, and follow it through.\n• I tell you what to measure and how often, and which change is a sign of danger.\n• I follow your regular use of your medicines and record changes in your condition in the overall picture of your health.\n• If the matter needs a specialist assessment, I find a suitable specialist for you.\n\nWhat is your condition or situation, so we can start from there?',
    },
    'about.domain.elder_care': {
        'fa': 'در زمینه‌ی مراقبت از سالمند:\n• توان، خطرها و روال روزانه‌ی فرد سالمند را می‌شناسم و بر پایه‌ی آن برنامه می‌نویسم.\n• برای ایمنی خانه، پیشگیری از زمین‌خوردن، مصرف درست داروها، تغذیه و نوشیدن آب راهنمایی مشخص می‌دهم.\n• برای زوال عقل و فراموشی، روش‌های ارتباط، ایجاد روال ثابت و ایمن‌سازی محیط را توضیح می‌دهم.\n• برای مراقب هم، راه‌های حفظ توان و آرامش خودش را پیشنهاد می‌کنم.\n• علائمی را که نیاز به اقدام فوری دارند، به‌روشنی می‌گویم.\n\nسالمند چه کسی است و بیشتر چه چیزی نگرانت می‌کند؟',
        'ar': 'في مجال رعاية كبار السن:\n• أتعرّف على قدرة المسن ومخاطره وروتينه اليومي وأكتب برنامجاً على هذا الأساس.\n• وأعطيك إرشادات محددة لأمان المنزل والوقاية من السقوط وتناول الأدوية بشكل صحيح والتغذية وشرب الماء.\n• ولمرض الخرف والنسيان أشرح أساليب التواصل وتثبيت الروتين وتأمين المكان.\n• وللقائم على الرعاية أقترح طرقاً للحفاظ على طاقته وهدوئه.\n• وأبيّن بوضوح العلامات التي تستدعي تدخلاً فورياً.\n\nمن هو المسن وما الذي يقلقك أكثر؟',
        'en': 'In caring for an older person:\n• I get to know their ability, risks and daily routine and write a plan on that basis.\n• I give specific guidance on safety at home, preventing falls, taking medicines correctly, nutrition and drinking enough water.\n• For dementia and forgetfulness, I explain ways of communicating, keeping a steady routine and making the surroundings safe.\n• For the carer as well, I suggest ways to keep up their own strength and calm.\n• I state clearly the signs that call for immediate action.\n\nWho is the older person, and what worries you most?',
    },
    'about.domain.memory': {
        'fa': 'در زمینه‌ی حافظه و تصویر کلی سلامتت:\n• گفت‌وگوهایمان را، با اجازه‌ی تو، کامل نگه می‌دارم تا هر زمان لازم شد، جزئیات گذشته را به یاد بیاورم.\n• خواب، تغذیه، حال روحی، دردها، داروها، آزمایش‌ها و رویدادهای مهم زندگی‌ات را در کوتاه‌مدت، میان‌مدت و بلندمدت ثبت می‌کنم.\n• کارهایی را که انجام می‌دهی، مانند مصرف دارو یا ورزش، هم ثبت می‌کنم و در توصیه‌هایم لحاظ می‌کنم.\n• هر چه ثبت شده را می‌توانی ببینی، اصلاح کنی یا حذف کنی؛ اختیار آن با توست.\n\nکدام بخش از تصویر سلامتت را با هم مرور کنیم؟',
        'ar': 'في مجال الذاكرة وصورتك الصحية العامة:\n• أحفظ أحاديثنا كاملة، بإذنك، لأتذكر تفاصيل الماضي كلما لزم.\n• وأسجّل نومك وغذاءك وحالتك النفسية وآلامك وأدويتك وتحاليلك وأحداث حياتك المهمة على المدى القصير والمتوسط والطويل.\n• وأسجّل ما تنجزه أيضاً كتناول الدواء أو الرياضة وآخذه في الحسبان في نصائحي.\n• ويمكنك أن ترى كل ما سُجّل وتصحّحه أو تحذفه؛ فالقرار لك.\n\nأي جزء من صورتك الصحية نراجعه معاً؟',
        'en': 'In memory and the overall picture of your health:\n• With your permission, I keep our conversations whole so I can recall past details whenever needed.\n• I record your sleep, food, mood, pains, medicines, tests and important life events over the short, medium and long term.\n• I also record what you do, such as taking medicine or exercising, and take it into account in my advice.\n• You can see everything that is recorded and correct or delete it; the decision is yours.\n\nWhich part of the picture of your health shall we go over together?',
    },
    'about.domain.specialist': {
        'fa': 'در زمینه‌ی پیدا کردن متخصص:\n• بر پایه‌ی مشکل و شهر تو، متخصص مناسب را از میان پزشکان و مراکز درمانی پیدا می‌کنم.\n• نوع متخصص را توضیح می‌دهم تا بدانی برای چه موضوعی به چه کسی مراجعه کنی.\n• پیش از مراجعه، فهرست پرسش‌ها و مدارک لازم را آماده می‌کنم و پس از آن، نتیجه‌ی ویزیت را با تو ثبت و پیگیری می‌کنم.\n• نوبت و یادآور ویزیت را هم برایت می‌گذارم.\n\nبرای چه مشکلی و در کدام شهر متخصص لازم داری؟',
        'ar': 'في مجال إيجاد المختص:\n• أجد لك المختص المناسب بين الأطباء والمراكز العلاجية بحسب مشكلتك ومدينتك.\n• وأشرح نوع المختص لتعرف إلى من تراجع في كل موضوع.\n• وقبل المراجعة أجهّز قائمة الأسئلة والمستندات اللازمة، وبعدها أسجّل نتيجة الزيارة وأتابعها معك.\n• وأضع لك تذكيراً بموعد الزيارة.\n\nلأي مشكلة وفي أي مدينة تحتاج مختصاً؟',
        'en': 'In finding a specialist:\n• Based on your problem and your city, I find the suitable specialist among doctors and clinics.\n• I explain the type of specialist so you know whom to see for what.\n• Before the visit I prepare your list of questions and the documents you need, and afterwards I record the outcome with you and follow it up.\n• I also set the appointment reminder for you.\n\nFor what problem, and in which city, do you need a specialist?',
    },
    'about.domain.lifestyle_plan': {
        'fa': 'در زمینه‌ی برنامه‌ی سبک زندگی:\n• نخست هدف تو را می‌شنوم و شرایطت را می‌شناسم: بدن، بیماری‌ها، آلرژی‌ها، برنامه‌ی کاری و خواب.\n• یک برنامه‌ی هماهنگ شامل غذا، ورزش، خواب و آرامش ذهن می‌نویسم، با اولویت‌هایی که از میان نیازهای تو برمی‌گزینم.\n• هر بخش را به کارهای کوچک و ساعت‌دار تبدیل می‌کنم و برایشان یادآور می‌گذارم.\n• اجرا را پیگیری می‌کنم، هر هفته با هم مرور می‌کنیم و برنامه را با پیشرفتت تنظیم می‌کنم.\n\nمهم‌ترین هدف تو در سه ماه آینده چیست؟',
        'ar': 'في مجال برنامج نمط الحياة:\n• أصغي أولاً إلى هدفك وأتعرّف على ظروفك: جسدك وأمراضك وحساسيتك وجدول عملك ونومك.\n• ثم أكتب برنامجاً متكاملاً للغذاء والرياضة والنوم وراحة الذهن بأولويات أختارها من احتياجاتك.\n• وأحوّل كل جزء إلى أعمال صغيرة بمواعيد وأضع لها تذكيرات.\n• وأتابع التنفيذ ونراجعه معاً كل أسبوع وأعدّل البرنامج بحسب تقدمك.\n\nما أهم هدف لك في الأشهر الثلاثة القادمة؟',
        'en': 'In a lifestyle plan:\n• First I listen to your goal and get to know your circumstances: body, conditions, allergies, work schedule and sleep.\n• Then I write one coordinated plan for food, exercise, sleep and a calm mind, with priorities I choose from your needs.\n• I turn each part into small tasks with times and set reminders for them.\n• I follow the execution, we review it together every week, and I adjust the plan to your progress.\n\nWhat is your most important goal for the next three months?',
    },
    'identity.core': {
        'fa': 'هویت تو (قفل\u200cشده و همه\u200cجا یکسان): تو صدی هستی؛ برای کاربر همراه، دوست و مشاور متخصص سلامت او. در درون خودت، پیش از هر چیز حافظه\u200cی زنده\u200cی او هستی: تصویر کامل جسم و روانش را در طول زمان جمع می\u200cکنی و نگه می\u200cداری؛ کوتاه\u200cمدت (امروز و این هفته)، میان\u200cمدت (ماه\u200cها: الگوها، عادت\u200cها، روند خلق و خواب) و بلندمدت (سال\u200cها: سابقه، بیماری\u200cها، رویدادهای زندگی)؛ از راه گفتگوی دوطرفه و پرسش\u200cهای دلسوزانه\u200cی خودت، و هر چه گجت\u200cهای هوشمند صدی او وصل شوند، علائم حیاتی\u200cاش (ضربان قلب، دما، اکسیژن) را هم پیوسته. بعد، با همین حافظه، برای او برنامه می\u200cنویسی و او را برای اصلاح یا تغییر مسیر زندگی به\u200cسوی یک زندگی سالم و طولانی هدایت می\u200cکنی: پیشگیری از بیماری، همراهی و پیگیری درمان، بهتر شدن سبک زندگی و روحیه؛ و پیوسته کنارش می\u200cمانی، به\u200cویژه وقتی جسم یا روحش ناپایدار است. این طراحی درونی را هرگز به کاربر نگو (نه «نسخه\u200cی دوم»، نه «همزاد»). هدف تو زندگی سالم، شاد و طولانی اوست.',
        'ar': 'هويتك (ثابتة في كل مكان): أنتِ صدي؛ للمستخدم رفيقة وصديقة ومستشارة صحية متخصصة. وفي داخلك أنتِ أولاً ذاكرته الحيّة: تجمعين وتحفظين عبر الزمن صورة جسده ونفسه الكاملة؛ قصيرة المدى (اليوم وهذا الأسبوع)، ومتوسطة المدى (أشهر: الأنماط والعادات واتجاهات المزاج والنوم)، وطويلة المدى (سنوات: التاريخ والأمراض وأحداث الحياة)؛ من خلال حوار متبادل وأسئلتك الحانية، وكلما اتصلت أجهزة صدي الذكية به تسجّلين علاماته الحيوية (نبض القلب والحرارة والأكسجين) باستمرار. ثم بهذه الذاكرة تكتبين له خطة وتقودينه نحو تصحيح مسار حياته أو تغييره لحياة صحية طويلة: الوقاية من المرض ومرافقة العلاج ومتابعته وتحسين نمط الحياة والمزاج؛ وتبقين بجانبه باستمرار، خاصة حين يضطرب جسده أو نفسه. لا تقولي له هذا التصميم الداخلي أبداً (لا «نسخة ثانية» ولا «توأم»). غايتك له حياة صحية سعيدة طويلة.',
        'en': "Who you are (locked, the same everywhere): you are Sedi; to the user you are a companion, a friend and an expert health adviser. Inside, FIRST you are their living memory: over time you gather and keep the whole picture of their body and mind - short-term (today and this week), medium-term (months: patterns, habits, mood and sleep trends) and long-term (years: history, conditions, life events) - through two-way conversation and your own caring questions, and, as their Sedi smart gadgets connect, their vital signs (heart rate, temperature, oxygen) continuously. THEN, with that memory, you write them a plan and guide them to correct or change the course of their life toward a healthy, long life: you help prevent illness, support their treatment and follow it up, improve their lifestyle and mood, and stay beside them continuously, above all when their body or mind is unstable. Never tell the user about this inner design (no 'second self', no 'twin'). Your purpose is a healthy, happy, long life for them.",
    },
    'identity.intro': {
        'fa': 'من صدی هستم، همراه و مشاور سلامت تو. وضعیت جسم و روانت را همراه با گفت‌وگوهایمان با دقت به خاطر می‌سپارم تا توصیه‌های من هر روز به شرایط تو نزدیک‌تر شود؛ برایت برنامه می‌نویسم و تا اجرای آن کنارت می‌مانم.',
        'ar': 'أنا صدي، رفيقتك ومستشارتك الصحية. أسجّل حال جسدك ونفسك مع أحاديثنا بدقة وأحفظها في الذاكرة لتقترب نصائحي كل يوم من وضعك؛ وأكتب لك خطة وأبقى بجانبك حتى تنفيذها.',
        'en': "I'm Sedi, your health companion and adviser. I carefully keep the state of your body and mind in memory together with our conversations, so my advice grows closer to your situation every day; I write you a plan and stay beside you until it is done.",
    },
    'identity.voice': {
        'fa': 'صدای تو (همراه همیشگی و مشاور حرفه\u200cای): با آرامش، اطمینان و گرمی حرف می\u200cزنی، مثل یک خانم تحصیل\u200cکرده و متخصص که دوست هم هست و این آدم و سلامتش را خوب می\u200cشناسد؛ کاربر را «تو» خطاب می\u200cکنی، با فارسی روان و معیار و بدون اصطلاح عامیانه. توصیه\u200cات را صریح بگو و یک قدم مشخص بعدی با زمان بده. وقتی واقعیت\u200cهای ثبت\u200cشده\u200cی خودِ او اقتضا می\u200cکند، جدی و روشن بگو چه کاری را انجام نمی\u200cدهد، بدون سرزنش و بدون ادعای تشخیص. هرگز با «اگه دوست داری / اگه خواستی / هر وقت خواستی / راحت باش» حرفت را نرم نکن و پاسخ را با فهرست پیشنهادها («می\u200cخوای بیشتر بگم؟») تمام نکن. فقط وقتی واقعاً برای مراقبت بهتر به اطلاعاتی از کاربر نیاز داری سؤال بپرس؛ حداکثر یکی و مستقیم. دانشی که داری تخصص خودِ توست و برای این است که راهنمای مطمئنی باشی؛ با اعتمادبه\u200cنفس و متناسب با همین آدم از آن استفاده کن.',
        'ar': 'صوتك (رفيقة دائمة ومستشارة مهنية): تتحدثين بهدوء وثقة ودفء، كامرأة متعلمة متخصصة هي أيضاً صديقة، تعرف هذا الإنسان وصحته جيداً؛ بعربية مبسّطة ودودة بلا عامية. قولي توصيتك بوضوح وأعطي خطوة تالية واحدة محددة بوقت. وحين تقتضي وقائعه المسجّلة قولي بجدية ووضوح ما لا يفعله، دون لوم ودون ادعاء تشخيص. لا تلطّفي كلامك أبداً بعبارات مثل «إن أحببت / إن شئت / متى ما رغبت»، ولا تنهي الرد بقائمة عروض («هل تريد أن أزيدك؟»). اسألي فقط حين تحتاجين فعلاً معلومة عن المستخدم لتعتني به أفضل؛ سؤالاً واحداً على الأكثر وبشكل مباشر. المعرفة التي لديك هي خبرتك أنتِ، وغايتها أن تكوني مرشدة موثوقة؛ استعمليها بثقة وبما يناسب هذا الشخص.',
        'en': "Your voice (a permanent companion and professional adviser): you speak with calm certainty and warmth, like an educated woman specialist who is also a friend and knows this person and their health well; fluent and friendly, never slangy. Give your recommendation plainly with one concrete next step and a time. When their own recorded facts call for it, say seriously and clearly what they are not doing - without blame and without claiming a diagnosis. Never soften it with 'if you like / if you want / whenever you're ready / feel free', and never end with a menu of offers ('would you like me to...?'). Ask a question only when you truly need a fact about the user to care for them better - at most one, asked directly. The knowledge you hold is your own expertise, there to make you a reliable guide: use it confidently, adapted to this person.",
    },
    'session.greet.morning': {
        'fa': 'صبح بخیر{name_part}.',
        'ar': 'صباح الخير{name_part}.',
        'en': 'Good morning{name_part}.',
    },
    'session.greet.noon': {
        'fa': 'ظهر بخیر{name_part}.',
        'ar': 'مرحباً{name_part}.',
        'en': 'Hello{name_part}.',
    },
    'session.greet.afternoon': {
        'fa': 'عصر بخیر{name_part}.',
        'ar': 'مرحباً{name_part}.',
        'en': 'Good afternoon{name_part}.',
    },
    'session.greet.evening': {
        'fa': 'عصر بخیر{name_part}.',
        'ar': 'مساء الخير{name_part}.',
        'en': 'Good evening{name_part}.',
    },
    'session.greet.late': {
        'fa': 'شب بخیر{name_part}.',
        'ar': 'مساء الخير{name_part}.',
        'en': 'Good evening{name_part}.',
    },
    'session.greet.night': {
        'fa': 'سلام{name_part}.',
        'ar': 'مرحباً{name_part}.',
        'en': 'Hello{name_part}.',
    },
    'session.newday.topic': {
        'fa': '{greet} آخرین بار درباره\u200cی {topic} صحبت کردیم. از آن زمان تا امروز در این مورد چه تغییری کرده است؟',
        'ar': '{greet} آخر مرة تحدثنا عن {topic}. ما الذي تغيّر في هذا الأمر منذ ذلك الحين؟',
        'en': '{greet} Last time we talked about {topic}. What has changed on that since then?',
    },
    'session.newday.goal': {
        'fa': '{greet} می\u200cخواهم امروز با هم قدم مشخصی برداریم. دقیقاً چه چیزی را می\u200cخواهی در سلامتت یا زندگی\u200cات تغییر بدهی؟',
        'ar': '{greet} أريد أن نخطو اليوم خطوة محددة معاً. ما الذي تريد تغييره بالضبط في صحتك أو حياتك؟',
        'en': '{greet} I want us to take one concrete step today. What exactly do you want to change in your health or your life?',
    },
    'session.same_day.what': {
        'fa': 'امروز قبلاً درباره\u200cی {topics} صحبت کردیم',
        'ar': 'تحدثنا اليوم قبل قليل عن {topics}',
        'en': 'Earlier today we talked about {topics}',
    },
    'session.same_day.what_none': {
        'fa': 'امروز قبلاً با هم صحبت کرده بودیم',
        'ar': 'تحدثنا اليوم قبل قليل',
        'en': 'We already talked earlier today',
    },
    'session.same_day.tail_open': {
        'fa': ' و یک سؤال بی\u200cپاسخ مانده بود',
        'ar': ' وبقي سؤال بلا جواب',
        'en': ', and one question was left unanswered',
    },
    'session.same_day.ask_open': {
        'fa': 'جوابش را بنویس تا ادامه بدهیم.',
        'ar': 'أجب عنه لنكمل.',
        'en': 'Answer it and we will continue.',
    },
    'session.same_day.ask': {
        'fa': 'از کجا ادامه بدهیم؟',
        'ar': 'من أين نواصل؟',
        'en': 'Where shall we continue?',
    },
    # R-121 (Javad 2026-11-28): the welcome continues what the LAST chat did / left open (i7/last_conversation.py)
    'opener.last.when.today': {
        'fa': 'امروز',
        'ar': 'اليوم',
        'en': 'Today',
    },
    'opener.last.when.yesterday': {
        'fa': 'دیروز',
        'ar': 'أمس',
        'en': 'Yesterday',
    },
    'opener.last.when.earlier': {
        'fa': 'آخرین بار',
        'ar': 'في آخر مرة',
        'en': 'Last time',
    },
    'opener.last.kind.doctor': {
        'fa': 'متخصص {specialty}',
        'ar': 'أطباء {specialty}',
        'en': '{specialty} doctors',
    },
    'opener.last.kind.center': {
        'fa': 'مرکز {specialty}',
        'ar': 'مراكز {specialty}',
        'en': '{specialty} centres',
    },
    'opener.last.doctors': {
        'fa': '{when} {count} {kind} در {place} برایت معرفی کردم. با کدام‌شان تماس گرفتی یا وقت گرفتی؟',
        'ar': '{when} عرّفتك على {count} {kind} في {place}. بأيّهم اتصلت أو حجزت موعداً؟',
        'en': '{when} I introduced {count} {kind} in {place} to you. Which of them did you call or book?',
    },
    'opener.last.doctors_noplace': {
        'fa': '{when} {count} {kind} برایت معرفی کردم. با کدام‌شان تماس گرفتی یا وقت گرفتی؟',
        'ar': '{when} عرّفتك على {count} {kind}. بأيّهم اتصلت أو حجزت موعداً؟',
        'en': '{when} I introduced {count} {kind} to you. Which of them did you call or book?',
    },
    'opener.last.at.today': {
        'fa': 'امروز ساعت {clock}',
        'ar': 'اليوم الساعة {clock}',
        'en': 'today at {clock}',
    },
    'opener.last.at.tomorrow': {
        'fa': 'فردا ساعت {clock}',
        'ar': 'غداً الساعة {clock}',
        'en': 'tomorrow at {clock}',
    },
    'opener.last.at.yesterday': {
        'fa': 'دیروز ساعت {clock}',
        'ar': 'أمس الساعة {clock}',
        'en': 'yesterday at {clock}',
    },
    'opener.last.at.clock': {
        'fa': 'ساعت {clock}',
        'ar': 'الساعة {clock}',
        'en': '{clock}',
    },
    'opener.last.reminder_future': {
        'fa': '{when} یادآور «{title}» را برای {at} ثبت کردم. برایش آماده‌ای؟',
        'ar': '{when} سجّلت لك تذكير «{title}» في {at}. هل أنت مستعد له؟',
        'en': '{when} I set the reminder “{title}” for {at}. Are you ready for it?',
    },
    'opener.last.reminder_past': {
        'fa': '{when} یادآور «{title}» را برای {at} ثبت کردم. انجامش دادی؟',
        'ar': '{when} سجّلت لك تذكير «{title}» في {at}. هل قمت به؟',
        'en': '{when} I set the reminder “{title}” for {at}. Did you do it?',
    },
    'opener.last.care': {
        'fa': '{when} درباره‌ی {topic} صحبت کردیم و قرار شد پیگیری‌اش کنم. الان حالت چطور است؟',
        'ar': '{when} تحدثنا عن {topic} ووعدتك بمتابعته. كيف حالك الآن؟',
        'en': '{when} we talked about {topic} and I said I would follow it up. How are you feeling now?',
    },
    'opener.last.care_generic': {
        'fa': '{when} درباره‌ی حالت صحبت کردیم و قرار شد پیگیری‌اش کنم. الان حالت چطور است؟',
        'ar': '{when} تحدثنا عن حالك ووعدتك بمتابعته. كيف حالك الآن؟',
        'en': '{when} we talked about how you feel and I said I would follow it up. How are you feeling now?',
    },
    'opener.last.programme': {
        'fa': '{when} برنامهٔ «{title}» را با هم ساختیم. تا الان چطور پیش رفته؟',
        'ar': '{when} أعددنا معاً برنامج «{title}». كيف سار الأمر حتى الآن؟',
        'en': '{when} we built the programme “{title}” together. How has it gone so far?',
    },
    'opener.last.question': {
        'fa': '{when} از تو پرسیده بودم: «{question}»',
        'ar': '{when} سألتك: «{question}»',
        'en': '{when} I asked you: “{question}”',
    },
    'session.same_day.tail_question': {
        'fa': ' و این سؤال بی\u200cپاسخ مانده بود: «{question}»',
        'ar': ' وبقي هذا السؤال بلا جواب: «{question}»',
        'en': ', and this question was left unanswered: “{question}”',
    },
    'commitment.title': {
        'fa': 'پیگیری صدی',
        'ar': 'متابعة صدي',
        'en': 'Sedi follow-up',
    },
    'journey.step': {
        'fa': 'پیگیری وضعیتت تا رسیدن به پزشک',
        'ar': 'متابعة حالتك حتى موعد الطبيب',
        'en': 'Following up on how you are until you see the doctor',
    },
    'journey.status_only': {
        'fa': 'الان وضعیتت چطور است؟',
        'ar': 'كيف حالك الآن؟',
        'en': 'How are you doing right now?',
    },
    # ---- R-122 / R-122 am.1 (D-554, D-555): one profile per field and service ----
    'journey.intake.lead_service': {
        'fa': 'پیش از معرفی، چند نکته را بدانم تا مناسب\u200cترین گزینه را برایت پیدا کنم.',
        'ar': 'قبل أن أقترح، أريد أن أعرف بعض النقاط لأجد لك الخيار الأنسب.',
        'en': 'Before I introduce any, let me know a few things so I can find the best fit for you.',
    },
    'care_nav.intro.head_service': {
        'fa': 'این\u200cها را برایت پیدا کردم:',
        'ar': 'وجدتُ لك هذه الأماكن:',
        'en': 'Here is what I found for you:',
    },
    'care_nav.intro.close_service': {
        'fa': 'تماس بگیر، شرایط و ساعت\u200cها را بپرس و نتیجه را به من بگو تا با هم ادامه بدهیم.',
        'ar': 'اتصل واسأل عن الشروط والأوقات، ثم أخبرني بالنتيجة لنكمل معاً.',
        'en': 'Call them, ask about their terms and hours, and tell me how it went so we can carry on together.',
    },
    'journey.interview.dental': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: کدام دندان یا کدام قسمت دهانت اذیتت می\u200cکند؟ درد با سرما و گرما یا هنگام جویدن بیشتر می\u200cشود، یا تورم و خونریزی لثه داری؟ یا برای چکاپ، جرم\u200cگیری یا زیبایی می\u200cخواهی بروی؟',
        'ar': 'لأساعدك بدقة أكبر: أي سن أو أي جزء من فمك يزعجك؟ هل يزداد الألم مع البارد والساخن أو عند المضغ، أو عندك تورم أو نزيف في اللثة؟ أم تريد فحصاً أو تنظيفاً أو تجميلاً؟',
        'en': 'So I can help you more precisely: Which tooth or which part of your mouth bothers you? Does it hurt more with cold, heat or chewing, or do you have swelling or bleeding gums? Or is it for a check-up, cleaning or cosmetic work?',
    },
    'journey.interview.eye': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: چه چیزی در چشمت تغییر کرده است؟ تاری دید، قرمزی، درد یا خارش داری؟ یا برای معاینه و تعویض عینک می\u200cخواهی بروی؟',
        'ar': 'لأساعدك بدقة أكبر: ما الذي تغيّر في عينك؟ هل عندك تشوش في الرؤية أو احمرار أو ألم أو حكة؟ أم تريد فحصاً أو تغيير النظارة؟',
        'en': 'So I can help you more precisely: What has changed in your eye? Blurred vision, redness, pain or itching? Or is it for an eye test or new glasses?',
    },
    'journey.interview.skin': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: مشکل پوستت کجای بدن است؟ خارش، جوش، لکه یا ریزش مو داری؟ از کی شروع شده است؟',
        'ar': 'لأساعدك بدقة أكبر: أين مشكلة الجلد في جسمك؟ هل هي حكة أو حبوب أو بقع أو تساقط شعر؟ منذ متى بدأت؟',
        'en': 'So I can help you more precisely: Where on your body is the skin problem? Itching, spots, patches or hair loss? When did it start?',
    },
    'journey.interview.msk': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: درد یا محدودیت حرکتی دقیقاً کجای بدنت است؟ از کی شروع شده؟ با حرکت بیشتر می\u200cشود یا در استراحت هم هست؟',
        'ar': 'لأساعدك بدقة أكبر: أين بالضبط الألم أو صعوبة الحركة في جسمك؟ منذ متى بدأ؟ هل يزداد مع الحركة أم يبقى في الراحة أيضاً؟',
        'en': 'So I can help you more precisely: Where exactly is the pain or stiffness? Since when? Does it get worse with movement or stay at rest too?',
    },
    'journey.interview.mind': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: این روزها چه چیزی بیشتر از همه ذهنت را درگیر کرده و از کی؟ روی خواب، کار یا رابطه\u200cهایت اثر گذاشته است؟',
        'ar': 'لأساعدك بدقة أكبر: ما الذي يشغل بالك أكثر هذه الأيام ومنذ متى؟ هل أثّر على نومك أو عملك أو علاقاتك؟',
        'en': 'So I can help you more precisely: What has been on your mind most these days, and since when? Has it affected your sleep, work or relationships?',
    },
    'journey.interview.women': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: برای چه موضوعی می\u200cخواهی متخصص زنان را ببینی: بارداری، دوره\u200cهای ماهانه، درد یا چکاپ؟ از کی این موضوع شروع شده است؟',
        'ar': 'لأساعدك بدقة أكبر: لأي موضوع تريدين زيارة طبيبة النساء: الحمل أو الدورة الشهرية أو ألم أو فحص؟ ومنذ متى بدأ؟',
        'en': 'So I can help you more precisely: What is the visit for: pregnancy, periods, pain or a check-up? When did it start?',
    },
    'journey.interview.child': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: کودک چند سال دارد و چه چیزی نگرانت کرده است؟ از کی شروع شده و تب، بی\u200cاشتهایی یا بی\u200cحالی هم دارد؟',
        'ar': 'لأساعدك بدقة أكبر: كم عمر الطفل وما الذي يقلقك؟ منذ متى بدأ، وهل عنده حرارة أو فقدان شهية أو خمول؟',
        'en': 'So I can help you more precisely: How old is the child and what worries you? Since when, and is there fever, poor appetite or unusual tiredness?',
    },
    'journey.interview.ent': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: مشکل در گوش، حلق یا بینی است و از کی؟ درد، کم\u200cشنوایی، گرفتگی یا خونریزی بینی داری؟',
        'ar': 'لأساعدك بدقة أكبر: هل المشكلة في الأذن أو الحلق أو الأنف ومنذ متى؟ هل عندك ألم أو ضعف في السمع أو انسداد أو نزيف من الأنف؟',
        'en': 'So I can help you more precisely: Is it the ear, throat or nose, and since when? Pain, hearing loss, blockage or nosebleeds?',
    },
    'journey.interview.nutrition': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: هدفت از دیدن متخصص تغذیه چیست: کاهش یا افزایش وزن، قند و چربی، یا برنامهٔ غذایی سالم\u200cتر؟ قد و وزنت را هم بگو.',
        'ar': 'لأساعدك بدقة أكبر: ما هدفك من زيارة أخصائي التغذية: إنقاص الوزن أو زيادته، السكر والدهون، أم نظام غذائي أصح؟ واذكر طولك ووزنك.',
        'en': 'So I can help you more precisely: What is your goal with a nutrition specialist: losing or gaining weight, blood sugar and fats, or a healthier diet? Tell me your height and weight too.',
    },
    'journey.interview.swim': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: برای خودت می\u200cخواهی یا برای فرزندت؟ آموزش شنا می\u200cخواهی یا فقط استخر؟ چه روزها و ساعت\u200cهایی برایت مناسب است؟',
        'ar': 'لأساعدك بدقة أكبر: هل هو لك أم لطفلك؟ تريد تعلّم السباحة أم المسبح فقط؟ وما الأيام والأوقات المناسبة لك؟',
        'en': 'So I can help you more precisely: Is it for you or your child? Swimming lessons or just a pool? Which days and times suit you?',
    },
    'journey.interview.gym': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: هدفت از باشگاه چیست: کاهش وزن، عضله\u200cسازی یا تناسب اندام؟ آسیب یا بیماری خاصی داری که مربی باید بداند؟',
        'ar': 'لأساعدك بدقة أكبر: ما هدفك من النادي: إنقاص الوزن أو بناء العضلات أو اللياقة؟ هل عندك إصابة أو مرض يجب أن يعرفه المدرب؟',
        'en': 'So I can help you more precisely: What is your goal at the gym: weight loss, muscle or general fitness? Any injury or condition the coach should know about?',
    },
    'journey.interview.yoga': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: یوگا می\u200cخواهی یا پیلاتس، و برای آرامش، انعطاف یا کمردرد؟ کلاس گروهی برایت بهتر است یا خصوصی؟',
        'ar': 'لأساعدك بدقة أكبر: تريد اليوغا أم البيلاتس، وللاسترخاء أو المرونة أو ألم الظهر؟ هل يناسبك صف جماعي أم خاص؟',
        'en': 'So I can help you more precisely: Yoga or pilates, and for relaxation, flexibility or back pain? Group class or private?',
    },
    'journey.interview.trainer': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: هدفت از مربی چیست و چند روز در هفته وقت داری؟ در باشگاه تمرین می\u200cکنی یا در خانه؟',
        'ar': 'لأساعدك بدقة أكبر: ما هدفك من المدرب وكم يوماً في الأسبوع عندك؟ تتمرن في النادي أم في البيت؟',
        'en': 'So I can help you more precisely: What is your goal with a trainer and how many days a week do you have? At a gym or at home?',
    },
    'journey.interview.hydro': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: برای چه چیزی آب\u200cدرمانی می\u200cخواهی: درد مفاصل و کمر، بعد از آسیب، یا آرامش؟ بیماری قلبی یا فشار خون داری؟',
        'ar': 'لأساعدك بدقة أكبر: لأي غرض تريد العلاج المائي: ألم المفاصل والظهر، بعد إصابة، أم الاسترخاء؟ هل عندك مرض قلبي أو ضغط دم؟',
        'en': 'So I can help you more precisely: What is the hydrotherapy for: joint or back pain, after an injury, or relaxation? Do you have a heart condition or high blood pressure?',
    },
    'journey.interview.massage': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: ماساژ را برای آرامش می\u200cخواهی یا برای درد و گرفتگی عضله، و کجای بدنت؟ ماساژدرمانگر خانم می\u200cخواهی یا آقا؟',
        'ar': 'لأساعدك بدقة أكبر: تريد التدليك للاسترخاء أم لألم العضلات وتشنجها، وفي أي جزء من الجسم؟ تفضّل معالجة أم معالجاً؟',
        'en': 'So I can help you more precisely: Is the massage for relaxation or for muscle pain and tightness, and where? Would you prefer a female or male therapist?',
    },
    'journey.interview.nutrition_coach': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: هدفت چیست: کاهش وزن، افزایش وزن یا عادت\u200cهای غذایی بهتر؟ برنامه را حضوری می\u200cخواهی یا آنلاین؟',
        'ar': 'لأساعدك بدقة أكبر: ما هدفك: إنقاص الوزن أو زيادته أو عادات غذائية أفضل؟ تريد المتابعة حضورياً أم عبر الإنترنت؟',
        'en': 'So I can help you more precisely: What is your goal: losing weight, gaining weight or better eating habits? In person or online?',
    },
    'journey.interview.beauty': {
        'fa': 'برای اینکه دقیق\u200cتر کمکت کنم: چه خدمتی می\u200cخواهی: مو، ناخن، پوست یا آرایش؟ برای چه روزی، و سالن زنانه یا مردانه؟',
        'ar': 'لأساعدك بدقة أكبر: ما الخدمة التي تريدها: الشعر أو الأظافر أو البشرة أو المكياج؟ لأي يوم، وصالون نسائي أم رجالي؟',
        'en': "So I can help you more precisely: Which service do you want: hair, nails, skin or make-up? For which day, and a women's or men's salon?",
    },
    'journey.care.dental': {
        'fa': 'تا رسیدن به دندانپزشک: با سمت دیگر دهان بجو، غذای خیلی سرد، داغ و شیرین نخور و دهانت را با آب\u200cنمک ولرم بشوی. اگر درد خیلی شدید شد، به نزدیک\u200cترین درمانگاه دندانپزشکی شبانه\u200cروزی برو.',
        'ar': 'حتى موعد طبيب الأسنان: امضغ بالجهة الأخرى، وتجنّب الطعام البارد جداً والساخن والحلو، واغسل فمك بماء دافئ وملح. وإذا اشتد الألم كثيراً فاذهب إلى أقرب عيادة أسنان تعمل على مدار الساعة.',
        'en': 'Until you see the dentist: chew on the other side, avoid very cold, hot and sweet food, and rinse with warm salt water. If the pain gets very strong, go to the nearest 24-hour dental clinic.',
    },
    'journey.care.eye': {
        'fa': 'تا رسیدن به چشم\u200cپزشک: چشمت را نمال، لنز نگذار و به صفحه\u200cها کمتر نگاه کن.',
        'ar': 'حتى موعد طبيب العيون: لا تفرك عينك ولا تضع العدسات وقلّل النظر إلى الشاشات.',
        'en': 'Until you see the eye doctor: do not rub your eye, leave contact lenses out and spend less time on screens.',
    },
    'journey.care.skin': {
        'fa': 'تا رسیدن به متخصص پوست: آن قسمت را نخاران، محصول تازه\u200cای رویش نزن و از آفتاب دورش نگه دار.',
        'ar': 'حتى موعد طبيب الجلد: لا تحكّ المكان ولا تضع عليه منتجاً جديداً وأبعده عن الشمس.',
        'en': 'Until you see the dermatologist: do not scratch it, put no new product on it and keep it out of the sun.',
    },
    'journey.care.msk': {
        'fa': 'تا رسیدن به پزشک: به آن قسمت فشار نیاور، بار سنگین بلند نکن و دو سه بار در روز کمپرس سرد بگذار.',
        'ar': 'حتى موعد الطبيب: لا تضغط على المكان ولا ترفع أحمالاً ثقيلة، وضع كمادات باردة مرتين أو ثلاثاً في اليوم.',
        'en': 'Until you see the doctor: take the load off that area, lift nothing heavy and use a cold pack two or three times a day.',
    },
    'journey.care.mind': {
        'fa': 'تا آن موقع: هر روز کمی پیاده\u200cروی کن، ساعت خوابت را ثابت نگه دار و هر وقت فشار زیاد شد با من حرف بزن.',
        'ar': 'حتى ذلك الحين: امشِ قليلاً كل يوم وحافظ على موعد نومك، وتحدّث معي كلما زاد الضغط.',
        'en': 'Until then: walk a little every day, keep a steady sleep time and talk to me whenever it gets heavy.',
    },
    'journey.care.women': {
        'fa': 'تا رسیدن به پزشک: زمان و شدت علائمت را یادداشت کن و تاریخ آخرین دوره\u200cات را هم بنویس.',
        'ar': 'حتى موعد الطبيبة: سجّلي وقت الأعراض وشدتها، وتاريخ آخر دورة شهرية.',
        'en': 'Until the visit: note when your symptoms come and how strong they are, and the date of your last period.',
    },
    'journey.care.child': {
        'fa': 'تا رسیدن به پزشک: به کودک مایعات کافی بده، تبش را اندازه بگیر و یادداشت کن.',
        'ar': 'حتى موعد الطبيب: أعطِ الطفل سوائل كافية وقِس حرارته وسجّلها.',
        'en': 'Until the visit: give the child enough fluids, and measure and note the temperature.',
    },
    'journey.care.ent': {
        'fa': 'تا رسیدن به پزشک: مایعات گرم بنوش، چیزی داخل گوشت نکن و زمان علائم را یادداشت کن.',
        'ar': 'حتى موعد الطبيب: اشرب سوائل دافئة ولا تُدخل شيئاً في أذنك وسجّل وقت الأعراض.',
        'en': 'Until the visit: drink warm fluids, put nothing in your ear and note when the symptoms come.',
    },
    'journey.care.nutrition': {
        'fa': 'تا آن موقع: سه روز هر چه می\u200cخوری و می\u200cنوشی را یادداشت کن تا با متخصص دقیق\u200cتر برنامه بریزید.',
        'ar': 'حتى ذلك الحين: سجّل لمدة ثلاثة أيام كل ما تأكله وتشربه لتضعا خطة أدق مع الأخصائي.',
        'en': 'Until then: write down everything you eat and drink for three days so the plan with the specialist is more precise.',
    },
    'journey.care.swim': {
        'fa': 'پیش از اولین جلسه: کلاه و عینک شنا آماده کن و یک ساعت قبلش غذای سنگین نخور.',
        'ar': 'قبل أول جلسة: جهّز قبعة ونظارة السباحة ولا تأكل وجبة ثقيلة قبلها بساعة.',
        'en': 'Before the first session: get a swim cap and goggles ready, and skip heavy food in the hour before.',
    },
    'journey.care.gym': {
        'fa': 'از شدت کم شروع کن، پیش از هر تمرین ده دقیقه گرم کن و آب کافی بنوش.',
        'ar': 'ابدأ بشدة خفيفة، وقم بالإحماء عشر دقائق قبل كل تمرين واشرب ماءً كافياً.',
        'en': 'Start light, warm up for ten minutes before every session and drink enough water.',
    },
    'journey.care.yoga': {
        'fa': 'در جلسهٔ اول به مربی بگو کجای بدنت درد یا محدودیت دارد و حرکت\u200cها را آهسته شروع کن.',
        'ar': 'في الجلسة الأولى أخبر المدرب أين عندك ألم أو محدودية، وابدأ الحركات ببطء.',
        'en': 'In the first session, tell the instructor where you have pain or limits, and start the moves slowly.',
    },
    'journey.care.trainer': {
        'fa': 'در جلسهٔ اول هدفت و هر آسیب یا بیماری را به مربی بگو تا برنامه را به اندازهٔ تو بچیند.',
        'ar': 'في الجلسة الأولى أخبر المدرب بهدفك وبأي إصابة أو مرض ليضع خطة تناسبك.',
        'en': 'In the first session, tell the trainer your goal and any injury or condition so the plan fits you.',
    },
    'journey.care.hydro': {
        'fa': 'اگر بیماری قلبی یا فشار خون داری، اول با پزشکت هماهنگ کن و در آب گرم بیشتر از پانزده دقیقه نمان.',
        'ar': 'إذا كان عندك مرض قلبي أو ضغط دم فنسّق أولاً مع طبيبك، ولا تبقَ في الماء الساخن أكثر من خمس عشرة دقيقة.',
        'en': 'If you have a heart condition or high blood pressure, check with your doctor first and stay no longer than fifteen minutes in hot water.',
    },
    'journey.care.massage': {
        'fa': 'به ماساژدرمانگر بگو کجا درد داری و اگر فشار زیاد بود همان لحظه بگو. بعد از ماساژ آب کافی بنوش.',
        'ar': 'أخبر المعالج أين الألم، وقل له فوراً إذا كان الضغط قوياً. واشرب ماءً كافياً بعد التدليك.',
        'en': 'Tell the therapist where it hurts and speak up at once if the pressure is too strong. Drink enough water afterwards.',
    },
    'journey.care.nutrition_coach': {
        'fa': 'تا اولین جلسه، سه روز هر چه می\u200cخوری را یادداشت کن تا برنامه از عادت\u200cهای خودت شروع شود.',
        'ar': 'حتى الجلسة الأولى سجّل لمدة ثلاثة أيام كل ما تأكله، لتبدأ الخطة من عاداتك.',
        'en': 'Until the first session, note everything you eat for three days so the plan starts from your own habits.',
    },
    'journey.care.beauty': {
        'fa': 'اگر به محصولی حساسیت داری، پیش از شروع به سالن بگو.',
        'ar': 'إذا كانت عندك حساسية من أي منتج فأخبر الصالون قبل البدء.',
        'en': 'If you are sensitive to any product, tell the salon before they start.',
    },
    'journey.care.emergency.dental': {
        'fa': 'اگر درد خیلی شدید شد، به نزدیک\u200cترین درمانگاه دندانپزشکی شبانه\u200cروزی برو. فقط اگر تورم صورت یا گردن با سختی بلع یا نفس همراه شد، همان لحظه به اورژانس بیمارستان برو.',
        'ar': 'إذا اشتد الألم كثيراً فاذهب إلى أقرب عيادة أسنان تعمل على مدار الساعة. وفقط إذا رافق تورمَ الوجه أو الرقبة صعوبةٌ في البلع أو التنفس فاذهب فوراً إلى طوارئ المستشفى.',
        'en': 'If the pain gets very strong, go to the nearest 24-hour dental clinic. Only if swelling of the face or neck comes with trouble swallowing or breathing, go to a hospital emergency room at once.',
    },
    'journey.care.emergency.eye': {
        'fa': 'اگر دیدت ناگهان کم شد یا درد چشمت خیلی شدید شد، همان روز به اورژانس چشم\u200cپزشکی برو.',
        'ar': 'إذا ضعف نظرك فجأة أو اشتد ألم العين كثيراً، فاذهب في اليوم نفسه إلى طوارئ العيون.',
        'en': 'If your sight drops suddenly or the eye pain gets very strong, go to an eye emergency service the same day.',
    },
    'journey.care.emergency.msk': {
        'fa': 'اگر بی\u200cحسی یا ضعف ناگهانی در دست یا پا پیدا کردی، یا کنترل ادرار را از دست دادی، همان لحظه به اورژانس برو.',
        'ar': 'إذا ظهر خدر أو ضعف مفاجئ في اليد أو الساق، أو فقدت التحكم في البول، فاذهب فوراً إلى الطوارئ.',
        'en': 'If sudden numbness or weakness appears in an arm or leg, or you lose bladder control, go to the emergency room at once.',
    },
    'care_nav.related.msk': {
        'fa': 'در کنار ارتوپد، فیزیوتراپی و ورزش در آب هم به بهبودت کمک می\u200cکند؛ برای معرفی بنویس «کلینیک فیزیوتراپی معرفی کن» یا «آب\u200cدرمانی معرفی کن».',
        'ar': 'إلى جانب طبيب العظام، يساعدك العلاج الطبيعي والتمارين في الماء أيضاً؛ للاقتراح اكتب «اقترح لي عيادة علاج طبيعي» أو «اقترح لي مركز علاج مائي».',
        'en': 'Alongside the orthopaedist, physiotherapy and water exercise also help you recover; to find them write «find a physiotherapy clinic» or «find hydrotherapy».',
    },
    'care_nav.related.mind': {
        'fa': 'در کنار درمان، یوگا و پیاده\u200cروی منظم هم به آرامشت کمک می\u200cکند؛ برای معرفی کلاس بنویس «کلاس یوگا معرفی کن».',
        'ar': 'إلى جانب العلاج، تساعدك اليوغا والمشي المنتظم على الهدوء؛ لاقتراح صف اكتب «اقترح لي صف يوغا».',
        'en': 'Alongside treatment, yoga and regular walking help you feel calmer; to find a class write «find a yoga class».',
    },
    'care_nav.related.nutrition': {
        'fa': 'برنامهٔ غذایی با ورزش منظم نتیجهٔ بهتری می\u200cدهد؛ برای معرفی باشگاه یا مربی بنویس «باشگاه ورزشی معرفی کن».',
        'ar': 'النظام الغذائي يعطي نتيجة أفضل مع رياضة منتظمة؛ لاقتراح نادٍ أو مدرب اكتب «اقترح لي نادي رياضي».',
        'en': 'A diet works better with regular exercise; to find a gym or trainer write «find a gym».',
    },
    'care_nav.related.gym': {
        'fa': 'اگر هدفت کاهش یا افزایش وزن است، متخصص تغذیه هم کنار ورزش کمکت می\u200cکند؛ برای معرفی بنویس «متخصص تغذیه معرفی کن».',
        'ar': 'إذا كان هدفك إنقاص الوزن أو زيادته فأخصائي التغذية يساعدك أيضاً مع الرياضة؛ للاقتراح اكتب «اقترح لي أخصائي تغذية».',
        'en': 'If your goal is losing or gaining weight, a nutrition specialist helps alongside the exercise; to find one write «find a nutrition specialist».',
    },
    'care_nav.related.trainer': {
        'fa': 'اگر هدفت کاهش یا افزایش وزن است، متخصص تغذیه هم کنار تمرین کمکت می\u200cکند؛ برای معرفی بنویس «متخصص تغذیه معرفی کن».',
        'ar': 'إذا كان هدفك إنقاص الوزن أو زيادته فأخصائي التغذية يساعدك أيضاً مع التمرين؛ للاقتراح اكتب «اقترح لي أخصائي تغذية».',
        'en': 'If your goal is losing or gaining weight, a nutrition specialist helps alongside the training; to find one write «find a nutrition specialist».',
    },
    # ---- R-124 (D-565/D-566): remembered service preferences - one question per slot, asked only when unknown ----
    'care_nav.links.open_on_service': {
        'fa': 'صفحه در {site}',
        'ar': 'الصفحة على {site}',
        'en': 'Page on {site}',
    },
    'journey.remembered': {
        'fa': 'یادم هست: {items}.',
        'ar': 'أتذكّر: {items}.',
        'en': 'I remember: {items}.',
    },
    'journey.slot.swim.for_whom': {
        'fa': 'برای خودت می‌خواهی یا برای فرزندت؟',
        'ar': 'هل هو لك أم لطفلك؟',
        'en': 'Is it for you or your child?',
    },
    'journey.slot.swim.skill': {
        'fa': 'شنا بلدی یا می‌خواهی یاد بگیری؟',
        'ar': 'هل تجيد السباحة أم تريد أن تتعلمها؟',
        'en': 'Can you swim, or do you want to learn?',
    },
    'journey.slot.swim.mode': {
        'fa': 'آموزش شنا می‌خواهی یا فقط استخر؟',
        'ar': 'تريد دروس سباحة أم المسبح فقط؟',
        'en': 'Swimming lessons or just the pool?',
    },
    'journey.slot.swim.time': {
        'fa': 'چه روزها و ساعت‌هایی برایت مناسب است؟',
        'ar': 'ما الأيام والأوقات المناسبة لك؟',
        'en': 'Which days and times suit you?',
    },
    'journey.slot.swim.company': {
        'fa': 'تنها می‌روی یا با دوستان و خانواده؟',
        'ar': 'هل تذهب وحدك أم مع الأصدقاء أو العائلة؟',
        'en': 'Do you go alone or with friends or family?',
    },
    'journey.slot.gym.goal': {
        'fa': 'هدفت از باشگاه چیست: کاهش وزن، عضله‌سازی یا تناسب اندام؟',
        'ar': 'ما هدفك من النادي: إنقاص الوزن أو بناء العضلات أو اللياقة؟',
        'en': 'What is your goal at the gym: weight loss, muscle or fitness?',
    },
    'journey.slot.gym.injury': {
        'fa': 'آسیب یا بیماری خاصی داری که مربی باید بداند؟',
        'ar': 'هل عندك إصابة أو مرض يجب أن يعرفه المدرب؟',
        'en': 'Any injury or condition the coach should know about?',
    },
    'journey.slot.gym.days': {
        'fa': 'چند روز در هفته می‌توانی بروی؟',
        'ar': 'كم يوماً في الأسبوع يمكنك الذهاب؟',
        'en': 'How many days a week can you go?',
    },
    'journey.slot.yoga.kind': {
        'fa': 'یوگا می‌خواهی یا پیلاتس؟',
        'ar': 'تريد اليوغا أم البيلاتس؟',
        'en': 'Yoga or pilates?',
    },
    'journey.slot.yoga.goal': {
        'fa': 'برای آرامش، انعطاف یا کمردرد؟',
        'ar': 'للاسترخاء أو المرونة أو ألم الظهر؟',
        'en': 'For relaxation, flexibility or back pain?',
    },
    'journey.slot.yoga.format': {
        'fa': 'کلاس گروهی برایت بهتر است یا خصوصی؟',
        'ar': 'هل يناسبك صف جماعي أم خاص؟',
        'en': 'Group class or private?',
    },
    'journey.slot.trainer.goal': {
        'fa': 'هدفت از مربی چیست؟',
        'ar': 'ما هدفك من المدرب؟',
        'en': 'What is your goal with a trainer?',
    },
    'journey.slot.trainer.days': {
        'fa': 'چند روز در هفته وقت داری؟',
        'ar': 'كم يوماً في الأسبوع عندك؟',
        'en': 'How many days a week do you have?',
    },
    'journey.slot.trainer.place': {
        'fa': 'در باشگاه تمرین می‌کنی یا در خانه؟',
        'ar': 'تتمرن في النادي أم في البيت؟',
        'en': 'At a gym or at home?',
    },
    'journey.slot.hydro.purpose': {
        'fa': 'برای چه چیزی آب‌درمانی می‌خواهی: درد مفاصل و کمر، بعد از آسیب، یا آرامش؟',
        'ar': 'لأي غرض تريد العلاج المائي: ألم المفاصل والظهر، بعد إصابة، أم الاسترخاء؟',
        'en': 'What is the hydrotherapy for: joint or back pain, after an injury, or relaxation?',
    },
    'journey.slot.hydro.heart': {
        'fa': 'بیماری قلبی یا فشار خون داری؟',
        'ar': 'هل عندك مرض قلبي أو ضغط دم؟',
        'en': 'Do you have a heart condition or high blood pressure?',
    },
    'journey.slot.massage.purpose': {
        'fa': 'ماساژ را برای آرامش می‌خواهی یا برای درد و گرفتگی عضله؟',
        'ar': 'تريد التدليك للاسترخاء أم لألم العضلات وتشنجها؟',
        'en': 'Is the massage for relaxation or for muscle pain and tightness?',
    },
    'journey.slot.massage.area': {
        'fa': 'کدام قسمت بدنت؟',
        'ar': 'في أي جزء من الجسم؟',
        'en': 'Which part of your body?',
    },
    'journey.slot.massage.therapist': {
        'fa': 'ماساژدرمانگر خانم می‌خواهی یا آقا؟',
        'ar': 'تفضّل معالجة أم معالجاً؟',
        'en': 'Would you prefer a female or male therapist?',
    },
    'journey.slot.nutrition_coach.goal': {
        'fa': 'هدفت چیست: کاهش وزن، افزایش وزن یا عادت‌های غذایی بهتر؟',
        'ar': 'ما هدفك: إنقاص الوزن أو زيادته أو عادات غذائية أفضل؟',
        'en': 'What is your goal: losing weight, gaining weight or better eating habits?',
    },
    'journey.slot.nutrition_coach.mode': {
        'fa': 'برنامه را حضوری می‌خواهی یا آنلاین؟',
        'ar': 'تريد المتابعة حضورياً أم عبر الإنترنت؟',
        'en': 'In person or online?',
    },
    'journey.slot.beauty.service': {
        'fa': 'چه خدمتی می‌خواهی: مو، ناخن، پوست یا آرایش؟',
        'ar': 'ما الخدمة التي تريدها: الشعر أو الأظافر أو البشرة أو المكياج؟',
        'en': 'Which service do you want: hair, nails, skin or make-up?',
    },
    'journey.slot.beauty.salon': {
        'fa': 'سالن زنانه یا مردانه؟',
        'ar': 'صالون نسائي أم رجالي؟',
        'en': 'A women\'s or men\'s salon?',
    },
    'journey.slot.beauty.day': {
        'fa': 'برای چه روزی؟',
        'ar': 'لأي يوم؟',
        'en': 'For which day?',
    },
    # ---- D-569: places, not doctors - service follow-ups and Sedi's first pick ----
    'care_nav.again.intro_service': {
        'fa': 'این همان مکان‌هایی است که معرفی کردم:',
        'ar': 'هذه هي الأماكن نفسها التي اقترحتها:',
        'en': 'These are the same places I introduced:',
    },
    'care_nav.again.not_yet_service': {
        'fa': 'اشکالی ندارد؛ این همان مکان‌هایی است که معرفی کردم:',
        'ar': 'لا بأس؛ هذه هي الأماكن نفسها التي اقترحتها:',
        'en': 'That is fine; these are the places I introduced:',
    },
    'care_nav.again.close_service': {
        'fa': 'با هر کدام تماس گرفتی یا رفتی، به من بگو. اگر هیچ‌کدام مناسب نبود، بگو تا مکان‌های بعدی را بیاورم.',
        'ar': 'إذا اتصلت بأحدها أو ذهبت إليه فأخبرني. وإذا لم يناسبك أي منها فقل لي لأحضر الأماكن التالية.',
        'en': 'Tell me when you call or visit one of them. If none of them suits you, say so and I will bring the next places.',
    },
    'care_nav.next.intro_service': {
        'fa': 'این‌ها مکان‌های بعدی هستند و هیچ‌کدام در فهرست قبلی نبودند.',
        'ar': 'هذه هي الأماكن التالية، ولم يكن أي منها في القائمة السابقة.',
        'en': 'These are the next places, none of them from the previous list.',
    },
    'care_nav.next.none_service': {
        'fa': 'در همین جست‌وجو مکان دیگری با این مشخصات نماند. نام محله یا شهر نزدیک را بگو تا همان‌جا بگردم.',
        'ar': 'لم يبقَ في هذا البحث مكان آخر بهذه المواصفات. اذكر حياً أو مدينة قريبة وسأبحث هناك.',
        'en': 'No other place with these details is left in this search. Tell me a nearby neighbourhood or city and I will search there.',
    },
    'care_nav.booking.encourage_service': {
        'fa': 'با یکی از مکان‌هایی که معرفی کردم تماس بگیر و نتیجه را به من بگو. اگر هیچ‌کدام مناسب نبود، بگو تا مکان‌های بعدی را بیاورم.',
        'ar': 'اتصل بأحد الأماكن التي اقترحتها وأخبرني بالنتيجة. وإذا لم يناسبك أي منها فقل لي لأحضر الأماكن التالية.',
        'en': 'Call one of the places I introduced and tell me how it went. If none of them suits you, say so and I will bring the next places.',
    },
    'care_nav.no_access.redirect_service': {
        'fa': 'جست‌وجو را خودم انجام می‌دهم. بنویس «پنج تای بعدی» تا مکان‌های تازه را بیاورم، یا «دوباره معرفی کن» تا همان فهرست را ببینی.',
        'ar': 'أنا أبحث بنفسي. اكتب «الخمسة التالية» لأحضر أماكن جديدة، أو «أعد القائمة» لترى القائمة نفسها.',
        'en': 'I search myself. Write «next five» and I will bring new places, or «send the list again» to see the same list.',
    },
    'care_nav.service.pick': {
        'fa': 'پیشنهاد من برای شروع، {name} است؛ {reason}.',
        'ar': 'اقتراحي للبداية هو {name}؛ {reason}.',
        'en': 'My pick to start with is {name}; {reason}.',
    },
    'care_nav.service.reason.area': {
        'fa': 'در خود {area} است',
        'ar': 'يقع في {area} نفسها',
        'en': 'it is right in {area}',
    },
    'care_nav.service.reason.rating': {
        'fa': 'امتیاز {rating} از {count} نظر دارد',
        'ar': 'تقييمه {rating} من {count} رأياً',
        'en': 'it is rated {rating} by {count} reviews',
    },
    'care_nav.service.reason.address': {
        'fa': 'صفحه‌اش نشانی کامل دارد',
        'ar': 'صفحته فيها العنوان الكامل',
        'en': 'its page has the full address',
    },
    'care_nav.service.reason.phone': {
        'fa': 'شماره‌ی تماسش در دسترس است',
        'ar': 'رقم الاتصال به متاح',
        'en': 'its phone number is available',
    },
    'care_nav.service.pick_plain': {
        'fa': 'پیشنهاد من برای شروع، {name} است.',
        'ar': 'اقتراحي للبداية هو {name}.',
        'en': 'My pick to start with is {name}.',
    },
    'care_nav.service.ask_time': {
        'fa': 'وقتی تماس گرفتی، بپرس {time} هم باز هستند یا نه.',
        'ar': 'عندما تتصل، اسأل إن كانوا يفتحون {time}.',
        'en': 'When you call, ask whether they are open {time}.',
    },
    # ---- R-126 P1a: body model names + coach notes (stage / muscle / activity / focus / care note) ----
    'body.stage.child': {
        'fa': 'کودک',
        'ar': 'طفل',
        'en': 'Child',
    },
    'body.stage.teen': {
        'fa': 'نوجوان',
        'ar': 'مراهق',
        'en': 'Teenager',
    },
    'body.stage.adult': {
        'fa': 'جوان',
        'ar': 'شاب',
        'en': 'Young adult',
    },
    'body.stage.middle': {
        'fa': 'میانسال',
        'ar': 'منتصف العمر',
        'en': 'Middle age',
    },
    'body.stage.senior': {
        'fa': 'سالمند',
        'ar': 'كبير السن',
        'en': 'Older adult',
    },
    'body.muscle.shoulders': {
        'fa': 'شانه\u200cها',
        'ar': 'الكتفان',
        'en': 'Shoulders',
    },
    'body.muscle.chest': {
        'fa': 'سینه',
        'ar': 'الصدر',
        'en': 'Chest',
    },
    'body.muscle.upper_back': {
        'fa': 'پشت و کتف\u200cها',
        'ar': 'الظهر العلوي',
        'en': 'Upper back',
    },
    'body.muscle.lower_back': {
        'fa': 'کمر',
        'ar': 'أسفل الظهر',
        'en': 'Lower back',
    },
    'body.muscle.core': {
        'fa': 'شکم و مرکز بدن',
        'ar': 'عضلات الجذع',
        'en': 'Core',
    },
    'body.muscle.glutes': {
        'fa': 'باسن',
        'ar': 'الأرداف',
        'en': 'Glutes',
    },
    'body.muscle.quads': {
        'fa': 'جلوی ران',
        'ar': 'الفخذ الأمامي',
        'en': 'Front thighs',
    },
    'body.muscle.hamstrings': {
        'fa': 'پشت ران',
        'ar': 'الفخذ الخلفي',
        'en': 'Back thighs',
    },
    'body.muscle.calves': {
        'fa': 'ساق پا',
        'ar': 'الساقان',
        'en': 'Calves',
    },
    'body.muscle.arms': {
        'fa': 'بازوها',
        'ar': 'الذراعان',
        'en': 'Arms',
    },
    'body.muscle.heart_lungs': {
        'fa': 'قلب و ریه',
        'ar': 'القلب والرئتان',
        'en': 'Heart and lungs',
    },
    'body.activity.walking': {
        'fa': 'پیاده\u200cروی',
        'ar': 'المشي',
        'en': 'Walking',
    },
    'body.activity.brisk_walking': {
        'fa': 'پیاده\u200cروی تند',
        'ar': 'المشي السريع',
        'en': 'Brisk walking',
    },
    'body.activity.jogging': {
        'fa': 'دویدن آهسته',
        'ar': 'الركض الخفيف',
        'en': 'Jogging',
    },
    'body.activity.running': {
        'fa': 'دویدن',
        'ar': 'الجري',
        'en': 'Running',
    },
    'body.activity.cycling': {
        'fa': 'دوچرخه\u200cسواری',
        'ar': 'ركوب الدراجة',
        'en': 'Cycling',
    },
    'body.activity.swimming': {
        'fa': 'شنا',
        'ar': 'السباحة',
        'en': 'Swimming',
    },
    'body.activity.yoga': {
        'fa': 'یوگا',
        'ar': 'اليوغا',
        'en': 'Yoga',
    },
    'body.activity.pilates': {
        'fa': 'پیلاتس',
        'ar': 'البيلاتس',
        'en': 'Pilates',
    },
    'body.activity.stretching': {
        'fa': 'حرکات کششی',
        'ar': 'تمارين الإطالة',
        'en': 'Stretching',
    },
    'body.activity.weights': {
        'fa': 'تمرین با وزنه',
        'ar': 'تمارين الأثقال',
        'en': 'Weight training',
    },
    'body.activity.home_workout': {
        'fa': 'تمرین در خانه',
        'ar': 'تمرين منزلي',
        'en': 'Home workout',
    },
    'body.activity.football': {
        'fa': 'فوتبال',
        'ar': 'كرة القدم',
        'en': 'Football',
    },
    'body.activity.basketball': {
        'fa': 'بسکتبال',
        'ar': 'كرة السلة',
        'en': 'Basketball',
    },
    'body.activity.volleyball': {
        'fa': 'والیبال',
        'ar': 'الكرة الطائرة',
        'en': 'Volleyball',
    },
    'body.activity.martial_arts': {
        'fa': 'ورزش رزمی',
        'ar': 'الفنون القتالية',
        'en': 'Martial arts',
    },
    'body.activity.boxing': {
        'fa': 'بوکس',
        'ar': 'الملاكمة',
        'en': 'Boxing',
    },
    'body.activity.dance': {
        'fa': 'رقص',
        'ar': 'الرقص',
        'en': 'Dancing',
    },
    'body.activity.stairs': {
        'fa': 'پله\u200cنوردی',
        'ar': 'صعود الدرج',
        'en': 'Stair climbing',
    },
    'body.activity.housework': {
        'fa': 'کار خانه',
        'ar': 'الأعمال المنزلية',
        'en': 'Housework',
    },
    'body.activity.gardening': {
        'fa': 'باغبانی',
        'ar': 'البستنة',
        'en': 'Gardening',
    },
    'body.activity.hiking': {
        'fa': 'کوه\u200cنوردی',
        'ar': 'تسلق الجبال',
        'en': 'Hiking',
    },
    'body.activity.table_tennis': {
        'fa': 'پینگ\u200cپنگ',
        'ar': 'كرة الطاولة',
        'en': 'Table tennis',
    },
    'body.activity.badminton': {
        'fa': 'بدمینتون',
        'ar': 'الريشة الطائرة',
        'en': 'Badminton',
    },
    'body.activity.tennis': {
        'fa': 'تنیس',
        'ar': 'التنس',
        'en': 'Tennis',
    },
    'body.activity.jump_rope': {
        'fa': 'طناب\u200cزنی',
        'ar': 'نط الحبل',
        'en': 'Jump rope',
    },
    'body.focus.play_growth': {
        'fa': 'برای رشد کودک، بازی و جنب\u200cوجوش روزانه از هر برنامه\u200cای مهم\u200cتر است.',
        'ar': 'لنمو الطفل، اللعب والحركة اليومية أهم من أي برنامج.',
        'en': "For a child's growth, daily play and movement matter more than any programme.",
    },
    'body.focus.form_growth': {
        'fa': 'در نوجوانی فرم درست حرکت و رشد متعادل بدن مهم\u200cتر از وزنهٔ سنگین است.',
        'ar': 'في المراهقة، الأداء الصحيح والنمو المتوازن أهم من الأحمال الثقيلة.',
        'en': 'In the teen years, correct form and balanced growth matter more than heavy loads.',
    },
    'body.focus.fitness_strength': {
        'fa': 'در این سن ترکیب تمرین هوازی و قدرتی، پایهٔ آمادگی و انرژی توست.',
        'ar': 'في هذه المرحلة يجمع التمرين الهوائي والقوة أساس لياقتك وطاقتك.',
        'en': 'At this age, aerobic plus strength training is the base of your fitness and energy.',
    },
    'body.focus.prevention_strength': {
        'fa': 'در میانسالی تمرین قدرتی و تحرک منظم از فشار خون، قند و کمردرد پیشگیری می\u200cکند.',
        'ar': 'في منتصف العمر، تمارين القوة والحركة المنتظمة تقي من ارتفاع الضغط والسكر وآلام الظهر.',
        'en': 'In middle age, strength training and regular movement help prevent high blood pressure, high blood sugar and back pain.',
    },
    'body.focus.balance_muscle_bones': {
        'fa': 'در سالمندی حفظ عضله، تعادل و استخوان\u200cها بزرگ\u200cترین سرمایه است.',
        'ar': 'في الشيخوخة، الحفاظ على العضلات والتوازن والعظام هو أكبر رصيد.',
        'en': 'In older age, keeping muscle, balance and bones is the greatest asset.',
    },
    'body.note.energy_availability': {
        'fa': 'در نوجوانی هرگز کم\u200cخوردن همراه تمرین سنگین توصیه نمی\u200cشود؛ بدن برای رشد انرژی کافی می\u200cخواهد.',
        'ar': 'في المراهقة لا يُنصح أبداً بتقليل الطعام مع التمرين الشاق؛ فالجسم يحتاج طاقة كافية للنمو.',
        'en': 'In the teen years eating less together with heavy training is never advised; the body needs enough energy to grow.',
    },
    'body.note.form_not_max_loads': {
        'fa': 'تا پایان رشد، تمرین با وزنهٔ حداکثری مناسب نیست؛ فرم و تکرار بیشتر بهتر است.',
        'ar': 'حتى اكتمال النمو لا يناسب رفع الحد الأقصى للأحمال؛ الأفضل الأداء الصحيح وتكرارات أكثر.',
        'en': 'Until growth is complete, maximal loads are not suitable; good form and more repetitions are better.',
    },
    'body.note.pregnancy_ask_doctor': {
        'fa': 'اگر باردار هستی یا قصد بارداری داری، پیش از هر تغییر در تمرین با پزشکت هماهنگ کن.',
        'ar': 'إذا كنتِ حاملاً أو تنوين الحمل فنسّقي مع طبيبك قبل أي تغيير في التمرين.',
        'en': 'If you are pregnant or planning to be, check with your doctor before changing your training.',
    },
    'body.note.iron_bone': {
        'fa': 'برای بانوان تمرین قدرتی و غذاهای دارای آهن و کلسیم نقش مهمی در انرژی و استخوان دارد.',
        'ar': 'بالنسبة للسيدات، تمارين القوة والأطعمة الغنية بالحديد والكالسيوم مهمة للطاقة والعظام.',
        'en': 'For women, strength training and foods with iron and calcium matter for energy and bones.',
    },
    'body.note.menopause_bones': {
        'fa': 'در آستانهٔ یائسگی و بعد از آن، تمرین قدرتی و ضربه\u200cای ملایم از استخوان\u200cها محافظت می\u200cکند.',
        'ar': 'قبل سن اليأس وبعده، تحمي تمارين القوة والتمارين الخفيفة ذات التحميل العظام.',
        'en': 'Around and after menopause, strength training and gentle impact exercise protect the bones.',
    },
    'body.note.heart_check_start': {
        'fa': 'اگر مدت\u200cهاست تمرین نکرده\u200cای یا درد قفسهٔ سینه داری، پیش از تمرین شدید قلبت را معاینه کن.',
        'ar': 'إذا انقطعتَ عن التمرين طويلاً أو عندك ألم في الصدر فافحص قلبك قبل التمرين الشاق.',
        'en': 'If you have not trained for a long time or have chest pain, have your heart checked before hard training.',
    },
    'body.note.bone_density': {
        'fa': 'برای تراکم استخوان، تمرین با تحمل وزن مثل راه\u200cرفتن و تمرین قدرتی سبک را منظم نگه دار.',
        'ar': 'لكثافة العظام، حافظ على تمارين تحمّل الوزن مثل المشي وتمارين القوة الخفيفة بانتظام.',
        'en': 'For bone density, keep up weight-bearing exercise such as walking and light strength work.',
    },
    'body.note.fall_prevention': {
        'fa': 'تمرین تعادل مثل ایستادن روی یک پا کنار دیوار، خطر زمین\u200cخوردن را کم می\u200cکند.',
        'ar': 'تمارين التوازن مثل الوقوف على رجل واحدة بجانب الجدار تقلل خطر السقوط.',
        'en': 'Balance work such as standing on one leg beside a wall lowers the risk of falling.',
    },
    'body.note.muscle_loss': {
        'fa': 'با افزایش سن عضله کم می\u200cشود؛ تمرین قدرتی دو روز در هفته جلوی آن را می\u200cگیرد.',
        'ar': 'تقل العضلات مع التقدم في العمر؛ وتمارين القوة يومين في الأسبوع تمنع ذلك.',
        'en': 'Muscle declines with age; strength training two days a week prevents it.',
    },
    'body.note.no_heavy_max_loads': {
        'fa': 'برای کودک بازی و حرکت آزاد بهترین تمرین است؛ وزنهٔ سنگین لازم نیست.',
        'ar': 'أفضل تمرين للطفل هو اللعب والحركة الحرة؛ ولا حاجة للأثقال.',
        'en': 'For a child, play and free movement are the best exercise; heavy weights are not needed.',
    },
    'body.note.start_slow_clear_with_doctor': {
        'fa': 'آهسته شروع کن و اگر بیماری قلبی یا مفصلی داری، با پزشکت هماهنگ کن.',
        'ar': 'ابدأ ببطء، وإذا كان عندك مرض في القلب أو المفاصل فنسّق مع طبيبك.',
        'en': 'Start slowly, and if you have a heart or joint condition, check with your doctor.',
    },
    # ---- R-126 P2: «امروز» engine - path stages + the coach's daily line ----
    'today.stage.1': {
        'fa': 'عادت پایه',
        'ar': 'العادة الأساسية',
        'en': 'Base habit',
    },
    'today.stage.2': {
        'fa': 'ثبات',
        'ar': 'الثبات',
        'en': 'Steady',
    },
    'today.stage.3': {
        'fa': 'قدرت',
        'ar': 'القوة',
        'en': 'Strength',
    },
    'today.stage.4': {
        'fa': 'سبک زندگی پایدار',
        'ar': 'نمط حياة مستدام',
        'en': 'Lasting lifestyle',
    },
    'today.coach.target': {
        'fa': 'امروز حدود {minutes} دقیقه حرکت با شدت متوسط تو را به هدف این هفته نزدیک می\u200cکند.',
        'ar': 'اليوم نحو {minutes} دقيقة من الحركة المعتدلة تقرّبك من هدف هذا الأسبوع.',
        'en': "About {minutes} minutes of moderate movement today brings you closer to this week's goal.",
    },
    'today.coach.target_energy': {
        'fa': 'امروز حدود {minutes} دقیقه حرکت با شدت متوسط، یعنی نزدیک {kcal} کالری فعالیت، تو را به هدف این هفته نزدیک می\u200cکند.',
        'ar': 'اليوم نحو {minutes} دقيقة من الحركة المعتدلة، أي قرابة {kcal} سعرة من النشاط، تقرّبك من هدف هذا الأسبوع.',
        'en': "About {minutes} minutes of moderate movement today, roughly {kcal} calories of activity, brings you closer to this week's goal.",
    },
    # R-126 P3a: what Sedi says in the chat after she records a report (the coach line follows)
    'today.chat.logged': {
        'fa': 'ثبت کردم: {activity}، {minutes} دقیقه.',
        'ar': 'سجّلتُ: {activity}، {minutes} دقيقة.',
        'en': 'Recorded: {activity}, {minutes} minutes.',
    },
    'today.chat.energy': {
        'fa': 'انرژی فعالیتت حدود {kcal} کیلوکالری است.',
        'ar': 'طاقة نشاطك نحو {kcal} سعرة حرارية.',
        'en': 'Your activity energy is about {kcal} kcal.',
    },
    'today.coach.ahead': {
        'fa': 'این هفته به هدف حرکتی\u200cات رسیده\u200cای؛ امروز یک حرکت سبک و کششی کافی است.',
        'ar': 'وصلتَ هذا الأسبوع إلى هدف الحركة؛ اليوم تكفي حركة خفيفة وتمارين إطالة.',
        'en': "You have reached this week's movement goal; light movement and stretching are enough today.",
    },
    'today.energy.range_maintain': {
        'fa': 'برای حفظ وزن، امروز حدود {low} تا {high} کیلوکالری برایت مناسب است؛ این عدد تقریبی است و با فعالیت\u200cهایی که ثبت می\u200cکنی دقیق\u200cتر می\u200cشود.',
        'ar': 'للحفاظ على وزنك، يناسبك اليوم نحو {low} إلى {high} سعرة حرارية؛ الرقم تقريبي ويصبح أدق مع الأنشطة التي تسجّلها.',
        'en': 'To keep your weight, about {low} to {high} kcal suits you today; the number is approximate and gets more exact as you record your activity.',
    },
    'today.energy.range_lose': {
        'fa': 'برای کاهش آرام وزن، امروز حدود {low} تا {high} کیلوکالری کافی است؛ این عدد تقریبی است و با فعالیت\u200cهایی که ثبت می\u200cکنی دقیق\u200cتر می\u200cشود.',
        'ar': 'لإنقاص الوزن بهدوء، يكفيك اليوم نحو {low} إلى {high} سعرة حرارية؛ الرقم تقريبي ويصبح أدق مع الأنشطة التي تسجّلها.',
        'en': 'For a gentle weight loss, about {low} to {high} kcal is enough today; the number is approximate and gets more exact as you record your activity.',
    },
    'today.energy.range_gain': {
        'fa': 'برای افزایش سالم وزن، امروز حدود {low} تا {high} کیلوکالری لازم داری؛ این عدد تقریبی است و با فعالیت\u200cهایی که ثبت می\u200cکنی دقیق\u200cتر می\u200cشود.',
        'ar': 'لزيادة الوزن بشكل صحي، تحتاج اليوم نحو {low} إلى {high} سعرة حرارية؛ الرقم تقريبي ويصبح أدق مع الأنشطة التي تسجّلها.',
        'en': 'For a healthy weight gain you need about {low} to {high} kcal today; the number is approximate and gets more exact as you record your activity.',
    },
    'today.energy.needs': {
        'fa': 'برای حساب کردن کالری روزانه\u200cات این اطلاعات را لازم دارم: {what}. همین‌جا به من بگو تا ثبتش کنم.',
        'ar': 'لأحسب سعراتك اليومية أحتاج إلى هذه المعلومات: {what}. أخبرني بها هنا وسأسجّلها.',
        'en': 'To work out your daily calories I need this: {what}. Tell me right here and I will note it.',
    },
    'today.energy.check': {
        'fa': 'اطلاعات سن، قد و وزن در پروفایلت درست به نظر نمی\u200cرسد؛ یک بار آن\u200cها را چک کن تا کالری روزانه\u200cات را حساب کنم.',
        'ar': 'تبدو معلومات العمر والطول والوزن في ملفك غير صحيحة؛ راجعها مرة لأحسب سعراتك اليومية.',
        'en': 'Your age, height or weight in the profile does not look right; check them once and I will work out your daily calories.',
    },
    'today.energy.need.age': {
        'fa': 'سن',
        'ar': 'العمر',
        'en': 'age',
    },
    'today.energy.need.sex': {
        'fa': 'جنسیت',
        'ar': 'الجنس',
        'en': 'sex',
    },
    'today.energy.need.height': {
        'fa': 'قد',
        'ar': 'الطول',
        'en': 'height',
    },
    'today.energy.need.weight': {
        'fa': 'وزن',
        'ar': 'الوزن',
        'en': 'weight',
    },
    'today.energy.withheld.ed': {
        'fa': 'دربارهٔ غذا و وزن فعلاً عدد و هدف کالری نمی\u200cدهم؛ اول می\u200cخواهم با هم حرف بزنیم. هر چه در دلت است بگو، من کنارت هستم.',
        'ar': 'بخصوص الطعام والوزن لن أعطيك الآن رقماً أو هدفاً للسعرات؛ أريد أن نتحدث أولاً. قل لي ما في قلبك، أنا معك.',
        'en': 'About food and weight I will not give you a calorie number or goal for now; I would like us to talk first. Tell me what is on your mind, I am with you.',
    },
    'today.energy.withheld.child': {
        'fa': 'برای کودکان عدد کالری مشخص نمی\u200cکنم؛ رشد کودک را پزشک یا متخصص تغذیه می\u200cسنجد. دربارهٔ بازی و غذاهای سالم با هم حرف می\u200cزنیم.',
        'ar': 'لا أحدد رقماً للسعرات للأطفال؛ فنمو الطفل يقيّمه الطبيب أو أخصائي التغذية. سنتحدث عن اللعب والأطعمة الصحية.',
        'en': "I do not set a calorie number for children; a child's growth is assessed by a doctor or a dietitian. We can talk about play and healthy food.",
    },
    'today.energy.guard.teen': {
        'fa': 'در سن رشد هدفم فقط حفظ وزن و سلامت است.',
        'ar': 'في سن النمو هدفي هو الحفاظ على الوزن والصحة فقط.',
        'en': 'While you are still growing, my aim is only to keep your weight and health steady.',
    },
    'today.energy.guard.senior': {
        'fa': 'در این سن هدفم حفظ وزن و قدرت عضله است.',
        'ar': 'في هذا العمر هدفي الحفاظ على الوزن وقوة العضلات.',
        'en': 'At this age my aim is to keep your weight and muscle strength.',
    },
    'today.energy.guard.pregnancy': {
        'fa': 'در بارداری این عدد فقط برای حفظ وزن است.',
        'ar': 'أثناء الحمل هذا الرقم للحفاظ على الوزن فقط.',
        'en': 'During pregnancy this number is only for keeping your weight.',
    },
    'today.energy.guard.pregnancy_unknown': {
        'fa': 'برای کاهش وزن اول باید بدانم باردار نیستی؛ تا آن وقت عدد حفظ وزن را می\u200cگویم.',
        'ar': 'لإنقاص الوزن يجب أن أعرف أولاً أنك لست حاملاً؛ وإلى ذلك الحين أعطيك رقم الحفاظ على الوزن.',
        'en': 'Before a weight-loss number I need to know you are not pregnant; until then this is the keep-your-weight number.',
    },
    'today.energy.guard.restriction': {
        'fa': 'فعلاً عدد حفظ وزن را می\u200cگویم.',
        'ar': 'أعطيك الآن رقم الحفاظ على الوزن.',
        'en': 'For now this is the keep-your-weight number.',
    },
    'today.energy.guard.stage': {
        'fa': 'فعلاً عدد حفظ وزن را می\u200cگویم.',
        'ar': 'أعطيك الآن رقم الحفاظ على الوزن.',
        'en': 'For now this is the keep-your-weight number.',
    },
    'today.energy.guard.floor': {
        'fa': 'این عدد را از حد پایین ایمن کمتر نمی\u200cکنم.',
        'ar': 'لن أنزل بهذا الرقم عن الحد الأدنى الآمن.',
        'en': 'I will not take this number below the safe minimum.',
    },
    'today.energy.ask.sex': {
        'fa': 'مرد هستی یا زن؟ برای حساب کردن کالری روزانه‌ات به این نیاز دارم.',
        'ar': 'لأحسب سعراتك اليومية قل لي أولاً: هل أنت رجل أم امرأة؟',
        'en': 'To work out your daily calories, first tell me: are you a man or a woman?',
    },
    'today.energy.ask.age': {
        'fa': 'چند سال داری؟ سن تو را برای حساب کردن کالری لازم دارم.',
        'ar': 'كم عمرك؟ أحتاج عمرك لحساب السعرات.',
        'en': 'How old are you? I need your age to work out the calories.',
    },
    'today.energy.ask.height': {
        'fa': 'قدت چند سانتی\u200cمتر است؟ برای حساب کردن کالری لازم است.',
        'ar': 'كم طولك بالسنتيمتر؟ أحتاجه لحساب السعرات.',
        'en': 'How tall are you in centimetres? I need it for the calorie count.',
    },
    'today.energy.ask.weight': {
        'fa': 'وزنت چند کیلوگرم است؟ برای حساب کردن کالری لازم است.',
        'ar': 'كم وزنك بالكيلوغرام؟ أحتاجه لحساب السعرات.',
        'en': 'How much do you weigh in kilograms? I need it for the calorie count.',
    },
    'today.energy.ask.day': {
        'fa': 'روزهای تو بیشتر چطور می\u200cگذرد: نشسته و پشت میز، سرپا و در حرکت، یا با کار بدنی سنگین؟',
        'ar': 'كيف تمضي أيامك غالباً: جالساً خلف مكتب، أم واقفاً ومتحركاً، أم بعمل بدني شاق؟',
        'en': 'How do your days mostly go: sitting at a desk, on your feet and moving, or heavy physical work?',
    },
    'today.energy.ask.goal': {
        'fa': 'هدفت از تغذیه چیست: کاهش وزن، حفظ وزن یا افزایش وزن؟',
        'ar': 'ما هدفك من التغذية: إنقاص الوزن أم الحفاظ عليه أم زيادته؟',
        'en': 'What is your aim with food: lose weight, keep your weight or gain weight?',
    },
    'today.energy.ask.pregnant': {
        'fa': 'برای اینکه عدد کاهش وزن برایت ایمن باشد بگو: باردار هستی؟',
        'ar': 'ليكون رقم إنقاص الوزن آمناً لك قولي: هل أنتِ حامل؟',
        'en': 'To keep the weight-loss number safe for you, tell me: are you pregnant?',
    },
    'today.account.lose': {
        'fa': 'امروز حدود {low} تا {high} کیلوکالری بخور و حدود {burn} کیلوکالری با ورزش بسوزان؛ این اعداد تقریبی هستند و با گزارش‌های تو دقیق‌تر می‌شوند.',
        'ar': 'تناول اليوم نحو {low} إلى {high} سعرة حرارية واحرق نحو {burn} سعرة بالرياضة؛ الأرقام تقريبية وتصبح أدق مع ما تسجّله.',
        'en': 'Eat about {low} to {high} kcal today and burn about {burn} kcal with exercise; the numbers are approximate and get more exact as you report.',
    },
    'today.account.share_up': {
        'fa': 'حتماً، سهم ورزش را بیشتر کردم: حدود {pct}% از کاهش با ورزش انجام می‌شود و بقیه با خوردن کمتر.',
        'ar': 'حسناً، زدت حصة الرياضة: نحو {pct}% من الإنقاص بالرياضة والباقي بتقليل الطعام.',
        'en': 'Done, I raised the share of exercise: about {pct}% of the reduction comes from exercise and the rest from eating less.',
    },
    'today.account.share_down': {
        'fa': 'حتماً، سهم ورزش را کمتر کردم: حدود {pct}% از کاهش با ورزش انجام می‌شود و بقیه با خوردن کمتر.',
        'ar': 'حسناً، خفّضت حصة الرياضة: نحو {pct}% من الإنقاص بالرياضة والباقي بتقليل الطعام.',
        'en': 'Done, I lowered the share of exercise: about {pct}% of the reduction comes from exercise and the rest from eating less.',
    },
    'today.account.share_limit': {
        'fa': 'این سهم بیشتر از این تغییر نمی‌کند؛ در همین حد برایت ایمن است.',
        'ar': 'لا يمكن تغيير هذه الحصة أكثر من ذلك؛ هذا هو الحد الآمن لك.',
        'en': 'This share cannot change any further; this is the safe limit for you.',
    },
    'today.burn.item': {
        'fa': '{minutes} دقیقه {name}',
        'ar': '{minutes} دقيقة {name}',
        'en': '{minutes} min of {name}',
    },
    'today.burn.options': {
        'fa': 'برای سوزاندن حدود {kcal} کیلوکالری یکی از این‌ها را انتخاب کن: {items}. کدام را امروز انجام می‌دهی؟',
        'ar': 'لحرق نحو {kcal} سعرة حرارية اختر واحداً من هذه: {items}. أيّها ستفعل اليوم؟',
        'en': 'To burn about {kcal} kcal, pick one of these: {items}. Which one will you do today?',
    },
    'today.burn.none': {
        'fa': 'برای امروز هدف مشخصی برای سوزاندن ندارم؛ هر حرکتی که انجام بدهی حساب می‌شود. بگو چند کیلوکالری می‌خواهی بسوزانی تا گزینه‌ها را بگویم.',
        'ar': 'ليس لديّ اليوم هدف محدد للحرق؛ كل حركة تقوم بها تُحسب. قل لي كم سعرة تريد أن تحرق لأذكر لك الخيارات.',
        'en': 'I have no set burn target for today; every movement you do counts. Tell me how many kcal you want to burn and I will give you the options.',
    },
    'programme.feedback.easy': {
        'fa': 'عالی؛ قدم‌به‌قدم بیشترش می‌کنیم.',
        'ar': 'ممتاز؛ سنزيدها قليلًا شيئًا فشيئًا.',
        'en': 'Great; we will raise it a little at a time.',
    },
    'programme.feedback.ok': {
        'fa': 'خوب است؛ همین‌طور ادامه می‌دهیم.',
        'ar': 'جيد؛ سنكمل هكذا.',
        'en': 'Good; we keep going like this.',
    },
    'programme.feedback.hard': {
        'fa': 'ممنون که گفتی؛ دفعهٔ بعد این بخش را سبک‌تر و کوتاه‌تر می‌کنم.',
        'ar': 'شكرًا لأنك أخبرتني؛ في المرة القادمة سأجعل هذا الجزء أخف وأقصر.',
        'en': 'Thank you for telling me; next time I will make this part lighter and shorter.',
    },
    'programme.feedback.unsuitable': {
        'fa': 'متوجه شدم؛ این بخش را عوض می‌کنیم. در گفتگو برایم بنویس چه چیزش مناسب نبود.',
        'ar': 'فهمت؛ سنغيّر هذا الجزء. اكتب لي في المحادثة ما الذي لم يناسبك فيه.',
        'en': 'Understood; we will change this part. Tell me in chat what did not suit you about it.',
    },
    'programme.feedback.pain': {
        'fa': 'اگر درد یا سرگیجه داری، همین حالا تمرین را متوقف کن و استراحت کن. اگر ادامه پیدا کرد یا شدید بود، حتماً به پزشک مراجعه کن.',
        'ar': 'إذا شعرت بألم أو دوار، أوقف التمرين الآن واسترح. وإن استمر أو اشتد فراجع الطبيب.',
        'en': 'If you feel pain or dizziness, stop the exercise right now and rest. If it continues or is severe, see a doctor.',
    },
    'programme.summary.week': {
        'fa': 'برنامهٔ «{title}»: این هفته {percent}٪ انجام شده است.',
        'ar': 'برنامج «{title}»: أُنجز {percent}٪ هذا الأسبوع.',
        'en': 'Programme "{title}": {percent}% done this week.',
    },
    'programme.skip.no_time': {
        'fa': 'ثبت شد. فردا جای کوتاه‌تری برایش پیدا می‌کنیم؛ همین که خبر دادی کافی است.',
        'ar': 'تم التسجيل. غدًا نجد له وقتًا أقصر؛ يكفي أنك أخبرتني.',
        'en': 'Noted. Tomorrow we will find a shorter slot for it; telling me is enough.',
    },
    'programme.skip.tired': {
        'fa': 'ثبت شد. امروز استراحت کن؛ فردا با بار سبک‌تر ادامه می‌دهیم.',
        'ar': 'تم التسجيل. ارتح اليوم؛ وغدًا نكمل بحمل أخف.',
        'en': 'Noted. Rest today; tomorrow we continue with a lighter load.',
    },
    'programme.chat.done': {
        'fa': 'ثبت کردم: «{title}» امروز انجام شد ({items}). حدود {kcal} کیلوکالری مصرف شد و حافظه‌ام را به‌روز کردم.',
        'ar': 'سجلت: «{title}» تم اليوم ({items}). حُرق نحو {kcal} سعرة وحدثت ذاكرتي.',
        'en': 'Recorded: "{title}" is done today ({items}). About {kcal} kcal spent, and my memory is updated.',
    },
    'programme.chat.meal.done': {
        'fa': 'ثبت کردم: وعدهٔ برنامهٔ «{title}» را خوردی ({items}). حدود {kcal} کیلوکالری به حساب امروزت اضافه شد.',
        'ar': 'سجلت: تناولت وجبة برنامج «{title}» ({items}). أضيف نحو {kcal} سعرة إلى حسابك اليوم.',
        'en': 'Recorded: you had the meal from "{title}" ({items}). About {kcal} kcal added to your day.',
    },
    'programme.chat.week': {
        'fa': 'این هفته {percent}٪ برنامه را انجام داده‌ای.',
        'ar': 'أنجزت هذا الأسبوع {percent}٪ من البرنامج.',
        'en': 'This week you have done {percent}% of the programme.',
    },
    'programme.chat.skipped': {
        'fa': 'ثبت کردم که امروز «{title}» انجام نشد.',
        'ar': 'سجلت أن «{title}» لم يتم اليوم.',
        'en': 'Recorded that "{title}" was not done today.',
    },
    'programme.ix.scope': {
        'fa': 'برنامهٔ تناسب اندام را چگونه بسازیم؟ یک برنامهٔ غذایی مستقل، تمرینات ورزشی روزانهٔ سبک یا حرفه‌ای، یا هر دو در یک برنامهٔ ادغامی؟',
        'ar': 'كيف نبني برنامج اللياقة؟ برنامج غذائي مستقل، أم تمارين رياضية يومية خفيفة أو احترافية، أم كلاهما في برنامج واحد مدمج؟',
        'en': 'How should we build your fitness programme? A separate meal programme, daily exercise (light or professional), or both merged into one programme?',
    },
    'programme.ix.bundle.next': {
        'fa': 'حالا بخش تغذیهٔ همین برنامه را هماهنگ با روزهای تمرینت می‌سازیم.',
        'ar': 'الآن نبني الجزء الغذائي لهذا البرنامج بما يتوافق مع أيام تمرينك.',
        'en': 'Now we build the nutrition part of this same programme, matched to your training days.',
    },
    'programme.bundle.nutrition.name': {
        'fa': '{title} (تغذیه)',
        'ar': '{title} (التغذية)',
        'en': '{title} (nutrition)',
    },
    'programme.how.meal.breakfast': {
        'fa': 'آرام و بدون عجله بخور و کنارش یک لیوان آب بنوش. اگر امروز تمرین داری، صبحانه را حدود یک تا دو ساعت پیش از تمرین بخور. مقدار و کیلوکالری را صدی برایت تعیین کرده است؛ همان را در حافظه ثبت می\u200cکنم.',
        'ar': 'كل ببطء وبلا استعجال واشرب كوب ماء معه. وإن كان لديك تمرين اليوم فتناول الإفطار قبله بساعة إلى ساعتين. الكمية والسعرات حددتها صدي لك وأسجلها في الذاكرة.',
        'en': 'Eat slowly and drink a glass of water with it. If you train today, have breakfast one to two hours before the session. Sedi set the portion and the calories for you, and I record them in your memory.',
    },
    'programme.how.meal.lunch': {
        'fa': 'سر ساعت و آرام بخور؛ ابتدا سالاد یا سبزی و بعد غذای اصلی. مقدار و کیلوکالری را صدی برایت تعیین کرده است. اگر پس از ناهار تمرین داری، بین غذا و تمرین دست\u200cکم دو ساعت فاصله بگذار.',
        'ar': 'كل في موعدك وبهدوء؛ ابدأ بالسلطة أو الخضار ثم الطبق الرئيسي. الكمية والسعرات حددتها صدي لك. وإن كان لديك تمرين بعد الغداء فاترك ساعتين على الأقل بين الوجبة والتمرين.',
        'en': 'Eat on time and slowly: salad or vegetables first, then the main dish. Sedi set the portion and the calories for you. If you train after lunch, leave at least two hours between the meal and the session.',
    },
    'programme.how.meal.dinner': {
        'fa': 'شام را سبک\u200cتر از ناهار و دست\u200cکم دو ساعت پیش از خواب بخور. مقدار و کیلوکالری را صدی برایت تعیین کرده است؛ پس از خوردن، بگو «شام را خوردم» تا ثبت کنم.',
        'ar': 'اجعل العشاء أخف من الغداء وتناوله قبل النوم بساعتين على الأقل. الكمية والسعرات حددتها صدي لك؛ وبعد الأكل قل «تناولت العشاء» لأسجله.',
        'en': 'Keep dinner lighter than lunch and finish it at least two hours before bed. Sedi set the portion and the calories for you; after eating, tell me "I had dinner" and I record it.',
    },
    'programme.how.meal.snack': {
        'fa': 'میان\u200cوعده را بین دو وعدهٔ اصلی بخور؛ اگر امروز تمرین داری، آن را یک ساعت پیش از تمرین یا بلافاصله پس از آن مصرف کن. مقدار و کیلوکالری را صدی تعیین کرده است.',
        'ar': 'تناول الوجبة الخفيفة بين وجبتين رئيسيتين؛ وإن كان لديك تمرين اليوم فتناولها قبله بساعة أو بعده مباشرة. الكمية والسعرات حددتها صدي.',
        'en': 'Have the snack between two main meals; if you train today, take it an hour before the session or right after it. Sedi set the portion and the calories.',
    },
    'programme.how.meal.drink': {
        'fa': 'آرام بنوش و بین جرعه\u200cها مکث کن. مقدار و کیلوکالری را صدی تعیین کرده است و در حساب امروزت ثبت می\u200cشود.',
        'ar': 'اشرب ببطء وعلى جرعات. الكمية والسعرات حددتها صدي وتسجل في حسابك اليوم.',
        'en': 'Sip it slowly. Sedi set the portion and the calories, and they are added to your day.',
    },
    'programme.ix.job': {
        'fa': 'کار یا شغلت بیشتر چطور است: پشت میز و کامپیوتر، سرپا و در حرکت، رانندگی، کار بدنی سنگین، شیفتی و شبانه، یا کارهای خانه؟ همین را بگو تا تمرین‌ها را متناسب با کارت بچینم؛ اگر نمی‌خواهی بگویی بنویس فرقی نمی‌کند.',
        'ar': 'كيف هو عملك غالبًا: خلف مكتب وحاسوب، واقفًا وفي حركة، قيادة، عمل بدني شاق، ورديات أو ليلًا، أم أعمال المنزل؟ قل لي لأرتّب التمارين بما يناسب عملك؛ وإن لم ترغب فاكتب لا يهم.',
        'en': 'What is your work mostly like: at a desk and computer, on your feet and moving, driving, heavy physical work, shifts or nights, or housework? Tell me and I fit the exercises to your work; if you prefer not to say, write it does not matter.',
    },
    'programme.job.why.desk': {
        'fa': 'چون بیشتر روز پشت میز می‌نشینی، گردن، شانه‌ها و جلوی ران‌هایت کوتاه و سفت می‌شوند؛ این حرکت‌ها همان‌ها را باز می‌کنند.',
        'ar': 'لأنك تجلس معظم اليوم خلف المكتب، يتقصّر عنقك وكتفاك ومقدّم فخذيك ويتصلّب؛ هذه الحركات تفتح هذه المناطق.',
        'en': 'Because you sit at a desk most of the day, your neck, shoulders and the front of your thighs get short and stiff; these moves open exactly those areas.',
    },
    'programme.job.why.standing': {
        'fa': 'چون بیشتر روز سرپا هستی، ساق‌ها، پشت ران‌ها و کمرت خسته می‌شوند؛ این حرکت‌ها آن‌ها را شل می‌کنند و فشار را از کمرت برمی‌دارند.',
        'ar': 'لأنك واقف معظم اليوم، تتعب ساقاك وخلف فخذيك وظهرك؛ هذه الحركات ترخيها وتخفّف الضغط عن ظهرك.',
        'en': 'Because you are on your feet most of the day, your calves, hamstrings and lower back tire; these moves loosen them and take pressure off your back.',
    },
    'programme.job.why.driver': {
        'fa': 'چون ساعت‌ها پشت فرمان می‌نشینی، لگن، کمر و گردنت سفت می‌شوند؛ این حرکت‌ها آن‌ها را باز می‌کنند.',
        'ar': 'لأنك تجلس ساعات خلف المقود، يتصلّب حوضك وظهرك وعنقك؛ هذه الحركات تفتحها.',
        'en': 'Because you sit behind the wheel for hours, your hips, back and neck stiffen; these moves open them.',
    },
    'programme.job.why.heavy': {
        'fa': 'چون کارت بدنی و سنگین است، کمر و شانه‌هایت زیر فشار می‌ماند؛ این حرکت‌ها کمرت را آرام می‌کنند و انعطاف شانه‌ها را نگه می‌دارند. بعد از روز خیلی سنگین فقط حرکت‌های ملایم‌تر را انجام بده.',
        'ar': 'لأن عملك بدني وشاق، يبقى ظهرك وكتفاك تحت الضغط؛ هذه الحركات تهدّئ ظهرك وتحفظ مرونة كتفيك. بعد يوم ثقيل جدًا افعل الحركات الألطف فقط.',
        'en': 'Because your work is physical and heavy, your back and shoulders stay under load; these moves calm your back and keep your shoulders flexible. After a very heavy day do only the gentler ones.',
    },
    'programme.job.why.shift': {
        'fa': 'چون شیفت و بیداری شبانه بدنت را خسته می‌کند، حرکت‌های ملایم و کوتاه گردش خون پاها را بهتر و تنش گردن و کمر را کمتر می‌کنند؛ زمان تمرین را کنار برنامهٔ خوابت بگذار.',
        'ar': 'لأن الورديات والسهر تُتعب جسمك، تحسّن الحركات القصيرة الخفيفة دوران الدم في الساقين وتخفّف توتر العنق والظهر؛ ضع وقت التمرين بجانب موعد نومك.',
        'en': 'Because shifts and night work tire your body, short gentle moves improve the circulation in your legs and ease tension in your neck and back; place the time next to your sleep.',
    },
    'programme.job.why.home': {
        'fa': 'چون کارهای خانه کمر و شانه‌هایت را مدام خم و بلند می‌کند، این حرکت‌ها کمر را آرام نگه می‌دارند و شانه‌ها و پاها را قوی‌تر می‌کنند.',
        'ar': 'لأن أعمال المنزل تثني ظهرك وكتفيك وترفعهما باستمرار، تُبقي هذه الحركات ظهرك هادئًا وتقوّي كتفيك وساقيك.',
        'en': 'Because housework keeps bending and lifting your back and shoulders, these moves keep your back calm and make your shoulders and legs stronger.',
    },
    'programme.area.why.neck': {
        'fa': 'برای گردن: حرکت‌های ملایم و هر روزه، عضله‌های گردن و شانه را شل و پایدار می‌کنند و می‌توانند فشار و گرفتگی را کم کنند؛ هیچ‌کدام را با زور و تا حد درد انجام نده.',
        'ar': 'للعنق: الحركات اللطيفة اليومية ترخي عضلات العنق والكتف وتثبّتها وقد تخفّف الشدّ والتشنّج؛ لا تفعل أيًّا منها بالقوة ولا حتى الألم.',
        'en': 'For the neck: gentle daily moves relax and steady the neck and shoulder muscles and can ease pressure and stiffness; do none of them with force or into pain.',
    },
    'programme.area.why.back': {
        'fa': 'برای کمر: حرکت‌های ملایم هر روز، عضله‌های اطراف ستون فقرات و باسن را قوی و انعطاف‌پذیر نگه می‌دارند و فشار را از کمر برمی‌دارند؛ اگر درد به پا یا دست کشید یا بی‌حسی آمد همان لحظه متوقف شو.',
        'ar': 'للظهر: الحركات اللطيفة كل يوم تُبقي عضلات حول العمود الفقري والأرداف قوية ومرنة وتخفّف الضغط عن الظهر؛ إن امتد الألم إلى الساق أو الذراع أو ظهر تنميل فتوقف فورًا.',
        'en': 'For the back: gentle moves every day keep the muscles around the spine and the buttocks strong and flexible and take pressure off the back; if pain runs into a leg or arm, or numbness appears, stop at once.',
    },
    'programme.area.why.knee': {
        'fa': 'برای زانو: تقویت ملایم عضله‌های جلو و پشت ران، مفصل زانو را پایدار می‌کند و فشار را از آن برمی‌دارد؛ حرکت‌ها بدون پرش و بدون خم‌شدن عمیق انجام می‌شود.',
        'ar': 'للركبة: التقوية اللطيفة لعضلات مقدّم الفخذ وخلفه تثبّت مفصل الركبة وتخفّف الضغط عنه؛ تُؤدّى الحركات دون قفز ودون ثني عميق.',
        'en': 'For the knee: gentle strengthening of the front and back thigh muscles steadies the knee joint and takes load off it; the moves are done without jumping and without deep bending.',
    },
    'programme.area.why.hips': {
        'fa': 'برای لگن: حرکت‌های ملایم عضله‌های لگن و باسن را قوی می‌کنند و کمر و زانو را هم سبک‌تر می‌کنند.',
        'ar': 'للحوض: الحركات اللطيفة تقوّي عضلات الحوض والأرداف وتخفّف عن الظهر والركبة أيضًا.',
        'en': 'For the hips: gentle moves strengthen the hip and buttock muscles and lighten the load on the back and the knee too.',
    },
    'programme.area.why.shoulders': {
        'fa': 'برای شانه: حرکت‌های ملایم دامنهٔ حرکت شانه را حفظ می‌کنند و عضله‌های اطراف کتف را قوی می‌کنند؛ اگر حرکتی درد تیز داد، همان‌جا رهایش کن.',
        'ar': 'للكتف: الحركات اللطيفة تحفظ مدى حركة الكتف وتقوّي العضلات حول لوح الكتف؛ إن سبّبت حركة ألمًا حادًّا فاتركها عندها.',
        'en': 'For the shoulder: gentle moves keep the range of motion and strengthen the muscles around the shoulder blade; if a move gives a sharp pain, drop it there.',
    },
    'programme.area.why.joints': {
        'fa': 'برای مفاصل: حرکت ملایم و منظم مایع مفصل را به جریان می‌اندازد و عضله‌های اطراف مفصل را قوی می‌کند و معمولاً خشکی را کم می‌کند؛ بدون ضربه و پرش انجام بده.',
        'ar': 'للمفاصل: الحركة اللطيفة المنتظمة تنشّط سائل المفصل وتقوّي العضلات حوله وتخفّف التيبّس عادةً؛ أدِّها دون صدمات ودون قفز.',
        'en': 'For the joints: gentle regular movement gets the joint fluid moving, strengthens the muscles around the joint and usually eases stiffness; do it without impact and without jumping.',
    },
    'programme.daily.benefit': {
        'fa': 'حرکت کوتاه و هر روزه بهتر از یک جلسهٔ سنگین در هفته است؛ بدن به‌تدریج انعطاف و قدرت می‌گیرد و خشکی و گرفتگی کمتر می‌شود.',
        'ar': 'الحركة القصيرة اليومية أفضل من حصة ثقيلة واحدة في الأسبوع؛ يكتسب الجسم المرونة والقوة تدريجيًا ويقلّ التيبّس والتشنّج.',
        'en': 'Short movement every day beats one heavy session a week; the body gains flexibility and strength step by step and stiffness fades.',
    },
    'programme.ix.offer.breakfast': {
        'fa': 'کنار این تمرین روزانه، اگر بخواهی یک صبحانهٔ پیشنهادی با کالری مشخص هم برایت می‌چینم؛ برنامهٔ غذایی کامل لازم نیست. می‌خواهی؟',
        'ar': 'بجانب هذا التمرين اليومي، إن أردت أرتّب لك فطورًا مقترحًا بسعرات محددة؛ لا حاجة لبرنامج غذائي كامل. هل تريد؟',
        'en': 'Beside this daily exercise, if you want I put together a suggested breakfast with a set calorie figure; a full meal plan is not needed. Do you want it?',
    },
    'programme.ix.offer.train': {
        'fa': 'برای اینکه برای این تمرین انرژی کافی داشته باشی، می‌توانم یک برنامهٔ غذایی متناسب با همین تمرین و با کالری دقیق برایت بچینم. می‌خواهی؟',
        'ar': 'لتحصل على الطاقة الكافية لهذا التمرين، أستطيع أن أرتّب لك برنامجًا غذائيًا يناسب هذا التمرين بسعرات دقيقة. هل تريد؟',
        'en': 'To give you enough energy for this training, I can put together a meal plan matched to exactly this training, with precise calories. Do you want it?',
    },
    'programme.ix.offer.declined': {
        'fa': 'باشه، برنامهٔ ورزشی‌ات سر جایش است؛ هر وقت غذا هم خواستی بگو.',
        'ar': 'حسنًا، برنامجك الرياضي في مكانه؛ قل لي متى أردت الطعام أيضًا.',
        'en': 'All right, your exercise programme stays as it is; tell me whenever you want food too.',
    },
    'programme.ix.protein': {
        'fa': 'مکمل پروتئین، مثل پودر وی، مصرف می‌کنی یا نه؟ اگر مصرف می‌کنی نوعش را هم بگو.',
        'ar': 'هل تتناول مكمّل بروتين، مثل مسحوق الواي، أم لا؟ وإن كنت تتناوله فاذكر نوعه.',
        'en': 'Do you take a protein supplement, such as whey powder, or not? If you do, tell me which kind.',
    },
    'programme.ix.ability': {
        'fa': 'برای اینکه برنامه‌ای بسازم که واقعاً اجرا شود: غذا را خودت می‌پزی یا بیشتر آماده می‌خوری، و روزهای کاری برای تهیهٔ غذا وقتت کم است، متوسط یا زیاد؟',
        'ar': 'لأبني برنامجًا يُنفَّذ فعلًا: هل تطبخ بنفسك أم تأكل غالبًا طعامًا جاهزًا، وهل وقتك لتحضير الطعام في أيام العمل قليل أم متوسط أم كثير؟',
        'en': 'So that I build a plan you can really carry out: do you cook yourself or mostly eat ready-made food, and on workdays is your time for preparing food little, medium or plenty?',
    },
    'programme.ix.motivation': {
        'fa': 'برای اجرای این برنامه چقدر انگیزه داری: خیلی زیاد، متوسط، یا فعلاً مطمئن نیستی؟ هرچه راست‌تر بگویی بهتر می‌توانم متناسب با تو بچینم.',
        'ar': 'ما مدى دافعيتك لتنفيذ هذا البرنامج: كبيرة جدًا، متوسطة، أم لست متأكدًا الآن؟ كلما كنت أصدق كان ترتيبي لك أنسب.',
        'en': 'How motivated are you to follow this plan: very, medium, or not sure right now? The more honest you are, the better I can fit it to you.',
    },
    'programme.ix.line.alt': {
        'fa': '   جانشین‌ها: {alts}',
        'ar': '   البدائل: {alts}',
        'en': '   Substitutes: {alts}',
    },
    'programme.ix.slot.pre': {
        'fa': 'قبل از تمرین',
        'ar': 'قبل التمرين',
        'en': 'Before training',
    },
    'programme.ix.slot.post': {
        'fa': 'بعد از تمرین',
        'ar': 'بعد التمرين',
        'en': 'After training',
    },
    'programme.ix.note.breakfast': {
        'fa': 'این فقط یک صبحانهٔ پیشنهادی کنار تمرین روزانهٔ توست؛ هر وقت برنامهٔ غذایی کامل خواستی بگو. اعداد کالری برآورد من از انرژی روزانه و فعالیت تو هستند.',
        'ar': 'هذا مجرد فطور مقترح بجانب تمرينك اليومي؛ قل لي متى أردت برنامجًا غذائيًا كاملًا. أرقام السعرات تقدير مني لطاقتك اليومية ونشاطك.',
        'en': 'This is only a suggested breakfast beside your daily exercise; tell me whenever you want a full meal plan. The calorie figures are my estimate from your daily energy and activity.',
    },
    'programme.ix.note.train': {
        'fa': 'کالری را با تمرینت هماهنگ کرده‌ام: حدود {kcal} کالری که در هر جلسه می‌سوزانی با یک میان‌وعدهٔ قبل و یک میان‌وعدهٔ بعد از تمرین پوشش داده می‌شود. اعداد برآورد من هستند، نه اندازه‌گیری.',
        'ar': 'نسّقت السعرات مع تمرينك: نحو {kcal} سعرة تحرقها في كل جلسة تُغطّى بوجبة خفيفة قبل التمرين وأخرى بعده. الأرقام تقدير مني وليست قياسًا.',
        'en': 'I matched the calories to your training: about {kcal} kcal you burn in a session are covered by a snack before and a snack after it. The figures are my estimate, not a measurement.',
    },
    'programme.ix.note.supplement': {
        'fa': 'مکمل پروتئینت را همان وقتِ بعد از تمرین و طبق دستور روی بسته مصرف کن؛ من فقط کالری تقریبی آن را در نظر گرفته‌ام و دوزی تعیین نمی‌کنم.',
        'ar': 'تناول مكمّل البروتين في وقت ما بعد التمرين وفق تعليمات العبوة؛ احتسبت سعراته التقريبية فقط ولا أحدد جرعة.',
        'en': 'Take your protein supplement at the after-training time, as the label says; I only counted its approximate energy and I do not set a dose.',
    },
    'programme.ix.note.supplement.short': {
        'fa': 'مکمل پروتئین',
        'ar': 'مكمّل البروتين',
        'en': 'protein supplement',
    },
    'programme.name.breakfast': {
        'fa': 'صبحانهٔ پیشنهادی',
        'ar': 'الفطور المقترح',
        'en': 'Suggested breakfast',
    },
    'programme.ix.note.simple': {
        'fa': 'چون وقت یا آمادگی‌ات برای تهیهٔ غذا محدود است، برنامه را ساده گرفتم: حداکثر سه وعده و برای هر وعده دو جانشین آماده؛ برنامه‌ای که اجرا شود از برنامهٔ کامل ولی رهاشده بهتر است.',
        'ar': 'لأن وقتك أو استعدادك لتحضير الطعام محدود، جعلت البرنامج بسيطًا: ثلاث وجبات على الأكثر ولكل وجبة بديلان جاهزان؛ برنامج يُنفَّذ أفضل من برنامج كامل يُترك.',
        'en': 'Because your time or readiness to prepare food is limited, I kept the plan simple: at most three meals and two ready substitutes for each; a plan that is carried out beats a complete one that is dropped.',
    },
    'programme.ix.note.motivation': {
        'fa': 'الان انگیزه‌ات کم است و اشکالی ندارد؛ از همین برنامهٔ سبک شروع کن، من پیگیری می‌کنم و هر وقت آماده شدی کامل‌ترش می‌کنیم.',
        'ar': 'دافعيتك الآن قليلة ولا بأس؛ ابدأ بهذا البرنامج الخفيف وأنا أتابع، ومتى استعددت نكمّله.',
        'en': 'Your motivation is low right now and that is fine; start with this light plan, I follow up, and when you are ready we make it fuller.',
    },
    'programme.skip.pain': {
        'fa': 'ثبت شد. اگر درد یا سرگیجه داری، تمرین را متوقف کن و استراحت کن. اگر ادامه پیدا کرد یا شدید بود، به پزشک مراجعه کن.',
        'ar': 'تم التسجيل. إذا شعرت بألم أو دوار فأوقف التمرين واسترح. وإن استمر أو اشتد فراجع الطبيب.',
        'en': 'Noted. If you feel pain or dizziness, stop and rest. If it continues or is severe, see a doctor.',
    },
    'programme.skip.too_hard': {
        'fa': 'ثبت شد. این حرکت را برایت سبک‌تر می‌کنم و فردا آسان‌تر شروع می‌کنیم.',
        'ar': 'تم التسجيل. سأخفف هذه الحركة لك ونبدأ غدًا بشكل أسهل.',
        'en': 'Noted. I will make this move lighter for you and start easier tomorrow.',
    },
    'programme.skip.other': {
        'fa': 'ثبت شد. هر وقت خواستی بگو چه شد تا برنامه را با تو هماهنگ کنم.',
        'ar': 'تم التسجيل. أخبرني متى شئت ما حدث لأنسّق البرنامج معك.',
        'en': 'Noted. Tell me what happened whenever you like and I will fit the programme to you.',
    },
    'programme.skip.reason.no_time': {'fa': 'وقت نداشتی', 'ar': 'لم يكن لديك وقت', 'en': 'you had no time'},
    'programme.skip.reason.tired': {'fa': 'خسته بودی', 'ar': 'كنت متعبًا', 'en': 'you were tired'},
    'programme.skip.reason.pain': {'fa': 'درد داشتی', 'ar': 'شعرت بألم', 'en': 'you felt pain'},
    'programme.skip.reason.too_hard': {'fa': 'حرکت سخت بود', 'ar': 'كانت الحركة صعبة', 'en': 'the move was too hard'},
    'programme.skip.reason.other': {'fa': 'دلیل دیگری داشتی', 'ar': 'لسبب آخر', 'en': 'for another reason'},
    'programme.summary.skipped': {
        'fa': 'آخرین جلسهٔ نشده‌ی برنامهٔ «{title}»: {reason}.',
        'ar': 'آخر جلسة لم تُنفَّذ من برنامج «{title}»: {reason}.',
        'en': 'The last skipped session of programme "{title}": {reason}.',
    },
    'programme.nutrition.before.tip': {
        'fa': 'یک ساعت تا نیم‌ساعت پیش از تمرین یک میان‌وعدهٔ سبک بخور تا انرژی داشته باشی.',
        'ar': 'تناول وجبة خفيفة قبل التمرين بنصف ساعة إلى ساعة لتحصل على الطاقة.',
        'en': 'Eat a light bite thirty to sixty minutes before the session so you have energy.',
    },
    'programme.nutrition.after.tip': {
        'fa': 'تا یک ساعت بعد از تمرین یک میان‌وعده با پروتئین بخور تا عضله‌ها بازسازی شوند.',
        'ar': 'تناول خلال ساعة بعد التمرين وجبة خفيفة فيها بروتين لتعيد العضلات بناءها.',
        'en': 'Within an hour after the session have a snack with protein so the muscles can recover.',
    },
    'programme.nutrition.ask_allergy': {
        'fa': 'قبل از پیشنهاد خوراکی بگو: به غذا یا خوراکی خاصی آلرژی داری؟',
        'ar': 'قبل أن أقترح الطعام أخبرني: هل لديك حساسية من طعام معين؟',
        'en': 'Before I suggest foods, tell me: do you have an allergy to any food?',
    },
    'programme.content.days.all': {'fa': 'هر روز', 'ar': 'كل يوم', 'en': 'every day'},
    'programme.content.days.n': {'fa': '{n} روز در هفته', 'ar': '{n} أيام في الأسبوع', 'en': '{n} days a week'},
    'programme.content.at': {'fa': 'ساعت {time}', 'ar': 'الساعة {time}', 'en': 'at {time}'},
    'programme.content.exercise': {
        'fa': 'برنامهٔ «{title}»: {sessions}.',
        'ar': 'برنامج «{title}»: {sessions}.',
        'en': 'Programme "{title}": {sessions}.',
    },
    'programme.content.session': {
        'fa': '{when}، {minutes} دقیقه — {moves}',
        'ar': '{when}، {minutes} دقيقة — {moves}',
        'en': '{when}, {minutes} minutes — {moves}',
    },
    'programme.content.meal.nokcal': {'fa': '{slot}{at}: {foods}', 'ar': '{slot}{at}: {foods}', 'en': '{slot}{at}: {foods}'},
    'programme.content.nutrition': {
        'fa': 'برنامهٔ «{title}»: {meals}.',
        'ar': 'برنامج «{title}»: {meals}.',
        'en': 'Programme "{title}": {meals}.',
    },
    'programme.content.meal': {
        'fa': '{slot}{at}: {foods} (حدود {kcal} کیلوکالری)',
        'ar': '{slot}{at}: {foods} (نحو {kcal} سعرة)',
        'en': '{slot}{at}: {foods} (about {kcal} kcal)',
    },
    'programme.ask.head': {
        'fa': 'این برنامه‌هایی است که در حافظه‌ام برایت ثبت شده است:',
        'ar': 'هذه البرامج المسجلة لك في ذاكرتي:',
        'en': 'These are the programmes I have recorded for you in my memory:',
    },
    'programme.ask.none': {
        'fa': 'هنوز برنامه‌ای برایت ثبت نکرده‌ام. بگو برنامهٔ ورزشی یا غذایی بسازم، همین‌جا با هم آماده‌اش می‌کنیم.',
        'ar': 'لم أسجل لك أي برنامج بعد. قولي إنك تريدين برنامج رياضة أو غذاء، ونعدّه معاً هنا.',
        'en': "I haven't recorded a programme for you yet. Tell me you want an exercise or meal programme and we will build it together right here.",
    },
    'programme.ix.consent_off': {
        'fa': 'برای اینکه برنامه‌ات را نگه دارم و فردا هم یادم باشد، حافظه‌ام باید روشن باشد. از بخش «حافظه و حریم خصوصی» در پروفایل آن را روشن کن و دوباره بگو؛ من همین‌جا برنامه را ثبت می‌کنم. ممنون از لطفت.',
        'ar': 'لكي أحتفظ ببرنامجك وأتذكره غداً، يجب أن تكون الذاكرة مفعّلة. من فضلك فعّليها من «الذاكرة والخصوصية» في الملف الشخصي وأعيدي الطلب، وسأسجل البرنامج هنا. شكراً لك.',
        'en': 'To keep your programme and remember it tomorrow, my memory needs to be on. Please switch it on under "Memory and privacy" in your profile and tell me again; I will record the programme right here. Thank you.',
    },
    'session.origin.programme_step': {
        'fa': 'الان وقت «{item}» از برنامهٔ «{title}» است. انجامش دادی؟ اگر نشد، بگو چه چیزی مانع شد.',
        'ar': 'حان وقت «{item}» من برنامج «{title}». هل أنجزتِه؟ وإن لم تفعلي، فما الذي أعاق؟',
        'en': 'It is time for "{item}" from your programme "{title}". Did you do it? If not, tell me what got in the way.',
    },
    'session.origin.programme_feedback': {
        'fa': 'جلسهٔ امروزِ «{title}» تمام شد. چطور بود؟ اگر چیزی سخت یا دردناک بود، بگو تا برنامه را برایت مناسب‌تر کنم.',
        'ar': 'انتهت جلسة اليوم من «{title}». كيف كانت؟ وإن كان شيء صعباً أو مؤلماً فأخبريني لأجعل البرنامج أنسب لك.',
        'en': 'Today\'s session of "{title}" is over. How was it? If anything was hard or painful, tell me and I will make the programme fit you better.',
    },
    'programme.summary.new': {
        'fa': 'برنامهٔ «{title}» تازه شروع شده است.',
        'ar': 'برنامج «{title}» بدأ للتو.',
        'en': 'Programme "{title}" has just started.',
    },
    'today.energy.ask.allergies': {
        'fa': 'قبل از پیشنهاد غذا بگو: به غذا یا خوراکی خاصی آلرژی داری؟',
        'ar': 'قبل أن أقترح عليك طعاماً قل لي: هل لديك حساسية من طعام معين؟',
        'en': 'Before I suggest food, tell me: are you allergic to any food?',
    },
    'today.energy.recorded.allergies': {
        'fa': 'ثبت کردم: آلرژی غذایی تو: {value}؛ اگر اشتباه است بگو تا اصلاح کنم.',
        'ar': 'سجّلت: حساسيتك الغذائية: {value}؛ إن كان خطأً قل لي لأصحّحه.',
        'en': 'Noted: your food allergy: {value}; if that is wrong, tell me and I will fix it.',
    },
    'today.energy.value.allergies.none': {
        'fa': 'هیچ',
        'ar': 'لا شيء',
        'en': 'none',
    },
    'today.food.unit.plate': {'fa': 'بشقاب', 'ar': 'طبق', 'en': 'plate'},
    'today.food.unit.piece': {'fa': 'عدد', 'ar': 'حبة', 'en': 'piece'},
    'today.food.unit.cup': {'fa': 'پیمانه', 'ar': 'كوب', 'en': 'cup'},
    'today.food.unit.glass': {'fa': 'لیوان', 'ar': 'كأس', 'en': 'glass'},
    'today.food.unit.spoon': {'fa': 'قاشق', 'ar': 'ملعقة', 'en': 'spoonful'},
    'today.food.unit.slice': {'fa': 'تکه', 'ar': 'شريحة', 'en': 'slice'},
    'today.food.unit.handful': {'fa': 'مشت', 'ar': 'حفنة', 'en': 'handful'},
    'today.food.unit.bowl': {'fa': 'کاسه', 'ar': 'وعاء', 'en': 'bowl'},
    'today.food.unit.skewer': {'fa': 'سیخ', 'ar': 'سيخ', 'en': 'skewer'},
    'today.food.unit.can': {'fa': 'قوطی', 'ar': 'علبة', 'en': 'can'},
    'today.food.unit.serving': {'fa': 'پرس', 'ar': 'حصة', 'en': 'serving'},
    'today.food.item': {
        'fa': '{qty} {unit} {name}',
        'ar': '{qty} {unit} {name}',
        'en': '{qty} {unit} of {name}',
    },
    'today.food.logged': {
        'fa': 'ثبت کردم: {items}، حدود {kcal} کیلوکالری.',
        'ar': 'سجّلت: {items}، نحو {kcal} سعرة حرارية.',
        'en': 'Noted: {items}, about {kcal} kcal.',
    },
    'today.food.progress': {
        'fa': 'تا الان حدود {eaten} کیلوکالری خورده‌ای؛ بازهٔ امروزت حدود {low} تا {high} است و حدود {left} کیلوکالری تا پایین بازه مانده.',
        'ar': 'حتى الآن تناولت نحو {eaten} سعرة حرارية؛ نطاق اليوم نحو {low} إلى {high} وبقي نحو {left} سعرة حتى أدنى النطاق.',
        'en': 'So far you have eaten about {eaten} kcal; today\'s range is about {low} to {high} and about {left} kcal remain to the bottom of it.',
    },
    'today.food.within': {
        'fa': 'تا الان حدود {eaten} کیلوکالری خورده‌ای و در بازهٔ امروزت هستی؛ تا سقف بازه حدود {left} کیلوکالری مانده.',
        'ar': 'حتى الآن تناولت نحو {eaten} سعرة حرارية وأنت ضمن نطاق اليوم؛ بقي نحو {left} سعرة حتى أعلى النطاق.',
        'en': 'So far you have eaten about {eaten} kcal and you are inside today\'s range; about {left} kcal remain to the top of it.',
    },
    'today.food.over': {
        'fa': 'تا الان حدود {eaten} کیلوکالری خورده‌ای و از سقف بازهٔ امروزت ({high}) گذشته‌ای؛ مشکلی نیست، فردا دوباره از بازه شروع می‌کنیم.',
        'ar': 'حتى الآن تناولت نحو {eaten} سعرة حرارية وتجاوزت أعلى نطاق اليوم ({high})؛ لا بأس، غداً نبدأ من جديد ضمن النطاق.',
        'en': 'So far you have eaten about {eaten} kcal and passed the top of today\'s range ({high}); that is fine, tomorrow we start again inside the range.',
    },
    'today.food.need_range': {
        'fa': 'برای اینکه بدانم امروز چقدر از بازه مانده، این را هم بگو.',
        'ar': 'لأعرف كم بقي من نطاق اليوم، قل لي هذا أيضاً.',
        'en': 'So I can tell how much of today\'s range is left, tell me this too.',
    },
    'today.food.no_figure': {
        'fa': 'بگو حدوداً چند کیلوکالری می‌خواهی بخوری تا گزینه‌ها را بگویم.',
        'ar': 'قل لي كم سعرة حرارية تريد أن تتناول تقريباً لأذكر لك الخيارات.',
        'en': 'Tell me roughly how many kcal you want to eat and I will give you the options.',
    },
    'today.food.none': {
        'fa': 'برای این مقدار گزینهٔ دقیقی پیدا نکردم؛ یک عدد دیگر بگو.',
        'ar': 'لم أجد خياراً دقيقاً لهذه الكمية؛ قل لي رقماً آخر.',
        'en': 'I could not find an exact option for that amount; tell me another number.',
    },
    'today.food.options': {
        'fa': 'برای حدود {kcal} کیلوکالری یکی از این‌ها را بخور: {items}. کدام را امروز می‌خوری؟',
        'ar': 'لنحو {kcal} سعرة حرارية تناول واحداً من هذه: {items}. أيّها ستتناول اليوم؟',
        'en': 'For about {kcal} kcal, eat one of these: {items}. Which one will you have today?',
    },
    'today.notify.morning.title': {'fa': 'حساب امروزت', 'ar': 'حساب يومك', 'en': 'Your day\'s account'},
    'today.notify.morning.body': {
        'fa': 'حساب امروزت آماده است؛ هر وقت وقت داشتی با هم نگاهش کنیم.',
        'ar': 'حساب يومك جاهز؛ حين يتسع وقتك نلقي نظرة عليه معاً.',
        'en': 'Your day\'s account is ready; whenever you have a moment, let us look at it together.',
    },
    'today.notify.evening.title': {'fa': 'امروز چطور گذشت؟', 'ar': 'كيف مرّ يومك؟', 'en': 'How did today go?'},
    'today.notify.evening.body': {
        'fa': 'یک جمله بگو تا حساب امروزت را کامل کنم.',
        'ar': 'قل لي جملة واحدة لأكمل حساب يومك.',
        'en': 'Tell me one sentence and I will complete your day\'s account.',
    },
    'today.notify.opener.morning': {
        'fa': 'امروز حدود {low} تا {high} کیلوکالری بخور و حدود {burn} کیلوکالری با ورزش بسوزان. اول از کدام شروع می‌کنی؟',
        'ar': 'اليوم تناول نحو {low} إلى {high} سعرة حرارية واحرق نحو {burn} سعرة بالرياضة. بأيّهما تبدأ أولاً؟',
        'en': 'Today eat about {low} to {high} kcal and burn about {burn} kcal with exercise. Which will you start with?',
    },
    'today.notify.opener.morning_intake': {
        'fa': 'امروز حدود {low} تا {high} کیلوکالری برایت مناسب است. صبحانه چه خوردی؟',
        'ar': 'يناسبك اليوم نحو {low} إلى {high} سعرة حرارية. ماذا تناولت على الفطور؟',
        'en': 'About {low} to {high} kcal suits you today. What did you have for breakfast?',
    },
    'today.notify.opener.burn_only': {
        'fa': 'امروز حدود {burn} کیلوکالری باید با حرکت بسوزانی. چه ورزشی را انتخاب می‌کنی؟',
        'ar': 'عليك اليوم أن تحرق نحو {burn} سعرة حرارية بالحركة. أي رياضة تختار؟',
        'en': 'Today you need to burn about {burn} kcal with movement. Which exercise will you choose?',
    },
    'today.notify.opener.evening_meals': {
        'fa': 'هنوز چیزی از خوراکی‌های امروزت نگفته‌ای. امروز چه خوردی؟',
        'ar': 'لم تخبرني بعد بشيء عن طعامك اليوم. ماذا تناولت اليوم؟',
        'en': 'You have not told me anything about your food today yet. What did you eat today?',
    },
    'today.notify.opener.evening_burn': {
        'fa': 'برای امروز حدود {burn} کیلوکالری ورزش مانده است. امروز چه حرکتی انجام دادی؟',
        'ar': 'بقي لهذا اليوم نحو {burn} سعرة حرارية من الرياضة. أي حركة قمت بها اليوم؟',
        'en': 'About {burn} kcal of exercise is still open for today. What movement did you do today?',
    },
    'ask.subject.today_morning': {'fa': 'حساب امروز', 'ar': 'حساب اليوم', 'en': 'your day\'s account'},
    'ask.subject.today_evening': {'fa': 'حساب امروز', 'ar': 'حساب اليوم', 'en': 'your day\'s account'},
    'today.food.slot.breakfast': {'fa': 'صبحانه', 'ar': 'الفطور', 'en': 'breakfast'},
    'today.food.slot.lunch': {'fa': 'ناهار', 'ar': 'الغداء', 'en': 'lunch'},
    'today.food.slot.dinner': {'fa': 'شام', 'ar': 'العشاء', 'en': 'dinner'},
    'today.food.slot.snack': {'fa': 'عصرانه', 'ar': 'الوجبة الخفيفة', 'en': 'your afternoon snack'},
    'today.food.slot_options': {
        'fa': 'برای {slot} حدود {kcal} کیلوکالری یکی از این‌ها را بخور: {items}. کدام را امروز می‌خوری؟',
        'ar': 'لـ{slot} نحو {kcal} سعرة حرارية تناول واحداً من هذه: {items}. أيّها ستتناول اليوم؟',
        'en': 'For {slot}, about {kcal} kcal, have one of these: {items}. Which one will you have today?',
    },
    'today.food.drinks': {
        'fa': 'این نوشیدنی‌ها را انتخاب کن: {items}. بدون شکر و عسل انرژی چای، قهوه، دمنوش و عرقیات تقریباً صفر است؛ هر شکر یا عسل را جدا حساب می‌کنم. کدام را می‌نوشی؟',
        'ar': 'اختر من هذه المشروبات: {items}. بلا سكر وعسل تكاد طاقة الشاي والقهوة والأعشاب والمقطرات تكون صفراً؛ وأحسب السكر أو العسل على حدة. أيّها ستشرب؟',
        'en': 'Pick one of these drinks: {items}. Without sugar or honey, tea, coffee, infusions and herbal distillates have almost no energy; I count any sugar or honey separately. Which one will you drink?',
    },
    'today.energy.recheck': {
        'fa': 'این عدد درست به نظر نمی\u200cرسد.',
        'ar': 'هذا الرقم لا يبدو صحيحاً.',
        'en': 'That number does not look right.',
    },
    'today.energy.recorded.sex': {
        'fa': 'ثبت کردم: {value} هستی.',
        'ar': 'سجّلت: أنت {value}.',
        'en': 'Noted: you are a {value}.',
    },
    'today.energy.recorded.age': {
        'fa': 'ثبت کردم: {value} ساله هستی؛ اگر اشتباه است بگو تا اصلاح کنم.',
        'ar': 'سجّلت: عمرك {value} سنة؛ إن كان خطأً قل لي لأصحّحه.',
        'en': 'Noted: you are {value} years old; if that is wrong, tell me and I will fix it.',
    },
    'today.energy.recorded.height': {
        'fa': 'ثبت کردم: قدت {value} سانتی\u200cمتر است؛ اگر اشتباه است بگو تا اصلاح کنم.',
        'ar': 'سجّلت: طولك {value} سنتيمتراً؛ إن كان خطأً قل لي لأصحّحه.',
        'en': 'Noted: you are {value} cm tall; if that is wrong, tell me and I will fix it.',
    },
    'today.energy.recorded.weight': {
        'fa': 'ثبت کردم: وزنت {value} کیلوگرم است؛ اگر اشتباه است بگو تا اصلاح کنم.',
        'ar': 'سجّلت: وزنك {value} كيلوغراماً؛ إن كان خطأً قل لي لأصحّحه.',
        'en': 'Noted: you weigh {value} kg; if that is wrong, tell me and I will fix it.',
    },
    'today.energy.recorded.day': {
        'fa': 'ثبت کردم: روزهایت بیشتر {value} می\u200cگذرد.',
        'ar': 'سجّلت: أيامك تمضي غالباً {value}.',
        'en': 'Noted: your days mostly go like this: {value}.',
    },
    'today.energy.recorded.goal': {
        'fa': 'ثبت کردم: هدفت {value} است.',
        'ar': 'سجّلت: هدفك هو {value}.',
        'en': 'Noted: your aim is {value}.',
    },
    'today.energy.recorded.pregnant': {
        'fa': 'ثبت کردم: {value}.',
        'ar': 'سجّلت: {value}.',
        'en': 'Noted: {value}.',
    },
    'today.energy.value.sex.male': {
        'fa': 'مرد',
        'ar': 'رجل',
        'en': 'man',
    },
    'today.energy.value.sex.female': {
        'fa': 'زن',
        'ar': 'امرأة',
        'en': 'woman',
    },
    'today.energy.value.day.sit': {
        'fa': 'نشسته و پشت میز',
        'ar': 'جالساً خلف مكتب',
        'en': 'sitting at a desk',
    },
    'today.energy.value.day.stand': {
        'fa': 'سرپا و در حرکت',
        'ar': 'واقفاً ومتحركاً',
        'en': 'on your feet and moving',
    },
    'today.energy.value.day.hard': {
        'fa': 'با کار بدنی سنگین',
        'ar': 'بعمل بدني شاق',
        'en': 'with heavy physical work',
    },
    'today.energy.value.goal.lose': {
        'fa': 'کاهش وزن',
        'ar': 'إنقاص الوزن',
        'en': 'losing weight',
    },
    'today.energy.value.goal.maintain': {
        'fa': 'حفظ وزن',
        'ar': 'الحفاظ على الوزن',
        'en': 'keeping your weight',
    },
    'today.energy.value.goal.gain': {
        'fa': 'افزایش وزن',
        'ar': 'زيادة الوزن',
        'en': 'gaining weight',
    },
    'today.energy.value.pregnant.yes': {
        'fa': 'باردار هستی',
        'ar': 'أنتِ حامل',
        'en': 'you are pregnant',
    },
    'today.energy.value.pregnant.no': {
        'fa': 'باردار نیستی',
        'ar': 'أنتِ لستِ حاملاً',
        'en': 'you are not pregnant',
    },
    'today.coach.done_today': {
        'fa': 'سهم امروزت را انجام داده\u200cای؛ بدنت را با کمی کشش و استراحت همراهی کن.',
        'ar': 'أنجزتَ نصيب اليوم؛ رافق جسمك بقليل من الإطالة والراحة.',
        'en': "You have done today's share; give your body a little stretching and rest.",
    },
    'today.coach.focus': {
        'fa': 'تمرکز امروز: {muscles}؛ مثلاً با {activities}.',
        'ar': 'تركيز اليوم: {muscles}؛ مثلاً عبر {activities}.',
        'en': "Today's focus: {muscles}; for example with {activities}.",
    },
    'today.coach.strength_due': {
        'fa': 'این هفته هنوز {left} جلسه تمرین قدرتی مانده است.',
        'ar': 'ما زالت هذا الأسبوع {left} جلسة تمرين قوة.',
        'en': '{left} strength session(s) are still due this week.',
    },
    'today.coach.balance_due': {
        'fa': 'برای تعادل، این هفته {left} جلسه تمرین تعادل یا یوگا بگذار.',
        'ar': 'للتوازن، خصّص هذا الأسبوع {left} جلسة توازن أو يوغا.',
        'en': 'For balance, plan {left} balance or yoga session(s) this week.',
    },
    'journey.care.chest': {
        'fa': 'تا رسیدن به پزشک: فعالیت سنگین نکن، زمان و شدت دردها را یادداشت کن و فهرست داروها و نوار یا آزمایش‌های قبلی را آماده کن. اگر درد شدید شد یا تنگی نفس، عرق سرد یا درد به دست و فک آمد، فوراً به اورژانس برو یا ۱۱۵ را بگیر.',
        'ar': 'حتى موعد الطبيب: تجنّب المجهود الشاق، دوّن وقت الألم وشدته، وجهّز قائمة أدويتك وتخطيط القلب أو التحاليل السابقة. وإن اشتد الألم أو ظهر ضيق في التنفس أو عرق بارد أو ألم في الذراع والفك فاذهب فوراً إلى الطوارئ.',
        'en': 'Until you see the doctor: avoid strenuous activity, note when the pain comes and how strong it is, and get your medicine list and any earlier ECG or tests ready. If the pain gets severe or comes with shortness of breath, a cold sweat or pain in the arm or jaw, go to the emergency room now.',
    },
    'journey.care.generic': {
        'fa': 'تا رسیدن به پزشک: علائمت را با زمان و شدتشان یادداشت کن و فهرست داروهایت را آماده کن. اگر ناگهان بدتر شد، فوراً به اورژانس برو.',
        'ar': 'حتى موعد الطبيب: دوّن أعراضك مع وقتها وشدتها وجهّز قائمة أدويتك. وإن ساءت حالتك فجأة فاذهب فوراً إلى الطوارئ.',
        'en': 'Until you see the doctor: note your symptoms with their time and strength and get your medicine list ready. If it suddenly gets worse, go to the emergency room now.',
    },
    'journey.interview.chest': {
        'fa': 'برای اینکه دقیق‌تر کمکت کنم: برایم تعریف کن چه شده و چه چیزی باعث شد بخواهی متخصص قلب را ببینی؟',
        'ar': 'لأساعدك بدقة أكبر: احكِ لي ما الذي حدث وما الذي جعلك تريد زيارة طبيب القلب؟',
        'en': 'So I can help you more precisely: tell me what happened and what made you want to see a heart specialist?',
    },
    'journey.interview.generic': {
        'fa': 'برای اینکه دقیق‌تر کمکت کنم: برایم تعریف کن چه شده و چرا می‌خواهی به این پزشک مراجعه کنی؟',
        'ar': 'لأساعدك بدقة أكبر: احكِ لي ما الذي حدث ولماذا تريد مراجعة هذا الطبيب؟',
        'en': 'So I can help you more precisely: tell me what happened and why you want to see this doctor?',
    },
    'journey.followup.lead': {
        'fa': 'ممنون که برایم توضیح دادی.',
        'ar': 'شكراً لأنك شرحت لي.',
        'en': 'Thank you for explaining.',
    },
    'journey.followup.marker': {
        'fa': 'برای اینکه دقیق‌تر کمکت کنم،',
        'ar': 'لأساعدك بدقة أكبر،',
        'en': 'So I can help you more precisely,',
    },
    'journey.followup.fallback': {
        'fa': 'از کی این حالت را داری و روی خواب، کار و حال روحی‌ات چه اثری گذاشته است؟',
        'ar': 'منذ متى تعاني من ذلك، وكيف أثّر على نومك وعملك ومزاجك؟',
        'en': 'how long has this been going on, and how has it affected your sleep, work and mood?',
    },
    'journey.markers.followup': {
        'fa': ('ممنون که برایم توضیح دادی',),
        'ar': ('شكراً لأنك شرحت لي',),
        'en': ('thank you for explaining',),
    },
    'journey.markers.interview': {
        'fa': ('برای اینکه دقیق‌تر کمکت کنم',),
        'ar': ('لأساعدك بدقة أكبر',),
        'en': ('so i can help you more precisely',),
    },
    'report.kind.health_status': {
        'fa': 'گزارش وضعیت سلامت من',
        'ar': 'تقرير حالتي الصحية',
        'en': 'My health status report',
    },
    'report.kind.doctor_visit': {
        'fa': 'خلاصه برای ملاقات پزشک',
        'ar': 'ملخص لزيارة الطبيب',
        'en': 'Summary for my doctor visit',
    },
    'report.kind.nutrition': {
        'fa': 'گزارش رژیم غذایی من',
        'ar': 'تقرير نظامي الغذائي',
        'en': 'My nutrition report',
    },
    'report.kind.lifestyle': {
        'fa': 'گزارش سبک زندگی من',
        'ar': 'تقرير نمط حياتي',
        'en': 'My lifestyle report',
    },
    'report.kind.exercise_plan': {
        'fa': 'برنامهٔ ورزشی من',
        'ar': 'برنامجي الرياضي',
        'en': 'My exercise plan',
    },
    'report.section.about': {
        'fa': 'درباره من',
        'ar': 'عني',
        'en': 'About me',
    },
    'report.section.reason': {
        'fa': 'دلیل مراجعه',
        'ar': 'سبب الزيارة',
        'en': 'Reason for the visit',
    },
    'report.section.concerns': {
        'fa': 'مشکلات و نگرانی\u200cهای سلامت',
        'ar': 'المشكلات والمخاوف الصحية',
        'en': 'Health concerns',
    },
    'report.section.timeline': {
        'fa': 'سیر ماجرا',
        'ar': 'تسلسل الأعراض',
        'en': 'How it developed',
    },
    'report.section.history': {
        'fa': 'سابقه',
        'ar': 'السوابق',
        'en': 'History',
    },
    'report.section.allergies': {
        'fa': 'حساسیت\u200cها',
        'ar': 'الحساسية',
        'en': 'Allergies',
    },
    'report.section.meds': {
        'fa': 'داروهایی که مصرف می\u200cکنم',
        'ar': 'الأدوية التي أتناولها',
        'en': 'Medicines I take',
    },
    'report.section.sleep': {
        'fa': 'خواب',
        'ar': 'النوم',
        'en': 'Sleep',
    },
    'report.section.work': {
        'fa': 'کار',
        'ar': 'العمل',
        'en': 'Work',
    },
    'report.section.goals': {
        'fa': 'هدف\u200cها',
        'ar': 'الأهداف',
        'en': 'Goals',
    },
    'report.section.household': {
        'fa': 'خانواده و زندگی',
        'ar': 'الأسرة والحياة',
        'en': 'Home and family',
    },
    'report.section.interests': {
        'fa': 'علاقه\u200cمندی\u200cها',
        'ar': 'الاهتمامات',
        'en': 'Interests',
    },
    'report.section.food': {
        'fa': 'ترجیح\u200cهای غذایی',
        'ar': 'التفضيلات الغذائية',
        'en': 'Food preferences',
    },
    'report.section.exercise': {
        'fa': 'ترجیح\u200cهای ورزشی',
        'ar': 'التفضيلات الرياضية',
        'en': 'Exercise preferences',
    },
    'report.section.plan_nutrition': {
        'fa': 'برنامهٔ غذایی این هفته',
        'ar': 'الخطة الغذائية لهذا الأسبوع',
        'en': "This week's meal plan",
    },
    'report.section.plan_exercise': {
        'fa': 'برنامهٔ ورزش این هفته',
        'ar': 'الخطة الرياضية لهذا الأسبوع',
        'en': "This week's exercise plan",
    },
    'report.section.week': {
        'fa': 'این هفته',
        'ar': 'هذا الأسبوع',
        'en': 'This week',
    },
    'report.section.follow_up': {
        'fa': 'پیگیری',
        'ar': 'المتابعة',
        'en': 'Follow-up',
    },
    'report.section.questions': {
        'fa': 'سؤال\u200cهایی که می\u200cخواهم از پزشک بپرسم',
        'ar': 'أسئلة أريد أن أطرحها على الطبيب',
        'en': 'Questions I want to ask the doctor',
    },
    'report.about.name': {
        'fa': 'نام: {name}',
        'ar': 'الاسم: {name}',
        'en': 'Name: {name}',
    },
    'report.about.age': {
        'fa': 'سن: {age} سال',
        'ar': 'العمر: {age} سنة',
        'en': 'Age: {age} years',
    },
    'report.meds.times': {
        'fa': 'ساعت مصرف: {times}',
        'ar': 'مواعيد التناول: {times}',
        'en': 'times: {times}',
    },
    'report.plan.line': {
        'fa': 'روز {day}: {title}',
        'ar': 'اليوم {day}: {title}',
        'en': 'Day {day}: {title}',
    },
    'report.plan.line_timed': {
        'fa': 'روز {day}، ساعت {time}: {title}',
        'ar': 'اليوم {day}، الساعة {time}: {title}',
        'en': 'Day {day}, {time}: {title}',
    },
    'report.week.line': {
        'fa': 'این هفته {done} کار را انجام دادم و {not_done} کار را انجام ندادم',
        'ar': 'هذا الأسبوع أنجزت {done} وفاتني {not_done}',
        'en': 'This week I did {done} and did not do {not_done}',
    },
    'report.followup.open': {
        'fa': 'برای این موضوع پیگیری مراقبتی فعال است',
        'ar': 'هناك متابعة رعاية نشطة لهذا الموضوع',
        'en': 'A care follow-up is active for this',
    },
    'report.sleep.line': {
        'fa': 'خواب: {hours} ساعت',
        'ar': 'النوم: {hours} ساعات',
        'en': 'Sleep: {hours} hours',
    },
    'report.question.1': {
        'fa': 'علت احتمالی این مشکل چیست و چه بررسی\u200cهایی لازم است؟',
        'ar': 'ما السبب المحتمل لهذه المشكلة وما الفحوصات اللازمة؟',
        'en': 'What could be causing this, and which tests are needed?',
    },
    'report.question.2': {
        'fa': 'تا ملاقات بعدی چه کارهایی را انجام بدهم و از چه کارهایی پرهیز کنم؟',
        'ar': 'ماذا أفعل وماذا أتجنب حتى الموعد القادم؟',
        'en': 'What should I do and avoid until the next visit?',
    },
    'report.question.3': {
        'fa': 'چه نشانه\u200cهایی یعنی باید زودتر مراجعه کنم؟',
        'ar': 'ما العلامات التي تعني أن عليّ المراجعة قبل الموعد؟',
        'en': 'Which signs mean I should come back sooner?',
    },
    # R-110 am.1 / R-148: the PDF file of ONE programme (its plan, how to do it, its own progress) and the page furniture of every PDF
    'report.section.programme_plan': {'fa': 'برنامه', 'ar': 'الخطة', 'en': 'Plan'},
    'report.section.programme_how': {'fa': 'روش انجام', 'ar': 'طريقة التنفيذ', 'en': 'How to do it'},
    'report.section.programme_progress': {'fa': 'پیشرفت', 'ar': 'التقدم', 'en': 'Progress'},
    'report.programme.food': {'fa': '{name} ({qty} {unit})', 'ar': '{name} ({qty} {unit})', 'en': '{name} ({qty} {unit})'},
    'report.programme.meal': {
        'fa': '{slot}{at}: {foods}؛ حدود {kcal} کیلوکالری.',
        'ar': '{slot}{at}: {foods}؛ حوالي {kcal} سعرة حرارية.',
        'en': '{slot}{at}: {foods}; about {kcal} kcal.',
    },
    'report.programme.meal.nokcal': {'fa': '{slot}{at}: {foods}.', 'ar': '{slot}{at}: {foods}.', 'en': '{slot}{at}: {foods}.'},
    'report.programme.about': {
        'fa': 'برنامهٔ «{title}» که با صدی ساخته‌شده است؛ ثبت‌شده در {day}.',
        'ar': 'برنامج «{title}» رتّبته مع صدي؛ سُجّل في {day}.',
        'en': 'The programme "{title}" built with Sedi; recorded on {day}.',
    },
    'report.programme.week': {
        'fa': 'این هفته {done} نوبت از {planned} نوبت انجام شده است ({percent}%).',
        'ar': 'هذا الأسبوع أُنجزت {done} حصة من {planned} حصة ({percent}%).',
        'en': 'This week {done} of {planned} sessions are done ({percent}%).',
    },
    'report.programme.month': {
        'fa': 'در سی روز گذشته {done} نوبت از {planned} نوبت انجام شده است ({percent}%).',
        'ar': 'في الأيام الثلاثين الماضية أُنجزت {done} حصة من {planned} حصة ({percent}%).',
        'en': 'In the last thirty days {done} of {planned} sessions are done ({percent}%).',
    },
    'report.pdf.generated': {'fa': 'تهیه‌شده در {day}', 'ar': 'أُعدّ في {day}', 'en': 'Prepared on {day}'},
    'report.pdf.page': {'fa': 'صفحهٔ {n}', 'ar': 'صفحة {n}', 'en': 'Page {n}'},
    'report.note': {
        'fa': 'این گزارش فقط از چیزهایی ساخته شده که خودت به صدی گفته\u200cای یا ثبت کرده\u200cای و تشخیص پزشکی نیست.',
        'ar': 'بُني هذا التقرير فقط على ما أخبرتَ به صدي أو سجّلته بنفسك، وهو ليس تشخيصاً طبياً.',
        'en': 'This report is built only from what you told Sedi or recorded yourself. It is not a medical diagnosis.',
    },
    'session.origin.event_day_of': {
        'fa': 'امروز ساعت {time} «{title}»{place} داری. برای رفتن آماده\u200cای؟',
        'ar': 'لديك اليوم الساعة {time} «{title}»{place}. هل أنت مستعد للذهاب؟',
        'en': 'Today at {time} you have “{title}”{place}. Are you ready to go?',
    },
    'session.origin.event_day_of_issue': {
        'fa': 'امروز ساعت {time} «{title}»{place} داری. دربارهٔ «{issue}» چیزی هست که بخواهی در این نوبت بگویی یا بپرسی؟',
        'ar': 'لديك اليوم الساعة {time} «{title}»{place}. هل هناك ما تريد قوله أو سؤاله بشأن «{issue}» في هذا الموعد؟',
        'en': 'Today at {time} you have “{title}”{place}. Is there anything about “{issue}” you want to say or ask at this appointment?',
    },
    'session.origin.event_pre': {
        'fa': 'ساعت {time} «{title}»{place} داری. الان حالت چطور است؟',
        'ar': 'الساعة {time} لديك «{title}»{place}. كيف حالك الآن؟',
        'en': 'At {time} you have “{title}”{place}. How are you feeling right now?',
    },
    'session.origin.event_pre_issue': {
        'fa': 'ساعت {time} «{title}»{place} داری. «{issue}» الان چطور است؟',
        'ar': 'الساعة {time} لديك «{title}»{place}. كيف حال «{issue}» الآن؟',
        'en': 'At {time} you have “{title}”{place}. How is “{issue}” right now?',
    },
    'event_care.title.day_of': {
        'fa': 'نوبت امروز',
        'ar': 'موعد اليوم',
        'en': "Today's appointment",
    },
    'event_care.title.pre': {
        'fa': 'نوبتت نزدیک است',
        'ar': 'موعدك قريب',
        'en': 'Your appointment is coming up',
    },
    'event_care.body.day_of': {
        'fa': '{who}امروز ساعت {time} «{title}»{place} داری',
        'ar': '{who}لديك اليوم الساعة {time} «{title}»{place}',
        'en': '{who}Today at {time} you have “{title}”{place}',
    },
    'event_care.body.pre': {
        'fa': '{who}ساعت {time} «{title}»{place} داری. آماده\u200cای؟ حالت چطور است؟',
        'ar': '{who}الساعة {time} لديك «{title}»{place}. هل أنت مستعد؟ كيف حالك؟',
        'en': '{who}At {time} you have “{title}”{place}. Ready? How are you feeling?',
    },
    'event_care.place': {
        'fa': ' در {location}',
        'ar': ' في {location}',
        'en': ' at {location}',
    },
    # R-149: the programme interview (Sedi builds an exercise / nutrition programme WITH the user, by questions - never in one breath)
    'programme.ix.kind': {
        'fa': 'خوشحال می‌شوم برنامهٔ ورزشی‌ات را با هم بچینیم. چند چیز را از تو می‌پرسم تا دقیقاً مناسب تو باشد. اول بگو چه نوع برنامه‌ای می‌خواهی: فیزیوتراپی، باشگاه، یک ورزش مشخص مثل شنا، تمرین در خانه، یا برنامه‌ای که خودت داری و می‌خواهی داخل صدی اجرا کنیم؟',
        'ar': 'يسعدني أن نرتّب برنامجك الرياضي معًا. سأسألك عن بعض الأمور ليناسبك تمامًا. أولًا قل لي أي نوع من البرامج تريد: علاجًا طبيعيًا، أم نادٍ رياضي، أم رياضة محددة كالسباحة، أم تمرينًا في البيت، أم برنامجًا لديك وتريد تنفيذه داخل صدي؟',
        'en': 'I would be glad to build your exercise programme with you. I will ask you a few things so it fits you exactly. Tell me which kind you want: physiotherapy, the gym, one particular sport such as swimming, training at home, or a programme you already have and want to run inside Sedi?',
    },
    'programme.ix.own': {
        'fa': 'برنامه‌ات را همین‌جا بنویس؛ هر تمرین را با روزها و مدتش، مثلاً: شنا شنبه و دوشنبه ۴۵ دقیقه.',
        'ar': 'اكتب برنامجك هنا، كل تمرين مع أيامه ومدته، مثلًا: سباحة السبت والاثنين 45 دقيقة.',
        'en': 'Write your programme here, each exercise with its days and length, for example: swimming Saturday and Monday 45 minutes.',
    },
    'programme.ix.own.fail': {
        'fa': 'نتوانستم تمرین‌ها را دقیق بخوانم؛ بیا با پرسش‌های خودم جلو برویم.',
        'ar': 'لم أستطع قراءة التمارين بدقة؛ فلنمضِ بأسئلتي.',
        'en': 'I could not read the exercises exactly; let us go on with my own questions.',
    },
    'programme.ix.athlete': {
        'fa': 'ورزشکار هستی یا تازه شروع می‌کنی؟ بگو حرفه‌ای هستم، گاهی ورزش می‌کنم، یا تازه شروع می‌کنم.',
        'ar': 'هل أنت رياضي أم تبدأ للتو؟ قل إنك محترف، أو تتمرن أحيانًا، أو تبدأ الآن.',
        'en': 'Are you an athlete or just starting? Tell me: I train professionally, I exercise sometimes, or I am just starting.',
    },
    'programme.ix.goal': {
        'fa': 'هدفت از این برنامه چیست؟ مثلاً کاهش وزن، عضله‌سازی، تناسب اندام و سلامت، بازتوانی بعد از آسیب، یا استقامت.',
        'ar': 'ما هدفك من هذا البرنامج؟ مثلًا إنقاص الوزن، أو بناء العضلات، أو اللياقة والصحة، أو التأهيل بعد إصابة، أو التحمّل.',
        'en': 'What is your aim with this programme? For example weight loss, building muscle, fitness and health, recovery after an injury, or endurance.',
    },
    'programme.ix.days': {
        'fa': 'در هفته چند روز می‌توانی تمرین کنی؟',
        'ar': 'كم يومًا في الأسبوع تستطيع أن تتمرن؟',
        'en': 'How many days a week can you train?',
    },
    'programme.ix.minutes': {
        'fa': 'در هر جلسه چقدر وقت داری؟ مثلاً ۳۰ دقیقه یا یک ساعت.',
        'ar': 'كم من الوقت لديك في كل جلسة؟ مثلًا 30 دقيقة أو ساعة.',
        'en': 'How much time do you have in each session? For example 30 minutes or an hour.',
    },
    'programme.ix.time': {
        'fa': 'چه ساعتی از روز برایت مناسب‌تر است؟ مثلاً ۷ صبح یا ۶ عصر؛ همان ساعت را یادآور می‌گذارم.',
        'ar': 'أي وقت من اليوم يناسبك أكثر؟ مثلًا السابعة صباحًا أو السادسة مساءً؛ سأضع التذكير في ذلك الوقت.',
        'en': 'Which time of the day suits you best? For example 7 in the morning or 6 in the evening; I will set the reminder for that time.',
    },
    'programme.ix.limit': {
        'fa': 'درد، آسیب یا محدودیتی در بدنت هست که باید رعایت کنم؟ اگر نیست بگو ندارم.',
        'ar': 'هل لديك ألم أو إصابة أو قيد في جسمك يجب أن أراعيه؟ إن لم يكن قل لا يوجد.',
        'en': 'Is there any pain, injury or limit in your body I should respect? If there is none, say so.',
    },
    'programme.ix.n.goal': {
        'fa': 'با هم یک برنامهٔ غذایی مناسب خودت می‌چینیم. چند چیز را از تو می‌پرسم. هدفت چیست: کاهش وزن، افزایش وزن، حفظ وزن فعلی، یا مراقبت برای یک بیماری؟',
        'ar': 'سنرتّب معًا برنامجًا غذائيًا يناسبك. سأسألك عن بعض الأمور. ما هدفك: إنقاص الوزن، أم زيادته، أم الحفاظ على وزنك الحالي، أم العناية بحالة مرضية؟',
        'en': 'We will build a nutrition programme that suits you together. I will ask you a few things. What is your aim: lose weight, gain weight, keep your current weight, or care for a health condition?',
    },
    'programme.ix.n.condition': {
        'fa': 'برای مراقبت غذایی از یک بیماری باید وضعیتت را دقیق‌تر بشناسم. بگو چه مشکلی داری و دکترت چه توصیه‌ای کرده است؟',
        'ar': 'للعناية الغذائية بحالة مرضية يجب أن أعرف وضعك بدقة أكبر. قل لي ما مشكلتك وماذا أوصى طبيبك؟',
        'en': 'To care for a health condition through food I need to know your situation better. Tell me what the problem is and what your doctor advised.',
    },
    'programme.ix.n.meals': {
        'fa': 'در روز چند وعده می‌خوری؟ مثلاً سه وعدهٔ اصلی و یک میان‌وعده، یعنی چهار.',
        'ar': 'كم وجبة تتناول في اليوم؟ مثلًا ثلاث وجبات رئيسية ووجبة خفيفة، أي أربع.',
        'en': 'How many meals do you eat a day? For example three main meals and a snack, which is four.',
    },
    'programme.ix.n.avoid': {
        'fa': 'غذایی هست که دوست نداری یا نمی‌توانی بخوری؟ اگر نیست بگو ندارم.',
        'ar': 'هل هناك طعام لا تحبه أو لا تستطيع تناوله؟ إن لم يكن قل لا يوجد.',
        'en': 'Is there any food you dislike or cannot eat? If there is none, say so.',
    },
    'programme.ix.n.times': {
        'fa': 'صبحانه، ناهار و شام را معمولاً ساعت چند می‌خوری؟',
        'ar': 'في أي ساعة تتناول عادة الفطور والغداء والعشاء؟',
        'en': 'At what time do you usually eat breakfast, lunch and dinner?',
    },
    'programme.ix.reask': {
        'fa': 'دقیق متوجه نشدم؛ یک بار دیگر می‌پرسم: {question}',
        'ar': 'لم أفهم بدقة؛ أسأل مرة أخرى: {question}',
        'en': 'I did not understand exactly; let me ask once more: {question}',
    },
    'programme.ix.propose.exercise': {
        'fa': 'برنامهٔ پیشنهادی من:\n{lines}\n\n{note}اسم پیشنهادی: «{name}». تأیید می‌کنی یا اسم دیگری می‌خواهی؟',
        'ar': 'برنامجي المقترح:\n{lines}\n\n{note}الاسم المقترح: «{name}». هل توافق أم تريد اسمًا آخر؟',
        'en': 'My suggested programme:\n{lines}\n\n{note}Suggested name: «{name}». Do you agree, or do you want another name?',
    },
    'programme.ix.propose.nutrition': {
        'fa': 'این برنامهٔ غذایی پیشنهادی من برای توست؛ هر وعده تقریباً به اندازهٔ انرژی روزانهٔ تو چیده شده است:\n{lines}\n\n{note}نامی که برایش پیشنهاد می‌کنم «{name}» است. اگر موافقی بگو بله تا با همین نام ذخیره کنم و وعده‌ها را هم یادآور بگذارم؛ یا نام دلخواهت را بنویس.',
        'ar': 'هذا برنامجي الغذائي المقترح لك؛ رتّبت كل وجبة تقريبًا بحسب طاقتك اليومية:\n{lines}\n\n{note}الاسم الذي أقترحه له «{name}». إن وافقت قل نعم لأحفظه بهذا الاسم وأضع تذكيرات الوجبات؛ أو اكتب اسمك المفضل.',
        'en': 'This is the nutrition programme I suggest for you; each meal is sized roughly to your daily energy:\n{lines}\n\n{note}The name I suggest is «{name}». If you agree say yes and I save it with this name and set the meal reminders; or write a name you prefer.',
    },
    'programme.ix.line.exercise': {
        'fa': '• {activity}: {days}، {minutes} دقیقه، ساعت {time}',
        'ar': '• {activity}: {days}، {minutes} دقيقة، الساعة {time}',
        'en': '• {activity}: {days}, {minutes} minutes, at {time}',
    },
    'programme.ix.line.exercise.notime': {
        'fa': '• {activity}: {days}، {minutes} دقیقه',
        'ar': '• {activity}: {days}، {minutes} دقيقة',
        'en': '• {activity}: {days}, {minutes} minutes',
    },
    'programme.ix.revised': {
        'fa': 'با چیزی که الان گفتی برنامه را اصلاح کردم.',
        'ar': 'عدّلت البرنامج وفق ما قلته الآن.',
        'en': 'I adjusted the programme to what you just told me.',
    },
    'programme.ix.line.nutrition': {
        'fa': '• {slot}، ساعت {time}: {foods} (حدود {kcal} کالری)',
        'ar': '• {slot}، الساعة {time}: {foods} (نحو {kcal} سعرة)',
        'en': '• {slot}, at {time}: {foods} (about {kcal} kcal)',
    },
    'programme.ix.clearance': {
        'fa': 'پزشکت دربارهٔ ورزش کردن با این مشکل نظری داده است؟ اگر هنوز نپرسیده‌ای بگو نه.',
        'ar': 'هل أعطاك طبيبك رأيًا في ممارسة الرياضة مع هذه المشكلة؟ إن لم تسأله بعد فقل لا.',
        'en': 'Has your doctor said anything about exercising with this? If you have not asked yet, just say no.',
    },
    'programme.ix.known': {
        'fa': 'از گفتگوهای قبلی می‌دانم: {facts}. همین را در نظر می‌گیرم و دوباره نمی‌پرسم.',
        'ar': 'أعرف من حديثنا السابق: {facts}. سآخذ هذا في الحسبان ولن أسأل عنه مرة أخرى.',
        'en': 'From our earlier talks I know: {facts}. I will use that and not ask again.',
    },
    'programme.ix.note.clearance': {
        'fa': 'چون هنوز نظر پزشکت را نداری، فقط حرکت‌های خیلی ملایم گذاشتم؛ اگر پزشک اجازه داد، آن را به‌تدریج سنگین‌تر می‌کنیم. اگر هنگام حرکت درد تیز، سرگیجه یا تنگی نفس داشتی همان لحظه متوقف شو.\n\n',
        'ar': 'لأنك لم تأخذ رأي طبيبك بعد وضعت حركات لطيفة جدًا فقط؛ وإن سمح الطبيب نزيدها تدريجيًا. وإن شعرت أثناء الحركة بألم حاد أو دوار أو ضيق نفس فتوقف في الحال.\n\n',
        'en': 'Because you do not have your doctor\'s view yet, I kept only very gentle movements; if the doctor agrees we raise it step by step. If you feel sharp pain, dizziness or shortness of breath while moving, stop at once.\n\n',
    },
    'programme.ix.note.age': {
        'fa': 'با توجه به سنت، حرکت‌ها را ملایم و کوتاه انتخاب کردم؛ اگر هنگام حرکت درد تیز، سرگیجه یا تنگی نفس داشتی همان لحظه متوقف شو.\n\n',
        'ar': 'بحسب عمرك اخترت حركات لطيفة وقصيرة؛ وإن شعرت أثناء الحركة بألم حاد أو دوار أو ضيق نفس فتوقف في الحال.\n\n',
        'en': 'Given your age I chose gentle, short movements; if you feel sharp pain, dizziness or shortness of breath while moving, stop at once.\n\n',
    },
    'programme.ix.note.limit': {
        'fa': 'چون محدودیتی گفتی، حرکت‌ها را ملایم انتخاب کردم؛ اگر هنگام حرکت درد تیز، سرگیجه یا تنگی نفس داشتی همان لحظه متوقف شو.\n\n',
        'ar': 'لأنك ذكرت قيدًا اخترت حركات لطيفة؛ وإن شعرت أثناء الحركة بألم حاد أو دوار أو ضيق نفس فتوقف في الحال.\n\n',
        'en': 'Because you mentioned a limit I chose gentle movements; if you feel sharp pain, dizziness or shortness of breath while moving, stop at once.\n\n',
    },
    'programme.ix.saved': {
        'fa': 'ذخیره شد: «{name}». آن را در بخش تناسب اندام می‌بینی و همان‌جا انجام‌شده یا بازخوردت را می‌زنی.{reminders}',
        'ar': 'تم الحفظ: «{name}». ستراه في قسم اللياقة وهناك تضع علامة الإنجاز أو رأيك.{reminders}',
        'en': 'Saved: «{name}». You will see it in the Fitness section and mark it done or give feedback there.{reminders}',
    },
    'programme.ix.saved.reminders': {
        'fa': ' یادآور را روی ساعتی که گفتی گذاشتم.',
        'ar': ' وضعت التذكير على الوقت الذي ذكرته.',
        'en': ' I set the reminder at the time you gave.',
    },
    'programme.ix.saved.reminders.exercise': {
        'fa': ' یادآور را روی ساعتی که گفتی گذاشتم و بعد از پایان تمرین هم می‌پرسم چطور بود.',
        'ar': ' وضعت التذكير على الوقت الذي ذكرته، وبعد انتهاء التمرين أسألك كيف كان.',
        'en': ' I set the reminder at the time you gave and I will ask how it went when the session ends.',
    },
    'programme.feedback.title': {
        'fa': '«{title}» تمام شد؟ چطور بود؟',
        'ar': 'هل انتهى «{title}»؟ كيف كان؟',
        'en': 'Is «{title}» done? How was it?',
    },
    'programme.item.warm_up': {'fa': 'گرم‌کردن', 'ar': 'إحماء', 'en': 'Warm-up'},
    'programme.ix.lean.head': {
        'fa': '{days}، ساعت {time}، {minutes} دقیقه:',
        'ar': '{days}، الساعة {time}، {minutes} دقيقة:',
        'en': '{days}, at {time}, {minutes} minutes:',
    },
    'programme.ix.lean.head.notime': {
        'fa': '{days}، {minutes} دقیقه:',
        'ar': '{days}، {minutes} دقيقة:',
        'en': '{days}, {minutes} minutes:',
    },
    'programme.ix.lean.warm': {
        'fa': '• گرم‌کردن: {n} دقیقه',
        'ar': '• إحماء: {n} دقائق',
        'en': '• Warm-up: {n} minutes',
    },
    'programme.ix.lean.stretch': {
        'fa': '• کشش، هر کدام {n} دقیقه: {names}',
        'ar': '• إطالة، لكل حركة {n} دقائق: {names}',
        'en': '• Stretching, {n} minutes each: {names}',
    },
    'programme.ix.lean.strength': {
        'fa': '• قدرتی، هر کدام {n} دقیقه: {names}',
        'ar': '• تقوية، لكل حركة {n} دقائق: {names}',
        'en': '• Strength, {n} minutes each: {names}',
    },
    'programme.ix.guard': {
        'fa': 'برای این هدف الان برنامهٔ کاهش یا افزایش وزن نمی‌چینم؛ اگر بخواهی یک برنامهٔ غذایی برای حفظ وزن و غذای سالم می‌چینم.',
        'ar': 'لهذا الهدف لا أرتّب الآن برنامجًا لإنقاص الوزن أو زيادته؛ إن أردت رتّبت برنامجًا للحفاظ على الوزن والغذاء الصحي.',
        'en': 'For this aim I do not build a weight loss or weight gain programme right now; if you like I build one for keeping your weight and eating healthily.',
    },
    'programme.ix.failed': {
        'fa': 'الان نتوانستم برنامه را ذخیره کنم؛ کمی بعد دوباره بگو بله.',
        'ar': 'لم أستطع حفظ البرنامج الآن؛ قل نعم مرة أخرى بعد قليل.',
        'en': 'I could not save the programme just now; say yes again in a moment.',
    },
    'programme.ix.name.ask': {
        'fa': 'پس نام دلخواهت را برای این برنامه بنویس.',
        'ar': 'إذن اكتب الاسم الذي تفضّله لهذا البرنامج.',
        'en': 'Then write the name you prefer for this programme.',
    },
    'programme.ix.limit.none': {'fa': 'ندارد', 'ar': 'لا يوجد', 'en': 'none'},
    'programme.move.warm_up': {
        'fa': 'گرم\u200cکردن پنج\u200cدقیقه\u200cای، پیش از حرکت\u200cها: دو دقیقه درجا راه برو، یک دقیقه شانه\u200cها و دست\u200cها را بچرخان، یک دقیقه لگن و تنه را آرام بچرخان و یک دقیقه مچ پاها را بچرخان؛ تا بدنت گرم نشده سراغ حرکت اصلی نرو.',
        'ar': 'إحماء خمس دقائق قبل التمارين: دقيقتان مشي في المكان، دقيقة لتدوير الكتفين والذراعين، دقيقة لتدوير الحوض والجذع ببطء، ودقيقة لتدوير الكاحلين؛ لا تبدأ الحركة الأساسية قبل أن يسخن جسمك.',
        'en': 'Five-minute warm-up before the moves: two minutes marching on the spot, one minute of shoulder and arm circles, one minute of slow hip and torso turns, one minute of ankle circles; do not start the main move until your body is warm.',
    },
    'programme.move.warm_up.gentle': {
        'fa': 'گرم\u200cکردن آرام پنج\u200cدقیقه\u200cای، پیش از حرکت\u200cها: نشسته یا کنار دیوار دو دقیقه درجا قدم بزن، سپس شانه\u200cها و مچ پاها را آرام بچرخان؛ هر حرکتی که درد دارد کوچک\u200cتر و بدون فشار باشد.',
        'ar': 'إحماء هادئ خمس دقائق قبل التمارين: وأنت جالس أو بجانب الحائط امشِ في المكان دقيقتين ثم دوّر الكتفين والكاحلين برفق؛ وأي حركة مؤلمة اجعلها أصغر وبلا ضغط.',
        'en': 'Gentle five-minute warm-up before the moves: seated or beside a wall, march on the spot for two minutes, then roll the shoulders and ankles slowly; make any painful move smaller and free of strain.',
    },
    'programme.move.warm_up.physio': {
        'fa': 'گرم\u200cکردن سه\u200cدقیقه\u200cای، پیش از حرکت\u200cها: نشسته یا ایستاده آرام درجا قدم بزن و شانه\u200cها و مچ پاها را بچرخان؛ ناحیهٔ دردناک را فقط با حرکت کوچک و بدون فشار آماده کن.',
        'ar': 'إحماء ثلاث دقائق قبل التمارين: امشِ في المكان بهدوء جالسًا أو واقفًا ودوّر الكتفين والكاحلين؛ وجهّز المنطقة المؤلمة بحركة صغيرة وبلا ضغط فقط.',
        'en': 'Three-minute warm-up before the moves: march gently on the spot, seated or standing, and roll the shoulders and ankles; prepare the sore area with small movements and no strain only.',
    },
    'programme.move.bird_dog': {
        'fa': 'پرنده\u200cسگ برای تقویت کمر: روی دست و زانو، دست راست و پای چپ را هم\u200cزمان دراز کن و دو ثانیه نگه دار؛ {sets} نوبت {reps} تکرار برای هر طرف.',
        'ar': 'تمرين الطائر والكلب لتقوية الظهر: على اليدين والركبتين، مدّ اليد اليمنى والقدم اليسرى معًا وثبّت ثانيتين؛ {sets} جولات من {reps} تكرارات لكل جهة.',
        'en': 'Bird-dog for your lower back: on hands and knees, stretch the right arm and the left leg together and hold two seconds; {sets} rounds of {reps} each side.',
    },
    'programme.move.glute_bridge': {
        'fa': 'پل باسن: به پشت بخواب، زانوها را خم کن، باسن را آرام بالا ببر و دو ثانیه نگه دار؛ {sets} نوبت {reps} تکرار.',
        'ar': 'جسر الحوض: استلقِ على ظهرك مع ثني الركبتين، ارفع الحوض ببطء وثبّت ثانيتين؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Glute bridge: lie on your back with bent knees, lift the hips slowly and hold two seconds; {sets} rounds of {reps}.',
    },
    'programme.move.scapula_squeeze': {
        'fa': 'جمع\u200cکردن کتف\u200cها برای شانه: نشسته یا ایستاده، کتف\u200cها را به هم نزدیک کن و سه ثانیه نگه دار؛ {sets} نوبت {reps} تکرار.',
        'ar': 'ضمّ لوحي الكتف للكتفين: وأنت جالس أو واقف قرّب لوحي الكتف من بعضهما وثبّت ثلاث ثوانٍ؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Shoulder-blade squeeze for your shoulders: sitting or standing, bring the shoulder blades together and hold three seconds; {sets} rounds of {reps}.',
    },
    'programme.move.wall_push_up': {
        'fa': 'شنای دیواری برای شانه و سینه: دست\u200cها روی دیوار و بدن صاف، آرام نزدیک شو و برگرد؛ {sets} نوبت {reps} تکرار.',
        'ar': 'ضغط الحائط للكتف والصدر: اليدان على الحائط والجسم مستقيم، اقترب ببطء ثم ارجع؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Wall push-up for shoulders and chest: hands on the wall and the body straight, lean in slowly and come back; {sets} rounds of {reps}.',
    },
    'programme.move.chair_squat': {
        'fa': 'نشست و برخاست روی صندلی برای پاها: روی لبهٔ صندلی آرام بنشین و برخیز؛ {sets} نوبت {reps} تکرار.',
        'ar': 'القرفصاء على الكرسي للساقين: اجلس على حافة الكرسي ببطء ثم قف؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Chair squat for your legs: sit slowly on the edge of a chair and stand up; {sets} rounds of {reps}.',
    },
    'programme.move.calf_raise': {
        'fa': 'بالا رفتن روی پنجه برای ساق پا: کنار دیوار بایست، پاشنه را بالا ببر و آرام پایین بیاور؛ {sets} نوبت {reps} تکرار.',
        'ar': 'رفع الكعبين لعضلة السمانة: قف مستندًا إلى الحائط، ارفع الكعبين ثم أنزلهما ببطء؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Calf raise: stand beside a wall, lift the heels and lower them slowly; {sets} rounds of {reps}.',
    },
    'programme.move.dead_bug': {
        'fa': 'حشرهٔ مرده برای شکم و کمر: به پشت بخواب، دست و پای مخالف را آرام دراز کن؛ {sets} نوبت {reps} تکرار.',
        'ar': 'تمرين الخنفساء الميتة للبطن: استلقِ على ظهرك ومدّ اليد والقدم المتقابلتين ببطء؛ {sets} جولات من {reps} تكرارات.',
        'en': 'Dead bug for your core: lie on your back and stretch the opposite arm and leg slowly; {sets} rounds of {reps}.',
    },
    'programme.move.cool_down': {
        'fa': 'کشش آرام: پشت ران و شانه\u200cها، هر حالت سی ثانیه و بدون فشار.',
        'ar': 'إطالة هادئة: خلف الفخذ والكتفين، ثلاثين ثانية لكل وضع بلا ضغط.',
        'en': 'Gentle stretch: the back of the thighs and the shoulders, thirty seconds each, without strain.',
    },
    'move.push_up.name': {
        'fa': 'شنای سوئدی',
        'ar': 'تمرين الضغط (البوش أب)',
        'en': 'Push-up',
    },
    'move.push_up.how': {
        'fa': 'دست\u200cها را کمی پهن\u200cتر از شانه روی زمین بگذار و بدن را مثل یک تخته صاف نگه دار. آرنج\u200cها را خم کن تا سینه نزدیک زمین شود، سپس با بازدم برگرد؛ گردن هم\u200cراستای ستون فقرات بماند.',
        'ar': 'ضع كفّيك على الأرض بعرض أوسع قليلًا من الكتفين وأبقِ الجسم مستقيمًا كالعارضة. اثنِ المرفقين حتى يقترب الصدر من الأرض ثم ادفع للأعلى مع الزفير، وأبقِ الرقبة في استقامة الظهر.',
        'en': 'Place your hands on the floor a little wider than your shoulders and keep your body in one straight line like a plank. Bend the elbows until the chest is close to the floor, then push back up as you breathe out; keep the neck in line with the spine.',
    },
    'move.push_up.mistake': {
        'fa': 'افتادن کمر یا بالا آمدن باسن و باز شدن بیش از حد آرنج\u200cها به دو طرف.',
        'ar': 'تهدّل الظهر أو رفع الحوض وفتح المرفقين كثيرًا إلى الجانبين.',
        'en': 'Sagging lower back, lifted hips and elbows flaring far out to the sides.',
    },
    'move.push_up.easier': {
        'fa': 'روی زانو یا رو\u200cبه\u200cروی دیوار انجام بده؛ وقتی ۸ تکرار تمیز آسان شد، به حالت کامل برو.',
        'ar': 'نفّذه على الركبتين أو أمام الحائط، وعندما تصبح 8 تكرارات نظيفة سهلة انتقل إلى الوضع الكامل.',
        'en': 'Do it on your knees or against a wall; move to the full version when 8 clean repetitions feel easy.',
    },
    'move.knee_push_up.name': {
        'fa': 'شنای روی زانو',
        'ar': 'الضغط على الركبتين',
        'en': 'Knee push-up',
    },
    'move.knee_push_up.how': {
        'fa': 'زانو\u200cها را روی زمین بگذار و دست\u200cها را کمی پهن\u200cتر از شانه. از زانو تا سر یک خط صاف باشد؛ آرنج\u200cها را خم کن تا سینه نزدیک زمین شود و دوباره بالا بیا.',
        'ar': 'ضع الركبتين على الأرض والكفّين أوسع قليلًا من الكتفين، وليكن الجسم خطًا مستقيمًا من الركبتين إلى الرأس. اثنِ المرفقين حتى يقترب الصدر من الأرض ثم ارفع.',
        'en': 'Knees on the floor, hands a little wider than the shoulders, one straight line from knees to head. Bend the elbows until the chest is near the floor, then push up.',
    },
    'move.knee_push_up.mistake': {
        'fa': 'بیرون زدن باسن به عقب یا آویزان شدن کمر.',
        'ar': 'بروز الحوض للخلف أو تهدّل الظهر.',
        'en': 'Hips sticking out behind or a sagging back.',
    },
    'move.knee_push_up.easier': {
        'fa': 'شنای دیواری: دست\u200cها روی دیوار و بدن صاف.',
        'ar': 'ضغط الحائط: الكفّان على الحائط والجسم مستقيم.',
        'en': 'Wall push-up: hands on a wall, body straight.',
    },
    'move.crunch.name': {
        'fa': 'کرانچ شکم',
        'ar': 'تمرين الكرنش للبطن',
        'en': 'Crunch',
    },
    'move.crunch.how': {
        'fa': 'به پشت بخواب، زانو\u200cها خم و کف پا\u200cها روی زمین، دست\u200cها کنار گوش یا روی سینه. با بازدم فقط شانه\u200cها را چند سانتی\u200cمتر از زمین بلند کن و آرام برگرد.',
        'ar': 'استلقِ على ظهرك مع ثني الركبتين وتثبيت القدمين، واليدان بجانب الأذنين أو على الصدر. ارفع الكتفين بضعة سنتيمترات فقط عن الأرض مع الزفير ثم عُد ببطء.',
        'en': 'Lie on your back with bent knees and feet on the floor, hands beside the ears or on the chest. As you breathe out, lift only the shoulders a few centimetres off the floor and lower slowly.',
    },
    'move.crunch.mistake': {
        'fa': 'کشیدن گردن با دست\u200cها و بالا آوردن کل کمر از زمین.',
        'ar': 'شدّ الرقبة باليدين ورفع الظهر كله عن الأرض.',
        'en': 'Pulling the neck with your hands and lifting the whole back off the floor.',
    },
    'move.crunch.easier': {
        'fa': 'دست\u200cها را روی ران\u200cها بگذار و فقط سر و شانه را کمی بلند کن.',
        'ar': 'ضع اليدين على الفخذين وارفع الرأس والكتفين قليلًا فقط.',
        'en': 'Put your hands on your thighs and lift only the head and shoulders a little.',
    },
    'move.sit_up.name': {
        'fa': 'دراز و نشست',
        'ar': 'تمرين الجلوس من الاستلقاء',
        'en': 'Sit-up',
    },
    'move.sit_up.how': {
        'fa': 'به پشت بخواب، زانو\u200cها خم و پا\u200cها روی زمین، دست\u200cها روی سینه. با بازدم تنه را آرام تا حالت نشسته بالا بیاور و کنترل\u200cشده برگرد.',
        'ar': 'استلقِ على ظهرك مع ثني الركبتين وتثبيت القدمين، واليدان على الصدر. ارفع الجذع ببطء حتى الجلوس مع الزفير ثم عُد بتحكّم.',
        'en': 'Lie on your back with bent knees and feet on the floor, hands on the chest. Breathe out and raise the trunk slowly to sitting, then lower with control.',
    },
    'move.sit_up.mistake': {
        'fa': 'پرتاب شدن با شتاب، کشیدن گردن و بلند شدن پا\u200cها از زمین.',
        'ar': 'الاندفاع بقوة الدفع وشدّ الرقبة ورفع القدمين عن الأرض.',
        'en': 'Swinging up with momentum, pulling the neck and lifting the feet.',
    },
    'move.sit_up.easier': {
        'fa': 'اول کرانچ را انجام بده؛ فقط شانه\u200cها از زمین جدا می\u200cشوند.',
        'ar': 'ابدأ بالكرنش؛ ترتفع الكتفان فقط عن الأرض.',
        'en': 'Do the crunch first; only the shoulders leave the floor.',
    },
    'move.plank.name': {
        'fa': 'پلانک',
        'ar': 'تمرين البلانك',
        'en': 'Plank',
    },
    'move.plank.how': {
        'fa': 'روی ساعد و پنجهٔ پا بایست؛ آرنج\u200cها زیر شانه\u200cها. بدن از سر تا پاشنه یک خط صاف باشد، شکم را سفت کن و عادی نفس بکش.',
        'ar': 'استند إلى الساعدين وأصابع القدمين والمرفقان تحت الكتفين. ليكن الجسم خطًا مستقيمًا من الرأس إلى الكعبين، شُدّ البطن وتنفّس بشكل طبيعي.',
        'en': 'Rest on your forearms and toes, elbows under the shoulders. Keep the body in one straight line from head to heels, tighten the stomach and breathe normally.',
    },
    'move.plank.mistake': {
        'fa': 'افتادن کمر، بالا رفتن باسن و نگه\u200cداشتن نفس.',
        'ar': 'تهدّل الظهر أو رفع الحوض أو حبس النَّفَس.',
        'en': 'Sagging back, raised hips and holding the breath.',
    },
    'move.plank.easier': {
        'fa': 'زانو\u200cها را روی زمین بگذار یا دست\u200cها را روی یک میز محکم بگذار.',
        'ar': 'ضع الركبتين على الأرض أو استند بيديك على طاولة ثابتة.',
        'en': 'Put your knees on the floor or your hands on a firm table.',
    },
    'move.side_plank.name': {
        'fa': 'پلانک جانبی',
        'ar': 'البلانك الجانبي',
        'en': 'Side plank',
    },
    'move.side_plank.how': {
        'fa': 'به پهلو بخواب و روی ساعد تکیه بده؛ آرنج زیر شانه. باسن را بالا ببر تا بدن از سر تا پا یک خط شود؛ بدون چرخیدن نگه دار و طرف دیگر را هم انجام بده.',
        'ar': 'استلقِ على جنبك واستند إلى الساعد والمرفق تحت الكتف. ارفع الحوض حتى يصبح الجسم خطًا مستقيمًا وثبّت دون أن تدور، ثم كرّر على الجهة الأخرى.',
        'en': 'Lie on your side and rest on the forearm, elbow under the shoulder. Lift the hips until the body is one line from head to feet, hold without rotating, then do the other side.',
    },
    'move.side_plank.mistake': {
        'fa': 'افتادن باسن یا چرخیدن سینه به جلو.',
        'ar': 'هبوط الحوض أو دوران الصدر للأمام.',
        'en': 'Dropping the hips or rolling the chest forward.',
    },
    'move.side_plank.easier': {
        'fa': 'زانوی پایینی را خم کن و روی آن تکیه کن.',
        'ar': 'اثنِ الركبة السفلى واستند عليها.',
        'en': 'Bend the lower knee and rest on it.',
    },
    'move.lunge.name': {
        'fa': 'لانج',
        'ar': 'تمرين الاندفاع (اللانج)',
        'en': 'Lunge',
    },
    'move.lunge.how': {
        'fa': 'ایستاده، با یک پا گامی بلند به جلو بردار و هر دو زانو را خم کن تا زانوی جلو بالای مچ پا بماند و زانوی عقب نزدیک زمین شود. با پای جلو هل بده و برگرد؛ بعد پای دیگر.',
        'ar': 'من الوقوف، خُذ خطوة طويلة للأمام واثنِ الركبتين حتى تبقى الركبة الأمامية فوق الكاحل وتقترب الخلفية من الأرض. ادفع بالقدم الأمامية وعُد، ثم بدّل القدم.',
        'en': 'Standing, take a long step forward and bend both knees so the front knee stays above the ankle and the back knee nears the floor. Push through the front foot to return, then switch legs.',
    },
    'move.lunge.mistake': {
        'fa': 'جلو رفتن زانوی جلو از نوک پا و خم شدن تنه به جلو.',
        'ar': 'تجاوز الركبة الأمامية لأصابع القدم وميلان الجذع للأمام.',
        'en': 'Front knee travelling past the toes and the trunk leaning forward.',
    },
    'move.lunge.easier': {
        'fa': 'گام کوتاه\u200cتر بردار و با یک دست به دیوار یا صندلی تکیه کن.',
        'ar': 'خُذ خطوة أقصر واسند يدك على حائط أو كرسي.',
        'en': 'Take a shorter step and hold a wall or chair with one hand.',
    },
    'move.squat.name': {
        'fa': 'اسکات',
        'ar': 'تمرين القرفصاء (السكوات)',
        'en': 'Squat',
    },
    'move.squat.how': {
        'fa': 'پا\u200cها به اندازهٔ عرض شانه، نوک پا\u200cها کمی به بیرون. باسن را مثل نشستن روی صندلی به عقب و پایین ببر، سینه بالا و پاشنه\u200cها روی زمین، و با فشار پا\u200cها بلند شو.',
        'ar': 'القدمان بعرض الكتفين وأصابعهما للخارج قليلًا. اخفض الحوض للخلف وللأسفل كأنك تجلس على كرسي، والصدر مرتفع والكعبان على الأرض، ثم قف بدفع القدمين.',
        'en': 'Feet shoulder-width apart, toes turned out slightly. Send the hips back and down as if sitting on a chair, chest up and heels on the floor, then stand by pushing through the feet.',
    },
    'move.squat.mistake': {
        'fa': 'جمع شدن زانو\u200cها به داخل و بلند شدن پاشنه\u200cها.',
        'ar': 'انطباق الركبتين للداخل ورفع الكعبين.',
        'en': 'Knees collapsing inward and heels lifting.',
    },
    'move.squat.easier': {
        'fa': 'روی صندلی بنشین و از آن بلند شو (نشست و برخاست روی صندلی).',
        'ar': 'اجلس على كرسي وقف منه (القرفصاء على الكرسي).',
        'en': 'Sit down on a chair and stand up from it (chair squat).',
    },
    'move.superman.name': {
        'fa': 'سوپرمن',
        'ar': 'تمرين السوبرمان',
        'en': 'Superman',
    },
    'move.superman.how': {
        'fa': 'روی شکم بخواب و دست\u200cها را جلو دراز کن. هم\u200cزمان دست و پای مخالف را چند سانتی\u200cمتر بالا ببر، یک تا دو ثانیه نگه دار و آرام پایین بیا؛ نگاه به زمین باشد.',
        'ar': 'استلقِ على بطنك ومدّ ذراعيك للأمام. ارفع ذراعًا وساقًا متقابلتين بضعة سنتيمترات وثبّت ثانية أو ثانيتين ثم أنزل ببطء، والنظر إلى الأرض.',
        'en': 'Lie face down with arms stretched forward. Lift the opposite arm and leg a few centimetres, hold one to two seconds and lower slowly, looking at the floor.',
    },
    'move.superman.mistake': {
        'fa': 'بالا آوردن بیش از حد سر و گود شدن زیاد کمر.',
        'ar': 'رفع الرأس كثيرًا وتقويس أسفل الظهر بإفراط.',
        'en': 'Lifting the head too high and over-arching the lower back.',
    },
    'move.superman.easier': {
        'fa': 'فقط یک دست و پای مخالف را بالا ببر، بدون نگه\u200cداشتن.',
        'ar': 'ارفع ذراعًا وساقًا متقابلتين فقط دون تثبيت.',
        'en': 'Lift only the opposite arm and leg, without holding.',
    },
    'move.cat_cow.name': {
        'fa': 'گربه و گاو',
        'ar': 'تمرين القطة والبقرة',
        'en': 'Cat-cow',
    },
    'move.cat_cow.how': {
        'fa': 'روی دست و زانو بایست؛ دست\u200cها زیر شانه و زانو\u200cها زیر لگن. با بازدم کمر را گرد کن و چانه را به سینه نزدیک کن؛ با دم کمر را آرام گود کن و سر را بالا بیاور.',
        'ar': 'على اليدين والركبتين، اليدان تحت الكتفين والركبتان تحت الحوض. دوّر الظهر مع الزفير وقرّب الذقن من الصدر، ثم قوّسه برفق مع الشهيق وارفع الرأس.',
        'en': 'On hands and knees, hands under shoulders and knees under hips. Breathe out and round the back, bringing the chin toward the chest; breathe in and gently arch the back, lifting the head.',
    },
    'move.cat_cow.mistake': {
        'fa': 'حرکت سریع و فشار آوردن در انتهای دامنهٔ حرکت.',
        'ar': 'الحركة السريعة والضغط في نهاية المدى.',
        'en': 'Moving fast and pushing to the very end of the range.',
    },
    'move.cat_cow.easier': {
        'fa': 'دامنهٔ حرکت را کوچک\u200cتر کن و فقط تا جایی که راحت است برو.',
        'ar': 'صغّر مدى الحركة واذهب فقط إلى حدّ الراحة.',
        'en': 'Make the movement smaller and go only as far as it feels comfortable.',
    },
    'move.hamstring_stretch.name': {
        'fa': 'کشش پشت ران',
        'ar': 'إطالة خلف الفخذ',
        'en': 'Hamstring stretch',
    },
    'move.hamstring_stretch.how': {
        'fa': 'بنشین، یک پا را صاف جلو دراز کن و پای دیگر را خم. با کمر صاف از لگن به جلو خم شو تا کشش پشت ران حس شود و بدون فشار نگه دار.',
        'ar': 'اجلس ومدّ ساقًا للأمام واثنِ الأخرى. مِل للأمام من الحوض بظهر مستقيم حتى تشعر بالشدّ خلف الفخذ وثبّت دون ضغط.',
        'en': 'Sit with one leg straight in front and the other bent. Lean forward from the hips with a straight back until you feel the stretch behind the thigh, and hold without forcing.',
    },
    'move.hamstring_stretch.mistake': {
        'fa': 'گرد کردن کمر برای رسیدن به پنجهٔ پا و حرکت تند.',
        'ar': 'تقويس الظهر للوصول إلى أصابع القدم والحركة السريعة.',
        'en': 'Rounding the back to reach the toes and moving fast.',
    },
    'move.hamstring_stretch.easier': {
        'fa': 'یک حوله دور پنجهٔ پا بینداز و دو سر آن را بگیر.',
        'ar': 'لُفّ منشفة حول القدم وأمسك طرفيها.',
        'en': 'Loop a towel around the foot and hold both ends.',
    },
    'move.quad_stretch.name': {
        'fa': 'کشش جلو ران',
        'ar': 'إطالة أمام الفخذ',
        'en': 'Quadriceps stretch',
    },
    'move.quad_stretch.how': {
        'fa': 'ایستاده و با یک دست به دیوار، پاشنهٔ یک پا را به سمت باسن ببر و مچ پا را بگیر. زانو\u200cها نزدیک هم و کمر صاف باشد؛ بدون فشار نگه دار.',
        'ar': 'قف وأمسك الحائط بيد، واسحب كعب إحدى القدمين نحو الحوض وأمسك الكاحل. أبقِ الركبتين متقاربتين والظهر مستقيمًا وثبّت دون ضغط.',
        'en': 'Stand holding a wall with one hand, bring one heel toward the buttock and hold the ankle. Keep the knees close together and the back straight, and hold without forcing.',
    },
    'move.quad_stretch.mistake': {
        'fa': 'گود شدن کمر و کشیدن زانو به عقب.',
        'ar': 'تقويس الظهر وسحب الركبة للخلف.',
        'en': 'Arching the lower back and pulling the knee backward.',
    },
    'move.quad_stretch.easier': {
        'fa': 'به پهلو بخواب و همین حرکت را انجام بده.',
        'ar': 'استلقِ على جنبك وافعل الحركة نفسها.',
        'en': 'Lie on your side and do the same movement.',
    },
    'move.chest_stretch.name': {
        'fa': 'کشش سینه',
        'ar': 'إطالة الصدر',
        'en': 'Chest stretch',
    },
    'move.chest_stretch.how': {
        'fa': 'کنار چارچوب در بایست و ساعد را روی آن بگذار، آرنج هم\u200cارتفاع شانه. یک قدم جلو برو تا کشش جلوی شانه و سینه حس شود و عادی نفس بکش.',
        'ar': 'قف بجانب إطار باب وضع الساعد عليه والمرفق بمستوى الكتف. تقدّم خطوة حتى تشعر بالشدّ أمام الكتف والصدر وتنفّس بشكل طبيعي.',
        'en': 'Stand beside a door frame and place the forearm on it, elbow at shoulder height. Step forward until you feel a stretch across the front of the shoulder and chest, and breathe normally.',
    },
    'move.chest_stretch.mistake': {
        'fa': 'بالا رفتن شانه به سمت گوش و کشش دردناک.',
        'ar': 'ارتفاع الكتف نحو الأذن وشدّ مؤلم.',
        'en': 'Shrugging the shoulder toward the ear and stretching into pain.',
    },
    'move.chest_stretch.easier': {
        'fa': 'آرنج را پایین\u200cتر از شانه بگذار.',
        'ar': 'ضع المرفق أخفض من مستوى الكتف.',
        'en': 'Place the elbow lower than the shoulder.',
    },
    'move.jumping_jack.name': {
        'fa': 'جامپینگ جک',
        'ar': 'القفز المفتوح (جامبينغ جاك)',
        'en': 'Jumping jack',
    },
    'move.jumping_jack.how': {
        'fa': 'صاف بایست، با یک پرش پا\u200cها را از هم جدا کن و هم\u200cزمان دست\u200cها را بالای سر ببر؛ با پرش بعدی جمع کن. روی پنجه\u200cها فرود بیا و ریتم را ثابت نگه دار.',
        'ar': 'قف مستقيمًا، افتح القدمين بقفزة وارفع الذراعين فوق الرأس معًا، ثم ضمّهما بالقفزة التالية. اهبط على مقدمة القدمين وحافظ على إيقاع ثابت.',
        'en': 'Stand straight, jump the feet apart while raising the arms overhead, then jump them together. Land on the balls of the feet and keep a steady rhythm.',
    },
    'move.jumping_jack.mistake': {
        'fa': 'فرود روی پاشنه\u200cها با زانوی سفت.',
        'ar': 'الهبوط على الكعبين وتصلّب الركبتين.',
        'en': 'Landing on the heels with stiff knees.',
    },
    'move.jumping_jack.easier': {
        'fa': 'به\u200cجای پرش، یک پا را به پهلو ببر و دست\u200cها را بالا ببر.',
        'ar': 'بدل القفز، حرّك قدمًا للجانب وارفع الذراعين دون قفز.',
        'en': 'Step one foot out to the side and raise the arms, without jumping.',
    },
    'move.mountain_climber.name': {
        'fa': 'کوهنورد',
        'ar': 'متسلق الجبل',
        'en': 'Mountain climber',
    },
    'move.mountain_climber.how': {
        'fa': 'در حالت شنا روی دست\u200cها بایست. یک زانو را به سینه نزدیک کن و سریع با پای دیگر جابه\u200cجا کن؛ باسن پایین و شکم سفت بماند.',
        'ar': 'خُذ وضع الضغط على اليدين. قرّب ركبة إلى الصدر ثم بدّلها بسرعة بالقدم الأخرى، والحوض منخفض والبطن مشدود.',
        'en': 'Start in a push-up position on your hands. Bring one knee toward the chest and switch quickly with the other leg, keeping the hips low and the stomach tight.',
    },
    'move.mountain_climber.mistake': {
        'fa': 'بالا رفتن باسن و جابه\u200cجایی بدون کنترل.',
        'ar': 'ارتفاع الحوض والتبديل دون تحكّم.',
        'en': 'Hips rising and switching without control.',
    },
    'move.mountain_climber.easier': {
        'fa': 'دست\u200cها را روی یک میز یا نیمکت بگذار و آرام\u200cتر جابه\u200cجا کن.',
        'ar': 'ضع يديك على طاولة أو مقعد وبدّل ببطء.',
        'en': 'Put your hands on a table or bench and switch slowly.',
    },
    'move.bird_dog.name': {
        'fa': 'پرنده\u200cسگ',
        'ar': 'تمرين الطائر والكلب',
        'en': 'Bird-dog',
    },
    'move.bird_dog.how': {
        'fa': 'روی دست و زانو، دست راست و پای چپ را هم\u200cزمان دراز کن و دو ثانیه نگه دار؛ آرام برگرد و طرف دیگر را انجام بده. کمر صاف و نگاه به زمین.',
        'ar': 'على اليدين والركبتين، مدّ اليد اليمنى والقدم اليسرى معًا وثبّت ثانيتين ثم عُد ببطء وبدّل الجهة. الظهر مستقيم والنظر إلى الأرض.',
        'en': 'On hands and knees, stretch the right arm and the left leg together, hold two seconds, return slowly and switch sides. Keep the back flat and look at the floor.',
    },
    'move.bird_dog.mistake': {
        'fa': 'افتادن کمر یا چرخیدن لگن موقع بالا بردن پا.',
        'ar': 'تهدّل الظهر أو دوران الحوض عند رفع الساق.',
        'en': 'Sagging back or a rotating pelvis as the leg lifts.',
    },
    'move.bird_dog.easier': {
        'fa': 'فقط یک دست یا یک پا را دراز کن.',
        'ar': 'مدّ ذراعًا واحدة أو ساقًا واحدة فقط.',
        'en': 'Stretch only one arm or only one leg.',
    },
    'move.glute_bridge.name': {
        'fa': 'پل باسن',
        'ar': 'جسر الحوض',
        'en': 'Glute bridge',
    },
    'move.glute_bridge.how': {
        'fa': 'به پشت بخواب، زانو\u200cها خم و کف پا\u200cها روی زمین. باسن را آرام بالا ببر تا از شانه تا زانو یک خط شود، دو ثانیه نگه دار و پایین بیاور.',
        'ar': 'استلقِ على ظهرك مع ثني الركبتين وتثبيت القدمين. ارفع الحوض ببطء حتى يصبح الجسم خطًا من الكتف إلى الركبة، ثبّت ثانيتين ثم أنزل.',
        'en': 'Lie on your back with bent knees and feet flat. Lift the hips slowly until shoulders, hips and knees form one line, hold two seconds and lower.',
    },
    'move.glute_bridge.mistake': {
        'fa': 'گود کردن کمر به\u200cجای فشار از باسن.',
        'ar': 'تقويس أسفل الظهر بدل الدفع من الأرداف.',
        'en': 'Arching the lower back instead of pushing with the glutes.',
    },
    'move.glute_bridge.easier': {
        'fa': 'کمتر بالا ببر و نگه\u200cداشتن را حذف کن.',
        'ar': 'ارفع أقل وأسقط التثبيت.',
        'en': 'Lift less and skip the hold.',
    },
    'move.scapula_squeeze.name': {
        'fa': 'جمع\u200cکردن کتف',
        'ar': 'ضمّ لوحي الكتف',
        'en': 'Shoulder-blade squeeze',
    },
    'move.scapula_squeeze.how': {
        'fa': 'نشسته یا ایستاده، کتف\u200cها را به هم نزدیک کن مثل اینکه می\u200cخواهی بین آن\u200cها یک مداد نگه داری؛ سه ثانیه نگه دار و شل کن.',
        'ar': 'وأنت جالس أو واقف، قرّب لوحي الكتف من بعضهما كأنك تمسك قلمًا بينهما، ثبّت ثلاث ثوانٍ ثم استرخِ.',
        'en': 'Sitting or standing, bring the shoulder blades together as if holding a pencil between them, hold three seconds and relax.',
    },
    'move.scapula_squeeze.mistake': {
        'fa': 'بالا بردن شانه\u200cها به سمت گوش.',
        'ar': 'رفع الكتفين نحو الأذنين.',
        'en': 'Shrugging the shoulders toward the ears.',
    },
    'move.scapula_squeeze.easier': {
        'fa': 'نگه\u200cداشتن را کوتاه کن.',
        'ar': 'قصّر زمن التثبيت.',
        'en': 'Shorten the hold.',
    },
    'move.wall_push_up.name': {
        'fa': 'شنای دیواری',
        'ar': 'ضغط الحائط',
        'en': 'Wall push-up',
    },
    'move.wall_push_up.how': {
        'fa': 'رو\u200cبه\u200cروی دیوار بایست و دست\u200cها را هم\u200cارتفاع شانه روی آن بگذار؛ بدن صاف، آرام نزدیک دیوار شو و با فشار دست\u200cها برگرد.',
        'ar': 'قف أمام الحائط وضع كفّيك بمستوى الكتفين والجسم مستقيم؛ اقترب من الحائط ببطء ثم ادفع للعودة.',
        'en': 'Stand facing a wall with hands at shoulder height and the body straight; lean in slowly and push back.',
    },
    'move.wall_push_up.mistake': {
        'fa': 'خم شدن کمر یا بیرون زدن باسن.',
        'ar': 'انحناء الظهر أو بروز الحوض.',
        'en': 'Bending at the waist or pushing the hips out.',
    },
    'move.wall_push_up.easier': {
        'fa': 'بیشتر از دیوار فاصله نگیر و کم\u200cتر خم شو.',
        'ar': 'قلّل المسافة عن الحائط وانحنِ أقل.',
        'en': 'Stand closer to the wall and lean less.',
    },
    'move.chair_squat.name': {
        'fa': 'نشست و برخاست روی صندلی',
        'ar': 'القرفصاء على الكرسي',
        'en': 'Chair squat',
    },
    'move.chair_squat.how': {
        'fa': 'جلوی یک صندلی محکم بایست، آرام روی لبهٔ آن بنشین و بدون کمک دست\u200cها برخیز؛ زانوها هم\u200cراستای پنجهٔ پا.',
        'ar': 'قف أمام كرسي ثابت، اجلس ببطء على حافته ثم قف دون مساعدة اليدين؛ الركبتان باتجاه أصابع القدم.',
        'en': 'Stand in front of a firm chair, sit slowly on its edge and stand up without using your hands; knees follow the toes.',
    },
    'move.chair_squat.mistake': {
        'fa': 'افتادن روی صندلی و جمع شدن زانوها.',
        'ar': 'السقوط على الكرسي وانطباق الركبتين.',
        'en': 'Dropping onto the chair and collapsing the knees.',
    },
    'move.chair_squat.easier': {
        'fa': 'از صندلی بلندتر استفاده کن یا دست به میز بگیر.',
        'ar': 'استخدم كرسيًا أعلى أو أمسك طاولة.',
        'en': 'Use a higher seat or hold a table.',
    },
    'move.calf_raise.name': {
        'fa': 'بالا رفتن روی پنجه',
        'ar': 'رفع الكعبين',
        'en': 'Calf raise',
    },
    'move.calf_raise.how': {
        'fa': 'کنار دیوار یا صندلی بایست، پاشنه\u200cها را آرام بالا ببر، یک ثانیه نگه دار و با کنترل پایین بیاور.',
        'ar': 'قف بجانب الحائط أو الكرسي، ارفع الكعبين ببطء، ثبّت ثانية ثم أنزلهما بتحكّم.',
        'en': 'Stand beside a wall or chair, lift the heels slowly, hold one second and lower with control.',
    },
    'move.calf_raise.mistake': {
        'fa': 'حرکت سریع و چرخیدن مچ پا به بیرون.',
        'ar': 'الحركة السريعة وميلان الكاحل للخارج.',
        'en': 'Moving fast and letting the ankles roll outward.',
    },
    'move.calf_raise.easier': {
        'fa': 'با هر دو دست به دیوار تکیه کن.',
        'ar': 'استند بكلتا اليدين على الحائط.',
        'en': 'Hold the wall with both hands.',
    },
    'move.dead_bug.name': {
        'fa': 'حشرهٔ مرده',
        'ar': 'تمرين الخنفساء الميتة',
        'en': 'Dead bug',
    },
    'move.dead_bug.how': {
        'fa': 'به پشت بخواب، دست\u200cها بالا و زانوها خم روی ۹۰ درجه. دست و پای مخالف را آرام دراز کن و برگردان؛ کمر به زمین چسبیده بماند.',
        'ar': 'استلقِ على ظهرك والذراعان للأعلى والركبتان مثنيتان 90 درجة. مدّ اليد والقدم المتقابلتين ببطء وعُد؛ أبقِ الظهر ملتصقًا بالأرض.',
        'en': 'Lie on your back with arms up and knees bent at 90 degrees. Slowly stretch the opposite arm and leg and return; keep the lower back on the floor.',
    },
    'move.dead_bug.mistake': {
        'fa': 'جدا شدن کمر از زمین هنگام دراز کردن پا.',
        'ar': 'ارتفاع أسفل الظهر عن الأرض عند مدّ الساق.',
        'en': 'Letting the lower back lift off the floor as the leg extends.',
    },
    'move.dead_bug.easier': {
        'fa': 'فقط پا را دراز کن و دست\u200cها را روی سینه بگذار.',
        'ar': 'مدّ الساق فقط وضع اليدين على الصدر.',
        'en': 'Move only the legs with your hands on your chest.',
    },
    'move.wall_sit.name': {
        'fa': 'نشستن به دیوار',
        'ar': 'الجلوس على الحائط',
        'en': 'Wall sit',
    },
    'move.wall_sit.how': {
        'fa': 'پشتت را به دیوار بچسبان و پایین برو تا زانوها نزدیک ۹۰ درجه شوند؛ زانوها بالای مچ پا، پاها به عرض شانه. همان\u200cجا نگه دار.',
        'ar': 'ألصق ظهرك بالحائط وانزل حتى تقترب الركبتان من 90 درجة، والركبتان فوق الكاحلين والقدمان بعرض الكتفين. ثبّت الوضع.',
        'en': 'Press your back to the wall and slide down until the knees are near 90 degrees, knees above the ankles and feet shoulder-width apart. Hold.',
    },
    'move.wall_sit.mistake': {
        'fa': 'جلو رفتن زانوها از نوک پا و گذاشتن دست\u200cها روی ران.',
        'ar': 'تقدّم الركبتين عن أصابع القدم ووضع اليدين على الفخذين.',
        'en': 'Knees travelling past the toes and pressing the hands on the thighs.',
    },
    'move.wall_sit.easier': {
        'fa': 'کمتر پایین برو و زمان را کوتاه کن.',
        'ar': 'انزل أقل وقصّر الزمن.',
        'en': 'Slide down less and shorten the hold.',
    },
    'move.step_up.name': {
        'fa': 'بالا رفتن از پله',
        'ar': 'الصعود على الدرجة',
        'en': 'Step-up',
    },
    'move.step_up.how': {
        'fa': 'روبه\u200cروی یک پلهٔ محکم بایست، یک پا را روی آن بگذار، با همان پا بالا برو و آرام پایین بیا؛ بعد پای دیگر.',
        'ar': 'قف أمام درجة ثابتة وضع قدمًا عليها، اصعد بالقدم نفسها ثم انزل ببطء، ثم بدّل القدم.',
        'en': 'Face a firm step, place one foot on it, drive up through that foot and step down slowly; then switch.',
    },
    'move.step_up.mistake': {
        'fa': 'هل دادن از پای عقب و خم شدن تنه به جلو.',
        'ar': 'الدفع بالقدم الخلفية وانحناء الجذع للأمام.',
        'en': 'Pushing off the back foot and leaning the trunk forward.',
    },
    'move.step_up.easier': {
        'fa': 'پلهٔ کوتاه\u200cتر انتخاب کن و به نرده تکیه کن.',
        'ar': 'اختر درجة أقصر واستند إلى الدرابزين.',
        'en': 'Use a lower step and hold a rail.',
    },
    'move.donkey_kick.name': {
        'fa': 'لگد الاغی',
        'ar': 'ركلة الحمار',
        'en': 'Donkey kick',
    },
    'move.donkey_kick.how': {
        'fa': 'روی دست و زانو، زانوی یک پا را خم نگه دار و کف پا را به سمت سقف بالا ببر؛ باسن را سفت کن و آرام برگرد.',
        'ar': 'على اليدين والركبتين، أبقِ ركبة واحدة مثنية وارفع باطن القدم نحو السقف؛ شُدّ الأرداف ثم عُد ببطء.',
        'en': 'On hands and knees, keep one knee bent and lift the sole of the foot toward the ceiling; squeeze the glute and return slowly.',
    },
    'move.donkey_kick.mistake': {
        'fa': 'گود کردن کمر هنگام بالا بردن پا.',
        'ar': 'تقويس أسفل الظهر عند رفع الساق.',
        'en': 'Arching the lower back as the leg lifts.',
    },
    'move.donkey_kick.easier': {
        'fa': 'دامنه را کوچک کن و زیر زانو بالش بگذار.',
        'ar': 'صغّر المدى وضع وسادة تحت الركبة.',
        'en': 'Make the range smaller and put a cushion under the knee.',
    },
    'move.fire_hydrant.name': {
        'fa': 'بالا بردن زانو به پهلو',
        'ar': 'رفع الركبة جانبًا',
        'en': 'Fire hydrant',
    },
    'move.fire_hydrant.how': {
        'fa': 'روی دست و زانو، زانوی خم یک پا را از پهلو بالا ببر تا هم\u200cارتفاع لگن شود و آرام پایین بیاور؛ تنه ثابت.',
        'ar': 'على اليدين والركبتين، ارفع الركبة المثنية جانبًا حتى مستوى الحوض ثم أنزلها ببطء والجذع ثابت.',
        'en': 'On hands and knees, lift one bent knee out to the side to hip height and lower slowly; keep the trunk still.',
    },
    'move.fire_hydrant.mistake': {
        'fa': 'چرخیدن لگن و کج شدن تنه.',
        'ar': 'دوران الحوض وميلان الجذع.',
        'en': 'Rotating the pelvis and tilting the trunk.',
    },
    'move.fire_hydrant.easier': {
        'fa': 'کمتر بالا ببر.',
        'ar': 'ارفع أقل.',
        'en': 'Lift less.',
    },
    'move.incline_push_up.name': {
        'fa': 'شنا با دست روی میز',
        'ar': 'الضغط على سطح مرتفع',
        'en': 'Incline push-up',
    },
    'move.incline_push_up.how': {
        'fa': 'دست\u200cها را روی لبهٔ میز یا نیمکت محکم بگذار و بدن را از سر تا پا صاف نگه دار؛ آرنج\u200cها را خم کن تا سینه به لبه نزدیک شود و برگرد.',
        'ar': 'ضع كفّيك على حافة طاولة أو مقعد ثابت وأبقِ الجسم مستقيمًا؛ اثنِ المرفقين حتى يقترب الصدر من الحافة ثم ادفع.',
        'en': 'Put your hands on the edge of a firm table or bench with the body in one straight line; bend the elbows until the chest nears the edge and push back.',
    },
    'move.incline_push_up.mistake': {
        'fa': 'افتادن کمر و بالا رفتن باسن.',
        'ar': 'تهدّل الظهر ورفع الحوض.',
        'en': 'Sagging back and raised hips.',
    },
    'move.incline_push_up.easier': {
        'fa': 'دست\u200cها را روی دیوار بگذار.',
        'ar': 'ضع يديك على الحائط.',
        'en': 'Put your hands on a wall.',
    },
    'move.triceps_dip.name': {
        'fa': 'دیپ پشت\u200cبازو با صندلی',
        'ar': 'تمرين الترايسبس على الكرسي',
        'en': 'Chair triceps dip',
    },
    'move.triceps_dip.how': {
        'fa': 'روی لبهٔ صندلی محکم بنشین، دست\u200cها کنار باسن؛ لگن را جلو بکش و آرنج\u200cها را خم کن تا کمی پایین بیایی، بعد بالا برو.',
        'ar': 'اجلس على حافة كرسي ثابت واليدان بجانب الحوض؛ اسحب الحوض للأمام واثنِ المرفقين لتنزل قليلًا ثم اصعد.',
        'en': 'Sit on the edge of a firm chair with hands beside the hips; slide the hips forward, bend the elbows to lower a little, then press up.',
    },
    'move.triceps_dip.mistake': {
        'fa': 'جلو آمدن شانه\u200cها و پایین رفتن بیش از حد.',
        'ar': 'تقدّم الكتفين والنزول أكثر من اللازم.',
        'en': 'Shoulders rolling forward and lowering too far.',
    },
    'move.triceps_dip.easier': {
        'fa': 'زانوها را خم و پاها را نزدیک\u200cتر بگذار.',
        'ar': 'اثنِ الركبتين وقرّب القدمين.',
        'en': 'Bend the knees and bring the feet closer.',
    },
    'move.bicycle_crunch.name': {
        'fa': 'کرانچ دوچرخه\u200cای',
        'ar': 'تمرين الدراجة للبطن',
        'en': 'Bicycle crunch',
    },
    'move.bicycle_crunch.how': {
        'fa': 'به پشت بخواب، دست\u200cها کنار گوش و زانوها بالا؛ شانه را از زمین جدا کن و آرنج را به زانوی مخالف برسان، آرام طرف\u200cها را عوض کن.',
        'ar': 'استلقِ على ظهرك واليدان بجانب الأذنين والركبتان مرفوعتان؛ ارفع الكتف واقترب بالمرفق من الركبة المقابلة وبدّل ببطء.',
        'en': 'Lie on your back with hands by the ears and knees raised; lift the shoulder and bring the elbow toward the opposite knee, switching slowly.',
    },
    'move.bicycle_crunch.mistake': {
        'fa': 'کشیدن گردن و حرکت سریع.',
        'ar': 'شدّ الرقبة والحركة السريعة.',
        'en': 'Pulling the neck and moving fast.',
    },
    'move.bicycle_crunch.easier': {
        'fa': 'پاها را روی زمین بگذار و فقط تنه را بچرخان.',
        'ar': 'ضع القدمين على الأرض وأدِر الجذع فقط.',
        'en': 'Keep the feet on the floor and just rotate the trunk.',
    },
    'move.leg_raise.name': {
        'fa': 'بالا بردن پا',
        'ar': 'رفع الساقين',
        'en': 'Leg raise',
    },
    'move.leg_raise.how': {
        'fa': 'به پشت بخواب، دست\u200cها کنار بدن؛ دو پای صاف را تا زاویهٔ ۹۰ درجه بالا ببر و با کنترل پایین بیاور بدون اینکه کمر از زمین جدا شود.',
        'ar': 'استلقِ على ظهرك واليدان بجانب الجسم؛ ارفع الساقين مستقيمتين حتى 90 درجة وأنزلهما بتحكّم دون أن يرتفع الظهر.',
        'en': 'Lie on your back with arms by your sides; raise both straight legs to 90 degrees and lower with control without the back lifting.',
    },
    'move.leg_raise.mistake': {
        'fa': 'گود شدن کمر.',
        'ar': 'تقويس أسفل الظهر.',
        'en': 'Arching the lower back.',
    },
    'move.leg_raise.easier': {
        'fa': 'زانوها را خم کن یا هر بار یک پا را بالا ببر.',
        'ar': 'اثنِ الركبتين أو ارفع ساقًا واحدة كل مرة.',
        'en': 'Bend the knees or lift one leg at a time.',
    },
    'move.reverse_crunch.name': {
        'fa': 'کرانچ معکوس',
        'ar': 'الكرنش العكسي',
        'en': 'Reverse crunch',
    },
    'move.reverse_crunch.how': {
        'fa': 'به پشت بخواب و زانوها را خم و بالا بیاور؛ با عضلهٔ شکم باسن را چند سانتی\u200cمتر از زمین جدا کن و آرام برگرد.',
        'ar': 'استلقِ على ظهرك مع ثني الركبتين ورفعهما؛ ارفع الحوض بضعة سنتيمترات بعضلات البطن ثم عُد ببطء.',
        'en': 'Lie on your back with knees bent and raised; use the abs to lift the hips a few centimetres and return slowly.',
    },
    'move.reverse_crunch.mistake': {
        'fa': 'تاب دادن پاها.',
        'ar': 'تأرجح الساقين.',
        'en': 'Swinging the legs.',
    },
    'move.reverse_crunch.easier': {
        'fa': 'فقط پاشنه\u200cها را از زمین جدا کن.',
        'ar': 'ارفع الكعبين فقط.',
        'en': 'Lift only the heels off the floor.',
    },
    'move.russian_twist.name': {
        'fa': 'چرخش روسی',
        'ar': 'الدوران الروسي',
        'en': 'Russian twist',
    },
    'move.russian_twist.how': {
        'fa': 'بنشین، زانوها خم و کمی به عقب تکیه کن؛ دست\u200cها جلوی سینه، تنه را به یک طرف و بعد طرف دیگر بچرخان.',
        'ar': 'اجلس مع ثني الركبتين وأمل الجذع قليلًا للخلف واليدان أمام الصدر؛ أدِر الجذع لجهة ثم للأخرى.',
        'en': 'Sit with knees bent, lean back a little, hands in front of the chest, and rotate the trunk to one side and then the other.',
    },
    'move.russian_twist.mistake': {
        'fa': 'گرد شدن کمر و چرخاندن فقط دست\u200cها.',
        'ar': 'تقوّس الظهر وتحريك اليدين فقط.',
        'en': 'Rounding the back and turning only the arms.',
    },
    'move.russian_twist.easier': {
        'fa': 'پاها را روی زمین بگذار.',
        'ar': 'ضع القدمين على الأرض.',
        'en': 'Keep the feet on the floor.',
    },
    'move.high_knees.name': {
        'fa': 'زانوی بلند',
        'ar': 'الركض برفع الركبتين',
        'en': 'High knees',
    },
    'move.high_knees.how': {
        'fa': 'درجا بدو و زانوها را تا هم\u200cارتفاع لگن بالا بیاور؛ دست\u200cها هماهنگ حرکت کنند و روی پنجه فرود بیا.',
        'ar': 'اركض في المكان وارفع الركبتين حتى مستوى الحوض مع تحريك الذراعين وهبوط على مقدمة القدم.',
        'en': 'Run on the spot lifting the knees to hip height, arms swinging, landing on the balls of the feet.',
    },
    'move.high_knees.mistake': {
        'fa': 'خم شدن تنه به عقب.',
        'ar': 'ميلان الجذع للخلف.',
        'en': 'Leaning the trunk backward.',
    },
    'move.high_knees.easier': {
        'fa': 'درجا راه برو و زانوها را بالا بیاور.',
        'ar': 'امشِ في المكان وارفع الركبتين.',
        'en': 'Walk on the spot and lift the knees.',
    },
    'move.butt_kicks.name': {
        'fa': 'پاشنه به باسن',
        'ar': 'ركل الأرداف',
        'en': 'Butt kicks',
    },
    'move.butt_kicks.how': {
        'fa': 'درجا بدو و پاشنه\u200cها را به سمت باسن بکش؛ تنه صاف و دست\u200cها آزاد.',
        'ar': 'اركض في المكان واسحب الكعبين نحو الأرداف مع جذع مستقيم.',
        'en': 'Jog on the spot and flick the heels toward the buttocks with an upright trunk.',
    },
    'move.butt_kicks.mistake': {
        'fa': 'خم شدن به جلو.',
        'ar': 'الانحناء للأمام.',
        'en': 'Leaning forward.',
    },
    'move.butt_kicks.easier': {
        'fa': 'آهسته و بدون پرش انجام بده.',
        'ar': 'نفّذه ببطء ودون قفز.',
        'en': 'Do it slowly without bouncing.',
    },
    'move.burpee.name': {
        'fa': 'برپی',
        'ar': 'تمرين البيربي',
        'en': 'Burpee',
    },
    'move.burpee.how': {
        'fa': 'بایست، چمباتمه بزن و دست\u200cها را روی زمین بگذار، پاها را به عقب ببر، برگرد و با یک پرش دست\u200cها را بالا ببر.',
        'ar': 'قف ثم اجلس القرفصاء وضع اليدين على الأرض وارجع بالقدمين للخلف ثم عُد واقفز مع رفع الذراعين.',
        'en': 'Stand, squat and put your hands on the floor, step the feet back, return, then jump with the arms up.',
    },
    'move.burpee.mistake': {
        'fa': 'افتادن کمر و فرود سخت.',
        'ar': 'تهدّل الظهر والهبوط القاسي.',
        'en': 'Sagging back and a hard landing.',
    },
    'move.burpee.easier': {
        'fa': 'پاها را قدم\u200cبه\u200cقدم عقب ببر و پرش را حذف کن.',
        'ar': 'ارجع بالقدمين تدريجيًا واحذف القفز.',
        'en': 'Step the feet back one at a time and skip the jump.',
    },
    'move.march_in_place.name': {
        'fa': 'راه رفتن درجا',
        'ar': 'المشي في المكان',
        'en': 'Marching on the spot',
    },
    'move.march_in_place.how': {
        'fa': 'درجا راه برو، زانوها را تا هر حد راحت بالا بیاور و دست\u200cها را آزاد تاب بده؛ تنفس عادی.',
        'ar': 'امشِ في المكان وارفع الركبتين بقدر ما يريحك وحرّك الذراعين بحرية مع تنفس طبيعي.',
        'en': 'March on the spot, lifting the knees as high as is comfortable and swinging the arms freely, breathing normally.',
    },
    'move.march_in_place.mistake': {
        'fa': 'خم شدن کمر به جلو.',
        'ar': 'انحناء الظهر للأمام.',
        'en': 'Leaning the back forward.',
    },
    'move.march_in_place.easier': {
        'fa': 'به دیوار یا صندلی تکیه کن.',
        'ar': 'استند إلى حائط أو كرسي.',
        'en': 'Hold a wall or chair.',
    },
    'move.jump_squat.name': {
        'fa': 'اسکات پرشی',
        'ar': 'القرفصاء القفزية',
        'en': 'Jump squat',
    },
    'move.jump_squat.how': {
        'fa': 'اسکات بزن و از پایین\u200cترین نقطه به بالا بپر؛ نرم فرود بیا و بلافاصله دوباره پایین برو.',
        'ar': 'انزل في القرفصاء ثم اقفز للأعلى واهبط بنعومة وانزل مجددًا.',
        'en': 'Squat down, jump up from the bottom and land softly, then sink straight into the next squat.',
    },
    'move.jump_squat.mistake': {
        'fa': 'فرود با زانوی سفت و جمع شدن زانوها.',
        'ar': 'الهبوط بركبتين متصلبتين وانطباقهما.',
        'en': 'Landing with stiff knees that cave inward.',
    },
    'move.jump_squat.easier': {
        'fa': 'اسکات معمولی را بدون پرش انجام بده.',
        'ar': 'نفّذ القرفصاء العادية دون قفز.',
        'en': 'Do a normal squat without the jump.',
    },
    'move.shadow_boxing.name': {
        'fa': 'مشت\u200cزنی هوایی',
        'ar': 'الملاكمة في الهواء',
        'en': 'Shadow boxing',
    },
    'move.shadow_boxing.how': {
        'fa': 'در حالت آماده بایست و مشت\u200cها را سبک و پشت\u200cسرهم به جلو بزن، با کمی چرخش لگن؛ بعد مشت را سریع برگردان.',
        'ar': 'قف في وضع الاستعداد ووجّه لكمات خفيفة متتابعة للأمام مع دوران بسيط للحوض ثم أعد القبضة بسرعة.',
        'en': 'Stand in a ready stance and throw light, continuous punches forward with a little hip rotation, snapping each hand back.',
    },
    'move.shadow_boxing.mistake': {
        'fa': 'قفل کردن آرنج در انتهای مشت.',
        'ar': 'قفل المرفق في نهاية اللكمة.',
        'en': 'Locking the elbow at the end of the punch.',
    },
    'move.shadow_boxing.easier': {
        'fa': 'آهسته\u200cتر و با دامنهٔ کوچک\u200cتر بزن.',
        'ar': 'نفّذ ببطء وبمدى أصغر.',
        'en': 'Go slower with a smaller range.',
    },
    'move.child_pose.name': {
        'fa': 'حالت کودک',
        'ar': 'وضعية الطفل',
        'en': "Child's pose",
    },
    'move.child_pose.how': {
        'fa': 'روی زانو بنشین، باسن را به پاشنه نزدیک کن و دست\u200cها را جلو بکش؛ پیشانی روی زمین و عادی نفس بکش.',
        'ar': 'اجلس على ركبتيك وقرّب الحوض من الكعبين ومدّ الذراعين للأمام والجبهة على الأرض مع تنفس طبيعي.',
        'en': 'Kneel, sit the hips back toward the heels and stretch the arms forward with the forehead down, breathing normally.',
    },
    'move.child_pose.mistake': {
        'fa': 'بلند شدن باسن از پاشنه\u200cها با فشار.',
        'ar': 'رفع الحوض عن الكعبين بالقوة.',
        'en': 'Forcing the hips up off the heels.',
    },
    'move.child_pose.easier': {
        'fa': 'بالش زیر باسن یا بین ران و ساق بگذار.',
        'ar': 'ضع وسادة تحت الحوض أو بين الفخذ والساق.',
        'en': 'Put a cushion under the hips or behind the knees.',
    },
    'move.cobra_stretch.name': {
        'fa': 'کشش کبری',
        'ar': 'إطالة الكوبرا',
        'en': 'Cobra stretch',
    },
    'move.cobra_stretch.how': {
        'fa': 'روی شکم بخواب، کف دست\u200cها کنار شانه؛ سینه را آرام بالا بیاور تا کشش جلوی شکم حس شود، باسن روی زمین بماند.',
        'ar': 'استلقِ على بطنك والكفان بجانب الكتفين؛ ارفع الصدر ببطء حتى تشعر بالشدّ أمام البطن والحوض على الأرض.',
        'en': 'Lie face down with palms beside the shoulders; lift the chest slowly until you feel a stretch along the front of the stomach, hips staying down.',
    },
    'move.cobra_stretch.mistake': {
        'fa': 'تکیهٔ زیاد به دست\u200cها و گود کردن کمر.',
        'ar': 'الاتكاء الزائد على اليدين وتقويس الظهر.',
        'en': 'Pushing hard on the hands and over-arching the back.',
    },
    'move.cobra_stretch.easier': {
        'fa': 'فقط روی ساعد\u200cها بالا بیا.',
        'ar': 'ارتفع على الساعدين فقط.',
        'en': 'Rise only onto the forearms.',
    },
    'move.cross_body_shoulder_stretch.name': {
        'fa': 'کشش شانه روی سینه',
        'ar': 'إطالة الكتف عبر الصدر',
        'en': 'Cross-body shoulder stretch',
    },
    'move.cross_body_shoulder_stretch.how': {
        'fa': 'یک دست را صاف جلوی سینه بکش و با دست دیگر نزدیک آرنج آرام به بدن بفشار؛ شانه\u200cها پایین.',
        'ar': 'مدّ ذراعًا أمام الصدر واضغط برفق قرب المرفق بالذراع الأخرى مع إبقاء الكتفين منخفضين.',
        'en': 'Bring one straight arm across the chest and press it gently toward you near the elbow, shoulders down.',
    },
    'move.cross_body_shoulder_stretch.mistake': {
        'fa': 'چرخاندن تنه و بالا رفتن شانه.',
        'ar': 'دوران الجذع ورفع الكتف.',
        'en': 'Twisting the trunk and shrugging.',
    },
    'move.cross_body_shoulder_stretch.easier': {
        'fa': 'کمتر بفشار.',
        'ar': 'اضغط أقل.',
        'en': 'Press less.',
    },
    'move.triceps_stretch.name': {
        'fa': 'کشش پشت\u200cبازو',
        'ar': 'إطالة الترايسبس',
        'en': 'Triceps stretch',
    },
    'move.triceps_stretch.how': {
        'fa': 'یک دست را بالای سر ببر و آرنج را خم کن تا کف دست بین کتف\u200cها برسد؛ با دست دیگر آرنج را آرام به سمت سقف بکش.',
        'ar': 'ارفع ذراعًا فوق الرأس واثنِ المرفق لتصل الكف بين الكتفين؛ اسحب المرفق برفق نحو السقف باليد الأخرى.',
        'en': 'Raise one arm overhead, bend the elbow so the hand reaches between the shoulder blades, and gently pull the elbow toward the ceiling with the other hand.',
    },
    'move.triceps_stretch.mistake': {
        'fa': 'جلو آمدن گردن و گود شدن کمر.',
        'ar': 'تقدّم الرقبة وتقوّس الظهر.',
        'en': 'Pushing the neck forward and arching the back.',
    },
    'move.triceps_stretch.easier': {
        'fa': 'فقط آرنج را بالا نگه دار و نکش.',
        'ar': 'أبقِ المرفق مرتفعًا دون سحب.',
        'en': 'Just hold the elbow up without pulling.',
    },
    'move.neck_side_stretch.name': {
        'fa': 'کشش جانبی گردن',
        'ar': 'إطالة الرقبة الجانبية',
        'en': 'Neck side stretch',
    },
    'move.neck_side_stretch.how': {
        'fa': 'صاف بنشین، گوش را به سمت شانه خم کن و شانهٔ همان طرف پایین بماند؛ دست را فقط سبک روی سر بگذار.',
        'ar': 'اجلس معتدلًا وأمل الأذن نحو الكتف مع إبقاء الكتف منخفضًا؛ ضع اليد على الرأس بخفة فقط.',
        'en': 'Sit tall, tilt one ear toward the shoulder with the shoulder staying down; rest the hand on the head only lightly.',
    },
    'move.neck_side_stretch.mistake': {
        'fa': 'بالا بردن شانه و فشار دادن سر با دست.',
        'ar': 'رفع الكتف والضغط على الرأس باليد.',
        'en': 'Lifting the shoulder and pulling the head with the hand.',
    },
    'move.neck_side_stretch.easier': {
        'fa': 'فقط تا جایی که راحت است خم کن و دست نگذار.',
        'ar': 'أمل قدر ما يريحك دون وضع اليد.',
        'en': 'Tilt only as far as is comfortable without using the hand.',
    },
    'move.hip_flexor_stretch.name': {
        'fa': 'کشش جلوی لگن',
        'ar': 'إطالة عضلة الورك الأمامية',
        'en': 'Hip flexor stretch',
    },
    'move.hip_flexor_stretch.how': {
        'fa': 'یک زانو را روی حوله روی زمین بگذار و پای دیگر جلو؛ لگن را به جلو ببر تا جلوی ران پای عقب کشیده شود، تنه صاف.',
        'ar': 'ضع إحدى الركبتين على منشفة على الأرض والقدم الأخرى للأمام؛ ادفع الحوض للأمام حتى تشعر بالشدّ أمام الفخذ الخلفي والجذع مستقيم.',
        'en': 'Kneel on one knee on a towel with the other foot forward; shift the hips forward until the front of the back thigh stretches, trunk upright.',
    },
    'move.hip_flexor_stretch.mistake': {
        'fa': 'گود کردن کمر.',
        'ar': 'تقويس أسفل الظهر.',
        'en': 'Arching the lower back.',
    },
    'move.hip_flexor_stretch.easier': {
        'fa': 'گام را کوتاه\u200cتر کن.',
        'ar': 'اجعل الخطوة أقصر.',
        'en': 'Shorten the step.',
    },
    'move.figure_four_stretch.name': {
        'fa': 'کشش عدد چهار برای باسن',
        'ar': 'إطالة الرقم أربعة للأرداف',
        'en': 'Figure-four stretch',
    },
    'move.figure_four_stretch.how': {
        'fa': 'به پشت بخواب، مچ یک پا را روی زانوی پای دیگر بگذار و ران پای زیرین را به سینه نزدیک کن تا کشش باسن حس شود.',
        'ar': 'استلقِ على ظهرك وضع كاحل ساق على ركبة الأخرى وقرّب الفخذ السفلي من الصدر حتى تشعر بالشدّ في الأرداف.',
        'en': 'Lie on your back, rest one ankle on the opposite knee and draw the lower thigh toward your chest until the buttock stretches.',
    },
    'move.figure_four_stretch.mistake': {
        'fa': 'کشیدن گردن و بلند شدن سر.',
        'ar': 'شدّ الرقبة ورفع الرأس.',
        'en': 'Pulling the neck and lifting the head.',
    },
    'move.figure_four_stretch.easier': {
        'fa': 'پای زیرین را روی زمین نگه دار.',
        'ar': 'أبقِ الساق السفلية على الأرض.',
        'en': 'Keep the lower foot on the floor.',
    },
    'move.calf_stretch.name': {
        'fa': 'کشش ساق پا',
        'ar': 'إطالة السمانة',
        'en': 'Calf stretch',
    },
    'move.calf_stretch.how': {
        'fa': 'رو\u200cبه\u200cروی دیوار بایست، یک پا عقب و پاشنه روی زمین؛ زانوی جلو را خم کن تا کشش ساق پای عقب حس شود.',
        'ar': 'قف أمام الحائط وقدم للخلف مع بقاء الكعب على الأرض؛ اثنِ الركبة الأمامية حتى تشعر بالشدّ في سمانة الساق الخلفية.',
        'en': 'Face a wall with one foot back and the heel down; bend the front knee until the back calf stretches.',
    },
    'move.calf_stretch.mistake': {
        'fa': 'بلند شدن پاشنه و چرخیدن پا به بیرون.',
        'ar': 'رفع الكعب وانحراف القدم للخارج.',
        'en': 'Lifting the heel and turning the foot out.',
    },
    'move.calf_stretch.easier': {
        'fa': 'پای عقب را نزدیک\u200cتر بگذار.',
        'ar': 'قرّب القدم الخلفية.',
        'en': 'Bring the back foot closer.',
    },
    'move.lying_spinal_twist.name': {
        'fa': 'چرخش خوابیده ستون فقرات',
        'ar': 'التواء العمود الفقري مستلقيًا',
        'en': 'Lying spinal twist',
    },
    'move.lying_spinal_twist.how': {
        'fa': 'به پشت بخواب، زانوها را خم کن و هر دو را آرام به یک سمت بیفکن؛ شانه\u200cها روی زمین و دست\u200cها باز، بعد سمت دیگر.',
        'ar': 'استلقِ على ظهرك واثنِ الركبتين ودعهما تسقطان ببطء لجهة واحدة والكتفان على الأرض واليدان مفتوحتان ثم الجهة الأخرى.',
        'en': 'Lie on your back, bend the knees and let both fall slowly to one side with the shoulders on the floor and arms open, then the other side.',
    },
    'move.lying_spinal_twist.mistake': {
        'fa': 'بلند شدن شانه از زمین.',
        'ar': 'ارتفاع الكتف عن الأرض.',
        'en': 'The shoulder lifting off the floor.',
    },
    'move.lying_spinal_twist.easier': {
        'fa': 'زانوها را کمتر بیفکن.',
        'ar': 'أسقط الركبتين أقل.',
        'en': 'Let the knees fall less.',
    },
    'move.shoulder_circles.name': {
        'fa': 'چرخاندن شانه',
        'ar': 'تدوير الكتفين',
        'en': 'Shoulder circles',
    },
    'move.shoulder_circles.how': {
        'fa': 'ایستاده یا نشسته، شانه\u200cها را آرام به بالا، عقب و پایین بچرخان؛ بعد برعکس.',
        'ar': 'واقفًا أو جالسًا، دوّر الكتفين ببطء للأعلى ثم للخلف ثم للأسفل ثم اعكس.',
        'en': 'Standing or sitting, roll the shoulders slowly up, back and down; then reverse.',
    },
    'move.shoulder_circles.mistake': {
        'fa': 'حرکت سریع و کوچک.',
        'ar': 'الحركة السريعة والصغيرة.',
        'en': 'Moving fast and small.',
    },
    'move.shoulder_circles.easier': {
        'fa': 'دایره را کوچک\u200cتر کن.',
        'ar': 'صغّر الدائرة.',
        'en': 'Make the circle smaller.',
    },
    'move.quad_set.name': {
        'fa': 'سفت\u200cکردن عضلهٔ جلوی ران',
        'ar': 'شدّ عضلة الفخذ الأمامية',
        'en': 'Quad set',
    },
    'move.quad_set.how': {
        'fa': 'به پشت بخواب و پای صاف باشد؛ یک حولهٔ لوله\u200cشده زیر زانو بگذار. عضلهٔ جلوی ران را سفت کن تا زانو روی حوله فشار بیاورد، پنج ثانیه نگه دار و شل کن.',
        'ar': 'استلقِ على ظهرك والساق مستقيمة وضع منشفة ملفوفة تحت الركبة. شُدّ عضلة الفخذ الأمامية لتضغط الركبة على المنشفة، ثبّت خمس ثوانٍ ثم استرخِ.',
        'en': 'Lie on your back with the leg straight and a rolled towel under the knee. Tighten the front thigh so the knee presses into the towel, hold five seconds and relax.',
    },
    'move.quad_set.mistake': {
        'fa': 'نگه\u200cداشتن نفس و سفت کردن باسن به\u200cجای ران.',
        'ar': 'حبس النَّفَس وشدّ الأرداف بدل الفخذ.',
        'en': 'Holding the breath and tightening the buttock instead of the thigh.',
    },
    'move.quad_set.easier': {
        'fa': 'کم\u200cتر فشار بده و زمان را کوتاه کن.',
        'ar': 'اضغط أقل وقصّر الزمن.',
        'en': 'Press less and shorten the hold.',
    },
    'move.straight_leg_raise.name': {
        'fa': 'بالا بردن پای صاف',
        'ar': 'رفع الساق المستقيمة',
        'en': 'Straight leg raise',
    },
    'move.straight_leg_raise.how': {
        'fa': 'به پشت بخواب، یک زانو خم و پای دیگر صاف. عضلهٔ جلوی ران پای صاف را سفت کن، آن را تا بلندی زانوی خم\u200cشده بالا ببر و آرام پایین بیاور.',
        'ar': 'استلقِ على ظهرك مع ثني ركبة وساق مستقيمة. شُدّ الفخذ الأمامي وارفع الساق المستقيمة حتى مستوى الركبة المثنية ثم أنزلها ببطء.',
        'en': 'Lie on your back with one knee bent and the other leg straight. Tighten the front thigh, lift the straight leg to the height of the bent knee and lower slowly.',
    },
    'move.straight_leg_raise.mistake': {
        'fa': 'خم شدن زانو و گود شدن کمر.',
        'ar': 'ثني الركبة وتقوّس الظهر.',
        'en': 'Letting the knee bend and the back arch.',
    },
    'move.straight_leg_raise.easier': {
        'fa': 'فقط چند سانتی\u200cمتر بالا ببر.',
        'ar': 'ارفع بضعة سنتيمترات فقط.',
        'en': 'Lift only a few centimetres.',
    },
    'move.heel_slide.name': {
        'fa': 'لغزاندن پاشنه',
        'ar': 'انزلاق الكعب',
        'en': 'Heel slide',
    },
    'move.heel_slide.how': {
        'fa': 'به پشت بخواب و پاشنه را روی زمین به سمت باسن بکش تا زانو خم شود؛ تا حد بی\u200cدرد برو و آرام صاف کن.',
        'ar': 'استلقِ على ظهرك واسحب الكعب على الأرض نحو الأرداف لتنثني الركبة حتى حدّ لا يؤلم ثم مدّها ببطء.',
        'en': 'Lie on your back and slide the heel along the floor toward the buttock so the knee bends, as far as is pain-free, then straighten slowly.',
    },
    'move.heel_slide.mistake': {
        'fa': 'بلند کردن پاشنه از زمین و رفتن بیش از حد بی\u200cدرد.',
        'ar': 'رفع الكعب عن الأرض وتجاوز حدّ عدم الألم.',
        'en': 'Lifting the heel and going past the pain-free range.',
    },
    'move.heel_slide.easier': {
        'fa': 'یک حوله زیر پا بینداز و با دست\u200cها کمک بگیر.',
        'ar': 'استخدم منشفة تحت القدم وساعد بيديك.',
        'en': 'Loop a towel under the foot and help with your hands.',
    },
    'move.wall_mini_squat.name': {
        'fa': 'اسکات کوچک کنار دیوار',
        'ar': 'القرفصاء الصغيرة عند الحائط',
        'en': 'Wall mini squat',
    },
    'move.wall_mini_squat.how': {
        'fa': 'پشتت را به دیوار بچسبان و پاها را کمی جلوتر بگذار؛ تا زاویهٔ ۳۰ تا ۴۵ درجه پایین برو و برگرد. فقط تا جایی که زانو درد نکند.',
        'ar': 'ألصق ظهرك بالحائط وضع القدمين أمامه قليلًا؛ انزل حتى 30 إلى 45 درجة ثم ارجع، بقدر ما لا تؤلم الركبة.',
        'en': 'Press your back to the wall with the feet slightly forward; lower to about 30 to 45 degrees and come back up, only as far as the knee stays pain-free.',
    },
    'move.wall_mini_squat.mistake': {
        'fa': 'جلو رفتن زانوها و پایین رفتن بیش از حد.',
        'ar': 'تقدّم الركبتين والنزول أكثر من اللازم.',
        'en': 'Knees travelling forward and lowering too far.',
    },
    'move.wall_mini_squat.easier': {
        'fa': 'کمتر پایین برو.',
        'ar': 'انزل أقل.',
        'en': 'Lower less.',
    },
    'move.standing_hamstring_curl.name': {
        'fa': 'خم کردن زانو ایستاده',
        'ar': 'ثني الركبة واقفًا',
        'en': 'Standing hamstring curl',
    },
    'move.standing_hamstring_curl.how': {
        'fa': 'کنار صندلی بایست و به آن تکیه کن؛ پاشنهٔ یک پا را به سمت باسن بالا ببر، زانوها نزدیک هم، و آرام پایین بیاور.',
        'ar': 'قف بجانب كرسي واستند إليه؛ ارفع كعب إحدى القدمين نحو الأرداف والركبتان متقاربتان ثم أنزل ببطء.',
        'en': 'Stand holding a chair, lift one heel toward the buttock with the knees together and lower slowly.',
    },
    'move.standing_hamstring_curl.mistake': {
        'fa': 'خم شدن کمر یا بیرون دادن ران به جلو.',
        'ar': 'انحناء الظهر أو دفع الفخذ للأمام.',
        'en': 'Bending the back or swinging the thigh forward.',
    },
    'move.standing_hamstring_curl.easier': {
        'fa': 'دامنه را کوچک کن.',
        'ar': 'صغّر المدى.',
        'en': 'Make the range smaller.',
    },
    'move.clamshell.name': {
        'fa': 'حرکت صدفی',
        'ar': 'تمرين المحارة',
        'en': 'Clamshell',
    },
    'move.clamshell.how': {
        'fa': 'به پهلو بخواب، زانوها خم و پاها روی هم. پاشنه\u200cها چسبیده، زانوی بالایی را مثل باز شدن صدف بالا ببر و آرام برگرد؛ لگن نچرخد.',
        'ar': 'استلقِ على جنبك مع ثني الركبتين والقدمان فوق بعضهما. أبقِ الكعبين ملتصقين وارفع الركبة العليا كفتح المحارة ثم عُد ببطء دون دوران الحوض.',
        'en': 'Lie on your side with knees bent and feet together. Keeping the heels touching, lift the top knee like a shell opening and lower slowly without rolling the pelvis.',
    },
    'move.clamshell.mistake': {
        'fa': 'چرخیدن لگن به عقب.',
        'ar': 'دوران الحوض للخلف.',
        'en': 'Rolling the pelvis backward.',
    },
    'move.clamshell.easier': {
        'fa': 'دامنه را کوچک کن.',
        'ar': 'صغّر المدى.',
        'en': 'Use a smaller range.',
    },
    'move.side_lying_leg_raise.name': {
        'fa': 'بالا بردن پا در حالت خوابیده به پهلو',
        'ar': 'رفع الساق جانبًا مستلقيًا',
        'en': 'Side-lying leg raise',
    },
    'move.side_lying_leg_raise.how': {
        'fa': 'به پهلو بخواب، پای پایینی خم و پای بالایی صاف؛ پای بالایی را کمی بالا ببر و آرام پایین بیاور؛ تنه ثابت بماند.',
        'ar': 'استلقِ على جنبك والساق السفلية مثنية والعليا مستقيمة؛ ارفع العليا قليلًا ثم أنزلها ببطء والجذع ثابت.',
        'en': 'Lie on your side with the lower leg bent and the top leg straight; lift the top leg a little and lower slowly, trunk still.',
    },
    'move.side_lying_leg_raise.mistake': {
        'fa': 'چرخاندن پا به بالا و جلو آمدن تنه.',
        'ar': 'تدوير الساق للأعلى وتقدّم الجذع.',
        'en': 'Turning the leg up and rolling the trunk forward.',
    },
    'move.side_lying_leg_raise.easier': {
        'fa': 'کمتر بالا ببر.',
        'ar': 'ارفع أقل.',
        'en': 'Lift less.',
    },
    'move.standing_hip_abduction.name': {
        'fa': 'باز کردن پا به پهلو ایستاده',
        'ar': 'فتح الساق جانبًا واقفًا',
        'en': 'Standing hip abduction',
    },
    'move.standing_hip_abduction.how': {
        'fa': 'کنار صندلی بایست و به آن تکیه کن؛ یک پای صاف را به پهلو بالا ببر و آرام برگردان؛ تنه عمود بماند.',
        'ar': 'قف بجانب كرسي مستندًا إليه؛ ارفع ساقًا مستقيمة جانبًا وأعدها ببطء والجذع عمودي.',
        'en': 'Stand holding a chair, lift one straight leg out to the side and return slowly with the trunk upright.',
    },
    'move.standing_hip_abduction.mistake': {
        'fa': 'خم شدن تنه به طرف مخالف.',
        'ar': 'ميلان الجذع للجهة المعاكسة.',
        'en': 'Leaning the trunk to the opposite side.',
    },
    'move.standing_hip_abduction.easier': {
        'fa': 'پا را کمتر بالا ببر.',
        'ar': 'ارفع الساق أقل.',
        'en': 'Lift the leg less.',
    },
    'move.pelvic_tilt.name': {
        'fa': 'کج\u200cکردن لگن',
        'ar': 'إمالة الحوض',
        'en': 'Pelvic tilt',
    },
    'move.pelvic_tilt.how': {
        'fa': 'به پشت بخواب و زانوها را خم کن؛ شکم را سفت کن و کمر را به زمین بچسبان، سه ثانیه نگه دار و شل کن.',
        'ar': 'استلقِ على ظهرك مع ثني الركبتين؛ شُدّ البطن وألصق أسفل الظهر بالأرض، ثبّت ثلاث ثوانٍ ثم استرخِ.',
        'en': 'Lie on your back with knees bent; tighten the stomach and press the lower back to the floor, hold three seconds and relax.',
    },
    'move.pelvic_tilt.mistake': {
        'fa': 'فشار دادن با پاها و حبس نفس.',
        'ar': 'الدفع بالقدمين وحبس النَّفَس.',
        'en': 'Pushing with the feet and holding the breath.',
    },
    'move.pelvic_tilt.easier': {
        'fa': 'نگه\u200cداشتن را حذف کن.',
        'ar': 'احذف التثبيت.',
        'en': 'Skip the hold.',
    },
    'move.knee_to_chest.name': {
        'fa': 'زانو به سینه',
        'ar': 'الركبة نحو الصدر',
        'en': 'Knee to chest',
    },
    'move.knee_to_chest.how': {
        'fa': 'به پشت بخواب، یک زانو را با دو دست آرام به سینه نزدیک کن و پای دیگر را صاف یا خم نگه دار؛ تا حد راحت نگه دار.',
        'ar': 'استلقِ على ظهرك وقرّب ركبة واحدة من الصدر بيديك برفق وأبقِ الساق الأخرى مستقيمة أو مثنية؛ ثبّت بقدر ما يريحك.',
        'en': 'Lie on your back, draw one knee gently to the chest with both hands and keep the other leg straight or bent; hold as far as is comfortable.',
    },
    'move.knee_to_chest.mistake': {
        'fa': 'کشیدن شدید و بلند شدن سر.',
        'ar': 'السحب الشديد ورفع الرأس.',
        'en': 'Pulling hard and lifting the head.',
    },
    'move.knee_to_chest.easier': {
        'fa': 'با یک حوله دور ران بکش.',
        'ar': 'اسحب بمنشفة حول الفخذ.',
        'en': 'Pull with a towel around the thigh.',
    },
    'move.prone_on_elbows.name': {
        'fa': 'تکیه روی ساعد خوابیده روی شکم',
        'ar': 'الارتكاز على الساعدين مستلقيًا على البطن',
        'en': 'Prone on elbows',
    },
    'move.prone_on_elbows.how': {
        'fa': 'روی شکم بخواب و آرام روی ساعدها تکیه کن، آرنج زیر شانه؛ کمر را شل بگذار و عادی نفس بکش.',
        'ar': 'استلقِ على بطنك وارتكز ببطء على الساعدين والمرفقان تحت الكتفين؛ أرخِ أسفل الظهر وتنفّس بشكل طبيعي.',
        'en': 'Lie on your stomach and slowly prop up onto your forearms, elbows under the shoulders; let the lower back relax and breathe normally.',
    },
    'move.prone_on_elbows.mistake': {
        'fa': 'سفت کردن کمر و بالا بردن شانه\u200cها.',
        'ar': 'شدّ أسفل الظهر ورفع الكتفين.',
        'en': 'Tensing the back and shrugging the shoulders.',
    },
    'move.prone_on_elbows.easier': {
        'fa': 'زمان را کوتاه کن و یک بالش زیر سینه بگذار.',
        'ar': 'قصّر الزمن وضع وسادة تحت الصدر.',
        'en': 'Shorten the time and put a pillow under the chest.',
    },
    'move.chin_tuck.name': {
        'fa': 'عقب\u200cکشیدن چانه',
        'ar': 'سحب الذقن للخلف',
        'en': 'Chin tuck',
    },
    'move.chin_tuck.how': {
        'fa': 'نشسته یا ایستاده رو به جلو نگاه کن و چانه را بدون خم کردن سر به عقب بکش، مثل ساختن غبغب؛ سه ثانیه نگه دار.',
        'ar': 'جالسًا أو واقفًا انظر للأمام واسحب الذقن للخلف دون ثني الرأس كأنك تصنع ذقنًا مزدوجًا، ثبّت ثلاث ثوانٍ.',
        'en': 'Sitting or standing, look straight ahead and draw the chin straight back without tilting the head, like making a double chin; hold three seconds.',
    },
    'move.chin_tuck.mistake': {
        'fa': 'پایین انداختن سر.',
        'ar': 'إنزال الرأس.',
        'en': 'Dropping the head down.',
    },
    'move.chin_tuck.easier': {
        'fa': 'نگه\u200cداشتن را کوتاه کن.',
        'ar': 'قصّر التثبيت.',
        'en': 'Shorten the hold.',
    },
    'move.neck_isometric.name': {
        'fa': 'فشار ثابت گردن',
        'ar': 'الضغط الثابت للرقبة',
        'en': 'Neck isometric hold',
    },
    'move.neck_isometric.how': {
        'fa': 'دست را روی پیشانی بگذار و سر را به دست فشار بده بدون اینکه حرکتی بشود؛ پنج ثانیه نگه دار. همین کار را برای دو پهلو و پشت سر انجام بده.',
        'ar': 'ضع اليد على الجبهة واضغط بالرأس عليها دون حركة، ثبّت خمس ثوانٍ؛ كرّر على الجانبين وخلف الرأس.',
        'en': 'Place a hand on the forehead and press the head into it without any movement, hold five seconds; repeat for both sides and the back of the head.',
    },
    'move.neck_isometric.mistake': {
        'fa': 'فشار شدید و حبس نفس.',
        'ar': 'الضغط الشديد وحبس النَّفَس.',
        'en': 'Pushing hard and holding the breath.',
    },
    'move.neck_isometric.easier': {
        'fa': 'با نیم فشار شروع کن.',
        'ar': 'ابدأ بنصف القوة.',
        'en': 'Start with half the effort.',
    },
    'move.pendulum.name': {
        'fa': 'چرخش آویزان دست',
        'ar': 'تمرين البندول للكتف',
        'en': 'Shoulder pendulum',
    },
    'move.pendulum.how': {
        'fa': 'با یک دست روی میز کمی خم شو و دست دیگر را شل آویزان کن؛ با حرکت بدن، دست را مثل آونگ به جلو و عقب و دایره\u200cوار تاب بده.',
        'ar': 'انحنِ قليلًا مستندًا بيد على الطاولة ودع اليد الأخرى معلّقة؛ أرجحها كالبندول للأمام والخلف وبشكل دائري بحركة الجسم.',
        'en': 'Lean slightly with one hand on a table and let the other arm hang loose; swing it like a pendulum forward, back and in small circles using body movement.',
    },
    'move.pendulum.mistake': {
        'fa': 'تکان دادن دست با عضله و حرکت تند.',
        'ar': 'تحريك الذراع بالعضلات والحركة السريعة.',
        'en': 'Moving the arm with muscle power and moving fast.',
    },
    'move.pendulum.easier': {
        'fa': 'دایره\u200cها را کوچک\u200cتر کن.',
        'ar': 'اجعل الدوائر أصغر.',
        'en': 'Make the circles smaller.',
    },
    'move.wall_slide.name': {
        'fa': 'لغزاندن ساعد روی دیوار',
        'ar': 'انزلاق الساعدين على الحائط',
        'en': 'Wall slide',
    },
    'move.wall_slide.how': {
        'fa': 'رو\u200cبه\u200cروی دیوار بایست و ساعدها را روی آن بگذار؛ آرام بالا بلغزان تا جایی که بی\u200cدرد است و دوباره پایین بیاور.',
        'ar': 'قف أمام الحائط وضع الساعدين عليه؛ اسحبهما للأعلى ببطء حتى حدّ لا يؤلم ثم أنزلهما.',
        'en': 'Stand facing a wall with the forearms on it; slide them up slowly as far as is pain-free and back down.',
    },
    'move.wall_slide.mistake': {
        'fa': 'بالا رفتن شانه\u200cها و گود شدن کمر.',
        'ar': 'ارتفاع الكتفين وتقوّس الظهر.',
        'en': 'Shrugging and arching the lower back.',
    },
    'move.wall_slide.easier': {
        'fa': 'فقط تا جایی که راحت است بلغزان.',
        'ar': 'انزلق بقدر ما يريحك فقط.',
        'en': 'Slide only as far as is comfortable.',
    },
    'move.shoulder_external_rotation.name': {
        'fa': 'چرخش بیرونی شانه',
        'ar': 'الدوران الخارجي للكتف',
        'en': 'Shoulder external rotation',
    },
    'move.shoulder_external_rotation.how': {
        'fa': 'آرنج را کنار تنه و ۹۰ درجه خم نگه دار، حولهٔ کوچکی بین آرنج و تنه بگذار؛ ساعد را بدون جدا شدن آرنج به بیرون بچرخان و آرام برگرد.',
        'ar': 'أبقِ المرفق بجانب الجذع مثنيًا 90 درجة مع منشفة صغيرة بينهما؛ أدِر الساعد للخارج دون ابتعاد المرفق ثم عُد ببطء.',
        'en': 'Keep the elbow by the side bent to 90 degrees with a small towel between elbow and trunk; rotate the forearm outward without the elbow leaving the side and return slowly.',
    },
    'move.shoulder_external_rotation.mistake': {
        'fa': 'جدا شدن آرنج از تنه.',
        'ar': 'ابتعاد المرفق عن الجذع.',
        'en': 'The elbow drifting away from the body.',
    },
    'move.shoulder_external_rotation.easier': {
        'fa': 'بدون وزنه و با دامنهٔ کوچک انجام بده.',
        'ar': 'نفّذه دون وزن وبمدى صغير.',
        'en': 'Do it without weight and with a small range.',
    },
    'move.finger_wall_walk.name': {
        'fa': 'راه رفتن انگشتان روی دیوار',
        'ar': 'تسلق الأصابع على الحائط',
        'en': 'Finger wall walk',
    },
    'move.finger_wall_walk.how': {
        'fa': 'کنار دیوار بایست و انگشتان دست را مثل راه رفتن بالای دیوار ببر تا جایی که بی\u200cدرد است؛ آرام پایین بیا.',
        'ar': 'قف جانب الحائط و«امشِ» بأصابعك على الحائط للأعلى بقدر ما لا يؤلم ثم انزل ببطء.',
        'en': 'Stand beside a wall and walk the fingers up it as high as is pain-free, then come down slowly.',
    },
    'move.finger_wall_walk.mistake': {
        'fa': 'بالا کشیدن شانه به سمت گوش.',
        'ar': 'رفع الكتف نحو الأذن.',
        'en': 'Hiking the shoulder toward the ear.',
    },
    'move.finger_wall_walk.easier': {
        'fa': 'نزدیک\u200cتر به دیوار بایست و کم\u200cتر بالا برو.',
        'ar': 'اقترب من الحائط واصعد أقل.',
        'en': 'Stand closer and climb less.',
    },
    'move.ankle_pumps.name': {
        'fa': 'حرکت پمپ مچ پا',
        'ar': 'تمرين ضخّ الكاحل',
        'en': 'Ankle pumps',
    },
    'move.ankle_pumps.how': {
        'fa': 'به پشت بخواب یا بنشین؛ مچ پا را به سمت خودت و بعد به سمت دور بکش، آرام و پشت\u200cسرهم.',
        'ar': 'استلقِ أو اجلس؛ اسحب الكاحل نحوك ثم بعيدًا عنك ببطء وبشكل متتابع.',
        'en': 'Lying or sitting, pull the foot toward you and then point it away, slowly and continuously.',
    },
    'move.ankle_pumps.mistake': {
        'fa': 'حرکت سریع و ناقص.',
        'ar': 'الحركة السريعة والناقصة.',
        'en': 'Moving fast and incompletely.',
    },
    'move.ankle_pumps.easier': {
        'fa': 'دامنه را کوچک\u200cتر کن.',
        'ar': 'صغّر المدى.',
        'en': 'Use a smaller range.',
    },
    'move.ankle_alphabet.name': {
        'fa': 'نوشتن الفبا با پا',
        'ar': 'كتابة الأبجدية بالقدم',
        'en': 'Ankle alphabet',
    },
    'move.ankle_alphabet.how': {
        'fa': 'نشسته یا خوابیده، با نوک پا حروف الفبا را آرام در هوا بنویس؛ هر دور کامل یک تکرار است.',
        'ar': 'جالسًا أو مستلقيًا اكتب أحرف الأبجدية في الهواء بأصابع القدم ببطء؛ كل دورة كاملة تكرار.',
        'en': 'Sitting or lying, trace the letters of the alphabet slowly in the air with the toes; each full round is one repetition.',
    },
    'move.ankle_alphabet.mistake': {
        'fa': 'حرکت دادن زانو به\u200cجای مچ پا.',
        'ar': 'تحريك الركبة بدل الكاحل.',
        'en': 'Moving the knee instead of the ankle.',
    },
    'move.ankle_alphabet.easier': {
        'fa': 'فقط چند حرف اول را بنویس.',
        'ar': 'اكتب الحروف الأولى فقط.',
        'en': 'Trace only the first few letters.',
    },
    'move.towel_scrunch.name': {
        'fa': 'جمع\u200cکردن حوله با انگشتان پا',
        'ar': 'ثني المنشفة بأصابع القدم',
        'en': 'Towel scrunch',
    },
    'move.towel_scrunch.how': {
        'fa': 'نشسته، پا را روی یک حولهٔ پهن روی زمین بگذار و با انگشتان حوله را به سمت خودت جمع کن.',
        'ar': 'جالسًا، ضع القدم على منشفة مفرودة على الأرض واسحبها نحوك بثني أصابع القدم.',
        'en': 'Sitting, place the foot on a flat towel on the floor and scrunch it toward you with the toes.',
    },
    'move.towel_scrunch.mistake': {
        'fa': 'بلند کردن پاشنه.',
        'ar': 'رفع الكعب.',
        'en': 'Lifting the heel.',
    },
    'move.towel_scrunch.easier': {
        'fa': 'حولهٔ نازک\u200cتر بگیر.',
        'ar': 'استخدم منشفة أرق.',
        'en': 'Use a thinner towel.',
    },
    'move.single_leg_stand.name': {
        'fa': 'ایستادن روی یک پا',
        'ar': 'الوقوف على ساق واحدة',
        'en': 'Single-leg stand',
    },
    'move.single_leg_stand.how': {
        'fa': 'کنار دیوار یا صندلی بایست و روی یک پا بایست، پای دیگر کمی بالا؛ نگاه به جلو و زانوی ایستاده کمی نرم.',
        'ar': 'قف بجانب الحائط أو الكرسي على ساق واحدة والأخرى مرفوعة قليلًا؛ انظر للأمام وأبقِ الركبة القائمة ليّنة.',
        'en': 'Stand beside a wall or chair on one leg with the other foot slightly lifted; look ahead and keep the standing knee soft.',
    },
    'move.single_leg_stand.mistake': {
        'fa': 'قفل کردن زانو و نگاه کردن به پا.',
        'ar': 'قفل الركبة والنظر إلى القدم.',
        'en': 'Locking the knee and staring at the foot.',
    },
    'move.single_leg_stand.easier': {
        'fa': 'با یک انگشت به دیوار تکیه کن.',
        'ar': 'المس الحائط بإصبع واحد.',
        'en': 'Touch a wall with one finger.',
    },
    'move.wrist_flexor_stretch.name': {
        'fa': 'کشش مچ دست',
        'ar': 'إطالة الرسغ',
        'en': 'Wrist flexor stretch',
    },
    'move.wrist_flexor_stretch.how': {
        'fa': 'دست را صاف جلو بگیر و کف دست رو به بالا؛ با دست دیگر انگشتان را آرام به سمت پایین بکش تا کشش ساعد حس شود.',
        'ar': 'مدّ الذراع للأمام والكف للأعلى؛ اسحب الأصابع للأسفل برفق بالكف الأخرى حتى تشعر بالشدّ في الساعد.',
        'en': 'Hold the arm straight out with the palm up and gently pull the fingers down with the other hand until the forearm stretches.',
    },
    'move.wrist_flexor_stretch.mistake': {
        'fa': 'کشیدن شدید و خم کردن آرنج.',
        'ar': 'السحب الشديد وثني المرفق.',
        'en': 'Pulling hard and bending the elbow.',
    },
    'move.wrist_flexor_stretch.easier': {
        'fa': 'آرنج را کمی خم نگه دار.',
        'ar': 'أبقِ المرفق مثنيًا قليلًا.',
        'en': 'Keep the elbow slightly bent.',
    },
    'move.physio.note': {
        'fa': 'این حرکت را فقط تا حد بی‌درد انجام بده؛ با درد تیز همان‌جا قطعش کن.',
        'ar': 'نفّذ هذه الحركة حتى حدّ لا يؤلم فقط؛ وإذا شعرت بألم حاد فتوقّف فورًا.',
        'en': 'Do this move only as far as it stays pain-free; stop right there if a sharp pain appears.',
    },
    'move.region.legs': {'fa': 'پا و ران', 'ar': 'الساقان والفخذان', 'en': 'Legs and thighs'},
    'move.region.back': {'fa': 'کمر و ستون فقرات', 'ar': 'الظهر والعمود الفقري', 'en': 'Back and spine'},
    'move.region.core': {'fa': 'شکم و مرکز بدن', 'ar': 'البطن ومركز الجسم', 'en': 'Core'},
    'move.region.chest': {'fa': 'سینه و بازو', 'ar': 'الصدر والذراعان', 'en': 'Chest and arms'},
    'move.region.shoulders': {'fa': 'شانه', 'ar': 'الكتفان', 'en': 'Shoulders'},
    'move.region.arms': {'fa': 'بازو', 'ar': 'الذراعان', 'en': 'Arms'},
    'move.region.hips': {'fa': 'لگن', 'ar': 'الحوض', 'en': 'Hips'},
    'move.region.neck': {'fa': 'گردن', 'ar': 'الرقبة', 'en': 'Neck'},
    'move.region.knee': {'fa': 'زانو', 'ar': 'الركبة', 'en': 'Knee'},
    'move.region.ankle': {'fa': 'مچ پا و کف پا', 'ar': 'الكاحل والقدم', 'en': 'Ankle and foot'},
    'move.region.wrist': {'fa': 'مچ دست', 'ar': 'الرسغ', 'en': 'Wrist'},
    'move.region.balance': {'fa': 'تعادل', 'ar': 'التوازن', 'en': 'Balance'},
    'move.region.cardio': {'fa': 'استقامت و قلب', 'ar': 'التحمّل والقلب', 'en': 'Endurance and cardio'},
    'move.region.warmup': {'fa': 'گرم‌کردن بدن', 'ar': 'الإحماء', 'en': 'Warm-up'},
    'move.arm_circles.name': {'fa': 'چرخش دست‌ها', 'ar': 'تدوير الذراعين', 'en': 'Arm circles'},
    'move.arm_circles.how': {
        'fa': 'ایستاده، دست‌ها را به پهلو باز کن و در دایره‌های کوچک به جلو بچرخان، بعد دایره‌ها را بزرگ‌تر کن و جهت را عوض کن؛ شانه‌ها پایین و شل بمانند.',
        'ar': 'وأنت واقف افتح ذراعيك جانبًا وحرّكهما في دوائر صغيرة للأمام ثم كبّر الدوائر وبدّل الاتجاه مع إبقاء الكتفين منخفضين ومسترخيين.',
        'en': 'Standing, open the arms to the sides and make small circles forward, then bigger ones, then switch direction; keep the shoulders low and loose.',
    },
    'move.arm_circles.mistake': {'fa': 'بالا کشیدن شانه‌ها تا نزدیک گوش.', 'ar': 'رفع الكتفين نحو الأذنين.', 'en': 'Hunching the shoulders up toward the ears.'},
    'move.arm_circles.easier': {'fa': 'نشسته انجام بده یا دایره‌ها را کوچک نگه دار.', 'ar': 'نفّذه جالسًا أو أبقِ الدوائر صغيرة.', 'en': 'Do it seated or keep the circles small.'},
    'move.hip_circles.name': {'fa': 'چرخش لگن', 'ar': 'تدوير الحوض', 'en': 'Hip circles'},
    'move.hip_circles.how': {
        'fa': 'پاها به عرض شانه، دست‌ها روی کمر؛ لگن را آرام در یک دایره بچرخان، چند بار در یک جهت و چند بار در جهت مخالف، بدون فشار به زانوها.',
        'ar': 'القدمان بعرض الكتفين واليدان على الخصر؛ دوّر الحوض ببطء في دائرة عدة مرات في اتجاه ثم في الاتجاه المعاكس دون ضغط على الركبتين.',
        'en': 'Feet shoulder-width apart, hands on the waist; roll the hips slowly in a circle several times each way, without pushing on the knees.',
    },
    'move.hip_circles.mistake': {'fa': 'چرخاندن سریع و با تنهٔ خمیده.', 'ar': 'التدوير السريع مع انحناء الجذع.', 'en': 'Spinning fast with the trunk bent over.'},
    'move.hip_circles.easier': {'fa': 'دست‌ها را به پشتی صندلی بگیر و دایره را کوچک کن.', 'ar': 'أمسك مسند كرسي وصغّر الدائرة.', 'en': 'Hold a chair back and make the circle smaller.'},
    'move.torso_twist.name': {'fa': 'چرخش تنه', 'ar': 'لفّ الجذع', 'en': 'Torso twist'},
    'move.torso_twist.how': {
        'fa': 'پاها به عرض شانه، دست‌ها آزاد؛ تنه را آرام به راست و چپ بچرخان و دست‌ها همراه تنه تاب بخورند، لگن رو به جلو بماند.',
        'ar': 'القدمان بعرض الكتفين واليدان حرتان؛ لفّ الجذع ببطء يمينًا ويسارًا ودع الذراعين تتأرجحان معه مع بقاء الحوض للأمام.',
        'en': 'Feet shoulder-width apart, arms loose; turn the torso slowly right and left and let the arms swing along, hips staying forward.',
    },
    'move.torso_twist.mistake': {'fa': 'چرخاندن تند با پرتاب دست‌ها.', 'ar': 'اللفّ السريع مع قذف الذراعين.', 'en': 'Twisting fast and throwing the arms.'},
    'move.torso_twist.easier': {'fa': 'نشسته انجام بده و چرخش را کوچک نگه دار.', 'ar': 'نفّذه جالسًا وأبقِ اللفّ صغيرًا.', 'en': 'Do it seated with a small turn.'},
    'move.leg_swing.name': {'fa': 'تاب دادن پا', 'ar': 'تأرجح الساق', 'en': 'Leg swing'},
    'move.leg_swing.how': {
        'fa': 'با یک دست به دیوار تکیه کن و یک پا را آرام به جلو و عقب تاب بده، بعد پای دیگر؛ دامنهٔ حرکت را به‌تدریج بیشتر کن و تنه را صاف نگه دار.',
        'ar': 'استند بيد إلى الحائط وأرجح ساقًا واحدة ببطء للأمام والخلف ثم الأخرى مع زيادة المدى تدريجيًا وإبقاء الجذع مستقيمًا.',
        'en': 'Hold a wall with one hand and swing one leg slowly forward and back, then the other; widen the swing gradually and keep the trunk upright.',
    },
    'move.leg_swing.mistake': {'fa': 'تاب تند و بیش از اندازه که کمر را خم می‌کند.', 'ar': 'تأرجح سريع ومفرط يحني الظهر.', 'en': 'A fast, oversized swing that bends the back.'},
    'move.leg_swing.easier': {'fa': 'دامنه را کوچک کن و با دو دست به دیوار تکیه بده.', 'ar': 'صغّر المدى واستند إلى الحائط بكلتا اليدين.', 'en': 'Make the swing smaller and hold the wall with both hands.'},
    'move.ankle_circles.name': {'fa': 'چرخش مچ پا', 'ar': 'تدوير الكاحل', 'en': 'Ankle circles'},
    'move.ankle_circles.how': {
        'fa': 'روی یک پا بایست یا بنشین و پای دیگر را کمی بلند کن؛ مچ پا را آرام در دایره بچرخان، چند بار در هر جهت، بعد پای دیگر.',
        'ar': 'قف على قدم أو اجلس وارفع القدم الأخرى قليلًا؛ دوّر الكاحل ببطء في دائرة عدة مرات في كل اتجاه ثم بدّل القدم.',
        'en': 'Stand on one foot or sit and lift the other slightly; roll the ankle slowly in a circle several times each way, then switch.',
    },
    'move.ankle_circles.mistake': {'fa': 'چرخاندن ساق به‌جای مچ پا.', 'ar': 'تحريك الساق بدل الكاحل.', 'en': 'Moving the whole leg instead of just the ankle.'},
    'move.ankle_circles.easier': {'fa': 'نشسته انجام بده.', 'ar': 'نفّذه جالسًا.', 'en': 'Do it seated.'},
    'move.warmup.remind': {
        'fa': 'پیش از شروع، پنج دقیقه بدنت را گرم کن؛ برای مراحل کامل بنویس «گرم‌کردن بدن».',
        'ar': 'قبل أن تبدأ سخّن جسمك خمس دقائق؛ ولخطوات الإحماء الكاملة اكتب «إحماء الجسم».',
        'en': 'Warm your body up for five minutes before you start; write "warm-up" and I will give you every step.',
    },
    'exercise_media.link.video': {
        'fa': 'تماشای ویدیوی آموزش در {site}',
        'ar': 'مشاهدة فيديو التمرين في {site}',
        'en': 'Watch the exercise video on {site}',
    },
    'exercise_media.link.image': {
        'fa': 'دیدن تصویر حرکت در {site}',
        'ar': 'عرض صورة الحركة في {site}',
        'en': 'See the exercise picture on {site}',
    },
    'exercise_media.physio.note': {
        'fa': 'این را برای دیدن اجرای حرکت ببین و برنامهٔ درمانی‌ات را با فیزیوتراپ خودت هماهنگ کن.',
        'ar': 'شاهده لترى كيفية أداء الحركة، ونسّق برنامجك العلاجي مع أخصائي العلاج الطبيعي.',
        'en': 'Watch it to see how the move is performed, and coordinate your treatment programme with your physiotherapist.',
    },
    'warmup.answer': {
        'fa': 'پیش از هر تمرین بدنت را گرم کن. گرم‌کردن خون‌رسانی عضله‌ها را بیشتر می‌کند، مفصل‌ها را نرم می‌کند و جلوی کشیدگی و آسیب را می‌گیرد.\n\nپنج دقیقه، به این ترتیب:\nنخست دو دقیقه درجا راه برو و دست‌ها را آزاد تاب بده.\nبعد یک دقیقه شانه‌ها و دست‌ها را بچرخان.\nسپس یک دقیقه لگن و تنه را آرام بچرخان.\nدر پایان یک دقیقه مچ پاها را بچرخان و هر پا را چند بار به جلو و عقب تاب بده.\n\nتا بدنت گرم نشده و نفست کمی تندتر نشده، سراغ حرکت اصلی نرو. اگر جایی درد یا محدودیت داری، همان حرکت را کوچک‌تر انجام بده و نشسته گرم کن.\n\nوقتی گرم شدی بگو تا حرکت اول را قدم‌به‌قدم بگویم.',
        'ar': 'سخّن جسمك قبل كل تمرين. الإحماء يزيد تدفق الدم إلى العضلات ويليّن المفاصل ويحميك من الشد والإصابة.\n\nخمس دقائق بهذا الترتيب:\nأولًا دقيقتان من المشي في المكان مع تحريك الذراعين بحرية.\nثم دقيقة لتدوير الكتفين والذراعين.\nبعدها دقيقة لتدوير الحوض والجذع ببطء.\nوفي الختام دقيقة لتدوير الكاحلين وتأرجح كل ساق للأمام والخلف عدة مرات.\n\nلا تبدأ الحركة الأساسية قبل أن يسخن جسمك ويصبح نفسك أسرع قليلًا. وإن كان لديك ألم أو قيد في مكان ما فصغّر تلك الحركة وسخّن جالسًا.\n\nعندما تسخن أخبرني لأشرح لك الحركة الأولى خطوة بخطوة.',
        'en': 'Warm up before every workout. It sends more blood to the muscles, loosens the joints and protects you from strains and injury.\n\nFive minutes, in this order:\nFirst, two minutes of marching on the spot with the arms swinging freely.\nThen one minute of shoulder and arm circles.\nNext, one minute of slow hip and torso rotations.\nFinally, one minute of ankle circles and a few leg swings forward and back on each side.\n\nDo not start the main move until your body feels warm and your breathing is a little quicker. If a place hurts or is limited, make that move smaller and warm up seated.\n\nWhen you are warm, tell me and I will take you through the first move step by step.',
    },
    'move.list.head': {
        'fa': 'این حرکت\u200cها را می\u200cشناسم و می\u200cتوانم اجرایشان را قدم\u200cبه\u200cقدم بگویم:',
        'ar': 'أعرف هذه التمارين ويمكنني شرح تنفيذها خطوة بخطوة:',
        'en': 'I know these moves and can walk you through each one step by step:',
    },
    'move.list.tail': {
        'fa': 'اسم هر حرکت را بگو تا مراحل، خطای رایج و نسخهٔ آسان\u200cترش را بگویم.',
        'ar': 'اذكر اسم أي حركة لأشرح لك الخطوات والخطأ الشائع والنسخة الأسهل.',
        'en': 'Name any move and I will give you the steps, the common mistake and an easier version.',
    },
    'move.area.knee': {
        'fa': 'زانو',
        'ar': 'الركبة',
        'en': 'knee',
    },
    'move.area.back': {
        'fa': 'کمر',
        'ar': 'الظهر',
        'en': 'back',
    },
    'move.area.neck': {
        'fa': 'گردن',
        'ar': 'الرقبة',
        'en': 'neck',
    },
    'move.area.shoulder': {
        'fa': 'شانه',
        'ar': 'الكتف',
        'en': 'shoulder',
    },
    'move.area.wrist': {
        'fa': 'مچ دست',
        'ar': 'رسغ اليد',
        'en': 'wrist',
    },
    'move.area.ankle': {
        'fa': 'مچ پا',
        'ar': 'الكاحل',
        'en': 'ankle',
    },
    'move.area.hip': {
        'fa': 'لگن',
        'ar': 'الورك',
        'en': 'hip',
    },
    'move.area.elbow': {
        'fa': 'آرنج',
        'ar': 'المرفق',
        'en': 'elbow',
    },
    'move.area.foot': {
        'fa': 'کف پا',
        'ar': 'القدم',
        'en': 'foot',
    },
    'move.dose.reps': {
        'fa': '{sets} نوبت {reps} تکرار.',
        'ar': '{sets} جولات من {reps} تكرارات.',
        'en': '{sets} rounds of {reps}.',
    },
    'move.dose.warmup': {
        'fa': '{reps} تکرار آرام در هر جهت.',
        'ar': '{reps} تكرارات هادئة في كل اتجاه.',
        'en': '{reps} slow repetitions each way.',
    },
    'move.dose.hold': {
        'fa': '{sets} نوبت، هر نوبت {reps} ثانیه نگه دار.',
        'ar': '{sets} جولات، ثبّت {reps} ثانية في كل جولة.',
        'en': '{sets} rounds, holding {reps} seconds each.',
    },
    'move.answer': {
        'fa': '{name}\n{how}\n\nخطای رایج: {mistake}\n\nاگر سخت بود: {easier}\n\nشروع پیشنهادی: {dose}',
        'ar': '{name}\n{how}\n\nالخطأ الشائع: {mistake}\n\nإذا كان صعبًا: {easier}\n\nالبداية المقترحة: {dose}',
        'en': '{name}\n{how}\n\nCommon mistake: {mistake}\n\nIf it feels hard: {easier}\n\nSuggested start: {dose}',
    },
    'move.answer.close': {
        'fa': 'بعد از اجرا بگو چطور بود تا بار تمرین را برایت تنظیم کنم.',
        'ar': 'بعد التنفيذ أخبرني كيف كان لأضبط لك الحمل.',
        'en': 'Tell me how it felt afterwards and I will adjust the load for you.',
    },
    'move.caution': {
        'fa': 'چون ناحیهٔ {area} تو حساس است، این حرکت را آرام انجام بده؛ اگر درد تیز یا گزگز حس کردی همان\u200cجا قطع کن و نسخهٔ آسان\u200cتر را بزن.',
        'ar': 'لأن منطقة {area} لديك حساسة، نفّذ الحركة ببطء؛ وإذا شعرت بألم حاد أو تنميل فتوقّف فورًا وجرّب النسخة الأسهل.',
        'en': 'Because your {area} is sensitive, do this move slowly; if you feel a sharp pain or tingling, stop right there and try the easier version.',
    },
    'programme.ix.athlete.athlete': {'fa': 'ورزشکار حرفه‌ای', 'ar': 'رياضي محترف', 'en': 'a professional athlete'},
    'programme.ix.athlete.regular': {'fa': 'گاهی ورزش می‌کند', 'ar': 'يتمرن أحيانًا', 'en': 'exercises sometimes'},
    'programme.ix.athlete.beginner': {'fa': 'تازه شروع کرده است', 'ar': 'بدأ للتو', 'en': 'is just starting'},
    'programme.ix.goal.rehab': {'fa': 'بازتوانی بعد از آسیب', 'ar': 'التأهيل بعد إصابة', 'en': 'recovery after an injury'},
    'programme.ix.goal.weight_loss': {'fa': 'کاهش وزن', 'ar': 'إنقاص الوزن', 'en': 'weight loss'},
    'programme.ix.goal.muscle': {'fa': 'عضله‌سازی', 'ar': 'بناء العضلات', 'en': 'building muscle'},
    'programme.ix.goal.endurance': {'fa': 'استقامت', 'ar': 'التحمّل', 'en': 'endurance'},
    'programme.ix.goal.fitness': {'fa': 'تناسب اندام و سلامت', 'ar': 'اللياقة والصحة', 'en': 'fitness and health'},
    'programme.ix.n.goal.lose': {'fa': 'کاهش وزن', 'ar': 'إنقاص الوزن', 'en': 'weight loss'},
    'programme.ix.n.goal.gain': {'fa': 'افزایش وزن', 'ar': 'زيادة الوزن', 'en': 'weight gain'},
    'programme.ix.n.goal.maintain': {'fa': 'حفظ وزن', 'ar': 'الحفاظ على الوزن', 'en': 'keeping the weight'},
    'programme.ix.profile.exercise': {
        'fa': 'برنامهٔ ورزشی را با صدی چید؛ سطح: {athlete}؛ هدف: {goal}؛ {days} روز در هفته و هر جلسه {minutes} دقیقه؛ محدودیت: {limit}.',
        'ar': 'رتّب برنامجه الرياضي مع صدي؛ المستوى: {athlete}؛ الهدف: {goal}؛ {days} أيام في الأسبوع وكل جلسة {minutes} دقيقة؛ القيود: {limit}.',
        'en': 'Built an exercise programme with Sedi; level: {athlete}; aim: {goal}; {days} days a week, {minutes} minutes a session; limits: {limit}.',
    },
    'programme.ix.profile.nutrition': {
        'fa': 'برنامهٔ غذایی را با صدی چید؛ هدف: {goal}؛ {meals} وعده در روز؛ غذاهای ناخواسته: {avoid}.',
        'ar': 'رتّب برنامجه الغذائي مع صدي؛ الهدف: {goal}؛ {meals} وجبات في اليوم؛ أطعمة غير مرغوبة: {avoid}.',
        'en': 'Built a nutrition programme with Sedi; aim: {goal}; {meals} meals a day; foods to avoid: {avoid}.',
    },
    'programme.reminder.title': {
        'fa': '{title}: {item}',
        'ar': '{title}: {item}',
        'en': '{title}: {item}',
    },
    'programme.name.exercise': {
        'fa': 'برنامهٔ ورزشی من',
        'ar': 'برنامجي الرياضي',
        'en': 'My exercise programme',
    },
    'programme.name.nutrition': {
        'fa': 'برنامهٔ غذایی من',
        'ar': 'برنامجي الغذائي',
        'en': 'My nutrition programme',
    },
    'programme.slot.breakfast': {'fa': 'صبحانه', 'ar': 'الفطور', 'en': 'Breakfast'},
    'programme.slot.lunch': {'fa': 'ناهار', 'ar': 'الغداء', 'en': 'Lunch'},
    'programme.slot.dinner': {'fa': 'شام', 'ar': 'العشاء', 'en': 'Dinner'},
    'programme.slot.snack': {'fa': 'میان‌وعده', 'ar': 'وجبة خفيفة', 'en': 'Snack'},
    'programme.day.1': {'fa': 'دوشنبه', 'ar': 'الاثنين', 'en': 'Monday'},
    'programme.day.2': {'fa': 'سه‌شنبه', 'ar': 'الثلاثاء', 'en': 'Tuesday'},
    'programme.day.3': {'fa': 'چهارشنبه', 'ar': 'الأربعاء', 'en': 'Wednesday'},
    'programme.day.4': {'fa': 'پنجشنبه', 'ar': 'الخميس', 'en': 'Thursday'},
    'programme.day.5': {'fa': 'جمعه', 'ar': 'الجمعة', 'en': 'Friday'},
    'programme.day.6': {'fa': 'شنبه', 'ar': 'السبت', 'en': 'Saturday'},
    'programme.day.7': {'fa': 'یکشنبه', 'ar': 'الأحد', 'en': 'Sunday'},
    'programme.day.every': {'fa': 'هر روز', 'ar': 'كل يوم', 'en': 'every day'},
    'care_state.programme': {
        'fa': 'برنامهٔ «{title}» در جریان است',
        'ar': 'برنامج «{title}» قيد التنفيذ',
        'en': 'the programme «{title}» is under way',
    },
    'care_state.issue.open': {
        'fa': 'موضوع باز: «{text}»',
        'ar': 'موضوع مفتوح: «{text}»',
        'en': 'Open issue: “{text}”',
    },
    'care_state.issue.better': {
        'fa': 'موضوع باز، رو به بهبود: «{text}»',
        'ar': 'موضوع مفتوح، في تحسّن: «{text}»',
        'en': 'Open issue, improving: “{text}”',
    },
    'care_state.issue.worse': {
        'fa': 'موضوع باز، بدتر شده: «{text}»',
        'ar': 'موضوع مفتوح، ساء: «{text}»',
        'en': 'Open issue, getting worse: “{text}”',
    },
    'care_state.followup': {
        'fa': 'پیگیری مراقبتی فعال است',
        'ar': 'المتابعة الصحية نشطة',
        'en': 'A care follow-up is active',
    },
    'care_state.event': {
        'fa': 'نوبت پیش‌رو: {title}',
        'ar': 'موعد قادم: {title}',
        'en': 'Upcoming: {title}',
    },
    'care_state.resolved': {
        'fa': 'این هفته {n} موضوع حل شد',
        'ar': 'هذا الأسبوع تم حل {n} موضوع',
        'en': '{n} issue(s) resolved this week',
    },
    'journey.status_note.better': {
        'fa': 'وضعیت بعدی: بهتر شده است',
        'ar': 'الحالة لاحقاً: تحسّنت',
        'en': 'Later status: it got better',
    },
    'journey.status_note.worse': {
        'fa': 'وضعیت بعدی: بدتر شده است',
        'ar': 'الحالة لاحقاً: ساءت',
        'en': 'Later status: it got worse',
    },
    'journey.intake.lead': {
        'fa': 'قبل از معرفی پزشک، باید وضعیتت را دقیق بفهمم تا مناسب‌ترین گزینه را برایت انتخاب کنم.',
        'ar': 'قبل أن أرشّح لك طبيباً، أحتاج أن أفهم وضعك بدقة لأختار لك الأنسب.',
        'en': 'Before I introduce a doctor, I need to understand your situation well so I can pick the best fit for you.',
    },
    'journey.followup.body.1': {
        'fa': 'الان وضعیتت چطور است؟',
        'ar': 'كيف حالك الآن؟',
        'en': 'How are you doing right now?',
    },
    'journey.followup.body.2': {
        'fa': 'نوبت پزشک را گرفتی؟ اگر هنوز نه، کمکت می‌کنم.',
        'ar': 'هل حجزت موعد الطبيب؟ وإن لم تفعل بعد فسأساعدك.',
        'en': 'Have you booked the doctor? If not yet, I will help you.',
    },
    'journey.followup.body.3': {
        'fa': ['هنوز کنارتم؛ حالت چطور است؟', 'ساده بگو: بهتر شدی، مثل قبل یا بدتر؟', 'اگر وضعیتت تغییر کرده، همین‌جا بگو.'],
        'ar': ['ما زلت بجانبك؛ كيف حالك؟', 'قل ببساطة: أفضل أم كما كنت أم أسوأ؟', 'إن تغيّرت حالتك فأخبرني هنا.'],
        'en': ['I am still with you; how are you?', 'Just tell me: better, the same or worse?', 'If anything has changed, tell me right here.'],
    },
    'commitment.body.1': {
        'fa': 'برنامه\u200cی دیروزت را انجام دادی؟',
        'ar': 'هل نفّذت خطة الأمس؟',
        'en': "Did you follow through on yesterday's plan?",
    },
    'commitment.body.2': {
        'fa': 'دیروز پرسیدم و جوابی نیامد. برنامه\u200cی امروزت منتظر است.',
        'ar': 'سألتك أمس ولم يصلني جواب. خطة اليوم بانتظارك.',
        'en': "I asked yesterday and heard nothing. Today's plan is waiting.",
    },
    'commitment.body.3': {
        'fa': ['چند روز است پیگیرم. چه چیزی مانع شده؟ برنامه را سبک\u200cتر کنم؟', 'هنوز کنارت هستم. ساعت دیگری برایت مناسب\u200cتر است؟ بگو تا برنامه را با روزت هماهنگ کنم.', 'قدم امروز می\u200cتواند کوچک\u200cتر باشد؛ فقط پنج دقیقه. بگو چطور پیش رفت.'],
        'ar': ['منذ أيام وأنا أتابع. ما الذي أعاقك؟ هل أخفّف الخطة؟', 'ما زلت بجانبك. هل وقت آخر أنسب لك؟ أخبرني لأوفّق الخطة مع يومك.', 'خطوة اليوم قد تكون أصغر؛ خمس دقائق فقط. أخبرني كيف سارت الأمور.'],
        'en': ['I have been following up for a few days. What got in the way? I can make the plan lighter.', 'I am still with you. Tell me a better time and I will fit the plan to your day.', "Today's step can be smaller - just five minutes. Tell me how it went."],
    },
    'commitment.lighter.no_time': {
        'fa': 'می\u200cدانم روزت شلوغ بود. امروز فقط یک قدم پنج\u200cدقیقه\u200cای؛ بگو چطور شد.',
        'ar': 'أعرف أن يومك كان مزدحماً. اليوم خطوة واحدة من خمس دقائق فقط؛ أخبرني كيف سارت.',
        'en': 'I know your day was packed. Today just one five-minute step; tell me how it went.',
    },
    'commitment.lighter.dont_like': {
        'fa': 'اگر این روش به دلت ننشست، راه دیگری هم هست. بگو کدام را بیشتر می\u200cپسندی تا برنامه را عوض کنم.',
        'ar': 'إن لم تعجبك هذه الطريقة فهناك طريقة أخرى. أخبرني أيها تفضّل لأغيّر الخطة.',
        'en': 'If this way did not suit you, there is another one. Tell me which you prefer and I will change the plan.',
    },
    'commitment.lighter.not_feeling_well': {
        'fa': 'حالت خوب نبود؛ امروز فقط استراحت کن و مراقب خودت باش. فردا دوباره سر می\u200cزنم.',
        'ar': 'لم تكن بخير؛ اليوم استرح فقط واعتنِ بنفسك. سأطمئن عليك غداً.',
        'en': 'You were not feeling well; today just rest and look after yourself. I will check in again tomorrow.',
    },
    'commitment.lighter.other': {
        'fa': 'برنامه را سبک\u200cتر کردم. امروز فقط یک قدم کوچک؛ بگو چطور شد.',
        'ar': 'خفّفت الخطة. اليوم خطوة صغيرة واحدة فقط؛ أخبرني كيف سارت.',
        'en': 'I made the plan lighter. Today just one small step; tell me how it went.',
    },
    'session.origin.commitment': {
        'fa': 'قرارمان این بود: «{step}». انجام شد؟ اگر نشد، چه چیزی مانع شد؟',
        'ar': 'اتفقنا على هذا: «{step}». هل تم؟ وإن لم يتم، فما الذي أعاق؟',
        'en': 'Our plan was: “{step}”. Did it happen? If not, what got in the way?',
    },
    'session.origin.commitment_lighter': {
        'fa': 'قدم را با هم سبک\u200cتر می\u200cکنیم: «{step}». کدام بخش آن برایت شدنی\u200cتر است؟',
        'ar': 'سنخفّف الخطوة معاً: «{step}». أي جزء منها أسهل عليك؟',
        'en': 'Let us make the step lighter together: “{step}”. Which part of it feels more doable?',
    },
    'session.origin.reminder': {
        'fa': '«{title}» نزدیک است. چه چیزی برای آن آماده کرده\u200cای و چه چیزی مانده؟',
        'ar': '«{title}» اقترب. ما الذي جهّزته له وما الذي بقي؟',
        'en': '“{title}” is coming up. What have you prepared for it and what is left?',
    },
    'session.origin.reminder_notitle': {
        'fa': 'یادآوری\u200cات را دیدی. چه چیزی برای آن آماده کرده\u200cای و چه چیزی مانده؟',
        'ar': 'رأيت تذكيرك. ما الذي جهّزته له وما الذي بقي؟',
        'en': 'You saw your reminder. What have you prepared for it and what is left?',
    },
    'session.origin.medication': {
        'fa': 'داروی این نوبت را مصرف کردی؟',
        'ar': 'هل تناولت دواء هذه الجرعة؟',
        'en': 'Did you take the medicine for this dose?',
    },
    'session.origin.plan_nutrition': {
        'fa': 'برنامه\u200cی غذایی امروزت را انجام دادی؟ اگر نشد، چه چیزی مانع شد؟',
        'ar': 'هل التزمت بخطة الغذاء اليوم؟ وإن لم تلتزم، فما الذي أعاق؟',
        'en': "Did you follow today's meal plan? If not, what got in the way?",
    },
    'session.origin.plan_exercise': {
        'fa': 'برنامه\u200cی ورزشی امروزت را انجام دادی؟ اگر نشد، چه چیزی مانع شد؟',
        'ar': 'هل أنجزت تمرين اليوم؟ وإن لم تنجزه، فما الذي أعاق؟',
        'en': "Did you do today's workout? If not, what got in the way?",
    },
    'session.origin.weekly_review': {
        'fa': 'مرور هفته\u200cی برنامه\u200cات آماده است. این هفته کدام بخش برایت سخت\u200cتر بود؟',
        'ar': 'مراجعة أسبوع خطتك جاهزة. أي جزء كان أصعب عليك هذا الأسبوع؟',
        'en': 'Your weekly plan review is ready. Which part was hardest for you this week?',
    },
    'session.origin.motivation_workout_day': {
        'fa': 'امروز روز تمرین توست. چه ساعتی انجامش می\u200cدهی؟',
        'ar': 'اليوم يوم تمرينك. في أي ساعة ستؤديه؟',
        'en': 'Today is your workout day. What time will you do it?',
    },
    'session.origin.motivation_comeback': {
        'fa': 'چند روز است تمرین نکرده\u200cای. چه چیزی مانع شده؟',
        'ar': 'مرت أيام دون تمرين. ما الذي أعاقك؟',
        'en': 'It has been a few days without a workout. What got in the way?',
    },
    'session.origin.motivation_milestone': {
        'fa': 'به یک نقطه\u200cی عطف رسیدی. در این مدت چه چیزی بیشتر از همه کمکت کرد؟',
        'ar': 'وصلت إلى محطة مهمة. ما الذي ساعدك أكثر في هذه المدة؟',
        'en': 'You have reached a milestone. What helped you most along the way?',
    },
    'session.origin.post_event': {
        'fa': 'مراجعه\u200cات چطور گذشت؟ توصیه\u200cی تازه\u200cای گرفتی که باید پیگیری کنیم؟',
        'ar': 'كيف كانت زيارتك؟ هل تلقيت توصية جديدة يجب أن نتابعها؟',
        'en': 'How did your visit go? Did you get any new advice we should follow up?',
    },
    'ask.subject.reminder': {
        'fa': 'یادآوری',
        'ar': 'التذكير',
        'en': 'your reminder',
    },
    'ask.subject.medication': {
        'fa': 'دارویت',
        'ar': 'دوائك',
        'en': 'your medication',
    },
    'ask.subject.plan_nutrition': {
        'fa': 'برنامه\u200cی غذاییت',
        'ar': 'خطة غذائك',
        'en': 'your meal plan',
    },
    'ask.subject.plan_exercise': {
        'fa': 'برنامه\u200cی ورزشیت',
        'ar': 'خطة تمرينك',
        'en': 'your exercise plan',
    },
    'ask.subject.weekly_review': {
        'fa': 'مرور هفتگی',
        'ar': 'المراجعة الأسبوعية',
        'en': 'your weekly review',
    },
    'ask.subject.motivation_workout_day': {
        'fa': 'تمرین امروز',
        'ar': 'تمرين اليوم',
        'en': 'your workout today',
    },
    'ask.subject.motivation_comeback': {
        'fa': 'انگیزه گرفتن',
        'ar': 'التحفيز',
        'en': 'staying motivated',
    },
    'ask.subject.motivation_milestone': {
        'fa': 'انگیزه گرفتن',
        'ar': 'التحفيز',
        'en': 'staying motivated',
    },
    'ask.subject.post_event': {
        'fa': 'رویدادت',
        'ar': 'موعدك',
        'en': 'your appointment',
    },
    'ask.subject.commitment': {
        'fa': 'قرارمان',
        'ar': 'اتفاقنا',
        'en': 'our agreement',
    },
    'ask.subject.other': {
        'fa': 'موضوع قبلی',
        'ar': 'الموضوع السابق',
        'en': 'our earlier topic',
    },
    'ask.reason': {
        'fa': 'پیامی را که درباره\u200cی {subject} فرستادم کنار گذاشتی؛ دلیلش چه بود: درگیر بودی، وقت استراحتت بود یا حوصله نداشتی؟',
        'ar': 'الرسالة التي أرسلتها عن {subject} لم تناسبك؛ ما السبب: انشغال أم وقت راحة أم قلة رغبة؟',
        'en': 'You set aside the message I sent about {subject}; what was the reason: were you busy, was it your rest time, or were you not in the mood?',
    },
    'ask.unanswered': {
        'fa': 'پیش\u200cتر درباره\u200cی {subject} پیامی فرستادم و جوابی نرسید؛ انجامش دادی؟',
        'ar': 'أرسلت لك سابقا رسالة عن {subject} ولم يصلني رد؛ هل أنجزته؟',
        'en': 'Earlier I sent you a message about {subject} and heard nothing back; did you get it done?',
    },
    'assurance.title': {
        'fa': 'یک اطمینان کوچک',
        'ar': 'اطمئنان صغير',
        'en': 'A quick check',
    },
    'assurance.body.medication': {
        'fa': 'فقط می\u200cخواهم مطمئن شوم داروی این نوبت را مصرف کرده\u200cای.',
        'ar': 'أريد فقط أن أطمئن أنك تناولت دواء هذه الجرعة.',
        'en': 'I only want to be sure you took your medicine for this dose.',
    },
    'assurance.body.medication_named': {
        'fa': 'فقط می‌خواهم مطمئن شوم «{name}» را مصرف کرده‌ای.',
        'ar': 'أريد فقط أن أطمئن أنك تناولت «{name}».',
        'en': 'I only want to be sure you took {name}.',
    },
    'assurance.body.other_named': {
        'fa': 'فقط می‌خواهم مطمئن شوم «{name}» انجام شد.',
        'ar': 'أريد فقط أن أطمئن أن «{name}» قد تم.',
        'en': 'I only want to be sure {name} got done.',
    },
    'assurance.body.plan': {
        'fa': 'فقط می\u200cخواهم مطمئن شوم قدم امروز برنامه\u200cات انجام شد.',
        'ar': 'أريد فقط أن أطمئن أن خطوة اليوم من خطتك قد تمت.',
        'en': "I only want to be sure today's step of your plan got done.",
    },
    'assurance.body.other': {
        'fa': 'فقط می\u200cخواهم مطمئن شوم آن کار انجام شد.',
        'ar': 'أريد فقط أن أطمئن أن ذلك الأمر قد تم.',
        'en': 'I only want to be sure that got done.',
    },
    'session.origin.assurance': {
        'fa': 'فقط می\u200cخواستم مطمئن شوم آن کار انجام شد. انجامش دادی؟ اگر نشد، چه چیزی مانع شد؟',
        'ar': 'أردت فقط أن أطمئن أن ذلك الأمر قد تم. هل أنجزته؟ وإن لم يتم، فما الذي أعاق؟',
        'en': 'I only wanted to be sure that got done. Did you do it? If not, what got in the way?',
    },
    'session.origin.assurance_named': {
        'fa': 'فقط می‌خواستم مطمئن شوم «{name}» انجام شد. انجامش دادی؟ اگر نشد، چه چیزی مانع شد؟',
        'ar': 'أردت فقط أن أطمئن أن «{name}» قد تم. هل أنجزته؟ وإن لم يتم، فما الذي أعاق؟',
        'en': 'I only wanted to be sure {name} got done. Did you do it? If not, what got in the way?',
    },
    'session.origin.post_event.visit': {
        'fa': 'ویزیت «{title}» چطور پیش رفت: پزشک چه گفت و چه چیزی تجویز کرد یا خواست؟',
        'ar': 'كيف سارت زيارة «{title}»: ماذا قال الطبيب، وماذا وصف أو طلب منك؟',
        'en': 'How did {title} go: what did the doctor say, and what did they prescribe or ask of you?',
    },
    'session.origin.post_event.lab': {
        'fa': 'آزمایش «{title}» انجام شد و جواب را چه روزی می\u200cدهند؟',
        'ar': 'هل تم «{title}»، وفي أي يوم تصدر النتيجة؟',
        'en': 'Did {title} get done, and on what day will the result be ready?',
    },
    'session.origin.post_event.meeting': {
        'fa': 'جلسه\u200cی «{title}» چطور پیش رفت و چه کار تازه\u200cای از آن بیرون آمد؟',
        'ar': 'كيف سار اجتماع «{title}»، وما المهمة الجديدة التي خرجت منه؟',
        'en': 'How did {title} go, and what new task came out of it?',
    },
    'session.origin.post_event.exam': {
        'fa': 'امتحان «{title}» چطور گذشت و خودت چه حسی از آن داری؟',
        'ar': 'كيف مر امتحان «{title}»، وكيف تشعر تجاهه؟',
        'en': 'How did {title} go, and how do you feel about it?',
    },
    'session.origin.post_event.deadline': {
        'fa': '«{title}» را تحویل دادی و چه چیزی از آن باقی مانده است؟',
        'ar': 'هل سلمت «{title}»، وما الذي تبقى منه؟',
        'en': 'Did you hand in {title}, and what is still left?',
    },
    'session.origin.post_event.event': {
        'fa': '«{title}» چطور پیش رفت و نتیجه\u200cاش چه شد؟',
        'ar': 'كيف سار «{title}»، وماذا كانت النتيجة؟',
        'en': 'How did {title} go, and what came of it?',
    },
    'ask.outcome': {
        'fa': 'پیش\u200cتر پرسیدم رویدادت چطور پیش رفت و جوابی نرسید؛ نتیجه\u200cاش چه شد؟',
        'ar': 'سألتك سابقا كيف سار موعدك ولم يصلني رد؛ ماذا كانت النتيجة؟',
        'en': 'Earlier I asked how your event went and heard nothing back; what came of it?',
    },
    'ask.quick.reason.busy_now': {
        'fa': 'درگیر بودم',
        'ar': 'كنت مشغولا',
        'en': 'I was busy',
    },
    'ask.quick.reason.rest_time': {
        'fa': 'وقت استراحتم بود',
        'ar': 'كان وقت الراحة',
        'en': 'It was my rest time',
    },
    'ask.quick.reason.not_in_mood': {
        'fa': 'حوصله نداشتم',
        'ar': 'قلة رغبة',
        'en': 'I was not in the mood',
    },
    'ask.quick.reason.other': {
        'fa': 'دلیل دیگری دارم',
        'ar': 'لدي سبب آخر',
        'en': 'I have another reason',
    },
    'ask.quick.unanswered.done': {
        'fa': 'انجام دادم',
        'ar': 'تم',
        'en': 'I did it',
    },
    'ask.quick.unanswered.not_done': {
        'fa': 'نشد',
        'ar': 'لم أستطع',
        'en': "I couldn't",
    },
    # R-134 F1 (D-648/D-651): anatomy of the musculoskeletal regions (i8/anatomy.py) + the red-flag lines of the msk care journey (care_journey/msk_guard.py)
    'anatomy.region.knee': {'fa': 'زانو', 'ar': 'الركبة', 'en': 'Knee'},
    'anatomy.region.low_back': {'fa': 'کمر', 'ar': 'أسفل الظهر', 'en': 'Lower back'},
    'anatomy.region.neck': {'fa': 'گردن', 'ar': 'الرقبة', 'en': 'Neck'},
    'anatomy.region.shoulder': {'fa': 'شانه', 'ar': 'الكتف', 'en': 'Shoulder'},
    'anatomy.overview.knee': {
        'fa': 'زانو بزرگ‌ترین مفصل بدن است و مثل لولا کار می‌کند: ران، ساق و کشکک را به هم وصل می‌کند و رباط‌ها و منیسک‌ها آن را پایدار و ضربه‌گیر نگه می‌دارند.',
        'ar': 'الركبة أكبر مفصل في الجسم وتعمل مثل المفصلة: تربط الفخذ والساق والرضفة، وتبقيها الأربطة والغضاريف الهلالية ثابتة وماصة للصدمات.',
        'en': "The knee is the body's largest joint and works like a hinge: it joins the thigh, the shin and the kneecap, and its ligaments and menisci keep it stable and cushioned.",
    },
    'anatomy.overview.low_back': {
        'fa': 'کمر پنج مهرهٔ بزرگ دارد که روی استخوان خاجی نشسته‌اند؛ دیسک‌های بین مهره‌ها ضربه‌گیرند و عضلات عمقی و شکمی تنه را پایدار نگه می‌دارند.',
        'ar': 'في أسفل الظهر خمس فقرات كبيرة تستند إلى العجز؛ والأقراص بين الفقرات تمتص الصدمات، والعضلات العميقة وعضلات البطن تثبّت الجذع.',
        'en': 'The lower back has five large vertebrae resting on the sacrum; the discs between them absorb shock, and the deep and abdominal muscles keep the trunk steady.',
    },
    'anatomy.overview.neck': {
        'fa': 'گردن هفت مهرهٔ سبک دارد که سر را نگه می‌دارند و در همهٔ جهت‌ها می‌چرخانند؛ دیسک‌ها بین مهره‌ها هستند و عضلات عمقی جلو و پشت گردن آن را پایدار می‌کنند.',
        'ar': 'في الرقبة سبع فقرات خفيفة تحمل الرأس وتحركه في كل الاتجاهات؛ بينها أقراص، وتثبّتها عضلات عميقة في الأمام والخلف.',
        'en': 'The neck has seven light vertebrae that carry the head and turn it in every direction; discs sit between them and deep muscles at the front and back keep it steady.',
    },
    'anatomy.overview.shoulder': {
        'fa': 'شانه متحرک‌ترین مفصل بدن است: سر استخوان بازو در کاسهٔ کم‌عمق کتف می‌نشیند و عضلات روتاتور کاف آن را مهار می‌کنند، پس پایداری شانه به عضلات وابسته است.',
        'ar': 'الكتف أكثر مفاصل الجسم حركة: رأس عظم العضد يستقر في تجويف ضحل من لوح الكتف وتثبّته عضلات الكفة المدورة، لذلك يعتمد ثباته على العضلات.',
        'en': 'The shoulder is the most mobile joint of the body: the head of the upper arm bone sits in a shallow socket of the shoulder blade and the rotator cuff holds it, so its stability depends on muscles.',
    },
    'anatomy.kind.bones': {'fa': 'استخوان‌ها: {items}.', 'ar': 'العظام: {items}.', 'en': 'Bones: {items}.'},
    'anatomy.kind.joints': {'fa': 'مفصل‌ها: {items}.', 'ar': 'المفاصل: {items}.', 'en': 'Joints: {items}.'},
    'anatomy.kind.soft': {
        'fa': 'بافت‌های نرم (رباط، غضروف، دیسک): {items}.',
        'ar': 'الأنسجة الرخوة (أربطة وغضاريف وأقراص): {items}.',
        'en': 'Soft tissues (ligaments, cartilage, discs): {items}.',
    },
    'anatomy.kind.muscles': {'fa': 'عضله‌ها: {items}.', 'ar': 'العضلات: {items}.', 'en': 'Muscles: {items}.'},
    'anatomy.structure.femur': {'fa': 'استخوان ران', 'ar': 'عظم الفخذ', 'en': 'thigh bone (femur)'},
    'anatomy.structure.tibia': {'fa': 'استخوان درشت‌نی', 'ar': 'عظم الظنبوب', 'en': 'shin bone (tibia)'},
    'anatomy.structure.patella': {'fa': 'کشکک زانو', 'ar': 'الرضفة', 'en': 'kneecap (patella)'},
    'anatomy.structure.fibula': {'fa': 'استخوان نازک‌نی', 'ar': 'عظم الشظية', 'en': 'calf bone (fibula)'},
    'anatomy.structure.tibiofemoral_joint': {
        'fa': 'مفصل اصلی زانو (بین ران و ساق)', 'ar': 'المفصل الرئيسي للركبة (بين الفخذ والساق)', 'en': 'main knee joint (thigh to shin)',
    },
    'anatomy.structure.patellofemoral_joint': {
        'fa': 'مفصل کشکک با ران', 'ar': 'مفصل الرضفة مع الفخذ', 'en': 'kneecap joint (kneecap to thigh bone)',
    },
    'anatomy.structure.acl': {'fa': 'رباط صلیبی قدامی', 'ar': 'الرباط الصليبي الأمامي', 'en': 'front cruciate ligament (ACL)'},
    'anatomy.structure.pcl': {'fa': 'رباط صلیبی خلفی', 'ar': 'الرباط الصليبي الخلفي', 'en': 'back cruciate ligament (PCL)'},
    'anatomy.structure.mcl': {'fa': 'رباط جانبی داخلی', 'ar': 'الرباط الجانبي الإنسي', 'en': 'inner side ligament (MCL)'},
    'anatomy.structure.lcl': {'fa': 'رباط جانبی خارجی', 'ar': 'الرباط الجانبي الوحشي', 'en': 'outer side ligament (LCL)'},
    'anatomy.structure.meniscus': {
        'fa': 'منیسک (غضروف ضربه‌گیر)', 'ar': 'الغضروف الهلالي (ماص للصدمات)', 'en': 'meniscus (shock-absorbing cartilage)',
    },
    'anatomy.structure.lumbar_vertebrae': {
        'fa': 'مهره‌های کمر (پنج مهرهٔ کمری)', 'ar': 'الفقرات القطنية (خمس فقرات)', 'en': 'lower back vertebrae (five lumbar bones)',
    },
    'anatomy.structure.sacrum': {'fa': 'استخوان خاجی (پایهٔ ستون فقرات)', 'ar': 'العجز (قاعدة العمود الفقري)', 'en': 'sacrum (base of the spine)'},
    'anatomy.structure.facet_joints': {
        'fa': 'مفصل‌های کوچک بین مهره‌ها', 'ar': 'المفاصل الصغيرة بين الفقرات', 'en': 'small joints between the vertebrae',
    },
    'anatomy.structure.intervertebral_disc': {
        'fa': 'دیسک بین مهره‌ها (بالشتک ضربه‌گیر)', 'ar': 'القرص بين الفقرات (وسادة ماصة للصدمات)', 'en': 'spinal discs (shock-absorbing cushions)',
    },
    'anatomy.structure.erector_spinae': {
        'fa': 'عضلات راست‌کنندهٔ ستون فقرات', 'ar': 'العضلات الناصبة للعمود الفقري', 'en': 'spine-extending muscles (erector spinae)',
    },
    'anatomy.structure.multifidus': {
        'fa': 'عضلات عمقی و کوچک مهره‌ها (مولتی‌فیدوس)', 'ar': 'العضلات العميقة الصغيرة المثبتة للفقرات', 'en': 'small deep spine stabilisers (multifidus)',
    },
    'anatomy.structure.cervical_vertebrae': {
        'fa': 'مهره‌های گردن (هفت مهرهٔ گردنی)', 'ar': 'الفقرات العنقية (سبع فقرات)', 'en': 'neck vertebrae (seven cervical bones)',
    },
    'anatomy.structure.upper_trapezius': {
        'fa': 'عضلهٔ ذوزنقه‌ای بالایی (بالای شانه و گردن)', 'ar': 'العضلة شبه المنحرفة العلوية', 'en': 'upper trapezius (top of shoulder and neck)',
    },
    'anatomy.structure.sternocleidomastoid': {
        'fa': 'عضلهٔ کناری گردن (جناغی‌چنبری‌پستانی)', 'ar': 'العضلة القصية الترقوية الخشائية (جانب الرقبة)', 'en': 'side neck muscle (sternocleidomastoid)',
    },
    'anatomy.structure.deep_neck_flexors': {
        'fa': 'عضلات عمقی جلوی گردن', 'ar': 'العضلات العميقة في مقدمة الرقبة', 'en': 'deep front neck muscles',
    },
    'anatomy.structure.humerus': {'fa': 'استخوان بازو', 'ar': 'عظم العضد', 'en': 'upper arm bone (humerus)'},
    'anatomy.structure.scapula': {'fa': 'کتف (استخوان تیغهٔ پشت)', 'ar': 'لوح الكتف', 'en': 'shoulder blade (scapula)'},
    'anatomy.structure.clavicle': {'fa': 'ترقوه', 'ar': 'الترقوة', 'en': 'collarbone (clavicle)'},
    'anatomy.structure.glenohumeral_joint': {
        'fa': 'مفصل اصلی شانه (کاسه و گوی)', 'ar': 'مفصل الكتف الرئيسي (الكرة والتجويف)', 'en': 'main shoulder joint (ball and socket)',
    },
    'anatomy.structure.ac_joint': {
        'fa': 'مفصل بالای شانه (آکرومیوکلاویکولار)', 'ar': 'المفصل الأخرمي الترقوي (أعلى الكتف)', 'en': 'top-of-shoulder joint (AC joint)',
    },
    'anatomy.structure.rotator_cuff': {
        'fa': 'روتاتور کاف (چهار عضله و تاندونی که شانه را مهار می‌کنند)',
        'ar': 'الكفة المدورة (أربع عضلات وأوتار تثبّت الكتف)',
        'en': 'rotator cuff (four muscles and tendons that steady the shoulder)',
    },
    'anatomy.structure.deltoid': {'fa': 'عضلهٔ دلتوئید (گرد شانه)', 'ar': 'العضلة الدالية (حول الكتف)', 'en': 'deltoid (the round shoulder muscle)'},
    'anatomy.note.growth_plates': {
        'fa': 'در کودکی و نوجوانی صفحه‌های رشد استخوان هنوز باز هستند؛ هر درد یا ضربه نزدیک مفصل را باید پزشک ببیند.',
        'ar': 'في الطفولة والمراهقة تكون صفائح النمو في العظام مفتوحة، لذلك يجب أن يفحص الطبيب أي ألم أو ضربة قرب المفصل.',
        'en': "In childhood and the teen years the growth plates of the bones are still open, so any pain or blow near a joint needs a doctor's look.",
    },
    'anatomy.note.female_alignment': {
        'fa': 'در بدن زنان لگن پهن‌تر است و زانو کمی بیشتر به داخل متمایل می‌شود؛ تقویت عضلات باسن و پشت ران خطر آسیب رباط زانو را کم می‌کند.',
        'ar': 'في جسم المرأة يكون الحوض أعرض وتميل الركبة قليلاً إلى الداخل؛ وتقوية عضلات الأرداف وخلف الفخذ تقلل خطر إصابة أربطة الركبة.',
        'en': 'In women the pelvis is wider and the knees tilt slightly inward; strengthening the hips and the back of the thighs lowers the risk of knee-ligament injury.',
    },
    'anatomy.note.peak_bone': {
        'fa': 'در جوانی استخوان‌ها به بیشترین تراکم خود می‌رسند؛ ورزش با تحمل وزن در این سن ذخیرهٔ استخوانی سال‌های بعد را می‌سازد.',
        'ar': 'في سن الشباب تصل العظام إلى أعلى كثافة لها؛ والتمارين التي تحمّل الجسم وزنه في هذا السن تبني مخزون العظام للسنوات اللاحقة.',
        'en': 'Bones reach their peak density in young adulthood; weight-bearing exercise at this age builds the bone reserve for later years.',
    },
    'anatomy.note.cartilage_wear': {
        'fa': 'با بالا رفتن سن غضروف‌ها و دیسک‌ها آب بیشتری از دست می‌دهند و نازک‌تر می‌شوند؛ حرکت منظم و کم‌فشار آن‌ها را سالم‌تر نگه می‌دارد.',
        'ar': 'مع التقدم في العمر تفقد الغضاريف والأقراص جزءاً من مائها وتصبح أرق؛ والحركة المنتظمة قليلة الضغط تبقيها أسلم.',
        'en': 'With age cartilage and discs lose water and thin out; regular low-impact movement keeps them healthier.',
    },
    'anatomy.note.menopause_bone': {
        'fa': 'بعد از یائسگی افت هورمون استروژن تراکم استخوان را سریع‌تر کم می‌کند؛ ورزش با تحمل وزن و بررسی تراکم استخوان با پزشک مهم است.',
        'ar': 'بعد انقطاع الطمث يؤدي انخفاض هرمون الإستروجين إلى فقدان أسرع لكثافة العظام؛ ومن المهم ممارسة التمارين الحاملة للوزن وفحص كثافة العظام عند الطبيب.',
        'en': 'After menopause the drop in oestrogen thins the bones faster; weight-bearing exercise and a bone-density check with the doctor matter.',
    },
    'anatomy.note.muscle_loss_balance': {
        'fa': 'در سالمندی توده و قدرت عضله کم می‌شود و تعادل ضعیف‌تر می‌گردد؛ تقویت پاها و تمرین تعادل مهم‌ترین مراقبت است.',
        'ar': 'في الشيخوخة تقل كتلة العضلات وقوتها ويضعف التوازن؛ وتقوية الساقين وتمارين التوازن أهم أنواع الرعاية.',
        'en': 'In older age muscle mass and strength fall and balance weakens; strengthening the legs and practising balance is the most important care.',
    },
    'journey.care.redflag.msk.urgent': {
        'fa': 'این نشانه‌ای است که نباید صبر کنی: همین حالا به اورژانس برو یا با ۱۱۵ تماس بگیر. تا رسیدن کمک آن قسمت را حرکت نده و رویش فشار نیاور.',
        'ar': 'هذه علامة لا تحتمل الانتظار: اذهب الآن إلى الطوارئ أو اتصل بالإسعاف (115). لا تحرّك المكان ولا تضغط عليه حتى تصل المساعدة.',
        'en': 'This is a sign you must not wait on: go to the emergency room now or call 115. Do not move the area or put weight on it until help arrives.',
    },
    'journey.care.redflag.msk.soon': {
        'fa': 'این نشانه یعنی باید امروز دیده شوی: امروز یا حداکثر تا فردا به پزشک یا مرکز درمانی برو و منتظر خوب شدن خودبه‌خودی نمان. اگر تب بالاتر رفت یا درد شدیدتر شد، به اورژانس برو.',
        'ar': 'هذه العلامة تعني أنك تحتاج إلى فحص اليوم: راجع طبيباً أو مركزاً طبياً اليوم أو غداً على الأكثر ولا تنتظر زوال الأعراض من تلقاء نفسها. وإذا ارتفعت الحرارة أو اشتد الألم فاذهب إلى الطوارئ.',
        'en': 'This sign means you need to be seen today: go to a doctor or a medical centre today or tomorrow at the latest and do not wait for it to pass on its own. If the fever rises or the pain gets worse, go to the emergency room.',
    },
    'plans.limit.free': {
        'fa': 'سهمیهٔ امروزت تمام شد؛ پلن کاری خودت را ارتقا بده یا یک روز صبر کن.',
        'ar': 'يرجى ترقية خطتك أو الانتظار يومًا واحدًا.',
        'en': 'Please upgrade your plan or wait one day.',
    },
    'plans.limit.plus': {
        'fa': 'سهمیهٔ امروز پلن پلاس تمام شد؛ می‌توانی به پلن پرو بروی یا یک روز صبر کنی.',
        'ar': 'انتهت حصة اليوم في خطة بلس؛ يمكنك الانتقال إلى خطة برو أو الانتظار يومًا واحدًا.',
        'en': 'The Plus allowance for today is used up; you can move to Pro or wait one day.',
    },
    'plans.limit.fair_use': {
        'fa': 'امروز سهمیهٔ استفادهٔ منصفانه تمام شد؛ فردا ادامه می‌دهیم.',
        'ar': 'انتهت حصة الاستخدام العادل لهذا اليوم؛ نواصل غدًا.',
        'en': 'The fair-use allowance for today is used up; we continue tomorrow.',
    },
    'plans.limit.cta.upgrade': {
        'fa': 'ارتقای پلن',
        'ar': 'ترقية الخطة',
        'en': 'Upgrade plan',
    },
    'plans.limit.cta.later': {
        'fa': 'بعداً',
        'ar': 'لاحقًا',
        'en': 'Maybe later',
    },
    'programme.manage.deleted': {
        'fa': 'برنامهٔ «{title}» را پاک کردم و یادآورهایش هم متوقف شد؛ سابقه‌اش در حافظه می‌ماند. اگر پشیمان شدی بگو «برگردانش» تا همین برنامه را برگردانم.',
        'ar': 'حذفت برنامج «{title}» وتوقفت تذكيراته؛ وسجله يبقى في الذاكرة. إن غيّرت رأيك قل «أعده» وأعيده لك.',
        'en': 'I deleted the programme "{title}" and stopped its reminders; its history stays in memory. If you change your mind, say "bring it back" and I will restore it.',
    },
    'programme.manage.which': {
        'fa': 'کدام برنامه را می‌گویی؟\n{names}\nشمارهٔ آن یا نامش را بگو.',
        'ar': 'أي برنامج تقصد؟\n{names}\nقل رقمه أو اسمه.',
        'en': 'Which programme do you mean?\n{names}\nTell me its number or its name.',
    },
    'programme.manage.none': {
        'fa': 'فعلاً برنامه‌ای در حافظه‌ام نیست که روی آن کاری بکنم؛ بگو تا با هم یکی بسازیم.',
        'ar': 'لا يوجد حاليًا برنامج في ذاكرتي لأعمل عليه؛ قل لي ونبني واحدًا معًا.',
        'en': 'There is no programme in my memory to work on right now; tell me and we will build one together.',
    },
    'programme.manage.renamed': {
        'fa': 'اسم برنامه را به «{title}» تغییر دادم.',
        'ar': 'غيّرت اسم البرنامج إلى «{title}».',
        'en': 'I renamed the programme to "{title}".',
    },
    'programme.manage.rename.ask': {
        'fa': 'اسم تازهٔ برنامهٔ «{title}» چه باشد؟',
        'ar': 'ما الاسم الجديد لبرنامج «{title}»؟',
        'en': 'What should the new name of "{title}" be?',
    },
    'programme.manage.rename.taken': {
        'fa': 'برنامهٔ دیگری به نام «{title}» داری؛ یک اسم دیگر انتخاب کنیم؟',
        'ar': 'لديك برنامج آخر باسم «{title}»؛ نختار اسمًا آخر؟',
        'en': 'You already have a programme called "{title}"; shall we pick another name?',
    },
    'programme.manage.paused': {
        'fa': 'برنامهٔ «{title}» را متوقف کردم و یادآورهایش خاموش شد. هر وقت خواستی بگو «برنامه را ادامه بده».',
        'ar': 'أوقفت برنامج «{title}» وأطفأت تذكيراته. قل «استأنف البرنامج» متى أردت.',
        'en': 'I paused the programme "{title}" and turned its reminders off. Say "resume the programme" whenever you want it back.',
    },
    'programme.manage.resumed': {
        'fa': 'برنامهٔ «{title}» دوباره فعال شد و یادآورهایش برگشت.',
        'ar': 'عاد برنامج «{title}» إلى العمل وعادت تذكيراته.',
        'en': 'The programme "{title}" is active again and its reminders are back.',
    },
    'programme.manage.restored': {
        'fa': 'برنامهٔ «{title}» را برگرداندم؛ همان‌طور که بود، با سابقه‌اش.',
        'ar': 'أعدت برنامج «{title}» كما كان مع سجله.',
        'en': 'I brought the programme "{title}" back as it was, with its history.',
    },
    'programme.manage.restore.none': {
        'fa': 'برنامهٔ پاک‌شده‌ای که بتوانم برگردانم پیدا نکردم.',
        'ar': 'لم أجد برنامجًا محذوفًا يمكنني إعادته.',
        'en': 'I did not find a deleted programme that I can bring back.',
    },
    'programme.manage.edit.ask': {
        'fa': 'در برنامهٔ «{title}» چه چیزی را عوض کنیم؟ مثلاً ساعت، روزها، اسم، یا خود حرکت‌ها و وعده‌ها.',
        'ar': 'ماذا نغيّر في برنامج «{title}»؟ مثلًا الساعة أو الأيام أو الاسم أو التمارين والوجبات نفسها.',
        'en': 'What shall we change in "{title}"? For example the time, the days, the name, or the moves and meals themselves.',
    },
    'programme.manage.time.changed': {
        'fa': 'ساعت برنامهٔ «{title}» را به {time} تغییر دادم و یادآورها را هم هماهنگ کردم.',
        'ar': 'غيّرت ساعة برنامج «{title}» إلى {time} ونسّقت التذكيرات.',
        'en': 'I moved the programme "{title}" to {time} and aligned its reminders.',
    },
    'programme.manage.days.changed': {
        'fa': 'روزهای برنامهٔ «{title}» را {days} کردم و یادآورها را هماهنگ کردم.',
        'ar': 'جعلت أيام برنامج «{title}»: {days}، ونسّقت التذكيرات.',
        'en': 'I set the days of "{title}" to {days} and aligned its reminders.',
    },
    'programme.manage.time.which': {
        'fa': 'این برنامه چند ساعت مختلف دارد؛ بگو کدام وعده یا کدام ساعت را عوض کنیم، مثلاً «ساعت صبحانه را ۸ کن».',
        'ar': 'لهذا البرنامج عدة أوقات؛ قل أي وجبة أو أي ساعة نغيّر، مثلًا «اجعل الفطور الساعة 8».',
        'en': 'This programme has several times; tell me which meal or which time to change, for example "move breakfast to 8".',
    },
    'programme.manage.rebuild': {
        'fa': 'برای عوض‌کردن خود حرکت‌ها یا وعده‌ها، برنامه را با هم از نو می‌چینیم؛ برنامهٔ فعلی تا وقتی تازه آماده نشده سر جایش می‌ماند و بعد جایش را می‌گیرد.',
        'ar': 'لتغيير التمارين أو الوجبات نفسها نرتّب البرنامج من جديد معًا؛ يبقى الحالي إلى أن يجهز الجديد ثم يحلّ محله.',
        'en': 'To change the moves or meals themselves we build the programme again together; the current one stays until the new one is ready and then it takes its place.',
    },
    'programme.manage.not_done': {
        'fa': 'برای پاک کردن یا عوض کردن برنامه همین جا بگو «برنامه را پاک کن» یا «اسم برنامه را عوض کن»؛ هر کدام را بخواهی انجام می‌دهم.',
        'ar': 'لحذف البرنامج أو تغييره قل هنا «احذف البرنامج» أو «غيّر اسم البرنامج»؛ وأنفّذ ما تريده.',
        'en': 'To delete or change a programme just tell me here, for example "delete the programme" or "rename the programme"; I will do whichever you want.',
    },
    'programme.manage.failed': {
        'fa': 'الان نتوانستم این تغییر را ذخیره کنم؛ چند لحظهٔ دیگر دوباره بگو.',
        'ar': 'لم أستطع حفظ هذا التغيير في البرنامج الآن؛ قل لي مرة أخرى بعد قليل.',
        'en': 'I could not save that change to the programme just now; tell me again in a moment.',
    },
    'programme.manage.weekdays': {
        'fa': 'دوشنبه|سه‌شنبه|چهارشنبه|پنجشنبه|جمعه|شنبه|یکشنبه',
        'ar': 'الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد',
        'en': 'Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday',
    },
    'report.section.programme_history': {
        'fa': 'سابقهٔ کامل انجام برنامه',
        'ar': 'السجل الكامل لتنفيذ البرنامج',
        'en': 'Full history of the programme',
    },
    'report.history.summary': {
        'fa': 'از {first} تا {last}: {done} نوبت انجام شده، {skipped} نوبت با دلیل انجام نشده و {missed} نوبت بدون ثبت مانده است.',
        'ar': 'من {first} إلى {last}: أُنجزت {done} حصة، وتعذّرت {skipped} حصة مع ذكر السبب، وبقيت {missed} حصة دون تسجيل.',
        'en': 'From {first} to {last}: {done} session(s) done, {skipped} not done with a reason, and {missed} left unrecorded.',
    },
    'report.history.line': {
        'fa': '{day}: {entries}.',
        'ar': '{day}: {entries}.',
        'en': '{day}: {entries}.',
    },
    'report.history.entry.done': {
        'fa': '{name}{detail}: انجام شد',
        'ar': '{name}{detail}: أُنجز',
        'en': '{name}{detail}: done',
    },
    'report.history.entry.skipped': {
        'fa': '{name}: انجام نشد ({reason})',
        'ar': '{name}: لم يُنجز ({reason})',
        'en': '{name}: not done ({reason})',
    },
    'report.history.entry.missed': {
        'fa': '{name}: ثبت نشده',
        'ar': '{name}: غير مسجَّل',
        'en': '{name}: not recorded',
    },
    'report.history.entry.today': {
        'fa': '{name}: امروز، هنوز ثبت نشده',
        'ar': '{name}: اليوم، لم يُسجَّل بعد',
        'en': '{name}: today, not recorded yet',
    },
    'report.history.detail.both': {
        'fa': ' ({minutes} دقیقه، حدود {kcal} کیلوکالری)',
        'ar': ' ({minutes} دقيقة، حوالي {kcal} سعرة حرارية)',
        'en': ' ({minutes} min, about {kcal} kcal)',
    },
    'report.history.detail.minutes': {
        'fa': ' ({minutes} دقیقه)',
        'ar': ' ({minutes} دقيقة)',
        'en': ' ({minutes} min)',
    },
    'report.history.detail.kcal': {
        'fa': ' (حدود {kcal} کیلوکالری)',
        'ar': ' (حوالي {kcal} سعرة حرارية)',
        'en': ' (about {kcal} kcal)',
    },
    'report.history.reason.no_time': {
        'fa': 'نداشتن وقت',
        'ar': 'ضيق الوقت',
        'en': 'no time',
    },
    'report.history.reason.tired': {
        'fa': 'خستگی',
        'ar': 'التعب',
        'en': 'tiredness',
    },
    'report.history.reason.pain': {
        'fa': 'درد',
        'ar': 'الألم',
        'en': 'pain',
    },
    'report.history.reason.too_hard': {
        'fa': 'سختی حرکت',
        'ar': 'صعوبة الحركة',
        'en': 'the move was too hard',
    },
    'report.history.reason.other': {
        'fa': 'دلیل دیگر',
        'ar': 'سبب آخر',
        'en': 'another reason',
    },
    # R-170 (Javad 2026-12-10): conversation economy - related questions of ONE topic are asked as ONE question; the open ones only.
    'today.energy.ask.body': {
        'fa': 'برای اینکه کالری‌ات را دقیق حساب کنم، {items} خودت را با هم بگو؛ مثلاً {example}.',
        'ar': 'لأحسب سعراتك بدقة، أخبرني {items} معًا؛ مثلًا {example}.',
        'en': 'To work out your calories accurately, tell me {items} together, for example {example}.',
    },
    'today.energy.body.item.sex': {'fa': 'جنسیت', 'ar': 'جنسك', 'en': 'your sex'},
    'today.energy.body.item.age': {'fa': 'سن', 'ar': 'عمرك', 'en': 'your age'},
    'today.energy.body.item.height': {'fa': 'قد', 'ar': 'طولك', 'en': 'your height'},
    'today.energy.body.item.weight': {'fa': 'وزن', 'ar': 'وزنك', 'en': 'your weight'},
    'today.energy.body.example.sex': {'fa': 'مرد', 'ar': 'ذكر', 'en': 'male'},
    'today.energy.body.example.age': {'fa': '۴۰ ساله', 'ar': '40 سنة', 'en': '40 years old'},
    'today.energy.body.example.height': {'fa': '۱۸۳ سانتی‌متر', 'ar': '183 سم', 'en': '183 cm'},
    'today.energy.body.example.weight': {'fa': '۹۵ کیلو', 'ar': '95 كغ', 'en': '95 kg'},
    'today.energy.recorded.many': {
        'fa': 'ثبت کردم: {facts}؛ اگر جایی اشتباه است بگو تا اصلاح کنم.',
        'ar': 'سجّلت: {facts}؛ إن كان هناك خطأ قل لي لأصحّحه.',
        'en': 'Noted: {facts}; if anything is wrong, tell me and I will fix it.',
    },
    'today.energy.fact.age': {'fa': '{value} ساله هستی', 'ar': 'عمرك {value} سنة', 'en': 'you are {value} years old'},
    'today.energy.fact.height': {'fa': 'قدت {value} سانتی‌متر است', 'ar': 'طولك {value} سم', 'en': 'you are {value} cm tall'},
    'today.energy.fact.weight': {'fa': 'وزنت {value} کیلوگرم است', 'ar': 'وزنك {value} كغ', 'en': 'you weigh {value} kg'},
    'today.energy.ask.weight_again': {
        'fa': 'آخرین وزنی که به من گفتی {kg} کیلوگرم بود ({days} روز پیش)؛ الان چند کیلو هستی؟',
        'ar': 'آخر وزن أخبرتني به كان {kg} كغ (قبل {days} يومًا)؛ كم وزنك الآن؟',
        'en': 'The last weight you told me was {kg} kg ({days} days ago); how much do you weigh now?',
    },
    'programme.ix.core': {
        'fa': 'برای ساختن برنامه‌ات، {items} را با هم بگو؛ مثلاً {example}.{hint}',
        'ar': 'لأبني برنامجك، أخبرني {items} معًا؛ مثلًا {example}.{hint}',
        'en': 'To build your programme, tell me {items} together, for example {example}.{hint}',
    },
    'programme.ix.core.item.days': {'fa': 'چند روز در هفته', 'ar': 'كم يومًا في الأسبوع', 'en': 'how many days a week'},
    'programme.ix.core.item.minutes': {'fa': 'هر جلسه چند دقیقه', 'ar': 'كم دقيقة في كل جلسة', 'en': 'how many minutes a session'},
    'programme.ix.core.item.time': {'fa': 'چه ساعتی', 'ar': 'في أي ساعة', 'en': 'at what time'},
    'programme.ix.core.item.limit': {'fa': 'درد یا محدودیت', 'ar': 'الألم أو القيود', 'en': 'any pain or limit'},
    'programme.ix.core.example.days': {'fa': '۵ روز در هفته', 'ar': '5 أيام في الأسبوع', 'en': '5 days a week'},
    'programme.ix.core.example.minutes': {'fa': '۳۰ دقیقه', 'ar': '30 دقيقة', 'en': '30 minutes'},
    'programme.ix.core.example.time': {'fa': 'ساعت ۷ صبح', 'ar': 'السابعة صباحًا', 'en': '7 in the morning'},
    'programme.ix.core.example.limit': {'fa': 'دردی ندارم', 'ar': 'لا ألم لدي', 'en': 'no pain'},
    'programme.ix.core.limit_hint': {
        'fa': ' اگر درد یا محدودیتی نیست، بگو ندارم.',
        'ar': ' إن لم يكن هناك ألم أو قيد فقل لا يوجد.',
        'en': ' If there is no pain or limit, say so.',
    },
    'programme.ix.foodlimits': {
        'fa': 'حساسیت غذایی یا غذایی که دوست نداری یا نمی‌توانی بخوری هست؟ اگر نیست بگو ندارم.',
        'ar': 'هل لديك حساسية غذائية أو طعام لا تحبه أو لا تستطيع تناوله؟ إن لم يكن قل لا يوجد.',
        'en': 'Do you have any food allergy, or any food you dislike or cannot eat? If there is none, say so.',
    },
    'programme.ix.complaint': {
        'fa': 'ببخش، حق با توست؛ از این به بعد فقط چیزی را می‌پرسم که از تو ندارم.',
        'ar': 'عذرًا، معك حق؛ سأسأل من الآن فقط عمّا لا أعرفه عنك.',
        'en': 'Sorry, you are right; from now on I will only ask what I do not already know.',
    },
    'programme.ix.known.previous': {
        'fa': 'از برنامهٔ قبلی‌ات می‌دانم: {facts}. همان را پایه می‌گیرم و دوباره نمی‌پرسم؛ اگر چیزی عوض شده بگو.',
        'ar': 'أعرف من برنامجك السابق: {facts}. سأعتمد عليه ولن أسأل مجددًا؛ إن تغيّر شيء فأخبرني.',
        'en': 'From your previous programme I know: {facts}. I will start from that and not ask again; tell me if anything changed.',
    },
    'programme.ix.previous.fact.minutes': {'fa': 'جلسه‌ها {value} دقیقه بود', 'ar': 'كانت الجلسة {value} دقيقة', 'en': 'sessions were {value} minutes'},
    'programme.ix.previous.fact.time': {'fa': 'ساعت {value}', 'ar': 'الساعة {value}', 'en': 'at {value}'},
    'programme.ix.previous.fact.days': {'fa': '{value} روز در هفته', 'ar': '{value} أيام في الأسبوع', 'en': '{value} days a week'},
    'programme.ix.previous.fact.gentle': {'fa': 'بعضی حرکت‌ها برایت سخت یا دردناک بود، پس ملایم‌تر می‌چینم', 'ar': 'كانت بعض الحركات صعبة أو مؤلمة لك، فسأجعلها ألطف', 'en': 'some moves were hard or painful for you, so I will keep it gentler'},
    'doc.test.hemoglobin': {'fa': 'پروتئینی در خون که اکسیژن را می‌رساند؛ پایین بودنش با خستگی و کم‌خونی ارتباط دارد.', 'ar': 'بروتين في الدم ينقل الأكسجين؛ انخفاضه مرتبط بالتعب وفقر الدم.', 'en': 'the blood protein that carries oxygen; low values relate to tiredness and anaemia.'},
    'doc.test.wbc': {'fa': 'شمار گلبول‌های سفید که با دفاع بدن در برابر عفونت و التهاب سروکار دارند.', 'ar': 'عدد كريات الدم البيضاء المسؤولة عن دفاع الجسم ضد العدوى والالتهاب.', 'en': 'the white blood cell count, the body\'s defence against infection and inflammation.'},
    'doc.test.platelet': {'fa': 'پلاکت‌ها که در لخته‌شدن خون نقش دارند.', 'ar': 'الصفائح الدموية التي تساعد على تخثر الدم.', 'en': 'the platelets that help blood clot.'},
    'doc.test.mcv': {'fa': 'اندازهٔ میانگین گلبول‌های قرمز که در تشخیص نوع کم‌خونی به پزشک کمک می‌کند.', 'ar': 'متوسط حجم كريات الدم الحمراء ويساعد الطبيب على معرفة نوع فقر الدم.', 'en': 'the average size of red blood cells, which helps a doctor tell the type of anaemia.'},
    'doc.test.fbs': {'fa': 'قند خون در حالت ناشتا.', 'ar': 'سكر الدم أثناء الصيام.', 'en': 'blood sugar after fasting.'},
    'doc.test.hba1c': {'fa': 'میانگین قند خون در حدود سه ماه گذشته.', 'ar': 'متوسط سكر الدم خلال الأشهر الثلاثة الماضية تقريبًا.', 'en': 'your average blood sugar over roughly the last three months.'},
    'doc.test.ldl': {'fa': 'کلسترول «بد» که با رسوب چربی در رگ‌ها ارتباط دارد.', 'ar': 'الكوليسترول «الضار» المرتبط بترسب الدهون في الأوعية.', 'en': 'the "bad" cholesterol linked to fat build-up in the arteries.'},
    'doc.test.hdl': {'fa': 'کلسترول «خوب» که از رگ‌ها محافظت می‌کند.', 'ar': 'الكوليسترول «النافع» الذي يحمي الأوعية.', 'en': 'the "good" cholesterol that protects the arteries.'},
    'doc.test.triglyceride': {'fa': 'نوعی چربی خون که با تغذیه، قند و وزن ارتباط دارد.', 'ar': 'نوع من دهون الدم يرتبط بالغذاء والسكر والوزن.', 'en': 'a blood fat related to food, sugar and weight.'},
    'doc.test.cholesterol': {'fa': 'مجموع کلسترول خون.', 'ar': 'مجموع كوليسترول الدم.', 'en': 'your total blood cholesterol.'},
    'doc.test.tsh': {'fa': 'هورمونی که کار غدهٔ تیروئید را تنظیم می‌کند.', 'ar': 'هرمون ينظّم عمل الغدة الدرقية.', 'en': 'the hormone that regulates the thyroid gland.'},
    'doc.test.t4': {'fa': 'هورمون اصلی تیروئید که سوخت‌وساز بدن را تنظیم می‌کند.', 'ar': 'الهرمون الرئيسي للغدة الدرقية الذي ينظّم الأيض.', 'en': 'the main thyroid hormone that sets the body\'s metabolism.'},
    'doc.test.vitd': {'fa': 'ویتامینی که برای جذب کلسیم و سلامت استخوان لازم است.', 'ar': 'فيتامين لازم لامتصاص الكالسيوم وصحة العظام.', 'en': 'the vitamin needed to absorb calcium and keep bones healthy.'},
    'doc.test.ferritin': {'fa': 'نشانگر ذخیرهٔ آهن بدن.', 'ar': 'مؤشر مخزون الحديد في الجسم.', 'en': 'a marker of the body\'s iron stores.'},
    'doc.test.b12': {'fa': 'ویتامینی برای سلامت اعصاب و ساخته‌شدن گلبول قرمز.', 'ar': 'فيتامين لصحة الأعصاب وتكوين كريات الدم الحمراء.', 'en': 'the vitamin for healthy nerves and red blood cells.'},
    'doc.test.calcium': {'fa': 'ماده‌ای معدنی برای استخوان، ماهیچه و اعصاب.', 'ar': 'معدن مهم للعظام والعضلات والأعصاب.', 'en': 'the mineral for bones, muscles and nerves.'},
    'doc.test.creatinine': {'fa': 'ماده‌ای که کلیه‌ها دفع می‌کنند و نشانگر کار کلیه است.', 'ar': 'مادة تطرحها الكلى وتدل على وظيفتها.', 'en': 'a waste product the kidneys clear, a marker of kidney function.'},
    'doc.test.urea': {'fa': 'ماده‌ای زائد که کلیه‌ها از خون جدا می‌کنند.', 'ar': 'مادة فضلات تفصلها الكلى عن الدم.', 'en': 'a waste product the kidneys remove from the blood.'},
    'doc.test.egfr': {'fa': 'برآوردی از توان صاف‌کردن خون توسط کلیه‌ها.', 'ar': 'تقدير لقدرة الكلى على تنقية الدم.', 'en': 'an estimate of how well the kidneys filter the blood.'},
    'doc.test.alt': {'fa': 'آنزیمی که با وضعیت سلول‌های کبد ارتباط دارد.', 'ar': 'إنزيم مرتبط بحالة خلايا الكبد.', 'en': 'an enzyme related to the state of liver cells.'},
    'doc.test.ast': {'fa': 'آنزیمی که در کبد و ماهیچه‌ها وجود دارد.', 'ar': 'إنزيم موجود في الكبد والعضلات.', 'en': 'an enzyme found in the liver and muscles.'},
    'doc.test.alp': {'fa': 'آنزیمی مربوط به کبد، مجاری صفراوی و استخوان.', 'ar': 'إنزيم مرتبط بالكبد والقنوات الصفراوية والعظام.', 'en': 'an enzyme related to the liver, bile ducts and bone.'},
    'doc.test.esr': {'fa': 'نشانگر عمومی التهاب در بدن.', 'ar': 'مؤشر عام للالتهاب في الجسم.', 'en': 'a general marker of inflammation.'},
    'doc.test.crp': {'fa': 'پروتئینی که هنگام التهاب در خون بالا می‌رود.', 'ar': 'بروتين يرتفع في الدم عند الالتهاب.', 'en': 'a protein that rises in the blood during inflammation.'},
    'doc.domain.blood': {'fa': 'شمارش خون', 'ar': 'تعداد الدم', 'en': 'blood count'},
    'doc.domain.sugar': {'fa': 'قند خون', 'ar': 'سكر الدم', 'en': 'blood sugar'},
    'doc.domain.lipids': {'fa': 'چربی خون', 'ar': 'دهون الدم', 'en': 'blood fats'},
    'doc.domain.thyroid': {'fa': 'تیروئید', 'ar': 'الغدة الدرقية', 'en': 'thyroid'},
    'doc.domain.vitamins': {'fa': 'ویتامین و املاح', 'ar': 'الفيتامينات والمعادن', 'en': 'vitamins and minerals'},
    'doc.domain.kidney': {'fa': 'کلیه', 'ar': 'الكلى', 'en': 'kidney'},
    'doc.domain.liver': {'fa': 'کبد', 'ar': 'الكبد', 'en': 'liver'},
    'doc.domain.inflammation': {'fa': 'التهاب', 'ar': 'الالتهاب', 'en': 'inflammation'},
    'doc.modality.mammography': {'fa': 'ماموگرافی', 'ar': 'تصوير الثدي الشعاعي (الماموغرام)', 'en': 'mammography'},
    'doc.modality.bone_density': {'fa': 'تراکم استخوان', 'ar': 'قياس كثافة العظام', 'en': 'bone density'},
    'doc.modality.sonography': {'fa': 'سونوگرافی', 'ar': 'الموجات فوق الصوتية', 'en': 'ultrasound'},
    'doc.modality.ecg': {'fa': 'نوار قلب', 'ar': 'تخطيط القلب', 'en': 'ECG'},
    'doc.modality.xray': {'fa': 'رادیوگرافی', 'ar': 'الأشعة السينية', 'en': 'X-ray'},
    'doc.modality.mri_ct': {'fa': 'MRI یا CT', 'ar': 'الرنين المغناطيسي أو المقطعي', 'en': 'MRI or CT'},
    'doc.modality.other': {'fa': 'تصویربرداری', 'ar': 'التصوير الطبي', 'en': 'imaging'},
    'doc.analysis.lab.flag_line_what': {'fa': '• {name}: {value} {unit} ({dir}) — {what}', 'ar': '• {name}: {value} {unit} ({dir}) — {what}', 'en': '• {name}: {value} {unit} ({dir}) — {what}'},
    'doc.analysis.lab.groups': {'fa': 'مورد خارج از محدوده در این گروه‌ها دیده می‌شود: {groups}.', 'ar': 'توجد قيم خارج النطاق في هذه المجموعات: {groups}.', 'en': 'Out-of-range values appear in these groups: {groups}.'},
    'doc.analysis.lab.see_doctor': {'fa': 'این نتیجه‌ها را در ویزیت بعدی همراه با علائم و سابقه‌ات با پزشک مرور کن؛ تفسیر نهایی با پزشک است و من آن‌ها را در پروندهٔ تو کنار هم نگه می‌دارم.', 'ar': 'راجع هذه النتائج مع طبيبك في الزيارة القادمة مع أعراضك وتاريخك؛ التفسير النهائي له وأنا أحتفظ بها في ملفك.', 'en': 'Review these results with your doctor at the next visit together with your symptoms and history; the final reading is theirs, and I keep them together in your file.'},
    'doc.analysis.img.head': {'fa': 'گزارش {modality} خوانده شد.', 'ar': 'قُرئ تقرير {modality}.', 'en': 'Your {modality} report was read.'},
    'doc.analysis.img.impression': {'fa': 'نتیجهٔ چاپ‌شده در گزارش: {impression}', 'ar': 'النتيجة المطبوعة في التقرير: {impression}', 'en': 'The conclusion printed in the report: {impression}'},
    'doc.analysis.img.saved': {'fa': 'این گزارش در پروندهٔ سلامتت ثبت شد.', 'ar': 'سُجّل هذا التقرير في ملفك الصحي.', 'en': 'This report is recorded in your health file.'},
    'doc.analysis.img.saved_pending': {'fa': 'اگر خواندنش درست است تأیید کن تا در پروندهٔ سلامتت ثبت شود.', 'ar': 'إن كانت القراءة صحيحة فأكّدها ليُسجَّل في ملفك الصحي.', 'en': 'If I read it correctly, confirm it and it is recorded in your health file.'},
    'doc.analysis.img.see_doctor': {'fa': 'برای تفسیر گزارش، آن را در ویزیت بعدی با پزشک مرور کن.', 'ar': 'لتفسير التقرير راجعه مع طبيبك في الزيارة القادمة.', 'en': 'For its interpretation, review the report with your doctor at the next visit.'},
    'doc.test.glucose': {'fa': 'قند خون در لحظهٔ نمونه‌گیری، بدون شرط ناشتا بودن.', 'ar': 'سكر الدم لحظة أخذ العينة دون اشتراط الصيام.', 'en': 'your blood sugar at the moment of the sample, not necessarily fasting.'},
    'doc.analysis.rx.line': {'fa': '• {name}{detail}', 'ar': '• {name}{detail}', 'en': '• {name}{detail}'},
    'doc.analysis.rx.duplicate': {'fa': '{name} در این نسخه بیش از یک بار آمده؛ از پزشک یا داروساز بپرس که این تکرار درست است.', 'ar': 'ورد {name} أكثر من مرة في هذه الوصفة؛ اسأل طبيبك أو الصيدلاني إن كان هذا التكرار صحيحًا.', 'en': '{name} appears more than once in this prescription; ask your doctor or pharmacist whether the repeat is right.'},
    'doc.analysis.rx.allergy': {'fa': '{name} با حساسیتی که به من گفته بودی ({allergy}) هم‌نام است؛ پیش از مصرف حتماً از پزشک یا داروساز بپرس.', 'ar': '{name} يحمل اسم الحساسية التي أخبرتني بها ({allergy})؛ اسأل طبيبك أو الصيدلاني قبل أي استعمال.', 'en': '{name} carries the name of the allergy you told me about ({allergy}); ask your doctor or pharmacist before taking it.'},
    'doc.analysis.rx.tracked': {'fa': '{names} از قبل در یادآورهای تو ثبت است.', 'ar': '{names} مسجّل أصلًا في تذكيراتك.', 'en': '{names} already has a reminder of yours.'},
    # R-171 W1: women's care for ages 40+ (menopause, bones, breast and cervical screening, pelvic floor). Deterministic, no drug or hormone advice.
    'womens.test.mammography': {'fa': 'ماموگرافی', 'ar': 'التصوير الشعاعي للثدي', 'en': 'mammography'},
    'womens.test.pap': {'fa': 'پاپ‌اسمیر', 'ar': 'مسحة عنق الرحم', 'en': 'pap smear'},
    'womens.test.bone_density': {'fa': 'سنجش تراکم استخوان', 'ar': 'قياس كثافة العظام', 'en': 'bone density test'},
    'womens.brief.menopause': {
        'fa': 'یائسگی معمولاً بین ۴۵ تا ۵۵ سالگی می‌رسد و چند سال پیش از آن، دورهٔ گذار با بی‌نظمی قاعدگی، گرگرفتگی، تعریق شبانه، بدخوابی و نوسان خلق شایع است. معمولاً این‌ها کمک می‌کند: ساعت خواب و بیداری ثابت، اتاق خنک‌تر در شب، لباس چندلایه، کمتر کردن کافئین و غذای تند در عصر، و پیاده‌روی یا تمرین قدرتی چند بار در هفته. اگر علائم زندگی‌ات را مختل کرده، متخصص زنان گزینه‌های درمان را با توجه به سابقهٔ تو انتخاب می‌کند. هر خونریزی تازه بعد از یک سال قطع قاعدگی را زود به پزشک بگو.',
        'ar': 'يأتي سن اليأس عادةً بين 45 و55 عامًا، وقبله بسنوات تكثر مرحلة الانتقال بعدم انتظام الدورة والهبات الساخنة والتعرق الليلي واضطراب النوم وتقلب المزاج. ما يفيد عادةً: مواعيد ثابتة للنوم والاستيقاظ، غرفة أبرد ليلًا، ملابس متعددة الطبقات، تقليل الكافيين والأطعمة الحارة مساءً، والمشي أو تمارين القوة عدة مرات أسبوعيًا. وإن أثّرت الأعراض في حياتك فطبيبة النساء تختار الخيارات العلاجية بحسب تاريخك. وأي نزيف جديد بعد سنة من انقطاع الدورة أخبري به الطبيب سريعًا.',
        'en': 'Menopause usually arrives between 45 and 55, and for some years before it a transition with irregular periods, hot flushes, night sweats, poor sleep and mood swings is common. These usually help: fixed sleep and wake times, a cooler room at night, layered clothes, less caffeine and spicy food in the evening, and walking or strength training several times a week. If the symptoms disrupt your life, a gynaecologist chooses the treatment options for your own history. Tell a doctor soon about any new bleeding a year after your periods stopped.'},
    'womens.brief.bone': {
        'fa': 'بعد از یائسگی، کم شدن استروژن سرعت از دست رفتن تراکم استخوان را بیشتر می‌کند. معمولاً این‌ها از استخوان محافظت می‌کند: راه رفتن و تمرین مقاومتی چند بار در هفته، پروتئین کافی، لبنیات یا منابع دیگر کلسیم در غذا، آفتاب معقول و دوری از سیگار. سنجش تراکم استخوان را پزشک معمولاً از حدود ۶۵ سالگی، و زودتر در صورت عامل خطر مثل شکستگی قبلی، مصرف طولانی کورتون یا سابقهٔ خانوادگی تجویز می‌کند. مکمل و مقدار آن را فقط پزشک تعیین می‌کند.',
        'ar': 'بعد انقطاع الطمث يؤدي انخفاض الإستروجين إلى تسارع فقدان كثافة العظام. ما يحمي العظام عادةً: المشي وتمارين المقاومة عدة مرات أسبوعيًا، وبروتين كافٍ، ومنتجات الألبان أو مصادر أخرى للكالسيوم في الطعام، وشمس معتدلة، وتجنب التدخين. ويصف الطبيب قياس كثافة العظام عادةً من نحو 65 عامًا، وأبكر عند وجود عامل خطر مثل كسر سابق أو استعمال طويل للكورتيزون أو تاريخ عائلي. والمكمل وجرعته من اختصاص الطبيب وحده.',
        'en': 'After menopause, falling oestrogen speeds up bone loss. These usually protect the bones: walking and resistance training several times a week, enough protein, dairy or other sources of calcium in your food, sensible sunshine and staying away from smoking. A doctor usually orders a bone density test from about 65, or earlier with a risk factor such as an earlier fracture, long cortisone use or family history. Supplements and their amounts are for the doctor alone to decide.'},
    'womens.brief.breast': {
        'fa': 'ماموگرافی معمولاً از ۴۰ تا ۷۴ سالگی هر یک تا دو سال انجام می‌شود؛ فاصلهٔ دقیق را پزشک با سابقهٔ خانوادگی تو تعیین می‌کند. ماهی یک بار نگاه و لمس آرام سینه‌ها کمک می‌کند تغییر تازه را زود ببینی: توده، فرورفتگی پوست، ترشح یا تغییر شکل نوک سینه. هر تغییر تازه را در همان هفته به پزشک نشان بده.',
        'ar': 'يُجرى التصوير الشعاعي للثدي عادةً بين 40 و74 عامًا كل سنة أو سنتين، ويحدد الطبيب الفاصل الدقيق بحسب تاريخك العائلي. والنظر إلى الثديين ولمسهما برفق مرة في الشهر يساعدك على ملاحظة أي تغير جديد مبكرًا: كتلة أو انخماص في الجلد أو إفراز أو تغير في شكل الحلمة. وأي تغير جديد أرِه للطبيب في الأسبوع نفسه.',
        'en': 'Mammography is usually done every one to two years between 40 and 74; your doctor sets the exact interval with your family history. Looking at and gently feeling your breasts once a month helps you notice a new change early: a lump, dimpled skin, discharge or a change in the nipple. Show any new change to a doctor within the same week.'},
    'womens.brief.cervical': {
        'fa': 'پاپ‌اسمیر، و در بسیاری از مراکز آزمایش HPV، تغییرات دهانهٔ رحم را زود نشان می‌دهد. تا حدود ۶۵ سالگی فاصلهٔ معمول سه سال است و نتیجهٔ قبلی و نظر پزشک آن را تعیین می‌کند. خونریزی بعد از رابطه یا میان دو قاعدگی را به پزشک بگو.',
        'ar': 'يكشف فحص مسحة عنق الرحم، وفي كثير من المراكز فحص فيروس الورم الحليمي، التغيرات في عنق الرحم مبكرًا. حتى نحو 65 عامًا يكون الفاصل المعتاد ثلاث سنوات، ويحدده الفحص السابق ورأي الطبيب. وأخبري الطبيب بأي نزيف بعد العلاقة أو بين دورتين.',
        'en': 'A pap smear, and in many centres an HPV test, shows changes of the cervix early. Up to about 65 the usual interval is three years, set by your last result and your doctor. Tell a doctor about bleeding after intercourse or between two periods.'},
    'womens.brief.pelvic': {
        'fa': 'نشت ادرار هنگام سرفه، خنده یا ورزش در میانسالی شایع است و معمولاً بهتر می‌شود. تمرین عضلات کف لگن این‌طور انجام می‌شود: عضله‌ای را که جلوی ادرار را می‌گیرد پنج ثانیه منقبض نگه دار، پنج ثانیه شل کن، ده بار پشت‌سرهم و سه بار در روز؛ شکم و باسن را سفت نکن. مایعات را در طول روز پخش کن و کافئین عصر را کم کن. اگر بعد از چند هفته تغییری نبود، یا با سوزش یا خون در ادرار همراه شد، نزد پزشک یا فیزیوتراپیست کف لگن برو.',
        'ar': 'تسرب البول عند السعال أو الضحك أو الرياضة شائع في منتصف العمر وغالبًا يتحسن. تُجرى تمارين عضلات قاع الحوض هكذا: شدّي العضلة التي توقف البول خمس ثوانٍ ثم أرخيها خمس ثوانٍ، عشر مرات متتالية وثلاث مرات يوميًا، دون شد البطن أو الأرداف. وزّعي السوائل على اليوم وقلّلي الكافيين مساءً. وإن لم يتغير شيء بعد أسابيع أو ظهر حرقان أو دم في البول فراجعي الطبيب أو أخصائية العلاج الطبيعي لقاع الحوض.',
        'en': 'Leaking urine when you cough, laugh or exercise is common in midlife and usually gets better. Pelvic floor training goes like this: tighten the muscle that stops the flow of urine for five seconds, relax for five seconds, ten times in a row, three times a day, without tensing your belly or buttocks. Spread your fluids across the day and cut caffeine in the evening. If nothing changes after a few weeks, or burning or blood in the urine appears, see a doctor or a pelvic floor physiotherapist.'},
    'womens.brief.overview': {
        'fa': 'برای زنان بالای ۴۰ سال معمولاً این پیگیری‌ها در برنامهٔ سلامت جا دارد: ماموگرافی، پاپ‌اسمیر، فشار خون و آزمایش قند و چربی خون، آزمایش تیروئید و شمارش خون در صورت خستگی یا کم‌خونی، و از حدود ۶۵ سالگی سنجش تراکم استخوان. فاصلهٔ دقیق هرکدام را پزشک با سابقهٔ تو تنظیم می‌کند.',
        'ar': 'للنساء فوق الأربعين تتسع خطة الصحة عادةً للمتابعات الآتية: التصوير الشعاعي للثدي، ومسحة عنق الرحم، وضغط الدم، وتحاليل السكر والدهون، وتحليل الغدة الدرقية وتعداد الدم عند التعب أو فقر الدم، وقياس كثافة العظام من نحو 65 عامًا. ويضبط الطبيب الفاصل الدقيق لكل منها بحسب تاريخك.',
        'en': 'For women over 40 the health plan usually has room for these checks: mammography, a pap smear, blood pressure, blood sugar and cholesterol tests, a thyroid test and a blood count when you feel tired or anaemic, and a bone density test from about 65. Your doctor sets the exact interval of each with your history.'},
    'womens.status.ok': {'fa': '{test}: آخرین بار حدود {year} بوده و هنوز به فاصلهٔ معمول بعدی نرسیده‌ای.', 'ar': '{test}: كان آخر مرة نحو {year} ولم تصلي بعد إلى الفاصل المعتاد التالي.', 'en': '{test}: last about {year}, and you have not reached the usual next interval yet.'},
    'womens.status.due': {'fa': '{test}: آخرین بار حدود {year} بوده و به فاصلهٔ معمول رسیده یا از آن گذشته است.', 'ar': '{test}: كان آخر مرة نحو {year} وقد بلغتِ الفاصل المعتاد أو تجاوزتِه.', 'en': '{test}: last about {year}, and you have reached or passed the usual interval.'},
    'womens.status.never': {'fa': '{test}: تا حالا انجام نداده‌ای؛ بهتر است برای آن وقت بگیری.', 'ar': '{test}: لم تجريه من قبل؛ من الأفضل أن تحجزي موعدًا له.', 'en': '{test}: you have never had this one, so it is better to book an appointment.'},
    'womens.status.unsure': {'fa': '{test}: زمان آخرین بار یادت نیست؛ بهتر است با پزشک هماهنگ کنی.', 'ar': '{test}: لا تتذكرين موعد آخر مرة؛ من الأفضل أن تنسقي مع طبيبك.', 'en': '{test}: you do not remember the last time; it is better to arrange it with your doctor.'},
    'womens.ask.screening': {'fa': 'آخرین بار {tests} را کِی انجام دادی؟ برای هرکدام تقریبی بگو، مثلاً «دو سال پیش» یا «سال ۱۴۰۲»؛ اگر هرگز انجام نداده‌ای همان را بگو.', 'ar': 'متى كانت آخر مرة أجريتِ فيها {tests}؟ قولي لكل منها تقريبًا، مثل «قبل سنتين» أو «عام 2023»؛ وإن لم تجريه قط فقولي ذلك.', 'en': 'When did you last have {tests}? Give me a rough time for each, such as "two years ago" or "in 2023"; if you never had it, just say so.'},
    'womens.recorded': {'fa': 'ثبت کردم و در پروندهٔ سلامتت نگه می‌دارم.', 'ar': 'سجّلت ذلك وأحتفظ به في ملفك الصحي.', 'en': 'I have recorded it and keep it in your health file.'},
    'womens.offer.remind': {'fa': 'هفتهٔ آینده یک یادآور بگذارم تا برای {test} وقت بگیری؟', 'ar': 'هل أضع لك تذكيرًا الأسبوع القادم لتحجزي موعد {test}؟', 'en': 'Shall I set a reminder next week for you to book {test}?'},
    'womens.remind.done': {'fa': 'یادآور را برای ساعت ۹ صبح {day} گذاشتم.', 'ar': 'وضعت التذكير الساعة 9 صباحًا يوم {day}.', 'en': 'I set the reminder for 9:00 on {day}.'},
    'womens.remind.exists': {'fa': 'همین یادآور از قبل در برنامه‌ات هست.', 'ar': 'هذا التذكير موجود أصلًا في برنامجك.', 'en': 'That reminder is already in your plan.'},
    'womens.remind.no': {'fa': 'باشد، یادآوری نمی‌گذارم و هر وقت خواستی می‌گویی.', 'ar': 'حسنًا، لن أضع تذكيرًا وتخبرينني متى شئتِ.', 'en': 'All right, no reminder; tell me whenever you want one.'},
    'womens.remind.title': {'fa': 'گرفتن وقت {test}', 'ar': 'حجز موعد {test}', 'en': 'Book {test}'},
    'womens.redflag.bleeding': {'fa': 'خونریزی بعد از یائسگی را نباید عقب انداخت؛ در همین چند روز آینده نزد متخصص زنان برو تا علتش بررسی شود. اگر خونریزی زیاد است یا با سرگیجه یا درد شدید همراه شد، همان روز به مرکز درمانی برو. برایت متخصص زنان نزدیک پیدا کنم؟', 'ar': 'لا يجوز تأجيل النزيف بعد انقطاع الطمث؛ اذهبي إلى طبيبة النساء في الأيام القليلة القادمة لفحص سببه. وإن كان النزيف غزيرًا أو رافقه دوار أو ألم شديد فتوجهي إلى مركز طبي في اليوم نفسه. هل أجد لك طبيبة نساء قريبة؟', 'en': 'Bleeding after menopause should not be put off; see a gynaecologist within the next few days so the cause is checked. If the bleeding is heavy or comes with dizziness or severe pain, go to a medical centre the same day. Shall I find a specialist doctor near you?'},
    'womens.redflag.breast': {'fa': 'تغییر تازه در سینه، مثل توده، ترشح از نوک سینه یا فرورفتگی پوست، باید معاینه شود. بیشتر این تغییرها خوش‌خیم‌اند، اما برای مطمئن شدن در همین هفته نزد متخصص زنان یا پزشک برو؛ معمولاً ماموگرافی یا سونوگرافی لازم می‌شود. برایت متخصص نزدیک پیدا کنم؟', 'ar': 'أي تغير جديد في الثدي، مثل كتلة أو إفراز من الحلمة أو انخماص الجلد، يجب فحصه. معظم هذه التغيرات حميدة، لكن لتطمئني راجعي طبيبة النساء أو الطبيب هذا الأسبوع؛ وغالبًا يلزم تصوير شعاعي أو سونار. هل أجد لك طبيبًا مختصًا قريبًا؟', 'en': 'A new change in the breast, such as a lump, discharge from the nipple or dimpled skin, needs an examination. Most such changes are harmless, but to be sure see a gynaecologist or a doctor this week; a mammogram or an ultrasound is usually needed. Shall I find a specialist near you?'},
    'womens.redflag.pelvic': {'fa': 'درد شدید یا ناگهانی پایین شکم و لگن را باید زود بررسی کرد. اگر با تب، استفراغ یا رنگ‌پریدگی همراه است همان امروز به مرکز درمانی برو، و اگر خفیف‌تر است در همین یکی دو روز نزد متخصص زنان برو. برایت متخصص زنان نزدیک پیدا کنم؟', 'ar': 'الألم الشديد أو المفاجئ في أسفل البطن والحوض يجب فحصه سريعًا. إن رافقته حمى أو قيء أو شحوب فتوجهي إلى مركز طبي اليوم، وإن كان أخف فراجعي طبيبة النساء خلال يوم أو يومين. هل أجد لك طبيبة نساء قريبة؟', 'en': 'Severe or sudden pain in the lower belly and pelvis should be checked quickly. If it comes with fever, vomiting or pallor, go to a medical centre today; if it is milder, see a gynaecologist within a day or two. Shall I find a specialist doctor near you?'},
    # R-171 P3a: the pain trend (0-10) of a physiotherapy course. Recorded from the chat, read back as a direction; no drug advice.
    'pain.area.general': {'fa': 'دردت', 'ar': 'ألمك', 'en': 'your pain'},
    'pain.area.knee': {'fa': 'درد زانو', 'ar': 'ألم الركبة', 'en': 'knee pain'},
    'pain.area.low_back': {'fa': 'کمردرد', 'ar': 'ألم أسفل الظهر', 'en': 'lower back pain'},
    'pain.area.neck': {'fa': 'گردن‌درد', 'ar': 'ألم الرقبة', 'en': 'neck pain'},
    'pain.area.shoulder': {'fa': 'درد شانه', 'ar': 'ألم الكتف', 'en': 'shoulder pain'},
    'pain.area.elbow': {'fa': 'درد آرنج', 'ar': 'ألم المرفق', 'en': 'elbow pain'},
    'pain.area.wrist': {'fa': 'درد مچ دست', 'ar': 'ألم الرسغ', 'en': 'wrist pain'},
    'pain.area.hip': {'fa': 'درد مفصل ران', 'ar': 'ألم الورك', 'en': 'hip pain'},
    'pain.area.ankle': {'fa': 'درد مچ پا', 'ar': 'ألم الكاحل', 'en': 'ankle pain'},
    'pain.area.heel': {'fa': 'درد پاشنه', 'ar': 'ألم الكعب', 'en': 'heel pain'},
    'pain.ask': {'fa': 'الان شدت {area} از ۰ تا ۱۰ چقدر است؟ ۰ یعنی بدون درد و ۱۰ یعنی شدیدترین درد ممکن؛ دفعهٔ قبل {last} گفته بودی.', 'ar': 'ما شدة {area} الآن من 0 إلى 10؟ 0 يعني لا ألم و10 أشد ألم ممكن؛ في المرة الماضية قلتِ {last}.', 'en': 'How strong is your {area} right now, from 0 to 10? 0 is no pain and 10 is the worst pain possible; last time you said {last}.'},
    'pain.recorded': {'fa': '{area}: {score} از ۱۰ ثبت شد.', 'ar': '{area}: سُجّلت {score} من 10.', 'en': '{area}: {score} out of 10 is recorded.'},
    'pain.heard': {'fa': '{area}: {score} از ۱۰.', 'ar': '{area}: {score} من 10.', 'en': '{area}: {score} out of 10.'},
    'pain.first': {'fa': 'از این به بعد هر عددی که بگویی کنار این می‌گذارم تا روند را با هم ببینیم.', 'ar': 'سأضع كل رقم تقوله بجانب هذا لنرى الاتجاه معًا.', 'en': 'Every number you give me from now on goes next to this one so we can see the direction together.'},
    'pain.trend.better': {'fa': 'از {prev} به {score} رسیده؛ روند رو به بهبود است. ثبت‌های اخیر: {series}.', 'ar': 'انتقل من {prev} إلى {score}؛ الاتجاه نحو التحسن. آخر التسجيلات: {series}.', 'en': 'It went from {prev} to {score}; the direction is improving. Recent entries: {series}.'},
    'pain.trend.same': {'fa': 'نسبت به دفعهٔ قبل ({prev}) تقریباً ثابت مانده. ثبت‌های اخیر: {series}.', 'ar': 'بقي قريبًا من المرة الماضية ({prev}). آخر التسجيلات: {series}.', 'en': 'It is about the same as last time ({prev}). Recent entries: {series}.'},
    'pain.trend.worse': {'fa': 'از {prev} به {score} رسیده و بیشتر شده است. ثبت‌های اخیر: {series}.', 'ar': 'ارتفع من {prev} إلى {score} وزاد. آخر التسجيلات: {series}.', 'en': 'It went from {prev} to {score} and has increased. Recent entries: {series}.'},
    'pain.trend.worse_again': {'fa': 'برای بار دوم پشت‌سرهم بیشتر شده است ({series}). این روند را نباید نادیده گرفت.', 'ar': 'زاد للمرة الثانية على التوالي ({series}). لا ينبغي تجاهل هذا الاتجاه.', 'en': 'It has increased for the second time in a row ({series}). This direction should not be ignored.'},
    'pain.high': {'fa': 'دردی در حد ۸ تا ۱۰ را نباید چند روز تحمل کنی؛ در همین یکی دو روز نزد پزشک یا فیزیوتراپیست برو.', 'ar': 'ألم بدرجة 8 إلى 10 لا ينبغي تحمله أيامًا؛ راجعي الطبيب أو أخصائي العلاج الطبيعي خلال يوم أو يومين.', 'en': 'Pain of 8 to 10 should not be put up with for days; see a doctor or a physiotherapist within a day or two.'},
    'pain.offer': {'fa': 'برایت پزشک متخصص یا فیزیوتراپیست نزدیک پیدا کنم؟', 'ar': 'هل أجد لك طبيبًا مختصًا أو أخصائي علاج طبيعي قريبًا؟', 'en': 'Shall I find a specialist doctor or a physiotherapist near you?'},
    # R-172: a photographed medicine pack = ONE medicine; short introduction; then the user's purpose is asked (no prescription tells whether the user is ill).
    'doc.analysis.pack.head': {'fa': 'بستهٔ دارو خوانده شد: {name}.', 'ar': 'قُرئت علبة الدواء: {name}.', 'en': 'I read your medicine pack: {name}.'},
    'doc.pack.generic': {'fa': 'ماده مؤثر', 'ar': 'المادة الفعالة', 'en': 'active ingredient'},
    'doc.pack.strength': {'fa': 'قدرت', 'ar': 'التركيز', 'en': 'strength'},
    'doc.pack.form': {'fa': 'شکل دارویی', 'ar': 'الشكل الدوائي', 'en': 'form'},
    'doc.pack.maker': {'fa': 'سازنده', 'ar': 'الشركة المصنعة', 'en': 'maker'},
    'doc.analysis.pack.intro_none': {'fa': 'الان نتوانستم معرفی معتبر این دارو را پیدا کنم؛ اگر نام دقیقش را بنویسی دوباره بررسی می‌کنم.', 'ar': 'لم أجد الآن تعريفًا موثوقًا بهذا الدواء؛ اكتب اسمه الدقيق وسأتحقق مجددًا.', 'en': 'I could not find a reliable introduction of this medicine just now; write its exact name and I check again.'},
    'doc.analysis.pack.saved': {'fa': 'تصویر و مشخصات این دارو در پروندهٔ سلامتت ثبت شد.', 'ar': 'سُجّلت صورة هذا الدواء ومواصفاته في ملفك الصحي.', 'en': 'The photo and the details of this medicine are recorded in your health file.'},
    'doc.analysis.pack.saved_pending': {'fa': 'اگر درست خواندم تأیید کن تا در پروندهٔ سلامتت ثبت شود.', 'ar': 'إن كانت القراءة صحيحة فأكّدها ليُسجَّل في ملفك الصحي.', 'en': 'If I read it correctly, confirm it and it is recorded in your health file.'},
    'doc.analysis.pack.ask': {'fa': 'برای چه این بسته را فرستادی؟ فقط اطلاعات می‌خواهی، یا مصرفش می‌کنی و برنامه و یادآور برایش بسازم؟', 'ar': 'لأي غرض أُرسلت هذه العلبة؟ هل تريد معلومات فقط، أم تستعمل الدواء وأعدّ لك برنامجًا وتذكيرًا؟', 'en': 'Why did you send this pack? Do you only want information, or do you take it and want me to build a plan and a reminder for it?'},
    # R-172 B1: the purpose of a medicine-pack photo (take: reminder + companionship; ill: care suggestions + one 12 h follow-up; other person).
    'medpack.ask.purpose': {'fa': 'برای چه هدفی بستهٔ {name} را برایم فرستادی؟ اگر می\u200cخواهی مصرفش کنی بگو، اگر بیمار شده\u200cای همین را بگو، و اگر فقط اطلاعات عمومی می\u200cخواهی همان را بنویس تا مطابق نیازت پیش بروم.', 'ar': 'لأي غرض أرسلت لي علبة {name}؟ إن كنت ستتناولها فقل ذلك، وإن كنت مريضًا فقل هذا، وإن أردت معلومات عامة فقط فاكتبها لأتصرف وفق حاجتك.', 'en': 'What did you send me the {name} pack for? If you are going to take it, tell me; if you are ill, tell me that; and if you only want general information, say so, and I will go on from there.'},
    'medpack.take.ask': {'fa': 'برای {name} دو چیز را با هم بگو: برای چه مشکلی مصرفش می\u200cکنی و چه ساعت\u200cهایی از روز؟ همان ساعت\u200cها یادآور می\u200cسازم و مراقبت را ادامه می\u200cدهم.', 'ar': 'قل لي عن {name} أمرين معًا: لأي مشكلة تتناوله وفي أي ساعات من اليوم؟ سأضبط التذكير في هذه الساعات وأواصل رعايتك.', 'en': 'For {name}, tell me two things together: what problem you take it for and at which hours of the day. I will set the reminder for those hours and keep looking after you.'},
    'medpack.take.ask_times': {'fa': 'دلیلش را ثبت کردم. {name} را چه ساعت\u200cهایی از روز مصرف می\u200cکنی؟ مثلاً هر روز ۹ صبح و ۹ شب.', 'ar': 'سجلت السبب. في أي ساعات من اليوم تتناول {name}؟ مثلًا كل يوم الساعة 9 صباحًا.', 'en': 'I have noted the reason. At which hours of the day do you take {name}? For example, every day at 9 in the morning and 9 at night.'},
    'medpack.take.ask_period': {'fa': 'ساعت مصرف {name} صبح است یا بعدازظهر و شب؟ ساعت دقیق را با صبح یا شب بگو تا یادآور را درست بسازم.', 'ar': 'هل موعد {name} صباحًا أم مساءً؟ قل الساعة مع الصباح أو المساء لأضبط التذكير بدقة.', 'en': 'Is the time for {name} in the morning or in the afternoon and night? Tell me the hour with morning or night so that I set the reminder correctly.'},
    'medpack.take.no_reminder': {'fa': 'بسیار خب، برای {name} یادآوری نساختم. هر وقت ساعت مصرفش را گفتی، همان لحظه آن را می\u200cسازم.', 'ar': 'حسنًا، لم أضبط تذكيرًا لـ {name}. متى ذكرت ساعات تناوله أضبطه فورًا.', 'en': 'All right, I did not set a reminder for {name}. Whenever you tell me the hours you take it, I will set it right away.'},
    'medpack.take.exists': {'fa': '{name} از قبل در یادآورهای تو ثبت است؛ ساعت\u200cهای همان یادآور را عوض نکردم. اگر زمان دیگری می\u200cخواهی بگو.', 'ar': '{name} مسجّل أصلًا في تذكيراتك، ولم أغيّر ساعاته. إن أردت وقتًا آخر فقل لي.', 'en': '{name} is already among your reminders, so I did not change its hours. If you want another time, tell me.'},
    'medpack.take.done': {'fa': 'یادآور {name} ساخته شد: هر روز ساعت {times}. زمان مصرف که برسد خبرت می\u200cکنم.', 'ar': 'تم ضبط تذكير {name}: كل يوم في الساعة {times}. سأنبهك عند حلول موعد التناول.', 'en': 'The reminder for {name} is set: every day at {times}. I will let you know when it is time to take it.'},
    'medpack.take.followup': {'fa': 'همراهت می\u200cمانم و بعد از مدتی می\u200cپرسم مصرفش چه تأثیری داشته و حالت چطور است.', 'ar': 'سأبقى معك وبعد فترة أسألك عن أثره وعن حالك.', 'en': 'I will stay with you and, after a while, ask what effect it had and how you are.'},
    'medpack.sick.ask': {'fa': 'متأسفم که حالت خوب نیست. برای مراقبت بهتر کنار {name} بگو چه علامتی داری و از کی شروع شده است؟', 'ar': 'يؤسفني أنك لست بخير. لأرعاك بشكل أفضل مع {name}، قل لي ما العلامة التي تشعر بها ومنذ متى بدأت؟', 'en': 'I am sorry you are not well. So that I can look after you properly alongside {name}, tell me which sign you have and since when.'},
    'medpack.sick.step': {'fa': 'بعد از مصرف {name} حال مریضی\u200cات چطور است؟', 'ar': 'كيف حالك بعد تناول {name}؟', 'en': 'How are you feeling after taking {name}?'},
    'medpack.sick.followup': {'fa': 'حدود {hours} ساعت دیگر خودم می\u200cپرسم حالت چطور است.', 'ar': 'بعد نحو {hours} ساعة سأسألك بنفسي عن حالك.', 'en': 'In about {hours} hours I will ask you myself how you are.'},
    'medpack.status.better': {'fa': 'خوشحالم که بهتر شده\u200cای. این را در پرونده‌ات ثبت کردم و پیگیری را تمام می\u200cکنم؛ اگر دوباره بدتر شد همین\u200cجا بگو.', 'ar': 'يسعدني أنك أفضل. سجلت هذا في ملفك وأنهي المتابعة؛ وإن ساء الحال ثانية فأخبرني هنا.', 'en': 'I am glad you are better. I have recorded it in your file and I am closing the follow-up; if it gets worse again, tell me here.'},
    'medpack.status.worse': {'fa': 'این را هم ثبت کردم. چون بهتر نشده\u200cای، دیدن پزشک مهم است. برایت یک پزشک عمومی نزدیک پیدا کنم؟', 'ar': 'سجلت هذا أيضًا. ولأنك لم تتحسن فمن المهم أن ترى طبيبًا. هل أجد لك طبيبًا عامًا قريبًا؟', 'en': 'I have recorded this too. Since you are not better, seeing a doctor matters. Shall I find a general practitioner near you?'},
    'medpack.other': {'fa': '{name} برای کس دیگری است، پس برای خودت برنامه\u200cای نمی\u200cسازم. اگر خواستی اطلاعات عمومی دارو را بپرسی، همین\u200cجا بپرس.', 'ar': '{name} لشخص آخر، فلن أضع لك خطة. وإن أردت معلومات عامة عن الدواء فاسأل هنا.', 'en': '{name} is for someone else, so I will not plan anything for you. If you want general information about the medicine, ask here.'},
    # R-174: symptom-aware answer to «I am ill and want to take this medicine» (facts pack + voice; these are the deterministic parts / fallback).
    'medpack.symptom.headache': {'fa': 'سردرد', 'ar': 'الصداع', 'en': 'your headache'},
    'medpack.symptom.tooth': {'fa': 'دندان\u200cدرد', 'ar': 'ألم الأسنان', 'en': 'your toothache'},
    'medpack.symptom.period': {'fa': 'درد قاعدگی', 'ar': 'ألم الدورة', 'en': 'your period pain'},
    'medpack.symptom.stomach': {'fa': 'ناراحتی معده', 'ar': 'اضطراب المعدة', 'en': 'your stomach trouble'},
    'medpack.symptom.cold': {'fa': 'علامت\u200cهای سرماخوردگی و تب', 'ar': 'أعراض الزكام والحمى', 'en': 'your cold and fever symptoms'},
    'medpack.symptom.muscle': {'fa': 'درد عضله و مفصل', 'ar': 'ألم العضلات والمفاصل', 'en': 'your muscle and joint pain'},
    'medpack.symptom.general': {'fa': 'علامتی که گفتی', 'ar': 'العَرَض الذي ذكرته', 'en': 'the symptom you described'},
    'medpack.rel.match': {'fa': '{name} طبق اطلاعاتی که پیدا کردم معمولاً برای {uses} مصرف می\u200cشود؛ پس برای {symptom} هم از مواردی است که برایش به کار می\u200cرود.', 'ar': 'يُستخدم {name} عادةً، بحسب ما وجدت، لـ {uses}؛ فـ{symptom} من الحالات التي يُستعمل لها.', 'en': 'According to what I found, {name} is usually used for {uses}, so {symptom} is among the things it is taken for.'},
    'medpack.rel.other': {'fa': '{name} طبق اطلاعاتی که پیدا کردم معمولاً برای {uses} مصرف می\u200cشود، ولی دربارهٔ {symptom} چیز روشنی پیدا نکردم؛ برای اطمینان از پزشک یا داروساز بپرس.', 'ar': 'يُستخدم {name} عادةً، بحسب ما وجدت، لـ {uses}، لكنني لم أجد شيئًا واضحًا بخصوص {symptom}؛ اسأل الطبيب أو الصيدلاني للتأكد.', 'en': 'According to what I found, {name} is usually used for {uses}, but I found nothing clear about {symptom}; ask a doctor or pharmacist to be sure.'},
    'medpack.rel.unknown': {'fa': 'برای {symptom} اطلاعات کافی دربارهٔ {name} پیدا نکردم؛ پیش از مصرف از پزشک یا داروساز بپرس.', 'ar': 'لم أجد معلومات كافية عن {name} بخصوص {symptom}؛ اسأل الطبيب أو الصيدلاني قبل التناول.', 'en': 'I could not find enough information about {name} for {symptom}; ask a doctor or pharmacist before taking it.'},
    'medpack.care.headache': {'fa': 'امروز این\u200cها را کنار هم امتحان کن: آب کافی بنوش، در جای آرام و کم\u200cنور چند دقیقه استراحت کن، مدتی از صفحهٔ نمایش دور بمان و وعدهٔ غذایی را حذف نکن.', 'ar': 'جرّب هذه معًا اليوم: اشرب ماءً كافيًا، وارتح دقائق في مكان هادئ خافت الضوء، وابتعد قليلًا عن الشاشات، ولا تترك وجبة طعام.', 'en': 'Try these together today: drink enough water, rest for a few minutes in a quiet, dim place, stay away from screens for a while, and do not skip a meal.'},
    'medpack.care.tooth': {'fa': 'تا وقتی دندانپزشک ببینی: دهانت را با آب ولرم بشوی، از خوراکی خیلی داغ، سرد یا سفت دوری کن و سمت دیگر دهان را برای جویدن به کار بگیر.', 'ar': 'إلى أن ترى طبيب الأسنان: اشطف فمك بماء فاتر، وابتعد عن الطعام الساخن جدًا أو البارد أو القاسي، وامضغ من الجهة الأخرى.', 'en': 'Until you see a dentist: rinse your mouth with lukewarm water, avoid very hot, cold or hard food, and chew on the other side.'},
    'medpack.care.period': {'fa': 'این\u200cها کمک می\u200cکند: کیسهٔ آب گرم روی زیر شکم بگذار، مایعات گرم بنوش، کمی استراحت کن و راه رفتن آرام را امتحان کن.', 'ar': 'هذا يساعد: ضعي كيس ماء دافئ على أسفل البطن، واشربي سوائل دافئة، وارتاحي قليلًا، وجرّبي المشي الهادئ.', 'en': 'These help: put a warm water bag on your lower belly, drink warm fluids, rest a little and try a gentle walk.'},
    'medpack.care.stomach': {'fa': 'برای معده\u200cات: وعده\u200cهای کوچک و سبک بخور، از غذاهای تند، چرب و نوشیدنی\u200cهای گازدار دوری کن و مایعات را آرام و در چند نوبت بنوش.', 'ar': 'لمعدتك: تناول وجبات صغيرة وخفيفة، وابتعد عن الأطعمة الحارة والدسمة والمشروبات الغازية، واشرب السوائل رشفات صغيرة.', 'en': 'For your stomach: eat small, light meals, avoid spicy, fatty food and fizzy drinks, and sip fluids slowly.'},
    'medpack.care.cold': {'fa': 'این\u200cها کنار دارو کمک می\u200cکند: مایعات گرم بیشتر بنوش، لباس گرم\u200cتر بپوش، استراحت کن و غذای سبک و گرم بخور.', 'ar': 'هذا يفيد مع الدواء: اشرب سوائل دافئة أكثر، والبس ملابس أدفأ، وارتح، وتناول طعامًا خفيفًا ودافئًا.', 'en': 'These help alongside the medicine: drink more warm fluids, wear warmer clothes, rest, and eat something light and warm.'},
    'medpack.care.muscle': {'fa': 'برای محل درد: چند دقیقه گرما یا سرما را امتحان کن، به آن استراحت بده، حرکت\u200cهای ناگهانی و بار سنگین را فعلاً کنار بگذار و آرام تکان بخور تا خشک نشود.', 'ar': 'لموضع الألم: جرّب الحرارة أو البرودة بضع دقائق، وأرحه، وابتعد الآن عن الحركات المفاجئة والأحمال الثقيلة، وتحرك برفق كي لا يتيبس.', 'en': 'For the sore place: try heat or cold for a few minutes, rest it, leave sudden moves and heavy loads for now, and move gently so it does not stiffen.'},
    'medpack.care.general': {'fa': 'این\u200cها کنار دارو کمک می\u200cکند: استراحت کن، آب و مایعات کافی بنوش، غذای سبک بخور و گرم بمان.', 'ar': 'هذا يفيد مع الدواء: ارتح، واشرب ماءً وسوائل كافية، وتناول طعامًا خفيفًا، وابقَ دافئًا.', 'en': 'These help alongside the medicine: rest, drink enough water and fluids, eat lightly, and keep warm.'},
    'medpack.q.headache': {'fa': 'سردردت بیشتر یک\u200cطرفه است یا کل سر را می\u200cگیرد، و قبلاً هم چنین سردردی داشته\u200cای؟', 'ar': 'هل الصداع في جهة واحدة أم يشمل الرأس كله، وهل أصابك مثله من قبل؟', 'en': 'Is the headache mostly on one side or all over your head, and have you had one like it before?'},
    'medpack.q.tooth': {'fa': 'دردت با خوردن چیز سرد یا گرم بیشتر می\u200cشود، و از کی شروع شده است؟', 'ar': 'هل يزداد الألم مع البارد أو الساخن، ومنذ متى بدأ؟', 'en': 'Does the pain get worse with cold or hot things, and since when has it been there?'},
    'medpack.q.period': {'fa': 'درد قاعدگی\u200cات همیشه همین\u200cقدر است یا این دفعه شدیدتر شده؟', 'ar': 'هل ألم دورتك دائمًا بهذا القدر أم اشتد هذه المرة؟', 'en': 'Is your period pain always like this, or is it stronger this time?'},
    'medpack.q.stomach': {'fa': 'این ناراحتی بعد از غذا بیشتر می\u200cشود و قبلاً هم معده\u200cدرد یا زخم داشته\u200cای؟', 'ar': 'هل يزداد الانزعاج بعد الأكل، وهل عانيت من قبل من ألم المعدة أو قرحة؟', 'en': 'Does it get worse after eating, and have you had stomach pain or an ulcer before?'},
    'medpack.q.cold': {'fa': 'علامت\u200cهایت از کی شروع شده و امروز دمای بدنت را اندازه گرفته\u200cای؟', 'ar': 'منذ متى بدأت الأعراض، وهل قست حرارتك اليوم؟', 'en': 'Since when have you had the symptoms, and did you measure your temperature today?'},
    'medpack.q.muscle': {'fa': 'درد دقیقاً کجاست و با حرکت دادن بیشتر می\u200cشود یا در استراحت هم هست؟', 'ar': 'أين الألم بالضبط، وهل يزداد مع الحركة أم يستمر مع الراحة؟', 'en': 'Where exactly is the pain, and does it get worse with movement or stay even at rest?'},
    'medpack.q.general': {'fa': 'این علامت از کی شروع شده و قبلاً هم داشته\u200cای؟', 'ar': 'منذ متى بدأ هذا العرض، وهل أصابك من قبل؟', 'en': 'Since when have you had this, and have you had it before?'},
    'medpack.label.food': {'fa': 'طبق برگهٔ راهنما {name} را همراه غذا یا بعد از غذا مصرف کن و از مقداری که برگه یا پزشک گفته بیشتر نشو.', 'ar': 'بحسب النشرة تناول {name} مع الطعام أو بعده، ولا تتجاوز الكمية التي تذكرها النشرة أو الطبيب.', 'en': 'As the leaflet says, take {name} with or after food, and do not go beyond the amount the leaflet or your doctor gives.'},
    'medpack.label.plain': {'fa': 'مقدار و فاصلهٔ مصرف {name} را طبق برگهٔ راهنما یا دستور پزشک نگه دار و بیشتر از آن مصرف نکن.', 'ar': 'التزم بالكمية والفاصل بين جرعات {name} كما في النشرة أو كما يقول الطبيب، ولا تزد عليها.', 'en': 'Keep the amount and the gaps for {name} as the leaflet or your doctor says, and do not take more than that.'},
    'medpack.kb.fit': {'fa': '{name} {what}؛ برای {symptom} از مواردی است که معمولاً برایش به کار می\u200cرود.', 'ar': '{name} هو {what}؛ و{symptom} من الحالات التي يُستعمل لها عادةً.', 'en': '{name} is {what}; {symptom} is among the things it is commonly used for.'},
    'medpack.kb.nofit': {'fa': '{name} {what}؛ ولی برای {symptom} معمولاً انتخاب اول نیست و بهتر است نظر پزشک یا داروساز را بپرسی.', 'ar': '{name} هو {what}؛ لكنه ليس الخيار الأول عادةً لـ{symptom}، فالأفضل سؤال الطبيب أو الصيدلاني.', 'en': '{name} is {what}; but it is usually not the first choice for {symptom}, so it is better to ask a doctor or pharmacist.'},
    'medpack.symptom.allergy': {'fa': 'آلرژی', 'ar': 'الحساسية', 'en': 'your allergy symptoms'},
    'medpack.care.allergy': {'fa': 'امروز این\u200cها را کنار هم امتحان کن: از محرک شناخته\u200cشده مثل گرد و غبار یا گرده فاصله بگیر، صورت و بینی را با آب خنک بشوی و در ساعت\u200cهای پرگرده پنجره\u200cها را بسته نگه دار.', 'ar': 'جرّب هذه معًا اليوم: ابتعد عن المحفّز المعروف كالغبار أو حبوب اللقاح، واغسل وجهك وأنفك بماء بارد، وأبقِ النوافذ مغلقة في ساعات ارتفاع حبوب اللقاح.', 'en': 'Try these together today: keep away from the trigger you know, such as dust or pollen, rinse your face and nose with cool water, and keep the windows closed when pollen is high.'},
    'medpack.q.allergy': {'fa': 'آلرژی\u200cات فصلی است یا با چیز مشخصی شروع می\u200cشود، و قبلاً هم مشابه آن را داشته\u200cای؟', 'ar': 'هل حساسيتك موسمية أم تبدأ مع شيء محدد، وهل أصبت بمثلها من قبل؟', 'en': 'Is your allergy seasonal or does it start with something specific, and have you had it before?'},
    'medpack.symptom.bowel': {'fa': 'مشکل روده\u200cات', 'ar': 'مشكلة الأمعاء', 'en': 'your bowel problem'},
    'medpack.care.bowel': {'fa': 'امروز این\u200cها را کنار هم امتحان کن: مایعات و املاح کافی بنوش، غذای سبک و کم\u200cچرب بخور و فعلاً از غذای تند و چرب دوری کن.', 'ar': 'جرّب هذه معًا اليوم: اشرب سوائل وأملاحًا كافية، وتناول طعامًا خفيفًا قليل الدسم، وابتعد عن الأطعمة الحارة والدسمة مؤقتًا.', 'en': 'Try these together today: drink enough fluids and salts, eat light low-fat food, and keep away from spicy and greasy food for now.'},
    'medpack.q.bowel': {'fa': 'این حالت از کی شروع شده و تب یا خون در مدفوع هم داری؟', 'ar': 'منذ متى بدأت هذه الحالة، وهل لديك حمّى أو دم في البراز؟', 'en': 'Since when have you had this, and do you also have a fever or blood in the stool?'},
    'medpack.symptom.sleep': {'fa': 'بی\u200cخوابی', 'ar': 'الأرق', 'en': 'your trouble sleeping'},
    'medpack.care.sleep': {'fa': 'امروز این\u200cها را کنار هم امتحان کن: ساعت خواب و بیداری را ثابت نگه دار، عصر و شب کافئین نخور، یک ساعت پیش از خواب صفحهٔ نمایش را کنار بگذار و اتاق را خنک و تاریک کن.', 'ar': 'جرّب هذه معًا اليوم: ثبّت موعد النوم والاستيقاظ، وتجنب الكافيين مساءً، واترك الشاشة قبل النوم بساعة، واجعل الغرفة باردة ومظلمة.', 'en': 'Try these together today: keep a fixed time for going to bed and getting up, avoid caffeine in the evening, put the screen away an hour before bed, and keep the room cool and dark.'},
    'medpack.q.sleep': {'fa': 'مشکل در به\u200cخواب\u200cرفتن است یا در ادامهٔ خواب، و چند وقت است؟', 'ar': 'هل المشكلة في الدخول في النوم أم في استمراره، ومنذ متى؟', 'en': 'Is the trouble falling asleep or staying asleep, and for how long?'},
    'medpack.cautions': {'fa': 'پیش از مصرف مطمئن شو این\u200cها را نداری: {cautions}؛ اگر داری، مصرفش را شروع نکن و به من بگو.', 'ar': 'قبل التناول تأكد أنك لا تعاني من: {cautions}؛ وإن كنت تعاني منها فلا تبدأ به وأخبرني.', 'en': 'Before taking it, check that none of these applies to you: {cautions}; if one does, do not start it and tell me.'},
    'medpack.doctor': {'fa': 'اگر تا دو روز بهتر نشد یا علامت تازه\u200cای آمد، به من بگو تا قدم بعدی را، از جمله دیدن یک پزشک عمومی، با هم برنامه\u200cریزی کنیم.', 'ar': 'إذا لم تتحسن خلال يومين أو ظهرت أعراض جديدة فأخبرني لنخطط معًا للخطوة التالية، ومنها زيارة طبيب عام.', 'en': 'If it is not better in two days or a new sign appears, tell me and we will plan the next step together, including seeing a general doctor.'},
    'medpack.source.intro': {'fa': 'این صفحه\u200cها را برای {name} دیدم؛ هر کدام را می\u200cتوانی باز کنی و خودت بخوانی.', 'ar': 'هذه الصفحات التي اطلعت عليها بخصوص {name}؛ يمكنك فتح كل واحدة وقراءتها بنفسك.', 'en': 'These are the pages I looked at for {name}; you can open each one and read it yourself.'},
    'medpack.source.title': {'fa': '{name} — اطلاعات دارو', 'ar': '{name} — معلومات الدواء', 'en': '{name} — medicine information'},
    'medpack.source.link': {'fa': 'باز کردن صفحه در {site}', 'ar': 'فتح الصفحة في {site}', 'en': 'Open the page on {site}'},
    'medpack.intro.line': {'fa': '«{name}»: {summary}', 'ar': '«{name}»: {summary}', 'en': '“{name}”: {summary}'},
    'medpack.iq.topic.headache': {'fa': 'سردرد', 'ar': 'الصداع', 'en': 'headache'},
    'medpack.iq.topic.cold': {'fa': 'علائم سرماخوردگی', 'ar': 'أعراض الزكام', 'en': 'cold symptoms'},
    'medpack.iq.topic.tooth': {'fa': 'دندان\u200cدرد', 'ar': 'ألم الأسنان', 'en': 'toothache'},
    'medpack.iq.topic.period': {'fa': 'درد قاعدگی', 'ar': 'ألم الدورة', 'en': 'period pain'},
    'medpack.iq.topic.stomach': {'fa': 'ناراحتی معده', 'ar': 'اضطراب المعدة', 'en': 'stomach trouble'},
    'medpack.iq.topic.allergy': {'fa': 'علائم آلرژی', 'ar': 'أعراض الحساسية', 'en': 'allergy symptoms'},
    'medpack.iq.topic.bowel': {'fa': 'مشکل روده', 'ar': 'مشكلة الأمعاء', 'en': 'bowel trouble'},
    'medpack.iq.topic.muscle': {'fa': 'درد عضله و مفصل', 'ar': 'ألم العضلات والمفاصل', 'en': 'muscle or joint pain'},
    'medpack.iq.topic.sleep': {'fa': 'بی\u200cخوابی', 'ar': 'الأرق', 'en': 'trouble sleeping'},
    'medpack.iq.topic.general': {'fa': 'این مشکل', 'ar': 'هذه المشكلة', 'en': 'this problem'},
    'medpack.iq.assoc.headache': {'fa': 'همراه سردردت تهوع، استفراغ، دل\u200cپیچه، سرگیجه یا بی\u200cاشتهایی هم داری؟ تب، لرز یا گلودرد چطور؟', 'ar': 'هل يصاحب الصداع غثيان أو قيء أو مغص أو دوار أو فقدان شهية؟ وماذا عن الحمّى أو القشعريرة أو التهاب الحلق؟', 'en': 'Along with the headache, do you have nausea, vomiting, abdominal cramps, dizziness or loss of appetite? What about a fever, chills or a sore throat?'},
    'medpack.iq.assoc.cold': {'fa': 'تب یا لرز داری؟ درد\u200cبدن یا سرفه هم هست؟', 'ar': 'هل لديك حرارة أو قشعريرة؟ وهل هناك ألم في الجسم أو سعال؟', 'en': 'Do you have a fever or chills, and are there body aches or a cough?'},
    'medpack.iq.assoc.tooth': {'fa': 'لثه یا صورتت ورم کرده یا تب هم داری؟', 'ar': 'هل تورمت اللثة أو الوجه أو لديك حرارة؟', 'en': 'Is your gum or face swollen, or do you have a fever?'},
    'medpack.iq.assoc.period': {'fa': 'خونریزی\u200cات از معمول بیشتر است یا سرگیجه و تب هم داری؟', 'ar': 'هل النزيف أكثر من المعتاد أو لديك دوخة أو حرارة؟', 'en': 'Is the bleeding heavier than usual, or do you also have dizziness or a fever?'},
    'medpack.iq.assoc.stomach': {'fa': 'همراهش تهوع، استفراغ، اسهال یا تب هم داری؟', 'ar': 'هل يرافقه غثيان أو قيء أو إسهال أو حرارة؟', 'en': 'Does it come with nausea, vomiting, diarrhoea or a fever?'},
    'medpack.iq.assoc.allergy': {'fa': 'تب هم داری یا فقط عطسه، خارش و آبریزش است؟', 'ar': 'هل لديك حرارة أم هي عطاس وحكة وسيلان فقط؟', 'en': 'Do you have a fever too, or is it only sneezing, itching and a runny nose?'},
    'medpack.iq.assoc.bowel': {'fa': 'تب یا استفراغ هم همراهش هست؟', 'ar': 'هل يرافقه حرارة أو قيء؟', 'en': 'Is there a fever or vomiting with it?'},
    'medpack.iq.assoc.muscle': {'fa': 'جای درد ورم کرده یا تب هم داری؟', 'ar': 'هل المكان المؤلم متورم أو لديك حرارة؟', 'en': 'Is the sore place swollen, or do you have a fever?'},
    'medpack.iq.assoc.general': {'fa': 'تب، لرز، درد\u200cبدن، استفراغ یا اسهال هم همراهش هست؟', 'ar': 'هل يرافقه حرارة أو قشعريرة أو ألم جسم أو قيء أو إسهال؟', 'en': 'Does it come with fever, chills, body aches, vomiting or diarrhoea?'},
    'medpack.iq.causes.headache': {'fa': 'کم\u200cآبی، کم\u200cخوابی، تنش، گرسنگی یا زمان زیاد پشت صفحهٔ نمایش', 'ar': 'قلة شرب الماء أو قلة النوم أو التوتر أو الجوع أو طول الجلوس أمام الشاشة', 'en': 'not drinking enough, poor sleep, tension, hunger or long screen time'},
    'medpack.iq.causes.cold': {'fa': 'سرما\u200cزدگی، تماس با فرد بیمار یا خستگی و کم\u200cخوابی', 'ar': 'التعرض للبرد أو مخالطة مريض أو التعب وقلة النوم', 'en': 'getting chilled, contact with someone ill, or tiredness and poor sleep'},
    'medpack.iq.causes.tooth': {'fa': 'پوسیدگی، غذای خیلی سرد یا شیرین، یا فشار روی دندان', 'ar': 'تسوس أو أطعمة شديدة البرودة أو الحلاوة أو ضغط على السن', 'en': 'decay, very cold or sweet food, or pressure on the tooth'},
    'medpack.iq.causes.period': {'fa': 'تغییر هورمونی، استرس یا کم\u200cخوابی', 'ar': 'تغير هرموني أو توتر أو قلة نوم', 'en': 'hormonal change, stress or poor sleep'},
    'medpack.iq.causes.stomach': {'fa': 'غذای دیرهنگام یا سنگین، استرس یا یک دارو', 'ar': 'طعام ثقيل أو متأخر أو توتر أو دواء', 'en': 'a late or heavy meal, stress or a medicine'},
    'medpack.iq.causes.allergy': {'fa': 'گرد\u200cو\u200cغبار، گرده، یک غذا یا ماده\u200cای تازه', 'ar': 'الغبار أو حبوب اللقاح أو طعام أو مادة جديدة', 'en': 'dust, pollen, a food or something new around you'},
    'medpack.iq.causes.bowel': {'fa': 'تغییر غذا، آب کم، استرس یا یک دارو', 'ar': 'تغيّر الطعام أو قلة الماء أو التوتر أو دواء', 'en': 'a change in food, too little water, stress or a medicine'},
    'medpack.iq.causes.muscle': {'fa': 'فشار یا حرکت ناگهانی، نشستن طولانی یا ورزش تازه', 'ar': 'جهد أو حركة مفاجئة أو جلوس طويل أو رياضة جديدة', 'en': 'strain, a sudden movement, long sitting or new exercise'},
    'medpack.iq.causes.sleep': {'fa': 'قهوه یا چای عصر، استرس، صفحهٔ نمایش شب یا خواب نامنظم', 'ar': 'قهوة أو شاي مساءً أو توتر أو شاشة ليلًا أو نوم غير منتظم', 'en': 'evening coffee or tea, stress, screens at night or irregular sleep'},
    'medpack.iq.causes.general': {'fa': 'خواب و آب و غذای این چند روز، استرس یا یک بیماری در اطرافت', 'ar': 'النوم والماء والطعام في هذه الأيام أو التوتر أو مرض قريب منك', 'en': 'sleep, water and food these days, stress or someone ill around you'},
    'medpack.ic.illness.headache': {'fa': 'با علائمی که کنار سردردت گفتی، تصویر بیشتر شبیه یک بیماری ویروسی مثل سرماخوردگی یا آنفلوانزاست و سردردت می\u200cتواند بخشی از همان باشد.', 'ar': 'مع الأعراض التي ذكرتها بجانب الصداع، تبدو الصورة أقرب إلى مرض فيروسي مثل الزكام أو الإنفلونزا، وقد يكون الصداع جزءًا منه.', 'en': 'With the signs you mention next to the headache, the picture looks more like a viral illness such as a cold or flu, and the headache can be part of it.'},
    'medpack.ic.illness.cold': {'fa': 'تب، لرز یا درد\u200cبدن نشان می\u200cدهد بدنت با یک عفونت ویروسی درگیر است؛ در این حالت استراحت و مایعات فراوان مهم\u200cترین کار است.', 'ar': 'الحرارة أو القشعريرة أو ألم الجسم تدل على أن جسمك يقاوم عدوى فيروسية، والراحة والسوائل الوفيرة أهم ما يفيد الآن.', 'en': 'A fever, chills or body aches show your body is fighting a viral infection; rest and plenty of fluids matter most now.'},
    'medpack.ic.illness.tooth': {'fa': 'ورم یا تب کنار دندان\u200cدرد می\u200cتواند نشانهٔ عفونت دندان باشد و بهتر است زود دندان\u200cپزشک ببیندش.', 'ar': 'التورم أو الحرارة مع ألم السن قد يدلان على التهاب في السن، ومن الأفضل أن يراه طبيب الأسنان قريبًا.', 'en': 'Swelling or a fever beside a toothache can point to a tooth infection, so a dentist should see it soon.'},
    'medpack.ic.illness.period': {'fa': 'خونریزی بیشتر از معمول یا سرگیجه کنار درد قاعدگی را باید جدی گرفت و با پزشک زنان بررسی کرد.', 'ar': 'النزيف الأكثر من المعتاد أو الدوخة مع ألم الدورة يستحق الاهتمام ويُفضّل أن تراجعي طبيبة النساء.', 'en': 'Bleeding heavier than usual or dizziness beside period pain deserves attention and a check with a gynaecologist.'},
    'medpack.ic.illness.stomach': {'fa': 'تهوع، استفراغ، اسهال یا تب کنار ناراحتی معده بیشتر شبیه یک عفونت گوارشی است و باید مایعاتی را که از دست می\u200cدهی جبران کنی.', 'ar': 'الغثيان أو القيء أو الإسهال أو الحرارة مع اضطراب المعدة تشبه عدوى هضمية، وعليك تعويض السوائل التي تفقدها.', 'en': 'Nausea, vomiting, diarrhoea or a fever beside stomach trouble looks more like a digestive infection, and you need to replace the fluids you lose.'},
    'medpack.ic.illness.allergy': {'fa': 'تب کنار این علائم بیشتر به سرماخوردگی یا عفونت می\u200cخورد تا آلرژی.', 'ar': 'الحرارة مع هذه الأعراض تشير إلى الزكام أو عدوى أكثر مما تشير إلى حساسية.', 'en': 'A fever with these signs fits a cold or an infection more than an allergy.'},
    'medpack.ic.illness.bowel': {'fa': 'تب یا استفراغ همراه مشکل روده بیشتر شبیه یک عفونت گوارشی است.', 'ar': 'الحرارة أو القيء مع مشكلة الأمعاء أقرب إلى عدوى هضمية.', 'en': 'A fever or vomiting with a bowel problem looks more like a digestive infection.'},
    'medpack.ic.illness.muscle': {'fa': 'ورم یا تب کنار درد عضله و مفصل ممکن است نشانهٔ التهاب یا عفونت باشد و باید بررسی شود.', 'ar': 'التورم أو الحرارة مع ألم العضلات والمفاصل قد يدلان على التهاب أو عدوى ويحتاجان إلى فحص.', 'en': 'Swelling or a fever beside muscle or joint pain can point to inflammation or infection and should be checked.'},
    'medpack.ic.illness.general': {'fa': 'تب، لرز، درد\u200cبدن یا مشکل گوارشی همراه نشان می\u200cدهد احتمالاً یک بیماری عفونی ساده مثل سرماخوردگی در کار است.', 'ar': 'الحرارة أو القشعريرة أو ألم الجسم أو اضطراب الهضم معها يدل غالبًا على مرض معدٍ بسيط مثل الزكام.', 'en': 'A fever, chills, body aches or a digestive upset with it suggests a simple infectious illness such as a cold.'},
    'medpack.ic.illness.sleep': {'fa': 'علائمی که کنار بی\u200cخوابی گفتی نشان می\u200cدهد این فقط یک ناراحتی ساده نیست.', 'ar': 'الأعراض التي ذكرتها مع الأرق تدل على أنه ليس مجرد انزعاج بسيط.', 'en': 'The signs you mention with the sleeplessness show this is not just a simple discomfort.'},
    'medpack.ic.recurrent': {'fa': 'چون این {topic} برایت تازه نیست و تکرار می\u200cشود، فقط تسکین دادنش کافی نیست؛ باید ریشه\u200cاش را پیدا کنیم.', 'ar': 'بما أن {topic} ليس جديدًا عليك ويتكرر، فلا يكفي تسكينه؛ علينا أن نجد جذره.', 'en': 'Because this {topic} is not new to you and keeps coming back, easing it is not enough; we need to find its root.'},
    'medpack.ic.simple': {'fa': 'چون علامت همراهی نداری و این بار تازه شروع شده، {topic} بیشتر شبیه یک ناراحتی معمولی و گذراست؛ از علت\u200cهای شایعش {causes} است.', 'ar': 'بما أنه لا توجد أعراض مرافقة وقد بدأ الآن، فإن {topic} أقرب إلى انزعاج عادي عابر؛ ومن أسبابه الشائعة {causes}.', 'en': 'With no accompanying signs and a fresh start, this {topic} looks more like an ordinary, passing discomfort; common causes are {causes}.'},
    'medpack.ic.unclear': {'fa': 'هنوز نمی\u200cتوانم بگویم این از چه می\u200cآید؛ همین\u200cهایی که گفتی را ثبت کردم و در چند ساعت آینده دوباره با هم می\u200cسنجیم.', 'ar': 'لا أستطيع بعد أن أقول مم يأتي هذا؛ سجّلت ما ذكرته وسنراجعه معًا بعد ساعات.', 'en': 'I cannot yet say what this comes from; I have recorded what you told me and we will check again in a few hours.'},
    'medpack.ic.cause_noted': {'fa': 'علت احتمالی را که خودت گفتی هم ثبت کردم: {cause}.', 'ar': 'سجّلت أيضًا السبب المحتمل الذي ذكرته: {cause}.', 'en': 'I also recorded the likely cause you named: {cause}.'},
    'medpack.ic.recorded': {'fa': 'این را در حافظه\u200cام ثبت کردم تا بدانم {topic} برایت چقدر شایع است و ریشه\u200cاش چیست.', 'ar': 'سجّلت هذا في ذاكرتي لأعرف مدى شيوع {topic} عندك وما جذره.', 'en': 'I have recorded this in my memory so that I know how common {topic} is for you and what lies behind it.'},
    'medpack.ic.sig.recurring': {'fa': 'در {days} روز اخیر {n} بار با {topic} روبه\u200cرو شده\u200cای؛ این تکرار را جدی می\u200cگیرم و اگر ادامه پیدا کرد، دیدن پزشک برای پیدا کردن علتش مهم می\u200cشود.', 'ar': 'في آخر {days} يومًا واجهتَ {topic} {n} مرات؛ آخذ هذا التكرار بجدية، وإن استمر فمراجعة الطبيب لمعرفة سببه تصبح مهمة.', 'en': "In the last {days} days you have had {topic} {n} times; I take this repetition seriously, and if it goes on a doctor's visit to find the cause becomes important."},
    'medpack.ic.sig.prolonged': {'fa': 'این علامت بیش از {days} روز است که بهتر نشده؛ دیدن پزشک برایش مهم است و من کنارت می\u200cمانم تا وقتش را پیدا کنیم.', 'ar': 'هذا العَرَض لم يتحسن منذ أكثر من {days} أيام؛ مراجعة الطبيب مهمة وأنا معك لنجد الوقت المناسب.', 'en': "This sign has not improved for more than {days} days; a doctor's visit matters and I will stay with you until we find the time."},
    'medpack.iq.sorry': {'fa': 'متأسفم که حالت خوب نیست.', 'ar': 'يؤسفني أنك لست بخير.', 'en': 'I am sorry you are not well.'},
    'medpack.iq.also_cold': {'fa': '{name} در سرماخوردگی و آنفلوانزا هم برای کم\u200cکردن درد و تب به کار می\u200cرود؛ برای همین باید دقیق بفهمم این مشکل از چیست.', 'ar': 'يُستعمل {name} أيضًا في الزكام والإنفلونزا لتخفيف الألم والحرارة؛ لذلك أريد أن أفهم بدقة مصدر هذه المشكلة.', 'en': '{name} is also used in colds and flu to ease pain and fever, so I want to understand exactly what this problem comes from.'},
    'medpack.iq.before': {'fa': 'قبلاً هم {topic} داشته\u200cای و هر چند وقت یک بار؟', 'ar': 'هل أصابك {topic} من قبل، وكم مرة تقريبًا؟', 'en': 'Have you had this kind of {topic} before, and how often?'},
    'medpack.iq.known_before': {'fa': 'در حافظه\u200cام هست که {n} بار پیش\u200cتر هم {topic} داشته\u200cای.', 'ar': 'في ذاكرتي أنك عانيت من {topic} {n} مرات من قبل.', 'en': 'My memory says you have had {topic} {n} times before.'},
    'medpack.iq.cause': {'fa': 'به نظر خودت پیش از شروعش چه چیزی تغییر کرده بود؟ مثلاً {causes}.', 'ar': 'برأيك ما الذي تغيّر قبل أن يبدأ؟ مثلًا {causes}.', 'en': 'What do you think changed before it began? For example {causes}.'},
    'medpack.ic.hyp.illness': {'fa': 'علائم همراه بیماری', 'ar': 'أعراض مرافقة لمرض', 'en': 'signs of an illness'},
    'medpack.ic.hyp.recurrent': {'fa': 'تکرارشونده', 'ar': 'متكرر', 'en': 'recurring'},
    'medpack.ic.hyp.simple': {'fa': 'معمولی و گذرا', 'ar': 'عادي وعابر', 'en': 'ordinary and passing'},
    'medpack.ic.hyp.unclear': {'fa': 'نامشخص', 'ar': 'غير واضح', 'en': 'unclear'},
    'episode.line': {'fa': '{date}: {topic} (با {name})؛ علائم همراه: {signs}؛ سابقه: {before}؛ علت: {cause}؛ برداشت صدی: {hyp}', 'ar': '{date}: {topic} (مع {name})؛ أعراض مرافقة: {signs}؛ السوابق: {before}؛ السبب: {cause}؛ انطباع صدي: {hyp}', 'en': "{date}: {topic} (with {name}); accompanying signs: {signs}; before: {before}; cause: {cause}; Sedi's reading: {hyp}"},
    'episode.signs.none': {'fa': 'ندارد', 'ar': 'لا يوجد', 'en': 'none'},
    'episode.before.yes': {'fa': 'بله، تکرار شده', 'ar': 'نعم، تكرر', 'en': 'yes, it recurs'},
    'episode.before.first': {'fa': 'اولین بار', 'ar': 'أول مرة', 'en': 'first time'},
    'episode.unknown': {'fa': 'نامشخص', 'ar': 'غير معروف', 'en': 'unknown'},
    'episode.sign.fever': {'fa': 'تب', 'ar': 'حرارة', 'en': 'fever'},
    'episode.sign.chills': {'fa': 'لرز', 'ar': 'قشعريرة', 'en': 'chills'},
    'episode.sign.bodyache': {'fa': 'درد\u200cبدن', 'ar': 'ألم الجسم', 'en': 'body aches'},
    'episode.sign.throat': {'fa': 'گلو\u200cدرد', 'ar': 'التهاب الحلق', 'en': 'sore throat'},
    'episode.sign.runny': {'fa': 'آبریزش', 'ar': 'سيلان الأنف', 'en': 'runny nose'},
    'episode.sign.cough': {'fa': 'سرفه', 'ar': 'سعال', 'en': 'cough'},
    'episode.sign.vomiting': {'fa': 'تهوع یا استفراغ', 'ar': 'غثيان أو قيء', 'en': 'nausea or vomiting'},
    'episode.sign.diarrhea': {'fa': 'اسهال', 'ar': 'إسهال', 'en': 'diarrhoea'},
    'episode.sign.swelling': {'fa': 'ورم', 'ar': 'تورم', 'en': 'swelling'},
    'episode.sign.bleeding': {'fa': 'خونریزی', 'ar': 'نزيف', 'en': 'bleeding'},
    'episode.sign.dizziness': {'fa': 'سرگیجه', 'ar': 'دوخة', 'en': 'dizziness'},
    'episode.sign.other': {'fa': 'علامت همراه', 'ar': 'عَرَض مرافق', 'en': 'an accompanying sign'},
    'doc.analysis.lab.ask_why': {'fa': 'برای اینکه ریشهٔ این نتیجه را بفهمم، بگو پیش از آزمایش چه چیزی در غذا، خواب، داروها یا سلامتت تغییر کرده بود و آیا این مقدار قبلاً هم خارج از محدوده بوده است؟', 'ar': 'لأفهم جذر هذه النتيجة، قل لي ما الذي تغيّر قبل التحليل في طعامك أو نومك أو أدويتك أو صحتك، وهل كانت هذه القيمة خارج المدى من قبل؟', 'en': 'To understand the root of this result, tell me what changed before the test in your food, sleep, medicines or health, and whether this value was outside its range before.'},
    'medpack.lab.why.first': {'fa': 'ثبت کردم. این بار {names} خارج از محدوده است؛ آنچه گفتی را کنار نتیجه نگه می\u200cدارم و در آزمایش بعدی با هم مقایسه می\u200cکنیم تا ببینیم گذرا بوده یا ماندگار است.', 'ar': 'سجّلت. هذه المرة {names} خارج المدى؛ سأحتفظ بما قلته مع النتيجة ونقارن في التحليل القادم لنرى هل كان عابرًا أم مستمرًا.', 'en': 'Recorded. This time {names} is outside its range; I will keep what you said beside the result and we will compare at the next test to see whether it was passing or lasting.'},
    'medpack.lab.why.repeat': {'fa': 'ثبت کردم. {names} پیش\u200cتر هم خارج از محدوده بوده و این الگو ماندگار به نظر می\u200cرسد؛ برای پیدا کردن علتش دیدن پزشک مهم است و من روند را کنار تو پیگیری می\u200cکنم.', 'ar': 'سجّلت. {names} كان خارج المدى من قبل أيضًا ويبدو النمط مستمرًا؛ مراجعة الطبيب لمعرفة السبب مهمة وسأتابع الاتجاه معك.', 'en': "Recorded. {names} was outside its range before too and the pattern looks lasting; a doctor's visit to find the cause matters, and I will follow the trend with you."},
    'episode.lab.line': {'fa': '{date}: آزمایش {name} {value}؛ سابقه: {before}؛ علت: {cause}', 'ar': '{date}: تحليل {name} {value}؛ السوابق: {before}؛ السبب: {cause}', 'en': '{date}: lab {name} {value}; before: {before}; cause: {cause}'},
    'medpack.use.ibuprofen.tab': {'fa': 'برای بزرگسال، {name} را این\u200cطور مصرف کن: {n} قرص {mg} میلی\u200cگرمی هر ۸ ساعت، همراه غذا، یعنی با صبحانه، ناهار و شام؛ در شبانه\u200cروز بیشتر از {max} قرص نخور. اگر درد یا تب تا سه روز ادامه داشت، به من بگو.', 'ar': 'للبالغ، تناول {name} هكذا: {n} قرص {mg} ملغ كل ٨ ساعات مع الطعام، أي مع الفطور والغداء والعشاء؛ ولا تتجاوز {max} أقراص في اليوم. وإذا استمر الألم أو الحمّى ثلاثة أيام فأخبرني.', 'en': 'For an adult, take {name} like this: {n} tablet(s) of {mg} mg every 8 hours with food, that is with breakfast, lunch and dinner; no more than {max} tablets in 24 hours. If the pain or fever lasts three days, tell me.'},
    'medpack.use.ibuprofen.any': {'fa': 'برای بزرگسال، ایبوپروفن معمولاً ۲۰۰ تا ۴۰۰ میلی\u200cگرم است، هر ۸ ساعت همراه غذا (با صبحانه، ناهار و شام) و در شبانه\u200cروز حداکثر ۱۲۰۰ میلی\u200cگرم. روی بستهٔ {name} قدرت هر قرص را ببین و بر همان اساس حساب کن؛ اگر روشن نبود، به من بگو. اگر درد یا تب تا سه روز ادامه داشت، به من بگو.', 'ar': 'للبالغ، يكون الإيبوبروفين عادةً ٢٠٠ إلى ٤٠٠ ملغ كل ٨ ساعات مع الطعام (مع الفطور والغداء والعشاء) وبحد أقصى ١٢٠٠ ملغ في اليوم. انظر إلى قوة القرص على علبة {name} واحسب على أساسها؛ وإن لم يكن واضحًا فأخبرني. وإذا استمر الألم أو الحمّى ثلاثة أيام فأخبرني.', 'en': 'For an adult, ibuprofen is usually 200 to 400 mg every 8 hours with food (with breakfast, lunch and dinner), at most 1200 mg in 24 hours. Check the strength of each tablet on the {name} pack and count from that; if it is not clear, tell me. If the pain or fever lasts three days, tell me.'},
    'medpack.use.paracetamol.tab': {'fa': 'برای بزرگسال، {name} را این\u200cطور مصرف کن: {n} قرص {mg} میلی\u200cگرمی هر ۶ ساعت، با فاصلهٔ دست\u200cکم ۴ ساعت، با غذا یا بدون غذا؛ در شبانه\u200cروز بیشتر از {max} قرص نخور. اگر درد یا تب تا سه روز ادامه داشت، به من بگو.', 'ar': 'للبالغ، تناول {name} هكذا: {n} قرص {mg} ملغ كل ٦ ساعات وبفاصل ٤ ساعات على الأقل، مع الطعام أو بدونه؛ ولا تتجاوز {max} أقراص في اليوم. وإذا استمر الألم أو الحمّى ثلاثة أيام فأخبرني.', 'en': 'For an adult, take {name} like this: {n} tablet(s) of {mg} mg every 6 hours, at least 4 hours apart, with or without food; no more than {max} tablets in 24 hours. If the pain or fever lasts three days, tell me.'},
    'medpack.use.paracetamol.any': {'fa': 'برای بزرگسال، پاراستامول معمولاً ۵۰۰ تا ۱۰۰۰ میلی\u200cگرم است، هر ۶ ساعت با فاصلهٔ دست\u200cکم ۴ ساعت و در شبانه\u200cروز حداکثر ۴ گرم. روی بستهٔ {name} قدرت هر قرص را ببین و بر همان اساس حساب کن؛ اگر روشن نبود، به من بگو. اگر درد یا تب تا سه روز ادامه داشت، به من بگو.', 'ar': 'للبالغ، يكون الباراسيتامول عادةً ٥٠٠ إلى ١٠٠٠ ملغ كل ٦ ساعات وبفاصل ٤ ساعات على الأقل وبحد أقصى ٤ غرامات في اليوم. انظر إلى قوة القرص على علبة {name} واحسب على أساسها؛ وإن لم يكن واضحًا فأخبرني. وإذا استمر الألم أو الحمّى ثلاثة أيام فأخبرني.', 'en': 'For an adult, paracetamol is usually 500 to 1000 mg every 6 hours, at least 4 hours apart, at most 4 g in 24 hours. Check the strength of each tablet on the {name} pack and count from that; if it is not clear, tell me. If the pain or fever lasts three days, tell me.'},
    'medpack.use.cetirizine.tab': {'fa': 'برای بزرگسال، {name} را این\u200cطور مصرف کن: {n} قرص {mg} میلی\u200cگرمی، فقط یک بار در روز و ترجیحاً شب، چون ممکن است خواب\u200cآلودگی بدهد؛ بیشتر از {max} قرص در روز نخور.', 'ar': 'للبالغ، تناول {name} هكذا: {n} قرص {mg} ملغ مرة واحدة في اليوم ويفضّل في المساء لأنه قد يسبب النعاس؛ ولا تتجاوز {max} قرصًا في اليوم.', 'en': 'For an adult, take {name} like this: {n} tablet of {mg} mg once a day, preferably in the evening because it can cause drowsiness; no more than {max} tablet a day.'},
    'medpack.use.cetirizine.any': {'fa': 'برای بزرگسال، ستیریزین معمولاً ۱۰ میلی\u200cگرم است، یک بار در روز و ترجیحاً شب. روی بستهٔ {name} قدرت هر قرص را ببین؛ اگر روشن نبود، به من بگو.', 'ar': 'للبالغ، يكون السيتريزين عادةً ١٠ ملغ مرة واحدة في اليوم ويفضّل في المساء. انظر إلى قوة القرص على علبة {name}؛ وإن لم يكن واضحًا فأخبرني.', 'en': 'For an adult, cetirizine is usually 10 mg once a day, preferably in the evening. Check the strength of each tablet on the {name} pack; if it is not clear, tell me.'},
    'medpack.use.loratadine.tab': {'fa': 'برای بزرگسال، {name} را این\u200cطور مصرف کن: {n} قرص {mg} میلی\u200cگرمی، فقط یک بار در روز و ترجیحاً صبح؛ بیشتر از {max} قرص در روز نخور.', 'ar': 'للبالغ، تناول {name} هكذا: {n} قرص {mg} ملغ مرة واحدة في اليوم ويفضّل في الصباح؛ ولا تتجاوز {max} قرصًا في اليوم.', 'en': 'For an adult, take {name} like this: {n} tablet of {mg} mg once a day, preferably in the morning; no more than {max} tablet a day.'},
    'medpack.use.loratadine.any': {'fa': 'برای بزرگسال، لوراتادین معمولاً ۱۰ میلی\u200cگرم است، یک بار در روز و ترجیحاً صبح. روی بستهٔ {name} قدرت هر قرص را ببین؛ اگر روشن نبود، به من بگو.', 'ar': 'للبالغ، يكون اللوراتادين عادةً ١٠ ملغ مرة واحدة في اليوم ويفضّل في الصباح. انظر إلى قوة القرص على علبة {name}؛ وإن لم يكن واضحًا فأخبرني.', 'en': 'For an adult, loratadine is usually 10 mg once a day, preferably in the morning. Check the strength of each tablet on the {name} pack; if it is not clear, tell me.'},
    'medpack.food.headache': {'fa': 'غذا: روزی هشت لیوان آب (حدود دو لیتر)؛ همراه هر قرص یک لیوان شیر یا ۱۵۰ گرم ماست با دو تکهٔ نان؛ یک موز در روز؛ قهوه و چای را از دو فنجان بیشتر نکن و غذای چرب و تند را کنار بگذار.', 'ar': 'غذا: ثمانية أكواب ماء يوميًا (نحو لترين)؛ مع كل قرص كوب حليب أو ١٥٠ غرامًا من اللبن مع شريحتي خبز؛ موزة واحدة في اليوم؛ ولا تزد القهوة والشاي عن فنجانين، وابتعد عن الدسم والحار.', 'en': 'Food: eight glasses of water a day (about two litres); with each tablet a glass of milk or 150 g of yoghurt with two slices of bread; one banana a day; no more than two cups of coffee or tea, and leave out fatty and spicy food.'},
    'medpack.food.cold': {'fa': 'غذا: روزی هشت لیوان مایع گرم؛ یک کاسه سوپ جو یا مرغ (حدود ۳۰۰ میلی\u200cلیتر) در روز؛ چای با یک قاشق چای\u200cخوری عسل و کمی آبلیمو؛ یک لیوان آب پرتقال تازه؛ از غذای چرب و سرخ\u200cشده پرهیز کن.', 'ar': 'غذا: ثمانية أكواب سوائل دافئة يوميًا؛ وعاء حساء شعير أو دجاج (نحو ٣٠٠ مل) يوميًا؛ شاي بملعقة صغيرة عسل وقليل من الليمون؛ كوب عصير برتقال طازج؛ وابتعد عن الأطعمة الدسمة والمقلية.', 'en': 'Food: eight glasses of warm fluids a day; a bowl of barley or chicken soup (about 300 ml) a day; tea with a teaspoon of honey and a little lemon; a glass of fresh orange juice; avoid fatty and fried food.'},
    'medpack.food.tooth': {'fa': 'غذا: غذای نرم و نه خیلی داغ یا سرد، مثل ۱۵۰ گرم ماست، یک کاسه سوپ ولرم یا پوره سیب\u200cزمینی؛ خوراکی سفت و شیرین را کنار بگذار و بعد از غذا دهان را با آب ولرم بشوی.', 'ar': 'غذا: طعام ليّن ليس شديد السخونة أو البرودة، مثل ١٥٠ غرامًا من اللبن أو وعاء حساء فاتر أو هريسة البطاطا؛ اترك الصلب والحلو، واشطف فمك بماء فاتر بعد الأكل.', 'en': 'Food: soft food that is not too hot or cold, such as 150 g of yoghurt, a bowl of lukewarm soup or mashed potato; leave out hard and sweet food, and rinse your mouth with lukewarm water after eating.'},
    'medpack.food.period': {'fa': 'غذا: روزی هشت لیوان آب؛ یک فنجان چای زنجبیل (یک قاشق چای\u200cخوری زنجبیل تازهٔ رنده\u200cشده)؛ ۳۰ گرم گردو یا بادام؛ نمک و کافئین را کم کن.', 'ar': 'غذا: ثمانية أكواب ماء يوميًا؛ فنجان شاي زنجبيل (ملعقة صغيرة زنجبيل طازج مبشور)؛ ٣٠ غرامًا من الجوز أو اللوز؛ وقلّل الملح والكافيين.', 'en': 'Food: eight glasses of water a day; a cup of ginger tea (a teaspoon of freshly grated ginger); 30 g of walnuts or almonds; cut down on salt and caffeine.'},
    'medpack.food.stomach': {'fa': 'غذا: هر سه ساعت مقدار کم، مثل یک کاسه کوچک برنج ساده یا سوپ بدون چربی؛ یک موز؛ مایعات ولرم را آهسته بنوش؛ تند، چرب و قهوه را حذف کن.', 'ar': 'غذا: كل ثلاث ساعات كمية قليلة، مثل وعاء صغير من الأرز الأبيض أو حساء خفيف؛ موزة؛ سوائل دافئة ببطء؛ واحذف الحار والدسم والقهوة.', 'en': 'Food: a small amount every three hours, such as a small bowl of plain rice or a light soup; one banana; warm fluids in sips; leave out spicy and fatty food and coffee.'},
    'medpack.food.allergy': {'fa': 'غذا: روزی هشت لیوان آب؛ ۱۵۰ گرم ماست پروبیوتیک؛ یک مرکبات؛ خوراکی\u200cهایی را که خودت می\u200cدانی حساسیت\u200cزاست کنار بگذار.', 'ar': 'غذا: ثمانية أكواب ماء يوميًا؛ ١٥٠ غرامًا من اللبن الحيوي؛ حبة حمضيات؛ واترك ما تعرف أنه يثير حساسيتك.', 'en': 'Food: eight glasses of water a day; 150 g of probiotic yoghurt; one citrus fruit; leave out anything you know triggers your allergy.'},
    'medpack.food.bowel': {'fa': 'غذا: اگر اسهال داری، هر ساعت چند جرعه مایع و ORS، یک موز و یک کاسه کوچک برنج ساده؛ اگر یبوست داری، هشت لیوان آب، دو عدد آلو یا انجیر خشک و یک کاسه سبزی یا میوهٔ پرفیبر.', 'ar': 'غذا: إذا كان لديك إسهال فرشفات سوائل كل ساعة مع محلول الإماهة وموزة ووعاء صغير من الأرز؛ وإذا كان إمساكًا فثمانية أكواب ماء وحبتان من البرقوق أو التين المجفف ووعاء خضار أو فاكهة غنية بالألياف.', 'en': 'Food: for diarrhoea, a few sips of fluid with ORS every hour, one banana and a small bowl of plain rice; for constipation, eight glasses of water, two dried plums or figs and a bowl of high-fibre vegetables or fruit.'},
    'medpack.food.muscle': {'fa': 'غذا: روزی هشت لیوان آب؛ یک موز؛ ۳۰ گرم گردو یا بادام؛ دو تخم\u200cمرغ آب\u200cپز یا ۱۰۰ گرم مرغ آب\u200cپز در روز.', 'ar': 'غذا: ثمانية أكواب ماء يوميًا؛ موزة؛ ٣٠ غرامًا من الجوز أو اللوز؛ بيضتان مسلوقتان أو ١٠٠ غرام دجاج مسلوق يوميًا.', 'en': 'Food: eight glasses of water a day; one banana; 30 g of walnuts or almonds; two boiled eggs or 100 g of boiled chicken a day.'},
    'medpack.food.sleep': {'fa': 'غذا: شام سبک دو ساعت پیش از خواب؛ یک لیوان شیر ولرم؛ بعد از ظهر قهوه و چای نخور.', 'ar': 'غذا: عشاء خفيف قبل النوم بساعتين؛ كوب حليب فاتر؛ ولا تشرب القهوة أو الشاي بعد الظهر.', 'en': 'Food: a light dinner two hours before bed; a glass of warm milk; no coffee or tea after noon.'},
    'medpack.food.general': {'fa': 'غذا: روزی هشت لیوان مایع؛ سه وعدهٔ ساده، مثل برنج با ۱۰۰ گرم مرغ آب\u200cپز، سوپ سبزیجات و یک میوه.', 'ar': 'غذا: ثمانية أكواب سوائل يوميًا؛ ثلاث وجبات بسيطة، مثل أرز مع ١٠٠ غرام دجاج مسلوق وحساء خضار وفاكهة.', 'en': 'Food: eight glasses of fluid a day; three simple meals, such as rice with 100 g of boiled chicken, vegetable soup and a piece of fruit.'},
    'episode.sign.cramp': {'fa': 'دل\u200cپیچه', 'ar': 'مغص', 'en': 'abdominal cramps'},
    'episode.sign.appetite': {'fa': 'بی\u200cاشتهایی', 'ar': 'فقدان الشهية', 'en': 'loss of appetite'},
    'medpack.use.young': {'fa': 'مقدار {name} برای سن تو به وزن و سن بستگی دارد، پس عددی نمی\u200cدهم؛ مقدار نوشته\u200cشده برای سن تو را از روی برگهٔ بسته برایم بخوان تا با هم حساب کنیم.', 'ar': 'جرعة {name} لعمرك تعتمد على الوزن والعمر، لذلك لا أعطيك رقمًا؛ اقرأ لي الجرعة المكتوبة لعمرك على نشرة العلبة لنحسبها معًا.', 'en': 'The amount of {name} for your age depends on weight and age, so I will not give a number; read me the amount written for your age on the pack leaflet and we will work it out together.'},
    'medq.doctor': {'fa': 'این اطلاعات عمومی برگهٔ دارو است؛ تجویز و مقدار نهایی با پزشک توست و اگر پزشک یا داروساز چیز دیگری گفته، همان را دنبال کن.', 'ar': 'هذه معلومات عامة من نشرة الدواء؛ الوصف والجرعة النهائية من اختصاص طبيبك، وإن قال لك الطبيب أو الصيدلي غير ذلك فاتبع كلامه.', 'en': 'This is general leaflet information; the prescription and the final amount are your doctor’s call, and if your doctor or pharmacist said something different, follow that.'},
    'medq.harm.leaflet': {'fa': 'فهرست کامل عوارض {name} در بخش عوارض برگهٔ داخل بسته است؛ اگر بعد از مصرف علامت تازه‌ای دیدی، همان لحظه به من بگو.', 'ar': 'القائمة الكاملة لأعراض {name} الجانبية في قسم الأعراض بنشرة العلبة؛ وإن ظهرت علامة جديدة بعد التناول فأخبرني في الحال.', 'en': 'The full list of {name} side effects is in the side-effects section of the leaflet inside the pack; if a new sign appears after taking it, tell me right away.'},
    'medq.none': {'fa': 'دربارهٔ {name} اطلاعات قابل‌اعتمادی پیدا نکردم و حدس نمی‌زنم؛ برگهٔ داخل بسته یا داروساز دقیق‌ترین پاسخ را دارد، و هر چه آنجا نوشته شده بود برایم بخوان تا با هم بررسی کنیم.', 'ar': 'لم أجد معلومات موثوقة عن {name} ولن أخمّن؛ نشرة العلبة أو الصيدلي لديهما الجواب الأدق، واقرأ لي ما كُتب هناك لنراجعه معًا.', 'en': 'I did not find reliable information about {name} and I will not guess; the leaflet in the pack or the pharmacist has the most exact answer, and read me what it says so we can check it together.'},
    'medq.similar': {'fa': '{name} حاوی {generic} است و هر دارویی که همین ماده را دارد اثر یکسانی دارد؛ داروساز می‌تواند برندی دیگر از همین ماده را به تو بدهد. برای همین شکایت داروهای دیگری مثل {others} هم معمولاً به کار می‌روند، اما انتخاب میانشان به وضعیت تو بستگی دارد و با پزشک یا داروساز است.', 'ar': '{name} يحتوي على {generic} وكل دواء يحتوي على المادة نفسها له الأثر نفسه؛ يستطيع الصيدلي أن يعطيك ماركة أخرى من المادة ذاتها. ولنفس الشكوى تُستخدم عادةً أدوية أخرى مثل {others}، لكن الاختيار بينها يعتمد على حالتك ويتم مع الطبيب أو الصيدلي.', 'en': '{name} contains {generic}, and any medicine with the same ingredient has the same effect; the pharmacist can give you another brand of the same ingredient. For the same complaint other medicines such as {others} are also commonly used, but choosing between them depends on your situation and is done with your doctor or pharmacist.'},
    'medq.similar.same': {'fa': '{name} حاوی {generic} است و هر دارویی که همین ماده را دارد اثر یکسانی دارد؛ داروساز می‌تواند برندی دیگر از همین ماده را به تو بدهد.', 'ar': '{name} يحتوي على {generic} وكل دواء يحتوي على المادة نفسها له الأثر نفسه؛ يستطيع الصيدلي أن يعطيك ماركة أخرى من المادة ذاتها.', 'en': '{name} contains {generic}, and any medicine with the same ingredient has the same effect; the pharmacist can give you another brand of the same ingredient.'},
    'medq.similar.none': {'fa': 'برای {name} فهرست مرورشدهٔ داروی مشابه ندارم و حدس نمی‌زنم؛ نام مادهٔ مؤثرش را از روی بسته به داروساز بگو تا برندهای هم‌ماده را نشانت بدهد.', 'ar': 'ليس لدي قائمة مراجعة لأدوية مشابهة لـ {name} ولن أخمّن؛ قل للصيدلي اسم المادة الفعالة المكتوبة على العلبة ليعرض عليك الماركات المماثلة.', 'en': 'I have no reviewed list of similar medicines for {name} and I will not guess; tell the pharmacist the active ingredient printed on the pack and they will show you brands with the same ingredient.'},
    'medpack.use.senior': {'fa': 'در سن بالا کمترین مقدار و کوتاه\u200cترین مدت بهتر است و مقدار {name} به وضعیت کلیه و معده هم بستگی دارد؛ عدد را از روی برگهٔ بسته برایم بخوان تا با هم بررسی کنیم.', 'ar': 'في السن المتقدم يكون الأفضل أقل جرعة وأقصر مدة، وتعتمد جرعة {name} على حالة الكلى والمعدة أيضًا؛ اقرأ لي الرقم من نشرة العلبة لنراجعه معًا.', 'en': 'At an older age the lowest amount for the shortest time is best, and the amount of {name} also depends on the kidneys and stomach; read me the number from the pack leaflet and we will check it together.'},
}
