"""Stage 1 (LLM): extract facts from each Filing, then verify every quote against the filing text.

A fact whose quote cannot be found verbatim in the filing is marked unverified and never reaches
the decision stage. This is the line between verified source facts and model interpretation.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date

from . import promptlib
from .config import Config
from .edgar import Filing
from .llm import LLMClient
from .schemas import EVIDENCE_SCHEMA


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    q = normalize(quote)
    return len(q) >= 12 and q in normalize(text)


@dataclass
class FilingEvidence:
    filing_id: str
    form: str
    accepted_utc: str
    ok: bool
    summary: str = ""
    facts: list[dict] = field(default_factory=list)  # verified only
    rejected: list[dict] = field(default_factory=list)  # with a reason
    error: str | None = None
    llm_keys: list[str] = field(default_factory=list)


def extract(filing: Filing, text: str, client: LLMClient, cfg: Config) -> FilingEvidence:
    accepted_ny = filing.accepted_local(cfg.market_tz).strftime("%Y-%m-%d %H:%M")
    messages = [
        {"role": "system", "content": promptlib.load("evidence_system")},
        {
            "role": "user",
            "content": promptlib.render(
                "evidence_user", filing_id=filing.accession, form=filing.form, items=filing.items or "n/a", accepted=accepted_ny, text=text
            ),
        },
    ]
    res = client.complete_json("evidence", messages, EVIDENCE_SCHEMA, meta={"filing_id": filing.accession})
    ev = FilingEvidence(filing.accession, filing.form, filing.accepted_utc, ok=False, llm_keys=[a["key"] for a in res.attempts])
    if not res.ok:
        ev.error = res.error
        return ev
    data = res.data
    if data["ticker"].upper() != cfg.ticker or data["filing_id"] != filing.accession:
        ev.error = f"identity mismatch: ticker={data['ticker']} filing_id={data['filing_id']}"
        return ev
    ev.ok = True
    ev.summary = data["summary"]
    seen = set()
    for fact in data["facts"]:
        if fact["id"] in seen:
            ev.rejected.append({**fact, "reason": "duplicate id"})
        elif not quote_in_text(fact["quote"], text):
            ev.rejected.append({**fact, "reason": "quote not found in filing"})
        else:
            ev.facts.append(fact)
        seen.add(fact["id"])
    return ev


def load_or_extract(filing: Filing, text: str, client: LLMClient, cfg: Config) -> FilingEvidence:
    """Stage-1 output is stored per Filing so both periods use the identical extraction."""
    path = cfg.runs_dir / "evidence" / f"{filing.accession}.json"
    ev = extract(filing, text, client, cfg)  # cheap when cached by the LLM client
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(ev), indent=1, ensure_ascii=False))
    return ev


def evidence_catalog(snapshot: dict, filings: list[tuple[Filing, FilingEvidence]], day: date, cfg: Config) -> dict[str, dict]:
    """Every item a Decision on `day` may cite, keyed by its evidence id."""
    cat: dict[str, dict] = {
        "M:CLOSE": {"kind": "market", "text": f"OXY close {snapshot['close']} on {snapshot['price_date']}"},
        "M:WEEK_RETURN": {"kind": "market", "text": f"OXY 1-week return {_pct(snapshot['week_return'])}"},
        "M:SMA20": {"kind": "market", "text": f"20-day SMA {snapshot['sma20']} (close is {_rel(snapshot['close'], snapshot['sma20'])})"},
        "M:SMA50": {"kind": "market", "text": f"50-day SMA {snapshot['sma50']} (close is {_rel(snapshot['close'], snapshot['sma50'])})"},
        "M:RSI14": {"kind": "market", "text": f"RSI(14) {snapshot['rsi14']}"},
        "M:ATR14": {"kind": "market", "text": f"ATR(14) {snapshot['atr14']} = {_pct(snapshot['atr_pct'])} of price"},
        "O:WTI_1W": {"kind": "oil", "text": f"WTI crude {snapshot['oil_close']} on {snapshot['oil_date']}, 1-week change {_pct(snapshot['oil_change_1w'])}"},
        "O:WTI_4W": {"kind": "oil", "text": f"WTI crude 4-week change {_pct(snapshot['oil_change_4w'])}"},
    }
    for filing, ev in filings:
        if not ev.ok:
            continue
        age = (day - filing.accepted_local(cfg.market_tz).date()).days
        header = f"{filing.form} accepted {filing.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} New York ({age} days before decision)"
        for fact in ev.facts:
            cat[f"{filing.accession}:{fact['id']}"] = {
                "kind": "filing",
                "filing_id": filing.accession,
                "accepted_utc": filing.accepted_utc,
                "text": f"{header}: {fact['statement']} [{fact['category']}, {fact['direction']}]",
            }
    return cat


def render_catalog(cat: dict[str, dict]) -> str:
    return "\n".join(f"- [{k}] {v['text']}" for k, v in cat.items())


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+.1%}"


def _rel(a: float, b: float) -> str:
    return "above" if a > b else "below" if a < b else "equal to"
