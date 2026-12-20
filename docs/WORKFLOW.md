# How the workflow works (v8 and v7)

Two rule sets share the same data, prompts, checks and simulator. **v8, the news rule, is the default**; v7, the trend rule, is its comparison (`--strategy trend`). Every fixed value is in `src/glm_trading/config.py`, the terms are in [`GLOSSARY.md`](../GLOSSARY.md), the reasons in the [v8](adr/20261220-1200-v8-contrarian-news-rules.md) and [v7](adr/20261219-1300-v7-coke-trend-atr-rules-peer-prompts.md) ADRs.

## v8: buy on bad news, sell after two good-news weeks

A week's **news tone** is the majority of its NEW, non-REPEAT facts, as stage A labelled them: more negative than positive is bad, the reverse is good, otherwise there is none. Rules are checked in this order (`risk.decide_on_news`):

| # | Rule | Condition | Action |
|---|---|---|---|
| R4 | NO_TRADE | unusable stock prices or LLM answer, as R6 of v7 | no order |
| R3 | Severe threat | YES, confidence ≥ 0.6, citing a NEW, non-REPEAT fact | hold no stock |
| R1 | Buy | bad-news week | 100 % of equity in the stock |
| R2 | Sell | two good-news weeks since the last bad one; weeks without a tone are skipped | 0 % |
| – | | otherwise | HOLD |

Differences from v7: stage B is asked only in weeks with a NEW, non-REPEAT fact; price indicators are context for stage B and trigger nothing; there is no price stop; and after the COKE test the rule was run on KO, PEP and KDP over the same period. The account starts in T-bills.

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

Limitations beyond those of v7 below: the tone counts facts and ignores their size, so a routine refinancing made December 2025 a bad-news week; and filings are too rare for many signals.

# v7: the trend rule

The sections below are the complete v7 specification; sections 2 to 4 and 6 also hold for v8.

## 1. Scope

| Item | Choice |
|---|---|
| Asset | Coca-Cola Consolidated, Inc. (Nasdaq: **COKE**, SEC CIK 317540): a liquid US soda bottler with SEC filings and a low dividend yield |
| Purpose | A repeatable, auditable weekly decision on how much capital to hold in the stock, compared with buy-and-hold on risk and return |
| Decision time | 16:00 New York on the last trading day of the week |
| Horizon | One week: executed at the next open, reviewed at the next decision |
| Outputs | BUY, SELL, HOLD or NO_TRADE with a target exposure, the rules that fired, the reasons and the cited evidence |
| Position | 0 % to 100 % of equity, the rest in T-bills; never short, never borrowed |
| Development | Prompts only: KO, PEP, KDP, July 2023 – June 2024 |
| Test | COKE, July 2024 – December 2025, 78 weekly decisions, run once |
| Model | `gpt-oss:120b` on the OE GenAI platform, temperature 0, JSON-schema output; knowledge cutoff June 2024 |

## 2. Data

| Source | Content | Known from |
|---|---|---|
| Yahoo Finance: stock and SPY | Daily OHLC and volume, split-adjusted, not dividend-adjusted | that day's 16:00 close |
| Yahoo Finance: dividends | Cash dividend per share, split-adjusted | credited on the ex-dividend date; never an input to a decision |
| Yahoo Finance: ^IRX | 13-week T-bill yield | that day's close |
| SEC EDGAR | 8-K and 8-K/A with Exhibit 99 press releases; the MD&A section of 10-Q and 10-K; up to 60,000 characters | `acceptanceDateTime`, to the second |

The SEC record must match the configured CIK, ticker and registrant name. News, transcripts and analyst estimates are not collected: their publication time cannot be verified to the second for free, and their licences do not allow redistribution.

## 3. Point-in-time rules

- A filing is visible if it was accepted at or before the cut-off and at most 100 days earlier. One accepted on Friday at 16:15 appears a week later.
- It is **NEW** if accepted after the previous decision's cut-off, so each filing is NEW for exactly one decision, holiday weeks included.
- A NEW fact is marked **REPEAT** when all its dollar amounts already appeared in one fact of a filing the previous decision could see.
- Price bars are dated on or before the decision date. Orders fill at the next trading day's open.
- `evaluate.lookahead_audit` re-checks every logged decision against these rules.
- Outside development periods the code refuses decision dates on or before 30 June 2024, the model's knowledge cutoff. `research/memorization_probe.py` confirms that the model does not know COKE's later prices or its 2025 stock split.

## 4. Pipeline

| Step | Input → output | By |
|---|---|---|
| 1 Data | Prices, dividends, filings → validated, point-in-time records | code |
| 2 Signals | Daily bars → EMA, RSI, ATR, 22-day high, market context | code |
| 2 Signals | Filing text → at most 8 facts with verbatim quotes | **LLM, stage A** |
| 3 Risk | Each quote searched in the filing; NEW and REPEAT marks | code |
| 4 Synthesis | Verified facts + market context → assessment, confidence, cited ids | **LLM, stage B** |
| 5 Decision | Indicators + assessment → rules R1–R6 → BUY, SELL, HOLD, NO_TRADE | code |
| 6 Eval | Next open, costs, dividends, benchmark, audit | code |

### LLM stages

The prompts are the files in `src/glm_trading/prompts/`, frozen by SHA-256 in `runs/v7/prompts.lock.json`; `--period test` refuses to run if one has changed.

- Every answer must match a JSON schema (`schemas.py`). An invalid one gets one corrective retry, then the stage fails and R6 handles it.
- **Stage A** (one call per filing; a second one if not a single quote was found): code discards a fact whose quote is not found in the filing text; only case, whitespace, Unicode form and typographic quotes and dashes are normalised, and a quote needs at least 12 characters. Facts are cited as `<accession>:<id>`.
- **Stage B** (one call per week with visible facts): YES (severe negative surprise), NO, UNCERTAIN or NOT_RELEVANT, with an event type and a confidence. Code checks ticker, date and every cited id.
- `schemas.repair_fundamental` fills an empty event type or evidence list on NOT_RELEVANT answers, where neither can change a decision.
- Every request and response is cached by content hash in `runs/llm_cache/`, so a run can be replayed without the API.

Context lines for the LLM: trend (EMA 50/200), 1-month return, RSI(14), MACD histogram, distance from the 52-week high, relative volume and SPY against its 200-day average. They can be cited but never support a YES alone. They are ratios, not price levels, because a split-adjusted level would reveal a later stock split.

## 5. Decision rules (`risk.py`)

The parameters are our own chosen defaults, not tuned on any result.

| # | Rule | Condition | Action |
|---|---|---|---|
| R1 | Trend gate | EMA(50) > EMA(200) | otherwise target 0 % |
| R2 | Overbought gate | RSI(14) > 70 | no new entry from 0 %; an existing position stays under R3 |
| R3 | ATR sizing | always | exposure = min(100 %, 2 % ÷ (3 × ATR(22) ÷ close)); rest in T-bills |
| R4 | Chandelier stop | close < 22-day high − 3 × ATR(22) | target 0 %; checked weekly without memory, so the position returns once the close is back above the line and the other gates pass |
| R5 | LLM event veto | YES, confidence ≥ 0.6, citing a NEW, non-REPEAT filing fact | target 0 % for the week |
| R6 | NO_TRADE gate | stale (> 3 days) or invalid prices, undefined indicators, no valid LLM answer after the retry, wrong ticker or date, unknown or late evidence, a YES without a filing fact, a NEW filing that could not be read (no valid extraction or no verifiable quote), or UNCERTAIN while a NEW, non-REPEAT fact is visible | no order, exposure unchanged |
| – | Order band | target within 10 points of the current exposure | HOLD; entering or leaving the stock is always executed |

**R6 and exits.** If only the LLM's input is unusable, an exit by R1 or R4 still goes through. If the stock's prices are unusable, nothing does.

**Example.** Close $100, ATR $2.50: the stop distance is 7.5 %, so exposure is 2 % ÷ 7.5 % = 27 %. A fall to the stop then costs about 2 % of equity, ignoring gaps. With a 22-day high of $106 the stop is at $98.50.

The ATR uses Wilder's smoothing, the stop the highest intraday high, EMAs α = 2 ÷ (n + 1).

## 6. Simulation (`backtest.py`)

- $10,000 at the start; fills at the next open; 10 basis points of every traded dollar.
- Cash earns the 13-week T-bill yield overnight. Dividends are credited in cash on the ex-date to shares held over the previous night and are not reinvested automatically.
- Buy-and-hold is the same simulator: all capital in at the first execution open, out at the last open, with the same costs, dividends and interest.

| Metric | Definition |
|---|---|
| Total return, CAGR | from the initial $10,000 |
| Volatility, Sharpe | daily returns × √252; Sharpe on returns above the T-bill yield |
| Maximum drawdown | largest fall from a previous peak, initial capital included |
| Hit rate | share of weeks in which the stock rose, among weeks it was held |
| Turnover | dollars traded per year ÷ mean equity |
| Costs | transaction costs in dollars |

The LLM is evaluated separately (`summary.json`, `llm_layer`): share of facts whose quote was found, share of valid answers, abstentions, vetoes with the following week's price change, latency and tokens.

## 7. Results

| COKE, Jul 2024 – Dec 2025 (78 weeks) | Rules only | Full workflow | Buy-and-hold |
|---|---|---|---|
| Total return | +6.2 % | **+6.2 %** | +38.9 % |
| Annualised volatility | 6.9 % | 6.9 % | 30.9 % |
| Sharpe ratio (above the T-bill yield) | 0.00 | 0.00 | 0.73 |
| Maximum drawdown | −9.2 % | **−9.2 %** | −27.2 % |
| Orders / costs | 17 / $44 | 17 / $44 | 2 / $24 |

- **Less risk, much less return.** The workflow was in the stock in 44 of 78 weeks, with 16 % of equity on average; $537 of its $621 profit was T-bill interest.
- **The stop cost the most.** The Chandelier stop sold 7 times and the stock rose in each following week (+3.6 % on average).
- **The LLM changed no position.** 64 checks found no new fact, 14 answered NO, none YES. R6 fired once: the model cited a filing number that does not exist, while the workflow was out of the stock.
- **Reading quality:** 172 of 210 extracted facts had a quote found in the filing; the rest were discarded. The look-ahead audit found no violation.

## 8. Limitations

- One stock and one 18-month window; earlier versions had been run on COKE over it, so the test is not fully blind.
- No development or test week triggered the final prompts' veto, so its value is unknown.
- Extraction is sensitive to small prompt changes, and the quote check proves that a passage exists, not that it was understood.
- Only SEC filings are read. PEP's 10-Q text contains mostly cross-references, so development saw little of its results discussion; COKE's is complete up to the 60,000-character limit.
- Fills at the open for 10 basis points are optimistic for COKE; taxes are ignored; the stop is checked only weekly.
