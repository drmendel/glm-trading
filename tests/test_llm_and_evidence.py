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


def test_quote_matching_ignores_dollar_spacing_and_hyphen_variants():
    assert quote_in_text("a non-cash charge of $760 million", "A non\u2011cash charge of $ 760 million was recorded.")


def _reply(filing, quote):
    fact = {"id": "F1", "statement": "Guidance cut", "category": "guidance", "direction": "negative", "quote": quote}
    return {"ticker": "OXY", "filing_id": filing.accession, "summary": "s", "facts": [fact]}


def test_a_filing_whose_quotes_all_fail_gets_one_corrective_retry(cfg, july_filing):
    text = "Occidental reduced its full-year production guidance because of an outage."
    good, bad = "reduced its full-year production guidance", "reduced production guidance due to an outage"
    t = FakeTransport([_reply(july_filing, bad), _reply(july_filing, good)])
    ev = extract(july_filing, text, LLMClient(cfg, transport=t), cfg)
    assert [f["quote"] for f in ev.facts] == [good] and t.calls == 2
    assert [r["quote"] for r in ev.rejected] == [bad]  # the first attempt stays on record
    other = text + " "
    t = FakeTransport([_reply(july_filing, bad)] * 2)
    ev = extract(july_filing, other, LLMClient(cfg, transport=t), cfg)
    assert ev.facts == [] and len(ev.rejected) == 2 and t.calls == 2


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
    from glm_trading.risk import cites_new_fact
    old = _filing("OLD-24", "2024-07-25T20:00:00.000Z")
    new = _filing("NEW-25", "2025-10-23T20:00:00.000Z")
    later = _filing("LATER-25", "2025-11-30T20:00:00.000Z")  # accepted after the decision: not history
    hist = [(old, _ev(old, "The Company recorded a $760 million impairment of the BodyArmor trademark.")),
            (new, _ev(new, "Impairment charge of $760 million on the BodyArmor trademark.", "A new $45 million recall charge.")),
            (later, _ev(later, "A new $45 million recall charge."))]
    day, previous = date(2025, 10, 24), date(2025, 10, 17)
    cat = evidence_catalog([hist[1]], day, previous, cfg, hist)
    assert cat["NEW-25:F1"]["repeat_of"] == "OLD-24" and "REPEAT" in cat["NEW-25:F1"]["text"]
    assert cat["NEW-25:F2"]["repeat_of"] is None
    assert not cites_new_fact({"evidence_ids": ["NEW-25:F1"]}, cat)
    assert cites_new_fact({"evidence_ids": ["NEW-25:F2"]}, cat)


def test_the_same_news_in_two_filings_of_one_week_is_not_a_repeat(cfg):
    from datetime import date
    from glm_trading.evidence import evidence_catalog
    release, report = _filing("EARN-25", "2025-10-21T12:00:00.000Z", "8-K"), _filing("TENQ-25", "2025-10-23T20:00:00.000Z")
    pairs = [(f, _ev(f, "The Company recorded a $300 million impairment.")) for f in (release, report)]
    cat = evidence_catalog(pairs, date(2025, 10, 24), date(2025, 10, 17), cfg, pairs)
    assert all(item["new"] and item["repeat_of"] is None for item in cat.values())


def test_new_means_since_the_previous_decision_even_across_a_holiday(cfg):
    from datetime import date
    from glm_trading.evidence import evidence_catalog
    # Thursday 2025-07-03 (the 4th is a holiday), 16:15 New York: after that decision, 8 days before the next.
    f = _filing("JULY-25", "2025-07-03T20:15:00.000Z", "8-K")
    item = lambda day, prev: evidence_catalog([(f, _ev(f, "Guidance withdrawn."))], day, prev, cfg)["JULY-25:F1"]
    assert item(date(2025, 7, 11), date(2025, 7, 3))["new"]
    assert not item(date(2025, 7, 18), date(2025, 7, 11))["new"]


def test_market_context_shows_no_price_levels(cfg):
    """Split-adjusted price levels would reveal a later stock split."""
    from glm_trading.evidence import market_catalog
    snap = {"close": 100.0, "price_date": "2025-01-03", "ema50": 98.0, "ema200": 80.0, "return_1m": 0.01, "rsi14": 55.0, "macd_hist": 0.5,
            "from_52w_high": -0.02, "volume_ratio": 1.1, "market_close": 500.0, "market_sma200": 400.0}
    split = {**snap, **{k: snap[k] / 10 for k in ("close", "ema50", "ema200", "macd_hist")}}
    assert market_catalog(snap, cfg) == market_catalog(split, cfg)
    assert "+25.0%" in market_catalog(snap, cfg)["M:TREND"]["text"]
