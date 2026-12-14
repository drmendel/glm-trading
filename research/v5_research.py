"""v5 candidate rules, chosen by the criterion fixed in research/v5_protocol.md before this was run.

Price-only (no LLM), weekly decision at the close, filled at the next open, 10 bp per side, cash earns the
13-week T-bill rate, borrowing pays T-bill + 1 %, exposure in [0, 1.5], rebalanced when the target moves
more than 10 points.

Part 1 chooses on 2003 - June 2024 (12 staples, dividend-adjusted, research/cache/).
Part 2 reports, without choosing, the already-seen July 2024 - December 2025 windows of COKE, KO and PEP
(data/cache/, the pipeline's own split-adjusted prices).

    python research/v5_research.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from rules_research import COST, END, START, TICKERS, load, metrics

ROOT = Path(__file__).parent
BORROW_SPREAD = 0.01
CAP = 1.5


def features(df: pd.DataFrame) -> pd.DataFrame:
    c = df["Close"]
    r = c.pct_change()
    neg = r.clip(upper=0) ** 2
    f = pd.DataFrame(index=df.index)
    f["close"] = c
    f["vol60"] = r.rolling(60).std() * np.sqrt(252)
    f["vol_long"] = r.rolling(756).std() * np.sqrt(252)
    f["dvol60"] = np.sqrt(neg.rolling(60).mean() * 252)
    f["dvol_long"] = np.sqrt(neg.rolling(756).mean() * 252)
    f["sma200"] = c.rolling(200).mean()
    f["mom12_1"] = c.shift(21) / c.shift(252) - 1
    f["ret1w"] = c / c.shift(5) - 1
    return f


def vm(r):
    return min(CAP, r.vol_long / r.vol60)


def dvm(r):
    return min(CAP, r.dvol_long / r.dvol60)


RULES = {
    "bh": lambda r: 1.0,
    "vm": vm,
    "dvm": dvm,
    "vm_trend": lambda r: vm(r) if r.close > r.sma200 else min(1.0, vm(r)),
    "dvm_trend": lambda r: dvm(r) if r.close > r.sma200 else min(1.0, dvm(r)),
    "vm_trend_half": lambda r: vm(r) if r.close > r.sma200 else min(0.5, vm(r)),
    "sma_lev": lambda r: CAP if r.close > r.sma200 else 0.0,
    "sma_lev_soft": lambda r: CAP if r.close > r.sma200 else 1.0,
    "vm_mom": lambda r: vm(r) if r.mom12_1 > 0 else min(1.0, vm(r)),
    "vm_rev": lambda r: float(np.clip(vm(r) * (1 - 2 * r.ret1w), 0.0, CAP)),
}


def ewma_vol(c: pd.Series, lam: float = 0.94) -> pd.Series:
    return np.sqrt((c.pct_change() ** 2).ewm(alpha=1 - lam, adjust=False).mean() * 252)


# round 2 (protocol addendum): finer members of the volatility-managed family
ROUND2 = {
    "vm20": lambda r: min(CAP, r.vol_long / r.vol20),
    "vm_var": lambda r: min(CAP, (r.vol_long / r.vol60) ** 2),
    "vm_ewma": lambda r: min(CAP, r.vol_long / r.vol_ewma),
    "vm_spy": lambda r: min(CAP, r.spy_vol_long / r.spy_vol60),
    "vm_mix": lambda r: min(CAP, 0.5 * r.vol_long / r.vol60 + 0.5 * r.spy_vol_long / r.spy_vol60),
}
RULES.update(ROUND2)

# rank for the protocol's tie rule: fewer ingredients is simpler
SIMPLICITY = {"bh": 0, "vm": 1, "dvm": 1, "sma_lev": 1, "sma_lev_soft": 1, "vm20": 1, "vm_var": 1, "vm_ewma": 1,
              "vm_spy": 1, "vm_trend": 2, "dvm_trend": 2, "vm_trend_half": 2, "vm_mom": 2, "vm_rev": 2, "vm_mix": 2}
SPY: pd.DataFrame | None = None


def all_features(df: pd.DataFrame) -> pd.DataFrame:
    f = features(df)
    c = df["Close"]
    f["vol20"] = c.pct_change().rolling(20).std() * np.sqrt(252)
    f["vol_ewma"] = ewma_vol(c)
    s = SPY["Close"].reindex(df.index).ffill()
    f["spy_vol60"] = s.pct_change().rolling(60).std() * np.sqrt(252)
    f["spy_vol_long"] = s.pct_change().rolling(756).std() * np.sqrt(252)
    return f


def backtest(df: pd.DataFrame, fn, rf: pd.Series, start: str, end: str) -> tuple[pd.Series, pd.Series]:
    feats = all_features(df).loc[start:end].dropna()
    df = df.loc[feats.index[0]:end]
    rf = rf.reindex(df.index).ffill().fillna(0.0)
    week_last = set(feats.index.to_series().groupby(feats.index.to_period("W-FRI")).max())
    opens, closes, idx = df["Open"].values, df["Close"].values, df.index
    cash, shares, target = 1.0, 0.0, None
    eq, expo = np.empty(len(idx)), np.empty(len(idx))
    for i, d in enumerate(idx):
        if i > 0:
            days = (idx[i] - idx[i - 1]).days
            rate = rf.iloc[i - 1] + (BORROW_SPREAD if cash < 0 else 0.0)
            cash *= 1 + rate * days / 365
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
            t = float(fn(feats.loc[d]))
            if abs(t - expo[i]) > 0.1 or (t == 0) != (expo[i] == 0):
                target = t
    return pd.Series(eq, idx), pd.Series(expo, idx)


def rates(path: Path) -> pd.Series:
    return pd.read_csv(path, index_col=0, parse_dates=True)["rate_pct"] / 100


def part1() -> str:
    global SPY
    SPY = load("SPY")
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
    bh = w[w.rule == "bh"].set_index(["ticker", "block"])[["cagr", "sharpe"]].add_prefix("bh_")
    w = w.join(bh, on=["ticker", "block"])
    med["blocks_beat_return"] = (w.cagr > w.bh_cagr).groupby(w.rule).mean()
    med["blocks_beat_sharpe"] = (w.sharpe > w.bh_sharpe).groupby(w.rule).mean()
    b = med.loc["bh"]
    med["eligible"] = (med.cagr > b.cagr) & (med.sharpe > b.sharpe) & (med.blocks_beat_return >= 0.55)
    med.loc["bh", "eligible"] = False
    elig = med[med.eligible].sort_values("sharpe", ascending=False)
    choice = elig.index[0] if len(elig) else "vm"
    # protocol tie rule: within 0.01 Sharpe of the best, prefer the simpler rule
    tied = [r for r in elig.index if elig.sharpe.iloc[0] - elig.sharpe[r] < 0.01]
    if tied:
        choice = min(tied, key=lambda r: (SIMPLICITY.get(r, 9), r))
    # round 2 rules must beat vm by at least 0.01 median Sharpe to replace it
    if choice in ROUND2 and med.sharpe[choice] - med.sharpe["vm"] < 0.01 and med.eligible["vm"]:
        choice = "vm"
    out = ["== 2003 - Jun 2024, median over 12 staples; 3-year blocks x stocks",
           med.sort_values("sharpe", ascending=False).round(3).to_string(),
           "\n== COKE", res[res.ticker == "COKE"].set_index("rule")[["cagr", "sharpe", "maxdd", "avg_exposure"]].round(3).to_string(),
           f"\nchosen by the protocol: {choice}"]
    return "\n".join(out), choice


def part2() -> str:
    global SPY
    SPY = pd.read_csv(ROOT.parent / "data" / "cache" / "SPY.csv", index_col=0, parse_dates=True)
    rf = rates(ROOT.parent / "data" / "cache" / "IRX.csv")
    rows = []
    for t in ("COKE", "KO", "PEP"):
        df = pd.read_csv(ROOT.parent / "data" / "cache" / f"{t}.csv", index_col=0, parse_dates=True)
        for name, fn in RULES.items():
            eq, ex = backtest(df, fn, rf, "2024-06-28", "2025-12-31")
            eq = eq.loc["2024-07-01":]
            rows.append({"ticker": t, "rule": name, "total": eq.iloc[-1] / eq.iloc[0] - 1, **metrics(eq), "avg_exposure": ex.loc["2024-07-01":].mean()})
    res = pd.DataFrame(rows)
    tab = res.pivot(index="rule", columns="ticker", values="total").round(3)
    tab["mean_total"] = tab.mean(axis=1).round(3)
    tab["mean_sharpe"] = res.groupby("rule").sharpe.mean().round(2)
    return "== already seen, Jul 2024 - Dec 2025 (check only, not used to choose)\n" + tab.sort_values("mean_total", ascending=False).to_string()


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    text, choice = part1()
    print(text)
    print()
    print(part2())
