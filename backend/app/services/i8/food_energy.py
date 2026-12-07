"""R-133 P2b (Javad 2026-12-04, am.4/am.5/am.7/am.8): the FOOD-ENERGY table - the REAL foods behind every calorie number.

One versioned table of about a hundred and fifty foods Iranian users actually eat (meals, bread, fruit, nuts, dairy, cakes and sweets, jam / butter / honey / tahini / grape molasses, ice cream, salads), each with a usual PORTION and its APPROXIMATE energy (kcal per portion;
staples from USDA-style averages, Iranian dishes are typical home/restaurant servings - always shown as «حدود / about»). Everything the user can ask for is computed from it:
  * ``options``  - real foods + portions that fill about N kcal, healthy calorie-dense ones first for «gain / fill», light ones when the room is small, never an allergen the
                   user told us about, the foods the user already eats first;
  * ``find``     - the foods a free sentence names («قورمه سبزی با برنج») with a count («دو بشقاب»);
  * ``energy``   - the kcal of those foods.
Deterministic, no model call, no database. Data, not copy (R-043): food names are catalog DATA; the unit words and every sentence live in ``sedi_copy`` (``today.food.*``)."""
from __future__ import annotations

import re
from typing import Optional

TABLE_VERSION = "food_energy_v2"
ALLERGENS = frozenset({"nuts", "dairy", "gluten", "egg", "fish", "soy", "sesame"})
UNITS = frozenset({"plate", "piece", "cup", "glass", "spoon", "slice", "handful", "bowl", "skewer", "can", "serving"})
KINDS = frozenset({"meal", "side", "snack", "fruit", "drink", "protein", "staple", "sweet", "spread"})
TREATS = frozenset({"sweet", "spread"})  # am.8: cakes / ice cream / jam / butter / honey / tahini ... are real suggestions, but never for a reduction goal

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
    ("peanut_butter", "کره بادام زمینی", "زبدة الفول السوداني", "peanut butter", "spoon", 16, 95, "spread", "d", "nuts"),
    ("olive_oil", "روغن زیتون", "زيت الزيتون", "olive oil", "spoon", 14, 120, "side", "d", ""),
    ("honey", "عسل", "عسل", "honey", "spoon", 20, 60, "spread", "", ""),
    ("tahini", "ارده|ارده کنجد", "طحينة", "tahini", "spoon", 15, 90, "spread", "d", "sesame"),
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
    ("cake_slice", "کیک", "كعكة", "cake", "slice", 80, 300, "sweet", "", "gluten|egg|dairy"),
    ("biscuit", "بیسکویت", "بسكويت", "biscuit|cookie", "piece", 10, 50, "sweet", "", "gluten"),
    ("ice_cream", "بستنی", "آيس كريم", "ice cream", "serving", 70, 140, "sweet", "", "dairy"),
    ("zoolbia_bamieh", "زولبیا بامیه|زولبیا", "زلابية", "zoolbia bamieh|zoolbia", "piece", 40, 150, "sweet", "", "gluten"),
    ("gaz_sohan", "گز|سوهان", "غز", "gaz|sohan", "piece", 20, 90, "sweet", "", "nuts"),
    ("juice", "آب میوه|آبمیوه", "عصير", "fruit juice|juice", "glass", 250, 110, "drink", "", ""),
    ("soda", "نوشابه", "مشروب غازي", "soda|soft drink", "can", 330, 140, "drink", "", ""),
    ("tea_sweet", "چای شیرین|چای با شکر|چای قند", "شاي بالسكر", "sweet tea|tea with sugar", "glass", 200, 40, "drink", "l", ""),
    ("smoothie_banana_milk", "اسموتی موز و شیر|اسموتی", "سموثي موز وحليب", "banana milk smoothie|smoothie", "glass", 300, 250, "drink", "d", "dairy"),
    ("protein_shake", "شیک پروتئین|پروتئین", "مشروب بروتين", "protein shake", "glass", 300, 200, "drink", "d", "dairy"),
    ("sharbat_sekanjabin", "سکنجبین", "سكنجبين", "sekanjabin|syrup drink", "glass", 250, 90, "drink", "", ""),
    # ---- am.8 (Javad): not only meals - cakes, sweets, ice cream, jam, butter, honey, tahini, grape molasses, dates, salads, ordinary fruits ----
    ("cream_cake", "کیک خامه‌ای|کیک خامه ای", "كعكة بالكريمة", "cream cake", "slice", 100, 350, "sweet", "", "gluten|egg|dairy"),
    ("cupcake", "کاپ کیک|کاپ‌کیک", "كب كيك", "cupcake", "piece", 70, 270, "sweet", "", "gluten|egg|dairy"),
    ("brownie", "براونی", "براوني", "brownie", "piece", 60, 250, "sweet", "", "gluten|egg|dairy"),
    ("donut", "دونات", "دونات", "donut|doughnut", "piece", 60, 250, "sweet", "", "gluten|egg|dairy"),
    ("cream_puff", "نان خامه‌ای|نان خامه ای", "خبز بالكريمة", "cream puff|cream roll", "piece", 80, 280, "sweet", "", "gluten|egg|dairy"),
    ("croissant", "کروسان", "كرواسون", "croissant", "piece", 60, 230, "sweet", "", "gluten|dairy"),
    ("choc_cookie", "کوکی شکلاتی|کوکی", "كوكيز", "chocolate cookie|chocolate chip cookie|cookies", "piece", 30, 150, "sweet", "", "gluten|egg|dairy"),
    ("wafer", "ویفر", "ويفر", "wafer", "piece", 20, 100, "sweet", "", "gluten|dairy"),
    ("milk_chocolate", "شکلات شیری|شکلات", "شوكولاتة بالحليب|شوكولاتة", "milk chocolate|chocolate bar|chocolate", "piece", 30, 160, "sweet", "", "dairy"),
    ("halva", "حلوا|حلوای شکری", "حلاوة", "halva|halwa", "slice", 50, 230, "sweet", "", "gluten"),
    ("halva_ardeh", "حلوا ارده", "حلاوة طحينية", "tahini halva", "slice", 40, 220, "sweet", "", "sesame"),
    ("baklava", "باقلوا", "بقلاوة", "baklava", "piece", 40, 190, "sweet", "", "nuts|gluten"),
    ("bastani_sonati", "بستنی سنتی|بستنی زعفرانی", "آيس كريم تقليدي", "saffron ice cream|traditional ice cream", "serving", 100, 190, "sweet", "", "dairy|nuts"),
    ("faloodeh", "فالوده", "فالوذج", "faloodeh|persian sorbet", "serving", 200, 190, "sweet", "", ""),
    ("nokhodchi", "نان نخودچی|شیرینی نخودچی", "حلوى الحمص", "chickpea cookie|nokhodchi", "piece", 15, 70, "sweet", "", ""),
    ("pashmak", "پشمک", "حلاوة الغزل", "persian cotton candy|pashmak", "handful", 30, 115, "sweet", "", "gluten"),
    ("lavashak", "لواشک", "لواشك", "fruit leather|lavashak", "piece", 20, 55, "sweet", "", ""),
    ("sholeh_zard", "شله زرد", "شله زرد", "sholeh zard|saffron rice pudding", "bowl", 200, 300, "sweet", "", "nuts"),
    ("ranginak", "رنگینک", "رنگينك", "ranginak|date and walnut pastry", "serving", 100, 350, "sweet", "", "nuts|gluten|dairy"),
    ("bread_butter_jam", "نان کره مربا|نان و کره و مربا|لقمه کره و مربا", "خبز بالزبدة والمربى", "bread with butter and jam", "piece", 90, 270, "sweet", "", "gluten|dairy"),
    ("bread_butter_honey", "نان کره عسل|نان و کره و عسل", "خبز بالزبدة والعسل", "bread with butter and honey", "piece", 90, 260, "sweet", "", "gluten|dairy"),
    ("bread_tahini_molasses", "نان ارده شیره|نان و ارده و شیره", "خبز بالطحينة والدبس", "bread with tahini and molasses", "piece", 100, 330, "sweet", "", "gluten|sesame"),
    # spreads and toppings
    ("butter", "کره", "زبدة", "butter", "spoon", 14, 100, "spread", "", "dairy"),
    ("jam", "مربا", "مربى", "jam|marmalade|jelly", "spoon", 20, 50, "spread", "", ""),
    ("grape_molasses", "شیره انگور|دوشاب", "دبس العنب|دبس", "grape molasses|grape syrup|dooshab", "spoon", 20, 55, "spread", "", ""),
    ("date_syrup", "شیره خرما|رب خرما", "دبس التمر", "date syrup|date molasses", "spoon", 20, 60, "spread", "", ""),
    ("tahini_molasses", "ارده شیره|ارده و شیره|ارده‌شیره", "طحينة ودبس", "tahini and molasses", "spoon", 25, 125, "spread", "d", "sesame"),
    ("cream_cheese", "پنیر خامه‌ای|پنیر خامه ای", "جبنة كريمية", "cream cheese", "spoon", 20, 70, "spread", "", "dairy"),
    ("kaymak", "سرشیر|قیمر", "قشطة", "clotted cream|qeymar", "spoon", 20, 90, "spread", "", "dairy"),
    ("choc_spread", "شکلات صبحانه|نوتلا", "نوتيلا", "chocolate spread|nutella", "spoon", 20, 105, "spread", "", "nuts|dairy"),
    # breakfast combinations and more dishes
    ("bread_cheese_herbs", "نان پنیر سبزی|نان و پنیر و سبزی", "خبز وجبنة وخضار", "bread cheese and herbs", "piece", 110, 240, "meal", "", "gluten|dairy"),
    ("bread_cheese_walnut", "نان پنیر گردو|نان و پنیر و گردو", "خبز وجبنة وجوز", "bread cheese and walnut", "piece", 120, 330, "meal", "d", "gluten|dairy|nuts"),
    ("tahchin", "ته چین|ته‌چین", "تهچين", "tahchin|saffron rice cake", "serving", 300, 620, "meal", "", "egg|dairy"),
    ("zereshk_polo", "زرشک پلو با مرغ|زرشک پلو", "زرشك بولو", "barberry rice with chicken|zereshk polo", "serving", 450, 750, "meal", "", ""),
    ("baghali_polo", "باقالی پلو", "باقلاء بولو", "dill and broad bean rice|baghali polo", "serving", 400, 650, "meal", "", ""),
    ("dolmeh", "دلمه|دلمه برگ مو", "دولمة", "dolmeh|stuffed grape leaves", "serving", 150, 220, "meal", "", ""),
    ("fries", "سیب زمینی سرخ کرده|سیب‌زمینی سرخ‌کرده|فرنچ فرایز", "بطاطس مقلية", "french fries|fries", "serving", 120, 380, "side", "", ""),
    ("cornflakes", "کورن فلکس|غلات صبحانه", "رقائق الذرة", "cornflakes|breakfast cereal", "cup", 40, 150, "meal", "", "gluten"),
    ("granola", "گرانولا", "غرانولا", "granola", "handful", 30, 135, "snack", "d", "gluten|nuts"),
    ("chips", "چیپس", "شيبس", "potato chips|chips", "handful", 30, 160, "snack", "", ""),
    ("puffy", "پفک", "شيبس الذرة", "cheese puffs|puffy", "handful", 30, 150, "snack", "", ""),
    ("popcorn", "ذرت بو داده|پاپ کورن", "فشار", "popcorn", "serving", 30, 120, "snack", "", ""),
    # salads, ordinary and dried fruit, more drinks
    ("salad_lettuce", "سالاد کاهو|کاهو", "سلطة خس|خس", "lettuce salad|green salad|lettuce", "bowl", 150, 45, "side", "l", ""),
    ("salad_season", "سالاد فصل|سالاد سبزیجات", "سلطة خضار", "garden salad|vegetable salad", "bowl", 200, 120, "side", "l", ""),
    ("fig_fresh", "انجیر", "تين", "figs|fig", "piece", 50, 40, "fruit", "", ""),
    ("plum", "آلو|گوجه سبز", "إجاص", "plums|plum", "piece", 60, 30, "fruit", "l", ""),
    ("apricot", "زردآلو", "مشمش", "apricots|apricot", "piece", 40, 20, "fruit", "l", ""),
    ("cherry", "گیلاس", "كرز", "cherries|cherry", "cup", 150, 95, "fruit", "", ""),
    ("sour_cherry", "آلبالو", "كرز حامض", "sour cherries|sour cherry", "cup", 150, 75, "fruit", "l", ""),
    ("mulberry", "توت", "توت", "mulberries|mulberry", "cup", 140, 60, "fruit", "l", ""),
    ("tangerine", "نارنگی", "يوسفي", "tangerines|tangerine|mandarin", "piece", 90, 40, "fruit", "l", ""),
    ("grapefruit", "گریپ فروت", "جريب فروت", "grapefruit", "piece", 230, 90, "fruit", "l", ""),
    ("persimmon", "خرمالو", "كاكا", "persimmon", "piece", 170, 120, "fruit", "", ""),
    ("pineapple", "آناناس", "أناناس", "pineapple", "slice", 100, 50, "fruit", "l", ""),
    ("mango", "انبه", "مانجو", "mango|mangoes", "cup", 165, 100, "fruit", "", ""),
    ("fruit_salad", "سالاد میوه", "سلطة فواكه", "fruit salad", "bowl", 200, 120, "fruit", "", ""),
    ("dried_mulberry", "توت خشک", "توت مجفف", "dried mulberries", "handful", 30, 90, "snack", "d", ""),
    ("dried_plum", "آلو خشک|آلو بخارا|برگه آلو", "برقوق مجفف", "prunes|dried plums", "handful", 30, 70, "snack", "d", ""),
    ("milkshake", "میلک شیک", "ميلك شيك", "milkshake", "glass", 300, 320, "drink", "", "dairy"),
    ("hot_chocolate", "شکلات داغ", "شوكولاتة ساخنة", "hot chocolate", "glass", 250, 190, "drink", "", "dairy"),
    ("latte", "شیر قهوه|لاته", "لاتيه", "latte|milk coffee", "glass", 300, 150, "drink", "", "dairy"),
    # ---- am.9 (Javad): breakfast cheese + egg + milk, afternoon snack cheese + cucumber + tomato + walnut, tea / coffee / traditional teas / herbal distillates ----
    ("egg_cheese_plate", "تخم مرغ و پنیر|پنیر و تخم مرغ", "بيض وجبنة", "eggs and cheese|cheese and eggs", "serving", 200, 330, "meal", "", "egg|dairy"),
    ("breakfast_cheese_egg_milk", "صبحانه پنیر و تخم مرغ و شیر|پنیر و تخم مرغ و شیر|پنیر تخم مرغ و شیر", "إفطار جبن وبيض وحليب", "cheese egg and milk breakfast|cheese eggs and milk", "serving", 450, 460, "meal", "", "egg|dairy"),
    ("cheese_cucumber_tomato_walnut", "پنیر و خیار و گوجه و گردو|پنیر خیار گوجه گردو", "جبنة وخيار وطماطم وجوز", "cheese cucumber tomato and walnut", "serving", 250, 330, "snack", "d", "dairy|nuts"),
    ("cheese_cucumber_tomato", "پنیر و خیار و گوجه|پنیر خیار گوجه", "جبنة وخيار وطماطم", "cheese cucumber and tomato", "serving", 250, 140, "side", "l", "dairy"),
    ("cheese_cucumber", "پنیر و خیار", "جبنة وخيار", "cheese and cucumber", "serving", 150, 100, "side", "l", "dairy"),
    ("cheese_walnut", "پنیر و گردو", "جبنة وجوز", "cheese and walnut", "serving", 60, 275, "snack", "d", "dairy|nuts"),
    ("tea_plain", "چای ساده|چای بدون شکر|چای", "شاي|شاي بدون سكر", "plain tea|tea", "glass", 200, 10, "drink", "l", ""),
    ("tea_milk", "چای شیر|چای با شیر", "شاي بالحليب", "milk tea|tea with milk", "glass", 200, 70, "drink", "", "dairy"),
    ("coffee_black", "قهوه|قهوه تلخ|قهوه ترک|اسپرسو", "قهوة|قهوة تركية|إسبريسو", "black coffee|coffee|espresso|turkish coffee", "cup", 120, 10, "drink", "l", ""),
    ("coffee_instant", "نسکافه|قهوه فوری", "نسكافيه", "instant coffee|nescafe", "glass", 200, 60, "drink", "", ""),
    ("cappuccino", "کاپوچینو", "كابتشينو", "cappuccino", "glass", 200, 120, "drink", "", "dairy"),
    ("green_tea", "چای سبز", "شاي أخضر", "green tea", "glass", 200, 10, "drink", "l", ""),
    ("sour_tea", "چای ترش", "كركديه", "hibiscus tea|sour tea", "glass", 200, 15, "drink", "l", ""),
    ("herbal_tea", "دمنوش|چای گیاهی|چای نعنا|چای دارچین|چای هل|چای زعفران|گل گاوزبان", "شاي أعشاب", "herbal tea|herbal infusion|mint tea|cinnamon tea|cardamom tea", "glass", 200, 10, "drink", "l", ""),
    ("khakshir", "خاکشیر|شربت خاکشیر", "خاكشير", "khakshir|flixweed drink", "glass", 250, 90, "drink", "", ""),
    ("sharbat_albaloo", "شربت آلبالو", "شراب الكرز الحامض", "sour cherry syrup drink", "glass", 250, 110, "drink", "", ""),
    ("sharbat_bidmeshk", "شربت بیدمشک", "شراب بيدمشك", "willow syrup drink", "glass", 250, 100, "drink", "", ""),
    ("araq_nana", "عرق نعنا", "ماء النعناع المقطر", "mint distillate|mint water", "glass", 250, 10, "drink", "l", ""),
    ("araq_bidmeshk", "عرق بیدمشک", "ماء بيدمشك المقطر", "willow distillate", "glass", 250, 10, "drink", "l", ""),
    ("araq_shahtareh", "عرق شاه‌تره|عرق شاهتره", "ماء الشاهترج المقطر", "fumitory distillate", "glass", 250, 10, "drink", "l", ""),
    ("araq_kasni", "عرق کاسنی", "ماء الهندباء المقطر", "chicory distillate", "glass", 250, 10, "drink", "l", ""),
    ("araq_bahar_narang", "عرق بهارنارنج|عرق بهار نارنج", "ماء زهر البرتقال", "orange blossom distillate|orange blossom water", "glass", 250, 10, "drink", "l", ""),
    ("araq_gavzaban", "عرق گاوزبان", "ماء لسان الثور المقطر", "borage distillate", "glass", 250, 10, "drink", "l", ""),
    ("araq_razianeh", "عرق رازیانه", "ماء الشمر المقطر", "fennel distillate", "glass", 250, 10, "drink", "l", ""),
    ("golab", "عرق گلاب|گلاب", "ماء الورد", "rose water", "glass", 250, 10, "drink", "l", ""),
    ("araq_herbal", "عرق گیاهی|عرقیات|عرقیجات سنتی|عرقیجات", "مقطرات عشبية", "herbal distillate|herbal distillates", "glass", 250, 10, "drink", "l", ""),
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
        _QTY_RX = re.compile(r"(?P<num>(?<![\d/.,])\d+\s*/\s*\d+|(?<![\d/.,])\d+(?:[.,]\d+)?|" + nums + r")\s*(?P<unit>" + units + r")?\s*(?:of|از)?\s*$")
    return _QTY_RX


def _quantity(before: str, food: dict) -> float:
    """How many of the food's own PORTIONS the words right before its name mean: «۲ بشقاب برنج» 2, «۲ قاشق برنج» 2 spoons = 30 g of a 200 g plate, «دو تا سیب» 2, default 1."""
    m = _qty_pattern().search(before)
    if not m:
        return 1.0
    raw = m.group("num")
    try:
        if raw[0].isdigit() and "/" in raw:  # «1/2 banana» is half, not 2 (Codex P2, PR 251)
            a, b = raw.split("/")
            n = float(a) / float(b)
        else:
            n = float(raw.replace(",", ".")) if raw[0].isdigit() else float(_NUM_WORDS[next(w for w in _NUM_WORDS if _fold(w) == raw)])
    except (ValueError, StopIteration, KeyError, ZeroDivisionError):
        return 1.0
    unit = _UNIT_OF.get(m.group("unit") or "")
    if unit and unit != food["unit"] and unit in UNIT_GRAMS and food["grams"]:
        n = n * UNIT_GRAMS[unit] / float(food["grams"])  # a different SIZE unit: convert through grams (a spoon of rice is not a plate of rice)
    return round(max(0.1, min(10.0, n)), 2)


def _spans(t: str) -> list[tuple[int, int, str]]:
    """(start, end, food) of the foods named in the FOLDED text ``t``, longest names first, never overlapping, in order of appearance."""
    global _RX
    if _RX is None:
        _RX = _compile()
    taken: list[tuple[int, int, str]] = []
    hits: list[tuple[int, int, str]] = []
    for fid, rx in _RX:
        for m in rx.finditer(t):
            hits.append((m.start(), m.end(), fid))
    for s, e, fid in sorted(hits, key=lambda h: (-(h[1] - h[0]), h[0])):
        if all(e <= ts or s >= te for ts, te, _ in taken):
            taken.append((s, e, fid))
    return sorted(taken)


def find(text: Optional[str]) -> list[dict]:
    """The foods a sentence names, longest names first, never overlapping: [{food, qty}] in order of appearance (qty in the food's own portions, see ``_quantity``)."""
    try:
        t = _fold(text or "")
        return [{"food": fid, "qty": _quantity(t[max(0, s - 28):s].strip(), FOODS[fid])} for s, e, fid in _spans(t)]
    except Exception:  # noqa: BLE001
        return []


def strip_foods(text: Optional[str]) -> str:
    """The sentence WITHOUT the words that name a table food - so a word check (month / year / yesterday ...) never fires inside «ماهی» (fish) or «سالاد» (salad), Codex P2 PR 251.
    Words are kept as the user wrote them; only the food words are dropped."""
    try:
        words = str(text or "").split()
        toks, owner, starts, pos = [], [], [], 0
        for i, w in enumerate(words):
            for tok in _fold(w).split():
                toks.append(tok)
                owner.append(i)
                starts.append(pos)
                pos += len(tok) + 1
        folded = " ".join(toks)
        covered = {owner[k] for s, e, _ in _spans(folded) for k in range(len(toks)) if starts[k] < e and starts[k] + len(toks[k]) > s}
        return " ".join(w for i, w in enumerate(words) if i not in covered)
    except Exception:  # noqa: BLE001
        return str(text or "")


def energy(items: list[dict]) -> int:
    """Total approximate kcal of [{food, qty}] (rounded to 10 above 100)."""
    total = sum(FOODS[i["food"]]["kcal"] * float(i.get("qty") or 1.0) for i in items if i.get("food") in FOODS)
    return int(round(total, -1)) if total >= 100 else int(round(total))


# ---- «what should I eat» -------------------------------------------------------------------------------------------------------------------------------
QTYS = (0.5, 1.0, 1.5, 2.0, 3.0)
EXTRA_QTYS = (4.0, 5.0, 6.0, 8.0)  # small portions (a date, a biscuit, a spoon of honey) may be several: only for foods under 100 kcal a portion that are not «light» (no ten cucumbers)
TOLERANCE = 0.18


def _fits(food: dict, target: float) -> Optional[float]:
    """The portion count (0.5 .. 3) that brings the food within TOLERANCE of ``target`` kcal, closest first; None when none does."""
    best = None
    for q in QTYS + (EXTRA_QTYS if food["kcal"] < 100 and not food["light"] else ()):
        gap = abs(food["kcal"] * q - target) / target
        if gap <= TOLERANCE and (best is None or gap < best[0]):
            best = (gap, q)
    return best[1] if best else None


# am.9: the foods that belong to a time of the day (the question «what should I have for breakfast / as an afternoon snack?»)
_BREAKFAST_IDS = frozenset({
    "boiled_egg", "omelette", "fried_eggs", "egg_cheese_plate", "breakfast_cheese_egg_milk", "cheese_feta", "yogurt", "milk", "kefir", "oatmeal", "halim", "fereni", "cornflakes", "granola",
    "whole_bread", "lavash", "sangak", "barbari", "taftoon", "bread_cheese_herbs", "bread_cheese_walnut", "bread_butter_jam", "bread_butter_honey", "bread_tahini_molasses", "tahini_molasses",
    "honey", "jam", "butter", "kaymak", "cream_cheese", "date_syrup", "grape_molasses", "dates", "walnut", "banana", "tomato", "cucumber", "avocado", "kookoo_sabzi", "salad_lettuce"})
_BREAKFAST_ONLY = frozenset({"breakfast_cheese_egg_milk", "cornflakes", "oatmeal", "granola", "bread_cheese_herbs", "bread_cheese_walnut", "fereni", "halim", "egg_cheese_plate"})
_SNACK_IDS = frozenset({"yogurt", "cheese_feta", "cheese_cucumber", "cheese_cucumber_tomato", "cheese_walnut", "salad_lettuce", "boiled_egg", "cucumber", "tomato", "dates"})
SLOTS = ("breakfast", "lunch", "dinner", "snack")
# the combinations that ARE that time of the day (Javad am.9): named first when the question names the slot
_SLOT_FIRST = {"breakfast": ("breakfast_cheese_egg_milk", "egg_cheese_plate", "bread_cheese_herbs", "bread_cheese_walnut"),
               "snack": ("cheese_cucumber_tomato_walnut", "cheese_cucumber_tomato", "cheese_walnut", "cheese_cucumber")}


def in_slot(food: dict, slot: Optional[str]) -> bool:
    """Does the food belong to the time of the day (breakfast / lunch / dinner / afternoon snack)? Unknown slot = everything."""
    k = food["kind"]
    if slot == "breakfast":
        return food["id"] in _BREAKFAST_IDS
    if slot in ("lunch", "dinner"):
        return k in ("meal", "protein", "staple", "side") and food["id"] not in _BREAKFAST_ONLY
    if slot == "snack":
        return k in ("snack", "fruit", "sweet") or food["id"] in _SNACK_IDS
    return True


def drink_options(*, allergens: Optional[set] = None, prefer: Optional[list] = None, count: int = 4, day_index: int = 0) -> list[dict]:
    """[{food, qty, kcal}] - drinks Sedi names when asked «what should I drink?»: the user's own first, then three light ones (tea, coffee, traditional infusions and distillates)
    and one with energy (milk, juice ...), rotating with the day so the answer is not always the same; never an allergen."""
    try:
        blocked = set(allergens or ())
        pool = [f for f in FOODS.values() if f["kind"] == "drink" and not (f["allergens"] & blocked)]
        light = sorted((f for f in pool if f["light"]), key=lambda f: f["id"])
        rich = sorted((f for f in pool if not f["light"]), key=lambda f: f["id"])

        def rot(xs, n):
            n = n % max(len(xs), 1)
            return xs[n:] + xs[:n]

        own = [f for f in pool if f["id"] in (prefer or [])][:2]
        seq = own + [f for f in rot(light, day_index * 3)[:3] + rot(rich, day_index)[:1] if f not in own]
        return [{"food": f["id"], "qty": 1.0, "kcal": f["kcal"]} for f in seq[:count]]
    except Exception:  # noqa: BLE001
        return []


def options(kcal: Optional[float], *, allergens: Optional[set] = None, prefer: Optional[list] = None, goal: str = "maintain", count: int = 4, slot: Optional[str] = None,
            only: Optional[frozenset] = None) -> list[dict]:
    """[{food, qty, kcal}] - real foods whose portion(s) fill about ``kcal``: the user's own foods first (at most two), healthy calorie-dense foods first for gain / fill,
    light ones for a reduction; at most two of a kind; never an allergen the user named. [] when nothing honest fits (e.g. kcal < 20)."""
    try:
        if not kcal or not (20 <= float(kcal) <= 2500):
            return []
        blocked = set(allergens or ())
        pool = [f for f in FOODS.values() if not (f["allergens"] & blocked)]
        if only is not None:  # R-160: a caller that needs a specific kind of food (e.g. protein for recovery) names the pool; no treat is added then
            pool = [f for f in pool if f["id"] in only]
        if slot in SLOTS:
            pool = [f for f in pool if in_slot(f, slot)] or pool  # am.9: the foods of that time of the day; nothing honest there = all
        scored = []
        for f in pool:
            q = _fits(f, float(kcal))
            if q is None:
                continue
            if goal == "lose" and ((f["kind"] == "snack" and not f["dense"]) or f["kind"] in TREATS):
                continue  # a reduction is never served cake / biscuits / ice cream / jam / butter
            own = 0 if f["id"] in (prefer or []) else 1
            first = _SLOT_FIRST[slot].index(f["id"]) if slot in _SLOT_FIRST and f["id"] in _SLOT_FIRST[slot] else 99  # the named combinations in the order Javad listed them
            lean = (0 if f["dense"] else 1) if goal == "gain" else (0 if f["light"] else 1) if goal == "lose" else (0 if f["dense"] or f["light"] else 1)
            many = 1 if q > 2 else 0  # three plates of one thing is not a suggestion
            scored.append((own, first, many, lean, abs(f["kcal"] * q - kcal), f["id"], q, f))
        scored.sort(key=lambda r: r[:6])
        out, per_kind = [], {}
        for own, _first, _many, _lean, _gap, fid, q, f in scored:
            if per_kind.get(f["kind"], 0) >= (3 if slot in SLOTS else 2):  # a time of the day may show three combinations of its own kind
                continue
            per_kind[f["kind"]] = per_kind.get(f["kind"], 0) + 1
            out.append({"food": fid, "qty": q, "kcal": int(round(f["kcal"] * q, -1 if f["kcal"] * q >= 100 else 0))})
            if len(out) >= count:
                break
        if only is None and goal != "lose" and count >= 3 and not any(FOODS[o["food"]]["kind"] in TREATS for o in out):
            # am.8: Sedi's suggestions are not only meals - one slot goes to a cake / ice cream / jam / honey / tahini ... when one fits (never for a reduction)
            treat = next(((fid, q, f) for _o, _fi, _m, _l, _g, fid, q, f in scored if f["kind"] in TREATS), None)
            if treat:
                fid, q, f = treat
                drop = next((i for i in range(len(out) - 1, -1, -1) if FOODS[out[i]["food"]]["id"] not in (prefer or [])), None)
                if drop is not None:
                    out[drop] = {"food": fid, "qty": q, "kcal": int(round(f["kcal"] * q, -1 if f["kcal"] * q >= 100 else 0))}
        return out
    except Exception:  # noqa: BLE001
        return []
