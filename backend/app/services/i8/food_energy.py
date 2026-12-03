"""R-133 P2b (Javad 2026-12-04, am.4/am.5/am.7): the FOOD-ENERGY table - the REAL foods behind every calorie number.

One versioned table of about ninety foods Iranian users actually eat (plus common staples), each with a usual PORTION and its APPROXIMATE energy (kcal per portion;
staples from USDA-style averages, Iranian dishes are typical home/restaurant servings - always shown as «حدود / about»). Everything the user can ask for is computed from it:
  * ``options``  - real foods + portions that fill about N kcal, healthy calorie-dense ones first for «gain / fill», light ones when the room is small, never an allergen the
                   user told us about, the foods the user already eats first;
  * ``find``     - the foods a free sentence names («قورمه سبزی با برنج») with a count («دو بشقاب»);
  * ``energy``   - the kcal of those foods.
Deterministic, no model call, no database. Data, not copy (R-043): food names are catalog DATA; the unit words and every sentence live in ``sedi_copy`` (``today.food.*``)."""
from __future__ import annotations

import re
from typing import Optional

TABLE_VERSION = "food_energy_v1"
ALLERGENS = frozenset({"nuts", "dairy", "gluten", "egg", "fish", "soy", "sesame"})
UNITS = frozenset({"plate", "piece", "cup", "glass", "spoon", "slice", "handful", "bowl", "skewer", "can", "serving"})
KINDS = frozenset({"meal", "side", "snack", "fruit", "drink", "protein", "staple"})

# (id, "fa|alias", "ar|alias", "en|alias", unit, grams, kcal, kind, flags, allergens)   flags: d = healthy calorie-dense, l = light (low energy per portion)
_ROWS = (
    # ---- Iranian mains ----
    ("polo", "برنج|پلو|چلو", "أرز", "rice|plain rice", "plate", 200, 260, "staple", "", ""),
    ("chelo_kabab_koobideh", "چلو کباب کوبیده|کباب کوبیده", "تشيلو كباب كوبيدة", "rice with koobideh kebab|koobideh", "serving", 450, 850, "meal", "", ""),
    ("chelo_jujeh", "چلو جوجه کباب|جوجه کباب", "تشيلو جوجة كباب", "rice with chicken kebab|jujeh kebab", "serving", 450, 700, "meal", "", ""),
    ("ghormeh_sabzi", "قورمه سبزی|قورمه‌سبزی", "قورمة سبزي", "ghormeh sabzi|herb stew", "serving", 450, 650, "meal", "", ""),
    ("gheymeh", "قیمه", "قيمة", "gheymeh|split pea stew", "serving", 450, 750, "meal", "", ""),
    ("fesenjan", "فسنجان", "فسنجان", "fesenjan|walnut pomegranate stew", "serving", 450, 800, "meal", "d", "nuts"),
    ("abgoosht", "آبگوشت|دیزی", "آبكوشت", "abgoosht|dizi", "serving", 600, 650, "meal", "", "gluten"),
    ("ash_reshteh", "آش رشته", "آش رشته", "ash reshteh|noodle soup", "bowl", 300, 250, "meal", "", "gluten"),
    ("adasi", "عدسی|سوپ عدس", "شوربة عدس", "lentil soup", "bowl", 300, 230, "meal", "l", ""),
    ("kookoo_sabzi", "کوکو سبزی", "كوكو سبزي", "kookoo sabzi|herb frittata", "slice", 100, 150, "side", "", "egg"),
    ("kashk_bademjan", "کشک بادمجان", "كشك باذنجان", "kashk bademjan|eggplant dip", "serving", 150, 200, "side", "", "dairy"),
    ("mirza_ghasemi", "میرزا قاسمی|میرزاقاسمی", "ميرزا قاسمي", "mirza ghasemi|smoky eggplant", "serving", 150, 220, "side", "", "egg"),
    ("omelette", "املت", "أومليت", "omelette|omelet", "serving", 150, 250, "meal", "", "egg"),
    ("fried_eggs", "نیمرو", "بيض مقلي", "fried eggs", "serving", 100, 200, "meal", "", "egg"),
    ("boiled_egg", "تخم مرغ آب پز|تخم‌مرغ آب‌پز|تخم مرغ", "بيضة مسلوقة|بيضة|بيض", "boiled egg|eggs|egg", "piece", 50, 75, "protein", "l", "egg"),
    ("macaroni", "ماکارونی", "معكرونة", "macaroni|pasta", "plate", 300, 450, "meal", "", "gluten"),
    ("pizza_slice", "پیتزا", "بيتزا", "pizza", "slice", 110, 280, "meal", "", "gluten|dairy"),
    ("sandwich_chicken", "ساندویچ مرغ", "ساندويتش دجاج", "chicken sandwich", "piece", 250, 450, "meal", "", "gluten"),
    ("falafel_sandwich", "ساندویچ فلافل|فلافل", "فلافل", "falafel sandwich|falafel", "piece", 250, 480, "meal", "", "gluten|sesame"),
    ("halim", "حلیم", "حليم", "halim|wheat porridge", "bowl", 300, 300, "meal", "d", "gluten"),
    ("fereni", "فرنی", "فرني", "fereni|rice pudding", "bowl", 200, 250, "meal", "", "dairy"),
    ("oatmeal", "جو دوسر|بلغور جو", "شوفان", "oatmeal|oats", "cup", 240, 160, "meal", "d", "gluten"),
    ("potato_boiled", "سیب زمینی آب پز|سیب‌زمینی", "بطاطس مسلوقة", "boiled potato|potato", "piece", 170, 130, "staple", "", ""),
    ("beans_cooked", "لوبیا|لوبیا پخته", "فاصوليا", "cooked beans|beans", "cup", 170, 230, "staple", "d", ""),
    ("chickpeas_cooked", "نخود|نخود پخته", "حمص", "chickpeas", "cup", 160, 270, "staple", "d", ""),
    ("lentils_cooked", "عدس پخته", "عدس مطبوخ", "cooked lentils", "cup", 200, 230, "staple", "d", ""),
    # ---- proteins ----
    ("chicken_breast", "سینه مرغ|مرغ گریل", "صدر دجاج", "grilled chicken breast|chicken", "serving", 120, 200, "protein", "l", ""),
    ("salmon", "ماهی سالمون|سالمون", "سلمون", "salmon", "serving", 120, 250, "protein", "d", "fish"),
    ("white_fish", "ماهی سفید|ماهی", "سمك أبيض", "white fish|fish", "serving", 120, 130, "protein", "l", "fish"),
    ("tuna_can", "تن ماهی|تن", "تونة", "tuna", "can", 120, 130, "protein", "l", "fish"),
    ("beef_kebab", "گوشت کبابی|گوشت", "لحم مشوي", "grilled beef|beef", "serving", 100, 250, "protein", "", ""),
    ("shrimp", "میگو", "جمبري", "shrimp", "serving", 120, 120, "protein", "l", "fish"),
    ("tofu", "توفو", "توفو", "tofu", "serving", 120, 100, "protein", "l", "soy"),
    # ---- bread ----
    ("sangak", "نان سنگک|سنگک", "خبز سنكك", "sangak bread|sangak", "piece", 100, 250, "staple", "", "gluten"),
    ("lavash", "نان لواش|لواش", "خبز لواش", "lavash bread|lavash", "piece", 40, 110, "staple", "", "gluten"),
    ("barbari", "نان بربری|بربری", "خبز بربري", "barbari bread|barbari", "slice", 100, 260, "staple", "", "gluten|sesame"),
    ("taftoon", "نان تافتون|تافتون", "خبز تافتون", "taftoon bread|taftoon", "piece", 80, 220, "staple", "", "gluten"),
    ("whole_bread", "نان جو|نان سبوس دار|نان", "خبز أسمر", "whole wheat bread|bread", "slice", 40, 100, "staple", "", "gluten"),
    # ---- dairy ----
    ("cheese_feta", "پنیر|پنیر سفید", "جبنة", "cheese|feta", "slice", 30, 80, "side", "", "dairy"),
    ("yogurt", "ماست", "لبن", "yogurt|yoghurt", "cup", 200, 120, "side", "d", "dairy"),
    ("doogh", "دوغ", "دوغ", "doogh|yogurt drink", "glass", 250, 50, "drink", "l", "dairy"),
    ("milk", "شیر", "حليب", "milk", "glass", 250, 150, "drink", "d", "dairy"),
    ("kefir", "کفیر", "كفير", "kefir", "glass", 250, 110, "drink", "", "dairy"),
    # ---- nuts, seeds, dried fruit, fats ----
    ("walnut", "گردو", "جوز", "walnuts|walnut", "handful", 30, 195, "snack", "d", "nuts"),
    ("almond", "بادام", "لوز", "almonds|almond", "handful", 30, 175, "snack", "d", "nuts"),
    ("pistachio", "پسته", "فستق", "pistachios|pistachio", "handful", 30, 170, "snack", "d", "nuts"),
    ("hazelnut", "فندق", "بندق", "hazelnuts|hazelnut", "handful", 30, 185, "snack", "d", "nuts"),
    ("peanut", "بادام زمینی", "فول سوداني", "peanuts|peanut", "handful", 30, 175, "snack", "d", "nuts"),
    ("mixed_nuts", "آجیل|مغزها", "مكسرات", "mixed nuts|nuts", "handful", 30, 180, "snack", "d", "nuts"),
    ("sunflower_seeds", "تخمه آفتابگردان|تخمه", "بذور عباد الشمس", "sunflower seeds", "handful", 30, 175, "snack", "d", ""),
    ("pumpkin_seeds", "تخمه کدو", "بذور القرع", "pumpkin seeds", "handful", 30, 160, "snack", "d", ""),
    ("dates", "خرما", "تمر|تمرة", "dates|date", "piece", 10, 25, "snack", "d", ""),
    ("raisins", "کشمش", "زبيب", "raisins|raisin", "handful", 30, 90, "snack", "d", ""),
    ("dried_apricot", "برگه زردآلو|زردآلو خشک", "مشمش مجفف", "dried apricots", "handful", 30, 70, "snack", "d", ""),
    ("dried_fig", "انجیر خشک", "تين مجفف", "dried figs", "handful", 30, 75, "snack", "d", ""),
    ("peanut_butter", "کره بادام زمینی", "زبدة الفول السوداني", "peanut butter", "spoon", 16, 95, "side", "d", "nuts"),
    ("olive_oil", "روغن زیتون", "زيت الزيتون", "olive oil", "spoon", 14, 120, "side", "d", ""),
    ("honey", "عسل", "عسل", "honey", "spoon", 20, 60, "side", "", ""),
    ("tahini", "ارده|ارده کنجد", "طحينة", "tahini", "spoon", 15, 90, "side", "d", "sesame"),
    ("avocado", "آووکادو", "أفوكادو", "avocado", "piece", 100, 160, "fruit", "d", ""),
    # ---- fruit & vegetables ----
    ("banana", "موز", "موز|موزة", "bananas|banana", "piece", 120, 105, "fruit", "d", ""),
    ("apple", "سیب", "تفاح|تفاحة", "apples|apple", "piece", 180, 95, "fruit", "l", ""),
    ("orange", "پرتقال", "برتقال|برتقالة", "oranges|orange", "piece", 150, 62, "fruit", "l", ""),
    ("grapes", "انگور", "عنب", "grapes", "cup", 150, 100, "fruit", "", ""),
    ("watermelon", "هندوانه", "بطيخ", "watermelon", "slice", 280, 85, "fruit", "l", ""),
    ("melon", "خربزه|طالبی", "شمام", "melon|cantaloupe", "slice", 200, 70, "fruit", "l", ""),
    ("pomegranate", "انار", "رمان", "pomegranate", "cup", 175, 130, "fruit", "", ""),
    ("pear", "گلابی", "كمثرى", "pear", "piece", 180, 100, "fruit", "l", ""),
    ("peach", "هلو", "خوخ", "peach", "piece", 150, 60, "fruit", "l", ""),
    ("kiwi", "کیوی", "كيوي", "kiwi", "piece", 75, 45, "fruit", "l", ""),
    ("strawberry", "توت فرنگی", "فراولة", "strawberries|strawberry", "cup", 150, 50, "fruit", "l", ""),
    ("cucumber", "خیار", "خيار", "cucumber", "piece", 100, 15, "fruit", "l", ""),
    ("tomato", "گوجه فرنگی|گوجه", "طماطم", "tomato", "piece", 120, 22, "fruit", "l", ""),
    ("salad_shirazi", "سالاد شیرازی", "سلطة شيرازي", "shirazi salad", "bowl", 200, 70, "side", "l", ""),
    ("salad_olivieh", "سالاد الویه", "سلطة أوليفيه", "olivieh salad", "serving", 150, 330, "side", "", "egg"),
    ("carrot", "هویج", "جزر", "carrot", "piece", 70, 30, "fruit", "l", ""),
    # ---- sweets, drinks ----
    ("dark_chocolate", "شکلات تلخ", "شوكولاتة داكنة", "dark chocolate", "piece", 30, 170, "snack", "d", "dairy"),
    ("cake_slice", "کیک", "كعكة", "cake", "slice", 80, 300, "snack", "", "gluten|egg|dairy"),
    ("biscuit", "بیسکویت", "بسكويت", "biscuit|cookie", "piece", 10, 50, "snack", "", "gluten"),
    ("ice_cream", "بستنی", "آيس كريم", "ice cream", "serving", 70, 140, "snack", "", "dairy"),
    ("zoolbia_bamieh", "زولبیا بامیه|زولبیا", "زلابية", "zoolbia bamieh|zoolbia", "piece", 40, 150, "snack", "", "gluten"),
    ("gaz_sohan", "گز|سوهان", "غز", "gaz|sohan", "piece", 20, 90, "snack", "", "nuts"),
    ("juice", "آب میوه|آبمیوه", "عصير", "fruit juice|juice", "glass", 250, 110, "drink", "", ""),
    ("soda", "نوشابه", "مشروب غازي", "soda|soft drink", "can", 330, 140, "drink", "", ""),
    ("tea_sweet", "چای شیرین|چای", "شاي بالسكر", "sweet tea|tea", "glass", 200, 40, "drink", "l", ""),
    ("smoothie_banana_milk", "اسموتی موز و شیر|اسموتی", "سموثي موز وحليب", "banana milk smoothie|smoothie", "glass", 300, 250, "drink", "d", "dairy"),
    ("protein_shake", "شیک پروتئین|پروتئین", "مشروب بروتين", "protein shake", "glass", 300, 200, "drink", "d", "dairy"),
    ("sharbat_sekanjabin", "سکنجبین|شربت", "سكنجبين", "sekanjabin|syrup drink", "glass", 250, 90, "drink", "", ""),
)

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_QTY_WORDS = {
    "fa": {"یک": 1.0, "یه": 1.0, "دو": 2.0, "سه": 3.0, "چهار": 4.0, "پنج": 5.0, "نیم": 0.5, "نصف": 0.5, "یک و نیم": 1.5, "دو تا": 2.0, "سه تا": 3.0},
    "en": {"a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "half": 0.5, "a half": 0.5},
    "ar": {"واحد": 1.0, "واحدة": 1.0, "اثنين": 2.0, "اثنتين": 2.0, "ثلاث": 3.0, "ثلاثة": 3.0, "نصف": 0.5},
}


def _fold(text: str) -> str:
    from backend.app.services.i5.specialty_lexicon import fold

    return fold(str(text or "").translate(_DIGITS))


def _build() -> tuple[dict, dict]:
    foods: dict[str, dict] = {}
    for fid, fa, ar, en, unit, grams, kcal, kind, flags, allergens in _ROWS:
        foods[fid] = {
            "id": fid, "unit": unit, "grams": grams, "kcal": kcal, "kind": kind, "dense": "d" in flags, "light": "l" in flags,
            "allergens": frozenset(a for a in allergens.split("|") if a),
            "names": {"fa": fa.split("|")[0], "ar": ar.split("|")[0], "en": en.split("|")[0]},
            "aliases": {"fa": fa.split("|"), "ar": ar.split("|"), "en": en.split("|")},
        }
    return foods, {}


FOODS, _ = _build()
_RX: Optional[list] = None


def catalog() -> list[dict]:
    return list(FOODS.values())


def name(food_id: str, lang: str) -> str:
    f = FOODS.get(food_id)
    return f["names"].get(lang if lang in ("fa", "ar", "en") else "fa", f["names"]["en"]) if f else ""


def kcal_of(food_id: str, qty: float = 1.0) -> int:
    f = FOODS.get(food_id)
    return int(round(f["kcal"] * float(qty), -1 if f["kcal"] * float(qty) >= 100 else 0)) if f else 0


def _compile() -> list[tuple[str, "re.Pattern"]]:
    letters = "ء-غف-يٮ-ۓ"
    out = []
    for f in FOODS.values():
        words = {_fold(a) for al in f["aliases"].values() for a in al if a}
        body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in sorted(words, key=len, reverse=True))
        out.append((f["id"], re.compile(r"(?<![a-z" + letters + r"])(?:و)?(?:" + body + r")(?![a-z" + letters + r"])")))  # «وطماطم» = «و» + tomato (Arabic / Persian «and»)
    return out


# the units a user may name before a food -> the catalog unit it means (Codex P2, PR 251: «۲ قاشق برنج» is two SPOONS, never two plates; «2 slices of bread» needs «of»)
_UNIT_WORDS = {
    "plate": ("بشقاب", "plate", "plates", "طبق"), "serving": ("پرس", "serving", "servings", "حصة", "حصه"), "piece": ("عدد", "تا", "piece", "pieces", "حبة", "حبه"),
    "glass": ("لیوان", "glass", "glasses", "كأس", "كاس"), "bowl": ("کاسه", "bowl", "bowls", "وعاء"), "spoon": ("قاشق", "spoon", "spoons", "spoonful", "spoonfuls", "tablespoon",
                                                                                                  "tablespoons", "tbsp", "ملعقة", "ملعقه"),
    "slice": ("تکه", "برش", "slice", "slices", "شريحة", "شريحه"), "handful": ("مشت", "handful", "handfuls", "حفنة", "حفنه"), "skewer": ("سیخ", "skewer", "skewers", "سيخ"),
    "can": ("قوطی", "can", "cans", "علبة", "علبه"), "cup": ("پیمانه", "فنجان", "cup", "cups", "كوب"),
}
# grams of the units that are SIZES (a spoon is 15 g whatever it holds); count-like units (piece / slice / skewer / can / serving) mean «that many of the food's own portion»
UNIT_GRAMS = {"spoon": 15.0, "handful": 30.0, "glass": 250.0, "cup": 200.0, "bowl": 300.0, "plate": 250.0}
_NUM_WORDS = {w: v for words in _QTY_WORDS.values() for w, v in words.items()}
_QTY_RX: Optional["re.Pattern"] = None
_UNIT_OF: dict = {}


def _qty_pattern() -> "re.Pattern":
    global _QTY_RX
    if _QTY_RX is None:
        for unit, words in _UNIT_WORDS.items():
            for w in words:
                _UNIT_OF[_fold(w)] = unit
        nums = "|".join(re.escape(_fold(w)).replace(r"\ ", r"\s+") for w in sorted(_NUM_WORDS, key=len, reverse=True))
        units = "|".join(re.escape(w) for w in sorted(_UNIT_OF, key=len, reverse=True))
        _QTY_RX = re.compile(r"(?P<num>\d+(?:[.,]\d+)?|" + nums + r")\s*(?P<unit>" + units + r")?\s*(?:of|از)?\s*$")
    return _QTY_RX


def _quantity(before: str, food: dict) -> float:
    """How many of the food's own PORTIONS the words right before its name mean: «۲ بشقاب برنج» 2, «۲ قاشق برنج» 2 spoons = 30 g of a 200 g plate, «دو تا سیب» 2, default 1."""
    m = _qty_pattern().search(before)
    if not m:
        return 1.0
    raw = m.group("num")
    try:
        n = float(raw.replace(",", ".")) if raw[0].isdigit() else float(_NUM_WORDS[next(w for w in _NUM_WORDS if _fold(w) == raw)])
    except (ValueError, StopIteration, KeyError):
        return 1.0
    unit = _UNIT_OF.get(m.group("unit") or "")
    if unit and unit != food["unit"] and unit in UNIT_GRAMS and food["grams"]:
        n = n * UNIT_GRAMS[unit] / float(food["grams"])  # a different SIZE unit: convert through grams (a spoon of rice is not a plate of rice)
    return round(max(0.1, min(10.0, n)), 2)


def find(text: Optional[str]) -> list[dict]:
    """The foods a sentence names, longest names first, never overlapping: [{food, qty}] in order of appearance (qty in the food's own portions, see ``_quantity``)."""
    global _RX
    try:
        if _RX is None:
            _RX = _compile()
        t = _fold(text or "")
        taken: list[tuple[int, int, str]] = []
        hits: list[tuple[int, int, str]] = []
        for fid, rx in _RX:
            for m in rx.finditer(t):
                hits.append((m.start(), m.end(), fid))
        for s, e, fid in sorted(hits, key=lambda h: (-(h[1] - h[0]), h[0])):
            if all(e <= ts or s >= te for ts, te, _ in taken):
                taken.append((s, e, fid))
        return [{"food": fid, "qty": _quantity(t[max(0, s - 28):s].strip(), FOODS[fid])} for s, e, fid in sorted(taken)]
    except Exception:  # noqa: BLE001
        return []


def energy(items: list[dict]) -> int:
    """Total approximate kcal of [{food, qty}] (rounded to 10 above 100)."""
    total = sum(FOODS[i["food"]]["kcal"] * float(i.get("qty") or 1.0) for i in items if i.get("food") in FOODS)
    return int(round(total, -1)) if total >= 100 else int(round(total))


# ---- «what should I eat» -------------------------------------------------------------------------------------------------------------------------------
QTYS = (0.5, 1.0, 1.5, 2.0, 3.0)
TOLERANCE = 0.18


def _fits(food: dict, target: float) -> Optional[float]:
    """The portion count (0.5 .. 3) that brings the food within TOLERANCE of ``target`` kcal, closest first; None when none does."""
    best = None
    for q in QTYS:
        gap = abs(food["kcal"] * q - target) / target
        if gap <= TOLERANCE and (best is None or gap < best[0]):
            best = (gap, q)
    return best[1] if best else None


def options(kcal: Optional[float], *, allergens: Optional[set] = None, prefer: Optional[list] = None, goal: str = "maintain", count: int = 4) -> list[dict]:
    """[{food, qty, kcal}] - real foods whose portion(s) fill about ``kcal``: the user's own foods first (at most two), healthy calorie-dense foods first for gain / fill,
    light ones for a reduction; at most two of a kind; never an allergen the user named. [] when nothing honest fits (e.g. kcal < 20)."""
    try:
        if not kcal or not (20 <= float(kcal) <= 2500):
            return []
        blocked = set(allergens or ())
        pool = [f for f in FOODS.values() if not (f["allergens"] & blocked)]
        scored = []
        for f in pool:
            q = _fits(f, float(kcal))
            if q is None:
                continue
            if goal == "lose" and f["kind"] == "snack" and not f["dense"]:
                continue  # a reduction is never served cake / biscuits / ice cream
            own = 0 if f["id"] in (prefer or []) else 1
            lean = (0 if f["dense"] else 1) if goal == "gain" else (0 if f["light"] else 1) if goal == "lose" else (0 if f["dense"] or f["light"] else 1)
            many = 1 if q > 2 else 0  # three plates of one thing is not a suggestion
            scored.append((own, many, lean, abs(f["kcal"] * q - kcal), f["id"], q, f))
        scored.sort(key=lambda r: r[:5])
        out, per_kind = [], {}
        for own, _many, _lean, _gap, fid, q, f in scored:
            if per_kind.get(f["kind"], 0) >= 2:
                continue
            per_kind[f["kind"]] = per_kind.get(f["kind"], 0) + 1
            out.append({"food": fid, "qty": q, "kcal": int(round(f["kcal"] * q, -1 if f["kcal"] * q >= 100 else 0))})
            if len(out) >= count:
                break
        return out
    except Exception:  # noqa: BLE001
        return []
