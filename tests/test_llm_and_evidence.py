"""LLM client (cache, replay, retry), quote verification and the prompt freeze."""

import json

import pytest

from glm_trading import promptlib
from glm_trading.evidence import extract, quote_in_text
from glm_trading.llm import LLMClient, ReplayMissError
from glm_trading.schemas import FUNDAMENTAL_SCHEMA, repair_fundamental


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


def test_repair_mends_only_empty_fields_of_not_relevant_answers(cfg):
    slip = {**GOOD, "assessment": "NOT_RELEVANT", "event_type": None, "evidence_ids": ""}
    t = FakeTransport([slip])
    r = LLMClient(cfg, transport=t).complete_json("decision", MSGS, FUNDAMENTAL_SCHEMA, repair=repair_fundamental)
    assert r.ok and t.calls == 1 and r.data["event_type"] == "none" and r.data["evidence_ids"] == []
    # a YES with a missing event type is not mended: it must be valid on its own
    yes = {**GOOD, "assessment": "YES", "event_type": None}
    other = [{"role": "user", "content": "decide again"}]
    r = LLMClient(cfg, transport=FakeTransport([yes, yes])).complete_json("decision", other, FUNDAMENTAL_SCHEMA, repair=repair_fundamental)
    assert not r.ok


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


def _filing(acc, accepted_utc, form="10-Q"):
    from glm_trading.edgar import Filing
    return Filing(accession=acc, form=form, items="", accepted_utc=accepted_utc, primary_document="d.htm", url="u")


def _ev(f, *statements):
    from glm_trading.evidence import FilingEvidence
    facts = [{"id": f"F{i + 1}", "statement": s, "category": "other", "direction": "negative", "quote": "q"} for i, s in enumerate(statements)]
    return FilingEvidence(filing_id=f.accession, form=f.form, accepted_utc=f.accepted_utc, ok=True, facts=facts)


def test_money_amounts_are_normalised():
    from glm_trading.evidence import money_amounts
    assert money_amounts("an impairment of $760 million and $ 1,200 Million") == {"760 million", "1200 million"}
    assert money_amounts("revenue grew 5%") == frozenset()


def test_new_fact_repeating_an_earlier_amount_is_marked_and_cannot_back_a_red_flag(cfg):
    from datetime import date
    from glm_trading.evidence import evidence_catalog
    from glm_trading.risk import cites_fresh_filing
    old = _filing("OLD-24", "2024-07-25T20:00:00.000Z")
    new = _filing("NEW-25", "2025-10-23T20:00:00.000Z")
    later = _filing("LATER-25", "2025-11-30T20:00:00.000Z")  # accepted after the decision: not history
    hist = [(old, _ev(old, "The Company recorded a $760 million impairment of the BodyArmor trademark.")),
            (new, _ev(new, "Impairment charge of $760 million on the BodyArmor trademark.", "A new $45 million recall charge.")),
            (later, _ev(later, "A new $45 million recall charge."))]
    day = date(2025, 10, 24)
    cat = evidence_catalog([hist[1]], day, cfg, hist)
    assert cat["NEW-25:F1"]["repeat_of"] == "OLD-24" and "REPEAT" in cat["NEW-25:F1"]["text"]
    assert cat["NEW-25:F2"]["repeat_of"] is None
    assert not cites_fresh_filing({"evidence_ids": ["NEW-25:F1"]}, cat, day, cfg)
    assert cites_fresh_filing({"evidence_ids": ["NEW-25:F2"]}, cat, day, cfg)
