"""Apply the success test fixed in research/v5_protocol.md to the frozen v5 holdout runs.

v5 is better than buy-and-hold if, over the nine holdout stocks: mean total return is higher, mean
Sharpe ratio is at least as high, and v5 beats buy-and-hold's return on at least 5 of the 9.

    python research/holdout_verdict.py
"""

from __future__ import annotations

import json
from pathlib import Path

RUNS = Path(__file__).parent.parent / "runs" / "v5"
HOLDOUT = ("PG", "CL", "KMB", "GIS", "HSY", "MO", "MNST", "WMT", "COST")


def load(ticker: str, period: str) -> dict:
    return json.loads((RUNS / ticker / period / "summary.json").read_text())


def main() -> None:
    rows = []
    for t in HOLDOUT:
        s, a = load(t, "test"), load(t, "test_no_llm_veto")
        rows.append({"ticker": t, "v5": s["strategy"], "abl": a["strategy"], "bh": s["buy_and_hold"],
                     "vetoes": s["decisions"]["red_flag_veto_weeks"], "audit": len(s["lookahead_audit_problems"])})
    print(f"{'stock':6} {'v5':>8} {'no LLM':>8} {'B&H':>8} | {'Sharpe v5':>9} {'B&H':>6} | {'DD v5':>7} {'B&H':>7} | exp  vetoes audit")
    for r in rows:
        v, a, b = r["v5"], r["abl"], r["bh"]
        print(f"{r['ticker']:6} {v['total_return']:+8.1%} {a['total_return']:+8.1%} {b['total_return']:+8.1%} | "
              f"{v['sharpe']:9.2f} {b['sharpe']:6.2f} | {v['max_drawdown']:+7.1%} {b['max_drawdown']:+7.1%} | "
              f"{v['avg_exposure']:.0%} {r['vetoes']:>4} {r['audit']:>5}")
    n = len(rows)
    mean = lambda key, f: sum(r[key][f] for r in rows) / n  # noqa: E731
    wins = sum(r["v5"]["total_return"] > r["bh"]["total_return"] for r in rows)
    abl_wins = sum(r["abl"]["total_return"] > r["bh"]["total_return"] for r in rows)
    print(f"{'mean':6} {mean('v5', 'total_return'):+8.1%} {mean('abl', 'total_return'):+8.1%} {mean('bh', 'total_return'):+8.1%} | "
          f"{mean('v5', 'sharpe'):9.2f} {mean('bh', 'sharpe'):6.2f} | {mean('v5', 'max_drawdown'):+7.1%} {mean('bh', 'max_drawdown'):+7.1%}")
    tests = {
        "mean return higher": mean("v5", "total_return") > mean("bh", "total_return"),
        "mean Sharpe at least as high": mean("v5", "sharpe") >= mean("bh", "sharpe"),
        f"beats on at least 5 of 9 (v5 {wins}, without LLM {abl_wins})": wins >= 5,
    }
    for k, ok in tests.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {k}")
    print("VERDICT:", "v5 is better than buy-and-hold on the holdout" if all(tests.values()) else "v5 is NOT better than buy-and-hold on the holdout")


if __name__ == "__main__":
    main()
