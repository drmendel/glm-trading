"""Daily price ingestion (Yahoo Finance), local caching, validation and Decision Dates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from .config import Config, Period

OHLC = ["Open", "High", "Low", "Close"]


def fetch_prices(symbol: str, cfg: Config, refresh: bool = False) -> pd.DataFrame:
    """Daily OHLCV for `symbol`, cached as CSV so later runs are offline and identical."""
    path = cfg.cache_dir / f"{symbol.replace('=', '_')}.csv"
    if path.exists() and not refresh:
        return load_prices_csv(path)
    import yfinance as yf

    raw = yf.download(
        symbol,
        start=cfg.price_history_start.isoformat(),
        end=(cfg.data_end + timedelta(days=1)).isoformat(),
        progress=False,
        auto_adjust=False,
    )
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    df = raw[OHLC + ["Volume"]].copy()
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "Date"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path)
    return df


def fetch_rates(cfg: Config, refresh: bool = False) -> pd.Series:
    """Daily 13-week T-bill yield as a decimal (Yahoo ^IRX quotes percent), cached as CSV."""
    path = cfg.cache_dir / "IRX.csv"
    if not path.exists() or refresh:
        import yfinance as yf

        raw = yf.download(cfg.rate_symbol, start=cfg.price_history_start.isoformat(), end=(cfg.data_end + timedelta(days=1)).isoformat(), progress=False, auto_adjust=False)
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        out = raw["Close"].rename("rate_pct")
        out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
        out.index.name = "Date"
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path)
    return pd.read_csv(path, index_col="Date", parse_dates=["Date"])["rate_pct"].sort_index() / 100


def fetch_dividends(symbol: str, cfg: Config, refresh: bool = False) -> pd.Series:
    """Cash dividend per share by ex-dividend date, split-adjusted like the prices, cached as CSV."""
    path = cfg.cache_dir / f"{symbol}_dividends.csv"
    if not path.exists() or refresh:
        import yfinance as yf

        out = yf.Ticker(symbol).history(
            start=cfg.price_history_start.isoformat(), end=(cfg.data_end + timedelta(days=1)).isoformat(), auto_adjust=False
        )["Dividends"].rename("dividend")
        out = out[out > 0]
        out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
        out.index.name = "Date"
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path)
    return pd.read_csv(path, index_col="Date", parse_dates=["Date"])["dividend"].sort_index()


def load_prices_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, index_col="Date", parse_dates=["Date"])
    return df.sort_index()


@dataclass
class PriceIssue:
    day: date | None
    kind: str
    detail: str


def validate_prices(df: pd.DataFrame, max_abs_return: float = 0.25) -> list[PriceIssue]:
    """Structural checks on a daily OHLC frame. An empty list means the series is usable."""
    issues: list[PriceIssue] = []
    if df.empty:
        return [PriceIssue(None, "empty", "no rows")]
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        issues.append(PriceIssue(None, "index", "dates are not strictly increasing"))
    missing = df[OHLC].isna().any(axis=1)
    for d in df.index[missing]:
        issues.append(PriceIssue(d.date(), "missing", "NaN in OHLC"))
    ok = df[~missing]
    for d, row in ok.iterrows():
        if (row[OHLC] <= 0).any():
            issues.append(PriceIssue(d.date(), "non_positive", "price <= 0"))
        if row["High"] + 1e-9 < max(row["Open"], row["Close"]) or row["Low"] - 1e-9 > min(row["Open"], row["Close"]):
            issues.append(PriceIssue(d.date(), "ohlc", "High/Low inconsistent with Open/Close"))
    rets = ok["Close"].pct_change().abs()
    for d in rets.index[rets > max_abs_return]:
        issues.append(PriceIssue(d.date(), "outlier", f"daily move {rets[d]:.1%}"))
    gaps = ok.index.to_series().diff().dt.days
    for d in gaps.index[gaps > 4]:
        issues.append(PriceIssue(d.date(), "gap", f"{int(gaps[d])} calendar days since previous bar"))
    return issues


def data_as_of(df: pd.DataFrame, day: date) -> pd.DataFrame:
    """Rows dated on or before `day`: the only rows a decision on `day` may see."""
    return df.loc[: pd.Timestamp(day)]


def staleness_days(df: pd.DataFrame, day: date) -> int | None:
    """Calendar days between `day` and the latest bar available on it (None if no data)."""
    visible = data_as_of(df, day)
    if visible.empty:
        return None
    return (pd.Timestamp(day) - visible.index[-1]).days


def decision_dates(trading_days: pd.DatetimeIndex, period: Period) -> list[date]:
    """The last trading day of every calendar week whose last trading day falls in `period`."""
    days = pd.Series(trading_days, index=trading_days)
    iso = days.index.isocalendar()
    last_of_week = days.groupby([iso.year.values, iso.week.values]).max()
    out = [d.date() for d in last_of_week if period.first_decision <= d.date() <= period.last_decision]
    return sorted(out)


def next_trading_day(trading_days: pd.DatetimeIndex, day: date) -> date | None:
    later = trading_days[trading_days > pd.Timestamp(day)]
    return later[0].date() if len(later) else None
