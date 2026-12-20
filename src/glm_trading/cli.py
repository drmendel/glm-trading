"""Command line: fetch | run | freeze | evaluate."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace

from . import edgar, evaluate, promptlib
from .config import COMPANIES, PERIODS, STRATEGIES, TEST_TICKER, load_config
from .pipeline import run_period
from .prices import fetch_dividends, fetch_prices, fetch_rates, validate_prices


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="glm-trading", description=__doc__)
    p.add_argument("--ticker", default=TEST_TICKER, choices=COMPANIES, help="the test stock (COKE) or a development stock")
    p.add_argument("--strategy", default="news", choices=STRATEGIES, help="news: contrarian rules (v8); trend: price rules (v7)")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download prices and SEC filings into data/")
    f.add_argument("--refresh", action="store_true", help="re-download even if cached")
    r = sub.add_parser("run", help="run one period end to end")
    r.add_argument("--period", choices=PERIODS, required=True)
    r.add_argument("--replay", action="store_true", help="use only cached LLM responses (no network, no API key)")
    r.add_argument("--no-llm", action="store_true", help="ablation: price rules only, no filing is read; writes <period>_no_llm")
    r.add_argument("--alt-exit", action="store_true", help="news rules: sell two weeks after good news; writes <period>_alt_exit")
    sub.add_parser("freeze", help="lock the prompts after prompt development")
    e = sub.add_parser("evaluate", help="metrics and look-ahead audit for a finished run")
    e.add_argument("--period", required=True, help="a finished run of the ticker, e.g. test or test_no_llm")
    args = p.parse_args(argv)
    cfg = load_config(args.ticker, args.strategy)
    lock = cfg.runs_dir.parents[1] / STRATEGIES["trend"] / "prompts.lock.json"

    if args.cmd == "fetch":
        for sym in (cfg.ticker, cfg.market_symbol):
            df = fetch_prices(sym, cfg, refresh=args.refresh)
            issues = validate_prices(df)
            print(f"{sym}: {len(df)} bars {df.index[0].date()}..{df.index[-1].date()}, {len(issues)} issues")
            for i in issues:
                print(f"  {i.day} {i.kind}: {i.detail}")
        rates = fetch_rates(cfg, refresh=args.refresh)
        print(f"T-bill yield: {len(rates)} days {rates.index[0].date()}..{rates.index[-1].date()}")
        dividends = fetch_dividends(cfg.ticker, cfg, refresh=args.refresh)
        print(f"{cfg.ticker}: {len(dividends)} cash dividends {dividends.index[0].date()}..{dividends.index[-1].date()}")
        filings = edgar.list_filings(cfg, cfg.history_start, cfg.data_end, refresh=args.refresh)
        for fl in filings:
            text = edgar.filing_text(fl, cfg, refresh=args.refresh)
            print(f"{fl.form:6} {fl.accession} accepted {fl.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} NY, {len(text)} chars")
    elif args.cmd == "run":
        if args.period == "test":
            promptlib.check_lock(lock)
        if args.alt_exit:
            cfg = replace(cfg, sell_weeks_after_good=2)
        meta = run_period(PERIODS[args.period], cfg, mode="replay" if args.replay else "live", use_llm=not args.no_llm)
        print(json.dumps(meta, indent=2))
    elif args.cmd == "freeze":
        print(json.dumps(promptlib.write_lock(lock), indent=2))
    elif args.cmd == "evaluate":
        s = evaluate.summarize(cfg, args.period)
        print(json.dumps(s, indent=2, default=float))


if __name__ == "__main__":
    main()
