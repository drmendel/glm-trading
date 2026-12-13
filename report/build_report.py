"""Builds report/report.docx (editable) and report/report.pdf from the committed run outputs.

Usage:  python report/build_report.py      (needs LibreOffice `soffice` on PATH for the PDF)
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = ROOT / "runs"
sys.path.insert(0, str(HERE))
from figures import equity_figure, workflow_diagram  # noqa: E402

REPO_URL = "https://github.com/drmendel/glm-trading"


# ---------------------------------------------------------------- data
def load(version: str, period: str):
    d = RUNS / version / period
    s = json.loads((d / "summary.json").read_text())
    recs = [json.loads(l) for l in (d / "decisions.jsonl").read_text().splitlines()]
    eq = pd.read_csv(d / "equity.csv", index_col="date", parse_dates=["date"])
    return s, recs, eq


def pct(x, d=1):
    return f"{x * 100:+.{d}f}%"


def evidence_stats(folder: Path, accessions=None):
    facts = rejected = n = 0
    for p in sorted(folder.glob("*.json")):
        e = json.loads(p.read_text())
        if accessions is not None and e["filing_id"] not in accessions:
            continue
        n += 1
        facts += len(e["facts"])
        rejected += len(e["rejected"])
    return n, facts, rejected


def trend_agreement_v1(recs):
    """v1: weeks with the close clearly above/below SMA20 and SMA50, and how often the position followed that trend."""
    agree = clear = cited = 0
    for r in recs:
        s = r["snapshot"]
        above = s["close"] > s["sma20"] and s["close"] > s["sma50"]
        below = s["close"] < s["sma20"] and s["close"] < s["sma50"]
        long_after = {"BUY": True, "SELL": False}.get(r["final"], r["position_before"].startswith("LONG"))
        if above or below:
            clear += 1
            agree += long_after == above
        cited += any(not i.startswith(("M:", "O:")) for i in (r["llm"] or {}).get("evidence_ids", []))
    return agree, clear, cited


def influence_v2(recs):
    joined = [" | ".join(r["reasons"]) for r in recs]
    return {
        "flags": sum(bool(r["llm"] and r["llm"]["material_negative"]) for r in recs),
        "flags_ignored_r1": sum("ignored" in j for j in joined),
        "flag_caused_risk_off": sum("plus fundamental red flag" in j for j in joined),
        "risk_off": sum("R2 risk-off" in j for j in joined),
        "dip_override": sum("overrides risk-off" in j for j in joined),
        "r3": sum("R3" in r["rules_fired"] for r in recs),
        "calls": sum(r["llm_called"] for r in recs),
    }


# ---------------------------------------------------------------- docx helpers
def set_cell_bg(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _runs(p, text, size, bold=False, italic=False, color=None):
    """Supports **bold** segments inside text."""
    for i, part in enumerate(text.split("**")):
        if not part:
            continue
        r = p.add_run(part)
        r.font.size = Pt(size)
        r.bold = bold or (i % 2 == 1)
        r.italic = italic
        if color:
            r.font.color.rgb = RGBColor.from_string(color)


def para(doc, text="", size=9.5, bold=False, italic=False, space_after=3, align=None, color=None):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.05
    if align:
        p.alignment = align
    _runs(p, text, size, bold, italic, color)
    return p


def heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.bold = True
    r.font.size = Pt(11)
    r.font.color.rgb = RGBColor(0x1F, 0x5F, 0xA8)


def bullets(doc, items, size=9.5):
    for it in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.line_spacing = 1.05
        _runs(p, it, size)


def table(doc, header, rows, widths, size=8):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        _runs(c.paragraphs[0], h, size, bold=True)
        set_cell_bg(c, "E8EEF6")
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            _runs(cells[i].paragraphs[0], str(v), size)
    t.autofit = False
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    t._tbl.tblPr.append(layout)
    for i, w in enumerate(widths):
        t.columns[i].width = Cm(w)
    for row in t.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)
            for p in row.cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(0)
    doc.add_paragraph().paragraph_format.space_after = Pt(1)
    return t


def caption(doc, text):
    para(doc, text, size=8, italic=True, space_after=4, color="444444")


def short(text, n=300):
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + " …"


# ---------------------------------------------------------------- build
def build() -> Path:
    s1, recs1, eq1 = load("v1", "test")
    s1d = json.loads((RUNS / "v1" / "design_v1" / "summary.json").read_text())
    s2d, recs2d, eq2d = load("v2", "design")
    s2t, recs2t, eq2t = load("v2", "test")
    filings = json.loads((ROOT / "data" / "edgar" / "filings.json").read_text())["filings"]
    run2t = json.loads((RUNS / "v2" / "test" / "run.json").read_text())
    n_ev, facts, rej = evidence_stats(RUNS / "v2" / "evidence", set(run2t["filings_extracted"]))
    n_ev1, facts1, rej1 = evidence_stats(RUNS / "v1" / "evidence_v1")
    agree1, clear1, cited1 = trend_agreement_v1(recs1)
    inf = influence_v2(recs2t)
    n_tests = sum(p.read_text().count("\ndef test_") for p in (ROOT / "tests").glob("test_*.py"))
    cache = ROOT / "data" / "cache" / "OXY.csv"
    n_bars = len(pd.read_csv(cache)) if cache.exists() else None

    figdir = HERE / "figures"
    figdir.mkdir(exist_ok=True)
    wf = workflow_diagram(figdir / "workflow.png")
    # 2026 comparison on v1's frozen test window: v2 (in-sample) and v1 against buy-and-hold.
    w = eq2d.loc[eq1.index[0] : eq1.index[-1]]
    eqf = equity_figure(
        figdir / "equity.png",
        [
            {"title": "Untouched Test Period, Jul 2024 – Dec 2025 (v2 frozen)", "eq": eq2t, "records": recs2t},
            {"title": "2026: v1 test vs v2", "eq": w, "records": [r for r in recs2d if r["decision_date"] >= str(w.index[0].date())], "extra": eq1["strategy"]},
        ],
    )

    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(1.8)
    sec.top_margin = sec.bottom_margin = Cm(1.5)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(9.5)

    st, bh = s2t["strategy"], s2t["buy_and_hold"]
    beat = st["total_return"] > bh["total_return"]
    para(doc, "An LLM-Assisted Weekly Decision Workflow for Occidental Petroleum (OXY)", size=15, bold=True, space_after=1, color="1F5FA8")
    para(
        doc,
        "Final semester project · Generative Language Models in Stock Trading · MSc Business Informatics, Óbuda University · "
        f"Pathway C (Programming) · Code, data and full prompts: {REPO_URL}",
        size=8.5,
        italic=True,
        space_after=6,
        color="444444",
    )

    heading(doc, "Summary")
    para(
        doc,
        "This project builds and critically examines a repeatable workflow in which a large language model reads Occidental Petroleum's SEC filings and, together with "
        "price trends, the WTI oil price and explicit rules, makes one invested-or-cash decision per week. A first version, in which the LLM chose the trade itself, "
        f"returned {pct(s1['strategy']['total_return'])} against {pct(s1['buy_and_hold']['total_return'])} for buy-and-hold on its frozen test (July–November 2026): "
        "the model acted like a timid moving-average rule. The second version, redesigned from published evidence, stays invested by default, lets rules handle timing "
        "and uses the LLM only to raise verified fundamental red flags. "
        f"On an untouched test window of {s2t['decisions']['n_decisions']} weekly decisions (July 2024 – December 2025) it returned **{pct(st['total_return'])}** "
        f"against **{pct(bh['total_return'])}** for buy-and-hold (maximum drawdown {pct(st['max_drawdown'])} versus {pct(bh['max_drawdown'])}), "
        f"{'beating' if beat else 'trailing'} the baseline. Every input is timestamped, every decision is logged with its evidence, and an automated audit found "
        f"{len(s2t['lookahead_audit_problems'])} look-ahead violations.",
    )

    heading(doc, "1  Objective, asset and decision horizon")
    para(
        doc,
        "**Purpose.** Assess whether an LLM reading OXY's SEC filings, combined with price trends, the oil price and explicit risk rules, makes better weekly long/flat "
        "decisions than buy-and-hold, without look-ahead bias. Nothing is traded live; the emphasis is on traceable, testable decisions. "
        "**Asset.** Occidental Petroleum (NYSE: OXY, SEC CIK 797468), an oil producer whose share price is driven mainly by crude oil. "
        "**Decisions.** BUY, SELL, HOLD or NO_TRADE, made after the 16:00 New York close on the last trading day of each week and executed at the next open. "
        "The strategy is long-only and holds either 100% OXY or 100% cash; NO_TRADE leaves the position unchanged. The decision horizon is one week.",
    )

    heading(doc, "2  Data and source dates")
    table(
        doc,
        ["Source", "Content used", "Point-in-time rule", "Coverage"],
        [
            ["Yahoo Finance, OXY", "Daily open, high, low, close", "Bars dated ≤ Decision Date (its 16:00 close is known)", f"2023-07-03 → 2026-11-30{f', {n_bars} validated bars' if n_bars else ''}"],
            ["Yahoo Finance, CL=F", "WTI front-month futures, daily close", "Bars dated < Decision Date (Yahoo's close may be set after 16:00 NY)", "Same window"],
            ["SEC EDGAR", "8-K with EX-99 press releases; MD&A of 10-Q / 10-K (≤ 60,000 characters)", "acceptanceDateTime (UTC, to the second) ≤ 16:00 NY on the Decision Date; ≤ 100 days old", f"{len(filings)} filings, {filings[0]['accepted_utc'][:10]} → {filings[-1]['accepted_utc'][:10]}"],
        ],
        [3.0, 4.4, 5.8, 4.2],
    )
    para(
        doc,
        "Prices are validated on download (missing values, inconsistent high/low, gaps, outliers) and again before every decision (data older than three days is stale). "
        "Filings are accepted only if CIK, ticker and company name match. No news API is used: the brief's requirement for financial text is met by filings, whose "
        "SEC acceptance time proves when they became public. Yahoo data are not committed (licence); SEC texts and all model inputs and outputs are.",
    )

    heading(doc, "3  Workflow and tools")
    doc.add_picture(str(wf), width=Cm(17.3))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption(doc, "Figure 1. Weekly workflow (version 2). Stages 3 and 4 are LLM calls; every other stage, including all checks, is deterministic Python code.")
    para(
        doc,
        "The workflow is a Python package (pandas, yfinance, requests, BeautifulSoup, openai client, jsonschema) with a command-line interface. The LLM is "
        "**gpt-oss:120b** on Óbuda University's OE GenAI platform (OpenAI-compatible API, temperature 0, strict JSON schema). Its knowledge cutoff, June 2024, precedes "
        "every decision date used, so the model cannot remember later prices or events. Every request and response is stored under a hash of its content; replay mode "
        "re-runs a whole period from this cache without network access and reproduces the logs byte for byte. This matters because the endpoint is **not deterministic** "
        f"even at temperature 0. {n_tests} automated tests cover indicators, the 16:00 cut-off, holiday weeks, stale data, identity checks, every rule, costs, the LLM "
        "retry logic and an end-to-end run with a scripted fake model.",
    )

    heading(doc, "4  Prompt design")
    para(
        doc,
        "**Stage 3, evidence extraction (one call per filing).** The prompt restricts the model to one company and one filing, declares the filing text to be data, not "
        "instructions (a prompt-injection guard), forbids knowledge from memory and asks for at most eight price-relevant facts, each with a category, a direction and a "
        "contiguous **verbatim quote**. Code searches the filing for every quote and discards facts whose quote is not found, separating verified source facts from "
        f"model interpretation. In the Test Period {rej} of {facts + rej} extracted facts from {n_ev} filings failed this check.",
    )
    para(
        doc,
        "**Stage 4, fundamental check (one call per week with visible facts).** The prompt explains that the workflow stays invested by default and asks a single question: "
        "do the listed facts show a material negative fundamental development (guidance or dividend cut, impairment, liquidity stress, legal blow, value-destroying deal)? "
        "It lists what does not count (routine items, results in line, prices that merely follow oil), asks for a probability-style confidence (0.5 = cannot tell) and "
        "requires the cited fact ids, which code validates. All prompts are versioned files, hashed and frozen before each test run.",
    )

    heading(doc, "5  First iteration and what it taught")
    para(
        doc,
        "In version 1 the LLM saw indicators (RSI, SMA20/50, ATR, oil changes) and facts and chose BUY/SELL/HOLD/NO_TRADE itself; a stop-loss at 2×ATR and a 5:1 target "
        "limited each trade. Two prompt revisions on its design period fixed real failures: quote verification first rejected "
        f"{rej1} of {facts1 + rej1} facts because the model joined passages with “…”, and an id format instruction once made the model wrap ids in brackets, so that the "
        f"validation veto blocked most decisions. On its frozen test (21 weeks, July–November 2026) it returned {pct(s1['strategy']['total_return'])} versus "
        f"{pct(s1['buy_and_hold']['total_return'])} for buy-and-hold, invested only {s1['strategy']['time_in_market']:.0%} of the time. In {agree1} of {clear1} clear-trend "
        f"weeks its position simply followed the moving averages, although {cited1} of 21 rationales cited filing facts: fluent text, no independent signal.",
    )
    para(
        doc,
        "This matches the literature. Fast moving-average timing on a single stock lags buy-and-hold in rising markets (Zakamulin 2017; Faber 2007 needs slow filters); "
        "LLM trading agents are “too cautious when risk is rewarded” and do not beat buy-and-hold in bull regimes (FINSABER, Li et al., KDD 2026); fixed stop-losses "
        "lower expected returns without momentum (Kaminski & Lo 2014); and weekly losers tend to rebound, especially without fundamental news (Lehmann 1990; "
        "Da, Liu & Schaumburg 2014). Version 2 applies these findings and keeps the workflow simple.",
    )

    heading(doc, "6  Version 2: indicators and decision rules")
    table(
        doc,
        ["Rule", "Definition", "Purpose"],
        [
            ["Default", "Target position is LONG unless Risk-off holds", "Earn the equity premium; avoid the timid-agent trap"],
            ["R1 confidence gate", "An LLM Red Flag counts only with confidence ≥ 0.6", "Ignore weak or uncertain text signals"],
            ["R2 Risk-off", "Close < SMA200 and close < SMA20, confirmed by WTI < its own SMA200 or by a Red Flag → FLAT", "Exit only confirmed, sustained downtrends"],
            ["Oversold dip", "RSI14 ≤ 35 and no Red Flag overrides Risk-off → stay or become LONG", "A fall without fundamental cause tends to rebound"],
            ["Re-entry", "Risk-off ends when the close regains SMA20 or the confirmation disappears", "Exit slowly, re-enter fast"],
            ["R3 validation veto", "Invalid JSON after one retry, wrong ticker or date, unknown or post-cut-off fact id, Red Flag without evidence, stale or invalid prices → NO_TRADE", "Never act on unverifiable inputs"],
        ],
        [3.0, 8.9, 5.5],
    )
    para(
        doc,
        "Indicators: RSI(14) (Wilder), SMA(20) and SMA(200) of OXY, and WTI relative to its own SMA(200) using the previous day's close. Indicator code is checked "
        "against hand calculations in the tests. Orders fill at the next open with 0.10% cost per side; equity is marked at each close; dividends are ignored for both "
        "strategy and buy-and-hold. The design period for version 2 was April–November 2026, the data already inspected while building version 1; no rule was tuned to its returns.",
    )

    heading(doc, "7  Example decisions (Test Period)")
    rows = []
    for r in pick_examples(recs2t):
        llm = r["llm"] or {}
        sn = r["snapshot"]
        flag = "–" if not r["llm_called"] else f"{'yes' if llm.get('material_negative') else 'no'} ({llm.get('confidence', 0):.2f})"
        rows.append(
            [
                r["decision_date"],
                f"{sn['close']} / {sn['sma20']} / {sn['sma200']}",
                f"{sn['rsi14']}",
                "weak" if sn["oil_sma200"] and sn["oil_close"] < sn["oil_sma200"] else "strong",
                flag,
                r["final"],
                short("; ".join(r["reasons"]) or "default: stay invested", 150),
                pct(r["outcome_open_to_open"]),
            ]
        )
    table(doc, ["Date", "Close / SMA20 / SMA200", "RSI", "WTI", "Red flag (conf.)", "Final", "Rules applied", "Next week"], rows, [1.7, 2.6, 1.0, 1.1, 1.8, 1.5, 6.3, 1.4], size=7.2)
    caption(doc, "Table 1. Test Period weeks chosen to show an exit, a re-entry and the rules at work. The full log, with the facts and rationales the model produced, is runs/v2/test/decisions.jsonl.")

    heading(doc, "8  Historical evaluation and results")
    rows = []
    for label, s in (
        ("v1 design, Apr–Jun 2026 (first prompts)", s1d),
        ("v1 frozen test, Jul–Nov 2026", s1),
        ("v2 design, Apr–Nov 2026 (in-sample)", s2d),
        ("v2 frozen test, Jul 2024 – Dec 2025", s2t),
    ):
        a, b, tr = s["strategy"], s["buy_and_hold"], s["trades"]
        rows.append(
            [
                label,
                str(s["decisions"]["n_decisions"]),
                f"{pct(a['total_return'])} / {pct(b['total_return'])}",
                f"{pct(a['max_drawdown'])} / {pct(b['max_drawdown'])}",
                f"{a['sharpe']:.2f} / {b['sharpe']:.2f}",
                f"{a['time_in_market']:.0%}",
                str(tr["n_trades"]),
            ]
        )
    table(doc, ["Run", "Weeks", "Return: workflow / B&H", "Max drawdown", "Sharpe (ann.)", "Invested", "Round trips"], rows, [5.3, 1.2, 3.0, 3.0, 2.2, 1.4, 1.4], size=7.6)
    caption(doc, "Table 2. Workflow versus buy-and-hold (B&H) over identical windows, after 0.10% costs per side. Only the two frozen tests are out-of-sample evidence.")
    doc.add_picture(str(eqf), width=Cm(17.3))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption(doc, "Figure 2. Equity (start = 100). Left: version 2 on the untouched Test Period, with its trades. Right: July–November 2026, where version 1 was tested and version 2 is in-sample.")
    for text in results_text(s2t, recs2t, inf):
        para(doc, text)
    trades2t = pd.read_csv(RUNS / "v2" / "test" / "trades.csv")
    if not (s2t["strategy"]["total_return"] > s2t["buy_and_hold"]["total_return"]):
        para(doc, whipsaw_text(recs2t, trades2t))

    heading(doc, "9  Look-ahead bias and other threats")
    bullets(
        doc,
        [
            "**Model memory:** gpt-oss:120b's knowledge ends in June 2024; the version 2 test starts in July 2024 and the version 1 test in July 2026.",
            "**Unseen test data:** the 2024–2025 window was not inspected while designing either version; its prompts and rules were hashed and frozen first, then it was run once. The July–November 2026 window was inspected and is labelled in-sample for version 2.",
            "**Text timing:** filings are timed by SEC acceptance to the second. A filing accepted at 16:15 on a Friday (10 July 2026) was invisible that day and first used a week later; a unit test pins this case.",
            "**Price timing:** OXY's close is used only on its own date, oil's close is lagged one day, and orders fill at the next open.",
            f"**Audit:** an independent check re-reads every logged decision and verifies that no bar, filing or cited fact post-dates its cut-off: {len(s2t['lookahead_audit_problems'])} problems in the version 2 test, {len(s2d['lookahead_audit_problems'])} in its design run.",
        ],
    )

    heading(doc, "10  Limitations")
    bullets(
        doc,
        [
            f"{s2t['decisions']['n_decisions']} weekly decisions and {s2t['trades']['n_trades']} round trips are still a small sample; one oil cycle cannot represent other regimes, and the result is not statistically significant.",
            "The redesign used published evidence and the inspected 2026 data; the 2024–2025 result is the only clean test of version 2.",
            "Filings are sparse; market news between filings is invisible. Long documents are truncated, and facts with non-verbatim quotes are dropped.",
            "The LLM is not deterministic; results are reproducible only through the stored responses. One model only. Its confidence values are not calibrated: it often reported high confidence together with “no red flag”, i.e. confidence in its answer rather than the requested probability.",
            "The continuous CL=F series jumps at contract rolls; dividends, taxes and slippage beyond 10 basis points are ignored.",
        ],
    )

    heading(doc, "11  Conclusions")
    para(doc, conclusion_text(s1, s2t, inf, agree1, clear1))

    out = HERE / "report.docx"
    doc.save(out)
    return out


def pick_examples(recs):
    """An exit, a re-entry, a dip override and a red flag, as available (at most four, in date order)."""
    chosen = []

    def first(pred):
        for r in recs:
            if pred(r) and r not in chosen:
                chosen.append(r)
                return

    first(lambda r: r["final"] == "SELL")
    first(lambda r: r["final"] == "BUY" and r["decision_date"] > recs[0]["decision_date"])
    first(lambda r: any("overrides" in x for x in r["reasons"]))
    first(lambda r: r["llm"] and r["llm"]["material_negative"])
    first(lambda r: r["final"] == "NO_TRADE")
    return sorted(chosen[:4], key=lambda r: r["decision_date"])


def whipsaw_text(recs, trades):
    if trades.empty:
        return ""
    net = trades["exit_price"] / trades["entry_price"] * 0.999**2 - 1
    days = (pd.to_datetime(trades["exit_day"]) - pd.to_datetime(trades["entry_day"])).dt.days
    below = sum(r["snapshot"]["sma200"] is not None and r["snapshot"]["close"] < r["snapshot"]["sma200"] for r in recs)
    oil_weak = sum(r["snapshot"]["oil_sma200"] is not None and r["snapshot"]["oil_close"] < r["snapshot"]["oil_sma200"] for r in recs)
    dip_buys = sum(r["final"] == "BUY" and any("overrides" in x for x in r["reasons"]) for r in recs)
    return (
        f"**Where the gap came from.** OXY closed below its 200-day average in {below} of {len(recs)} weeks and WTI was below its own in {oil_weak}: a persistent downtrend "
        "in which a slow rule should have stayed in cash. Instead the fast re-entry (close back above SMA20) and the oversold-dip override kept buying back in: "
        f"{len(trades)} round trips with a median holding time of {days.median():.0f} days, {dip_buys} of them opened by the dip rule, an average result of "
        f"{pct(net.mean())} per trade after costs and {(net > 0).mean():.0%} winners. These whipsaws, the false alarms of fast signals that Goulding, Harvey and "
        "Mazzoleni (2023) warn about, cost more than the downtrend protection saved. The rules were fixed before the test, so this is an honest negative result, "
        "not something to tune away on the same data."
    )


def results_text(s, recs, inf):
    st, bh, dec, tr = s["strategy"], s["buy_and_hold"], s["decisions"], s["trades"]
    diff = st["total_return"] - bh["total_return"]
    exits = ", ".join(f"{k} {v}" for k, v in tr.get("exit_reasons", {}).items()) or "none"
    first = (
        f"**Version 2 on the untouched Test Period.** The workflow {'outperformed' if diff > 0 else 'underperformed'} buy-and-hold by {abs(diff) * 100:.1f} percentage points "
        f"({pct(st['total_return'])} versus {pct(bh['total_return'])}; annualised {pct(st['ann_return'])} versus {pct(bh['ann_return'])}), with "
        f"{'lower' if st['ann_volatility'] < bh['ann_volatility'] else 'higher'} volatility ({st['ann_volatility']:.0%} versus {bh['ann_volatility']:.0%}) and a "
        f"{'smaller' if st['max_drawdown'] > bh['max_drawdown'] else 'larger'} maximum drawdown ({pct(st['max_drawdown'])} versus {pct(bh['max_drawdown'])}). "
        f"It was invested {st['time_in_market']:.0%} of the time and made {tr['n_trades']} round trips (exits: {exits}). "
        f"BUY and SELL decisions pointed the right way for the following week in {dec['buy_sell_directional_hits']} cases."
    )
    second = (
        f"**What the LLM contributed.** It was called in {inf['calls']} of {len(recs)} weeks and returned schema-valid output for {dec['llm_valid_rate']:.0%} of them. "
        f"It raised a red flag in {inf['flags']} weeks; R1 discarded {inf['flags_ignored_r1']} of them for low confidence. Risk-off held in {inf['risk_off']} weeks, "
        f"{inf['flag_caused_risk_off']} of them confirmed only by a red flag (the rest by weak oil), and the oversold-dip rule overrode risk-off {inf['dip_override']} times, "
        f"a decision that depends on the LLM finding no fundamental cause. The validation veto (R3) fired {inf['r3']} times. "
        + (
            "No exit depended on the LLM alone, so the performance difference comes from the trend and oil rules; the LLM's role is a narrow, auditable veto."
            if inf["flag_caused_risk_off"] == 0
            else f"In {inf['flag_caused_risk_off']} week(s) the LLM's red flag was the deciding confirmation for being in cash, so its contribution is visible but small next to the trend and oil rules."
        )
    )
    return first, second


def conclusion_text(s1, s2t, inf, agree1, clear1):
    st, bh = s2t["strategy"], s2t["buy_and_hold"]
    beat = st["total_return"] > bh["total_return"]
    lower_dd = st["max_drawdown"] > bh["max_drawdown"]
    v1_beat = s1["strategy"]["total_return"] > s1["buy_and_hold"]["total_return"]
    if not beat and not v1_beat:
        verdict = (
            f"Neither version beat buy-and-hold on its frozen test (v1 {pct(s1['strategy']['total_return'])} versus {pct(s1['buy_and_hold']['total_return'])}; "
            f"v2 {pct(st['total_return'])} versus {pct(bh['total_return'])}). Version 1 was too timid in a rising market; version 2's fast re-entry rules whipsawed in a "
            "falling one. Both outcomes match published base rates: simple single-stock timing rarely beats buy-and-hold over short windows, and LLM agents have not shown "
            "robust alpha (FINSABER). "
        )
    else:
        verdict = (
            f"On the untouched 2024–2025 window version 2 {'beat' if beat else 'did not beat'} buy-and-hold ({pct(st['total_return'])} versus {pct(bh['total_return'])}) "
            f"and {'reduced' if lower_dd else 'did not reduce'} the maximum drawdown. "
        )
    return (
        "An LLM can be placed inside a trading workflow so that every weekly decision is reproducible, traceable to timestamped sources and vetoable by code. "
        f"Letting the model choose trades directly produced a timid trend follower (agreement with a moving-average rule in {agree1} of {clear1} clear-trend weeks). "
        "Restricting it to reading filings for fundamental red flags made its role narrow and measurable, while simple rules handled timing. "
        + verdict
        + "The most valuable components were the least glamorous: SEC acceptance times with a 16:00 cut-off, verbatim quote checks, cited evidence ids, the validation "
        "veto, frozen prompts and a test window nobody had looked at. They turned two disappointing results into trustworthy ones. Next steps: slower re-entry "
        "rules validated on other stocks before any new test, more stocks and longer windows, a second model, a timestamped news source, and an ablation without the LLM."
    )


def to_pdf(docx: Path) -> Path:
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)], check=True, capture_output=True)
    return docx.with_suffix(".pdf")


if __name__ == "__main__":
    d = build()
    print(d, to_pdf(d))
