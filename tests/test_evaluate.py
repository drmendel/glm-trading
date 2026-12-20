"""Performance metrics against hand-computed values."""

from datetime import date

import pandas as pd
import pytest

from glm_trading.evaluate import equity_metrics

DAYS = [date(2026, 7, 6), date(2026, 7, 7), date(2026, 7, 8)]


def test_return_and_drawdown_are_measured_from_the_initial_capital():
    m = equity_metrics(pd.Series([9_000.0, 9_900.0, 10_500.0], index=DAYS), 10_000.0)
    assert m["total_return"] == pytest.approx(0.05)
    assert m["max_drawdown"] == pytest.approx(-0.10)  # the loss on the entry day counts


def test_sharpe_is_zero_for_a_portfolio_that_only_earns_the_tbill_yield():
    rates = pd.Series(0.0365, index=pd.DatetimeIndex(DAYS))  # 0.01 % a day
    up, down = 1.0101, 0.9901  # T-bill return plus and minus 1 %
    eq = pd.Series([10_000.0, 10_000 * up, 10_000 * up * down], index=DAYS)
    m = equity_metrics(eq, 10_000.0, rates)
    assert m["sharpe"] == pytest.approx(0.0, abs=1e-9) and m["sharpe_zero_rf"] > 0
