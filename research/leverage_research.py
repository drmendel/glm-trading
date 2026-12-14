"""Can volatility-managed exposure beat buy-and-hold's *return*, not only its Sharpe ratio?

v3's volatility cap (exposure <= 100 %, 20 % target) had a better Sharpe ratio than buy-and-hold but
earned less, because it held cash. The volatility-managed portfolio literature (Moreira & Muir 2017,
Journal of Finance) scales exposure inversely to recent volatility so that the *average* risk matches
the asset's own: the position is larger than 100 % when volatility is unusually low, smaller when it
is high. This bench tests that idea on 2000 - June 2024 (before the LLM's knowledge cutoff and the Test
Period), COKE and 11 consumer-staples peers, with realistic financing:

- cash earns the 13-week T-bill rate (Yahoo ^IRX); borrowed money costs T-bill + 1 % a year;
- 10 bp per side on every traded dollar; weekly decisions at the close, filled at the next open.

Rules (exposure targets, rebalanced when the target moves > 10 points):
- vt20_cap1       v3: min(1, 0.20 / vol60)
- vm_cap{L}       volatility-managed to the stock's own risk: min(L, vol_long / vol60), where vol_long is
                  the realised volatility of the past 3 years (756 days), L the leverage cap.
- vt{T}_cap{L}    fixed target T with leverage cap L.

    python research/leverage_research.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from rules_research import COST, END, START, TICKERS, load, metrics

CACHE = Path(__file__).parent / "cache"
BORROW_SPREAD = 0.01


def rates() -> pd.Series:
    r = pd.read_csv(CACHE / "IRX.csv", index_col=0, parse_dates=True)["rate_pct"] / 100
    return r


def backtest(df: pd.DataFrame, target_fn, rf: pd.Series, start=START, end=END) -> tuple[pd.Series, pd.Series]:
    c = df["Close"]
    vol60 = c.pct_change().rolling(60).std() * np.sqrt(252)
    vol_long = c.pct_change().rolling(756).std() * np.sqrt(252)
    feats = pd.DataFrame({"vol60": vol60, "vol_long": vol_long}).loc[start:end].dropna()
    df = df.loc[feats.index[0]:end]
    rf = rf.reindex(df.index).ffill().fillna(0.0)
    week_last = set(feats.index.to_series().groupby(feats.index.to_period("W-FRI")).max())
    opens, closes, idx = df["Open"].values, df["Close"].values, df.index
    cash, shares, target, exp = 1.0, 0.0, None, 0.0
    eq, expo = np.empty(len(idx)), np.empty(len(idx))
    for i, d in enumerate(idx):
        if i > 0:  # overnight financing on yesterday's cash balance
            r = rf.iloc[i] if cash >= 0 else rf.iloc[i] + BORROW_SPREAD
            cash *= 1 + r / 252
        if target is not None:
            value = cash + shares * opens[i]
            gap = target * value - shares * opens[i]
            delta = gap / (opens[i] * (1 + target * COST if gap > 0 else 1 - target * COST))
            cash -= delta * opens[i] + abs(delta) * opens[i] * COST
            shares += delta
            target = None
        eq[i] = cash + shares * closes[i]
        expo[i] = shares * closes[i] / eq[i]
        if d in week_last:
            t = target_fn(feats.loc[d])
            if abs(t - expo[i]) > 0.1 or (t == 0) != (expo[i] == 0):
                target = t
    return pd.Series(eq, idx), pd.Series(expo, idx)


def rule(kind: str, cap: float, tgt: float = 0.0):
    if kind == "vm":
        return lambda r: float(min(cap, r.vol_long / r.vol60))
    return lambda r: float(min(cap, tgt / r.vol60))


RULES = {"bh": lambda r: 1.0, "vt20_cap1": rule("vt", 1.0, 0.20)}
for cap in (1.0, 1.25, 1.5, 2.0):
    RULES[f"vm_cap{cap:g}"] = rule("vm", cap)
for tgt in (0.25, 0.30):
    for cap in (1.5, 2.0):
        RULES[f"vt{int(tgt * 100)}_cap{cap:g}"] = rule("vt", cap, tgt)


def main() -> None:
    rf = rates()
    rows, wf = [], []
    for t in TICKERS:
        df = load(t)
        for name, fn in RULES.items():
            eq, ex = backtest(df, fn, rf)
            rows.append({"ticker": t, "rule": name, **metrics(eq), "avg_exposure": ex.mean(), "max_exposure": ex.max()})
            for y in range(2004, 2024, 3):
                seg = eq.loc[f"{y}-01-01":f"{y + 2}-12-31"]
                if len(seg) > 500:
                    wf.append({"ticker": t, "rule": name, "block": y, **metrics(seg)})
    res, w = pd.DataFrame(rows), pd.DataFrame(wf)
    pd.set_option("display.width", 220)
    print("== COKE, 2003 - Jun 2024 (after 3-year warm-up)")
    print(res[res.ticker == "COKE"].set_index("rule")[["cagr", "sharpe", "maxdd", "avg_exposure", "max_exposure"]].round(3).to_string())
    print("\n== median across 12 stocks")
    print(res.groupby("rule")[["cagr", "sharpe", "maxdd", "avg_exposure"]].median().round(3).sort_values("cagr", ascending=False).to_string())
    bh = w[w.rule == "bh"].set_index(["ticker", "block"])[["cagr", "sharpe", "maxdd"]].add_prefix("bh_")
    w = w.join(bh, on=["ticker", "block"])
    w["beats_return"] = w.cagr > w.bh_cagr
    w["beats_sharpe"] = w.sharpe > w.bh_sharpe
    w["smaller_dd"] = w.maxdd > w.bh_maxdd
    print("\n== 3-year blocks x 12 stocks: share of blocks where the rule ...")
    print(w[w.rule != "bh"].groupby("rule")[["beats_return", "beats_sharpe", "smaller_dd"]].mean().round(2).sort_values("beats_return", ascending=False).to_string())


if __name__ == "__main__":
    main()
