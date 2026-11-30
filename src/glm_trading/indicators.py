"""Technical indicators and oil-price features, computed only from data visible on a Decision Date."""

from __future__ import annotations

from datetime import date

import pandas as pd

from .config import Config
from .prices import data_as_of


def sma(close: pd.Series, window: int) -> pd.Series:
    return close.rolling(window, min_periods=window).mean()


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    """Wilder's RSI: exponential smoothing with alpha = 1/window."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    avg_loss = loss.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    rs = avg_gain / avg_loss
    out = 100 - 100 / (1 + rs)
    return out.where(avg_loss != 0, 100.0).where(avg_gain.notna())


def atr(df: pd.DataFrame, window: int = 14) -> pd.Series:
    """Wilder's Average True Range."""
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - prev_close).abs(), (df["Low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()


def technical_snapshot(oxy: pd.DataFrame, oil: pd.DataFrame, day: date, cfg: Config) -> dict:
    """All market Evidence for one Decision Date.

    OXY uses bars up to and including `day` (its 16:00 close is known at decision time).
    Oil uses bars strictly before `day`: Yahoo's CL=F daily bar may close after 16:00 New York,
    so the previous day's value is the latest one that was certainly available.
    """
    o = data_as_of(oxy, day)
    close = o["Close"]
    last = float(close.iloc[-1])
    atr_val = float(atr(o, cfg.atr_window).iloc[-1])
    oil_vis = oil.loc[: pd.Timestamp(day) - pd.Timedelta(days=1)]["Close"]

    def oil_change(n: int) -> float | None:
        if len(oil_vis) <= n:
            return None
        return float(oil_vis.iloc[-1] / oil_vis.iloc[-1 - n] - 1)

    return {
        "price_date": o.index[-1].date().isoformat(),
        "close": round(last, 2),
        "rsi14": round(float(rsi(close, cfg.rsi_window).iloc[-1]), 1),
        "sma20": round(float(sma(close, cfg.sma_fast).iloc[-1]), 2),
        "sma50": round(float(sma(close, cfg.sma_slow).iloc[-1]), 2),
        "atr14": round(atr_val, 2),
        "atr_pct": round(atr_val / last, 4),
        "week_return": round(float(close.iloc[-1] / close.iloc[-6] - 1), 4) if len(close) > 5 else None,
        "oil_date": oil_vis.index[-1].date().isoformat() if len(oil_vis) else None,
        "oil_close": round(float(oil_vis.iloc[-1]), 2) if len(oil_vis) else None,
        "oil_change_1w": round(oil_change(cfg.oil_short_days), 4) if oil_change(cfg.oil_short_days) is not None else None,
        "oil_change_4w": round(oil_change(cfg.oil_long_days), 4) if oil_change(cfg.oil_long_days) is not None else None,
    }
