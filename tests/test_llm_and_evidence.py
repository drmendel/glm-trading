"""LLM client (cache, replay, retry), quote verification and the prompt freeze."""

import json

import pytest

from glm_trading import promptlib
from glm_trading.evidence import extract, quote_in_text
from glm_trading.llm import LLMClient, ReplayMissError
from glm_trading.schemas import FUNDAMENTAL_SCHEMA


class FakeTransport:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def __call__(self, model, temperature, messages, schema):
        self.calls += 1
        content = self.replies.pop(0)
        return {"content": content if isinstance(content, str) else json.dumps(content), "reasoning": None, "usage": {}, "model": model}


GOOD = {"ticker": "OXY", "decision_date": "2026-07-17", "event_type": "operating_results", "assessment": "NO", "confidence": 0.3, "evidence_ids": [], "rationale": "r"}
MSGS = [{"role": "user", "content": "decide"}]


def test_valid_output_is_cached_and_replayable(cfg):
    t = FakeTransport([GOOD])
    r = LLMClient(cfg, transport=t).complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA)
    assert r.ok and r.data == GOOD
    again = LLMClient(cfg, mode="replay").complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA)
    assert again.ok and again.data == GOOD and again.attempts[0]["cached"]
    assert t.calls == 1


def test_replay_without_cache_raises(cfg):
    with pytest.raises(ReplayMissError):
        LLMClient(cfg, mode="replay").complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA)


def test_invalid_json_gets_one_retry(cfg):
    t = FakeTransport(["not json", GOOD])
    r = LLMClient(cfg, transport=t).complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA)
    assert r.ok and len(r.attempts) == 2


def test_schema_violation_twice_fails_without_raising(cfg):
    bad = {**GOOD, "assessment": "MAYBE"}  # not one of the four states
    r = LLMClient(cfg, transport=FakeTransport([bad, bad])).complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA)
    assert not r.ok and "ValidationError" in r.error


def test_calls_are_logged(cfg, tmp_path):
    log = tmp_path / "calls.jsonl"
    LLMClient(cfg, transport=FakeTransport([GOOD]), log_path=log).complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA, meta={"d": 1})
    line = json.loads(log.read_text())
    assert line["stage"] == "decision" and line["meta"] == {"d": 1}


def test_quote_matching_tolerates_typography_only():
    text = "Net income attributable to common stockholders was $1.2 billion in the quarter."
    assert quote_in_text("net income attributable to common stockholders was $1.2 billion", text)
    assert quote_in_text("Net  income attributable to common\nstockholders", text)
    assert not quote_in_text("net income was $2.5 billion", text)
    assert not quote_in_text("$1.2", text)  # too short to be evidence


def test_unverifiable_facts_are_rejected(cfg, july_filing):
    text = "Occidental announced second quarter production of 1,400 Mboed, above guidance midpoint."
    reply = {
        "ticker": "OXY",
        "filing_id": july_filing.accession,
        "summary": "s",
        "facts": [
            {"id": "F1", "statement": "Production beat", "category": "production", "direction": "positive", "quote": "second quarter production of 1,400 Mboed"},
            {"id": "F2", "statement": "Invented", "category": "results", "direction": "negative", "quote": "net loss of $3 billion for the quarter"},
        ],
    }
    ev = extract(july_filing, text, LLMClient(cfg, transport=FakeTransport([reply])), cfg)
    assert ev.ok and [f["id"] for f in ev.facts] == ["F1"]
    assert ev.rejected[0]["reason"] == "quote not found in filing"


def test_wrong_filing_identity_drops_all_facts(cfg, july_filing):
    reply = {"ticker": "XOM", "filing_id": july_filing.accession, "summary": "s", "facts": []}
    ev = extract(july_filing, "text", LLMClient(cfg, transport=FakeTransport([reply])), cfg)
    assert not ev.ok and "identity" in ev.error


def test_prompt_lock_detects_changes(tmp_path, monkeypatch):
    lock = tmp_path / "lock.json"
    with pytest.raises(promptlib.PromptsChangedError):
        promptlib.check_lock(lock)
    promptlib.write_lock(lock)
    promptlib.check_lock(lock)
    data = json.loads(lock.read_text())
    data["fundamental_system"] = "0" * 64
    lock.write_text(json.dumps(data))
    with pytest.raises(promptlib.PromptsChangedError):
        promptlib.check_lock(lock)
