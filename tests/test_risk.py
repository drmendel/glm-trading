"""Decision rules v4: volatility-managed exposure (R2), LLM red-flag veto (R1), NO_TRADE on bad inputs (R3)."""

from datetime import date

import pytest

from glm_trading.config import Config
from glm_trading.pipeline import canonical_id
from glm_trading.risk import cites_fresh_filing, decide, move, validation_problems

CFG = Config(ticker="OXY", llm_base_url="x", llm_model="m")  # cap 1.5, band 0.10, veto to 0
DAY = date(2026, 7, 17)
CATALOG = {
    "M:RSI14": {"kind": "market", "text": "RSI 40"},
    "0001628280-26-047886:F1": {"kind": "filing", "accepted_utc": "2026-07-10T20:15:43.000Z", "text": "guidance cut"},
    "FUTURE:F1": {"kind": "filing", "accepted_utc": "2026-07-17T20:30:00.000Z", "text": "after 16:00"},
    "OLD:F1": {"kind": "filing", "accepted_utc": "2026-06-01T20:10:00.000Z", "text": "net income down"},
}
CALM = {"market_vol60": 0.15, "market_vol_long": 0.15}  # as volatile as usual: 100 % exposure
VOLATILE = {"market_vol60": 0.40, "market_vol_long": 0.20}  # twice the usual volatility: 50 % exposure
QUIET = {"market_vol60": 0.10, "market_vol_long": 0.30}  # a third of the usual volatility: 300 %, capped at 150 %


def flag(neg=True, conf=0.8, ids=("0001628280-26-047886:F1",)):
    return {"ticker": "OXY", "decision_date": DAY.isoformat(), "material_negative": neg, "assessment": "YES" if neg else "NO", "confidence": conf, "evidence_ids": list(ids), "rationale": "r"}


def run(snap, llm=None, current=1.0, market=()):
    problems = validation_problems(llm, llm is not None, DAY, CATALOG, CFG, list(market))
    return decide(current, snap, llm, problems, CFG, fresh=cites_fresh_filing(llm, CATALOG, DAY, CFG))


def test_calm_stock_is_fully_invested():
    d = run(CALM, current=0.0)
    assert (d.final, d.target, d.fired) == ("BUY", 1.0, ["R2"])
    assert run(CALM).final == "HOLD"


def test_r2_levers_up_in_quiet_markets_up_to_the_cap():
    d = run(QUIET, current=1.0)
    assert (d.final, d.target, d.fired) == ("BUY", 1.5, ["R2"]) and any("capped" in r for r in d.reasons)


def test_r2_volatility_caps_exposure():
    d = run(VOLATILE, current=1.0)
    assert (d.final, d.target, d.fired) == ("SELL", 0.5, ["R2"])
    d = run(VOLATILE, current=0.0)
    assert (d.final, d.target) == ("BUY", 0.5)


def test_small_target_changes_are_held_without_an_order():
    d = run({"market_vol60": 0.22, "market_vol_long": 0.20}, current=0.95)  # target 0.909, within the 10-point band
    assert (d.final, d.target) == ("HOLD", 0.95)
    assert run({"market_vol60": 0.30, "market_vol_long": 0.20}, current=0.80).final == "SELL"  # target 0.667


def test_undefined_volatility_means_full_exposure():
    assert run({"market_vol60": None, "market_vol_long": None}, current=0.0).target == 1.0
    assert run({"market_vol60": 0.2, "market_vol_long": None}, current=0.0).target == 1.0  # 3-year history still warming up


@pytest.mark.parametrize("cur,tgt,expected", [(0.0, 0.05, "BUY"), (0.05, 0.0, "SELL"), (0.5, 0.55, "HOLD"), (0.5, 0.65, "BUY"), (0.5, 0.35, "SELL")])
def test_move_respects_band_but_always_enters_and_exits(cur, tgt, expected):
    assert move(cur, tgt, 0.10) == expected


def test_r1_confident_red_flag_vetoes_exposure():
    d = run(CALM, flag())
    assert (d.final, d.target, d.fired) == ("SELL", 0.0, ["R2", "R1"])
    assert run(CALM, flag(), current=0.0).final == "HOLD"  # stays out while the flag stands


def test_r1_stale_red_flag_is_ignored():
    d = run(CALM, flag(ids=["OLD:F1"]))
    assert (d.final, d.fired) == ("HOLD", ["R2"]) and any("already priced" in r for r in d.reasons)
    assert run(CALM, flag(ids=["OLD:F1", "0001628280-26-047886:F1"])).final == "SELL"  # one fresh filing suffices


def test_freshness_window_is_seven_days_before_the_cutoff():
    assert cites_fresh_filing(flag(), CATALOG, DAY, CFG)  # accepted 16:15 the Friday before: 6 days 23 h
    assert not cites_fresh_filing(flag(), CATALOG, date(2026, 7, 24), CFG)


def test_r1_low_confidence_red_flag_is_ignored():
    d = run(CALM, flag(conf=0.5))
    assert d.final == "HOLD" and any("ignored" in r for r in d.reasons)


def test_no_red_flag_keeps_volatility_sizing():
    assert run(VOLATILE, flag(neg=False, ids=[]), current=0.5).final == "HOLD"


def test_r3_invalid_llm_output_means_no_trade():
    problems = validation_problems(None, True, DAY, CATALOG, CFG, [])
    d = decide(1.0, VOLATILE, None, problems, CFG)
    assert (d.proposed, d.final, d.fired[-1], d.target) == ("SELL", "NO_TRADE", "R3", 1.0)


def test_r3_unknown_future_or_ungrounded_evidence():
    assert run(CALM, flag(ids=["0000950157-26-047886:F1"])).final == "NO_TRADE"
    assert run(CALM, flag(ids=["FUTURE:F1"])).final == "NO_TRADE"
    assert run(CALM, flag(ids=["M:RSI14"])).final == "NO_TRADE"  # a red flag needs a filing fact
    assert run(CALM, {**flag(), "ticker": "XOM"}).final == "NO_TRADE"


def test_r3_stale_market_data():
    d = run(CALM, current=0.0, market=["SPY prices stale (latest bar 6 days old)"])
    assert (d.proposed, d.final, d.target) == ("BUY", "NO_TRADE", 0.0)


def test_bracketed_ids_are_normalised_but_invented_ids_still_vetoed():
    ids = [canonical_id(e) for e in [" [0001628280-26-047886:F1] ", "[M:RSI14]"]]
    assert ids == ["0001628280-26-047886:F1", "M:RSI14"]
    assert run(CALM, flag(ids=ids)).final == "SELL"
    assert run(CALM, flag(ids=[canonical_id("[0000950157-26-047886:F1]")])).final == "NO_TRADE"


def test_v6_volatility_target_sizes_by_the_stock_and_never_levers():
    from dataclasses import replace

    v6 = replace(CFG, sizing="vol_target", vol_target=0.05, max_exposure=1.0)
    snap = {"vol60": 0.20, "market_vol60": 0.10, "market_vol_long": 0.30}  # the market's calm must not matter
    d = decide(0.0, snap, None, [], v6)
    assert d.final == "BUY" and d.target == pytest.approx(0.25) and "R2" in d.fired
    assert decide(0.0, {"vol60": 0.02}, None, [], v6).target == 1.0  # 5 % / 2 % capped at 100 %: no borrowing
    assert decide(0.25, {"vol60": None}, None, [], v6).target == 0.0  # volatility undefined: stay out
    assert decide(0.25, snap, flag(), [], v6, fresh=True).final == "SELL"  # the LLM veto still applies
