# glm-trading

An LLM-assisted, weekly long/flat decision workflow for **Occidental Petroleum (NYSE: OXY)**. It combines SEC filings, two technical indicators, the WTI oil price and explicit risk rules. It was built for the final project of *Generative Language Models in Stock Trading* (Óbuda University, MSc Business Informatics, Pathway C).

The full method, results and limitations are in the report: [`report/report.pdf`](report/report.pdf). Domain terms are defined in [`GLOSSARY.md`](GLOSSARY.md). The key design decision is recorded in [`docs/adr/`](docs/adr/).

## Result in one paragraph

Neither version beat buy-and-hold on its frozen test. The look-ahead audit found no violations in either.

| Version | Frozen test window | Weeks | Workflow | Buy-and-hold | Max drawdown (workflow / B&H) | Invested | Round trips |
|---|---|---|---|---|---|---|---|
| v1 | July–November 2026 | 21 | **+0.4%** | **+12.1%** | −14.5% / −17.9% | 68% | — |
| v2 | July 2024 – December 2025, never inspected during design | 78 | **−37.8%** | **−29.5%** | −42.2% / −43.3% | 59% | 18 |

- **v1 failed because it was too timid in a rising market.** Its positions matched a plain moving-average rule in all 19 clear-trend weeks, although 19 of 21 rationales cited filing facts.
- **v2 failed because it whipsawed in a falling market.** Its fast re-entry and dip-buying rules kept buying back into a persistent downtrend.

The report explains both results and why they are honest results rather than something to tune away.

## What it does

Every week, after the 16:00 New York close on the last trading day (workflow v2):

```
Yahoo prices (OXY, CL=F) ─┐
                          ├─ 1 ingest + validate ─ 2 indicators (RSI14, SMA20, SMA200, WTI vs its SMA200)
SEC EDGAR filings ────────┘                                    │
   (acceptance time ≤ 16:00 NY, ≤ 100 days old)                │
        │                                                      │
        └─ 3 LLM evidence extraction (per filing): facts with  │
           verbatim quotes, verified against the filing text   │
                     │                                         │
                     ▼                                         │
           4 LLM fundamental check: "material negative          │
             development?" + confidence + cited fact ids        │
                     │                                         │
                     ▼                                         ▼
           5 decision rules (code):
               default LONG
               R1  red flag counts only with confidence ≥ 0.6
               R2  risk-off → FLAT when close < SMA200 and < SMA20,
                   confirmed by WTI < its SMA200 or a red flag
               dip RSI14 ≤ 35 without red flag overrides risk-off
               R3  invalid/unverifiable inputs → NO_TRADE (position unchanged)
                     │
                     ▼
           6 execute at next open (100 % long or cash, 10 bp per side) and evaluate
```

- **Decisions:** BUY, SELL, HOLD or NO_TRADE. NO_TRADE leaves the position unchanged.
- **Design Period:** April–November 2026. This data was already inspected while building v1.
- **Test Period:** July 2024 – December 2025, about 78 weekly decisions. It was never inspected during design and was run once with frozen prompts.
- **Model:** `gpt-oss:120b` on the OE GenAI platform. Its knowledge cutoff is June 2024, before every decision date used.
- **v1 (first iteration):** the LLM chose the trades itself and a stop-loss limited each trade. It is kept for the record in `runs/v1/`: outputs, plus a patch of its final code relative to commit `0d679bf`. The report explains why it was replaced.

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env    # only needed for live LLM calls or fresh downloads
```

## Reproduce the results without an API key

Every LLM request and response is committed under `runs/llm_cache/`, keyed by a SHA-256 of the model, the messages and the schema. Replay mode answers every request from that cache and never calls the model:

```bash
glm-trading fetch                     # downloads Yahoo prices into data/cache/ (not committed, see below)
glm-trading run --period design --replay
glm-trading run --period test --replay
glm-trading evaluate --period test    # metrics, look-ahead audit, figure → runs/v2/test/
pytest                                # unit and end-to-end tests, no network needed
```

Replay needs the same price bars as the original run. If Yahoo later revises a historical bar, the affected prompt changes and replay stops with a cache-miss error instead of silently calling the model. The values the model actually saw are logged per decision in `runs/v2/<period>/decisions.jsonl` (`snapshot`).

## Run it live

```bash
glm-trading run --period design       # tune prompts and rules here
glm-trading freeze                    # hash the prompts into runs/v2/prompts.lock.json
glm-trading run --period test         # refuses to run if the prompts changed after freezing
glm-trading evaluate --period test
```

## Layout

| Path | Contents |
|---|---|
| `src/glm_trading/config.py` | Every fixed parameter: periods, thresholds, costs, model |
| `src/glm_trading/prices.py`, `edgar.py` | Ingestion, validation, Availability Time, Decision Dates |
| `src/glm_trading/indicators.py` | RSI, SMA, ATR and oil features, computed as of the Decision Date |
| `src/glm_trading/prompts/*.md` | The exact prompts (versioned, frozen before the Test Period) |
| `src/glm_trading/evidence.py`, `pipeline.py` | Evidence extraction, quote verification, fundamental check; the weekly loop |
| `src/glm_trading/risk.py`, `backtest.py` | Decision rules (default long, R1, R2, dip, R3); simulator with costs, buy-and-hold |
| `src/glm_trading/evaluate.py` | Metrics, look-ahead audit, figures |
| `data/edgar/` | Filing index and extracted filing text (SEC, public domain) |
| `runs/v2/<period>/` | Decision log, trades, equity curves, LLM call log, summary (v1 runs in `runs/v1/`) |
| `runs/llm_cache/`, `runs/v2/evidence/` | Every model request and response; per-filing extracted facts |
| `tests/` | Unit tests and an end-to-end test with a fake LLM |

## Data provenance and licensing

- **SEC EDGAR** filings are public domain and are committed.
  - Requests send the `SEC_USER_AGENT` from `.env`.
  - SEC policy asks for a real contact address there.
- **Yahoo Finance** prices (via `yfinance`) are for personal use, so they are **not** committed.
  - `glm-trading fetch` re-downloads them into `data/cache/`.
  - The data window is fixed in `config.py`: 2025-10-01 to 2026-11-30.
- **Secrets:** no API key is stored in the repository. `.env` is git-ignored.
