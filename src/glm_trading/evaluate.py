"""Metrics, the look-ahead audit, figures and tables for a finished period run."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import Config
from .edgar import decision_cutoff, list_filings


def load_run(cfg: Config, period: str) -> tuple[list[dict], pd.DataFrame, pd.DataFrame, dict]:
    d = cfg.runs_dir / period
    records = [json.loads(line) for line in (d / "decisions.jsonl").read_text().splitlines()]
    eq = pd.read_csv(d / "equity.csv", index_col="date", parse_dates=["date"])
    trades = pd.read_csv(d / "trades.csv") if (d / "trades.csv").stat().st_size > 1 else pd.DataFrame()
    meta = json.loads((d / "run.json").read_text())
    return records, eq, trades, meta


def equity_metrics(eq: pd.Series, exposure: pd.Series | None = None) -> dict:
    rets = eq.pct_change().dropna()
    total = eq.iloc[-1] / eq.iloc[0] - 1
    vol = rets.std() * math.sqrt(252)
    sharpe = (rets.mean() / rets.std() * math.sqrt(252)) if rets.std() > 0 else float("nan")
    dd = (eq / eq.cummax() - 1).min()
    years = (pd.Timestamp(eq.index[-1]) - pd.Timestamp(eq.index[0])).days / 365.25
    ann = (1 + total) ** (1 / years) - 1 if years > 0 else float("nan")
    out = {"total_return": total, "ann_return": ann, "ann_volatility": vol, "sharpe": sharpe, "max_drawdown": dd}
    if exposure is not None:
        out["time_in_market"] = float((exposure > 0).mean())
        out["avg_exposure"] = float(exposure.mean())
    return out


def decision_stats(records: list[dict]) -> dict:
    final = pd.Series([r["final"] for r in records])
    proposed = pd.Series([r["proposed"] or "INVALID" for r in records])
    fired = pd.Series([",".join(r["rules_fired"]) or "-" for r in records])
    acted = [r for r in records if r["final"] in ("BUY", "SELL")]
    correct = [r for r in acted if (r["outcome_open_to_open"] > 0) == (r["final"] == "BUY")]
    return {
        "n_decisions": len(records),
        "final_counts": final.value_counts().to_dict(),
        "proposed_counts": proposed.value_counts().to_dict(),
        "rules_fired_counts": fired.value_counts().to_dict(),
        "llm_calls": sum(r["llm_called"] for r in records),
        "llm_valid_rate": sum(r["llm_ok"] for r in records if r["llm_called"]) / max(1, sum(r["llm_called"] for r in records)),
        "red_flags_raised": sum(bool(r["llm"] and r["llm"]["material_negative"]) for r in records),
        "red_flag_veto_weeks": sum("R1" in r["rules_fired"] for r in records),
        "volatility_rule_weeks": sum("R2" in r["rules_fired"] for r in records),
        "assessments": pd.Series([r["llm"].get("assessment", "-") for r in records if r["llm"]], dtype=object).value_counts().to_dict(),
        "event_types": pd.Series([r["llm"].get("event_type", "-") for r in records if r["llm"]], dtype=object).value_counts().to_dict(),
        "mean_target_exposure": float(pd.Series([r.get("target_exposure", 1.0 if r["final"] != "SELL" else 0.0) for r in records]).mean()),
        "buy_sell_directional_hits": f"{len(correct)}/{len(acted)}",
        "mean_confidence": float(pd.Series([r["llm"]["confidence"] for r in records if r["llm"]]).mean()),
    }


def lookahead_audit(records: list[dict], cfg: Config) -> list[str]:
    """Re-check every record: nothing used may post-date its decision cut-off. Empty list = clean."""
    filings = {f.accession: f for f in list_filings(cfg, cfg.history_start, cfg.data_end)}
    problems = []
    for r in records:
        day = datetime.fromisoformat(r["decision_date"]).date()
        cutoff = decision_cutoff(day, cfg)
        snap = r["snapshot"]
        if snap["price_date"] > r["decision_date"]:
            problems.append(f"{day}: stock bar {snap['price_date']} after decision date")
        if snap.get("market_date") and snap["market_date"] > r["decision_date"]:
            problems.append(f"{day}: market bar {snap['market_date']} after decision date")
        for acc in r["filings_visible"]:
            if filings[acc].accepted > cutoff:
                problems.append(f"{day}: filing {acc} visible before its acceptance")
        for e in (r["llm"] or {}).get("evidence_ids", []):
            acc = e.split(":")[0]
            if acc in filings and filings[acc].accepted > cutoff:
                problems.append(f"{day}: cited {e} accepted after cut-off")
        if r["execution_day"] <= r["decision_date"]:
            problems.append(f"{day}: executed on or before the decision date")
    return problems


def summarize(cfg: Config, period: str) -> dict:
    records, eq, trades, meta = load_run(cfg, period)
    exposure = eq["exposure"] if "exposure" in eq else eq["long"].astype(float)  # v1/v2 runs stored a long flag
    strat = equity_metrics(eq["strategy"], exposure)
    bh = equity_metrics(eq["buy_and_hold"].dropna())
    trade_stats = {}
    if not trades.empty:
        net = (trades["exit_price"] / trades["entry_price"]) * (1 - cfg.cost_per_side) ** 2 - 1
        trade_stats = {
            "n_trades": int(len(trades)),  # round trips from all cash to invested and back
            "orders": meta.get("orders"),
            "win_rate": float((net > 0).mean()),
            "avg_trade_net": float(net.mean()),
            "exit_reasons": trades["exit_reason"].value_counts().to_dict(),
        }
    else:
        trade_stats = {"n_trades": 0, "orders": meta.get("orders")}
    audit = lookahead_audit(records, cfg)
    summary = {
        "period": period,
        "evaluation": [meta["evaluation_start"], meta["evaluation_end"]],
        "strategy": strat,
        "buy_and_hold": bh,
        "trades": trade_stats,
        "decisions": decision_stats(records),
        "lookahead_audit_problems": audit,
        "net_interest": meta.get("net_interest"),
        "filings_extracted": meta["filings_extracted"],
    }
    out = cfg.runs_dir / period / "summary.json"
    out.write_text(json.dumps(summary, indent=2, default=float) + "\n")
    return summary


def figures(cfg: Config, period: str, out_dir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    records, eq, trades, _ = load_run(cfg, period)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7.2, 2.8), dpi=200)
    ax.plot(eq.index, eq["strategy"], label="LLM workflow", color="#1f5fa8", lw=1.6)
    ax.plot(eq.index, eq["buy_and_hold"], label="Buy-and-hold", color="#8a8a8a", lw=1.2, ls="--")
    marks = {"BUY": ("^", "#1a8f3c"), "SELL": ("v", "#c0392b"), "NO_TRADE": ("x", "#7f7f7f"), "HOLD": (".", "#1f5fa8")}
    for r in records:
        d = pd.Timestamp(r["decision_date"])
        y = eq["strategy"].asof(d) if d >= eq.index[0] else eq["strategy"].iloc[0]
        m, c = marks[r["final"]]
        ax.scatter([d], [y], marker=m, color=c, s=18, zorder=3)
    for name, (m, c) in marks.items():
        ax.scatter([], [], marker=m, color=c, s=18, label=name)
    ax.set_ylabel("Equity (USD)")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=6.5, ncol=3, loc="upper left", frameon=False)
    ax.tick_params(labelsize=7)
    fig.autofmt_xdate()
    fig.tight_layout()
    p = out_dir / f"equity_{period}.png"
    fig.savefig(p)
    plt.close(fig)
    return [p]
