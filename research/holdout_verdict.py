"""Apply the success tests fixed in research/v5_protocol.md to the frozen v5 and v6 holdout runs.

v5 is better than buy-and-hold if, over the nine holdout stocks: mean total return is higher, mean
Sharpe ratio is at least as high, and v5 beats buy-and-hold's return on at least 5 of the 9.
v6 (drawdown limit): max drawdown <= 10 % on at least 7 of 9 and mean Calmar ratio above buy-and-hold's;
its mean total return against buy-and-hold's is reported but was not expected to hold.

    python research/holdout_verdict.py v5
    python research/holdout_verdict.py v6
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WORKFLOW = sys.argv[1] if len(sys.argv) > 1 else "v5"
RUNS = Path(__file__).parent.parent / "runs" / WORKFLOW
HOLDOUT = ("PG", "CL", "KMB", "GIS", "HSY", "MO", "MNST", "WMT", "COST")


def load(ticker: str, period: str) -> dict:
    return json.loads((RUNS / ticker / period / "summary.json").read_text())


def calmar(m: dict) -> float:
    return m["ann_return"] / -m["max_drawdown"] if m["max_drawdown"] < 0 else float("inf")


def main() -> None:
    rows = []
    for t in HOLDOUT:
        s, a = load(t, "test"), load(t, "test_no_llm_veto")
        rows.append({"ticker": t, "wf": s["strategy"], "abl": a["strategy"], "bh": s["buy_and_hold"],
                     "vetoes": s["decisions"]["red_flag_veto_weeks"], "audit": len(s["lookahead_audit_problems"])})
    print(f"{'stock':6} {WORKFLOW:>8} {'no LLM':>8} {'B&H':>8} | {'Sharpe':>7} {'B&H':>6} | {'max DD':>7} {'B&H':>7} | exp  vetoes audit")
    for r in rows:
        v, a, b = r["wf"], r["abl"], r["bh"]
        print(f"{r['ticker']:6} {v['total_return']:+8.1%} {a['total_return']:+8.1%} {b['total_return']:+8.1%} | "
              f"{v['sharpe']:7.2f} {b['sharpe']:6.2f} | {v['max_drawdown']:+7.1%} {b['max_drawdown']:+7.1%} | "
              f"{v['avg_exposure']:.0%} {r['vetoes']:>4} {r['audit']:>5}")
    n = len(rows)

    def mean(key: str, field: str) -> float:
        return sum(r[key][field] for r in rows) / n

    print(f"{'mean':6} {mean('wf', 'total_return'):+8.1%} {mean('abl', 'total_return'):+8.1%} {mean('bh', 'total_return'):+8.1%} | "
          f"{mean('wf', 'sharpe'):7.2f} {mean('bh', 'sharpe'):6.2f} | {mean('wf', 'max_drawdown'):+7.1%} {mean('bh', 'max_drawdown'):+7.1%}")
    wins = sum(r["wf"]["total_return"] > r["bh"]["total_return"] for r in rows)
    abl_wins = sum(r["abl"]["total_return"] > r["bh"]["total_return"] for r in rows)
    cal_w, cal_b = sum(calmar(r["wf"]) for r in rows) / n, sum(calmar(r["bh"]) for r in rows) / n
    within = sum(r["wf"]["max_drawdown"] >= -0.10 for r in rows)
    print(f"mean Calmar {WORKFLOW} {cal_w:.2f} vs buy-and-hold {cal_b:.2f}; max drawdown within 10 %: {within} of {n}; "
          f"higher return than buy-and-hold: {wins} of {n} (without LLM {abl_wins})")
    if WORKFLOW == "v6":
        core = {f"max drawdown <= 10 % on at least 7 of 9 ({within})": within >= 7,
                "mean Calmar above buy-and-hold's": cal_w > cal_b}
        extra = {"mean return higher (reported, not expected)": mean("wf", "total_return") > mean("bh", "total_return")}
    else:
        core = {"mean return higher": mean("wf", "total_return") > mean("bh", "total_return"),
                "mean Sharpe at least as high": mean("wf", "sharpe") >= mean("bh", "sharpe"),
                f"beats on at least 5 of 9 ({wins})": wins >= 5}
        extra = {}
    for k, ok in {**core, **extra}.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {k}")
    print("VERDICT:", f"{WORKFLOW} passes its holdout test" if all(core.values()) else f"{WORKFLOW} FAILS its holdout test")


if __name__ == "__main__":
    main()
