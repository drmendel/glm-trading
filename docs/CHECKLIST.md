# Course requirements checklist

Source: *Final Semester Project, Generative Language Models in Stock Trading* (Óbuda University), common requirements and Pathway C. Checked against `report/report.pdf` (5 pages).

`[x]` done, `[~]` done with a weakness to know about, `[ ]` still open.

## Sections the PDF must include

- [x] **Objective**: Section 1.1, with three research questions
- [x] **Asset**: Section 1.2, Coca-Cola Consolidated (COKE)
- [x] **Data and source dates**: Section 2, Table 1 and the timeline in Figure 1
- [x] **Workflow and tools**: Section 3.1, pipeline in Figure 2
- [x] **Prompt design**: Section 3.2, both prompts in Figure 3
- [x] **Indicators**: Section 3.3, Table 2; plotted in Figure 6
- [x] **Risk rules**: Section 3.4, decision flow in Figure 4
- [x] **Example decisions and supporting evidence**: Section 4, Table 3 and the evidence chain in Figure 5
- [x] **Historical evaluation**: Section 5, Table 4
- [x] **Results**: Section 6, Tables 5 and 6, Figures 6 to 8
- [x] **Limitations**: Section 8
- [x] **Conclusions**: Section 9, one answer per research question

## Format

- [x] English, one PDF, 3 to 5 pages: 5 pages including references
- [x] Understandable without the attachments
- [x] Clear diagrams and concise tables: 8 figures, 6 tables

## Common project requirements

- [x] At least one real listed security: COKE, plus KO, PEP and KDP
- [x] Decision horizon and purpose: one week; Sections 1.1 and 1.2
- [x] Dated historical market data: daily prices since January 2021
- [~] At least two technical indicators: EMA, RSI and MACD. They inform prompt 2 and drive the baseline, but do not trigger the news rule's orders; the report says so
- [x] Dated financial text: SEC filings with acceptance time
- [x] At least three stages (evidence, risk and verification, decision): Extract, Verify, Judge, Decide
- [x] BUY, SELL, HOLD or NO_TRADE: all four occur in Table 3
- [x] Source references: quote, form and date in Table 3
- [x] Uncertainty: LLM confidence (Figures 3 and 5), the UNCERTAIN answer, NO_TRADE
- [x] At least two risk-control rules: R3 severe threat, R4 NO_TRADE
- [x] Multiple historical dates with only information known at the time: 78 weekly decisions
- [x] Later outcomes: last column of Table 3, Figure 5
- [x] Look-ahead bias examined: Table 4; the audit found 0 violations
- [~] Prompts recorded: key lines in Figure 3; full text only in the repository
- [x] Model and tools: `gpt-oss:120b`, temperature 0, Python
- [x] Assumptions and limitations: Table 4 and Section 8
- [x] Transaction costs stated: 0.1 % per order
- [x] Verified facts distinguished from model interpretation: Table 3 caption
- [x] No passwords or tokens: `.env` is git-ignored

## Pathway C (programming)

- [x] Separate components: `prices.py` and `edgar.py` (ingestion, validation), `indicators.py`, `evidence.py`, `risk.py`, `pipeline.py`
- [x] Documented LLM interface: `llm.py`, `docs/WORKFLOW.md`
- [x] Output schema, ticker, evidence references and timestamps validated: `schemas.py`, `risk.py`
- [x] Tests for missing data, stale sources and NO_TRADE: 105 tests pass
- [~] Chronological out-of-sample test: prompts were frozen on earlier data from other stocks, but the trading rule was written after COKE's prices over the test period were known; stated in Section 8
- [x] Baseline and transaction costs: buy-and-hold, T-bills, trend rule
- [x] Dependencies, configuration, provenance: `pyproject.toml`, `config.py`, `README.md`
- [x] README, example configuration, tests, reproduction steps: `README.md`, `.env.example`, `tests/`
- [x] Sample data: SEC filings and stored LLM answers; Yahoo prices are downloaded by `glm-trading fetch`, because they may not be redistributed

## Before submitting

- [x] Commit and push this version (branch `report/coke-single-ticker`)
- [ ] Give the instructor access: the GitHub repository is private
- [ ] Confirm the deadline and submission channel
