"""Decision synthesis (code), workflow v3: invested by default, slow 200-day exit and re-entry.

    red_flag = LLM says a material negative fundamental development exists, citing a filing fact,
               with confidence >= 0.6                                                        (R1)
    while LONG: go FLAT only if close < SMA200 and (market < its SMA200 or red_flag)         (R2)
    while FLAT: go LONG again only when close > SMA200
The Decision is the move from the current position to the target: BUY, SELL or HOLD.
R3 replaces it with NO_TRADE (position unchanged) when the inputs cannot be trusted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from .config import Config
from .edgar import decision_cutoff


@dataclass
class Signals:
    red_flag: bool
    risk_off: bool
    target_long: bool
    reasons: list[str] = field(default_factory=list)


def signals(is_long: bool, snap: dict, llm: dict | None, cfg: Config) -> Signals:
    reasons = []
    red_flag = False
    if llm and llm["material_negative"]:
        if llm["confidence"] >= cfg.min_confidence:
            red_flag = True
            reasons.append(f"R1 red flag accepted (confidence {llm['confidence']:.2f})")
        else:
            reasons.append(f"R1 red flag ignored (confidence {llm['confidence']:.2f} < {cfg.min_confidence})")
    close, sma200 = snap["close"], snap["sma200"]
    below = sma200 is not None and close < sma200
    market_weak = snap["market_sma200"] is not None and snap["market_close"] < snap["market_sma200"]
    risk_off = below and (market_weak or red_flag)
    if is_long:
        target_long = not risk_off
        if risk_off:
            reasons.append("R2 risk-off: close below SMA200, " + ("market below its SMA200" if market_weak else "confirmed by a fundamental red flag"))
    else:
        target_long = sma200 is not None and close > sma200
        reasons.append("re-entry: close above SMA200" if target_long else "stay in cash until close is above SMA200")
    return Signals(red_flag, risk_off, target_long, reasons)


def move(is_long: bool, target_long: bool) -> str:
    if target_long and not is_long:
        return "BUY"
    if is_long and not target_long:
        return "SELL"
    return "HOLD"


def validation_problems(
    llm: dict | None, llm_needed: bool, day: date, catalog: dict[str, dict], cfg: Config, market_problems: list[str]
) -> list[str]:
    """R3: everything that makes this week's inputs untrustworthy."""
    problems = list(market_problems)
    if not llm_needed:
        return problems
    if llm is None:
        return problems + ["no valid LLM output"]
    if llm["ticker"].upper() != cfg.ticker:
        problems.append(f"ticker {llm['ticker']} != {cfg.ticker}")
    if llm["decision_date"] != day.isoformat():
        problems.append(f"decision_date {llm['decision_date']} != {day}")
    unknown = [e for e in llm["evidence_ids"] if e not in catalog]
    if unknown:
        problems.append(f"unknown evidence ids {unknown}")
    if llm["material_negative"] and not any(catalog.get(e, {}).get("kind") == "filing" for e in llm["evidence_ids"]):
        problems.append("red flag without a cited filing fact")
    cutoff = decision_cutoff(day, cfg)
    for e in llm["evidence_ids"]:
        item = catalog.get(e, {})
        if item.get("kind") == "filing" and datetime.fromisoformat(item["accepted_utc"].replace("Z", "+00:00")) > cutoff:
            problems.append(f"{e} accepted after the {cutoff.isoformat()} cut-off")
    return problems


@dataclass
class Decision:
    proposed: str  # what the rules imply before R3
    final: str
    fired: list[str]
    reasons: list[str]


def decide(is_long: bool, snap: dict, llm: dict | None, problems: list[str], cfg: Config, first_week: bool = False) -> Decision:
    """`first_week`: the strategy starts invested by default, so the first week applies the exit rule, not the re-entry rule."""
    sig = signals(is_long or first_week, snap, llm if not problems else None, cfg)
    proposed = move(is_long, sig.target_long)
    fired = [r.split()[0] for r in sig.reasons if r.startswith(("R1", "R2"))]
    if problems:
        return Decision(proposed, "NO_TRADE", fired + ["R3"], sig.reasons + problems)
    return Decision(proposed, proposed, fired, sig.reasons)
