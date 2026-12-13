"""Indicator values checked against hand calculations."""

import pandas as pd
import pytest

from glm_trading.indicators import rsi, sma, technical_snapshot
from tests.conftest import make_prices


def test_sma_matches_hand_average():
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = sma(s, 3)
    assert out.isna().sum() == 2
    assert out.iloc[-1] == pytest.approx((3 + 4 + 5) / 3)


def test_rsi_is_100_when_price_only_rises():
    s = pd.Series(range(1, 40), dtype=float)
    assert rsi(s, 14).iloc[-1] == pytest.approx(100.0)


def test_rsi_is_near_50_for_equal_ups_and_downs():
    s = pd.Series([10.0 + (i % 2) for i in range(60)])
    assert rsi(s, 14).iloc[-1] == pytest.approx(50.0, abs=4.0)


def test_rsi_undefined_before_warmup():
    s = pd.Series(range(1, 10), dtype=float)
    assert rsi(s, 14).isna().all()


def test_snapshot_uses_no_future_bars(cfg):
    oxy = make_prices("2025-01-01", [50 + i * 0.1 for i in range(300)])
    oil = make_prices("2025-01-01", [70 + i * 0.2 for i in range(300)])
    day = oxy.index[250].date()
    snap = technical_snapshot(oxy, oil, day, cfg)
    assert snap["price_date"] == day.isoformat()
    assert snap["close"] == pytest.approx(round(oxy["Close"].iloc[250], 2))
    assert snap["sma200"] == pytest.approx(round(oxy["Close"].iloc[51:251].mean(), 2))
    # Oil uses the previous day's bar because CL=F may close after 16:00 New York.
    assert snap["oil_date"] == oxy.index[249].date().isoformat()
    assert snap["oil_sma200"] == pytest.approx(round(oil["Close"].iloc[50:250].mean(), 2))
    # Changing a future bar must not change the snapshot.
    oxy.iloc[251:, :4] = 999.0
    oil.iloc[250:, :4] = 999.0
    assert technical_snapshot(oxy, oil, day, cfg) == snap


def test_snapshot_trend_undefined_during_warmup(cfg):
    oxy = make_prices("2025-01-01", [50.0] * 100)
    oil = make_prices("2025-01-01", [70.0] * 100)
    snap = technical_snapshot(oxy, oil, oxy.index[-1].date(), cfg)
    assert snap["sma200"] is None and snap["oil_sma200"] is None and snap["sma20"] == 50.0
