"""How much the news rules of workflow v8 depend on their definition. Replays cached LLM answers only.

Usage:  python research/news_rule_variants.py [TICKER ...]      (default: COKE KO PEP KDP)

The main rule was fixed before its return was computed. The variants are shown to judge how stable it is, not to
choose from: picking the best row would fit the rule to this period.
"""

from __future__ import annotations

import json
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from glm_trading import pipeline, risk
from glm_trading.config import PERIODS, load_config
from glm_trading.evaluate import equity_metrics, load_run
from glm_trading.prices import fetch_rates


def tone_with_repeats(catalog: dict) -> str | None:
    """news_tone, but amounts an earlier filing already reported count again."""
    return risk.news_tone({k: {**v, "repeat_of": None} for k, v in catalog.items() if v["kind"] == "filing"})


VARIANTS = {
    "main rule": ({}, risk.news_tone),
    "sell after 1 good week": ({"good_weeks_to_sell": 1}, risk.news_tone),
    "sell after 3 good weeks": ({"good_weeks_to_sell": 3}, risk.news_tone),
    "sell 2 weeks after good news": ({"sell_weeks_after_good": 2}, risk.news_tone),
    "repeated facts count as news": ({}, tone_with_repeats),
}


def run(ticker: str, changes: dict, tone) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        cfg = replace(load_config(ticker), runs_dir=Path(tmp), **changes)
        pipeline.news_tone = tone
        meta = pipeline.run_period(PERIODS["test"], cfg, mode="replay")
        records, eq, trades, _ = load_run(cfg, meta["period"])
        rates = fetch_rates(cfg)
        m, b = (equity_metrics(eq[c].dropna(), cfg.initial_capital, rates) for c in ("strategy", "buy_and_hold"))
    return {"return": m["total_return"], "sharpe": m["sharpe"], "drawdown": m["max_drawdown"], "orders": meta["accounts"]["strategy"]["orders"],
            "bad_weeks": sum(r["news_tone"] == "bad" for r in records), "bh_return": b["total_return"], "bh_sharpe": b["sharpe"],
            "bh_drawdown": b["max_drawdown"], "exposure": float(eq["exposure"].mean())}


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "runs" / "v8" / "variants.json"
    found = json.loads(out.read_text()) if out.exists() else {}
    tickers = sys.argv[1:] or ["COKE", "KO", "PEP", "KDP"]
    with ProcessPoolExecutor() as pool:
        jobs = {t: {name: pool.submit(run, t, *v) for name, v in VARIANTS.items()} for t in tickers}
    for t in tickers:
        found[t] = {name: job.result() for name, job in jobs[t].items()}
        for name, r in found[t].items():
            print(f"{t:5}{name:31}{r['return']:+7.1%}  Sharpe {r['sharpe']:5.2f}  drawdown {r['drawdown']:6.1%}  bad weeks {r['bad_weeks']}  orders {r['orders']:2}"
                  f"  in stock {r['exposure']:4.0%} | buy-and-hold {r['bh_return']:+.1%}, {r['bh_sharpe']:.2f}, {r['bh_drawdown']:.1%}")
    out.write_text(json.dumps(found, indent=1) + "\n")
