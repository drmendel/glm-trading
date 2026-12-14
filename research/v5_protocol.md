# v5 protocol, fixed before any v5 result was computed

Written 2026-12-14, after v4 lost to buy-and-hold on PEP. This file is committed before `research/v5_research.py` is run, so the selection rule and the holdout cannot be adjusted to the results.

## What is already seen, and may be used for development

- All prices from 2000 to June 2024 of COKE, KO, PEP, MNST, PG, CL, KMB, GIS, HSY, MO, WMT, COST (`research/cache/`).
- July 2024 – December 2025 of COKE, KO and PEP (v3 and v4 test runs), and COKE April – November 2026.

## Fresh holdout, not looked at before the frozen v5 run

July 2024 – December 2025 of the nine other staples in the research set: **PG, CL, KMB, GIS, HSY, MO, MNST, WMT, COST**. Their prices after June 2024 have never been downloaded for this project. Their earlier history was used for rule research, which is allowed: the holdout is separated in time.

Reserve holdout, only if v5 fails and a v6 is built: MDLZ, KDP, PM, CLX, CHD, SJM, KHC, CPB, HRL, MKC, CAG, TSN, KR, SYY.

## Candidate rules (literature)

All weekly, executed at the next open, 10 bp per side, cash at the T-bill rate, borrowing at T-bill + 1 %, exposure in [0, 1.5].

| Name | Rule | Source |
|---|---|---|
| bh | 100 % always | benchmark |
| vm (v4) | min(1.5, vol3y / vol60) | Moreira & Muir (2017) |
| dvm | min(1.5, downside-vol3y / downside-vol60), downside vol = root mean square of negative daily returns | Wang & Yan (2021) |
| vm_trend | vm, but at most 100 % when the close is below its 200-day average | Gayed & Bilello (2016), leverage only in uptrends |
| dvm_trend | dvm with the same trend cap | combination |
| vm_trend_half | vm, but at most 50 % below the 200-day average | Gayed & Bilello, cash below the average |
| sma_lev | 150 % above the 200-day average, 0 % below | Gayed & Bilello as published |
| sma_lev_soft | 150 % above the 200-day average, 100 % below | leverage only in uptrends, never out |
| vm_mom | vm, but at most 100 % when the 12-1 month return is negative | Moskowitz, Ooi & Pedersen (2012) |
| vm_rev | vm × (1 − 2 × last week's return), clipped to [0, 1.5] | short-term reversal (Lehmann 1990; signal_importance.py IC −0.06) |

## Selection criterion (price-only, 2003 – June 2024, 12 stocks)

1. Eligible: median CAGR across the 12 stocks above buy-and-hold's **and** median Sharpe above buy-and-hold's, **and** better return than buy-and-hold in at least 55 % of the 3-year blocks × stocks.
2. Among eligible rules, take the one with the highest median Sharpe ratio. Ties within 0.01: the simpler rule.
3. If no rule is eligible, keep v4's rule.

The 2024–2025 windows of COKE, KO and PEP are reported as a check, not used to choose.

## Success on the holdout (decided now)

v5 is "better than buy-and-hold" if, over the nine holdout stocks, **all three** hold:

- mean total return of v5 > mean total return of buy-and-hold;
- mean Sharpe ratio of v5 ≥ mean Sharpe of buy-and-hold;
- v5 beats buy-and-hold's return on at least 5 of the 9 stocks.

The LLM veto (four-state, v4 prompt, unchanged) is kept on top of whichever rule is chosen, and its contribution is measured by ablation on every stock.

## Round 2, added after round 1 and before running it

Round 1 result: `vm_rev` and `vm` tied (median Sharpe 0.552 vs 0.551), so the tie rule keeps `vm`; trend and downside-volatility rules were not eligible. Round 2 tests finer members of the volatility-managed family, with the same criterion, cap 1.5 and data. More candidates raise the chance of a lucky winner, so a round-2 rule must also beat `vm` itself on median Sharpe by at least 0.01 to replace it.

| Name | Rule | Source |
|---|---|---|
| vm20 | min(1.5, vol3y / vol20) | Moreira & Muir use the previous month |
| vm_var | min(1.5, (vol3y / vol60)²), scaling by variance | Moreira & Muir (2017) scale by 1 / variance |
| vm_ewma | min(1.5, vol3y / EWMA vol, λ = 0.94) | RiskMetrics (1996) |
| vm_spy | min(1.5, SPY vol3y / SPY vol60), the market's calm | Moreira & Muir apply it to the market factor |
| vm_mix | min(1.5, average of the stock's and SPY's ratios) | combination |

Earnings-reaction drift (Brandt et al. 2008) is not tested: the recent evidence finds it gone in large caps since about 2006 (Martineau 2022), and it needs earnings dates back to 2003.

## Round 3 (v6): drawdown limit, added while the v5 holdout was running and before any holdout result was read

The user set a new goal: maximum drawdown of about 5–10 %. Buy-and-hold on a single staples stock has drawdowns of 20–50 %, so a 10 % limit needs far less stock most of the time; it is expected to cost return against buy-and-hold. Round 3 measures that trade-off on 2003 – June 2024 data only (12 staples, 3-year blocks) and picks the rule that meets the limit with the highest return.

Drawdown control (Grossman & Zhou 1993): exposure = min(v5 base, m × cushion), cushion = 1 − floor / equity, floor = (1 − L) × peak equity, m = 1 / L (100 % at the peak). The peak is the strategy's own equity high-water mark; with decay d the peak used for the floor falls by d per week toward current equity, so a stopped-out strategy can re-enter (Grossman & Zhou's "forgiven" drawdown).

| Name | Rule |
|---|---|
| gz10 | L = 10 %, no decay (strict floor) |
| gz10_d1 | L = 10 %, peak decays 1 % a week |
| gz5 | L = 5 %, no decay |
| gz5_d1 | L = 5 %, peak decays 1 % a week |
| vt8 | min(1, 8 % / stock vol60): a low fixed volatility target |
| vt5 | min(1, 5 % / stock vol60) |

Selection: among the rules whose maximum drawdown is at most 10 % in at least 80 % of the 3-year blocks × stocks, the highest median CAGR (2003 – June 2024). If none qualifies, the rule with the highest share of blocks within 10 %.

Holdout test for v6 (same nine stocks, run once after the freeze): (1) drawdown: max drawdown ≤ 10 % on at least 7 of 9; (2) risk-adjusted: mean Calmar ratio (annual return / max drawdown) above buy-and-hold's; (3) return: mean total return above buy-and-hold's. (3) is reported but is not expected to hold.
