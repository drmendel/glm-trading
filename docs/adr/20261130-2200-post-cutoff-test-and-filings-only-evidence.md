# Test only after the model's knowledge cutoff, with SEC filings as the only text Evidence

- Status: accepted
- Date: 2026-11-30

## Context

The project must show decisions "using only information available at each decision time" and examine look-ahead bias. Two leaks threaten that:

1. **Model memory.** An LLM evaluated on dates inside its training data may already "know" what happened next. No prompt can remove that.
2. **Text timestamps.** News aggregators expose publication or ingestion times that can be edited later. Proving that an article was available before a 16:00 New York decision is hard.

The workflow uses `gpt-oss:120b` on Óbuda University's OE GenAI platform. Its knowledge cutoff is June 2024. Free hosted alternatives (the Gemini free tier) have cutoffs around March 2026.

## Decision

- **Test Period:** the weekly Decision Dates from 2026-07-01 to 2026-11-20. That is 21 decisions, all long after the model's cutoff. Prompts and rules are frozen (hashed in `runs/prompts.lock.json`) before the Test Period runs, and the CLI refuses to run it otherwise.
- **Design Period:** 2026-04-01 to 2026-06-30, for building and tuning only. It is also after the cutoff, so tuning cannot exploit memorised outcomes either.
- **Text Evidence:** SEC EDGAR filings only (8-K with exhibits, 10-Q MD&A, 10-K MD&A). Each one is timed by its `acceptanceDateTime` (UTC, to the second). A filing accepted after 16:00 New York belongs to the next Decision Date.
- **No news API.** The brief's requirement ("news, filings or earnings material") is met by filings alone.
- **Market Evidence:** OXY daily bars up to the decision day, and the WTI front-month price. Oil uses the previous day's bar, because Yahoo's `CL=F` daily close may fall after 16:00 New York.

## Consequences

- The Test Period has only 21 decisions. Results are a case study, not statistically significant evidence.
- Most weeks have no new filing, so decisions rest mainly on indicators, the oil price and filings up to 100 days old.
- Market-moving news between filings is invisible to the workflow. The report lists this as a limitation.
- Every input can be re-checked automatically. `evaluate` runs a look-ahead audit over every logged decision.
- Changing the model to one with a cutoff after 2026-07-01 would invalidate the Test Period. Choosing a new model means revisiting this ADR.
