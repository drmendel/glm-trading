"""Runs one period end to end and writes the decision log, trades and equity curves to runs/<period>/."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd

from . import edgar, promptlib
from .backtest import Simulator, buy_and_hold
from .config import Config, Period
from .evidence import evidence_catalog, load_or_extract, render_catalog
from .indicators import technical_snapshot
from .llm import LLMClient
from .prices import data_as_of, decision_dates, fetch_prices, next_trading_day, staleness_days, validate_prices
from .risk import gate, validation_problems
from .schemas import DECISION_SCHEMA


def evaluation_window(trading_days: pd.DatetimeIndex, dates: list[date]) -> tuple[date, date]:
    """First execution day (open after the first Decision Date) and the open after the last Decision Horizon."""
    start = next_trading_day(trading_days, dates[0])
    # The last Decision Horizon ends at the next week's Decision Date; evaluation ends at the following open.
    following = decision_dates(trading_days, Period("h", dates[-1] + timedelta(days=1), dates[-1] + timedelta(days=10)))
    end = next_trading_day(trading_days, following[0]) if following else None
    if start is None or end is None:
        raise ValueError("price data does not cover the evaluation window")
    return start, end


def market_problems(oxy: pd.DataFrame, oil: pd.DataFrame, day: date, cfg: Config) -> list[str]:
    """R3 checks on the market data visible at the decision time."""
    problems = []
    for name, df in (("OXY", oxy), ("WTI", oil)):
        lag = staleness_days(df, day if name == "OXY" else day - timedelta(days=1))
        if lag is None or lag > cfg.max_price_staleness_days:
            problems.append(f"{name} prices stale (latest bar {lag} days old)")
        recent = data_as_of(df, day).iloc[-60:]
        issues = [i for i in validate_prices(recent) if i.kind in ("missing", "non_positive", "ohlc", "index")]
        if issues:
            problems.append(f"{name} price data invalid: {issues[0].kind} on {issues[0].day}")
    return problems


def decide(day: date, position: str, catalog: dict, client: LLMClient, cfg: Config):
    messages = [
        {"role": "system", "content": promptlib.load("decision_system")},
        {
            "role": "user",
            "content": promptlib.render("decision_user", decision_date=day.isoformat(), position=position, evidence=render_catalog(catalog)),
        },
    ]
    return client.complete_json("decision", messages, DECISION_SCHEMA, meta={"decision_date": day.isoformat()})


def run_period(period: Period, cfg: Config, mode: str = "live") -> dict:
    out_dir = cfg.runs_dir / period.name
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "llm_calls.jsonl"
    log_path.unlink(missing_ok=True)
    client = LLMClient(cfg, mode=mode, log_path=log_path)

    oxy = fetch_prices(cfg.ticker, cfg)
    oil = fetch_prices(cfg.oil_symbol, cfg)
    filings = edgar.list_filings(cfg, cfg.history_start, cfg.data_end)
    dates = decision_dates(oxy.index, period)
    start, end = evaluation_window(oxy.index, dates)

    sim = Simulator(oxy.loc[pd.Timestamp(start) : pd.Timestamp(end)], cfg)
    extracted: dict[str, object] = {}
    records = []
    for i, day in enumerate(dates):
        sim.advance_to(day)
        snap = technical_snapshot(oxy, oil, day, cfg)
        visible = edgar.available_filings(filings, day, cfg)
        pairs = []
        for f in visible:
            if f.accession not in extracted:
                extracted[f.accession] = load_or_extract(f, edgar.filing_text(f, cfg), client, cfg)
            pairs.append((f, extracted[f.accession]))
        catalog = evidence_catalog(snap, pairs, day, cfg)
        position = sim.position_text()
        res = decide(day, position, catalog, client, cfg)
        problems = validation_problems(res.data if res.ok else None, day, catalog, cfg, market_problems(oxy, oil, day, cfg))
        if not res.ok:
            problems.append(f"LLM output invalid after retry: {res.error}")
        g = gate(res.data if res.ok else None, snap, problems, cfg)
        sim.submit(g.final, snap["atr14"])

        exec_day = next_trading_day(oxy.index, day)
        next_exec = next_trading_day(oxy.index, dates[i + 1]) if i + 1 < len(dates) else end
        outcome = float(oxy.loc[pd.Timestamp(next_exec), "Open"] / oxy.loc[pd.Timestamp(exec_day), "Open"] - 1)
        records.append(
            {
                "decision_date": day.isoformat(),
                "position_before": position,
                "snapshot": snap,
                "filings_visible": [f.accession for f in visible],
                "catalog_size": len(catalog),
                "llm_ok": res.ok,
                "llm": res.data,
                "llm_keys": [a["key"] for a in res.attempts],
                "proposed": g.proposed,
                "final": g.final,
                "rules_fired": g.fired,
                "gate_reasons": g.reasons,
                "execution_day": exec_day.isoformat(),
                "outcome_open_to_open": round(outcome, 5),
                "outcome_window_end": next_exec.isoformat(),
            }
        )

    sim.advance_to(end - timedelta(days=1))
    sim.close_out(end)
    bh = buy_and_hold(oxy, start, end, cfg)

    with (out_dir / "decisions.jsonl").open("w") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    trades = pd.DataFrame([asdict(t) for t in sim.trades])
    trades.to_csv(out_dir / "trades.csv", index=False)
    eq = pd.DataFrame({"strategy": pd.Series(sim.equity), "buy_and_hold": bh, "long": pd.Series(sim.long_days)})
    eq.index.name = "date"
    eq.to_csv(out_dir / "equity.csv")
    meta = {
        "period": period.name,
        "decision_dates": [d.isoformat() for d in dates],
        "evaluation_start": start.isoformat(),
        "evaluation_end": end.isoformat(),
        "mode": mode,
        "model": cfg.llm_model,
        "prompt_fingerprint": promptlib.fingerprint(),
        "filings_extracted": {k: {"ok": v.ok, "facts": len(v.facts), "rejected": len(v.rejected)} for k, v in extracted.items()},
    }
    (out_dir / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta
