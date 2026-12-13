"""Price-only research bench for the v3 decision rules.

Runs every candidate rule on long pre-cutoff history (2000 - June 2024) for COKE and consumer-staples
peers, so the rule is chosen on many years, stocks and regimes instead of one window. No LLM is used
here: the fundamental red flag is an extra veto on top of whichever rule wins.

Protocol (same as the pipeline): weekly decision on the last trading day of the week at the close,
executed at the next open, 10 bp per side; position is a fraction of capital in [0, 1].
Prices are dividend-adjusted (total return) for both the rules and buy-and-hold.

    python -I research/rules_research.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path(__file__).parent / "cache"
COST = 0.001
TICKERS = ["COKE", "KO", "PEP", "MNST", "PG", "CL", "KMB", "GIS", "HSY", "MO", "WMT", "COST"]
START, END = "2000-01-01", "2024-06-28"  # before the LLM knowledge cutoff and the test window


def load(t: str) -> pd.DataFrame:
    return pd.read_csv(CACHE / f"{t}.csv", index_col=0, parse_dates=True)


def features(df: pd.DataFrame, mkt: pd.DataFrame) -> pd.DataFrame:
    c = df["Close"]
    f = pd.DataFrame(index=df.index)
    f["close"] = c
    f["sma50"] = c.rolling(50).mean()
    f["sma200"] = c.rolling(200).mean()
    f["ema50"] = c.ewm(span=50, adjust=False).mean()
    f["ema200"] = c.ewm(span=200, adjust=False).mean()
    f["mom12_1"] = c.shift(21) / c.shift(252) - 1
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - c.shift()).abs(), (df["Low"] - c.shift()).abs()], axis=1).max(axis=1)
    f["atrp"] = tr.rolling(14).mean() / c  # ATR(14) as a share of price
    f["atrp_q90"] = f["atrp"].rolling(252).quantile(0.9)  # stress threshold: top decile of the past year
    f["vol60"] = c.pct_change().rolling(60).std() * np.sqrt(252)
    f["vol20"] = c.pct_change().rolling(20).std() * np.sqrt(252)
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    f["rsi14"] = 100 - 100 / (1 + up / dn)
    f["bz"] = (c - c.rolling(20).mean()) / c.rolling(20).std()  # Bollinger z-score
    m = mkt["Close"].reindex(df.index).ffill()
    f["mkt_close"], f["mkt_sma200"] = m, m.rolling(200).mean()
    return f


# ---- rules: (feature row, current position) -> target position in [0, 1] -------------------------
def bh(r, pos):
    return 1.0


def v3_current(r, pos):  # the v3 rule as coded (without the LLM red flag)
    if pos > 0:
        return 0.0 if (r.close < r.sma200 and r.mkt_close < r.mkt_sma200) else 1.0
    return 1.0 if r.close > r.sma200 else 0.0


def t200(r, pos):
    return 1.0 if r.close > r.sma200 else 0.0


def t200_band(r, pos):  # hysteresis: exit 3 % below SMA200, re-enter above it
    if pos > 0:
        return 0.0 if r.close < 0.97 * r.sma200 else 1.0
    return 1.0 if r.close > r.sma200 else 0.0


def ema_cross(r, pos):
    return 1.0 if r.ema50 > r.ema200 else 0.0


def mom12(r, pos):
    return 1.0 if r.mom12_1 > 0 else 0.0


def stress_off(r, pos):  # regime layer: step aside only in a volatility shock with a broken short trend
    return 0.0 if (r.atrp > r.atrp_q90 and r.close < r.sma50) else 1.0


def voltarget(r, pos, target=0.20):  # volatility-aware sizing, always invested
    return float(min(1.0, target / max(r.vol60, 1e-6)))


def dual_regime(r, pos):  # trend: full; below SMA200 with weak market or stress: flat; else half
    if r.close > r.sma200:
        return 1.0
    if r.mkt_close < r.mkt_sma200 or r.atrp > r.atrp_q90:
        return 0.0
    return 0.5


def dual_regime_vt(r, pos):
    return dual_regime(r, pos) * voltarget(r, pos, 0.25)


def mr_tilt(r, pos, target=0.20):
    """Volatility-targeted base position, tilted by the weekly mean-reversion signal:
    oversold (RSI14 < 35 or Bollinger z < -1.5) -> full position; overbought (RSI14 > 70 or z > 1.5) -> half the base."""
    base = voltarget(r, pos, target)
    if r.rsi14 < 35 or r.bz < -1.5:
        return 1.0
    if r.rsi14 > 70 or r.bz > 1.5:
        return 0.5 * base
    return base


def mr_trim(r, pos):  # invested by default, trim to half when overbought, full when not
    return 0.5 if (r.rsi14 > 70 or r.bz > 1.5) else 1.0


def mr_cont(r, pos, target=0.20, k=0.25):  # continuous tilt: base x (1 - k * z)
    return float(np.clip(voltarget(r, pos, target) * (1 - k * r.bz), 0.0, 1.0))


def _named(fn, name, **kw):
    g = lambda r, pos: fn(r, pos, **kw)  # noqa: E731
    g.__name__ = name
    return g


GRID = [_named(voltarget, f"vt{int(t * 100)}", target=t) for t in (0.15, 0.25, 0.30)]
GRID += [_named(mr_tilt, f"mr_tilt{int(t * 100)}", target=t) for t in (0.15, 0.20, 0.25)]
GRID += [_named(mr_cont, f"mr_cont_k{int(k * 100)}", k=k) for k in (0.15, 0.25, 0.40)]
RULES = {f.__name__: f for f in (bh, v3_current, t200_band, stress_off, voltarget, mr_trim, *GRID)}


def backtest(df: pd.DataFrame, f: pd.DataFrame, rule, start=START, end=END) -> pd.Series:
    """Daily equity curve. Decisions on the last bar of each week, filled at the next open."""
    f = f.loc[start:end].dropna()
    df = df.loc[f.index[0]:end]
    week_last = set(f.index.to_series().groupby(f.index.to_period("W-FRI")).max())
    opens, closes, idx = df["Open"].values, df["Close"].values, df.index
    cash, shares, pos, target = 1.0, 0.0, 0.0, None
    eq = np.empty(len(idx))
    for i, d in enumerate(idx):
        if target is not None:  # fill at today's open
            value = cash + shares * opens[i]
            want = target * value / opens[i]
            trade = want - shares
            cash -= trade * opens[i] + abs(trade) * opens[i] * COST
            shares, pos, target = want, target, None
        eq[i] = cash + shares * closes[i]
        if d in week_last:
            t = rule(f.loc[d], pos)
            if abs(t - pos) > 0.1 or (t == 0) != (pos == 0):  # skip tiny rebalances
                target = t
    return pd.Series(eq, idx)


def metrics(eq: pd.Series) -> dict:
    r = eq.pct_change().dropna()
    yrs = len(r) / 252
    return {
        "cagr": (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1,
        "sharpe": r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else 0.0,
        "maxdd": (eq / eq.cummax() - 1).min(),
    }


def run() -> tuple[pd.DataFrame, pd.DataFrame]:
    mkt = load("SPY")
    rows, wf = [], []
    for t in TICKERS:
        df = load(t)
        f = features(df, mkt)
        for name, rule in RULES.items():
            eq = backtest(df, f, rule)
            rows.append({"ticker": t, "rule": name, **metrics(eq)})
            for y in range(2001, 2024, 3):  # non-overlapping 3-year blocks: many regimes
                seg = eq.loc[f"{y}-01-01":f"{y + 2}-12-31"]
                if len(seg) > 500:
                    wf.append({"ticker": t, "rule": name, "block": y, **metrics(seg)})
    return pd.DataFrame(rows), pd.DataFrame(wf)


def main() -> None:
    res, wfd = run()
    pd.set_option("display.width", 220)
    print("== COKE, 2000 - Jun 2024")
    print(res[res.ticker == "COKE"].set_index("rule")[["cagr", "sharpe", "maxdd"]].round(3).to_string())
    print("\n== median across 12 stocks")
    print(res.groupby("rule")[["cagr", "sharpe", "maxdd"]].median().round(3).sort_values("sharpe", ascending=False).to_string())
    bhb = wfd[wfd.rule == "bh"].set_index(["ticker", "block"])[["sharpe", "cagr", "maxdd"]].add_prefix("bh_")
    wfd = wfd.join(bhb, on=["ticker", "block"])
    wfd["beats_sharpe"] = wfd.sharpe > wfd.bh_sharpe
    wfd["positive"] = wfd.cagr > 0
    wfd["smaller_dd"] = wfd.maxdd > wfd.bh_maxdd
    print("\n== 3-year blocks x 12 stocks: share of blocks where the rule ...")
    print(wfd.groupby("rule")[["beats_sharpe", "positive", "smaller_dd"]].mean().round(2).sort_values("beats_sharpe", ascending=False).to_string())
    print("\n== COKE 3-year blocks: Sharpe by rule")
    print(wfd[wfd.ticker == "COKE"].pivot(index="block", columns="rule", values="sharpe").round(2).to_string())


if __name__ == "__main__":
    main()
