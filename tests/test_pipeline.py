"""End-to-end run on synthetic data with a fake LLM: wiring, point-in-time evidence, R6 on stale data, audit."""

import json
import re
from dataclasses import asdict, replace
from datetime import date

import pandas as pd
import pytest

from glm_trading.config import Period
from glm_trading.evaluate import lookahead_audit, summarize
from glm_trading.llm import LLMClient
from glm_trading.pipeline import run_period
from tests.conftest import make_prices

FILING_TEXT = "Occidental reduced its full-year production guidance to 1,300 Mboed because of an unplanned outage."


class ScriptedLLM:
    """Extracts one verifiable negative fact; raises a confident red flag whenever that fact is visible."""

    def __init__(self):
        self.fundamental_calls = 0

    def __call__(self, model, temperature, messages, schema):
        user = messages[1]["content"]  # the request itself, also on a corrective retry
        if "facts" in schema["properties"]:
            fid = re.search(r"Filing id: (\S+)", user).group(1)
            reply = {
                "ticker": "OXY",
                "filing_id": fid,
                "summary": "Guidance cut.",
                "facts": [{"id": "F1", "statement": "Production guidance cut", "category": "guidance", "direction": "negative", "quote": "reduced its full-year production guidance to 1,300 Mboed"}],
            }
        else:
            self.fundamental_calls += 1
            day = re.search(r"Decision date: (\S+)", user).group(1)
            ids = re.findall(r"\[(\d{10}-\d{2}-\d{6}:F\d)\]", user)
            reply = {"ticker": "OXY", "decision_date": day, "event_type": "guidance", "assessment": "YES" if ids else "NOT_RELEVANT", "confidence": 0.8, "evidence_ids": ids, "rationale": "r"}
        return {"content": json.dumps(reply), "reasoning": None, "usage": {}, "model": model}


@pytest.fixture
def world(cfg, july_filing, monkeypatch):
    cache = cfg.cache_dir
    cache.mkdir(parents=True)
    # OXY zigzags upwards: an uptrend (R1) with a neutral RSI (R2) that stays above its stop (R4), so only a red
    # flag can trigger an exit.
    make_prices("2025-06-02", [60 + 0.05 * i + (0.2 if i % 2 else 0.0) for i in range(320)]).to_csv(cache / "OXY.csv")
    make_prices("2025-06-02", [400 + 0.5 * i for i in range(320)]).to_csv(cache / "SPY.csv")
    pd.DataFrame({"rate_pct": 4.0}, index=pd.bdate_range("2025-06-02", periods=320).rename("Date")).to_csv(cache / "IRX.csv")
    pd.DataFrame({"dividend": [0.24]}, index=pd.DatetimeIndex(["2026-07-15"], name="Date")).to_csv(cache / "OXY_dividends.csv")
    (cfg.edgar_dir / "text").mkdir(parents=True)
    (cfg.edgar_dir / "filings.json").write_text(json.dumps({"filings": [asdict(july_filing)]}))
    (cfg.edgar_dir / "text" / f"{july_filing.accession}.txt").write_text(FILING_TEXT)
    llm = ScriptedLLM()
    monkeypatch.setattr("glm_trading.pipeline.LLMClient", lambda c, mode, log_path: LLMClient(c, mode, llm, log_path))
    cfg_llm = (cfg, llm)
    return cfg_llm


PERIOD = Period("test", date(2026, 7, 6), date(2026, 7, 24))


def records(cfg):
    return [json.loads(l) for l in (cfg.runs_dir / "test" / "decisions.jsonl").read_text().splitlines()]


def test_end_to_end_rules_size_the_position_and_the_llm_vetoes_one_week(world):
    cfg, llm = world
    run_period(PERIOD, cfg)
    recs = records(cfg)
    assert [r["decision_date"] for r in recs] == ["2026-07-10", "2026-07-17", "2026-07-24"]
    # 16:15 filing is invisible on 2026-07-10: no facts, no LLM call, the price rules enter.
    assert recs[0]["filings_visible"] == [] and not recs[0]["llm_called"]
    assert (recs[0]["final"], recs[0]["rules_fired"]) == ("BUY", ["R3"])
    # Visible a week later: a confident red flag on a fresh filing vetoes the position.
    assert (recs[1]["final"], recs[1]["rules_fired"], recs[1]["target_exposure"]) == ("SELL", ["R5"], 0.0)
    # Two weeks after the filing the flag is stale: back in.
    assert recs[2]["final"] == "BUY" and recs[2]["llm"]["assessment"] == "YES"
    assert llm.fundamental_calls == 2
    assert lookahead_audit(recs, cfg) == []


def test_summary_reports_the_three_way_comparison_inputs(world):
    cfg, _ = world
    run_period(PERIOD, cfg)
    s = summarize(cfg, "test")
    for side in ("strategy", "buy_and_hold"):
        assert {"total_return", "cagr", "ann_volatility", "sharpe", "max_drawdown", "hit_rate", "turnover", "costs"} <= set(s[side])
    assert s["strategy"]["hit_rate"] == 1.0  # in the stock only in weeks it rose; the vetoed week does not count
    assert s["dividends"]["strategy"] > 0 and s["dividends"]["buy_and_hold"] > s["dividends"]["strategy"]
    layer = s["llm_layer"]
    assert (layer["facts_grounded"], layer["facts_total"]) == (1, 1)
    assert (layer["answers_valid_first_try"], layer["answers_total"]) == (3, 3)  # one extraction, two weekly checks
    assert layer["vetoes"] == [{"decision_date": "2026-07-17", "next_week": records(cfg)[1]["outcome_open_to_open"], "changed_position": True}]


def test_rules_only_run_never_calls_the_llm(world):
    cfg, llm = world
    run_period(PERIOD, cfg, use_llm=False)
    recs = [json.loads(l) for l in (cfg.runs_dir / "test_no_llm" / "decisions.jsonl").read_text().splitlines()]
    assert llm.fundamental_calls == 0 and [r["final"] for r in recs] == ["BUY", "HOLD", "HOLD"]
    assert all(r["llm"] is None for r in recs)
    assert summarize(cfg, "test_no_llm")["llm_layer"] is None


@pytest.mark.parametrize("failure", ["invalid", "unquoted"])
def test_an_unreadable_new_filing_means_no_trade(world, failure):
    cfg, llm = world
    reply = llm.__class__.__call__

    def broken(self, model, temperature, messages, schema):
        out = reply(self, model, temperature, messages, schema)
        if "facts" in schema["properties"]:
            out["content"] = "not json" if failure == "invalid" else out["content"].replace("1,300 Mboed", "9,999 Mboed")
        return out

    llm.__class__ = type("BrokenLLM", (llm.__class__,), {"__call__": broken})
    run_period(PERIOD, cfg)
    recs = records(cfg)
    assert recs[1]["final"] == "NO_TRADE" and recs[1]["rules_fired"] == ["R6"]
    assert any("extraction unusable" in r for r in recs[1]["reasons"])
    assert recs[2]["final"] != "NO_TRADE"  # it blocks the week it was NEW, not every week after


def test_stale_stock_prices_trigger_no_trade(world):
    cfg, _ = world
    path = cfg.cache_dir / "OXY.csv"
    df = pd.read_csv(path, index_col="Date", parse_dates=["Date"])
    bad = df.copy()
    bad.loc["2026-07-17", "High"] = 1.0  # High below Close
    bad.to_csv(path)
    run_period(PERIOD, cfg)
    by_day = {r["decision_date"]: r for r in records(cfg)}
    assert by_day["2026-07-10"]["final"] == "BUY"
    assert by_day["2026-07-17"]["final"] == "NO_TRADE" and by_day["2026-07-17"]["rules_fired"] == ["R6"]


def test_stale_market_context_makes_the_llm_answer_unusable(world):
    cfg, _ = world
    spy = cfg.cache_dir / "SPY.csv"
    df = pd.read_csv(spy, index_col="Date", parse_dates=["Date"])
    df.drop(df.loc["2026-07-13":"2026-07-24"].index).to_csv(spy)
    run_period(PERIOD, cfg)
    by_day = {r["decision_date"]: r for r in records(cfg)}
    assert by_day["2026-07-17"]["final"] == "NO_TRADE"
    assert any("SPY prices stale" in r for r in by_day["2026-07-17"]["reasons"])


def test_refuses_decision_dates_the_model_may_remember(world):
    cfg, _ = world
    with pytest.raises(ValueError, match="knowledge cutoff"):
        run_period(PERIOD, replace(cfg, llm_knowledge_cutoff=date(2026, 7, 10)))


def test_development_runs_may_predate_the_cutoff_but_only_on_development_tickers(world):
    cfg, _ = world
    remembered = replace(cfg, llm_knowledge_cutoff=date(2026, 7, 31))
    dev = replace(PERIOD, name="dev", development=True)
    with pytest.raises(ValueError, match="development"):
        run_period(dev, remembered)  # OXY is not a development ticker
    run_period(dev, replace(remembered, development_tickers=("OXY",)))
