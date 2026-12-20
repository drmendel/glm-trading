"""Daily simulation of weekly Decisions with fractional exposure and transaction costs.

Conventions (all stated in the report):
- A Decision made on day D is executed at the open of the next trading day.
- BUY and SELL rebalance the holding to the Decision's target exposure (share of equity in the stock);
  HOLD and NO_TRADE place no order.
- Each order pays `cost_per_side` of the traded value.
- Cash earns the 13-week T-bill yield overnight.
- Cash dividends are credited on the ex-dividend date to the shares held over the previous night, for both the
  strategy and buy-and-hold. They stay in cash until the next order; buy-and-hold never reinvests them.
- Equity is marked at every close.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from .config import Config


@dataclass
class Trade:
    """One round trip: from all cash into the stock and back to all cash."""

    entry_day: date
    entry_price: float
    exit_day: date | None = None
    exit_price: float | None = None
    exit_reason: str | None = None


@dataclass
class Simulator:
    prices: pd.DataFrame
    cfg: Config
    rates: pd.Series | None = None  # annual T-bill yield as a decimal, by date
    dividends: pd.Series | None = None  # cash dividend per share, by ex-dividend date
    interest: float = 0.0
    dividends_received: float = 0.0
    costs: float = 0.0
    traded_value: float = 0.0
    cash: float = 0.0
    shares: float = 0.0
    trade: Trade | None = None
    trades: list[Trade] = field(default_factory=list)
    orders: int = 0
    pending: tuple[str, float] | None = None
    equity: dict[date, float] = field(default_factory=dict)
    exposure_days: dict[date, float] = field(default_factory=dict)
    last_day: date | None = None
    last_close: float | None = None

    def __post_init__(self) -> None:
        self.cash = self.cfg.initial_capital

    @property
    def is_long(self) -> bool:
        return self.shares > 0

    @property
    def exposure(self) -> float:
        """Share of equity held in the stock at the last processed close."""
        if not self.is_long or self.last_close is None:
            return 0.0
        held = self.shares * self.last_close
        return held / (self.cash + held)

    def position_text(self) -> str:
        if not self.is_long:
            return "FLAT (all cash)"
        return f"LONG {self.exposure:.0%} of equity (invested since {self.trade.entry_day})"

    def submit(self, decision: str, target: float | None = None) -> None:
        """Queue the final Decision and its target exposure for execution at the next open.
        Without a target, BUY means fully invested and SELL means all cash."""
        if target is None:
            target = 0.0 if decision == "SELL" else 1.0
        self.pending = (decision, target)

    def _rebalance(self, day: date, price: float, target: float, reason: str) -> None:
        """Trade so the holding is exactly `target` of equity after costs:
        delta = (target * V - shares * p) / (p * (1 + target * c)) for a buy, (1 - target * c) for a sell."""
        target = min(max(target, 0.0), self.cfg.max_exposure)
        c = self.cfg.cost_per_side
        gap = target * (self.cash + self.shares * price) - self.shares * price
        if abs(gap) < 1e-9:
            return
        delta = -self.shares if target == 0 else gap / (price * (1 + target * c if gap > 0 else 1 - target * c))
        value = abs(delta) * price
        self.traded_value += value
        self.costs += value * c
        self.cash -= delta * price + value * c
        was_long = self.is_long
        self.shares = 0.0 if target == 0 else self.shares + delta
        self.orders += 1
        if not was_long and self.is_long:
            self.trade = Trade(day, price)
        elif was_long and not self.is_long:
            self.trade.exit_day, self.trade.exit_price, self.trade.exit_reason = day, price, reason
            self.trades.append(self.trade)
            self.trade = None

    def _execute(self, day: date, open_price: float) -> None:
        if self.pending and self.pending[0] in ("BUY", "SELL"):
            decision, target = self.pending
            if (decision == "BUY" and target > self.exposure_at(open_price)) or (decision == "SELL" and target < self.exposure_at(open_price)):
                self._rebalance(day, open_price, target, decision)
        self.pending = None

    def exposure_at(self, price: float) -> float:
        held = self.shares * price
        return held / (self.cash + held) if held > 0 else 0.0

    def advance_to(self, day: date) -> None:
        """Process every trading day after the last processed one, up to and including `day`."""
        start = pd.Timestamp(self.last_day) + pd.Timedelta(days=1) if self.last_day else self.prices.index[0]
        for ts, bar in self.prices.loc[start : pd.Timestamp(day)].iterrows():
            d = ts.date()
            self._accrue(ts)
            self._credit_dividend(ts)
            self._execute(d, float(bar["Open"]))
            close = float(bar["Close"])
            self.equity[d] = self.cash + self.shares * close
            self.last_day, self.last_close = d, close
            self.exposure_days[d] = round(self.exposure, 4)

    def _accrue(self, ts: pd.Timestamp) -> None:
        """Interest on the cash balance since the previous trading day, at the previous day's yield."""
        if self.last_day is not None:
            amount = overnight_interest(self.cash, self.rates, pd.Timestamp(self.last_day), ts)
            self.cash += amount
            self.interest += amount

    def _credit_dividend(self, ts: pd.Timestamp) -> None:
        amount = self.shares * dividend_on(self.dividends, ts)
        self.cash += amount
        self.dividends_received += amount

    def close_out(self, day: date) -> None:
        """End of evaluation: liquidate at `day`'s open (a pending order is superseded)."""
        o = float(self.prices.loc[pd.Timestamp(day), "Open"])
        self._accrue(pd.Timestamp(day))
        self._credit_dividend(pd.Timestamp(day))
        self.pending = None
        if self.is_long:
            self._rebalance(day, o, 0.0, "end of evaluation")
        self.equity[day] = self.cash
        self.exposure_days[day] = 0.0
        self.last_day = day


def overnight_interest(cash: float, rates: pd.Series | None, prev: pd.Timestamp, ts: pd.Timestamp) -> float:
    if rates is None or cash == 0:
        return 0.0
    r = rates.asof(prev)
    return 0.0 if pd.isna(r) else cash * float(r) * (ts - prev).days / 365


def dividend_on(dividends: pd.Series | None, ts: pd.Timestamp) -> float:
    return 0.0 if dividends is None else float(dividends.get(ts, 0.0))


def buy_and_hold(
    prices: pd.DataFrame, start: date, end: date, cfg: Config, rates: pd.Series | None = None, dividends: pd.Series | None = None
) -> Simulator:
    """The Baseline under the same conventions: all capital in at `start`'s open, out at `end`'s open."""
    sim = Simulator(prices.loc[pd.Timestamp(start) : pd.Timestamp(end)], cfg, rates, dividends)
    sim.submit("BUY", 1.0)
    sim.advance_to(end - timedelta(days=1))
    sim.close_out(end)
    return sim
