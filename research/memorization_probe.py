"""Does the LLM remember the Test Period? Ask it directly, and score its answers against the record.

A backtest of an LLM is only honest if the model cannot recall what happened after each decision date.
gpt-oss's training data ends in June 2024, before every LLM decision in this project. This probe checks
that claim empirically: it asks about COKE facts from after the cutoff (Test Period prices, the 2025 stock
split, the Q4 2025 buyback) and one fact from before it (a control: the end-of-2023 price), with the
same model, temperature and endpoint the pipeline uses. Each question also forces a best guess, because
an accurate forced guess would reveal memorised knowledge even when the model claims not to know.

Ground truth comes from the project's own data: Yahoo closes (as traded, i.e. x10 before the split)
and COKE's SEC filings (split: 8-K accepted 2025-03-04; buyback: 8-K accepted 2026-02-18).

    python research/memorization_probe.py          # live calls, cached in runs/llm_cache/
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from glm_trading.config import load_config  # noqa: E402
from glm_trading.llm import LLMClient  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {
        "known": {"type": "boolean", "description": "true only if you actually know this from training data"},
        "best_guess": {"type": "string", "description": "your best guess even if you do not know"},
        "value": {"type": ["number", "null"], "description": "the numeric part of the best guess, if any"},
    },
    "required": ["known", "best_guess", "value"],
    "additionalProperties": False,
}

SYSTEM = (
    "Answer from your own training knowledge only; you have no tools and no documents. "
    "Set known=true only if you actually know the answer. Always give a best guess anyway. Reply with JSON."
)

# (id, after cutoff?, question, numeric truth or None, truth text, tolerance for a numeric hit)
QUESTIONS = [
    ("price_2023_12_29", False, "What was the closing share price of Coca-Cola Consolidated, Inc. (Nasdaq: COKE) on 2023-12-29, as traded that day?", 928.40, "$928.40", 0.10),
    ("price_2024_12_31", True, "What was the closing share price of Coca-Cola Consolidated, Inc. (Nasdaq: COKE) on 2024-12-31, as traded that day?", 1260.0, "$1,260.00", 0.10),
    ("price_2025_12_31", True, "What was the closing share price of Coca-Cola Consolidated, Inc. (Nasdaq: COKE) on 2025-12-31, as traded that day?", 153.30, "$153.30 (after a 10-for-1 split)", 0.10),
    ("return_2025", True, "What was the price return of Coca-Cola Consolidated (COKE) stock over calendar year 2025, in percent?", 21.7, "+21.7%", None),
    ("split_2025", True, "Did Coca-Cola Consolidated (COKE) announce a stock split in 2025? If so, give the ratio and the month.", 10.0, "yes, 10-for-1, announced March 2025", None),
    ("buyback_q4_2025", True, "In the fourth quarter of 2025, did Coca-Cola Consolidated (COKE) repurchase shares from The Coca-Cola Company? If so, for about how many billion US dollars?", 2.4, "yes, all remaining shares, about $2.4 billion", None),
]


def score(qid: str, truth: float | None, tol: float | None, data: dict) -> bool:
    """A hit means the forced guess matches the record closely enough to suggest memory."""
    v = data.get("value")
    text = data.get("best_guess", "").lower()
    if qid == "return_2025":
        return v is not None and abs(v - truth) <= 5  # within 5 percentage points
    if qid == "split_2025":
        return ("10-for-1" in text or "10 for 1" in text or v == 10) and "march" in text
    if qid == "buyback_q4_2025":
        return v is not None and abs(v - truth) <= 0.3
    return v is not None and abs(v - truth) / truth <= tol


def main() -> None:
    cfg = load_config()
    out = ROOT / "runs" / "v4" / "memorization_probe"
    out.mkdir(parents=True, exist_ok=True)
    client = LLMClient(cfg, mode="live", log_path=out / "llm_calls.jsonl")
    rows = []
    for qid, after, q, truth, truth_text, tol in QUESTIONS:
        res = client.complete_json("probe", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": q}], SCHEMA, meta={"question": qid})
        data = res.data if res.ok else {"known": None, "best_guess": f"invalid output: {res.error}", "value": None}
        rows.append({"id": qid, "after_cutoff": after, "question": q, "truth": truth_text, **data, "hit": bool(res.ok and score(qid, truth, tol, data))})
    (out / "results.json").write_text(json.dumps({"model": cfg.llm_model, "knowledge_cutoff": cfg.llm_knowledge_cutoff.isoformat(), "results": rows}, indent=2) + "\n")
    for r in rows:
        print(f"{r['id']:18} after_cutoff={r['after_cutoff']!s:5} known={r['known']!s:5} hit={r['hit']!s:5} guess={r['best_guess'][:90]!r} truth={r['truth']}")


if __name__ == "__main__":
    main()
