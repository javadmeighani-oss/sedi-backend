"""R-174 DEBT-R174-1: a region-refused OpenAI call (403) is asked again; every other error passes through."""
import httpx2 as httpx
import openai
import pytest

from backend.app.core import openai_region_retry as rr


def _refusal(msg="Error code: 403 - Country, region, or territory not supported"):
    req = httpx.Request("POST", "https://api.openai.com/v1/responses")
    return openai.PermissionDeniedError(msg, response=httpx.Response(403, request=req), body=None)


def _flaky(fails, exc):
    state = {"n": 0}

    def fn():
        state["n"] += 1
        if state["n"] <= fails:
            raise exc
        return "ok"

    return fn, state


def test_second_try_succeeds_after_one_refusal():
    fn, st = _flaky(1, _refusal())
    assert rr.wrap(fn, sleep=lambda s: None)() == "ok" and st["n"] == 2


def test_gives_up_after_three_attempts_and_raises_the_same_error():
    fn, st = _flaky(9, _refusal())
    with pytest.raises(openai.PermissionDeniedError):
        rr.wrap(fn, sleep=lambda s: None)()
    assert st["n"] == rr.ATTEMPTS


@pytest.mark.parametrize("exc", [ValueError("x"), _refusal("Error code: 403 - quota policy"), RuntimeError("Country")])
def test_other_errors_are_not_retried(exc):
    fn, st = _flaky(9, exc)
    with pytest.raises(type(exc)):
        rr.wrap(fn, sleep=lambda s: None)()
    assert st["n"] == 1


def test_kill_switch_disables_retry(monkeypatch):
    monkeypatch.setenv(rr.DISABLED_ENV, "1")
    fn, st = _flaky(1, _refusal())
    with pytest.raises(openai.PermissionDeniedError):
        rr.wrap(fn, sleep=lambda s: None)()
    assert st["n"] == 1


def test_wrap_is_idempotent_and_install_patches_the_sdk():
    from openai.resources.responses import Responses

    assert rr.install() and rr.install()
    from openai.resources.audio.transcriptions import Transcriptions

    assert getattr(Responses.create, rr._MARK, False) and getattr(Transcriptions.create, rr._MARK, False)
    assert rr.wrap(Responses.create) is Responses.create


def test_retries_ask_on_a_fresh_connection_when_fresh_is_on():
    """R-176: from the 2nd try the request carries Connection: close so the next try cannot ride the refused kept-alive connection."""
    seen = []

    def fn(**kw):
        seen.append(dict(kw.get("extra_headers") or {}))
        if len(seen) < 3:
            raise _refusal()
        return "ok"

    assert rr.wrap(fn, sleep=lambda s: None, fresh=True)(extra_headers={"X-A": "1"}) == "ok"
    assert seen[0] == {"X-A": "1"} and seen[1] == {"X-A": "1", "Connection": "close"} and seen[2]["Connection"] == "close"


def test_five_attempts_in_total():
    fn, st = _flaky(99, _refusal())
    with pytest.raises(openai.PermissionDeniedError):
        rr.wrap(fn, sleep=lambda s: None)()
    assert st["n"] == 5
