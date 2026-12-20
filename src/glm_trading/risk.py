"""Decision synthesis (code). Two rule sets share the same evidence and checks.

Workflow v8, `decide_on_news` (contrarian, the default):

    R1  buy          a week whose new facts are mostly negative: hold the stock with the whole account
    R2  sell         two good-news weeks in a row (weeks without news are skipped, bad news restarts the count)
    R3  severe veto  YES with confidence >= 0.6 that cites a NEW, non-REPEAT fact: no position. Ordinary bad news is
                     a chance to buy, a severe threat to the company is not
    R4  NO_TRADE     untrustworthy inputs: no order, exposure unchanged

Workflow v7, `decide`. Price rules decide direction, size and exit; the LLM can only veto.

    R1  trend gate        EMA(50) > EMA(200), else no position
    R2  overbought gate   RSI(14) > 70: no new entry; an existing position stays under R3
    R3  ATR sizing        exposure = min(100 %, 2 % / (3 x ATR(22) / close)); the rest in T-bills
    R4  Chandelier stop   close < 22-day high - 3 x ATR(22): no position. Checked weekly and stateless, so the
                          position returns once the close is back above the line and R1, R2 and R5 allow it
    R5  LLM event veto    YES with confidence >= 0.6 that cites a NEW, non-REPEAT filing fact: no position
    R6  NO_TRADE gate     untrustworthy inputs: no order, exposure unchanged. If only the LLM's input is
                          unusable, an exit by R1 or R4 still goes through: it needs no LLM answer

The Decision is the move from the current exposure to the target: BUY (raise), SELL (cut) or HOLD
(target within rebalance_band of the current exposure, so no order).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .config import Config
from .edgar import decision_cutoff

RULE_INPUTS = ("close", "ema50", "ema200", "rsi14", "atr22", "high22")


def is_new_fact(item: dict) -> bool:
    """A filing fact the market has not had a decision to price: from a NEW filing and not a REPEAT."""
    return item.get("kind") == "filing" and bool(item.get("new")) and not item.get("repeat_of")


def cites_new_fact(llm: dict | None, catalog: dict[str, dict]) -> bool:
    return bool(llm) and any(is_new_fact(catalog.get(e, {})) for e in llm["evidence_ids"])


def news_tone(catalog: dict[str, dict]) -> str | None:
    """This week's news: "bad" or "good" by the majority of its NEW, non-REPEAT facts, None if balanced or absent."""
    new = [item["direction"] for item in catalog.values() if is_new_fact(item)]
    balance = new.count("positive") - new.count("negative")
    return "good" if balance > 0 else "bad" if balance < 0 else None


def news_signal(tones: list[str | None], cfg: Config) -> str | None:
    """BUY, SELL or None from the weekly tones up to and including this week (oldest first)."""
    if tones and tones[-1] == "bad":
        return "BUY"
    since_bad = tones[len(tones) - tones[::-1].index("bad"):] if "bad" in tones else tones
    if cfg.sell_weeks_after_good is not None:
        return "SELL" if "good" in since_bad and len(since_bad) - 1 - since_bad.index("good") >= cfg.sell_weeks_after_good else None
    return "SELL" if since_bad.count("good") >= cfg.good_weeks_to_sell else None


def move(current: float, target: float, band: float) -> str:
    if target <= 0 < current:
        return "SELL"
    if current <= 0 < target:
        return "BUY"
    if round(abs(target - current), 4) <= band:
        return "HOLD"
    return "BUY" if target > current else "SELL"


def validation_problems(llm: dict | None, llm_needed: bool, day: date, catalog: dict[str, dict], cfg: Config) -> list[str]:
    """Everything that makes this week's LLM answer unusable (R6)."""
    if not llm_needed:
        return []
    if llm is None:
        return ["no valid LLM output"]
    problems = []
    if llm["ticker"].upper() != cfg.ticker:
        problems.append(f"ticker {llm['ticker']} != {cfg.ticker}")
    if llm["decision_date"] != day.isoformat():
        problems.append(f"decision_date {llm['decision_date']} != {day}")
    unknown = [e for e in llm["evidence_ids"] if e not in catalog]
    if unknown:
        problems.append(f"unknown evidence ids {unknown}")
    if llm["assessment"] == "YES" and not any(catalog.get(e, {}).get("kind") == "filing" for e in llm["evidence_ids"]):
        problems.append("YES without a cited filing fact")
    cutoff = decision_cutoff(day, cfg)
    for e in llm["evidence_ids"]:
        item = catalog.get(e, {})
        if item.get("kind") == "filing" and datetime.fromisoformat(item["accepted_utc"].replace("Z", "+00:00")) > cutoff:
            problems.append(f"{e} accepted after the {cutoff.isoformat()} cut-off")
    if llm["assessment"] == "UNCERTAIN" and any(is_new_fact(item) for item in catalog.values()):
        problems.append("LLM is UNCERTAIN about a NEW filing")
    return problems


@dataclass
class Decision:
    final: str
    fired: list[str]  # the rules that determined the outcome
    reasons: list[str]
    target: float  # exposure after execution (the current one for HOLD and NO_TRADE)


def decide(
    current: float,
    snap: dict,
    llm: dict | None,
    cfg: Config,
    price_problems: list[str],
    llm_problems: list[str],
    fresh: bool = False,
) -> Decision:
    """`current`: the exposure (share of equity in the stock) at the decision close.
    `fresh`: whether the LLM's answer cites a NEW, non-REPEAT filing fact (see cites_new_fact)."""
    undefined = [k for k in RULE_INPUTS if snap.get(k) is None]
    blocking = list(price_problems) + ([f"indicators undefined: {', '.join(undefined)}"] if undefined else [])
    if blocking:
        return Decision("NO_TRADE", ["R6"], [f"R6 {p}" for p in blocking], current)

    exits, reasons = _price_exits(snap, cfg)
    doubts = list(llm_problems)
    if doubts and not (exits and current > 0):
        return Decision("NO_TRADE", exits + ["R6"], reasons + [f"R6 {p}" for p in doubts], current)
    reasons += [f"R6 {p}, but the exit needs no LLM answer" for p in doubts]

    vetoed = not doubts and _event_veto(llm, fresh, cfg, reasons)
    blocked = exits + (["R5"] if vetoed else [])
    if not blocked and current <= 0 and snap["rsi14"] > cfg.rsi_overbought:
        reasons.append(f"R2 RSI(14) {snap['rsi14']:.0f} > {cfg.rsi_overbought:.0f}: no new entry")
        blocked = ["R2"]
    if blocked:
        target, fired = 0.0, blocked
    else:
        target, fired = _atr_size(snap, cfg, reasons), ["R3"]
    final = move(current, target, cfg.rebalance_band)
    return Decision(final, fired, reasons, current if final == "HOLD" else target)


def _price_exits(snap: dict, cfg: Config) -> tuple[list[str], list[str]]:
    """R1 and R4: the price conditions that rule out a position."""
    fired, reasons = [], []
    if snap["ema50"] <= snap["ema200"]:
        fired.append("R1")
        reasons.append(f"R1 EMA(50) {snap['ema50']:.2f} <= EMA(200) {snap['ema200']:.2f}: no uptrend, exposure 0%")
    stop = snap["high22"] - cfg.atr_multiple * snap["atr22"]
    if snap["close"] < stop:
        fired.append("R4")
        reasons.append(f"R4 close {snap['close']:.2f} < stop {stop:.2f} (22-day high {snap['high22']:.2f} - {cfg.atr_multiple:g} x ATR {snap['atr22']:.2f}): exposure 0%")
    return fired, reasons


def _event_veto(llm: dict | None, fresh: bool, cfg: Config, reasons: list[str], rule: str = "R5") -> bool:
    """R5 of v7, R3 of v8."""
    if not llm or llm["assessment"] != "YES":
        return False
    if llm["confidence"] < cfg.min_confidence:
        reasons.append(f"{rule} red flag ignored: confidence {llm['confidence']:.2f} < {cfg.min_confidence}")
        return False
    if not fresh:
        reasons.append(f"{rule} red flag ignored: it cites no NEW, non-REPEAT filing fact")
        return False
    reasons.append(f"{rule} red flag accepted (confidence {llm['confidence']:.2f}): exposure 0%")
    return True


def _atr_size(snap: dict, cfg: Config, reasons: list[str]) -> float:
    """R3."""
    stop_distance = cfg.atr_multiple * snap["atr22"] / snap["close"]
    target = round(min(cfg.max_exposure, cfg.risk_per_trade / stop_distance), 4)
    reasons.append(f"R3 {cfg.risk_per_trade:.0%} risk / ({cfg.atr_multiple:g} x ATR {snap['atr22'] / snap['close']:.1%}) = {target:.0%} exposure")
    return target


def decide_on_news(
    current: float, tones: list[str | None], llm: dict | None, cfg: Config, price_problems: list[str], llm_problems: list[str], fresh: bool = False
) -> Decision:
    """Workflow v8. `tones`: news_tone of every week so far, this week last."""
    problems = list(price_problems) + list(llm_problems)
    if problems:
        return Decision("NO_TRADE", ["R4"], [f"R4 {p}" for p in problems], current)
    reasons: list[str] = []
    signal = news_signal(tones, cfg)
    if _event_veto(llm, fresh, cfg, reasons, rule="R3"):
        target, fired = 0.0, ["R3"]
    elif signal == "BUY":
        target, fired = cfg.max_exposure, ["R1"]
        reasons.append("R1 bad-news week: hold the stock")
    elif signal == "SELL" and current > 0:
        target, fired = 0.0, ["R2"]
        reasons.append("R2 enough good news since the last bad news: sell")
    else:
        return Decision("HOLD", [], reasons + ["no signal: position unchanged"], current)
    final = move(current, target, cfg.rebalance_band)
    return Decision(final, fired, reasons, current if final == "HOLD" else target)
