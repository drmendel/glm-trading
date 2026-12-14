"""v6 drawdown-limit candidates (research/v5_protocol.md, round 3), 2003 - June 2024, price only.

Same simulation as v5_research.py (weekly, next open, 10 bp, T-bill cash, borrowing at T-bill + 1 %), but
the target may depend on the strategy's own equity path: Grossman & Zhou (1993) drawdown control holds
exposure = min(v5 base, cushion / L), cushion = 1 - (1 - L) * peak / equity, so exposure is 100 % at the
peak and 0 at a drawdown of L. With decay d the peak used for the floor falls by d each week toward equity.

    python research/v6_research.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from rules_research import COST, END, START, TICKERS, load, metrics
from v5_research import BORROW_SPREAD, CAP, ROOT, all_features, rates
import v5_research


def v5_base(r) -> float:
    return min(CAP, r.spy_vol_long / r.spy_vol60)


def gz(limit: float, decay: float):
    def fn(r, st):
        st["peak"] = max(st["eq"], st["peak"] * (1 - decay))
        cushion = 1 - (1 - limit) * st["peak"] / st["eq"]
        return float(np.clip(min(v5_base(r), cushion / limit), 0.0, CAP))
    return fn


def vt(target: float):
    return lambda r, st: float(min(1.0, target / r.vol60))


RULES = {
    "bh": lambda r, st: 1.0,
    "v5": lambda r, st: v5_base(r),
    "gz10": gz(0.10, 0.0),
    "gz10_d1": gz(0.10, 0.01),
    "gz5": gz(0.05, 0.0),
    "gz5_d1": gz(0.05, 0.01),
    "vt8": vt(0.08),
    "vt5": vt(0.05),
}


def backtest(df, fn, rf, start, end):
    feats = all_features(df).loc[start:end].dropna()
    df = df.loc[feats.index[0]:end]
    rf = rf.reindex(df.index).ffill().fillna(0.0)
    week_last = set(feats.index.to_series().groupby(feats.index.to_period("W-FRI")).max())
    opens, closes, idx = df["Open"].values, df["Close"].values, df.index
    cash, shares, target = 1.0, 0.0, None
    st = {"eq": 1.0, "peak": 1.0}
    eq, expo = np.empty(len(idx)), np.empty(len(idx))
    for i, d in enumerate(idx):
        if i > 0:
            days = (idx[i] - idx[i - 1]).days
            cash *= 1 + (rf.iloc[i - 1] + (BORROW_SPREAD if cash < 0 else 0.0)) * days / 365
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
            st["eq"] = eq[i]
            t = fn(feats.loc[d], st)
            if abs(t - expo[i]) > 0.1 or (t == 0) != (expo[i] == 0):
                target = t
    return pd.Series(eq, idx), pd.Series(expo, idx)


def main() -> None:
    v5_research.SPY = load("SPY")
    rf = rates(ROOT / "cache" / "IRX.csv")
    rows, wf = [], []
    for t in TICKERS:
        df = load(t)
        for name, fn in RULES.items():
            eq, ex = backtest(df, fn, rf, START, END)
            rows.append({"ticker": t, "rule": name, **metrics(eq), "avg_exposure": ex.mean()})
            for y in range(2004, 2024, 3):
                seg = eq.loc[f"{y}-01-01":f"{y + 2}-12-31"]
                if len(seg) > 500:
                    wf.append({"ticker": t, "rule": name, "block": y, **metrics(seg)})
    res, w = pd.DataFrame(rows), pd.DataFrame(wf)
    med = res.groupby("rule")[["cagr", "sharpe", "maxdd", "avg_exposure"]].median()
    med["calmar"] = res.assign(c=res.cagr / -res.maxdd).groupby("rule").c.median()
    med["blocks_dd_within_10"] = (w.maxdd >= -0.10).groupby(w.rule).mean()
    med["blocks_dd_within_5"] = (w.maxdd >= -0.05).groupby(w.rule).mean()
    med["block_median_dd"] = w.groupby("rule").maxdd.median()
    bh = w[w.rule == "bh"].set_index(["ticker", "block"]).cagr.rename("bh")
    w = w.join(bh, on=["ticker", "block"])
    med["blocks_beat_bh_return"] = (w.cagr > w.bh).groupby(w.rule).mean()
    ok = med[(med.blocks_dd_within_10 >= 0.8) & (med.index != "bh")]
    choice = ok.cagr.idxmax() if len(ok) else med.drop("bh").blocks_dd_within_10.idxmax()
    pd.set_option("display.width", 220)
    print("== 2003 - Jun 2024, median over 12 staples (full period) and 3-year blocks x stocks")
    print(med.sort_values("cagr", ascending=False).round(3).to_string())
    print(f"\nchosen by the protocol: {choice}")


if __name__ == "__main__":
    main()
