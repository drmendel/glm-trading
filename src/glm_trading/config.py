"""Every fixed choice of the study lives here, so the report can cite one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Period:
    name: str
    first_decision: date
    last_decision: date


# Workflow v5 (Coca-Cola Consolidated, COKE; v4 holdout KO and PEP, v5 holdout: nine staples). The Design Period is 2026 up to the last Decision Date whose full horizon is
# observable on 2026-11-30. The Test Period is a window after the model's June 2024 knowledge cutoff
# on which no rule was evaluated before prompts and rules were frozen (one disclosed look at COKE's
# buy-and-hold figures: see docs/adr/20261213-2300-v3-coke-volatility-sizing-llm-veto.md).
DESIGN = Period("design", date(2026, 4, 1), date(2026, 11, 20))
TEST = Period("test", date(2024, 7, 1), date(2025, 12, 31))
PERIODS = {p.name: p for p in (DESIGN, TEST)}


@dataclass(frozen=True)
class Config:
    ticker: str = "COKE"
    company: str = "Coca-Cola Consolidated, Inc."
    exchange: str = "Nasdaq"
    company_name: str = "COCA-COLA CONSOLIDATED"  # must appear in the SEC registrant name
    cik: int = 317540
    market_symbol: str = "SPY"  # S&P 500 ETF: the regime confirmation for a broad-market stock
    market_name: str = "S&P 500 (SPY)"
    market_tz: str = "America/New_York"
    decision_time: time = time(16, 0)

    # Filings from here on; prices from price_history_start, early enough to warm up the 3-year
    # volatility (756 trading days) before the first Test Period decision.
    history_start: date = date(2023, 7, 1)
    price_history_start: date = date(2021, 1, 1)
    data_end: date = date(2026, 11, 30)

    # Indicators (the SMA(200) pair drives the rules; the rest is context for the LLM)
    rsi_window: int = 14
    sma_trend: int = 200
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    high_window: int = 252  # 52-week high
    volume_short: int = 20
    volume_long: int = 100

    # Evidence
    filing_forms: tuple[str, ...] = ("8-K", "8-K/A", "10-Q", "10-K")
    evidence_max_age_days: int = 100
    filing_text_max_chars: int = 60_000

    # Decision and risk rules (chosen on 2000 - Jun 2024 price history of COKE and 11 staples peers by the
    # criterion in research/v5_protocol.md, see research/v5_research.py; never on a holdout)
    vol_window: int = 60  # trading days of SPY daily returns behind the market's current realised volatility
    vol_long_window: int = 756  # three years: the market's normal risk level
    max_exposure: float = 1.5  # R2: exposure = min(max_exposure, SPY long-run volatility / SPY current volatility)
    sizing: str = "market_vol"  # R2 rule: "market_vol" (v5) or "vol_target" (v6, drawdown limit)
    vol_target: float = 0.05  # v6 R2: exposure = min(max_exposure, vol_target / the stock's 60-day volatility)
    rebalance_band: float = 0.10  # orders only when the target moves this far from the current exposure
    red_flag_exposure: float = 0.0  # R1: exposure while a confident fundamental red flag stands (a veto)
    min_confidence: float = 0.6  # R1: an LLM red flag counts only at this confidence
    red_flag_fresh_days: int = 7  # R1: and only if it cites a filing accepted within the decision horizon
    max_price_staleness_days: int = 3  # R3 (stale market data)

    # Backtest
    initial_capital: float = 10_000.0
    cost_per_side: float = 0.001  # 10 basis points per buy or sell
    rate_symbol: str = "^IRX"  # 13-week US T-bill yield: cash earns it, borrowing pays it plus the spread
    borrow_spread: float = 0.01

    # LLM
    llm_base_url: str = field(default_factory=lambda: os.getenv("OE_GENAI_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("OE_GENAI_MODEL", "gpt-oss:120b"))
    llm_temperature: float = 0.0
    # The model's training data ends here (gpt-oss: June 2024). The LLM is never run on a decision date
    # on or before it, so it cannot recall prices, filings or outcomes it is asked to judge.
    llm_knowledge_cutoff: date = date(2024, 6, 30)

    sec_user_agent: str = field(
        default_factory=lambda: os.getenv("SEC_USER_AGENT", "glm-trading research contact@example.org")
    )

    data_dir: Path = REPO_ROOT / "data"
    runs_dir: Path = REPO_ROOT / "runs" / "v5" / "COKE"
    llm_cache_dir: Path = REPO_ROOT / "runs" / "llm_cache"  # shared by all workflow versions

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def edgar_dir(self) -> Path:
        return self.data_dir / "edgar" / self.ticker


# The workflow's stock and the holdout stocks. KO and PEP were the v4 holdout and are now seen. The nine
# v5 holdout stocks were fixed in research/v5_protocol.md before any of their prices after June 2024 were
# downloaded; they test the frozen v5 workflow once. Names and exchanges as the SEC lists them (Dec 2026).
COMPANIES = {
    "COKE": {"company": "Coca-Cola Consolidated, Inc.", "exchange": "Nasdaq", "company_name": "COCA-COLA CONSOLIDATED", "cik": 317540},
    "KO": {"company": "The Coca-Cola Company", "exchange": "NYSE", "company_name": "COCA COLA CO", "cik": 21344},
    "PEP": {"company": "PepsiCo, Inc.", "exchange": "Nasdaq", "company_name": "PEPSICO", "cik": 77476},
    "PG": {"company": "The Procter & Gamble Company", "exchange": "NYSE", "company_name": "PROCTER & GAMBLE", "cik": 80424},
    "CL": {"company": "Colgate-Palmolive Company", "exchange": "NYSE", "company_name": "COLGATE PALMOLIVE", "cik": 21665},
    "KMB": {"company": "Kimberly-Clark Corporation", "exchange": "Nasdaq", "company_name": "KIMBERLY CLARK", "cik": 55785},
    "GIS": {"company": "General Mills, Inc.", "exchange": "NYSE", "company_name": "GENERAL MILLS", "cik": 40704},
    "HSY": {"company": "The Hershey Company", "exchange": "NYSE", "company_name": "HERSHEY", "cik": 47111},
    "MO": {"company": "Altria Group, Inc.", "exchange": "NYSE", "company_name": "ALTRIA GROUP", "cik": 764180},
    "MNST": {"company": "Monster Beverage Corporation", "exchange": "Nasdaq", "company_name": "MONSTER BEVERAGE", "cik": 865752},
    "WMT": {"company": "Walmart Inc.", "exchange": "Nasdaq", "company_name": "WALMART", "cik": 104169},
    "COST": {"company": "Costco Wholesale Corporation", "exchange": "Nasdaq", "company_name": "COSTCO WHOLESALE", "cik": 909832},
}
HOLDOUT_V5 = ("PG", "CL", "KMB", "GIS", "HSY", "MO", "MNST", "WMT", "COST")


# v6 (research/v5_protocol.md round 3): the user's 5 - 10 % drawdown limit; 5 % volatility target, never levered.
WORKFLOWS = {
    "v5": {},
    "v6": {"sizing": "vol_target", "vol_target": 0.05, "max_exposure": 1.0},
}


def load_config(ticker: str = "COKE", workflow: str = "v5") -> Config:
    load_dotenv(find_dotenv(usecwd=True))
    return Config(ticker=ticker, runs_dir=REPO_ROOT / "runs" / workflow / ticker, **COMPANIES[ticker], **WORKFLOWS[workflow])
