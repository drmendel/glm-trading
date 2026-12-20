"""Decision rules v7: trend gate (R1), overbought gate (R2), ATR sizing (R3), Chandelier stop (R4), LLM event
veto (R5) and NO_TRADE (R6)."""

from datetime import date

import pytest

from glm_trading.config import Config
from glm_trading.pipeline import canonical_id
from glm_trading.risk import cites_new_fact, decide, move, validation_problems

CFG = Config(ticker="OXY", llm_base_url="x", llm_model="m")
DAY = date(2026, 7, 17)
FRESH = "0001628280-26-047886:F1"
CATALOG = {
    "M:RSI14": {"kind": "market", "text": "RSI 40"},
    FRESH: {"kind": "filing", "new": True, "repeat_of": None, "accepted_utc": "2026-07-10T20:15:43.000Z", "text": "guidance cut"},
    "FUTURE:F1": {"kind": "filing", "new": True, "repeat_of": None, "accepted_utc": "2026-07-17T20:30:00.000Z", "text": "after 16:00"},
    "OLD:F1": {"kind": "filing", "new": False, "repeat_of": None, "accepted_utc": "2026-06-01T20:10:00.000Z", "text": "net income down"},
}
# Uptrend, RSI neutral, ATR 2 % of price: exposure 2 % / (3 x 2 %) = 1/3. Stop at 102 - 6 = 96.
UP = {"close": 100.0, "ema50": 98.0, "ema200": 90.0, "rsi14": 55.0, "atr22": 2.0, "high22": 102.0}


def snap(**changes):
    return {**UP, **changes}


def answer(assessment="YES", conf=0.8, ids=(FRESH,)):
    return {"ticker": "OXY", "decision_date": DAY.isoformat(), "assessment": assessment, "confidence": conf, "evidence_ids": list(ids), "rationale": "r"}


def run(s, llm=None, current=1 / 3, price_problems=(), catalog=CATALOG):
    problems = validation_problems(llm, llm is not None, DAY, catalog, CFG)
    return decide(current, s, llm, CFG, list(price_problems), problems, fresh=cites_new_fact(llm, catalog))


# ---------------------------------------------------------------- R1 trend gate
def test_r1_downtrend_means_no_position():
    d = run(snap(ema50=89.0))
    assert (d.final, d.target, d.fired) == ("SELL", 0.0, ["R1"])
    d = run(snap(ema50=90.0), current=0.0)  # equal averages are not an uptrend
    assert (d.final, d.target) == ("HOLD", 0.0)


# ---------------------------------------------------------------- R2 overbought gate
def test_r2_overbought_blocks_a_new_entry_but_keeps_a_position():
    d = run(snap(rsi14=75.0), current=0.0)
    assert (d.final, d.target, d.fired) == ("HOLD", 0.0, ["R2"])
    d = run(snap(rsi14=75.0), current=0.30)
    assert (d.final, d.target) == ("HOLD", 0.30) and "R2" not in d.fired
    assert run(snap(rsi14=70.0), current=0.0).final == "BUY"  # exactly 70 is not overbought


# ---------------------------------------------------------------- R3 ATR sizing
def test_r3_sizes_so_that_the_stop_distance_risks_two_percent_of_equity():
    d = run(UP, current=0.0)
    assert (d.final, d.fired) == ("BUY", ["R3"]) and d.target == pytest.approx(0.3333)


def test_r3_never_borrows():
    assert run(snap(atr22=0.5, high22=101.0), current=0.0).target == 1.0  # 2 % / 1.5 % = 133 %, capped


def test_order_band_holds_small_changes():
    assert run(UP, current=0.40).final == "HOLD" and run(UP, current=0.40).target == 0.40
    assert run(UP, current=0.50).final == "SELL"
    assert run(UP, current=0.20).final == "BUY"


@pytest.mark.parametrize("cur,tgt,expected", [(0.0, 0.05, "BUY"), (0.05, 0.0, "SELL"), (0.5, 0.55, "HOLD"), (0.5, 0.65, "BUY"), (0.5, 0.35, "SELL")])
def test_move_respects_band_but_always_enters_and_exits(cur, tgt, expected):
    assert move(cur, tgt, 0.10) == expected


def test_a_gap_of_exactly_the_band_is_held():
    assert move(0.4333, 0.3333, 0.10) == "HOLD"  # 0.10000000000000003 in floating point


# ---------------------------------------------------------------- R4 Chandelier stop
def test_r4_stop_exits_below_the_line_and_allows_reentry_above_it():
    d = run(snap(high22=106.5))  # stop at 100.5, close 100
    assert (d.final, d.target, d.fired) == ("SELL", 0.0, ["R4"])
    assert run(snap(high22=106.0), current=0.0).final == "BUY"  # close exactly on the line: not stopped


# ---------------------------------------------------------------- R5 LLM event veto
def test_r5_confident_yes_on_a_new_filing_vetoes_the_week():
    d = run(UP, answer())
    assert (d.final, d.target, d.fired) == ("SELL", 0.0, ["R5"])
    assert run(UP, answer(), current=0.0).final == "HOLD"


def test_r5_ignores_old_filings_and_low_confidence():
    assert run(UP, answer(ids=["OLD:F1"])).final == "HOLD"
    assert run(UP, answer(ids=["OLD:F1", FRESH])).final == "SELL"  # one fresh filing suffices
    assert run(UP, answer(conf=0.59)).final == "HOLD"
    assert run(UP, answer(conf=0.60)).final == "SELL"


def test_r5_no_and_not_relevant_leave_the_rules_alone():
    assert run(UP, answer("NO", 0.1), current=0.0).final == "BUY"
    assert run(UP, answer("NOT_RELEVANT", 0.0, ids=[]), current=0.0).final == "BUY"


def test_r5_ignores_a_repeated_fact():
    repeated = {**CATALOG, FRESH: {**CATALOG[FRESH], "repeat_of": "OLD"}}
    assert run(UP, answer(), catalog=repeated).final == "HOLD"


# ---------------------------------------------------------------- R6 NO_TRADE
def test_r6_bad_stock_prices_block_every_order_even_an_exit():
    d = run(snap(ema50=89.0), price_problems=["OXY prices stale (latest bar 6 days old)"])
    assert (d.final, d.target, d.fired) == ("NO_TRADE", pytest.approx(1 / 3), ["R6"])


def test_r6_undefined_indicators_are_a_price_problem():
    d = run(snap(ema200=None), current=0.0)
    assert (d.final, d.target) == ("NO_TRADE", 0.0) and any("ema200" in r for r in d.reasons)


def test_r6_invalid_llm_answer_blocks_sizing_but_not_a_price_exit():
    missing = validation_problems(None, True, DAY, CATALOG, CFG)
    d = decide(0.0, UP, None, CFG, [], missing)
    assert (d.final, d.target, d.fired) == ("NO_TRADE", 0.0, ["R6"])
    for exit_snap, rule in ((snap(ema50=89.0), "R1"), (snap(high22=110.0), "R4")):
        d = decide(1 / 3, exit_snap, None, CFG, [], missing)
        assert (d.final, d.target) == ("SELL", 0.0) and rule in d.fired


def test_r6_unknown_late_or_ungrounded_evidence():
    assert run(UP, answer(ids=["0000950157-26-047886:F1"])).final == "NO_TRADE"
    assert run(UP, answer(ids=["FUTURE:F1"])).final == "NO_TRADE"
    assert run(UP, answer(ids=["M:RSI14"])).final == "NO_TRADE"  # a YES needs a filing fact
    assert run(UP, {**answer(), "ticker": "XOM"}).final == "NO_TRADE"


def test_r6_uncertain_blocks_whenever_a_new_fact_is_on_the_table():
    d = run(UP, answer("UNCERTAIN", 0.5), current=0.0)
    assert (d.final, d.fired) == ("NO_TRADE", ["R6"])
    assert run(UP, answer("UNCERTAIN", 0.5, ids=[]), current=0.0).final == "NO_TRADE"  # cited or not
    only_old = {k: v for k, v in CATALOG.items() if not v.get("new")}
    assert run(UP, answer("UNCERTAIN", 0.5, ids=["OLD:F1"]), current=0.0, catalog=only_old).final == "BUY"


def test_bracketed_ids_are_normalised_but_invented_ids_still_rejected():
    ids = [canonical_id(e) for e in [f" [{FRESH}] ", "[M:RSI14]"]]
    assert ids == [FRESH, "M:RSI14"]
    assert run(UP, answer(ids=ids)).final == "SELL"
    assert run(UP, answer(ids=[canonical_id("[0000950157-26-047886:F1]")])).final == "NO_TRADE"
