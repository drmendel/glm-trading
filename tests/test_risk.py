"""Decision rules: default long, R1 confidence gate, R2 risk-off, oversold override, R3 validation veto."""

from datetime import date

from glm_trading.config import Config
from glm_trading.pipeline import canonical_id
from glm_trading.risk import decide, validation_problems

CFG = Config(llm_base_url="x", llm_model="m")
DAY = date(2026, 7, 17)
CATALOG = {
    "0001628280-26-047886:F1": {"accepted_utc": "2026-07-10T20:15:43.000Z", "text": "guidance cut"},
    "FUTURE:F1": {"accepted_utc": "2026-07-17T20:30:00.000Z", "text": "after 16:00"},
}
UPTREND = {"close": 60.0, "sma20": 58.0, "sma200": 55.0, "rsi14": 55.0, "oil_close": 75.0, "oil_sma200": 70.0}
DOWNTREND = {"close": 50.0, "sma20": 53.0, "sma200": 56.0, "rsi14": 42.0, "oil_close": 75.0, "oil_sma200": 70.0}


def flag(neg=True, conf=0.8, ids=("0001628280-26-047886:F1",)):
    return {"ticker": "OXY", "decision_date": DAY.isoformat(), "material_negative": neg, "confidence": conf, "evidence_ids": list(ids), "rationale": "r"}


def run(snap, llm=None, is_long=True, market=(), llm_needed=True):
    problems = validation_problems(llm, llm_needed and llm is not None, DAY, CATALOG, CFG, list(market))
    return decide(is_long, snap, llm, problems, CFG)


def test_default_is_to_be_invested():
    assert run(UPTREND, is_long=False).final == "BUY"
    assert run(UPTREND, is_long=True).final == "HOLD"


def test_downtrend_alone_does_not_exit():
    # Below both averages but oil strong and no red flag: stay long (slow, confirmed exits only).
    assert run(DOWNTREND).final == "HOLD"


def test_downtrend_plus_weak_oil_exits():
    d = run({**DOWNTREND, "oil_close": 65.0})
    assert d.final == "SELL" and "R2" in d.fired


def test_downtrend_plus_confident_red_flag_exits():
    d = run(DOWNTREND, flag())
    assert d.final == "SELL" and d.fired == ["R1", "R2"]


def test_r1_low_confidence_red_flag_is_ignored():
    d = run(DOWNTREND, flag(conf=0.5))
    assert d.final == "HOLD" and any("ignored" in r for r in d.reasons)


def test_red_flag_in_uptrend_does_not_exit():
    assert run(UPTREND, flag()).final == "HOLD"


def test_oversold_dip_without_red_flag_keeps_or_restores_long():
    weak = {**DOWNTREND, "oil_close": 65.0, "rsi14": 30.0}
    assert run(weak, is_long=False).final == "BUY"
    assert run(weak, flag(), is_long=True).final == "SELL"  # a fundamental cause cancels the dip override


def test_fast_reentry_when_close_regains_sma20():
    regained = {**DOWNTREND, "close": 54.0, "oil_close": 65.0}  # above SMA20, still below SMA200
    assert run(regained, is_long=False).final == "BUY"


def test_trend_rule_inactive_without_sma200():
    assert run({**DOWNTREND, "sma200": None, "oil_close": 65.0}).final == "HOLD"


def test_r3_invalid_llm_output_means_no_trade():
    problems = validation_problems(None, True, DAY, CATALOG, CFG, [])
    d = decide(True, DOWNTREND, None, problems, CFG)
    assert (d.final, d.fired[-1]) == ("NO_TRADE", "R3")


def test_r3_unknown_future_or_missing_evidence():
    assert run(DOWNTREND, flag(ids=["0000950157-26-047886:F1"])).final == "NO_TRADE"
    assert run(DOWNTREND, flag(ids=["FUTURE:F1"])).final == "NO_TRADE"
    assert run(DOWNTREND, flag(ids=[])).final == "NO_TRADE"
    assert run(DOWNTREND, {**flag(), "ticker": "XOM"}).final == "NO_TRADE"


def test_r3_stale_market_data():
    d = run(UPTREND, is_long=False, market=["OXY prices stale (latest bar 6 days old)"])
    assert (d.proposed, d.final) == ("BUY", "NO_TRADE")


def test_bracketed_ids_are_normalised_but_invented_ids_still_vetoed():
    ids = [canonical_id(e) for e in [" [0001628280-26-047886:F1] "]]
    assert ids == ["0001628280-26-047886:F1"]
    assert run(DOWNTREND, flag(ids=ids)).final == "SELL"
    assert run(DOWNTREND, flag(ids=[canonical_id("[0000950157-26-047886:F1]")])).final == "NO_TRADE"
