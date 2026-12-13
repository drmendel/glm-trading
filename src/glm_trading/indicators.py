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


def _last(series: pd.Series) -> float | None:
    v = series.iloc[-1] if len(series) else float("nan")
    return None if pd.isna(v) else round(float(v), 2)


def technical_snapshot(oxy: pd.DataFrame, oil: pd.DataFrame, day: date, cfg: Config) -> dict:
    """All market Evidence for one Decision Date.

    OXY uses bars up to and including `day` (its 16:00 close is known at decision time).
    Oil uses bars strictly before `day`: Yahoo's CL=F daily bar may close after 16:00 New York,
    so the previous day's value is the latest one that was certainly available.
    """
    close = data_as_of(oxy, day)["Close"]
    oil_close = oil.loc[: pd.Timestamp(day) - pd.Timedelta(days=1)]["Close"]
    return {
        "price_date": close.index[-1].date().isoformat(),
        "close": _last(close),
        "week_return": round(float(close.iloc[-1] / close.iloc[-6] - 1), 4) if len(close) > 5 else None,
        "rsi14": None if _last(rsi(close, cfg.rsi_window)) is None else round(float(rsi(close, cfg.rsi_window).iloc[-1]), 1),
        "sma20": _last(sma(close, cfg.sma_fast)),
        "sma200": _last(sma(close, cfg.sma_trend)),
        "oil_date": oil_close.index[-1].date().isoformat() if len(oil_close) else None,
        "oil_close": _last(oil_close),
        "oil_sma200": _last(sma(oil_close, cfg.oil_trend)),
    }
