"""The report's charts (vector PDF, LaTeX text). Each function draws one figure from run data."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from glm_trading.config import DEV, TEST, Config
from glm_trading.indicators import ema, rsi

WORKFLOW, BENCH, LLM, INK, MUTED, GRID, PALE = "#257de0", "#8a8a8a", "#6a4ce2", "#191919", "#666666", "#e8e8e8", "#d9d9d9"
TREND = "#eb6834"
BUY, SELL, NO_TRADE = "#008a17", "#ec4647", "#f2a600"
EVENTS = {"BUY": ("^", BUY), "SELL": ("v", SELL), "NO_TRADE": ("s", NO_TRADE)}
WIDTH = 6.9

plt.rcParams.update({
    "text.usetex": True, "text.latex.preamble": r"\usepackage[T1]{fontenc}\usepackage{lmodern}\usepackage{sansmath}\sansmath\renewcommand{\familydefault}{\sfdefault}",
    "font.family": "sans-serif", "font.size": 8, "axes.linewidth": 0.5,
    "xtick.major.width": 0.5, "ytick.major.width": 0, "xtick.major.size": 2.5, "ytick.major.size": 0,
    "text.color": INK, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
})


def _clean(ax, grid: bool = True) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    if grid:
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.set_axisbelow(True)


def _save(fig, path: Path) -> None:
    fig.savefig(path)
    plt.close(fig)


def _heading(ax, text: str) -> None:
    ax.set_title(text, loc="left", fontsize=8, color=INK, pad=4)


def _quarters(ax) -> None:
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))


def _markers(ax, records: list[dict], start=None, end=None) -> None:
    for label, (marker, fill) in EVENTS.items():
        hit = [(pd.Timestamp(r["decision_date"]), r["snapshot"]["close"]) for r in records if r["final"] == label]
        hit = [h for h in hit if (start is None or h[0] >= start) and (end is None or h[0] <= end)]
        if hit:
            ax.scatter(*zip(*hit), marker=marker, s=30, color=fill, edgecolors="white", linewidths=0.7, zorder=5,
                       label=label.replace("_", r"\_"))


def timeline_figure(path: Path, ticker: str, filings: list[pd.Timestamp], n_decisions: int) -> None:
    """Which data exists when: filings by acceptance date, prompt development, test, and the model's knowledge cutoff."""
    fig, ax = plt.subplots(figsize=(WIDTH, 1.3))
    start, end = pd.Timestamp("2023-06-15"), pd.Timestamp("2026-01-12")
    cutoff = pd.Timestamp(Config().llm_knowledge_cutoff)
    bars = [(3, start, pd.Timestamp(TEST.last_decision), PALE, "since January 2021", INK),
            (1, pd.Timestamp(DEV.first_decision), pd.Timestamp(DEV.last_decision), PALE, "KO, PEP, KDP", INK),
            (0, pd.Timestamp(TEST.first_decision), pd.Timestamp(TEST.last_decision), WORKFLOW, f"{ticker}, then KO, PEP, KDP: {n_decisions} weeks", "white")]
    for y, a, b, color, text, ink in bars:
        ax.barh(y, b - a, left=a, height=0.56, color=color)
        middle = a + (min(b, cutoff) - a) / 2 if a < cutoff else a + (b - a) / 2  # never on the cutoff line
        ax.text(middle, y, text, ha="center", va="center", color=ink, fontsize=7.5)
    ax.scatter(filings, [2] * len(filings), marker="|", s=75, color=INK, linewidths=1.0)
    ax.axvline(cutoff, color=LLM, lw=1, ls=(0, (3, 2)), ymax=0.93)
    ax.text(cutoff, 3.62, "model's training data ends", color=LLM, ha="center", va="bottom", fontsize=7.5)
    ax.set_yticks([3, 2, 1, 0], ["Daily prices (Yahoo)", f"{ticker} filings (SEC)", "Prompt development", "Test"], color=INK)
    ax.set_xlim(start, end)
    ax.set_ylim(-0.5, 3.6)
    _clean(ax, grid=False)
    _quarters(ax)
    fig.subplots_adjust(left=0.185, right=0.975, top=0.86, bottom=0.155)
    _save(fig, path)


def news_figure(path: Path, bars: pd.DataFrame, equity: pd.DataFrame, records: list[dict]) -> None:
    """Price with trend averages and decisions, the tone of each week's filings, and RSI; shaded while the stock is held."""
    fig, (top, mid, low) = plt.subplots(3, 1, figsize=(WIDTH, 2.95), sharex=True, gridspec_kw={"height_ratios": [3, 0.55, 1], "hspace": 0.42})
    span = slice(equity.index[0], equity.index[-1])
    close = bars["Close"]
    for ax in (top, mid, low):
        ax.fill_between(equity.index, 0, 1, where=equity["exposure"] > 0, step="post", transform=ax.get_xaxis_transform(),
                        color=WORKFLOW, alpha=0.10, lw=0, label="stock held" if ax is top else None)
    top.plot(close[span], color=INK, lw=1.0, label="close")
    top.plot(ema(close, 50)[span], color=WORKFLOW, lw=1.0, label="EMA(50)")
    top.plot(ema(close, 200)[span], color=BENCH, lw=1.0, ls=(0, (4, 2)), label="EMA(200)")
    _markers(top, records)
    _heading(top, r"Price (\$)")
    top.legend(ncol=7, frameon=False, fontsize=7, loc="lower right", bbox_to_anchor=(1.0, 0.985), handlelength=1.4, handletextpad=0.4, columnspacing=1.1, borderaxespad=0)
    for tone, color, marker in (("good", BUY, "o"), ("bad", SELL, "X")):
        days = [pd.Timestamp(r["decision_date"]) for r in records if r["news_tone"] == tone]
        mid.scatter(days, [0] * len(days), color=color, marker=marker, s=38, edgecolors="white", linewidths=0.6, label=f"{tone} news")
    mid.set_yticks([])
    mid.set_ylim(-1, 1)
    _heading(mid, "News in new filings")
    mid.legend(ncol=2, frameon=False, fontsize=7, loc="lower right", bbox_to_anchor=(1.0, 0.93), handletextpad=0.2, columnspacing=1.1, borderaxespad=0)
    low.plot(rsi(close)[span], color=INK, lw=0.8)
    low.axhline(70, color=BENCH, lw=0.8)
    low.axhline(30, color=BENCH, lw=0.8)
    low.set_ylim(15, 90)
    low.set_yticks([30, 70])
    _heading(low, "RSI(14)")
    for ax in (top, mid, low):
        _clean(ax, grid=ax is top)
    low.set_xlim(equity.index[0], equity.index[-1])
    _quarters(low)
    fig.subplots_adjust(left=0.045, right=0.975, top=0.935, bottom=0.07)
    _save(fig, path)


def results_figure(path: Path, curves: list[tuple[str, str, pd.Series]]) -> None:
    """Growth of the initial capital and the fall from its last peak. `curves`: name, colour, daily value."""
    fig, (top, low) = plt.subplots(2, 1, figsize=(WIDTH, 2.8), sharex=True, gridspec_kw={"height_ratios": [1.7, 1], "hspace": 0.3})
    ends, worst = [], []
    for name, color, value in curves:
        fall = (value / value.cummax() - 1) * 100
        top.plot(value / 1000, color=color, lw=1.4)
        low.plot(fall, color=color, lw=1.0)
        low.plot(fall.idxmin(), fall.min(), "o", color=color, ms=4, mec="white", mew=0.7, zorder=5)
        ends.append((value.iloc[-1] / 1000, rf"\textbf{{{name}}}" + "\n" + rf"\${value.iloc[-1]:,.0f}", color))
        worst.append((fall.min(), rf"\textbf{{{name}}}: ${fall.min():.1f}$\,\%", color))
    last = curves[0][2].index[-1]
    _end_labels(top, last, ends, gap=1.35)
    _end_labels(low, last, worst, gap=6.5)
    _heading(top, r"Value of \$10{,}000 (thousand \$)")
    _heading(low, r"Fall from the last peak (\%); right: the worst")
    for ax in (top, low):
        _clean(ax)
    low.set_xlim(curves[0][2].index[0], last)
    _quarters(low)
    fig.subplots_adjust(left=0.045, right=0.80, top=0.93, bottom=0.08)
    _save(fig, path)


def _end_labels(ax, x, labels: list[tuple[float, str, str]], gap: float) -> None:
    """Names at the right end of the lines, pushed up until `gap` apart, each with a dash in the line's colour."""
    at = None
    for value, text, color in sorted(labels):
        at = value if at is None else max(value, at + gap)
        ax.annotate("", (x, at), xytext=(11, 0), textcoords="offset points", annotation_clip=False,
                    arrowprops={"arrowstyle": "-", "color": color, "lw": 1.6, "shrinkA": 0, "shrinkB": 3})
        ax.annotate(text, (x, at), xytext=(14, 0), textcoords="offset points", va="center", fontsize=7.2, annotation_clip=False)


def robustness_figure(path: Path, stocks: list[tuple[str, float, float]], variants: list[tuple[str, float]], bills: float) -> None:
    """Left: the same rule on each stock against holding it. Right: the main stock under other readings of the rule."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH, 1.75), gridspec_kw={"width_ratios": [1, 1.12]})
    label = lambda ax, v, y: ax.annotate(rf"${v * 100:+.0f}$\,\%", (v, y), xytext=(3 if v >= 0 else -3, 0), textcoords="offset points",
                                         ha="left" if v >= 0 else "right", va="center", fontsize=7,
                                         bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.6})
    for y, (name, rule, hold) in enumerate(reversed(stocks)):
        for dy, v, color, text in ((0.19, rule, WORKFLOW, "news rule"), (-0.19, hold, BENCH, "buy-and-hold")):
            left.barh(y + dy, v, height=0.34, color=color, label=text if y == 0 else None)
            label(left, v, y + dy)
    left.set_yticks(range(len(stocks)), [n for n, _, _ in reversed(stocks)], color=INK)
    left.legend(frameon=False, fontsize=7, loc="lower right", bbox_to_anchor=(1.02, 0.97), ncol=2, handlelength=1, handletextpad=0.4, columnspacing=1, borderaxespad=0)
    _heading(left, "Return by stock")
    for y, (name, v) in enumerate(reversed(variants)):
        right.barh(y, v, height=0.5, color=WORKFLOW, alpha=1.0 if y == len(variants) - 1 else 0.45)
        label(right, v, y)
    right.set_yticks(range(len(variants)), [n for n, _ in reversed(variants)], color=INK)
    _heading(right, f"{stocks[0][0]}: other readings of the rule")
    for ax in (left, right):
        ax.axvline(bills, color=TREND, lw=0.9, ls=(0, (3, 2)), zorder=0)
        _clean(ax, grid=False)
        ax.spines["bottom"].set_visible(False)
        ax.set_xticks([])
        ax.axvline(0, color=MUTED, lw=0.6)
        lo, hi = ax.get_xlim()
        ax.set_xlim(lo - 0.14 * (hi - lo), hi + 0.14 * (hi - lo))
    fig.subplots_adjust(left=0.065, right=0.985, top=0.88, bottom=0.02, wspace=0.62)
    _save(fig, path)
