# Workflow v3: Coca-Cola Consolidated (COKE), always invested, sized by volatility, the LLM vetoes

- Status: accepted
- Date: 2026-12-13
- Supersedes in part: [20261201-0100](20261201-0100-default-long-rule-timing-llm-red-flag.md). The evidence rules, the LLM fundamental check, R1's confidence threshold, R3 and the weekly cadence still apply. The stock, the timing rules and the position size are replaced.

## Context

Workflow v2 lost to buy-and-hold on its frozen OXY test (−37.8% vs −29.5%) because its trend exits and dip re-entries whipsawed in a falling market. v1 lost (+0.4% vs +12.1%) because it sat out a rising one. Both were long/flat: 100% in or all cash.

v3 first moved to Ford, then to **COKE** at the user's request. Before choosing rules, every candidate was tested price-only on **2000 – June 2024** (before the model's knowledge cutoff and before the Test Period) for COKE and 11 consumer-staples peers (KO, PEP, MNST, PG, CL, KMB, GIS, HSY, MO, WMT, COST), in full and in non-overlapping 3-year blocks (`research/rules_research.py`, `research/signal_importance.py`). The course frames this as walk-forward robustness across regimes, with the warning that "repeated selection until a lucky result appears" is overfitting.

Findings:
- **Trend timing loses on staples.** SMA200 rules, EMA crossovers, 12-1 momentum and the coded v3 rule all had a lower Sharpe than buy-and-hold on COKE (v3 rule 0.48 vs 0.59) and across the 12 stocks (median 0.38 vs 0.53). The v3 rule beat buy-and-hold's Sharpe in 12% of blocks.
- **At a one-week horizon staples mean-revert.** Bollinger z, RSI(14), distance from SMA200 and 3-month momentum all have a negative rank IC with next week's return (about −0.06, the same sign on 11–12 of 12 stocks). For COKE the effect is weaker (about −0.04), and a mean-reversion tilt *lowered* COKE's Sharpe (0.46 vs 0.59). So it is not used.
- **Volatility is predictable.** 20-day realised volatility predicts next month's with IC +0.50 (COKE +0.40). Volatility targeting (exposure = min(1, target / 60-day volatility)) is the only rule that improved on buy-and-hold for COKE (Sharpe 0.62 vs 0.59, max drawdown −43% vs −52%, CAGR 12.0% vs 15.0%) and across peers (median Sharpe 0.55 vs 0.53). It had a smaller drawdown in 95% of blocks, and it was profitable in 86% of blocks, the same as buy-and-hold. The 15%, 20% and 25% targets all work (a plateau), so the middle value was taken, not the best one.

## Decision

1. **Stock:** COKE (Nasdaq, CIK 317540). The market series stays SPY and is shown to the LLM as context.
2. **R2 volatility cap:** exposure target = min(100%, 20% / realised 60-day volatility of daily close returns). Orders are placed only when the target is more than 10 points from the current exposure, or to enter or leave the stock entirely. Each order costs 10 bp of the traded value.
3. **R1 fundamental veto:** a confident LLM red flag (material negative development, citing a verified filing fact, confidence ≥ 0.6) sets the exposure to 0% for as long as it stands.
4. **R3 data veto:** unchanged. Untrustworthy inputs mean NO_TRADE, exposure unchanged.
5. **No trend exits, no dip-buying, no stop-loss.**
6. **Periods:** unchanged. Design Period April–November 2026; Test Period July 2024 – December 2025, run once with frozen prompts and rules.

## Disclosure

While switching to COKE on 2026-12-13, COKE's buy-and-hold return and drawdown over the Test Period window (+38.1%, −27.5%) and its quarterly returns were printed once, before the rules were chosen. No rule was evaluated on that window, and the research bench stops at 2024-06-28. The figures are disclosed because they were seen.

## Consequences

- The workflow is always partly invested, so it captures most of a rising market. The expected gain is risk-adjusted: lower volatility and drawdown for somewhat lower return. It is not built to beat buy-and-hold's raw return on a strongly rising stock.
- The LLM's influence is a veto. Whether it helps is measured by ablation: the same run with R1 disabled.
- The backtest now supports fractional exposure. Decisions keep the course's four labels: BUY raises exposure, SELL cuts it.
