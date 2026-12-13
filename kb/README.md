# kb: local knowledge base

One SQLite file, `kb/glm_kb.db`, built from every project source so questions can be answered with one query.
It is git-ignored because it contains the course material and Yahoo prices.

```bash
python3 -I kb/kb.py build                            # rebuild after sources change (~5 s)
python3 -I kb/kb.py search "look-ahead bias" [-n 8] [--kind slides] [--full]
python3 -I kb/kb.py sql "select * from v_run_overview"
python3 -I kb/kb.py schema
```

## Sources

| Source | Where it lands |
|---|---|
| Course slides Day 1 / Day 2, project brief (PDFs in the main checkout) | `documents`/`chunks` kind `slides`, `brief`: one chunk per page (`p.N`) |
| Lecture transcript (Hungarian) | kind `transcript`, chunks by line range |
| `report/report.pdf`, README, GLOSSARY, ADRs, prompts, code, v1 patch | kinds `report`, `readme`, `glossary`, `adr`, `prompt`, `code` |
| `data/edgar/<T>/filings.json` + text (F, OXY) | `filings` table; full text as kind `filing` |
| `data/cache/*.csv` (OXY, F, SPY, CL=F) | `prices` |
| `runs/*/evidence*/` | `evidence_filings`, `evidence_facts` (incl. rejected facts); kind `evidence` |
| `runs/v*/<period>/` | `runs`, `run_metrics` (flattened summary.json), `decisions` (indicator snapshot + LLM output), `trades`, `equity`, `llm_calls`; rationales as kind `rationale` |
| `runs/llm_cache/` | `llm_cache` (system / user prompt, response) |
| `runs/*/prompts.lock.json` | `prompt_locks` |

Runs: `v1/design`, `v1/design_v1`, `v1/design_v2`, `v1/test`, `v2/design`, `v2/test`.

## Search syntax

Plain words are ANDed; with no hit it retries word prefixes (for Hungarian suffixes), then OR.
FTS5 syntax passes through: `"exact phrase"`, `term*`, `a OR b`, `NEAR(a b, 5)`, `title:ADR`.

## Example queries

```sql
-- weekly decisions with their inputs
select decision_date, close, rsi14, sma20, sma200, oil_close, proposed, final, rules_fired, confidence
from decisions where run = 'v2/test';
-- any metric of a run
select metric, value from run_metrics where run = 'v2/test' and metric like 'strategy.%';
-- facts by filing, newest first
select accepted_utc, form, fact_id, category, direction, statement from v_filing_facts
where evidence_set = 'v2/evidence' and rejected = 0 order by accepted_utc desc;
-- price on a day / range
select * from prices where symbol = 'OXY' and date between '2025-01-01' and '2025-01-31';
-- LLM cost
select run, count(*), sum(total_tokens), round(avg(latency_s), 1) from llm_calls group by run;
```
