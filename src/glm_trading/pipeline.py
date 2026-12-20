"""Runs one period end to end and writes the decision log, trades and equity curves to runs/<workflow>/<ticker>/<period>/."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd

from . import edgar, promptlib
from .backtest import Simulator, buy_and_hold
from .config import Config, Period
from .evidence import evidence_catalog, extraction_problems, load_or_extract, market_catalog, render_catalog
from .indicators import technical_snapshot
from .llm import LLMClient, LLMResult
from .prices import data_as_of, decision_dates, fetch_dividends, fetch_prices, fetch_rates, next_trading_day, staleness_days, validate_prices
from .risk import cites_new_fact, decide, decide_on_news, is_new_fact, news_tone, validation_problems
from .schemas import FUNDAMENTAL_SCHEMA, repair_fundamental


def evaluation_window(trading_days: pd.DatetimeIndex, dates: list[date]) -> tuple[date, date]:
    """First execution day (open after the first Decision Date) and the open after the last Decision Horizon."""
    start = next_trading_day(trading_days, dates[0])
    # The last Decision Horizon ends at the next week's Decision Date; evaluation ends at the following open.
    following = decision_dates(trading_days, Period("h", dates[-1] + timedelta(days=1), dates[-1] + timedelta(days=10)))
    end = next_trading_day(trading_days, following[0]) if following else None
    if start is None or end is None:
        raise ValueError("price data does not cover the evaluation window")
    return start, end


def canonical_id(evidence_id: str) -> str:
    return evidence_id.strip().strip("[]").strip()


def price_problems(name: str, df: pd.DataFrame, day: date, cfg: Config) -> list[str]:
    """R6 checks on one price series visible at the decision time."""
    problems = []
    lag = staleness_days(df, day)
    if lag is None or lag > cfg.max_price_staleness_days:
        problems.append(f"{name} prices stale (latest bar {lag} days old)")
    recent = data_as_of(df, day).iloc[-60:]
    issues = [i for i in validate_prices(recent) if i.kind in ("missing", "non_positive", "ohlc", "index")]
    if issues:
        problems.append(f"{name} price data invalid: {issues[0].kind} on {issues[0].day}")
    return problems


def check_period(period: Period, dates: list[date], cfg: Config) -> None:
    """The LLM could recall what followed a date inside its training data. Only prompt development may use such
    dates, and only on the development tickers; nothing measured there is reported as performance."""
    if period.development:
        if cfg.ticker not in cfg.development_tickers:
            raise ValueError(f"{cfg.ticker} is not a development ticker {cfg.development_tickers}")
    elif dates and dates[0] <= cfg.llm_knowledge_cutoff:
        raise ValueError(
            f"{period.name} starts {dates[0]}, on or before the model's knowledge cutoff {cfg.llm_knowledge_cutoff}: "
            "the LLM could recall what happened next"
        )


def fundamental_check(day: date, market: dict, facts: dict, client: LLMClient, cfg: Config) -> LLMResult:
    messages = [
        {"role": "system", "content": promptlib.render("fundamental_system", **promptlib.company_vars(cfg))},
        {
            "role": "user",
            "content": promptlib.render("fundamental_user", decision_date=day.isoformat(), market=render_catalog(market), facts=render_catalog(facts)),
        },
    ]
    return client.complete_json("fundamental", messages, FUNDAMENTAL_SCHEMA, meta={"decision_date": day.isoformat()}, repair=repair_fundamental)


def run_period(period: Period, cfg: Config, mode: str = "live", use_llm: bool = True) -> dict:
    """`use_llm=False`: the rules-only ablation. No filing is read and no model is called."""
    if cfg.strategy == "news" and not use_llm:
        raise ValueError("the news rules need the LLM: the rules-only ablation exists for --strategy trend")
    run_name = period.name if use_llm else f"{period.name}_no_llm"
    if cfg.sell_weeks_after_good is not None:
        run_name += "_alt_exit"
    out_dir = cfg.runs_dir / run_name
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "llm_calls.jsonl"
    log_path.unlink(missing_ok=True)
    client = LLMClient(cfg, mode=mode, log_path=log_path)

    stock = fetch_prices(cfg.ticker, cfg)
    market = fetch_prices(cfg.market_symbol, cfg)
    rates, dividends = fetch_rates(cfg), fetch_dividends(cfg.ticker, cfg)
    filings = edgar.list_filings(cfg, cfg.history_start, cfg.data_end) if use_llm else []
    dates = decision_dates(stock.index, period)
    check_period(period, dates, cfg)
    start, end = evaluation_window(stock.index, dates)
    earlier = decision_dates(stock.index, Period("earlier", dates[0] - timedelta(days=21), dates[0] - timedelta(days=1)))
    previous = earlier[-1:] + dates  # previous[i] is the decision before dates[i]

    sim = Simulator(stock.loc[pd.Timestamp(start) : pd.Timestamp(end)], cfg, rates, dividends)
    extracted: dict[str, object] = {}
    records = []
    tones: list[str | None] = []
    for i, day in enumerate(dates):
        sim.advance_to(day)
        snap = technical_snapshot(stock, market, day, cfg)
        visible = edgar.available_filings(filings, day, cfg)
        # every filing accepted by the cut-off, any age: the memory for marking repeated amounts
        known = [f for f in filings if edgar.is_available(f, day, cfg)]
        for f in known:
            if f.accession not in extracted:
                extracted[f.accession] = load_or_extract(f, edgar.filing_text(f, cfg), client, cfg)
        pairs = [(f, extracted[f.accession]) for f in visible]
        history = [(f, extracted[f.accession]) for f in known]
        facts = evidence_catalog(pairs, day, previous[i], cfg, history)
        market_items = market_catalog(snap, cfg)
        catalog = {**market_items, **facts}

        # Without a filing fact no red flag is possible; v8 asks only when there is something new to judge.
        llm_needed = any(is_new_fact(x) for x in facts.values()) if cfg.strategy == "news" else bool(facts)
        tones.append(news_tone(facts))
        res = fundamental_check(day, market_items, facts, client, cfg) if llm_needed else None
        llm = res.data if (res and res.ok) else None
        raw_ids = list(llm["evidence_ids"]) if llm else []
        if llm:
            # Formatting only (surrounding brackets/whitespace); an invented id still fails R6.
            llm["evidence_ids"] = [canonical_id(e) for e in raw_ids]
        llm_problems = validation_problems(llm, llm_needed, day, catalog, cfg)
        unreadable = extraction_problems(pairs, previous[i], cfg)
        llm_problems += unreadable
        if llm_needed:  # the market series is context for the LLM only
            llm_problems += price_problems(cfg.market_symbol, market, day, cfg)
        if res and not res.ok:
            llm_problems.append(f"LLM output invalid after retry: {res.error}")
        position = sim.position_text()
        exposure = round(sim.exposure, 4)
        rule_input, rules = (tones, decide_on_news) if cfg.strategy == "news" else (snap, decide)
        d = rules(exposure, rule_input, llm, cfg, price_problems(cfg.ticker, stock, day, cfg), llm_problems, fresh=cites_new_fact(llm, catalog))
        sim.submit(d.final, d.target)

        exec_day = next_trading_day(stock.index, day)
        next_exec = next_trading_day(stock.index, dates[i + 1]) if i + 1 < len(dates) else end
        outcome = float(stock.loc[pd.Timestamp(next_exec), "Open"] / stock.loc[pd.Timestamp(exec_day), "Open"] - 1)
        records.append(
            {
                "decision_date": day.isoformat(),
                "position_before": position,
                "exposure_before": exposure,
                "snapshot": snap,
                "filings_visible": [f.accession for f in visible],
                "filings_unreadable": unreadable,
                "facts_visible": len(facts),
                "news_tone": tones[-1],
                "llm_called": llm_needed,
                "llm_ok": bool(llm) or not llm_needed,
                "llm": llm,
                "llm_keys": [a["key"] for a in res.attempts] if res else [],
                "evidence_ids_raw": raw_ids,
                "final": d.final,
                "target_exposure": round(d.target, 4),
                "rules_fired": d.fired,
                "reasons": d.reasons,
                "execution_day": exec_day.isoformat(),
                "outcome_open_to_open": round(outcome, 5),
                "outcome_window_end": next_exec.isoformat(),
            }
        )

    sim.advance_to(end - timedelta(days=1))
    sim.close_out(end)
    bh = buy_and_hold(stock, start, end, cfg, rates, dividends)

    with (out_dir / "decisions.jsonl").open("w") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    pd.DataFrame([asdict(t) for t in sim.trades], columns=["entry_day", "entry_price", "exit_day", "exit_price", "exit_reason"]).to_csv(
        out_dir / "trades.csv", index=False
    )
    eq = pd.DataFrame({"strategy": pd.Series(sim.equity), "buy_and_hold": pd.Series(bh.equity), "exposure": pd.Series(sim.exposure_days)})
    eq.index.name = "date"
    eq.to_csv(out_dir / "equity.csv")
    meta = {
        "period": run_name,
        "decision_dates": [d.isoformat() for d in dates],
        "evaluation_start": start.isoformat(),
        "evaluation_end": end.isoformat(),
        "mode": mode,
        "use_llm": use_llm,
        "accounts": {
            name: {k: round(getattr(a, k), 2) for k in ("orders", "costs", "traded_value", "interest", "dividends_received")}
            for name, a in (("strategy", sim), ("buy_and_hold", bh))
        },
        "model": cfg.llm_model,
        "prompt_fingerprint": promptlib.fingerprint(),
        "parameters": {k: str(v) for k, v in asdict(cfg).items() if k not in ("sec_user_agent", "llm_base_url") and not k.endswith("_dir")},
        "filings_extracted": {k: {"ok": v.ok, "facts": len(v.facts), "rejected": len(v.rejected), "calls": len(v.llm_keys)} for k, v in extracted.items()},
    }
    (out_dir / "run.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta
