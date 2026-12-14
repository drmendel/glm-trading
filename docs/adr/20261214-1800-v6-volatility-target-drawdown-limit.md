# Workflow v6: a 5 % volatility target for a 5–10 % drawdown limit; v5 failed its holdout

- Status: accepted
- Date: 2026-12-14
- Supersedes in part: [20261214-1200](20261214-1200-v5-market-volatility-sizing-nine-stock-holdout.md). Only rule R2 changes; evidence, prompts, R1, R3, costs and financing are v5's.

## Context

While the v5 holdout was running, the user added a goal: a maximum drawdown of about 5–10 %. No v5 holdout result had been read. Buy-and-hold on a single staples stock falls 20–50 % in bad years, so a 10 % limit requires much less stock most of the time.

## Decision

1. Candidates and the selection rule were written into `research/v5_protocol.md` (round 3) and committed **before** any holdout result was read: Grossman & Zhou (1993) drawdown control with 5 % and 10 % floors, with and without a decaying peak, and fixed volatility targets of 5 % and 8 %.
2. On 2003 – June 2024 (12 staples, 3-year blocks) the **5 % volatility target**, exposure = min(100 %, 5 % / the stock's 60-day volatility), kept the drawdown within 10 % in 86 % of blocks (buy-and-hold 1 %), with the best Sharpe ratio (0.74 vs 0.55) and about half of buy-and-hold's return (4.1 % vs 8.9 % a year). Strict floors got stuck in cash; decaying floors did not limit drawdown.
3. v6 is frozen and committed (`bad6699`) before the holdout verdict; it reuses v5's LLM answers unchanged, so v5 and v6 differ only in R2.

## Result

On the nine unseen staples (July 2024 – December 2025):

- **v5 failed** all three of its tests: mean return +4.3 % vs +4.8 % for buy-and-hold, mean Sharpe 0.07 vs 0.09, higher return on 3 of 9. Calm markets made it borrow (about 120 % exposure) while six of the nine stocks fell and borrowing cost 5–6 % a year.
- **v6 passed:** max drawdown within 10 % on 9 of 9 (worst −9.6 %, mean −5.6 % vs −25.9 %), mean Calmar 1.03 vs 0.26, and also a higher mean return (+6.1 % vs +4.8 %, 6 of 9).

## Consequences

- v6 is the final workflow and the default (`--workflow v6`); v5 stays reproducible with `--workflow v5`.
- v6 lags buy-and-hold badly in strong rises (WMT +20.7 % vs +61.7 %; COKE +9.9 % vs +36.4 %). Its return advantage in this window comes from falling staples and 4–5 % T-bill yields, and would be smaller with low rates.
- Two workflows were judged on the same holdout. v6 was fixed before any holdout result was read, but the chance that one of two passes by luck is higher than for one.
