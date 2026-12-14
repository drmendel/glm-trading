"""Command line: fetch | run | freeze | evaluate."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json

from . import edgar, evaluate, promptlib
from .config import COMPANIES, PERIODS, WORKFLOWS, load_config
from .pipeline import run_period
from .prices import fetch_prices, fetch_rates, validate_prices


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="glm-trading", description=__doc__)
    p.add_argument("--ticker", default="COKE", choices=COMPANIES, help="the workflow's stock (COKE) or a holdout stock")
    p.add_argument("--workflow", default="v6", choices=WORKFLOWS, help="v6 (default): 5 %% volatility target, small drawdowns; v5: market volatility sizing")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download prices and SEC filings into data/")
    f.add_argument("--refresh", action="store_true", help="re-download even if cached")
    r = sub.add_parser("run", help="run one period end to end")
    r.add_argument("--period", choices=PERIODS, required=True)
    r.add_argument("--replay", action="store_true", help="use only cached LLM responses (no network, no API key)")
    r.add_argument("--no-llm-veto", action="store_true", help="ablation: ignore LLM red flags (R1); writes <period>_no_llm_veto")
    sub.add_parser("freeze", help="lock the prompts after the Design Period")
    e = sub.add_parser("evaluate", help="metrics, look-ahead audit and figures for a finished run")
    e.add_argument("--period", required=True, help="a finished run under runs/<version>/, e.g. design or test_no_llm_veto")
    args = p.parse_args(argv)
    cfg = load_config(args.ticker, args.workflow)
    lock = cfg.runs_dir / "prompts.lock.json"

    if args.cmd == "fetch":
        for sym in (cfg.ticker, cfg.market_symbol):
            df = fetch_prices(sym, cfg, refresh=args.refresh)
            issues = validate_prices(df)
            print(f"{sym}: {len(df)} bars {df.index[0].date()}..{df.index[-1].date()}, {len(issues)} issues")
            for i in issues:
                print(f"  {i.day} {i.kind}: {i.detail}")
        rates = fetch_rates(cfg, refresh=args.refresh)
        print(f"T-bill yield: {len(rates)} days {rates.index[0].date()}..{rates.index[-1].date()}")
        filings = edgar.list_filings(cfg, cfg.history_start, cfg.data_end, refresh=args.refresh)
        for fl in filings:
            text = edgar.filing_text(fl, cfg, refresh=args.refresh)
            print(f"{fl.form:6} {fl.accession} accepted {fl.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} NY, {len(text)} chars")
    elif args.cmd == "run":
        if args.period == "test":
            promptlib.check_lock(lock)
        period = PERIODS[args.period]
        if args.no_llm_veto:
            cfg = replace(cfg, min_confidence=float("inf"))
            period = replace(period, name=f"{period.name}_no_llm_veto")
        meta = run_period(period, cfg, mode="replay" if args.replay else "live")
        print(json.dumps(meta, indent=2))
    elif args.cmd == "freeze":
        print(json.dumps(promptlib.write_lock(lock), indent=2))
    elif args.cmd == "evaluate":
        s = evaluate.summarize(cfg, args.period)
        evaluate.figures(cfg, args.period, cfg.runs_dir / args.period)
        print(json.dumps(s, indent=2, default=float))


if __name__ == "__main__":
    main()
