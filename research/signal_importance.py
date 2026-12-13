"""Which signals predict next week's return, and which predict next month's volatility?

Spearman information coefficients (IC) on weekly data, 2000 - June 2024, COKE and 11 consumer-staples
peers. A signal matters for timing only if its return IC is consistently non-zero across stocks; it
matters for sizing if it predicts volatility.

    python -I research/signal_importance.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from rules_research import END, START, TICKERS, load


def weekly(t: str, mkt: pd.DataFrame) -> pd.DataFrame:
    df = load(t)
    c, v = df["Close"], df["Volume"]
    f = pd.DataFrame(index=df.index)
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    f["rsi14"] = 100 - 100 / (1 + up / dn)
    f["ret_1w"] = c / c.shift(5) - 1
    f["mom_3m"] = c / c.shift(63) - 1
    f["mom_12_1"] = c.shift(21) / c.shift(252) - 1
    f["dist_sma200"] = c / c.rolling(200).mean() - 1
    f["dist_52w_high"] = c / c.rolling(252).max() - 1
    ema12, ema26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    f["macd_hist"] = (macd - macd.ewm(span=9, adjust=False).mean()) / c
    f["bollinger_z"] = (c - c.rolling(20).mean()) / c.rolling(20).std()
    f["vol_20d"] = c.pct_change().rolling(20).std() * np.sqrt(252)
    f["volume_spike"] = v.rolling(5).mean() / v.rolling(100).mean()
    m = mkt["Close"].reindex(df.index).ffill()
    f["market_dist_sma200"] = m / m.rolling(200).mean() - 1
    f["next_week_ret"] = c.shift(-5) / c - 1
    f["next_month_vol"] = c.pct_change().rolling(21).std().shift(-21) * np.sqrt(252)
    w = f.loc[START:END].dropna()
    last = w.index.to_series().groupby(w.index.to_period("W-FRI")).transform("max") == w.index
    return w[last]


def main() -> None:
    mkt = load("SPY")
    rows = []
    for t in TICKERS:
        w = weekly(t, mkt)
        for col in w.columns.drop(["next_week_ret", "next_month_vol"]):
            rows.append(
                {
                    "ticker": t,
                    "signal": col,
                    "ic_return": w[col].rank().corr(w["next_week_ret"].rank()),
                    "ic_vol": w[col].rank().corr(w["next_month_vol"].rank()),
                }
            )
    r = pd.DataFrame(rows)
    s = r.groupby("signal").agg(
        ic_return_median=("ic_return", "median"),
        same_sign_share=("ic_return", lambda x: (np.sign(x) == np.sign(x.median())).mean()),
        ic_vol_median=("ic_vol", "median"),
    )
    s["coke_ic_return"] = r[r.ticker == "COKE"].set_index("signal")["ic_return"]
    s["coke_ic_vol"] = r[r.ticker == "COKE"].set_index("signal")["ic_vol"]
    pd.set_option("display.width", 200)
    print(s.sort_values("ic_return_median", key=abs, ascending=False).round(3).to_string())


if __name__ == "__main__":
    main()
