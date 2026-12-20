"""Every fixed choice of the study lives here, so the report can cite one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = "v8"  # contrarian news rules; v7 = the trend rules, still runnable with `--strategy trend`
STRATEGIES = {"news": "v8", "trend": "v7"}  # strategy: the runs/ folder it writes to


@dataclass(frozen=True)
class Period:
    name: str
    first_decision: date
    last_decision: date
    development: bool = False  # prompt development: may predate the model's knowledge cutoff, never a result


# Workflow v7. Prompts are developed on the DEVELOPMENT peers over a window before the Test Period, frozen by
# hash, and the Test Ticker is then run once. See docs/adr/20261219-1300-v7-coke-trend-atr-rules-peer-prompts.md.
DEV = Period("dev", date(2023, 7, 1), date(2024, 6, 30), development=True)
TEST = Period("test", date(2024, 7, 1), date(2025, 12, 31))
PERIODS = {p.name: p for p in (DEV, TEST)}
TEST_TICKER = "COKE"
DEVELOPMENT = ("KO", "PEP", "KDP")


@dataclass(frozen=True)
class Config:
    ticker: str = "COKE"
    company: str = "Coca-Cola Consolidated, Inc."
    exchange: str = "Nasdaq"
    company_name: str = "COCA-COLA CONSOLIDATED"  # must appear in the SEC registrant name
    cik: int = 317540
    market_symbol: str = "SPY"  # S&P 500 ETF: market-trend context for the LLM
    market_name: str = "S&P 500 (SPY)"
    market_tz: str = "America/New_York"
    decision_time: time = time(16, 0)

    # Filings from here on; prices from price_history_start, early enough to warm up EMA(200)
    # before the first development decision.
    history_start: date = date(2023, 7, 1)
    price_history_start: date = date(2021, 1, 1)
    data_end: date = date(2026, 11, 30)

    # Decision rules: "news" (v8, risk.decide_on_news) or "trend" (v7, risk.decide)
    strategy: str = "news"
    good_weeks_to_sell: int = 2  # v8 R2: sell after this many good-news weeks in a row
    sell_weeks_after_good: int | None = None  # v8 alternative to R2: sell this many weeks after good news arrived

    # Indicators behind the v7 rules
    ema_fast: int = 50  # R1
    ema_slow: int = 200  # R1
    rsi_window: int = 14  # R2
    atr_window: int = 22  # R3 and R4
    stop_window: int = 22  # R4: highest High of this many days
    # Context for the LLM only
    sma_trend: int = 200  # market trend
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    high_window: int = 252  # 52-week high
    volume_short: int = 20
    volume_long: int = 100

    # Evidence
    filing_forms: tuple[str, ...] = ("8-K", "8-K/A", "10-Q", "10-K")
    development_tickers: tuple[str, ...] = DEVELOPMENT  # the only stocks a development Period may run on
    evidence_max_age_days: int = 100
    filing_text_max_chars: int = 60_000

    # Decision and risk rules: default parameter values we chose, not tuned on any result
    rsi_overbought: float = 70.0  # R2: no new entry above this RSI
    atr_multiple: float = 3.0  # R3 and R4: the stop distance in ATRs
    risk_per_trade: float = 0.02  # R3: share of equity lost if the price falls by the stop distance
    max_exposure: float = 1.0  # R3: never borrowed
    min_confidence: float = 0.6  # R5: an LLM red flag counts only at this confidence
    max_price_staleness_days: int = 3  # R6: stale market data
    rebalance_band: float = 0.10  # orders only when the target is further than this from the current exposure

    # Backtest
    initial_capital: float = 10_000.0
    cost_per_side: float = 0.001  # 10 basis points per buy or sell
    rate_symbol: str = "^IRX"  # 13-week US T-bill yield, earned on cash

    # LLM
    llm_base_url: str = field(default_factory=lambda: os.getenv("OE_GENAI_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("OE_GENAI_MODEL", "gpt-oss:120b"))
    llm_temperature: float = 0.0
    # The model's training data ends here (gpt-oss: June 2024). Outside prompt development the LLM
    # is never run on a decision date on or before it, so it cannot recall the outcomes it is asked to judge.
    llm_knowledge_cutoff: date = date(2024, 6, 30)

    sec_user_agent: str = field(
        default_factory=lambda: os.getenv("SEC_USER_AGENT", "glm-trading research contact@example.org")
    )

    data_dir: Path = REPO_ROOT / "data"
    runs_dir: Path = REPO_ROOT / "runs" / WORKFLOW / "COKE"
    llm_cache_dir: Path = REPO_ROOT / "runs" / "llm_cache"  # shared by all workflow versions

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def edgar_dir(self) -> Path:
        return self.data_dir / "edgar" / self.ticker


# The Test Ticker and its development peers. Names and exchanges as the SEC lists them (Dec 2026).
COMPANIES = {
    "COKE": {"company": "Coca-Cola Consolidated, Inc.", "exchange": "Nasdaq", "company_name": "COCA-COLA CONSOLIDATED", "cik": 317540},
    "KO": {"company": "The Coca-Cola Company", "exchange": "NYSE", "company_name": "COCA COLA CO", "cik": 21344},
    "PEP": {"company": "PepsiCo, Inc.", "exchange": "Nasdaq", "company_name": "PEPSICO", "cik": 77476},
    "KDP": {"company": "Keurig Dr Pepper Inc.", "exchange": "Nasdaq", "company_name": "KEURIG DR PEPPER", "cik": 1418135},
}


def load_config(ticker: str = TEST_TICKER, strategy: str = "news") -> Config:
    load_dotenv(find_dotenv(usecwd=True))
    return Config(ticker=ticker, strategy=strategy, runs_dir=REPO_ROOT / "runs" / STRATEGIES[strategy] / ticker, **COMPANIES[ticker])
