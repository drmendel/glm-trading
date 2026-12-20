# Workflow v7: COKE only, trend and ATR rules, prompts developed on soda peers

- Status: accepted
- Date: 2026-12-19
- Supersedes: [20261214-1800](20261214-1800-v6-volatility-target-drawdown-limit.md) (rule set, evaluation design). Evidence extraction, quote verification, REPEAT marking and the four-state assessment stay.

## Context

The v6 report covered twelve stocks, two sizing rules and several protocol rounds, and was hard to follow. Its 5 % volatility target held about 12 % of COKE for 78 weeks with two orders, so the LLM and the rules hardly mattered. Its prompts had been developed partly on COKE over the same window it was tested on.

## Decision

1. **One test stock, COKE**: a liquid US soda bottler with SEC filings and a low dividend yield. High-yield stocks such as MO are excluded, because the full dividend goes to a fully invested benchmark.
2. **Prompts are developed on KO, PEP and KDP, July 2023 – June 2024**, judged by whether the answers are correct against the filings and not by returns, then frozen by hash. These dates lie inside the model's training data, so the knowledge-cutoff guard is lifted for `development` periods only, and those run only on the three development tickers.
3. **COKE is run once, July 2024 – December 2025** (78 weekly decisions), with no edit to prompts, rules or parameters afterwards.
4. **New rules**, renumbered in code, logs and report. The parameters are our own chosen defaults; they were not tuned.

   | Rule | Condition | Effect |
   |---|---|---|
   | R1 trend gate | EMA(50) > EMA(200) | otherwise 0 % |
   | R2 overbought gate | RSI(14) > 70 | no new entry; a position stays under R3 |
   | R3 ATR sizing | always | min(100 %, 2 % / (3 × ATR(22) / close)), rest in T-bills |
   | R4 Chandelier stop | close < 22-day high − 3 × ATR(22) | 0 %; stateless weekly check |
   | R5 LLM event veto | YES, confidence ≥ 0.6, NEW non-REPEAT filing fact | 0 % for the week |
   | R6 NO_TRADE gate | bad prices, unusable LLM answer, UNCERTAIN on a NEW filing | no order |

5. **An exit by R1 or R4 overrides R6** when only the LLM's input is unusable: a price stop must not depend on a language model answering correctly. Bad stock prices still block every order, because the exit itself would rest on them.
6. **Dividends** are credited in cash on the ex-date to both the workflow and buy-and-hold. Indicators and LLM inputs stay on unadjusted prices: back-adjusted prices carry later dividends into the past.
7. **NEW means accepted since the previous decision**, not within 7 days: with a holiday, two decisions can be 8 days apart and a filing could otherwise never be NEW. An unreadable NEW filing triggers R6 instead of being ignored.
8. **The ablation is "rules only"**: no filing is read and no model is called. Switching off only the veto, as before, would leave the LLM's effect through R6 in the baseline.
9. **Metrics**: returns start from the initial capital (earlier versions started from the first close and missed the entry cost). The Sharpe ratio uses returns above the T-bill yield, because a mostly uninvested portfolio would otherwise be credited for its interest.

## Consequences

- v1–v6 code is no longer in the tree; v6 is reproduced at commit `b74f080`. Their outputs stay in `runs/`.
- Earlier versions (v3–v6) had been run on COKE over this same window, so its price path was known when these rules were chosen. Frozen prompts and parameters prevent tuning on the result, not that prior knowledge. The report says so.
- With an ATR of 2–3 % of the price, R3 holds 22–33 %. The workflow is expected to trail buy-and-hold in a strong rise and to fall less.

## Result

COKE, run once after the freeze: +6.2 % against +38.9 % for buy-and-hold, Sharpe ratio above the T-bill yield 0.00 against 0.73, maximum drawdown −9.2 % against −27.2 %. The LLM raised no veto, so the rules-only run is identical. Nothing was changed after this result.
