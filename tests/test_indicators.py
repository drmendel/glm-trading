"""Indicator values checked against hand calculations and the point-in-time rule."""

import pandas as pd
import pytest

from glm_trading.indicators import macd_histogram, rsi, sma, technical_snapshot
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
    assert snap["sma200"] == pytest.approx(round(stock["Close"].iloc[101:301].mean(), 2))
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
    assert snap["sma200"] is None and snap["market_sma200"] is None and snap["from_52w_high"] is None


def test_r2_volatility_comes_from_the_market_not_the_stock(cfg):
    calm_stock = [50.0 + 0.01 * i for i in range(900)]
    wild_market = [400.0 * (1.02 if i % 2 else 0.98) ** (i % 7) for i in range(900)]
    stock, market = make_prices("2022-01-03", calm_stock), make_prices("2022-01-03", wild_market)
    day = stock.index[-1].date()
    snap = technical_snapshot(stock, market, day, cfg)
    m = market["Close"].pct_change()
    assert snap["market_vol60"] == pytest.approx(round(m.iloc[-60:].std() * 252 ** 0.5, 4))
    assert snap["market_vol_long"] == pytest.approx(round(m.iloc[-756:].std() * 252 ** 0.5, 4))
    assert snap["market_vol60"] > 10 * snap["vol60"]  # the stock's own calm does not enter R2
    market.iloc[-1:, :4] = 1.0  # a crash after the decision date's bar would change nothing before it
    assert technical_snapshot(stock, market, stock.index[-2].date(), cfg)["market_vol60"] == technical_snapshot(
        make_prices("2022-01-03", calm_stock), make_prices("2022-01-03", wild_market), stock.index[-2].date(), cfg)["market_vol60"]
