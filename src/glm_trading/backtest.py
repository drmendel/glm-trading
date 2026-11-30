"""Daily long/flat simulation of weekly Decisions, with stop-loss/target (R4) and transaction costs.

Conventions (all stated in the report):
- A Decision made on day D is executed at the open of the next trading day.
- BUY when FLAT enters with 100 % of equity; SELL when LONG exits; HOLD and NO_TRADE place no order.
- At entry: stop = entry - 2 * ATR14(D), target = entry + 5 * (entry - stop). Levels never move.
- Every day while LONG: a gap through a level fills at the open; otherwise the stop fills at the stop price
  if the low touches it, and the target at the target price if the high touches it. When a single day touches
  both, the stop is assumed to have filled first (conservative).
- Each buy and each sell pays `cost_per_side` of the traded value.
- Prices are not dividend-adjusted, for both the strategy and buy-and-hold.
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
    stop: float
    target: float
    exit_day: date | None = None
    exit_price: float | None = None
    exit_reason: str | None = None

    @property
    def gross_return(self) -> float | None:
        return None if self.exit_price is None else self.exit_price / self.entry_price - 1


@dataclass
class Simulator:
    prices: pd.DataFrame
    cfg: Config
    cash: float = 0.0
    shares: float = 0.0
    trade: Trade | None = None
    trades: list[Trade] = field(default_factory=list)
    pending: tuple[str, float] | None = None  # (decision, atr at decision time)
    equity: dict[date, float] = field(default_factory=dict)
    long_days: dict[date, bool] = field(default_factory=dict)
    last_day: date | None = None

    def __post_init__(self) -> None:
        self.cash = self.cfg.initial_capital

    @property
    def is_long(self) -> bool:
        return self.trade is not None

    def position_text(self) -> str:
        if not self.trade:
            return "FLAT (all cash)"
        t = self.trade
        return f"LONG since {t.entry_day} at {t.entry_price:.2f}; stop-loss {t.stop:.2f}; target {t.target:.2f}"

    def submit(self, decision: str, atr_value: float) -> None:
        """Queue the final Decision for execution at the next open."""
        self.pending = (decision, atr_value)

    def _buy(self, day: date, price: float, atr_value: float) -> None:
        cost = self.cash * self.cfg.cost_per_side
        self.shares = (self.cash - cost) / price
        self.cash = 0.0
        stop = price - self.cfg.stop_atr_multiple * atr_value
        target = price + self.cfg.reward_risk_ratio * (price - stop)
        self.trade = Trade(day, price, stop, target)

    def _sell(self, day: date, price: float, reason: str) -> None:
        value = self.shares * price
        self.cash = value - value * self.cfg.cost_per_side
        self.shares = 0.0
        self.trade.exit_day, self.trade.exit_price, self.trade.exit_reason = day, price, reason
        self.trades.append(self.trade)
        self.trade = None

    def _run_day(self, day: date, bar: pd.Series) -> None:
        o, h, l, c = (float(bar[k]) for k in ("Open", "High", "Low", "Close"))
        if self.pending:
            decision, atr_value = self.pending
            self.pending = None
            if decision == "BUY" and not self.is_long:
                self._buy(day, o, atr_value)
            elif decision == "SELL" and self.is_long:
                self._sell(day, o, "SELL")
        if self.is_long:
            t = self.trade
            if o <= t.stop:
                self._sell(day, o, "stop-loss (gap)")
            elif o >= t.target:
                self._sell(day, o, "target (gap)")
            elif l <= t.stop:
                self._sell(day, t.stop, "stop-loss")
            elif h >= t.target:
                self._sell(day, t.target, "target")
        self.long_days[day] = self.is_long
        self.equity[day] = self.cash + self.shares * c

    def advance_to(self, day: date) -> None:
        """Process every trading day after the last processed one, up to and including `day`."""
        start = pd.Timestamp(self.last_day) + pd.Timedelta(days=1) if self.last_day else self.prices.index[0]
        for ts, bar in self.prices.loc[start : pd.Timestamp(day)].iterrows():
            self._run_day(ts.date(), bar)
            self.last_day = ts.date()

    def close_out(self, day: date) -> None:
        """End of evaluation: execute any pending order, then liquidate at `day`'s open."""
        bar = self.prices.loc[pd.Timestamp(day)]
        o = float(bar["Open"])
        if self.pending:
            decision, atr_value = self.pending
            self.pending = None
            if decision == "SELL" and self.is_long:
                self._sell(day, o, "SELL")
        if self.is_long:
            self._sell(day, o, "end of evaluation")
        self.equity[day] = self.cash
        self.long_days[day] = False
        self.last_day = day


def buy_and_hold(prices: pd.DataFrame, start: date, end: date, cfg: Config) -> pd.Series:
    """Equity of buying at `start`'s open and selling at `end`'s open, marked at each close in between."""
    window = prices.loc[pd.Timestamp(start) : pd.Timestamp(end)]
    entry = float(window["Open"].iloc[0])
    shares = cfg.initial_capital * (1 - cfg.cost_per_side) / entry
    eq = shares * window["Close"]
    exit_value = shares * float(window["Open"].iloc[-1])
    eq.iloc[-1] = exit_value * (1 - cfg.cost_per_side)
    eq.index = [d.date() for d in eq.index]
    return eq
