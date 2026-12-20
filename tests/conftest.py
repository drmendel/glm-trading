from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from glm_trading.config import Config
from glm_trading.edgar import Filing


@pytest.fixture
def cfg(tmp_path) -> Config:
    # Tests use a real OXY filing as fixture, so the test company is OXY; the market series is SPY.
    return Config(
        ticker="OXY",
        strategy="trend",
        company="Occidental Petroleum Corporation",
        company_name="OCCIDENTAL PETROLEUM",
        cik=797468,
        data_dir=tmp_path / "data",
        runs_dir=tmp_path / "runs",
        llm_cache_dir=tmp_path / "llm_cache",
        llm_base_url="http://unused",
        llm_model="test-model",
    )


def make_prices(start: str, closes: list[float], spread: float = 0.5) -> pd.DataFrame:
    """Business-day OHLC frame whose Open is the previous close and High/Low bracket the bar."""
    idx = pd.bdate_range(start, periods=len(closes))
    close = pd.Series(closes, index=idx, dtype=float)
    open_ = close.shift(1).fillna(close.iloc[0])
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    df = pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": 1000}, index=idx)
    df.index.name = "Date"
    return df


@pytest.fixture
def july_filing() -> Filing:
    # Real OXY 8-K accepted Friday 2026-07-10 at 16:15:43 New York time (20:15:43 UTC).
    return Filing(
        accession="0001628280-26-047886",
        form="8-K",
        items="2.02,9.01",
        accepted_utc="2026-07-10T20:15:43.000Z",
        primary_document="oxy-20260710.htm",
        url="https://www.sec.gov/Archives/edgar/data/797468/000162828026047886/oxy-20260710.htm",
    )


@pytest.fixture
def d():
    return date
