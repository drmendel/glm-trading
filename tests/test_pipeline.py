"""End-to-end run on synthetic data with a fake LLM: wiring, point-in-time evidence, R3 on stale data, audit."""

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
        user = messages[-1]["content"]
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
    # OXY falls steadily with low volatility (full exposure by R2), so only a red flag can trigger an exit.
    make_prices("2025-06-02", [80 - 0.08 * i for i in range(320)]).to_csv(cache / "OXY.csv")
    make_prices("2025-06-02", [400 + 0.5 * i for i in range(320)]).to_csv(cache / "SPY.csv")
    pd.DataFrame({"rate_pct": 4.0}, index=pd.bdate_range("2025-06-02", periods=320).rename("Date")).to_csv(cache / "IRX.csv")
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


def test_end_to_end_default_long_then_red_flag_exit(world):
    cfg, llm = world
    run_period(PERIOD, cfg)
    recs = records(cfg)
    assert [r["decision_date"] for r in recs] == ["2026-07-10", "2026-07-17", "2026-07-24"]
    # 16:15 filing is invisible on 2026-07-10: no facts, no LLM call, default long (BUY).
    assert recs[0]["filings_visible"] == [] and not recs[0]["llm_called"] and recs[0]["final"] == "BUY"
    # Visible a week later: a confident red flag on a fresh filing vetoes the exposure -> SELL.
    assert recs[1]["final"] == "SELL" and recs[1]["rules_fired"] == ["R1"] and recs[1]["target_exposure"] == 0.0
    # Two weeks after the filing the flag is stale (already priced): back to the volatility-sized exposure.
    assert recs[2]["final"] == "BUY" and recs[2]["llm"]["material_negative"] and recs[2]["rules_fired"] == []
    assert llm.fundamental_calls == 2
    assert lookahead_audit(recs, cfg) == []
    s = summarize(cfg, "test")
    assert s["trades"]["n_trades"] == 2 and s["decisions"]["red_flags_raised"] == 2 and s["decisions"]["red_flag_veto_weeks"] == 1


def test_stale_market_prices_trigger_r3(world):
    cfg, _ = world
    spy = cfg.cache_dir / "SPY.csv"
    df = pd.read_csv(spy, index_col="Date", parse_dates=["Date"])
    df.drop(df.loc["2026-07-13":"2026-07-24"].index).to_csv(spy)
    run_period(PERIOD, cfg)
    by_day = {r["decision_date"]: r for r in records(cfg)}
    assert by_day["2026-07-10"]["final"] == "BUY"
    assert by_day["2026-07-17"]["final"] == "NO_TRADE" and "R3" in by_day["2026-07-17"]["rules_fired"]
    assert any("SPY prices stale" in r for r in by_day["2026-07-17"]["reasons"])


def test_refuses_decision_dates_the_model_may_remember(world):
    cfg, _ = world
    with pytest.raises(ValueError, match="knowledge cutoff"):
        run_period(PERIOD, replace(cfg, llm_knowledge_cutoff=date(2026, 7, 10)))
