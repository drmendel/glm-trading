"""Metrics and the look-ahead audit for a finished period run."""

from __future__ import annotations

import json
import math
from datetime import datetime

import pandas as pd

from .backtest import overnight_interest
from .config import Config
from .edgar import decision_cutoff, list_filings
from .prices import fetch_rates


def load_run(cfg: Config, period: str) -> tuple[list[dict], pd.DataFrame, pd.DataFrame, dict]:
    d = cfg.runs_dir / period
    records = [json.loads(line) for line in (d / "decisions.jsonl").read_text().splitlines()]
    eq = pd.read_csv(d / "equity.csv", index_col="date", parse_dates=["date"])
    trades = pd.read_csv(d / "trades.csv") if (d / "trades.csv").stat().st_size > 1 else pd.DataFrame()
    meta = json.loads((d / "run.json").read_text())
    return records, eq, trades, meta


def equity_metrics(eq: pd.Series, initial: float, rates: pd.Series | None = None) -> dict:
    """Performance from `initial` capital at the first open. The Sharpe ratio uses returns above the T-bill
    yield, because a partly invested portfolio would otherwise be credited for its interest."""
    days = [pd.Timestamp(d) for d in eq.index]
    values = pd.Series([initial, *eq.tolist()])
    rets = values.pct_change().dropna().reset_index(drop=True)
    riskless = pd.Series([0.0] + [overnight_interest(1.0, rates, a, b) for a, b in zip(days, days[1:])])
    ratio = lambda r: r.mean() / r.std() * math.sqrt(252) if r.std() > 0 else float("nan")
    total = values.iloc[-1] / initial - 1
    years = (days[-1] - days[0]).days / 365.25
    return {
        "total_return": total,
        "cagr": (1 + total) ** (1 / years) - 1,
        "ann_volatility": rets.std() * math.sqrt(252),
        "sharpe": ratio(rets - riskless),
        "sharpe_zero_rf": ratio(rets),
        "max_drawdown": (values / values.cummax() - 1).min(),
    }


def hit_rate(records: list[dict], always_invested: bool = False) -> float | None:
    """Share of weeks in which the stock rose, among the weeks the portfolio held it."""
    held = [r["outcome_open_to_open"] > 0 for r in records if always_invested or r["target_exposure"] > 0]
    return sum(held) / len(held) if held else None


def decision_stats(records: list[dict]) -> dict:
    count = lambda xs: pd.Series(list(xs), dtype=object).value_counts().to_dict()
    answers = [r["llm"] for r in records if r["llm"]]
    return {
        "n_decisions": len(records),
        "final_counts": count(r["final"] for r in records),
        "rules_fired_counts": count(rule for r in records for rule in r["rules_fired"]),
        "assessments": count(a["assessment"] for a in answers),
        "event_types": count(a["event_type"] for a in answers),
        "weeks_in_stock": sum(r["target_exposure"] > 0 for r in records),
    }


def llm_layer(cfg: Config, period: str, records: list[dict], meta: dict) -> dict | None:
    """The LLM evaluated on its own: groundedness, schema validity, abstention, vetoes, latency and cost."""
    if not meta["use_llm"]:
        return None
    filings = meta["filings_extracted"].values()
    asked = [r for r in records if r["llm_called"]]
    calls = [json.loads(line) for line in (cfg.runs_dir / period / "llm_calls.jsonl").read_text().splitlines()]
    latency = pd.Series([c["latency_s"] for c in calls], dtype=float)
    usage = lambda k: sum((c["usage"] or {}).get(k) or 0 for c in calls)
    veto = "R5" if meta["parameters"].get("strategy", "trend") == "trend" else "R3"
    states = [r["llm"]["assessment"] for r in asked if r["llm"]]
    return {
        "filings": len(filings),
        "facts_grounded": sum(f["facts"] for f in filings),
        "facts_total": sum(f["facts"] + f["rejected"] for f in filings),
        "answers_total": len(filings) + len(asked),
        "answers_valid_first_try": sum(f["ok"] and f["calls"] == 1 for f in filings) + sum(r["llm_ok"] and len(r["llm_keys"]) == 1 for r in asked),
        "answers_valid": sum(f["ok"] for f in filings) + sum(r["llm_ok"] for r in asked),
        "weekly_checks": len(asked),
        "abstained": sum(x in ("UNCERTAIN", "NOT_RELEVANT") for x in states),
        "uncertain": states.count("UNCERTAIN"),
        "vetoes": [{"decision_date": r["decision_date"], "next_week": r["outcome_open_to_open"],
                    "changed_position": r["exposure_before"] > 0 and r["rules_fired"] == [veto]} for r in records if veto in r["rules_fired"]],
        "calls": len(calls),
        "median_latency_s": float(latency.median()),
        "total_latency_s": float(latency.sum()),
        "prompt_tokens": usage("prompt_tokens"),
        "completion_tokens": usage("completion_tokens"),
    }


def lookahead_audit(records: list[dict], cfg: Config) -> list[str]:
    """Re-check every record: nothing used may post-date its decision cut-off. Empty list = clean."""
    filings = {f.accession: f for f in list_filings(cfg, cfg.history_start, cfg.data_end)}
    problems = []
    for r in records:
        day = datetime.fromisoformat(r["decision_date"]).date()
        cutoff = decision_cutoff(day, cfg)
        snap = r["snapshot"]
        if snap["price_date"] > r["decision_date"]:
            problems.append(f"{day}: stock bar {snap['price_date']} after decision date")
        if snap.get("market_date") and snap["market_date"] > r["decision_date"]:
            problems.append(f"{day}: market bar {snap['market_date']} after decision date")
        for acc in r["filings_visible"]:
            if filings[acc].accepted > cutoff:
                problems.append(f"{day}: filing {acc} visible before its acceptance")
        for e in (r["llm"] or {}).get("evidence_ids", []):
            acc = e.split(":")[0]
            if acc in filings and filings[acc].accepted > cutoff:
                problems.append(f"{day}: cited {e} accepted after cut-off")
        if r["execution_day"] <= r["decision_date"]:
            problems.append(f"{day}: executed on or before the decision date")
    return problems


def summarize(cfg: Config, period: str) -> dict:
    records, eq, trades, meta = load_run(cfg, period)
    rates = fetch_rates(cfg)
    summary = {"period": period, "evaluation": [meta["evaluation_start"], meta["evaluation_end"]]}
    for side in ("strategy", "buy_and_hold"):
        curve, account = eq[side].dropna(), meta["accounts"][side]
        m = equity_metrics(curve, cfg.initial_capital, rates)
        years = (curve.index[-1] - curve.index[0]).days / 365.25
        m["hit_rate"] = hit_rate(records, always_invested=side == "buy_and_hold")
        m["turnover"] = account["traded_value"] / float(curve.mean()) / years  # value traded a year / mean equity
        m["costs"], m["orders"] = account["costs"], account["orders"]
        summary[side] = m
    summary["strategy"]["avg_exposure"] = float(eq["exposure"].mean())
    summary["dividends"] = {k: v["dividends_received"] for k, v in meta["accounts"].items()}
    summary["interest"] = {k: v["interest"] for k, v in meta["accounts"].items()}
    summary["round_trips"] = len(trades)
    summary["decisions"] = decision_stats(records)
    summary["llm_layer"] = llm_layer(cfg, period, records, meta)
    summary["lookahead_audit_problems"] = lookahead_audit(records, cfg)
    (cfg.runs_dir / period / "summary.json").write_text(json.dumps(summary, indent=2, default=float) + "\n")
    return summary
