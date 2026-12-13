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
Whether the strategy holds the **Asset** with all of its capital (long) or is entirely in cash (flat); the project is long-only, never short, and long by default.
_Avoid_: Exposure, holding

**BUY / SELL / HOLD**:
BUY moves the **Position** to long, SELL moves it to flat, HOLD keeps the current **Position** unchanged; SELL never opens a short.
_Avoid_: Long/short, enter/exit

**Risk Rule**:
An explicit, coded condition that shapes or overrides a **Decision**: the confidence gate on a **Red Flag**, the **Risk-off** exit, and the validation veto that forces **NO_TRADE**.
_Avoid_: Filter, guardrail, check

**Red Flag**:
The LLM's judgement, citing verified **Filing** facts with confidence of at least 0.6, that a material negative fundamental development exists.
_Avoid_: Sentiment, negative news, signal

**Risk-off**:
The state in which the **Asset** closes below both its 20-day and 200-day averages and the move is confirmed by a weak **Oil Price** (below its 200-day average) or a **Red Flag**; the only state in which the **Position** is flat.
_Avoid_: Bear market, downtrend, exit signal

**Oversold Dip**:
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
