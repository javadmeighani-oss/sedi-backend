"""Persian pronunciation, explicit polar questions and calendar cues for the local Mana reader."""
import re

def words(text):
    return [w.rstrip('،.؟') for w in text.split()]

def check(ok, why):
    if not ok:
        raise ValueError(why)
small = 'صفر یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده'.split()
tens = {2: 'بیست', 3: 'سی', 4: 'چهل', 5: 'پنجاه'}
months = 'فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند'.split()

def cardinal(n):
    check(0 <= n < 60, 'out of range')
    if n < 20:
        return small[n]
    return tens[n // 10] + (' و ' + small[n % 10] if n % 10 else '')

def ordinal(n):
    check(1 <= n <= 31, 'date out of range')
    if n == 1:
        return 'اول'
    stem = cardinal(n)
    if stem.endswith('سه'):
        return stem[:-2] + 'سوم'
    if stem.endswith('سی'):
        return stem + '\u200cام'
    return stem + 'م'

def bare(ph):
    return re.sub('[ˈˌː]', '', ph)
GE_MAP = {c: c for c in 'bdfhiklmnoprstuvxz'}
GE_MAP.update({'a': 'ɑ', '/': 'a', 'e': 'e', 'g': 'ɡ', 'q': 'q1', 'y': 'j', '$': 'ʃ', 'c': 'tʃ', 'j': 'dʒ', '@': 'ʔ', ';': 'ʒ'})
VOWELS = set('aeiouɑ')

def ge_word(code, base):
    if code.endswith('1'):
        check(code.endswith('e1'), 'invalid ezafe marker')
        code = code[:-1]
    check(not set(code) - GE_MAP.keys(), 'unknown GE symbol')
    contour = re.findall('([ˈˌ]?)([aeiouɑ])(ː?)', base)
    s = ''
    n = 0
    for ch in code:
        v = GE_MAP[ch]
        if v in VOWELS:
            if n < len(contour):
                stress, basev, length = contour[n]
                v = stress + v + (length if basev == v else '')
            n += 1
        s += v
    return s

def line(text, parts):
    return ', ' + ' '.join((p + {'،': ',', '؟': '?', '.': '.'}.get(t[-1], '') for p, t in zip(parts, text.split())))
units = {ordinal(n) for n in range(1, 10)} | {'یکم'}

def revise(text, ph):
    """Narrow cues: detached introductory phrase and a stressed connector in dates."""
    check(ph.startswith(', '), 'pre-roll')
    w = words(text)
    tokens = ph[2:].split()
    if len(tokens) != len(w):
        raise ValueError('word/phone count')
    if w[:3] == ['خدا', 'را', 'شکر'] and len(w) > 3 and (w[3] not in {'که', 'می\u200cکنم', 'کن', 'کردم', 'کنیم'}) and (tokens[2].rstrip(',') in {'ʃˈokre', 'ʃˈokr'}):
        tokens[2] = 'ʃˈokr,'
        return (', ' + ' '.join(tokens), 'gratitude')
    for i in range(1, len(w) - 2):
        if w[i] == 'و' and w[i - 1] in {'بیست', 'سی'} and (w[i + 1] in units) and (w[i + 2] in months) and (tokens[i] in ('ʔˈo', 'ʔo')) and (not tokens[i - 1].endswith(',')):
            tokens[i - 1:i + 1] = [tokens[i - 1] + 'o']
            return (', ' + ' '.join(tokens), 'ordinal')
    return (ph, None)
TOKEN = re.compile('[آ-غف-يپچژگکیۀ\\u200c\\u064b-\\u0654]+')
MARK = re.compile('[\\u064b-\\u0654]')
EXCLUDE = re.compile('\\d|[A-Za-z:/@«»\\[\\]{}()\\n]|(?:^|\\s)(?:نه|لغو|قرص|دارو|دوز|فشار|نبض|پزشک|ساعت|نمی\\S*|نشد\\S*)(?=\\s|$|[.،!؟])')

def rising_question(text):
    """Only explicit polar questions with a supported voiced ending."""
    if EXCLUDE.search(MARK.sub('', text)) or not text.rstrip().endswith(('؟', '?')):
        return False
    last = re.split('[.؟!?؛]', text.rstrip()[:-1])[-1]
    words = TOKEN.findall(MARK.sub('', last))
    if set(words) & {'چه', 'چرا', 'چطور', 'چگونه', 'کجا', 'کدام', 'کی', 'چند', 'چی', 'چقدر', 'چیزی', 'برای\u200cچه'}:
        return False
    return bool(words and words[-1].replace('\u200c', '') in {'میدانی', 'دانی', 'میخواهی', 'خواهی', 'میتوانی', 'توانی', 'میآیی', 'آیی', 'میبینی', 'بینی', 'میشنوی', 'شنوی', 'میشناسی', 'شناسی', 'داری', 'هستی', 'دیدی', 'شنیدی'})

def past_question(text):
    if not text.rstrip().endswith(('؟', '?')) or EXCLUDE.search(MARK.sub('', text)):
        return False
    tokens = TOKEN.findall(MARK.sub('', text))
    excluded = {'چه', 'چرا', 'چطور', 'چگونه', 'کجا', 'کدام', 'کی', 'چند', 'چی', 'چقدر', 'چیزی', 'چندمین', 'چه\u200cوقت', 'برای\u200cچه'}
    return bool(tokens and tokens[-1] in {'کردی', 'خوردی', 'بردی', 'رسیدی', 'گرفتی', 'رفتی', 'خواندی', 'بستی', 'آوردی', 'گفتی'} and (not set(tokens) & excluded) and (not re.search('[.؟?!،؛]', text.strip()[:-1])))
DAY_CODES = {'یکم': ('yekom', 'yekkom'), 'اول': ('@/vv/l', '@/v/l'), 'دوم': ('dovom', 'dovvom'), 'سوم': ('sevom', 'sevvom'), 'چهارم': ('c/h/arom', 'c/harom', 'caharom'), 'پنجم': ('p/njom',), 'ششم': ('$e$om', '$e$$om'), 'هفتم': ('h/ftom',), 'هشتم': ('h/$tom',), 'نهم': ('nohom',)}

def align_date(w, raw):
    if len(raw) == len(w):
        return raw
    for i in range(len(w) - 3):
        if w[i] not in ('بیست', 'سی') or w[i + 1] != 'و' or w[i + 3] not in months:
            continue
        if w[i] == 'سی' and w[i + 2] not in ('اول', 'یکم'):
            continue
        tens = 'bist' if w[i] == 'بیست' else 'si'
        if len(raw) != len(w) - 2:
            continue
        for unit in DAY_CODES.get(w[i + 2], ()):
            for ending in ('', 'e', 'e1'):
                if raw[i] == tens + 'o' + unit + ending:
                    return raw[:i] + [tens, 'o', unit + ending] + raw[i + 1:]
    raise ValueError('word alignment failed')
ORDINALS = frozenset((ordinal(n) for n in range(1, 32))) | units
_SUBJECT_COMPLEMENTS = frozenset({'سالم', 'آماده', 'خسته', 'خوشحال', 'سرحال'})
_PLURAL_PREDICATE = re.compile(
    r'(?:(?:ن|ن?می‌?)?(?:آمد|رفت|رسید|برگشت|ماند|بود|شد|هست)'
    r'|(?:ب|ن|ن?می‌?)?(?:رس|مان|رو|شو)'
    r'|ن?می‌?آی|بیای|نیای|ن?باش|بر(?:ن|ن?می‌?)?(?:گرد|گشت))'
    r'(?:یم|ید|ند)'
)
_PREPOSITIONS = frozenset({'از', 'با', 'به', 'برای', 'بدون', 'تا', 'در', 'روی', 'کنار', 'میان', 'نزد'})


def _hameh_is_subject(tokens, words, index):
    """Recognize bare همه before a subject complement and a plural predicate."""
    return (
        index + 2 < len(words)
        and tokens[index] == 'همه'
        and tokens[index + 1] in _SUBJECT_COMPLEMENTS
        and _PLURAL_PREDICATE.fullmatch(words[index + 2]) is not None
        and (index == 0 or tokens[index - 1] not in _PREPOSITIONS)
    )


def prepare(spoken, output, phones):
    tokens = spoken.split()
    w = words(spoken)
    base = re.sub('[,?.]', '', phones(spoken)).split()
    target = align_date(w, output.split())
    check(len(base) == len(target) == len(w), 'alignment error, do not guess')
    # A bibliography can be flattened into one chunk by the ordinary speech normalizer.
    # Use the spelling of each ordinal as the authority, never a predicted replacement digit.
    if (len(w) >= 3 and w[0] == 'منابع' and len(w) % 2 == 1
            and all(w[i] == 'منبع' and w[i+1] in ORDINALS for i in range(1, len(w), 2))):
        labels = ['mˈanbaʔe ' + base[i] for i in range(2, len(w), 2)]
        guide = ', manˈɑbeʔ, ' + ', '.join(labels) + '.'
        return guide, guide, ['pause']
    changes = ['joined ordinal alignment'] if len(target) != len(output.split()) else []
    for i, word in enumerate(w[:-1]):
        if tokens[i].endswith('،'):
            continue
        if word == 'منبع' and (target[i] == 'm/nb/ye1@e' or
                (w[i + 1] in ORDINALS and target[i] in ('m/nb/@', 'm/nb/@e'))):
            target[i] = 'm/nb/@e1'
        if word == 'منابع' and target[i] == 'm/nabe1@e':
            target[i] = 'm/nabe@e1'
    parts = [ge_word(code, src) for code, src in zip(target, base)]
    before = line(spoken, parts)
    after = parts.copy()
    for i, word in enumerate(w):
        if tokens[i].endswith('،') and target[i].endswith('e1') and not word.endswith('ه‌ی'):
            base_phone = bare(base[i])
            if base_phone.endswith('e') and bare(after[i]) == base_phone + 'je':
                after[i] = base[i]
                changes.append('clause boundary')
            elif base_phone[-1] not in 'aeɑiou' and after[i].endswith('e'):
                after[i] = after[i][:-1]
                changes.append('clause boundary')
        if target[i] == 'h/meye1' and _hameh_is_subject(tokens, w, i) and bare(base[i]) == 'hame':
            after[i] = base[i]
            changes.append('subject without ezafe')
        if word in {'کنار', 'بدون', 'میان', 'پشت', 'زیر', 'بالای'} and target[i].endswith('eye1') and (bare(base[i])[-1] not in 'aeɑiouj'):
            after[i] = base[i] + 'e'
            changes.append('consonant ezafe')
        if word in months and i and (w[i - 1] in ORDINALS):
            if not bare(after[i - 1]).endswith('e') and not tokens[i - 1].endswith('،'):
                after[i - 1] += 'e'
                changes.append('ordinal ezafe')
            if word == 'مهر' and bare(after[i]) in ('mohr', 'mohre'):
                after[i] = after[i].replace('o', 'e', 1)
                changes.append('month')
        if word == 'و' and i and (i + 2 < len(w)) and (w[i - 1] in {'بیست', 'سی'}) and (w[i + 1] in units) and (w[i + 2] in months) and (bare(after[i]) in ('va', 'o', 'ʔo')):
            after[i] = 'ʔo'
        if word == 'و' and i and (i + 2 < len(w)) and ('ساعت' in w[:i]) and (w[i + 2] == 'دقیقه') and (bare(after[i]) == 'ʔo'):
            if w[i - 1] in {cardinal(n) for n in range(24)} and w[i + 1] in {cardinal(n) for n in range(60)}:
                after[i] = 'va'
                changes.append('time conjunction')
    new = line(spoken, after)
    new, rule = revise(spoken, new)
    if rule:
        changes.append(rule)
    if rule == 'gratitude':
        phonetic_tokens = new[2:].split()
        rest, second = revise(' '.join(tokens[3:]), ', ' + ' '.join(phonetic_tokens[3:]))
        if second == 'ordinal':
            new = ', ' + ' '.join(phonetic_tokens[:3]) + ' ' + rest[2:]
            changes.append(second)
    if new.startswith(', q1') and w[0].startswith('ق'):
        changes.append('onset')
    if rising_question(spoken):
        changes.append('rise')
    if ',' in new[2:]:
        changes.append('pause')
    return (before, new, changes)
