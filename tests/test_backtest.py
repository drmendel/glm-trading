"""Simulator: execution timing, R4 stop-loss/target, costs, NO_TRADE semantics."""

from datetime import date

import pandas as pd
import pytest

from glm_trading.backtest import Simulator, buy_and_hold
from glm_trading.config import Config


def bars(rows):
    idx = pd.bdate_range("2026-07-06", periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


CFG = Config(llm_base_url="x", llm_model="m", cost_per_side=0.0)


def sim_with(rows, decision="BUY", atr=1.0, cfg=CFG):
    df = bars(rows)
    s = Simulator(df, cfg)
    s.submit(decision, atr)  # decided before the first bar, executes at its open
    return s, df


def test_buy_executes_at_next_open_with_stop_and_target():
    s, df = sim_with([(50, 51, 49.5, 50.5)])
    s.advance_to(df.index[-1].date())
    t = s.trade
    assert t.entry_price == 50 and t.stop == pytest.approx(48) and t.target == pytest.approx(60)


def test_stop_counts_first_when_both_levels_touched_same_day():
    s, df = sim_with([(50, 51, 49.5, 50.5), (50, 61, 47, 55)])
    s.advance_to(df.index[-1].date())
    assert s.trades[0].exit_reason == "stop-loss" and s.trades[0].exit_price == pytest.approx(48)


def test_target_fill():
    s, df = sim_with([(50, 51, 49.5, 50.5), (55, 60.5, 54, 59)])
    s.advance_to(df.index[-1].date())
    assert s.trades[0].exit_reason == "target" and s.trades[0].exit_price == pytest.approx(60)


def test_gap_below_stop_fills_at_open():
    s, df = sim_with([(50, 51, 49.5, 50.5), (46, 47, 45, 46.5)])
    s.advance_to(df.index[-1].date())
    assert s.trades[0].exit_reason == "stop-loss (gap)" and s.trades[0].exit_price == 46


def test_no_trade_and_hold_leave_position_unchanged():
    s, df = sim_with([(50, 51, 49.5, 50.5), (50.5, 51, 50, 50.8), (50.8, 51, 50, 50.9)])
    s.advance_to(df.index[0].date())
    s.submit("NO_TRADE", 1.0)
    s.advance_to(df.index[1].date())
    s.submit("HOLD", 1.0)
    s.advance_to(df.index[2].date())
    assert s.is_long and s.trades == []


def test_sell_when_flat_and_buy_when_long_do_nothing():
    s, df = sim_with([(50, 51, 49.5, 50.5), (50.5, 51, 50, 50.8)], decision="SELL")
    s.advance_to(df.index[0].date())
    assert not s.is_long
    s.submit("BUY", 1.0)
    s.advance_to(df.index[1].date())
    first = s.trade
    s.submit("BUY", 1.0)
    assert s.trade is first


def test_costs_are_charged_on_both_sides():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    s, df = sim_with([(50, 51, 49.5, 50), (50, 51, 49.5, 50)], cfg=cfg)
    s.advance_to(df.index[0].date())
    s.close_out(df.index[1].date())
    assert s.cash == pytest.approx(10_000 * 0.999 * 0.999)


def test_buy_and_hold_includes_costs():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    df = bars([(50, 51, 49, 50), (50, 52, 49, 51), (55, 56, 54, 55)])
    eq = buy_and_hold(df, df.index[0].date(), df.index[-1].date(), cfg)
    assert eq.iloc[-1] == pytest.approx(10_000 * 0.999 / 50 * 55 * 0.999)
    assert list(eq.index)[0] == date(2026, 7, 6)
