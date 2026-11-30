"""Indicator values checked against hand calculations."""

from datetime import date

import pandas as pd
import pytest

from glm_trading.indicators import atr, rsi, sma, technical_snapshot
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


def test_atr_wilder_hand_calculation():
    # True ranges: bar1 = 2 (H-L), bar2 = max(3-1, |3-2|, |1-2|) = 2, bar3 = max(5-3, |5-2|, |3-2|) = 3
    df = pd.DataFrame(
        {"Open": [1, 2, 2], "High": [3, 3, 5], "Low": [1, 1, 3], "Close": [2, 2, 4]},
        index=pd.bdate_range("2026-01-05", periods=3),
        dtype=float,
    )
    out = atr(df, window=2)
    # Wilder smoothing with alpha=1/2 seeded on the first TR: 2 -> 2 -> 2.5
    assert out.iloc[1] == pytest.approx(2.0)
    assert out.iloc[2] == pytest.approx(2.5)


def test_snapshot_uses_no_future_bars(cfg):
    oxy = make_prices("2026-01-01", [50 + i * 0.1 for i in range(120)])
    oil = make_prices("2026-01-01", [70 + i * 0.2 for i in range(120)])
    day = oxy.index[80].date()
    snap = technical_snapshot(oxy, oil, day, cfg)
    assert snap["price_date"] == day.isoformat()
    assert snap["close"] == pytest.approx(round(oxy["Close"].iloc[80], 2))
    # Oil uses the previous day's bar because CL=F may close after 16:00 New York.
    assert snap["oil_date"] == oxy.index[79].date().isoformat()
    # Changing a future bar must not change the snapshot.
    oxy.iloc[81:, :4] = 999.0
    oil.iloc[80:, :4] = 999.0
    assert technical_snapshot(oxy, oil, day, cfg) == snap


def test_snapshot_atr_pct_consistent(cfg):
    oxy = make_prices("2026-01-01", [50.0] * 100, spread=1.0)
    oil = make_prices("2026-01-01", [70.0] * 100)
    snap = technical_snapshot(oxy, oil, oxy.index[-1].date(), cfg)
    assert snap["atr_pct"] == pytest.approx(snap["atr14"] / snap["close"], abs=1e-3)
    assert snap["oil_change_1w"] == 0.0
    assert date.fromisoformat(snap["price_date"]) == oxy.index[-1].date()
