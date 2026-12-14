# Workflow v5: size by the market's calm, mend the LLM's empty fields, judge on nine unseen stocks

- Status: accepted
- Date: 2026-12-14
- Supersedes in part: [20261214-0100](20261214-0100-v4-volatility-management-four-state-veto-holdout.md). Evidence rules, R1, R3, costs, financing and the weekly cadence are unchanged.

## Context

v4 beat buy-and-hold on COKE and KO but lost on PEP, a stock that fell steadily at low volatility: its own calm kept v4 near 150 % exposure on the way down. Two stocks are also too few to judge a workflow. The v4 LLM additionally made two kinds of mistake on development data:

- 9 NO_TRADE weeks: on weeks with nothing new it left `event_type` empty or sent `evidence_ids` as a string.
- On KO it treated a $760 million impairment *repeated* in later filings as new, three times.

## Decision

1. **Candidates from the literature, chosen by a rule written down first** (`research/v5_protocol.md`, committed before any result): downside volatility (Wang & Yan 2021), leverage only in uptrends (Gayed & Bilello 2016), 12-month momentum (Moskowitz, Ooi & Pedersen 2012), short-term reversal (Lehmann 1990), and volatility-family variants (Moreira & Muir 2017; RiskMetrics). Selection on 2003 – June 2024 prices of 12 staples: higher median return and Sharpe than buy-and-hold, return better in at least 55 % of 3-year blocks, then the highest median Sharpe; round-2 rules also had to beat v4's rule by 0.01 Sharpe.
2. **R2 becomes the market volatility rule:** exposure = min(150 %, SPY 3-year volatility / SPY 60-day volatility). It won with median CAGR 10.4 % vs 8.9 % for buy-and-hold, Sharpe 0.596 vs 0.547, and a better return in 68 % of the 3-year blocks. Trend, momentum and downside-volatility rules were worse than buy-and-hold on staples.
3. **LLM fixes:** an explicit `"none"` event type and empty evidence list for NOT_RELEVANT, with a code repair limited to those two fields on NOT_RELEVANT answers; and a prompt rule that a figure repeated from an earlier period is not NEW.
4. **Holdout:** nine staples (PG, CL, KMB, GIS, HSY, MO, MNST, WMT, COST), July 2024 – December 2025, never downloaded after June 2024 before the freeze. Success means a higher mean return, a mean Sharpe at least as high, and a higher return on at least 5 of the 9.

## Why the market's volatility and not the stock's

A stock's own calm says little about its next weeks when it is drifting down on company news (PEP). Market volatility predicts the risk that hits all stocks together, which is what Moreira & Muir's original result is about, and staples fall in market crashes too. The rule cuts exposure in market stress (2008, 2020, April 2025) and leverages in calm markets.

## Consequences

- Every stock gets the same base exposure in a given week; the stock-specific part is now the LLM veto only.
- The rule is levered in calm markets: in a calm decline of one stock it loses more than buy-and-hold.
- COKE, KO and PEP are development data from now on; only the nine-stock holdout counts as evidence for v5.
