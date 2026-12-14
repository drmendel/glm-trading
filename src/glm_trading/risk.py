"""Decision synthesis (code), workflow v5: always invested, sized by the market's calm, with an LLM veto.

    R2  exposure target = min(max_exposure, SPY 3-year volatility / SPY 60-day volatility)
        (market volatility management, Moreira & Muir 2017: more than 100 % when the market is
        calmer than usual, less when it is more volatile)                   (market volatility rule)
    R1  a confident LLM red flag (material negative fundamental development citing a filing
        fact, confidence >= 0.6) that cites a filing accepted in the past 7 days (new information
        within the one-week decision horizon) overrides the target with red_flag_exposure
                                                                                (fundamental veto)
    R3  untrustworthy inputs -> NO_TRADE, exposure unchanged                    (data veto)

Workflow v6 (cfg.sizing == "vol_target", the user's 5 - 10 % drawdown limit) replaces R2 with
    R2  exposure target = min(1, 5 % / the stock's 60-day volatility)          (volatility target)

The Decision is the move from the current exposure to the target: BUY (raise), SELL (cut) or HOLD
(target within rebalance_band of the current exposure, so no order).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .config import Config
from .edgar import decision_cutoff


@dataclass
class Target:
    exposure: float
    red_flag: bool
    reasons: list[str] = field(default_factory=list)


def cites_fresh_filing(llm: dict | None, catalog: dict[str, dict], day: date, cfg: Config) -> bool:
    """True if a cited filing fact was accepted within `red_flag_fresh_days` before the decision cut-off and
    does not repeat amounts an earlier filing reported. Older facts are context the market has priced."""
    if not llm:
        return False
    cutoff = decision_cutoff(day, cfg)
    for e in llm["evidence_ids"]:
        item = catalog.get(e, {})
        if item.get("kind") == "filing" and not item.get("repeat_of"):  # a repeated amount is not news
            accepted = datetime.fromisoformat(item["accepted_utc"].replace("Z", "+00:00"))
            if cutoff - timedelta(days=cfg.red_flag_fresh_days) < accepted <= cutoff:
                return True
    return False


def target_exposure(snap: dict, llm: dict | None, cfg: Config, fresh: bool = True) -> Target:
    reasons = []
    if cfg.sizing == "vol_target":
        vol = snap.get("vol60")
        if vol and vol > 0:
            base = min(cfg.max_exposure, cfg.vol_target / vol)
            capped = " (capped)" if base == cfg.max_exposure else ""
            reasons.append(f"R2 volatility target: {cfg.vol_target:.0%} target / {cfg.ticker} 60-day volatility {vol:.0%} = {base:.0%} exposure{capped}")
        else:
            base = 0.0
            reasons.append("volatility not yet defined: 0% exposure (drawdown limit)")
        return _with_veto(base, reasons, llm, cfg, fresh)
    vol, vol_long = snap.get("market_vol60"), snap.get("market_vol_long")
    if vol and vol > 0 and vol_long:
        base = min(cfg.max_exposure, vol_long / vol)
        capped = " (capped)" if base == cfg.max_exposure else ""
        reasons.append(f"R2 market volatility rule: SPY 3-year volatility {vol_long:.0%} / SPY 60-day volatility {vol:.0%} = {base:.0%} exposure{capped}")
    else:
        base = 1.0
        reasons.append("volatility not yet defined: 100% exposure")
    return _with_veto(base, reasons, llm, cfg, fresh)


def _with_veto(base: float, reasons: list[str], llm: dict | None, cfg: Config, fresh: bool) -> Target:
    """R1 on top of the R2 base exposure."""
    red_flag = False
    if llm and llm["material_negative"]:
        if llm["confidence"] >= cfg.min_confidence and not fresh:
            reasons.append(f"R1 red flag ignored: it cites no filing from the past {cfg.red_flag_fresh_days} days (already priced)")
        elif llm["confidence"] >= cfg.min_confidence:
            red_flag = True
            reasons.append(f"R1 red flag accepted (confidence {llm['confidence']:.2f}): exposure {cfg.red_flag_exposure:.0%}")
        else:
            reasons.append(f"R1 red flag ignored (confidence {llm['confidence']:.2f} < {cfg.min_confidence})")
    exposure = cfg.red_flag_exposure if red_flag else base
    return Target(round(exposure, 4), red_flag, reasons)


def move(current: float, target: float, band: float) -> str:
    if target <= 0 < current:
        return "SELL"
    if current <= 0 < target:
        return "BUY"
    if target - current > band:
        return "BUY"
    if current - target > band:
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
    target: float  # exposure after execution (the current one for HOLD and NO_TRADE)


def decide(current: float, snap: dict, llm: dict | None, problems: list[str], cfg: Config, fresh: bool = True) -> Decision:
    """`current`: the exposure (share of equity in the stock) at the decision close.
    `fresh`: whether the LLM's answer cites a filing inside the decision horizon (see cites_fresh_filing)."""
    t = target_exposure(snap, llm if not problems else None, cfg, fresh)
    proposed = move(current, t.exposure, cfg.rebalance_band)
    fired = [r.split()[0] for r in t.reasons if r.startswith(("R1 red flag accepted", "R2"))]
    if problems:
        return Decision(proposed, "NO_TRADE", fired + ["R3"], t.reasons + problems, current)
    return Decision(proposed, proposed, fired, t.reasons, t.exposure if proposed != "HOLD" else current)
