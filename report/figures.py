"""Figures for the report: the workflow diagram and the holdout results."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

BLUE, GREY, INK, QUIET, LIGHT = "#1f5fa8", "#9a9a9a", "#222222", "#555555", "#dddddd"


def _box(ax, x, y, w, h, title, body, llm=False):
    edge = BLUE if llm else "#777777"
    face = "#e8eef6" if llm else "white"
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.8", fc=face, ec=edge, lw=1.3 if llm else 0.9))
    ax.text(x + w / 2, y + h - 2.3, title, ha="center", va="top", fontsize=6.3, weight="bold", color=BLUE if llm else INK)
    ax.text(x + w / 2, y + h - 5.4, body, ha="center", va="top", fontsize=5.2, color=QUIET, linespacing=1.3)


def _arrow(ax, a, b, label=None, lx=None, ly=None):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=7, color="#555555", lw=0.8, shrinkA=0, shrinkB=0))
    if label:
        ax.text(lx, ly, label, fontsize=5.0, color=QUIET, ha="center", style="italic")


def workflow_diagram(path: Path) -> Path:
    """Two lanes (prices, filings) that meet only in the coded risk rules."""
    fig, ax = plt.subplots(figsize=(7.2, 2.25), dpi=220)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 34)
    ax.axis("off")
    w, h = 12.4, 12.5
    xs = [0.5 + i * (w + 1.85) for i in range(7)]
    up, lo = 19.5, 2.0
    _box(ax, xs[0], up, w, h, "Daily prices", "Yahoo Finance:\nstock, SPY,\n^IRX T-bill yield")
    _box(ax, xs[1], up, w, h, "Indicators", "60-day volatility;\nRSI, MACD, trend\nas LLM context")
    _box(ax, xs[0], lo, w, h, "SEC filings", "EDGAR 8-K, 10-Q,\n10-K; accepted\nto the second")
    _box(ax, xs[1], lo, w, h, "Point-in-time", "accepted by 16:00\nNew York,\n≤ 100 days old")
    _box(ax, xs[2], lo, w, h, "A: extract facts", "≤ 8 facts per\nfiling, each with\na verbatim quote", llm=True)
    _box(ax, xs[3], lo, w, h, "Verify + mark", "quote found in\nfiling? NEW ≤ 7\ndays; REPEAT", )
    _box(ax, xs[4], lo, w, h, "B: veto check", "severe negative\nsurprise? 4 states,\nconfidence, ids", llm=True)
    _box(ax, xs[5], lo, w, up + h - lo, "Risk rules", "R2 size:\n5 % ÷ 60-day\nvolatility, ≤ 100 %\n\nR1 veto:\nconfident YES on\nNEW fact → 0 %\n\nR3 NO_TRADE:\nbad or stale input")
    _box(ax, xs[6], up, w, h, "Decision", "BUY, SELL, HOLD,\nNO_TRADE;\n10-point band")
    _box(ax, xs[6], lo, w, h, "Simulation", "next open, 10 bp\na side; cash earns\nT-bill; vs B&H")
    mid_up, mid_lo = up + h / 2, lo + h / 2
    for i in (0,):
        _arrow(ax, (xs[i] + w, mid_up), (xs[i + 1], mid_up))
    for i in range(0, 4):
        _arrow(ax, (xs[i] + w, mid_lo), (xs[i + 1], mid_lo))
    _arrow(ax, (xs[4] + w, mid_lo), (xs[5], mid_lo))
    _arrow(ax, (xs[1] + w, mid_up), (xs[5], mid_up), "60-day volatility", (xs[3] + w / 2), mid_up + 0.8)
    ax.plot([xs[4] + w / 2, xs[4] + w / 2], [mid_up, lo + h + 0.6], color="#555555", lw=0.8)
    _arrow(ax, (xs[4] + w / 2, mid_up - 0.01), (xs[4] + w / 2, lo + h), "market context", xs[4] + w / 2 - 4.6, (mid_up + lo + h) / 2 - 0.4)
    _arrow(ax, (xs[5] + w, mid_up), (xs[6], mid_up))
    _arrow(ax, (xs[6] + w / 2, up), (xs[6] + w / 2, lo + h))
    ax.text(50, 33.2, "Shaded blue = LLM call (gpt-oss:120b, temperature 0, JSON schema); all other steps are deterministic code. Runs weekly after the 16:00 close.",
            ha="center", va="center", fontsize=5.4, color=QUIET)
    fig.tight_layout(pad=0.1)
    fig.savefig(path)
    plt.close(fig)
    return path


def holdout_figure(path: Path, rows: list[dict]) -> Path:
    """Dumbbells per stock: total return and maximum drawdown, v6 vs buy-and-hold. rows: t, v6Ret, bhRet, v6Dd, bhDd (in %)."""
    rows = sorted(rows, key=lambda r: -r["bhRet"])
    n = len(rows)
    mean = {k: sum(r[k] for r in rows) / n for k in ("v6Ret", "bhRet", "v6Dd", "bhDd")}
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.2, 2.75), dpi=220, sharey=True)
    ys = list(range(n)) + [n + 0.6]
    labels = [r["t"] for r in rows] + ["Mean"]
    data = rows + [dict(t="Mean", **mean)]
    for ax, v6k, bhk, title in ((a1, "v6Ret", "bhRet", "Total return, Jul 2024 – Dec 2025"), (a2, "v6Dd", "bhDd", "Maximum drawdown")):
        for y, r in zip(ys, data):
            ax.plot([r[bhk], r[v6k]], [y, y], color=LIGHT, lw=2, zorder=1)
            ax.scatter([r[bhk]], [y], color=GREY, s=16, zorder=2)
            ax.scatter([r[v6k]], [y], color=BLUE, s=16, zorder=3)
            bold = "bold" if r["t"] == "Mean" else "normal"
            right = r[v6k] >= r[bhk]
            ax.text(r[v6k] + (1.6 if right else -1.6), y, f"{r[v6k]:+.1f}", va="center", ha="left" if right else "right", fontsize=5.3, color=BLUE, weight=bold)
            ax.text(r[bhk] + (-1.6 if right else 1.6), y, f"{r[bhk]:+.1f}", va="center", ha="right" if right else "left", fontsize=5.3, color=QUIET, weight=bold)
        ax.set_title(title, fontsize=7, loc="left")
        ax.grid(axis="x", alpha=0.25)
        ax.tick_params(labelsize=5.8, length=0)
        ax.axhline(n - 0.2, color=LIGHT, lw=0.8)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f} %"))
    a1.axvline(0, color="#888888", lw=0.7, zorder=0)
    a1.set_xlim(-38, 72)
    a2.set_xlim(-46, 3)
    a2.axvline(-10, color="#c0392b", lw=0.8, ls="--", zorder=0)
    a2.text(-10.6, -0.95, "10 % limit", fontsize=5.2, color="#c0392b", ha="right", va="center")
    a1.set_yticks(ys, labels)
    a1.set_ylim(n + 1.2, -1.3)
    handles = [plt.Line2D([], [], marker="o", color=BLUE, ls="", markersize=4), plt.Line2D([], [], marker="o", color=GREY, ls="", markersize=4)]
    fig.legend(handles, ["Workflow v6", "Buy-and-hold"], loc="lower center", ncol=2, fontsize=6, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(path)
    plt.close(fig)
    return path
