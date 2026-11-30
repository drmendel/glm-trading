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


DESIGN = Period("design", date(2026, 4, 1), date(2026, 6, 30))
# The last Decision Date whose full Decision Horizon is observable on 2026-11-30.
TEST = Period("test", date(2026, 7, 1), date(2026, 11, 20))
PERIODS = {p.name: p for p in (DESIGN, TEST)}


@dataclass(frozen=True)
class Config:
    ticker: str = "OXY"
    company_name: str = "OCCIDENTAL PETROLEUM"
    cik: int = 797468
    oil_symbol: str = "CL=F"
    market_tz: str = "America/New_York"
    decision_time: time = time(16, 0)

    # Price history starts early enough to warm up SMA(50) before the Design Period.
    history_start: date = date(2025, 10, 1)
    data_end: date = date(2026, 11, 30)

    # Indicators
    rsi_window: int = 14
    sma_fast: int = 20
    sma_slow: int = 50
    atr_window: int = 14
    oil_short_days: int = 5
    oil_long_days: int = 20

    # Evidence
    filing_forms: tuple[str, ...] = ("8-K", "8-K/A", "10-Q", "10-K")
    evidence_max_age_days: int = 100
    filing_text_max_chars: int = 60_000

    # Risk rules
    min_confidence: float = 0.6  # R1
    max_atr_pct: float = 0.05  # R2
    stop_atr_multiple: float = 2.0  # R4
    reward_risk_ratio: float = 5.0  # R4
    max_price_staleness_days: int = 3  # R3 (stale market data)

    # Backtest
    initial_capital: float = 10_000.0
    cost_per_side: float = 0.001  # 10 basis points per buy or sell

    # LLM
    llm_base_url: str = field(default_factory=lambda: os.getenv("OE_GENAI_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("OE_GENAI_MODEL", "gpt-oss:120b"))
    llm_temperature: float = 0.0

    sec_user_agent: str = field(
        default_factory=lambda: os.getenv("SEC_USER_AGENT", "glm-trading research contact@example.org")
    )

    data_dir: Path = REPO_ROOT / "data"
    runs_dir: Path = REPO_ROOT / "runs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def edgar_dir(self) -> Path:
        return self.data_dir / "edgar"


def load_config() -> Config:
    load_dotenv(find_dotenv(usecwd=True))
    return Config()
