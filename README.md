# glm-trading

An LLM-assisted, weekly decision workflow for a single stock. It combines SEC filings, technical indicators, explicit risk rules and an LLM that reads verified filing facts. It was built for the final project of *Generative Language Models in Stock Trading* (Óbuda University, MSc Business Informatics, Pathway C).

The current version is **workflow v8**: buy Coca-Cola Consolidated (Nasdaq: **COKE**) when the news in its filings is bad, sell after two good-news weeks in a row. The specification is [`docs/WORKFLOW.md`](docs/WORKFLOW.md), the terms are in [`GLOSSARY.md`](GLOSSARY.md) and the design decisions in [`docs/adr/`](docs/adr/). The project report is [`report/report.pdf`](report/report.pdf).

## Result

| COKE, Jul 2024 – Dec 2025 (78 weeks) | News rule (v8) | Trend rule (v7) | Buy-and-hold |
|---|---|---|---|
| Total return | **+7.4 %** | +6.2 % | +38.9 % |
| Annualised volatility | 16.1 % | 6.9 % | 30.9 % |
| Sharpe ratio (above the T-bill yield) | 0.11 | 0.00 | 0.73 |
| Maximum drawdown | −11.7 % | −9.2 % | −27.2 % |
| Orders / costs | 4 / $45 | 17 / $44 | 2 / $24 |

| Same rule, same period | COKE | KO | PEP | KDP | Mean |
|---|---|---|---|---|---|
| News rule | +7.4 % | +8.9 % | +6.6 % | +4.9 % | +7.0 % |
| Buy-and-hold | +38.9 % | +13.0 % | −8.0 % | −10.9 % | +8.2 % |

- **About the same as T-bills**, which returned +6.6 % over these weeks.
- **Few signals:** 6 positions on four stocks; the price rose during 3 of them.
- **Not robust:** other readings of the rule give −5 % to +31 % on COKE (`research/news_rule_variants.py`).
- **Not a blind test:** the rule was written after v7 had been run on COKE over the same period.

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env    # only needed for live LLM calls or fresh SEC downloads
```

## Reproduce without an API key

```bash
glm-trading fetch                                  # Yahoo prices and dividends, SEC filings
glm-trading run --period test --replay             # news rule (v8), answered from runs/llm_cache/; --ticker KO, PEP, KDP too
glm-trading evaluate --period test                 # metrics and look-ahead audit -> runs/v8/COKE/test/summary.json
glm-trading --strategy trend run --period test --replay    # trend rule (v7); add --no-llm for price rules only
glm-trading --strategy trend evaluate --period test
python research/news_rule_variants.py              # other readings of the news rule (about 1.5 minutes)
pytest                                             # no network needed
python report/build_report.py                      # rebuilds report/report.pdf (needs TeX with latexmk)
```

Every LLM request and response is stored under `runs/llm_cache/`, keyed by a SHA-256 of model, messages and schema. Replay stops with a cache-miss error instead of calling the model, for example if Yahoo later revises a price bar the model was shown.

## Prompt development

```bash
glm-trading --ticker KO fetch                      # also PEP and KDP
glm-trading --strategy trend --ticker KO run --period dev           # also PEP and KDP; July 2023 - June 2024
glm-trading freeze                                 # hashes the prompts into runs/v7/prompts.lock.json
glm-trading run --period test                      # refuses to run if a prompt changed after the freeze
```

The `dev` period lies inside the model's training data, so it runs only on KO, PEP and KDP and its returns are not reported.

## Layout

| Path | Contents |
|---|---|
| `src/glm_trading/config.py` | Every fixed parameter: periods, thresholds, costs, model |
| `src/glm_trading/prices.py`, `edgar.py` | Ingestion, validation, availability time, decision dates |
| `src/glm_trading/indicators.py` | EMA, RSI, ATR, 22-day high and the LLM's market context |
| `src/glm_trading/prompts/*.md` | The exact prompts |
| `src/glm_trading/evidence.py`, `pipeline.py` | Fact extraction, quote verification, weekly LLM check, the weekly loop |
| `src/glm_trading/risk.py`, `backtest.py` | Both rule sets; simulator with costs, interest and dividends |
| `src/glm_trading/evaluate.py` | Metrics, LLM-layer measures, look-ahead audit |
| `data/edgar/` | Filing index and extracted filing text (SEC, public domain) |
| `runs/v8/` (news), `runs/v7/` (trend): `<ticker>/<period>/` | Decision log, trades, equity curve, LLM call log, summary |
| `<ticker>/evidence/` in the same folders | Extracted facts per filing, rejected ones included |
| `report/` | LaTeX source, figures and the builder that computes every number |
| `tests/` | Unit tests and an end-to-end test with a scripted LLM |

## Data provenance and licensing

- **SEC EDGAR** filings are public domain and committed. Requests send the `SEC_USER_AGENT` from `.env`; SEC policy asks for a real contact address there.
- **Yahoo Finance** prices and dividends (via `yfinance`) are for personal use and **not** committed; `glm-trading fetch` downloads them into `data/cache/`.
- **Secrets:** no API key is stored in the repository. `.env` is git-ignored.

# Earlier versions

The sections below are kept for the record. v1–v6 code is no longer in the tree: run v6 and v5 commands after `git checkout b74f080`, the others at the commit their section names. Their outputs stay in `runs/v1/` – `runs/v6/`, and the v6 report is at `git show b74f080:report/report.pdf`.

## Workflow v6 (superseded): result

Goal: a better risk-adjusted return than buy-and-hold with a maximum drawdown of about 5–10 %. **Rule:** hold min(100 %, 5 % / the stock's 60-day volatility) of capital in the stock and the rest in T-bills; an LLM reads the company's new SEC filings every week and can veto the stock for a week after a severe negative surprise; bad inputs give NO_TRADE. Rules, candidates and success tests were written down and committed before the holdout was run ([`research/v5_protocol.md`](research/v5_protocol.md)).

| Nine unseen staples, Jul 2024 – Dec 2025 | **v6** | v5 | Buy-and-hold |
|---|---|---|---|
| Mean return | **+6.1 %** | +4.3 % | +4.8 % |
| Higher return than buy-and-hold | **6 of 9** | 3 of 9 | |
| Mean Sharpe ratio | **0.69** | 0.07 | 0.09 |
| Mean / worst max drawdown | **−5.6 % / −9.6 %** | −33.0 % / −46.5 % | −25.9 % / −39.5 % |
| Average exposure | 25 % | 120 % | 100 % |

- **v6 passed its pre-registered test** (drawdown within 10 % on 9 of 9, Calmar ratio 1.03 vs 0.26) and also beat buy-and-hold's mean return in this window, when six of the nine stocks fell.
- **It lags in strong rises:** WMT +20.7 % vs +61.7 %, MNST +18.6 % vs +51.7 %, COKE +9.9 % vs +36.4 %. Over 2003 – June 2024 it earned about half of buy-and-hold's return (4.1 % vs 8.9 % a year) with a far smaller drawdown (−11 % vs −43 %, 2008 included).
- **v5 failed its test.** Sizing by the market's calm, up to 150 %, was the best of 14 candidate rules on 2003 – June 2024 but borrowed into falling staples in 2024–25.
- **The LLM veto is neutral on returns:** 702 weekly checks on the holdout, 7 vetoes (mostly guidance cuts), 4 of them before a falling week; no invalid answers.

Every number, rule and prompt is in `docs/WORKFLOW.md` at commit `b74f080`; the decisions behind them are in [`docs/adr/`](docs/adr/).

```bash
glm-trading --ticker PG fetch                         # prices, T-bill yield, SEC filings
glm-trading --ticker PG run --period test --replay    # replays the frozen run from runs/llm_cache/ (workflow v6)
glm-trading --ticker PG run --period test --replay --no-llm-veto
glm-trading --ticker PG evaluate --period test        # -> runs/v6/PG/test/summary.json
glm-trading --workflow v5 --ticker PG evaluate --period test
python research/holdout_verdict.py v6                 # the pre-registered holdout tests (also v5)
python research/v5_research.py                        # the 14 candidate rules on 2003 - June 2024
python research/v6_research.py                        # the drawdown-limit candidates
```

## Workflow v4 (superseded): result

v4's code is commit `c965d98`; run its commands below after `git checkout c965d98`.

Rules and prompts were frozen and committed (`325d4e0`) before any Test Period run. The LLM (knowledge cutoff June 2024) is never run on earlier dates, and a probe shows it does not know COKE's prices or 2025 events. The look-ahead audit is clean in every run.

| Run, Jul 2024 – Dec 2025 | v4 | v4 without LLM veto | Buy-and-hold | Sharpe v4 / B&H | Max drawdown v4 / B&H |
|---|---|---|---|---|---|
| **KO (holdout, never inspected)** | **+11.9 %** | +8.3 % | +9.4 % | 0.54 / 0.45 | −19.5 % / −16.7 % |
| **PEP (holdout, never inspected)** | **−14.5 %** | −14.7 % | −12.7 % | −0.49 / −0.34 | −27.9 % / −28.6 % |
| COKE (window seen with v3) | **+42.4 %** | +42.4 % | +36.4 % | 0.83 / 0.83 | −30.3 % / −27.5 % |
| COKE design, Apr – Nov 2026 | +10.3 % | +10.3 % | +11.0 % | 0.60 / 0.60 | −21.1 % / −24.1 % |

- **v4 beat buy-and-hold on COKE (+6 points) and on KO (+2.5 points), and lost on PEP (−1.8 points)**, a stock that fell steadily at low volatility. Three stocks over 18 months do not prove a reliable edge; the next honest test is forward, on weeks after November 2026.
- **The volatility rule** holds about the stock's own risk: min(150 %, 3-year volatility / 60-day volatility), with T-bill interest on cash and T-bill + 1 % on borrowing. It was chosen on 2000 – June 2024 prices of 12 staples stocks, without the LLM.
- **The LLM veto** answers YES / NO / UNCERTAIN / NOT_RELEVANT on filings from the last 7 days and vetoes only severe events. It added 3.6 points on KO (BodyArmor impairment) and 0.2 on PEP (guidance cut), and stayed silent on COKE.
- **Known defect:** 9 weeks across the runs ended in NO_TRADE because the model left a required field empty; documented, not patched after the test (docs/WORKFLOW.md, section 10.3).

```bash
glm-trading --ticker KO fetch                         # prices, T-bill yield, filings (repeat for COKE, PEP)
glm-trading --ticker KO run --period test --replay    # replays the frozen run from runs/llm_cache/
glm-trading --ticker KO run --period test --replay --no-llm-veto
glm-trading --ticker KO evaluate --period test        # -> runs/v4/KO/test/summary.json
python research/leverage_research.py                  # the sizing evidence (needs research/cache/)
python research/memorization_probe.py                 # live: does the model know the Test Period?
```

## Workflow v3 (COKE, superseded): result

v3's code is commit `3bcf251`; run its commands below after `git checkout 3bcf251`.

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

This section and the ones below describe v2, the version in the earlier PDF report (`git show 2fd4eb3:report/report.pdf`). Run v2's commands after `git checkout 49a16c0`.

Neither version beat buy-and-hold on its frozen test. The look-ahead audit found no violations in either.

| Version | Frozen test window | Weeks | Workflow | Buy-and-hold | Max drawdown (workflow / B&H) | Invested | Round trips |
|---|---|---|---|---|---|---|---|
| v1 | July–November 2026 | 21 | **+0.4%** | **+12.1%** | −14.5% / −17.9% | 68% | — |
| v2 | July 2024 – December 2025, never inspected during design | 78 | **−37.8%** | **−29.5%** | −42.2% / −43.3% | 59% | 18 |

- **v1 failed because it was too timid in a rising market.** Its positions matched a plain moving-average rule in all 19 clear-trend weeks, although 19 of 21 rationales cited filing facts.
- **v2 failed because it whipsawed in a falling market.** Its fast re-entry and dip-buying rules kept buying back into a persistent downtrend.

The earlier v2 report explains both results and why they are honest results rather than something to tune away.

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
- **v1 (first iteration):** the LLM chose the trades itself and a stop-loss limited each trade. It is kept for the record in `runs/v1/`: outputs, plus a patch of its final code relative to commit `0d679bf`. The earlier v2 report explains why it was replaced.

