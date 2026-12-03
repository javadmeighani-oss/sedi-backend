"""DEBT-139 (pilot screenshot 2026-12-04, R-057 / R-064): the profile «خلاصه کاربر» speaks standard polite Persian (no «فعاله / مهمه / می‌کنه», «دربارهٔ» not
«درباره‌ی»), and its digits follow the user's language («۴۰ ساله», not «40»). The user's own words are never rewritten."""
from types import SimpleNamespace

import pytest

from backend.app.services.profile import overview_summary as ov

_SLANG = ("فعاله", "مهمه", "می‌کنه", "میکنه", "حرف می‌زنیم", "درباره‌ی", "سابقه‌ی")


def test_the_persian_texts_have_no_slang_and_use_the_formal_forms():
    fa = ov._T["fa"]
    joined = " ".join(str(v) for v in fa.values() if isinstance(v, str))
    for bad in _SLANG:
        assert bad not in joined, bad
    assert "فعال است" in fa["plan"] and "مهم است" in fa["mood_low"] and "دربارهٔ" in fa["topic"]


@pytest.mark.parametrize("lang, text, expected", [
    ("fa", "جواد، تا اینجا این‌طور می‌شناسمت (مرد، 40 ساله): حدود 7 ساعت در شب می‌خوابی.", "۴۰ ساله"),
    ("ar", "جواد، هكذا أعرفك (رجل، 40 سنة)", "٤٠ سنة"),
    ("en", "Javad, here is how I know you so far (man, 40)", "(man, 40)"),
])
def test_digits_follow_the_language(lang, text, expected):
    assert expected in ov._local_digits(text, lang)


def test_the_users_own_words_are_not_rewritten():
    assert ov._local_digits("هدفت: میخوام بیشتر به سلامتی برسم", "fa") == "هدفت: میخوام بیشتر به سلامتی برسم"


def test_the_overview_uses_persian_digits_end_to_end(monkeypatch):
    user = SimpleNamespace(name="جواد", preferred_language="fa")
    q = SimpleNamespace(filter=lambda *a, **k: SimpleNamespace(first=lambda: user))
    db = SimpleNamespace(query=lambda *a, **k: q)
    import backend.app.services.user_context as uc
    import backend.app.services.user_context.user_state as us

    state = SimpleNamespace(preferred_name="جواد", sex="male", age=40)
    monkeypatch.setattr(us, "user_state_from_pack", lambda pack: state)
    monkeypatch.setattr(uc, "UserContextService", lambda db: SimpleNamespace(get_user_context=lambda uid: object()))
    out = ov.build_overview(db, 1, {"health_concerns": "درد زانو", "sleep_duration_hours": "7"}, plan_active=True)
    assert "(مرد، ۴۰ ساله)" in out and "۷ ساعت" in out and "برنامهٔ روزانه‌ات فعال است" in out
    assert not any(ch in out for ch in "0123456789")
