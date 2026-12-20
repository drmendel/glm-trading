"""Simulator: execution timing, costs, fractional rebalancing, NO_TRADE semantics, buy-and-hold."""

from datetime import date

import pandas as pd
import pytest

from glm_trading.backtest import Simulator, buy_and_hold
from glm_trading.config import Config


def bars(rows):
    idx = pd.bdate_range("2026-07-06", periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


CFG = Config(llm_base_url="x", llm_model="m", cost_per_side=0.0)


def test_buy_executes_at_next_open_and_marks_at_close():
    df = bars([(50, 51, 49.5, 50.5), (51, 52, 50, 51.5)])
    s = Simulator(df, CFG)
    s.submit("BUY")
    s.advance_to(df.index[0].date())
    assert s.trade.entry_price == 50
    s.advance_to(df.index[1].date())
    assert s.equity[df.index[1].date()] == pytest.approx(10_000 / 50 * 51.5)


def test_no_trade_and_hold_leave_position_unchanged():
    df = bars([(50, 51, 49.5, 50.5), (50.5, 51, 50, 50.8), (50.8, 51, 50, 50.9)])
    s = Simulator(df, CFG)
    s.submit("BUY")
    s.advance_to(df.index[0].date())
    s.submit("NO_TRADE")
    s.advance_to(df.index[1].date())
    s.submit("HOLD")
    s.advance_to(df.index[2].date())
    assert s.is_long and s.trades == []


def test_sell_when_flat_and_buy_when_long_do_nothing():
    df = bars([(50, 51, 49.5, 50.5), (50.5, 51, 50, 50.8), (50.8, 51, 50, 50.9)])
    s = Simulator(df, CFG)
    s.submit("SELL")
    s.advance_to(df.index[0].date())
    assert not s.is_long and s.trades == []
    s.submit("BUY")
    s.advance_to(df.index[1].date())
    first = s.trade
    assert first.entry_price == 50.5
    s.submit("BUY")
    s.advance_to(df.index[2].date())
    assert s.trade is first


def test_sell_exits_at_next_open():
    df = bars([(50, 51, 49.5, 50.5), (52, 53, 51, 52.5)])
    s = Simulator(df, CFG)
    s.submit("BUY")
    s.advance_to(df.index[0].date())
    s.submit("SELL")
    s.advance_to(df.index[1].date())
    assert s.trades[0].exit_price == 52 and s.cash == pytest.approx(10_000 / 50 * 52)


def test_costs_are_charged_on_both_sides():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    df = bars([(50, 51, 49.5, 50), (50, 51, 49.5, 50)])
    s = Simulator(df, cfg)
    s.submit("BUY")
    s.advance_to(df.index[0].date())
    s.close_out(df.index[1].date())
    assert s.cash == pytest.approx(10_000 / 1.001 * 0.999)  # buy: all cash incl. cost; sell: proceeds less cost


def test_buy_and_hold_includes_costs():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    df = bars([(50, 51, 49, 50), (50, 52, 49, 51), (55, 56, 54, 55)])
    s = buy_and_hold(df, df.index[0].date(), df.index[-1].date(), cfg)
    assert s.equity[df.index[-1].date()] == pytest.approx(10_000 / 1.001 / 50 * 55 * 0.999)
    assert min(s.equity) == date(2026, 7, 6) and s.orders == 2


def test_rebalance_hits_target_exposure_after_costs():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    df = bars([(50, 51, 49, 50), (50, 51, 49, 50), (50, 51, 49, 50)])
    s = Simulator(df, cfg)
    s.submit("BUY", 0.6)
    s.advance_to(df.index[0].date())
    assert s.exposure == pytest.approx(0.6)
    s.submit("SELL", 0.25)
    s.advance_to(df.index[1].date())
    assert s.exposure == pytest.approx(0.25) and s.orders == 2 and s.trades == []
    s.submit("SELL", 0.0)
    s.advance_to(df.index[2].date())
    assert not s.is_long and len(s.trades) == 1 and s.trades[0].exit_reason == "SELL"


def test_order_in_the_wrong_direction_is_ignored():
    df = bars([(50, 51, 49, 50), (50, 51, 49, 50)])
    s = Simulator(df, CFG)
    s.submit("BUY", 0.5)
    s.advance_to(df.index[0].date())
    s.submit("BUY", 0.3)  # a BUY never reduces the holding
    s.advance_to(df.index[1].date())
    assert s.exposure == pytest.approx(0.5) and s.orders == 1


def test_cash_earns_the_tbill_yield():
    df = bars([(50, 50, 50, 50)] * 3)
    s = Simulator(df, CFG, pd.Series(0.0365, index=df.index))  # 3.65 % a year = 0.01 % a day
    s.advance_to(df.index[1].date())  # all cash over one night (Mon -> Tue)
    assert s.cash == pytest.approx(10_000 * 1.0001) and s.interest == pytest.approx(1.0)


def test_dividend_goes_to_shares_held_before_the_ex_date():
    df = bars([(50, 50, 50, 50)] * 3)
    dividends = pd.Series([1.0, 2.0], index=df.index[:2])
    s = Simulator(df, CFG, dividends=dividends)
    s.submit("BUY", 1.0)
    s.advance_to(df.index[0].date())  # bought at the open of an ex-date: 200 shares, not entitled to the $1
    assert s.cash == pytest.approx(0.0) and s.dividends_received == 0.0
    s.submit("SELL", 0.0)
    s.advance_to(df.index[1].date())  # held overnight into the second ex-date, then sold at its open
    assert s.dividends_received == pytest.approx(400.0) and s.cash == pytest.approx(10_400.0)


def test_dividend_is_credited_when_the_run_closes_out_on_an_ex_date():
    df = bars([(50, 50, 50, 50)] * 2)
    s = Simulator(df, CFG, dividends=pd.Series([2.0], index=df.index[1:]))
    s.submit("BUY", 1.0)
    s.advance_to(df.index[0].date())
    s.close_out(df.index[1].date())
    assert s.equity[df.index[1].date()] == pytest.approx(10_400.0)


def test_buy_and_hold_receives_the_same_dividends_and_interest():
    df = bars([(50, 50, 50, 50)] * 3)
    rates = pd.Series(0.0365, index=df.index)
    div = pd.Series([1.0, 2.0], index=df.index[:2])  # the first ex-date is the entry day: not entitled
    eq = buy_and_hold(df, df.index[0].date(), df.index[-1].date(), CFG, rates, div).equity
    assert eq[df.index[1].date()] == pytest.approx(10_400.0)  # 200 shares x $2
    assert eq[df.index[2].date()] == pytest.approx(10_000 + 400 * 1.0001)  # dividend cash earns one night of interest


def test_costs_and_traded_value_are_recorded():
    cfg = Config(llm_base_url="x", llm_model="m", cost_per_side=0.001)
    df = bars([(50, 50, 50, 50)] * 2)
    s = Simulator(df, cfg)
    s.submit("BUY", 0.5)
    s.advance_to(df.index[0].date())
    assert s.traded_value == pytest.approx(5_000, rel=1e-3) and s.costs == pytest.approx(s.traded_value * 0.001)
