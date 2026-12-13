"""Figures for the report: workflow diagram and equity curves."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

BLUE, GREY, GREEN, RED, ORANGE = "#1f5fa8", "#6b6b6b", "#1a8f3c", "#c0392b", "#d9822b"


def workflow_diagram(path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.2, 2.05), dpi=220)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 30)
    ax.axis("off")
    boxes = [
        (1, 17, "1  Ingest +\nvalidate", "Yahoo OXY, CL=F\nSEC EDGAR filings\n(accepted ≤ 16:00 NY)", "code"),
        (18, 17, "2  Indicators", "RSI14, SMA20,\nSMA200, WTI vs\nits SMA200 (lag 1d)", "code"),
        (35, 17, "3  Evidence\nextraction", "per filing: ≤8 facts\nverbatim quotes\nverified in code", "llm"),
        (52, 17, "4  Fundamental\ncheck", "material negative?\nconfidence, cited\nfact ids (Red Flag)", "llm"),
        (69, 17, "5  Decision\nrules", "long by default\nR1 conf ≥ 0.6, R2 risk-\noff, dip, R3 veto", "code"),
        (86, 17, "6  Execute +\nevaluate", "next open, 100%\nlong or cash\n10 bp per side", "code"),
    ]
    for x, y, title, body, kind in boxes:
        color = BLUE if kind == "llm" else GREY
        ax.add_patch(FancyBboxPatch((x, y - 15), 13.5, 27, boxstyle="round,pad=0.4,rounding_size=1.2", fc="white", ec=color, lw=1.3))
        ax.text(x + 6.75, y + 8.2, title, ha="center", va="center", fontsize=6.6, weight="bold", color=color)
        ax.text(x + 6.75, y - 5.5, body, ha="center", va="center", fontsize=5.3, color="#222222", linespacing=1.35)
    for x in (14.9, 31.9, 48.9, 65.9, 82.9):
        ax.add_patch(FancyArrowPatch((x, 17), (x + 2.6, 17), arrowstyle="-|>", mutation_scale=7, color="#444444", lw=0.9))
    ax.text(50, 0.4, "blue = LLM stage (gpt-oss:120b, OE GenAI, temperature 0, JSON schema)    grey = deterministic code", ha="center", fontsize=5.6, color="#444444")
    fig.tight_layout(pad=0.1)
    fig.savefig(path)
    plt.close(fig)
    return path


MARKS = {"BUY": ("^", GREEN), "SELL": ("v", RED), "NO_TRADE": ("x", "#7f7f7f")}


def equity_figure(path: Path, panels: list[dict]) -> Path:
    """Each panel: title, eq (strategy + buy_and_hold columns), records, optional extra=(label, equity series)."""
    fig, axes = plt.subplots(1, len(panels), figsize=(7.2, 2.6), dpi=220, gridspec_kw={"width_ratios": [len(p["eq"]) for p in panels]})
    axes = list(axes) if len(panels) > 1 else [axes]
    for ax, p in zip(axes, panels):
        eq = p["eq"]
        base = eq["strategy"].iloc[0]
        ax.plot(eq.index, eq["buy_and_hold"] / eq["buy_and_hold"].iloc[0] * 100, color=GREY, lw=1.0, ls="--")
        if p.get("extra") is not None:
            ex = p["extra"]
            ax.plot(ex.index, ex / ex.iloc[0] * 100, color=ORANGE, lw=1.0)
        ax.plot(eq.index, eq["strategy"] / base * 100, color=BLUE, lw=1.4)
        for r in p["records"]:
            if r["final"] not in MARKS:
                continue
            d = pd.Timestamp(r["decision_date"])
            y = (eq["strategy"].asof(d) if d >= eq.index[0] else base) / base * 100
            m, c = MARKS[r["final"]]
            ax.scatter([d], [y], marker=m, color=c, s=16, zorder=3, lw=0.8)
        ax.set_title(p["title"], fontsize=7.2)
        ax.grid(alpha=0.25)
        ax.tick_params(labelsize=6)
        for lab in ax.get_xticklabels():
            lab.set_rotation(30)
    axes[0].set_ylabel("Equity (start = 100)", fontsize=6.5)
    handles = [plt.Line2D([], [], color=BLUE, lw=1.4), plt.Line2D([], [], color=GREY, lw=1.0, ls="--"), plt.Line2D([], [], color=ORANGE, lw=1.0)]
    labels = ["Workflow v2", "Buy-and-hold", "Workflow v1 (first iteration)"]
    for name, (m, c) in MARKS.items():
        handles.append(plt.Line2D([], [], marker=m, color=c, ls="", markersize=4))
        labels.append(f"v2 {name}")
    fig.legend(handles, labels, loc="lower center", ncol=6, fontsize=5.8, frameon=False)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(path)
    plt.close(fig)
    return path
