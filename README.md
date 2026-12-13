# glm-trading

An LLM-assisted, weekly decision workflow for a single stock. It combines SEC filings, technical indicators, explicit risk rules and an LLM that reads verified filing facts. It was built for the final project of *Generative Language Models in Stock Trading* (Óbuda University, MSc Business Informatics, Pathway C).

The current version is **workflow v3 on Coca-Cola Consolidated (Nasdaq: COKE)**. Versions v1 and v2 (Occidental Petroleum, OXY) are kept below and in `runs/` for the record. The PDF report, [`report/report.pdf`](report/report.pdf), still describes v2. Domain terms are in [`GLOSSARY.md`](GLOSSARY.md), and design decisions in [`docs/adr/`](docs/adr/).

## Workflow v3 (COKE): result

The rules and prompts were frozen and committed before the Test Period was run once. The look-ahead audit found no violations, and all LLM answers were valid.

| Run | Weeks | Return | Max drawdown | Sharpe | Volatility | Avg. exposure |
|---|---|---|---|---|---|---|
| **Test, Jul 2024 – Dec 2025: v3 as frozen** | 78 | **+20.7%** | −19.6% | 0.73 | 20% | 60% |
| Test: ablation without the LLM veto | 78 | +27.6% | −17.0% | 0.91 | 20% | 65% |
| Test: buy-and-hold | | +36.4% | −27.5% | 0.83 | 31% | 100% |
| Design, Apr – Nov 2026: v3 | 34 | +6.3% | −11.5% | 0.56 | 20% | 47% |
| Design: buy-and-hold | | +11.0% | −24.1% | 0.60 | 40% | 100% |

- **v3 is profitable on unseen data, with lower risk than buy-and-hold.** It made +20.7% (+13.4% a year) with two-thirds of the volatility and a smaller drawdown. It earned less than buy-and-hold's +36.4% because it held on average 60% of capital in a rising stock.
- **The volatility rule is what works.** Without the LLM veto it beat buy-and-hold on risk-adjusted terms (Sharpe 0.91 vs 0.83). This matches the 2000 – June 2024 research on COKE and 11 staples peers.
- **The LLM veto hurt on the test.** It fired 6 times, and 5 were followed by a rising week. It read capital-structure events as bad news: new debt, a lower total dividend payout after a special dividend, and a debt-financed $2.4 billion share buyback. This is reported as found, not tuned away: changing the rules after seeing the test would be data snooping.

### v3 rules (code, `src/glm_trading/risk.py`)

- **R2 volatility cap:** exposure = min(100%, 20% / realised 60-day volatility), rebalanced weekly when the target moves more than 10 points.
- **R1 fundamental veto:** exposure 0% when the LLM raises a red flag with confidence ≥ 0.6 that cites a verified filing fact accepted in the past 7 days.
- **R3 data veto:** NO_TRADE (exposure unchanged) when prices are stale or invalid, or the LLM output fails validation.

Why these rules: `research/rules_research.py` and `research/signal_importance.py` test candidates on 2000 – June 2024 price history, before the model's knowledge cutoff and the Test Period. Trend timing lost to buy-and-hold on staples; volatility sizing improved Sharpe and drawdown. See [the v3 ADR](docs/adr/20261213-2300-v3-coke-volatility-sizing-llm-veto.md), which also discloses one look at COKE's buy-and-hold figures for the test window before the rules were chosen.

### Reproduce v3 without an API key

```bash
glm-trading fetch                                   # Yahoo prices into data/cache/ (not committed)
glm-trading run --period design --replay
glm-trading run --period test --replay
glm-trading run --period test --replay --no-llm-veto   # ablation
glm-trading evaluate --period test                  # metrics, look-ahead audit, figure -> runs/v3/test/
python research/rules_research.py                   # needs research/cache/ (see the script's docstring)
```

## Workflows v1 and v2 (OXY)

This section and the ones below describe v2, the version in the PDF report. The current code is v3, so v2's replay commands need v2's code: run them after `git checkout 49a16c0`.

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
