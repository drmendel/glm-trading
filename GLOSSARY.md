# LLM-Assisted Stock Analysis

Semester project for "Generative Language Models in Stock Trading" (Óbuda University, MSc Business Informatics): a repeatable workflow that turns dated market data and dated financial text into auditable trading **Decisions** for one stock, and evaluates them historically.

## Decisions

**Decision**:
One of BUY, SELL, HOLD or NO_TRADE for the **Asset**, issued on a **Decision Date** for one **Decision Horizon**, with its **Evidence** references, uncertainty and the **Risk Rules** that fired.
_Avoid_: Signal, recommendation, trade, call

**NO_TRADE**:
A **Decision** that deliberately abstains because evidence is missing, stale, contradictory or fails a **Risk Rule**; no order is placed and the current **Position** is left unchanged. A risk control, not indecision.
_Avoid_: Skip, abstain, neutral

**Position**:
The share of the strategy's equity held in the **Asset**: its **Exposure**. Long only, never short. In v1 and v2 it was either all capital (long) or none (flat).
_Avoid_: Holding

**Exposure**:
The value held in the **Asset** divided by the strategy's equity: 0 % to 100 % in v6, the rest cash earning the T-bill yield (0 % to 150 % in v4 and v5, where the part above 100 % was borrowed).
_Avoid_: Weight, allocation, leverage (leverage is exposure above 100 %)

**BUY / SELL / HOLD**:
BUY raises the **Exposure** to the target, SELL cuts it (to zero at most), HOLD places no order because the target is within 10 points of the current **Exposure**; SELL never opens a short.
_Avoid_: Long/short, enter/exit

**Risk Rule**:
An explicit, coded condition that shapes or overrides a **Decision**. In v4: R2 the **Volatility Rule** (sizing), R1 the **Red Flag** veto, R3 the validation veto that forces **NO_TRADE**.
_Avoid_: Filter, guardrail, check

**Volatility Rule** (R2):
The coded rule that sizes the **Exposure** from volatility. v6: min(100 %, 5 % / the **Asset**'s 60-day volatility), a volatility target that keeps the maximum drawdown small. v5: min(150 %, SPY 3-year / 60-day volatility). v4: the same with the **Asset**'s own volatility.
_Avoid_: Leverage rule, position limit

**Red Flag**:
The LLM's **Assessment** YES, with confidence of at least 0.6, citing a verified fact from a **NEW Filing**: a severe negative surprise about the business. It sets the **Exposure** to zero for the week (R1).
_Avoid_: Sentiment, negative news, signal

**Assessment**:
The LLM's four-state answer on the NEW facts: YES (severe negative surprise), NO, UNCERTAIN or NOT_RELEVANT. Only YES can become a **Red Flag**.
_Avoid_: Sentiment label, score

**Risk-off** (v2 only):
The state in which the **Asset** closes below both its 20-day and 200-day averages and the move is confirmed by a weak **Oil Price** (below its 200-day average) or a **Red Flag**; the only state in which the **Position** is flat.
_Avoid_: Bear market, downtrend, exit signal

**Oversold Dip** (v2 only):
A week with RSI(14) at or below 35 and no **Red Flag**: a fall without a fundamental cause, which overrides **Risk-off** and keeps or restores the long **Position**.
_Avoid_: Buy the dip, rebound

**Decision Date**:
The last trading day of a week (normally Friday), at 16:00 New York time, when a **Decision** is made; only **Evidence** whose **Availability Time** is at or before that moment may be used, and the **Decision** is executed at the next trading day's open.
_Avoid_: Trade date, as-of date, signal date

**Decision Horizon**:
The 5-trading-day window after a **Decision Date** over which the **Decision**'s **Outcome** is measured.
_Avoid_: Holding period, lookahead

**Outcome**:
The realised price movement of the **Asset** from the open after one **Decision Date** to the open after the next, recorded after the fact.
_Avoid_: Result, return, PnL

## Evidence

**Asset**:
The single real, publicly listed stock the project analyses: Occidental Petroleum (NYSE: OXY).
_Avoid_: Ticker, security, instrument, AURX

**Evidence**:
A dated piece of market data or financial text, with a source identifier and an **Availability Time**, that a **Decision** may cite.
_Avoid_: Data, context, source, news

**Oil Price**:
The front-month WTI crude oil futures price, used as market **Evidence** (relative to its own 200-day average) because it is the main external driver of the **Asset**'s value.
_Avoid_: Crude, oil, commodity price

**Filing**:
An SEC EDGAR document filed by the **Asset**'s issuer (8-K with earnings release, 10-Q, 10-K); the project's only source of financial text **Evidence**.
_Avoid_: Report, document, news

**NEW Filing**:
A **Filing** whose **Availability Time** falls in the 7 days before the **Decision Date**'s cut-off: news inside the current **Decision Horizon**. Only NEW filings can support a **Red Flag**; older ones are context the market has had time to price.
_Avoid_: Recent filing, fresh news

**Knowledge Cutoff**:
The end of the LLM's training data (June 2024 for gpt-oss). The LLM is never run on a **Decision Date** on or before it, so it cannot recall what happened next.
_Avoid_: Training date

**Availability Time**:
The earliest moment a piece of **Evidence** could actually have been known by the market (e.g. filing acceptance time), which can differ from its publication or period date.
_Avoid_: Timestamp, publish date

## Evaluation

**Design Period**:
The **Decision Dates** from April to November 2026, already inspected while building the workflow, used to build and tune prompts and rules; its results are never reported as evidence of performance.
_Avoid_: Training set, in-sample

**Test Period**:
The **Decision Dates** from July 2024 to December 2025: after the LLM's training cutoff and never inspected during design, evaluated once with prompts and rules frozen beforehand.
_Avoid_: Backtest window, out-of-sample, validation set

**Baseline**:
Buy-and-hold of the **Asset** over the **Test Period**, against which the workflow's **Decisions** are compared.
_Avoid_: Benchmark, control

**Look-ahead Bias**:
Any way a **Decision** is influenced by information not available at its **Decision Date**, including the LLM's own memorised knowledge of later events.
_Avoid_: Leakage, data snooping

**Holdout**:
Stocks run once with a frozen workflow over the **Test Period** window, chosen before any of their prices after the **Knowledge Cutoff** were looked at: the honest out-of-sample test. v5 and v6: PG, CL, KMB, GIS, HSY, MO, MNST, WMT, COST. v4: KO, PEP.
_Avoid_: Validation set, second test

**Ablation**:
The same run with the **Red Flag** veto switched off, to measure what the LLM adds.
_Avoid_: Baseline (the **Baseline** is buy-and-hold)

**Drawdown**:
The fall of the strategy's equity from its previous peak; the maximum drawdown is the largest such fall in a run. v6 aims at a maximum drawdown of about 5–10 %.
_Avoid_: Loss, decline
