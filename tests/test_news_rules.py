"""Workflow v8: buy on bad news, sell after two good-news weeks in a row."""

from dataclasses import replace

import pytest

from glm_trading.config import Config, Period
from glm_trading.pipeline import run_period
from glm_trading.risk import decide_on_news, news_signal, news_tone
from tests.test_pipeline import PERIOD, records, world  # noqa: F401  (fixture)

CFG = Config(ticker="OXY", llm_base_url="x", llm_model="m")
ALT = replace(CFG, sell_weeks_after_good=2)
B, G, Q = "bad", "good", None


def facts(*directions, new=True, repeat_of=None):
    return {f"a:F{i}": {"kind": "filing", "new": new, "repeat_of": repeat_of, "direction": d} for i, d in enumerate(directions)}


def test_tone_is_the_majority_of_new_facts():
    assert news_tone(facts("negative", "negative", "positive", "neutral")) == "bad"
    assert news_tone(facts("positive", "neutral")) == "good"
    assert news_tone(facts("positive", "negative")) is None and news_tone({}) is None
    assert news_tone(facts("negative", new=False)) is None
    assert news_tone(facts("negative", repeat_of="b")) is None


@pytest.mark.parametrize("tones,signal", [
    ([], None), ([Q], None), ([B], "BUY"), ([G, G, B], "BUY"),
    ([B, G], None), ([B, G, G], "SELL"), ([B, G, Q, Q, G], "SELL"),
    ([G, B, G], None),  # bad news restarts the count
    ([B, Q], None),
])
def test_sell_after_two_good_weeks(tones, signal):
    assert news_signal(tones, CFG) == signal


@pytest.mark.parametrize("tones,signal", [
    ([B, G], None), ([B, G, Q], None), ([B, G, Q, Q], "SELL"), ([B, G, G], None), ([B, G, G, Q], "SELL"), ([B, Q, Q, Q], None), ([G, Q, B, Q, Q], None),
])
def test_alternative_exit_two_weeks_after_good_news(tones, signal):
    assert news_signal(tones, ALT) == signal


def answer(assessment, confidence=0.9):
    return {"assessment": assessment, "confidence": confidence}


def test_decisions():
    def run(current, tones, llm=None, prices=(), problems=(), fresh=True):
        d = decide_on_news(current, tones, llm, CFG, list(prices), list(problems), fresh)
        return d.final, d.target, d.fired

    assert run(0.0, [B], answer("NO")) == ("BUY", 1.0, ["R1"])
    assert run(0.98, [B, G, G], answer("NO")) == ("SELL", 0.0, ["R2"])
    assert run(0.0, [B, G, G], answer("NO")) == ("HOLD", 0.0, [])
    assert run(0.98, [B, G], answer("NO")) == ("HOLD", 0.98, [])
    # a severe threat is not a chance to buy, and ends a position
    assert run(0.0, [B], answer("YES")) == ("HOLD", 0.0, ["R3"])
    assert run(0.98, [B], answer("YES")) == ("SELL", 0.0, ["R3"])
    assert run(0.0, [B], answer("YES", 0.5)) == ("BUY", 1.0, ["R1"])
    assert run(0.0, [B], prices=["stale"]) == ("NO_TRADE", 0.0, ["R4"])
    assert run(0.98, [B, G, G], problems=["UNCERTAIN"]) == ("NO_TRADE", 0.98, ["R4"])


def test_pipeline_buys_the_week_after_bad_news_and_asks_the_llm_once(world):  # noqa: F811
    cfg, llm = world
    reply = type(llm).__call__

    class Calm(type(llm)):
        def __call__(self, *a):
            out = reply(self, *a)
            return {**out, "content": out["content"].replace('"YES"', '"NO"')}

    llm.__class__ = Calm
    run_period(PERIOD, replace(cfg, strategy="news"))
    recs = records(cfg)
    assert [(r["news_tone"], r["final"]) for r in recs] == [(None, "HOLD"), ("bad", "BUY"), (None, "HOLD")]
    assert llm.fundamental_calls == 1 and recs[2]["target_exposure"] > 0.9


def test_the_news_rules_have_no_run_without_the_llm(world):  # noqa: F811
    with pytest.raises(ValueError, match="need the LLM"):
        run_period(Period("test", PERIOD.first_decision, PERIOD.last_decision), replace(world[0], strategy="news"), use_llm=False)
