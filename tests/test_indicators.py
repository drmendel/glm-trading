"""Indicator values checked against hand calculations and the point-in-time rule."""

import pandas as pd
import pytest

from glm_trading.indicators import atr, ema, macd_histogram, rsi, sma, technical_snapshot
from tests.conftest import make_prices


def test_sma_matches_hand_average():
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = sma(s, 3)
    assert out.isna().sum() == 2
    assert out.iloc[-1] == pytest.approx((3 + 4 + 5) / 3)


def test_rsi_is_100_when_price_only_rises():
    assert rsi(pd.Series(range(1, 40), dtype=float), 14).iloc[-1] == pytest.approx(100.0)


def test_rsi_is_near_50_for_equal_ups_and_downs():
    s = pd.Series([10.0 + (i % 2) for i in range(60)])
    assert rsi(s, 14).iloc[-1] == pytest.approx(50.0, abs=4.0)


def test_rsi_undefined_before_warmup():
    assert rsi(pd.Series(range(1, 10), dtype=float), 14).isna().all()


def test_macd_sign_follows_momentum():
    up = pd.Series([10 + 0.1 * i + 0.002 * i * i for i in range(80)])
    down = pd.Series([30 - 0.1 * i - 0.002 * i * i for i in range(80)])
    assert macd_histogram(up).iloc[-1] > 0 > macd_histogram(down).iloc[-1]
    assert macd_histogram(up).iloc[:34].isna().all()


def test_snapshot_uses_no_future_bars(cfg):
    stock = make_prices("2024-01-01", [50 + i * 0.1 for i in range(400)])
    market = make_prices("2024-01-01", [400 + i * 0.5 for i in range(400)])
    day = stock.index[300].date()
    snap = technical_snapshot(stock, market, day, cfg)
    assert snap["price_date"] == snap["market_date"] == day.isoformat()
    assert snap["ema50"] > snap["ema200"] and snap["high22"] == pytest.approx(stock["High"].iloc[300])
    assert snap["market_sma200"] == pytest.approx(round(market["Close"].iloc[101:301].mean(), 2))
    assert snap["from_52w_high"] == 0.0 and snap["volume_ratio"] == 1.0
    assert snap["return_1m"] == pytest.approx(round(stock["Close"].iloc[300] / stock["Close"].iloc[279] - 1, 4))
    stock.iloc[301:, :4] = 999.0
    market.iloc[301:, :4] = 999.0
    assert technical_snapshot(stock, market, day, cfg) == snap


def test_snapshot_trend_undefined_during_warmup(cfg):
    stock = make_prices("2025-01-01", [50.0] * 100)
    market = make_prices("2025-01-01", [400.0] * 100)
    snap = technical_snapshot(stock, market, stock.index[-1].date(), cfg)
    assert snap["ema200"] is None and snap["market_sma200"] is None and snap["from_52w_high"] is None


def test_ema_weights_recent_closes_more():
    # span 3 -> alpha 0.5, seeded with the first close: 10, 15, 22.5
    out = ema(pd.Series([10.0, 20.0, 30.0]), 3)
    assert out.isna().sum() == 2
    assert out.iloc[-1] == pytest.approx(22.5)


def test_atr_is_wilders_average_of_the_true_range():
    df = pd.DataFrame({"High": [12.0, 15.0, 14.0], "Low": [10.0, 13.0, 8.0], "Close": [11.0, 14.0, 9.0]})
    # true ranges: 2; max(2, |15-11|, |13-11|) = 4 (gap up); max(6, 0, |8-14|) = 6. Wilder, window 2: 2, 3, 4.5
    assert atr(df, 2).tolist()[1:] == pytest.approx([3.0, 4.5])
    assert pd.isna(atr(df, 2).iloc[0])


def test_snapshot_carries_the_inputs_of_the_risk_rules(cfg):
    stock = make_prices("2024-01-01", [100.0] * 250 + [110.0] + [100.0] * 4)
    market = make_prices("2024-01-01", [400.0] * 255)
    snap = technical_snapshot(stock, market, stock.index[-1].date(), cfg)
    assert snap["high22"] == 110.5  # the highest intraday High of 22 days, not the highest close
    assert snap["ema50"] > snap["ema200"] > 100
    assert snap["atr22"] > 1.0  # constant bars have a range of 1.0; the spike adds to it


def test_snapshot_rule_inputs_undefined_during_warmup(cfg):
    stock, market = make_prices("2025-01-01", [50.0] * 20), make_prices("2025-01-01", [400.0] * 20)
    snap = technical_snapshot(stock, market, stock.index[-1].date(), cfg)
    assert [snap[k] for k in ("ema50", "ema200", "atr22", "high22")] == [None] * 4
