# Workflow v4: volatility management to the stock's own risk, a four-state LLM veto, and a fresh holdout

- Status: accepted
- Date: 2026-12-14
- Supersedes in part: [20261213-2300](20261213-2300-v3-coke-volatility-sizing-llm-veto.md). The stock, the evidence rules, R3 and the weekly cadence still apply. The sizing rule, the financing, the fundamental prompt and the evaluation protocol change.

## Context

v3 on COKE made +20.7 % on its one Test Period run against +36.4 % for buy-and-hold. Two causes:

1. **Too little risk, not too little skill.** Without the LLM, v3's sizing rule had a better Sharpe ratio than buy-and-hold (0.91 vs 0.83) but ran at 20 % volatility against the stock's 31 %, holding cash that earned nothing in the simulation although T-bills paid 4–5 %.
2. **The LLM veto misread capital-structure events.** It fired 6 times, 5 before a rising week: new debt, a lower total dividend after a special dividend, and a debt-financed buyback were read as "material negative". The prompt still described v2's trend rules and listed "dividend cut" and "deterioration in leverage" as examples.

The user also asked that the model must not know the history it is evaluated on.

## Decision

1. **R2 volatility management** (Moreira & Muir 2017): exposure = min(150 %, 3-year volatility / 60-day volatility). Chosen on 2000 – June 2024 prices with financing (`research/leverage_research.py`): on COKE 18.7 % a year vs 16.9 % for buy-and-hold, Sharpe 0.66 vs 0.64; caps 1.25, 1.5 and 2 all beat buy-and-hold, and the middle one was taken.
2. **Financing in the simulation:** cash earns the 13-week T-bill yield; borrowing pays T-bill + 1 %.
3. **Four-state fundamental veto:** the prompt asks for relevance (NEW facts from the last 7 days first), then one event type, then YES / NO / UNCERTAIN / NOT_RELEVANT. Only YES is a red flag, with an explicit list of severe events and an explicit "never YES" list (buybacks, dividends, their financing, total-versus-per-share dividends). Confidence is defined as the probability a professional analyst would call the NEW information a severe negative surprise. NEW facts are marked by code.
4. **Knowledge-cutoff guard:** the pipeline refuses decision dates on or before 2024-06-30. A memorization probe (`research/memorization_probe.py`) documents that the model knows neither COKE's prices nor its 2025 events.
5. **Fresh holdout:** KO and PEP, July 2024 – December 2025, fixed before any of their post-cutoff prices were looked at, run once after the freeze. They are the honest out-of-sample test of v4.

## Disclosure

The prompt revision in (3) was written after reading v3's wrong vetoes on the COKE Test Period. v4's COKE Test Period result is therefore not out-of-sample for the LLM layer and is reported as such. The sizing rule (1) was chosen on pre-2024 data only.

## Consequences

- Average exposure rises to about the stock's own risk level, so the workflow can beat buy-and-hold's return when its timing of risk is right, and it loses more than buy-and-hold in a fall that starts while volatility is low.
- The LLM can only veto clearly severe news, so it acts rarely; its value is measured by ablation on every run.
- The holdout needs about 200 extra LLM calls (filings and weekly checks for two companies).
