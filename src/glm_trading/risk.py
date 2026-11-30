"""Stage 3 (code): the risk gate. It can only make a Decision more cautious, never more aggressive.

R1  confidence below the minimum                 -> NO_TRADE
R2  BUY while ATR(14) exceeds 5 % of the price   -> NO_TRADE (no new long in a volatile market)
R3  validation veto: invalid or missing LLM output, wrong ticker or date, unknown or
    future evidence ids, stale or invalid market data  -> NO_TRADE
R4  stop-loss and target are enforced by the backtest on daily bars (see backtest.py)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from .config import Config
from .edgar import decision_cutoff


@dataclass
class GateResult:
    proposed: str | None
    final: str
    fired: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def validation_problems(
    output: dict | None, day: date, catalog: dict[str, dict], cfg: Config, market_problems: list[str]
) -> list[str]:
    problems = list(market_problems)
    if output is None:
        return problems + ["no valid LLM output"]
    if output["ticker"].upper() != cfg.ticker:
        problems.append(f"ticker {output['ticker']} != {cfg.ticker}")
    if output["decision_date"] != day.isoformat():
        problems.append(f"decision_date {output['decision_date']} != {day}")
    unknown = [e for e in output["evidence_ids"] if e not in catalog]
    if unknown:
        problems.append(f"unknown evidence ids {unknown}")
    if not any(e.startswith(("M:", "O:")) for e in output["evidence_ids"]):
        problems.append("no market evidence cited")
    cutoff = decision_cutoff(day, cfg)
    for e in output["evidence_ids"]:
        item = catalog.get(e, {})
        if item.get("kind") == "filing":
            accepted = datetime.fromisoformat(item["accepted_utc"].replace("Z", "+00:00"))
            if accepted > cutoff:
                problems.append(f"{e} accepted after the {cutoff.isoformat()} cut-off")
    return problems


def gate(output: dict | None, snapshot: dict, problems: list[str], cfg: Config) -> GateResult:
    proposed = output["decision"] if output else None
    if problems:
        return GateResult(proposed, "NO_TRADE", ["R3"], problems)
    fired, reasons, final = [], [], proposed
    if output["confidence"] < cfg.min_confidence:
        fired.append("R1")
        reasons.append(f"confidence {output['confidence']:.2f} < {cfg.min_confidence}")
        final = "NO_TRADE"
    if final == "BUY" and snapshot["atr_pct"] > cfg.max_atr_pct:
        fired.append("R2")
        reasons.append(f"ATR {snapshot['atr_pct']:.1%} of price > {cfg.max_atr_pct:.0%}")
        final = "NO_TRADE"
    return GateResult(proposed, final, fired, reasons)
