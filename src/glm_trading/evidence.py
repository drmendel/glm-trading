"""Stage 1 (LLM): extract facts from each Filing, then verify every quote against the filing text.

A fact whose quote cannot be found verbatim in the filing is marked unverified and never reaches
the decision stage. This is the line between verified source facts and model interpretation.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from . import promptlib
from .config import Config
from .edgar import Filing, decision_cutoff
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
        {"role": "system", "content": promptlib.render("evidence_system", **promptlib.company_vars(cfg))},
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


_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion|thousand)?", re.I)


def money_amounts(text: str) -> frozenset[str]:
    """Dollar amounts in a fact statement, normalised: "$760 million" and "$ 760 Million" -> "760 million"."""
    return frozenset(f"{n.replace(',', '')} {(u or '').lower()}".strip() for n, u in _MONEY.findall(text))


def repeat_source(fact: dict, filing: Filing, history: list[tuple[Filing, FilingEvidence]]) -> str | None:
    """The accession of an earlier filing that already reported every dollar amount of `fact`, if any.
    Filings repeat old charges and comparison figures; such a fact is not news (v5). Only filings accepted
    before `filing` are searched, so the check never looks ahead. Facts without amounts are never repeats."""
    amounts = money_amounts(fact["statement"])
    if not amounts:
        return None
    for f, ev in history:
        if f.accepted >= filing.accepted or not ev.ok:
            continue
        if any(amounts <= money_amounts(old["statement"]) for old in ev.facts):
            return f.accession
    return None


def evidence_catalog(filings: list[tuple[Filing, FilingEvidence]], day: date, cfg: Config,
                     history: list[tuple[Filing, FilingEvidence]] | None = None) -> dict[str, dict]:
    """Every verified filing fact a Decision on `day` may cite, keyed by its evidence id.
    `history`: all earlier filings available on `day` (any age), used to mark repeated NEW facts."""
    cat: dict[str, dict] = {}
    for filing, ev in filings:
        if not ev.ok:
            continue
        age = (day - filing.accepted_local(cfg.market_tz).date()).days
        new = filing.accepted > decision_cutoff(day, cfg) - timedelta(days=cfg.red_flag_fresh_days)
        header = f"{'NEW ' if new else ''}{filing.form} accepted {filing.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} New York ({age} days before decision)"
        for fact in ev.facts:
            src = repeat_source(fact, filing, history or []) if new else None
            tag = f" REPEAT of amounts already reported in {src}" if src else ""
            cat[f"{filing.accession}:{fact['id']}"] = {
                "kind": "filing",
                "filing_id": filing.accession,
                "accepted_utc": filing.accepted_utc,
                "repeat_of": src,
                "text": f"{header}{tag}: {fact['statement']} [{fact['category']}, {fact['direction']}]",
            }
    return cat


def market_catalog(snap: dict, cfg: Config) -> dict[str, dict]:
    """Indicator context for the LLM, keyed by citable ids (computed by code, exact)."""

    def pct(x):
        return "n/a" if x is None else f"{x:+.1%}"

    def rel(a, b):
        return "n/a" if a is None or b is None else ("above" if a > b else "below")

    items = {
        "M:CLOSE_VS_SMA200": f"{cfg.ticker} close {snap['close']} on {snap['price_date']} is {rel(snap['close'], snap['sma200'])} its 200-day average {snap['sma200']}",
        "M:RETURN_1M": f"{cfg.ticker} 1-month return {pct(snap['return_1m'])}",
        "M:RSI14": f"RSI(14) {snap['rsi14']} (above 70 overbought, below 30 oversold)",
        "M:MACD": f"MACD(12,26,9) histogram {snap['macd_hist']} ({'positive = upward momentum' if (snap['macd_hist'] or 0) > 0 else 'negative = downward momentum'})",
        "M:FROM_52W_HIGH": f"{pct(snap['from_52w_high'])} from the 52-week high",
        "M:VOLUME": f"20-day average volume is {snap['volume_ratio']}× the 100-day average",
        "M:MARKET_TREND": f"{cfg.market_name} close {snap['market_close']} is {rel(snap['market_close'], snap['market_sma200'])} its 200-day average {snap['market_sma200']}",
    }
    return {k: {"kind": "market", "text": v} for k, v in items.items()}


def render_catalog(cat: dict[str, dict]) -> str:
    return "\n".join(f"- [{k}] {v['text']}" for k, v in cat.items())
