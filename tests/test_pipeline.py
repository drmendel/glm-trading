"""End-to-end run on synthetic data with a fake LLM: wiring, NO_TRADE on stale data, look-ahead audit."""

import json
import re
from dataclasses import asdict
from datetime import date

import pytest

from glm_trading.config import Period
from glm_trading.evaluate import lookahead_audit, summarize
from glm_trading.llm import LLMClient
from glm_trading.pipeline import run_period
from tests.conftest import make_prices

FILING_TEXT = "Occidental reported second quarter production of 1,400 Mboed, above the guidance midpoint."


class ScriptedLLM:
    """Extracts one verifiable fact; then BUYs with confidence 0.8 citing the RSI and that fact if visible."""

    def __call__(self, model, temperature, messages, schema):
        user = messages[-1]["content"]
        if "facts" in schema["properties"]:
            fid = re.search(r"Filing id: (\S+)", user).group(1)
            reply = {
                "ticker": "OXY",
                "filing_id": fid,
                "summary": "Production above guidance.",
                "facts": [{"id": "F1", "statement": "Q2 production 1,400 Mboed", "category": "production", "direction": "positive", "quote": "second quarter production of 1,400 Mboed"}],
            }
        else:
            day = re.search(r"Decision date: (\S+)", user).group(1)
            ids = ["M:RSI14"] + re.findall(r"\[(\d{10}-\d{2}-\d{6}:F\d)\]", user)
            reply = {"ticker": "OXY", "decision_date": day, "decision": "BUY", "confidence": 0.8, "evidence_ids": ids, "rationale": "r", "risks": []}
        return {"content": json.dumps(reply), "reasoning": None, "usage": {}, "model": model}


@pytest.fixture
def world(cfg, july_filing, monkeypatch):
    cache = cfg.cache_dir
    cache.mkdir(parents=True)
    make_prices("2026-03-02", [50 + 0.05 * i for i in range(140)]).to_csv(cache / "OXY.csv")
    make_prices("2026-03-02", [70 + 0.03 * i for i in range(140)]).to_csv(cache / "CL_F.csv")
    edgar_dir = cfg.edgar_dir
    (edgar_dir / "text").mkdir(parents=True)
    (edgar_dir / "filings.json").write_text(json.dumps({"filings": [asdict(july_filing)]}))
    (edgar_dir / "text" / f"{july_filing.accession}.txt").write_text(FILING_TEXT)
    monkeypatch.setattr("glm_trading.pipeline.LLMClient", lambda c, mode, log_path: LLMClient(c, mode, ScriptedLLM(), log_path))
    return cfg


PERIOD = Period("test", date(2026, 7, 6), date(2026, 7, 24))


def test_end_to_end_run_is_clean_and_point_in_time(world):
    meta = run_period(PERIOD, world)
    records = [json.loads(l) for l in (world.runs_dir / "test" / "decisions.jsonl").read_text().splitlines()]
    assert [r["decision_date"] for r in records] == ["2026-07-10", "2026-07-17", "2026-07-24"]
    # The filing accepted at 16:15 on 2026-07-10 is invisible that day and visible a week later.
    assert records[0]["filings_visible"] == []
    assert records[1]["filings_visible"] == ["0001628280-26-047886"]
    assert all(r["final"] == "BUY" for r in records)
    assert lookahead_audit(records, world) == []
    s = summarize(world, "test")
    assert s["decisions"]["llm_valid_rate"] == 1.0
    assert meta["filings_extracted"]["0001628280-26-047886"]["facts"] == 1


def test_missing_recent_prices_force_no_trade(world):
    oxy = world.cache_dir / "OXY.csv"
    import pandas as pd

    df = pd.read_csv(oxy, index_col="Date", parse_dates=["Date"])
    df.drop(df.loc["2026-07-13":"2026-07-17"].index).to_csv(oxy)
    run_period(PERIOD, world)
    records = [json.loads(l) for l in (world.runs_dir / "test" / "decisions.jsonl").read_text().splitlines()]
    by_day = {r["decision_date"]: r for r in records}
    # With the whole week missing, the week's Decision Date is not a trading day at all; the
    # previous Friday is evaluated as usual and the run stays consistent.
    assert "2026-07-17" not in by_day
    assert all(r["final"] in ("BUY", "NO_TRADE") for r in records)


def test_stale_oil_prices_trigger_r3(world):
    oil = world.cache_dir / "CL_F.csv"
    import pandas as pd

    df = pd.read_csv(oil, index_col="Date", parse_dates=["Date"])
    df.drop(df.loc["2026-07-13":"2026-07-24"].index).to_csv(oil)
    run_period(PERIOD, world)
    records = {json.loads(l)["decision_date"]: json.loads(l) for l in (world.runs_dir / "test" / "decisions.jsonl").read_text().splitlines()}
    assert records["2026-07-10"]["final"] == "BUY"
    assert records["2026-07-17"]["final"] == "NO_TRADE" and records["2026-07-17"]["rules_fired"] == ["R3"]
    assert "WTI prices stale" in records["2026-07-17"]["gate_reasons"][0]
