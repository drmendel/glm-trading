"""Figure for the report: per-stock return and maximum drawdown on the holdout (vector PDF, LaTeX fonts)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

STRATEGY, BENCH, GUIDE = "#1f4e8c", "#9a9a9a", "#dedede"

plt.rcParams.update({
    "text.usetex": True,
    "font.family": "serif",
    "font.size": 8,
    "axes.titlesize": 8.5,
    "axes.linewidth": 0.5,
    "xtick.major.width": 0.5,
    "xtick.major.size": 2.5,
})


def holdout_figure(path: Path, rows: list[dict]) -> Path:
    """Dumbbells per stock, sorted by benchmark return. rows: t, ret, bh_ret, dd, bh_dd (percent)."""
    rows = sorted(rows, key=lambda r: -r["bh_ret"])
    n = len(rows)
    mean = {k: sum(r[k] for r in rows) / n for k in ("ret", "bh_ret", "dd", "bh_dd")}
    data = rows + [dict(t=r"\textbf{Mean}", **mean)]
    ys = list(range(n)) + [n + 0.7]
    fig, axes = plt.subplots(1, 2, figsize=(6.3, 2.6), sharey=True)
    panels = ((axes[0], "ret", "bh_ret", r"(a) Total return (\%)", (-44, 72)),
              (axes[1], "dd", "bh_dd", r"(b) Maximum drawdown (\%)", (-45, 4)))
    for ax, k, bk, title, lim in panels:
        for y, r in zip(ys, data):
            ax.plot([r[bk], r[k]], [y, y], color=GUIDE, lw=1.6, zorder=1, solid_capstyle="round")
            ax.scatter(r[bk], y, s=13, color=BENCH, zorder=2, lw=0)
            ax.scatter(r[k], y, s=13, color=STRATEGY, zorder=3, lw=0)
            right = r[k] >= r[bk]
            ax.text(r[k] + (1.8 if right else -1.8), y, f"{r[k]:+.1f}", va="center", ha="left" if right else "right", fontsize=6, color=STRATEGY)
            ax.text(r[bk] + (-1.8 if right else 1.8), y, f"{r[bk]:+.1f}", va="center", ha="right" if right else "left", fontsize=6, color="#555555")
        ax.set_title(title, loc="left")
        ax.set_xlim(*lim)
        ax.axhline(n - 0.15, color=GUIDE, lw=0.6)
        ax.grid(axis="x", color="#eeeeee", lw=0.5)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
    axes[0].axvline(0, color="#777777", lw=0.6, zorder=0)
    axes[1].axvline(-10, color="#b03a2e", lw=0.7, ls=(0, (3, 2)), zorder=0)
    axes[1].text(-11, -0.95, r"$-10\%$ limit", fontsize=6, color="#b03a2e", ha="right", va="center")
    axes[0].set_yticks(ys, [r["t"] for r in data])
    axes[0].set_ylim(n + 1.3, -1.4)
    handles = [plt.Line2D([], [], marker="o", ls="", color=STRATEGY, markersize=3.5), plt.Line2D([], [], marker="o", ls="", color=BENCH, markersize=3.5)]
    fig.legend(handles, ["Workflow", "Buy-and-hold"], loc="lower center", ncol=2, frameon=False, fontsize=7)
    fig.tight_layout(rect=(0, 0.06, 1, 1), w_pad=1.5)
    fig.savefig(path)
    plt.close(fig)
    return path
