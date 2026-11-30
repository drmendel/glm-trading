"""Risk gate: R1 confidence, R2 volatility, R3 validation veto."""

from datetime import date

from glm_trading.risk import gate, validation_problems

DAY = date(2026, 7, 17)
SNAP = {"atr_pct": 0.03}
CATALOG = {
    "M:RSI14": {"kind": "market", "text": "RSI 55"},
    "O:WTI_1W": {"kind": "oil", "text": "WTI +2%"},
    "0001628280-26-047886:F1": {"kind": "filing", "accepted_utc": "2026-07-10T20:15:43.000Z", "text": "fact"},
    "FUTURE:F1": {"kind": "filing", "accepted_utc": "2026-07-17T20:30:00.000Z", "text": "after 16:00"},
}


def out(**kw):
    base = {
        "ticker": "OXY",
        "decision_date": DAY.isoformat(),
        "decision": "BUY",
        "confidence": 0.7,
        "evidence_ids": ["M:RSI14", "0001628280-26-047886:F1"],
        "rationale": "r",
        "risks": [],
    }
    return {**base, **kw}


def run(o, snap=SNAP, market=()):
    from glm_trading.config import Config

    cfg = Config(llm_base_url="x", llm_model="m")
    return gate(o, snap, validation_problems(o, DAY, CATALOG, cfg, list(market)), cfg)


def test_valid_buy_passes():
    g = run(out())
    assert (g.final, g.fired) == ("BUY", [])


def test_r1_low_confidence_becomes_no_trade():
    g = run(out(confidence=0.55))
    assert (g.final, g.fired) == ("NO_TRADE", ["R1"])


def test_r1_applies_to_hold_too():
    assert run(out(decision="HOLD", confidence=0.4)).final == "NO_TRADE"


def test_r2_blocks_buy_in_volatile_market_but_not_sell():
    assert run(out(), snap={"atr_pct": 0.06}).fired == ["R2"]
    assert run(out(decision="SELL"), snap={"atr_pct": 0.06}).final == "SELL"


def test_r3_missing_output():
    g = run(None)
    assert (g.final, g.fired, g.proposed) == ("NO_TRADE", ["R3"], None)


def test_r3_wrong_ticker_or_date():
    assert run(out(ticker="XOM")).fired == ["R3"]
    assert run(out(decision_date="2026-07-10")).fired == ["R3"]


def test_r3_unknown_evidence_id():
    g = run(out(evidence_ids=["M:RSI14", "M:MADE_UP"]))
    assert g.fired == ["R3"] and "unknown" in g.reasons[0]


def test_r3_requires_market_evidence():
    assert run(out(evidence_ids=["0001628280-26-047886:F1"])).fired == ["R3"]


def test_r3_evidence_after_cutoff_is_vetoed():
    g = run(out(evidence_ids=["M:RSI14", "FUTURE:F1"]))
    assert g.final == "NO_TRADE" and any("after" in r for r in g.reasons)


def test_r3_stale_market_data():
    g = run(out(), market=["OXY prices stale (latest bar 6 days old)"])
    assert (g.final, g.fired) == ("NO_TRADE", ["R3"])
