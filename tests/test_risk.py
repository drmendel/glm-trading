"""Decision rules v3: default long, slow SMA200 exit confirmed by market or red flag, SMA200 re-entry, R1, R3."""

from datetime import date

import pytest

from glm_trading.config import Config
from glm_trading.pipeline import canonical_id
from glm_trading.risk import decide, validation_problems

CFG = Config(ticker="OXY", llm_base_url="x", llm_model="m")
DAY = date(2026, 7, 17)
CATALOG = {
    "M:RSI14": {"kind": "market", "text": "RSI 40"},
    "0001628280-26-047886:F1": {"kind": "filing", "accepted_utc": "2026-07-10T20:15:43.000Z", "text": "guidance cut"},
    "FUTURE:F1": {"kind": "filing", "accepted_utc": "2026-07-17T20:30:00.000Z", "text": "after 16:00"},
}
UP = {"close": 60.0, "sma200": 55.0, "market_close": 500.0, "market_sma200": 480.0}
DOWN_MARKET_OK = {"close": 50.0, "sma200": 56.0, "market_close": 500.0, "market_sma200": 480.0}
DOWN_MARKET_WEAK = {**DOWN_MARKET_OK, "market_close": 450.0}


def flag(neg=True, conf=0.8, ids=("0001628280-26-047886:F1",)):
    return {"ticker": "OXY", "decision_date": DAY.isoformat(), "material_negative": neg, "confidence": conf, "evidence_ids": list(ids), "rationale": "r"}


def run(snap, llm=None, is_long=True, market=()):
    problems = validation_problems(llm, llm is not None, DAY, CATALOG, CFG, list(market))
    return decide(is_long, snap, llm, problems, CFG)


def test_default_is_to_be_invested():
    assert run(UP, is_long=False).final == "BUY"
    assert run(UP).final == "HOLD"


def test_stock_downtrend_alone_does_not_exit():
    assert run(DOWN_MARKET_OK).final == "HOLD"


def test_stock_and_market_downtrend_exits():
    d = run(DOWN_MARKET_WEAK)
    assert d.final == "SELL" and d.fired == ["R2"]


def test_confident_red_flag_confirms_exit():
    d = run(DOWN_MARKET_OK, flag())
    assert d.final == "SELL" and d.fired == ["R1", "R2"]


def test_r1_low_confidence_red_flag_is_ignored():
    d = run(DOWN_MARKET_OK, flag(conf=0.5))
    assert d.final == "HOLD" and any("ignored" in r for r in d.reasons)


def test_red_flag_in_uptrend_does_not_exit():
    assert run(UP, flag()).final == "HOLD"


@pytest.mark.parametrize("snap", [DOWN_MARKET_OK, {**DOWN_MARKET_WEAK, "market_close": 490.0}])
def test_flat_stays_flat_until_close_regains_sma200(snap):
    # Even when the confirmation disappears, re-entry waits for the stock's own SMA200 (no whipsaw).
    assert run(snap, is_long=False).final == "HOLD"
    assert run({**snap, "close": 57.0}, is_long=False).final == "BUY"


def test_trend_rules_inactive_without_sma200():
    assert run({**DOWN_MARKET_WEAK, "sma200": None}).final == "HOLD"


def test_r3_invalid_llm_output_means_no_trade():
    problems = validation_problems(None, True, DAY, CATALOG, CFG, [])
    d = decide(True, DOWN_MARKET_WEAK, None, problems, CFG)
    assert (d.proposed, d.final, d.fired[-1]) == ("SELL", "NO_TRADE", "R3")


def test_r3_unknown_future_or_ungrounded_evidence():
    assert run(DOWN_MARKET_OK, flag(ids=["0000950157-26-047886:F1"])).final == "NO_TRADE"
    assert run(DOWN_MARKET_OK, flag(ids=["FUTURE:F1"])).final == "NO_TRADE"
    assert run(DOWN_MARKET_OK, flag(ids=["M:RSI14"])).final == "NO_TRADE"  # a red flag needs a filing fact
    assert run(DOWN_MARKET_OK, {**flag(), "ticker": "XOM"}).final == "NO_TRADE"


def test_r3_stale_market_data():
    d = run(UP, is_long=False, market=["SPY prices stale (latest bar 6 days old)"])
    assert (d.proposed, d.final) == ("BUY", "NO_TRADE")


def test_first_week_starts_invested_unless_risk_off():
    assert decide(False, DOWN_MARKET_OK, None, [], CFG, first_week=True).final == "BUY"
    assert decide(False, DOWN_MARKET_WEAK, None, [], CFG, first_week=True).final == "HOLD"


def test_bracketed_ids_are_normalised_but_invented_ids_still_vetoed():
    ids = [canonical_id(e) for e in [" [0001628280-26-047886:F1] ", "[M:RSI14]"]]
    assert ids == ["0001628280-26-047886:F1", "M:RSI14"]
    assert run(DOWN_MARKET_OK, flag(ids=ids)).final == "SELL"
    assert run(DOWN_MARKET_OK, flag(ids=[canonical_id("[0000950157-26-047886:F1]")])).final == "NO_TRADE"
