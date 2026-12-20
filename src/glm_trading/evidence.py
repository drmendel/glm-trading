"""Stage A (LLM): extract facts from each Filing, then verify every quote against the filing text.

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
from .edgar import Filing, decision_cutoff
from .llm import LLMClient
from .schemas import EVIDENCE_SCHEMA


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)  # hyphen, dash and minus variants
    text = re.sub(r"\$\s+", "$", text)  # table cells split "$ 760"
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
    ev = FilingEvidence(filing.accession, filing.form, filing.accepted_utc, ok=False)
    _ask(messages, ev, text, client, cfg)
    if ev.ok and ev.rejected and not ev.facts:  # not one quote is real: show the model which ones failed, once
        failed = "\n".join(f'- {f["quote"]}' for f in ev.rejected)
        first = {"role": "assistant", "content": json.dumps({"rejected_quotes": [f["quote"] for f in ev.rejected]}, ensure_ascii=False)}
        correction = f"None of these quotes is in the filing:\n{failed}\nAnswer again in full, with every quote copied word for word from the filing."
        _ask(messages + [first, {"role": "user", "content": correction}], ev, text, client, cfg)
    return ev


def _ask(messages: list[dict], ev: FilingEvidence, text: str, client: LLMClient, cfg: Config) -> None:
    """One extraction request; adds its verified and rejected facts to `ev`."""
    res = client.complete_json("evidence", messages, EVIDENCE_SCHEMA, meta={"filing_id": ev.filing_id})
    ev.llm_keys += [a["key"] for a in res.attempts]
    ev.ok = False
    if not res.ok:
        ev.error = res.error
        return
    data = res.data
    if data["ticker"].upper() != cfg.ticker or data["filing_id"] != ev.filing_id:
        ev.error = f"identity mismatch: ticker={data['ticker']} filing_id={data['filing_id']}"
        return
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


def load_or_extract(filing: Filing, text: str, client: LLMClient, cfg: Config) -> FilingEvidence:
    """Stage A output, also written per Filing to runs/ for inspection and the report."""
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
    Filings repeat old charges and comparison figures; such a fact is not news. Only filings accepted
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


def is_new(filing: Filing, previous: date, cfg: Config) -> bool:
    """NEW: accepted after the previous decision's cut-off, so every filing is NEW for exactly one decision."""
    return filing.accepted > decision_cutoff(previous, cfg)


def extraction_problems(filings: list[tuple[Filing, FilingEvidence]], previous: date, cfg: Config) -> list[str]:
    """NEW filings the LLM could not read (R6): no valid answer, or not one verifiable quote."""
    return [f"{f.accession}: extraction unusable ({ev.error or 'no quote found in the filing'})"
            for f, ev in filings if is_new(f, previous, cfg) and (not ev.ok or (ev.rejected and not ev.facts))]


def evidence_catalog(filings: list[tuple[Filing, FilingEvidence]], day: date, previous: date, cfg: Config,
                     history: list[tuple[Filing, FilingEvidence]] | None = None) -> dict[str, dict]:
    """Every verified filing fact a Decision on `day` may cite, keyed by its evidence id.
    `previous`: the previous Decision Date. `history`: all filings available on `day` (any age); a NEW fact is a
    REPEAT only of one the previous decision could already see, not of another filing of the same week."""
    cat: dict[str, dict] = {}
    seen = [(f, ev) for f, ev in history or [] if not is_new(f, previous, cfg)]
    for filing, ev in filings:
        if not ev.ok:
            continue
        age = (day - filing.accepted_local(cfg.market_tz).date()).days
        new = is_new(filing, previous, cfg)
        header = f"{'NEW ' if new else ''}{filing.form} accepted {filing.accepted_local(cfg.market_tz):%Y-%m-%d %H:%M} New York ({age} days before decision)"
        for fact in ev.facts:
            src = repeat_source(fact, filing, seen) if new else None
            tag = f" REPEAT of amounts already reported in {src}" if src else ""
            cat[f"{filing.accession}:{fact['id']}"] = {
                "kind": "filing",
                "filing_id": filing.accession,
                "accepted_utc": filing.accepted_utc,
                "new": new,
                "repeat_of": src,
                "direction": fact["direction"],
                "text": f"{header}{tag}: {fact['statement']} [{fact['category']}, {fact['direction']}]",
            }
    return cat


def market_catalog(snap: dict, cfg: Config) -> dict[str, dict]:
    """Indicator context for the LLM, keyed by citable ids (computed by code, exact). Ratios only: a split-adjusted
    price level would reveal a later stock split."""

    def pct(x):
        return "n/a" if x is None else f"{x:+.1%}"

    def gap(a, b):
        return None if a is None or b is None else a / b - 1

    items = {
        "M:TREND": f"{cfg.ticker} close on {snap['price_date']} is {pct(gap(snap['close'], snap['ema200']))} from its EMA(200); EMA(50) is {pct(gap(snap['ema50'], snap['ema200']))} from EMA(200)",
        "M:RETURN_1M": f"{cfg.ticker} 1-month return {pct(snap['return_1m'])}",
        "M:RSI14": f"RSI(14) {snap['rsi14']} (above 70 overbought, below 30 oversold)",
        "M:MACD": f"MACD(12,26,9) histogram is {'n/a' if snap['macd_hist'] is None else 'positive (upward momentum)' if snap['macd_hist'] > 0 else 'negative (downward momentum)'}",
        "M:FROM_52W_HIGH": f"{pct(snap['from_52w_high'])} from the 52-week high",
        "M:VOLUME": f"20-day average volume is {snap['volume_ratio']}× the 100-day average",
        "M:MARKET_TREND": f"{cfg.market_name} close is {pct(gap(snap['market_close'], snap['market_sma200']))} from its 200-day average",
    }
    return {k: {"kind": "market", "text": v} for k, v in items.items()}


def render_catalog(cat: dict[str, dict]) -> str:
    return "\n".join(f"- [{k}] {v['text']}" for k, v in cat.items())
