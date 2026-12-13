"""Daily long/flat simulation of weekly Decisions with transaction costs.

Conventions (all stated in the report):
- A Decision made on day D is executed at the open of the next trading day.
- BUY when FLAT invests 100 % of equity; SELL when LONG moves everything to cash; HOLD and NO_TRADE place no order.
- Each buy and each sell pays `cost_per_side` of the traded value.
- Equity is marked at every close. Prices are not dividend-adjusted, for both the strategy and buy-and-hold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from .config import Config


@dataclass
class Trade:
    entry_day: date
    entry_price: float
    exit_day: date | None = None
    exit_price: float | None = None
    exit_reason: str | None = None


@dataclass
class Simulator:
    prices: pd.DataFrame
    cfg: Config
    cash: float = 0.0
    shares: float = 0.0
    trade: Trade | None = None
    trades: list[Trade] = field(default_factory=list)
    pending: str | None = None
    equity: dict[date, float] = field(default_factory=dict)
    long_days: dict[date, bool] = field(default_factory=dict)
    last_day: date | None = None

    def __post_init__(self) -> None:
        self.cash = self.cfg.initial_capital

    @property
    def is_long(self) -> bool:
        return self.trade is not None

    def position_text(self) -> str:
        return f"LONG since {self.trade.entry_day} at {self.trade.entry_price:.2f}" if self.trade else "FLAT (all cash)"

    def submit(self, decision: str) -> None:
        """Queue the final Decision for execution at the next open."""
        self.pending = decision

    def _buy(self, day: date, price: float) -> None:
        self.shares = self.cash * (1 - self.cfg.cost_per_side) / price
        self.cash = 0.0
        self.trade = Trade(day, price)

    def _sell(self, day: date, price: float, reason: str) -> None:
        self.cash = self.shares * price * (1 - self.cfg.cost_per_side)
        self.shares = 0.0
        self.trade.exit_day, self.trade.exit_price, self.trade.exit_reason = day, price, reason
        self.trades.append(self.trade)
        self.trade = None

    def _execute(self, day: date, open_price: float) -> None:
        if self.pending == "BUY" and not self.is_long:
            self._buy(day, open_price)
        elif self.pending == "SELL" and self.is_long:
            self._sell(day, open_price, "SELL")
        self.pending = None

    def advance_to(self, day: date) -> None:
        """Process every trading day after the last processed one, up to and including `day`."""
        start = pd.Timestamp(self.last_day) + pd.Timedelta(days=1) if self.last_day else self.prices.index[0]
        for ts, bar in self.prices.loc[start : pd.Timestamp(day)].iterrows():
            d = ts.date()
            self._execute(d, float(bar["Open"]))
            self.long_days[d] = self.is_long
            self.equity[d] = self.cash + self.shares * float(bar["Close"])
            self.last_day = d

    def close_out(self, day: date) -> None:
        """End of evaluation: execute any pending SELL, then liquidate at `day`'s open."""
        o = float(self.prices.loc[pd.Timestamp(day), "Open"])
        if self.pending == "SELL" and self.is_long:
            self._sell(day, o, "SELL")
        self.pending = None
        if self.is_long:
            self._sell(day, o, "end of evaluation")
        self.equity[day] = self.cash
        self.long_days[day] = False
        self.last_day = day


def buy_and_hold(prices: pd.DataFrame, start: date, end: date, cfg: Config) -> pd.Series:
    """Equity of buying at `start`'s open and selling at `end`'s open, marked at each close in between."""
    window = prices.loc[pd.Timestamp(start) : pd.Timestamp(end)]
    shares = cfg.initial_capital * (1 - cfg.cost_per_side) / float(window["Open"].iloc[0])
    eq = shares * window["Close"]
    eq.iloc[-1] = shares * float(window["Open"].iloc[-1]) * (1 - cfg.cost_per_side)
    eq.index = [d.date() for d in eq.index]
    return eq
