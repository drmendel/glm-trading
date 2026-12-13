"""Command line: fetch | run | freeze | evaluate."""

from __future__ import annotations

import argparse
import json

from . import edgar, evaluate, promptlib
from .config import PERIODS, load_config
from .pipeline import run_period
from .prices import fetch_prices, validate_prices


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="glm-trading", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download prices and SEC filings into data/")
    f.add_argument("--refresh", action="store_true", help="re-download even if cached")
    r = sub.add_parser("run", help="run one period end to end")
    r.add_argument("--period", choices=PERIODS, required=True)
    r.add_argument("--replay", action="store_true", help="use only cached LLM responses (no network, no API key)")
    sub.add_parser("freeze", help="lock the prompts after the Design Period")
    e = sub.add_parser("evaluate", help="metrics, look-ahead audit and figures for a finished run")
    e.add_argument("--period", choices=PERIODS, required=True)
    args = p.parse_args(argv)
    cfg = load_config()
    lock = cfg.runs_dir / "prompts.lock.json"

    if args.cmd == "fetch":
        for sym in (cfg.ticker, cfg.market_symbol):
            df = fetch_prices(sym, cfg, refresh=args.refresh)
            issues = validate_prices(df)
            print(f"{sym}: {len(df)} bars {df.index[0].date()}..{df.index[-1].date()}, {len(issues)} issues")
            for i in issues:
                print(f"  {i.day} {i.kind}: {i.detail}")
        filings = edgar.list_filings(cfg, cfg.history_start, cfg.data_end, refresh=args.refresh)
        for fl in filings:
            text = edgar.filing_text(fl, cfg, refresh=args.refresh)
            print(f"{fl.form:6} {fl.accession} accepted {fl.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} NY, {len(text)} chars")
    elif args.cmd == "run":
        if args.period == "test":
            promptlib.check_lock(lock)
        meta = run_period(PERIODS[args.period], cfg, mode="replay" if args.replay else "live")
        print(json.dumps(meta, indent=2))
    elif args.cmd == "freeze":
        print(json.dumps(promptlib.write_lock(lock), indent=2))
    elif args.cmd == "evaluate":
        s = evaluate.summarize(cfg, args.period)
        evaluate.figures(cfg, args.period, cfg.runs_dir / args.period)
        print(json.dumps(s, indent=2, default=float))


if __name__ == "__main__":
    main()
