# Note on this run's logs

This Test Period run was made live on 2026-12-14 with the frozen v4 workflow (commit `325d4e0`).

Afterwards a verification replay (`glm-trading --ticker KO run --period test --replay`) confirmed that `decisions.jsonl` is reproduced byte for byte. That replay overwrote `llm_calls.jsonl` and `run.json`, so they now record mode "replay" and cached calls. The live per-call latency and token counts of this run are lost.

The LLM answers themselves are not lost: they are the cached responses in `runs/llm_cache/`, which the replay used unchanged. `decisions.jsonl`, `equity.csv`, `trades.csv` and `summary.json` are those of the live run.
