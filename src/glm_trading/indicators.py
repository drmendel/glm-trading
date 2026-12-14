"""Technical indicators, computed only from data visible on a Decision Date.

The stock's current (60-day) and long-run (3-year) realised volatility size the position (R2). SMA(200), RSI, MACD, distance from the
52-week high, the 1-month return, relative volume and the market trend are well-known indicators
shown to the LLM as context for its red-flag judgement.
"""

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


def macd_histogram(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    """MACD line (EMA fast − EMA slow) minus its signal EMA; positive = upward momentum."""
    line = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    hist = line - line.ewm(span=signal, adjust=False).mean()
    return hist.where(pd.Series(range(len(close)), index=close.index) >= slow + signal)


def realised_vol(close: pd.Series, window: int) -> pd.Series:
    """Annualised standard deviation of daily close-to-close returns over `window` days."""
    return close.pct_change().rolling(window, min_periods=window).std() * (252**0.5)


def _last(series: pd.Series, nd: int = 2) -> float | None:
    v = series.iloc[-1] if len(series) else float("nan")
    return None if pd.isna(v) else round(float(v), nd)


def technical_snapshot(stock: pd.DataFrame, market: pd.DataFrame, day: date, cfg: Config) -> dict:
    """All market Evidence for one Decision Date. Both series use bars up to and including `day`:
    the stock and SPY both close at 16:00 New York, the decision time."""
    s = data_as_of(stock, day)
    close, volume = s["Close"], s["Volume"]
    m = data_as_of(market, day)["Close"]
    high = close.rolling(cfg.high_window, min_periods=cfg.high_window).max()
    vol_ratio = volume.rolling(cfg.volume_short).mean() / volume.rolling(cfg.volume_long, min_periods=cfg.volume_long).mean()
    return {
        "price_date": close.index[-1].date().isoformat(),
        "close": _last(close),
        "sma200": _last(sma(close, cfg.sma_trend)),
        "vol60": _last(realised_vol(close, cfg.vol_window), 4),
        "vol_long": _last(realised_vol(close, cfg.vol_long_window), 4),
        "return_1m": round(float(close.iloc[-1] / close.iloc[-22] - 1), 4) if len(close) > 21 else None,
        "rsi14": _last(rsi(close, cfg.rsi_window), 1),
        "macd_hist": _last(macd_histogram(close, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal), 3),
        "from_52w_high": None if _last(high) is None else round(float(close.iloc[-1] / high.iloc[-1] - 1), 4),
        "volume_ratio": _last(vol_ratio),
        "market_date": m.index[-1].date().isoformat() if len(m) else None,
        "market_close": _last(m),
        "market_sma200": _last(sma(m, cfg.sma_trend)),
        "market_vol60": _last(realised_vol(m, cfg.vol_window), 4),
        "market_vol_long": _last(realised_vol(m, cfg.vol_long_window), 4),
    }
