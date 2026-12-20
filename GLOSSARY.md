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
The share of the strategy's equity held in the **Asset**: its **Exposure**. Long only, never short.
_Avoid_: Holding

**Exposure**:
The value held in the **Asset** divided by the strategy's equity: 0 % to 100 %, the rest cash earning the T-bill yield.
_Avoid_: Weight, allocation, leverage

**BUY / SELL / HOLD**:
BUY raises the **Exposure** to the target, SELL cuts it (to zero at most), HOLD places no order because the target is within 10 points of the current **Exposure**; SELL never opens a short.
_Avoid_: Long/short, enter/exit

**Risk Rule**:
An explicit, coded condition that shapes or overrides a **Decision**, numbered R1 to R6: **Trend Gate**, **Overbought Gate**, **ATR Sizing**, **Chandelier Stop**, **Event Veto**, **NO_TRADE** gate.
_Avoid_: Filter, guardrail, check

**News Tone**:
Whether a week's NEW, non-REPEAT facts are mostly negative (bad news), mostly positive (good news) or neither.

**News Rule** (workflow v8):
Buy in a bad-news week, sell after two good-news weeks in a row, stay out on a severe threat. Its rules are numbered R1 to R4 separately from v7's.

**Trend Rule** (workflow v7):
The price rules R1 to R6 below, kept as a comparison.

**Trend Gate** (R1):
Holds the **Asset** only while EMA(50) is above EMA(200).
_Avoid_: Trend signal, golden cross

**Overbought Gate** (R2):
Blocks a new entry from zero **Exposure** while RSI(14) is above 70; an existing **Position** is kept.
_Avoid_: Sell signal

**ATR Sizing** (R3):
The rule that sets the **Exposure**: 2 % of equity divided by the stop distance of 3 × ATR(22), at most 100 %.
_Avoid_: Volatility target, leverage rule

**Chandelier Stop** (R4):
Takes the **Exposure** to zero when the close is more than 3 × ATR(22) below the 22-day high; evaluated only on **Decision Dates** and without memory.
_Avoid_: Stop-loss order, trailing order

**Event Veto** (R5):
Takes the **Exposure** to zero for the week when a **Red Flag** stands.
_Avoid_: Sell signal, sentiment rule

**Red Flag**:
The LLM's **Assessment** YES, with confidence of at least 0.6, citing a verified fact from a **NEW Filing** that is not a **REPEAT**: a severe negative surprise about the business.
_Avoid_: Sentiment, negative news, signal

**Assessment**:
The LLM's four-state answer on the NEW facts: YES (severe negative surprise), NO, UNCERTAIN or NOT_RELEVANT. Only YES can become a **Red Flag**.
_Avoid_: Sentiment label, score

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
The single real, publicly listed stock the project evaluates: Coca-Cola Consolidated (Nasdaq: COKE).
_Avoid_: Ticker, security, instrument, AURX

**Evidence**:
A dated piece of market data or financial text, with a source identifier and an **Availability Time**, that a **Decision** may cite.
_Avoid_: Data, context, source, news

**Filing**:
An SEC EDGAR document filed by the **Asset**'s issuer (8-K with earnings release, 10-Q, 10-K); the project's only source of financial text **Evidence**.
_Avoid_: Report, document, news

**NEW Filing**:
A **Filing** whose **Availability Time** lies after the previous **Decision Date**'s cut-off, so each filing is NEW for exactly one **Decision**. Only NEW filings can support a **Red Flag**; older ones are context the market has had time to price.
_Avoid_: Recent filing, fresh news

**REPEAT**:
Mark on a fact from a **NEW Filing** whose dollar amounts all appear in one fact of an older **Filing**; it cannot support a **Red Flag**.
_Avoid_: Duplicate, stale fact

**Knowledge Cutoff**:
The end of the LLM's training data (June 2024 for gpt-oss). Outside the **Development Period** the LLM is never run on a **Decision Date** on or before it, so it cannot recall what happened next.
_Avoid_: Training date

**Availability Time**:
The earliest moment a piece of **Evidence** could actually have been known by the market (e.g. filing acceptance time), which can differ from its publication or period date.
_Avoid_: Timestamp, publish date

## Evaluation

**Development Set**:
KO, PEP and KDP: the soda companies whose filings the prompts are developed on. Nothing measured on them is reported as performance.
_Avoid_: Training set, holdout

**Development Period**:
The **Decision Dates** from July 2023 to June 2024, used only on the **Development Set**.
_Avoid_: Design period, in-sample

**Test Period**:
The **Decision Dates** from July 2024 to December 2025, after the **Knowledge Cutoff**, on which the **Asset** is run once with frozen prompts and rules.
_Avoid_: Backtest window, validation set

**Baseline**:
Buy-and-hold of the **Asset** over the **Test Period**, against which the workflow's **Decisions** are compared.
_Avoid_: Benchmark, control

**Look-ahead Bias**:
Any way a **Decision** is influenced by information not available at its **Decision Date**, including the LLM's own memorised knowledge of later events.
_Avoid_: Leakage, data snooping

**Ablation**:
The same run with the price rules only: no **Filing** is read and no LLM is called. It measures what the LLM adds.
_Avoid_: Baseline (the **Baseline** is buy-and-hold)

**Drawdown**:
The fall of the strategy's equity from its previous peak; the maximum drawdown is the largest such fall in a run.
_Avoid_: Loss, decline
