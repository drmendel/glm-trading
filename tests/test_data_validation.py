"""Point-in-time selection, staleness, identity and price validation."""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from glm_trading.config import Period
from glm_trading.edgar import IdentityError, available_filings, check_identity, is_available, mdna_section
from glm_trading.prices import decision_dates, next_trading_day, staleness_days, validate_prices
from tests.conftest import make_prices


def test_filing_after_1600_friday_belongs_to_next_week(cfg, july_filing):
    assert not is_available(july_filing, date(2026, 7, 10), cfg)
    assert is_available(july_filing, date(2026, 7, 17), cfg)


def test_filing_one_second_before_cutoff_is_available(cfg, july_filing):
    early = replace(july_filing, accepted_utc="2026-07-10T19:59:59.000Z")  # 15:59:59 New York (EDT)
    assert is_available(early, date(2026, 7, 10), cfg)


def test_stale_filings_drop_out(cfg, july_filing):
    assert available_filings([july_filing], date(2026, 7, 17), cfg) == [july_filing]
    assert available_filings([july_filing], date(2026, 11, 20), cfg) == []  # older than 100 days


def test_decision_date_moves_to_thursday_when_friday_is_a_holiday():
    # 2026-07-03 (Friday) is the Independence Day holiday; the last trading day that week is Thursday.
    days = pd.bdate_range("2026-06-29", "2026-07-17").drop(pd.Timestamp("2026-07-03"))
    out = decision_dates(days, Period("x", date(2026, 7, 1), date(2026, 7, 17)))
    assert out == [date(2026, 7, 2), date(2026, 7, 10), date(2026, 7, 17)]
    assert next_trading_day(days, date(2026, 7, 2)) == date(2026, 7, 6)


def test_clean_prices_have_no_issues():
    assert validate_prices(make_prices("2026-01-05", [50.0 + i for i in range(30)])) == []


def test_missing_values_are_reported():
    df = make_prices("2026-01-05", [50.0] * 10)
    df.iloc[4, df.columns.get_loc("Close")] = np.nan
    kinds = {i.kind for i in validate_prices(df)}
    assert "missing" in kinds


def test_inconsistent_high_low_is_reported():
    df = make_prices("2026-01-05", [50.0] * 10)
    df.iloc[3, df.columns.get_loc("High")] = 10.0
    assert any(i.kind == "ohlc" for i in validate_prices(df))


def test_gap_and_outlier_are_reported():
    df = make_prices("2026-01-05", [50.0] * 10 + [80.0])
    df = df.drop(df.index[5:9])
    kinds = {i.kind for i in validate_prices(df)}
    assert {"gap", "outlier"} <= kinds


def test_staleness_counts_days_since_last_bar():
    df = make_prices("2026-01-05", [50.0] * 5)  # Mon 5 .. Fri 9 Jan
    assert staleness_days(df, date(2026, 1, 9)) == 0
    assert staleness_days(df, date(2026, 1, 14)) == 5
    assert staleness_days(df, date(2025, 12, 1)) is None


def test_identity_check_rejects_wrong_company(cfg):
    good = {"cik": "797468", "tickers": ["OXY", "OXY-WT"], "name": "OCCIDENTAL PETROLEUM CORP /DE/"}
    check_identity(good, cfg)
    with pytest.raises(IdentityError):
        check_identity({**good, "tickers": ["XOM"]}, cfg)
    with pytest.raises(IdentityError):
        check_identity({**good, "cik": "34088"}, cfg)


def test_mdna_section_skips_table_of_contents():
    toc = "Item 2. Management's Discussion and Analysis of Financial Condition 25 Item 3. Quantitative and Qualitative 40 "
    body = "Item 2. Management's Discussion and Analysis of Financial Condition The quarter saw " + "x" * 6000
    text = "Cover page " + toc + "Financial statements " + "y" * 6000 + body
    assert mdna_section(text).startswith("Item 2. Management's Discussion and Analysis of Financial Condition The quarter")
