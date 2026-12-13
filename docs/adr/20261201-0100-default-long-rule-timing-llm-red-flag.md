# Workflow v2: invested by default, rules decide timing, the LLM only raises fundamental red flags, tested on 2024–2025

- Status: accepted
- Date: 2026-12-01
- Supersedes in part: [20261130-2200](20261130-2200-post-cutoff-test-and-filings-only-evidence.md). The evidence rules (SEC acceptance times, 16:00 cut-off, lagged oil) still apply. The period definitions are replaced.

## Context

In workflow v1 the LLM chose BUY/SELL/HOLD/NO_TRADE itself, and a 2×ATR stop-loss limited each trade. On the frozen July–November 2026 test it returned +0.4% against +12.1% for buy-and-hold:
- It was invested only 68% of the time.
- Its positions matched a plain moving-average rule in 19 of 19 clear-trend weeks. Filing facts were cited but never changed a position.
- The stop sold into a dip.

The literature predicts each of these:
- Fast moving-average timing lags in rising markets (Zakamulin).
- LLM agents are "too cautious when risk is rewarded" (FINSABER, KDD 2026).
- Fixed stops lower expected return without momentum (Kaminski & Lo 2014).

The July–November 2026 window has now been inspected, so it can no longer serve as an honest test of a redesign.

## Decision

1. **Long by default.** The position is flat only in **Risk-off**: OXY closes below both SMA20 and SMA200, confirmed by WTI below its own SMA200 or by an LLM **Red Flag**.
2. **Fast re-entry.** Risk-off ends as soon as OXY closes back above SMA20 or the confirmation disappears. An **Oversold Dip** (RSI14 ≤ 35 without a Red Flag) overrides Risk-off.
3. **No stop-loss or profit target.**
4. **The LLM answers one narrow question** from verified filing facts: is there a material negative fundamental development? A Red Flag counts only with confidence ≥ 0.6 (R1). Evidence extraction and quote verification are unchanged.
5. **Periods.**
   - Design Period: all inspected 2026 data, April to November.
   - Test Period: 2024-07-01 to 2025-12-31, about 78 weekly decisions. It is after the model's June 2024 cutoff, and nobody inspected it before the rules and prompts were frozen. It is run once.
6. **Decision frequency stays weekly.** Daily decisions would multiply costs and LLM calls without new filing information.

## Consequences

- Time in market rises, and the workflow tracks buy-and-hold more closely in rising markets. The protection now comes from sustained, confirmed downtrends instead of short dips.
- The LLM's influence is narrower but measurable: the report counts how often a Red Flag changed a position.
- History must start in July 2023 to warm up the 200-day averages. Filing extraction covers 2024–2025, roughly 50 more extraction calls.
- v1 is kept for the record in `runs/v1/` (outputs, plus a patch of its final code relative to commit `0d679bf`).
