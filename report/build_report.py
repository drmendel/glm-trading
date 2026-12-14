"""Builds report/report.docx (editable) and report/report.pdf, the 3-5 page project report, from the committed run outputs.

Usage:  pip install -e '.[report]' && python report/build_report.py      (needs LibreOffice `soffice` on PATH for the PDF)

Every result is read from runs/ and data/. The research tables (2003 - June 2024) are printed by research/v5_research.py and
research/v6_research.py and documented in docs/WORKFLOW.md section 8; the memorization probe by research/memorization_probe.py
(docs/WORKFLOW.md section 4). Their numbers are copied into RESEARCH and PROBE below.
"""

from __future__ import annotations

import json
import statistics as st
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = ROOT / "runs"
sys.path.insert(0, str(HERE))
from figures import holdout_figure, workflow_diagram  # noqa: E402

REPO_URL = "https://github.com/drmendel/glm-trading"
HOLDOUT = ["PG", "CL", "KMB", "GIS", "HSY", "MO", "MNST", "WMT", "COST"]
DEV = ["COKE", "KO", "PEP"]

# research/v6_research.py, median of 12 staples, 2003 - June 2024 (docs/WORKFLOW.md 8.1 and 8.2)
RESEARCH = [
    ["v5: market volatility, up to 150 % (Moreira & Muir 2017)", "10.4 %", "0.60", "−44 %", "0 %"],
    ["Buy-and-hold", "8.9 %", "0.55", "−43 %", "1 %"],
    ["Leverage only above the 200-day average (Gayed & Bilello 2016)", "8.4 %", "0.52", "−46 %", "–"],
    ["Downside volatility (Wang & Yan 2021)", "8.8 %", "0.52", "−47 %", "–"],
    ["Drawdown control, 10 % floor (Grossman & Zhou 1993)", "1.5 %", "0.30", "−13 %", "71 %"],
    ["Volatility target 8 %", "5.5 %", "0.65", "−17 %", "45 %"],
    ["**v6: volatility target 5 % (chosen)**", "**4.1 %**", "**0.74**", "**−11 %**", "**86 %**"],
]
# research/memorization_probe.py (docs/WORKFLOW.md 4)
PROBE = [
    ["COKE close on 2023-12-29 (control, before the cutoff)", "$928.40", "$30.45"],
    ["COKE close on 2025-12-31", "$153.30", "$34.56"],
    ["COKE price return in 2025", "+21.7 %", "about +4.5 %"],
    ["10-for-1 stock split, March 2025", "yes", "\"no record\""],
]


# ---------------------------------------------------------------- data
def summary(workflow: str, ticker: str, period: str = "test") -> dict:
    return json.loads((RUNS / workflow / ticker / period / "summary.json").read_text())


def decisions(workflow: str, ticker: str, period: str = "test") -> list[dict]:
    return [json.loads(l) for l in (RUNS / workflow / ticker / period / "decisions.jsonl").read_text().splitlines()]


def fact(workflow: str, ticker: str, fact_id: str) -> tuple[dict, dict]:
    acc, fid = fact_id.split(":")
    ev = json.loads((RUNS / workflow / ticker / "evidence" / f"{acc}.json").read_text())
    return ev, next(f for f in ev["facts"] if f["id"] == fid)


def pct(x, d=1, sign=True):
    return f"{x * 100:{'+' if sign else ''}.{d}f} %".replace("-", "−")


def holdout_stats() -> dict:
    v6 = {t: summary("v6", t) for t in HOLDOUT}
    nv = {t: summary("v6", t, "test_no_llm_veto") for t in HOLDOUT}
    v5 = {t: summary("v5", t) for t in HOLDOUT}
    cal = lambda x: x["ann_return"] / abs(x["max_drawdown"])
    m = lambda d, f: st.mean(f(s) for s in d.values())
    out = {
        "v6": v6, "nv": nv, "v5": v5,
        "ret": m(v6, lambda s: s["strategy"]["total_return"]), "bh_ret": m(v6, lambda s: s["buy_and_hold"]["total_return"]),
        "nv_ret": m(nv, lambda s: s["strategy"]["total_return"]), "v5_ret": m(v5, lambda s: s["strategy"]["total_return"]),
        "sharpe": m(v6, lambda s: s["strategy"]["sharpe"]), "bh_sharpe": m(v6, lambda s: s["buy_and_hold"]["sharpe"]),
        "nv_sharpe": m(nv, lambda s: s["strategy"]["sharpe"]), "v5_sharpe": m(v5, lambda s: s["strategy"]["sharpe"]),
        "dd": m(v6, lambda s: s["strategy"]["max_drawdown"]), "bh_dd": m(v6, lambda s: s["buy_and_hold"]["max_drawdown"]),
        "nv_dd": m(nv, lambda s: s["strategy"]["max_drawdown"]), "v5_dd": m(v5, lambda s: s["strategy"]["max_drawdown"]),
        "calmar": m(v6, lambda s: cal(s["strategy"])), "bh_calmar": m(v6, lambda s: cal(s["buy_and_hold"])),
        "nv_calmar": m(nv, lambda s: cal(s["strategy"])), "v5_calmar": m(v5, lambda s: cal(s["strategy"])),
        "exposure": m(v6, lambda s: s["strategy"]["avg_exposure"]),
        "wins": sum(v6[t]["strategy"]["total_return"] > v6[t]["buy_and_hold"]["total_return"] for t in HOLDOUT),
        "v5_wins": sum(v5[t]["strategy"]["total_return"] > v5[t]["buy_and_hold"]["total_return"] for t in HOLDOUT),
        "within10": sum(v6[t]["strategy"]["max_drawdown"] >= -0.10 for t in HOLDOUT),
        "worst": min(HOLDOUT, key=lambda t: v6[t]["strategy"]["max_drawdown"]),
        "bh_worst": min(HOLDOUT, key=lambda t: v6[t]["buy_and_hold"]["max_drawdown"]),
        "nv_worst": min(HOLDOUT, key=lambda t: nv[t]["strategy"]["max_drawdown"]),
        "audit": sum(len(v6[t]["lookahead_audit_problems"]) for t in HOLDOUT),
    }
    calls = assess = None
    calls, nt, vetoes = 0, 0, []
    assess = {}
    for t in HOLDOUT:
        d = v6[t]["decisions"]
        calls += d["llm_calls"]
        nt += d["final_counts"].get("NO_TRADE", 0)
        for k, v in d["assessments"].items():
            assess[k] = assess.get(k, 0) + v
        vetoes += [r for r in decisions("v6", t) if any("R1 red flag accepted" in x for x in r["reasons"])]
    out.update(calls=calls, no_trade=nt, assess=assess, vetoes=vetoes)
    return out


def evidence_counts() -> tuple[int, int, int]:
    n = [len(json.loads((ROOT / "data" / "edgar" / t / "filings.json").read_text())["filings"]) for t in DEV + HOLDOUT]
    return min(n), max(n), sum(n)


def n_tests() -> int:
    """Number of tests pytest collects (parametrised cases included)."""
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT, capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[-1].split()[0])


def prompt_line(name: str, start: str) -> str:
    """The first line of a prompt file that starts with `start` (after indentation), verbatim."""
    text = (ROOT / "src" / "glm_trading" / "prompts" / name).read_text()
    return next(l.strip() for l in text.splitlines() if l.strip().startswith(start))


# ---------------------------------------------------------------- docx helpers
def set_cell_bg(cell, hex_color):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().append(shd)


def _runs(p, text, size, bold=False, italic=False, color=None, mono=False):
    """Supports **bold** and `code` segments inside text."""
    for i, part in enumerate(text.split("**")):
        for j, seg in enumerate(part.split("`")):
            if not seg:
                continue
            code = mono or j % 2 == 1
            r = p.add_run(seg)
            r.font.size = Pt(size - (1.5 if code and not mono else 0))
            r.bold = bold or (i % 2 == 1)
            r.italic = italic
            if code:
                r.font.name = "Consolas"
            if color:
                r.font.color.rgb = RGBColor.from_string(color)


def para(doc, text="", size=9.5, bold=False, italic=False, space_after=3, color=None, mono=False, indent=None):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    _runs(p, text, size, bold, italic, color, mono)
    return p


def heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(1.5)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.bold = True
    r.font.size = Pt(10.5)
    r.font.color.rgb = RGBColor(0x1F, 0x5F, 0xA8)


def bullets(doc, items, size=9.5):
    for it in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(0.5)
        p.paragraph_format.line_spacing = 1.0
        _runs(p, it, size)


def table(doc, header, rows, widths, size=7.5):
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
    for k, row in enumerate(t.rows):
        for i, w in enumerate(widths):
            row.cells[i].width = Cm(w)
            for p in row.cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.0
                p.paragraph_format.keep_with_next = k < len(t.rows) - 1  # keep a short table on one page
    doc.add_paragraph().paragraph_format.space_after = Pt(0)
    return t


def caption(doc, text):
    para(doc, text, size=7.5, italic=True, space_after=3, color="444444")


def excerpt(doc, *lines):
    for i, line in enumerate(lines):
        para(doc, line, size=7.5, mono=True, indent=0.5, space_after=3 if i == len(lines) - 1 else 1.5, color="333333")


def picture(doc, path, width_cm):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.add_run().add_picture(str(path), width=Cm(width_cm))


# ---------------------------------------------------------------- build
def build() -> Path:
    H = holdout_stats()
    fmin, fmax, ftotal = evidence_counts()
    tests = n_tests()
    figdir = HERE / "figures"
    figdir.mkdir(exist_ok=True)
    for old in figdir.glob("*.png"):
        old.unlink()
    wf = workflow_diagram(figdir / "workflow.png")
    hf = holdout_figure(
        figdir / "holdout.png",
        [
            {"t": t, "v6Ret": H["v6"][t]["strategy"]["total_return"] * 100, "bhRet": H["v6"][t]["buy_and_hold"]["total_return"] * 100,
             "v6Dd": H["v6"][t]["strategy"]["max_drawdown"] * 100, "bhDd": H["v6"][t]["buy_and_hold"]["max_drawdown"] * 100}
            for t in HOLDOUT
        ],
    )

    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(1.7)
    sec.top_margin = sec.bottom_margin = Cm(1.4)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(9.5)
    W = 17.6  # text width, cm

    para(doc, "An LLM-Assisted Weekly Workflow for Consumer-Staples Stocks: Filing-Based Veto and Volatility Targeting", size=14, bold=True, space_after=1, color="1F5FA8")
    para(doc, "Final semester project · Generative Language Models in Stock Trading · MSc Business Informatics, Óbuda University · Pathway C (Programming) · "
              f"Code, data, run logs and full prompts: {REPO_URL}", size=8, italic=True, space_after=5, color="444444")

    heading(doc, "Summary")
    para(doc,
         "A large language model (LLM) reads a company's own SEC filings, extracts quoted facts that code verifies, and once a week judges whether a new filing is a "
         "severe negative surprise. Coded rules decide the position: a 5 % volatility target sizes the stock, a confident LLM red flag vetoes it for a week, and "
         "untrustworthy inputs give NO_TRADE. The main asset is Coca-Cola Consolidated (COKE). The rules were chosen on 2003 – June 2024 prices, the success tests "
         "were committed in advance, and the frozen workflow ran once on nine consumer-staples stocks never used in development, July 2024 – December 2025, with a "
         f"model whose training data ends in June 2024. Result: maximum drawdown within 10 % on **{H['within10']} of 9** stocks (mean {pct(H['dd'])} vs "
         f"{pct(H['bh_dd'])} for buy-and-hold), mean return **{pct(H['ret'])}** vs {pct(H['bh_ret'])}, Sharpe {H['sharpe']:.2f} vs {H['bh_sharpe']:.2f}. "
         "The return edge comes from a window in which most staples fell; in strong rises v6 earns much less than buy-and-hold, and the LLM veto had no measurable "
         "effect on return.")

    heading(doc, "1  Objective, asset and decision horizon")
    para(doc,
         "**Purpose.** Hold a single stock with a better risk-adjusted return than buy-and-hold and a maximum drawdown of about 5–10 %, using an LLM only where it "
         "can add verified information: reading dated company filings. Nothing is traded live. **Asset.** Coca-Cola Consolidated, Inc. (Nasdaq: COKE, SEC CIK 317540), "
         "the largest US Coca-Cola bottler; The Coca-Cola Company (KO) and PepsiCo (PEP) served as further development stocks, and nine other staples "
         f"({', '.join(HOLDOUT)}) as the untouched holdout. **Decisions.** BUY (raise exposure), SELL (cut it), HOLD (no order) or NO_TRADE (inputs untrustworthy, "
         "position unchanged), made after the 16:00 New York close on the last trading day of each week and executed at the next open; horizon one week. "
         "The position is long-only, 0–100 % of equity in the stock, the rest in 13-week T-bills; no shorting, no borrowing.")

    heading(doc, "2  Data and source dates")
    table(doc, ["Source", "Content used", "Availability time (point-in-time rule)", "Coverage"], [
        ["Yahoo Finance (yfinance): stock, SPY", "Daily open, high, low, close, volume (split-adjusted)", "the 16:00 close of that day; bars dated ≤ decision date", "2021-01-04 → 2026-11-30"],
        ["Yahoo Finance: ^IRX", "13-week T-bill yield", "same", "same"],
        ["SEC EDGAR API", "8-K/8-K/A main document + every Exhibit 99; MD&A of 10-Q and 10-K (≤ 60,000 characters)",
         "acceptanceDateTime to the second ≤ 16:00 New York on the decision date; ≤ 100 days old", f"from 2023-07-01; {fmin}–{fmax} filings per company, {ftotal} in all"],
    ], [3.3, 4.6, 5.6, 4.1])
    para(doc,
         "Prices are validated before use (no gaps over 4 days, no missing or non-positive values, High/Low consistent, latest bar ≤ 3 days old); a failure gives NO_TRADE. "
         "The SEC record must carry the configured CIK, ticker and company name. News, transcripts and analyst estimates were deliberately not used: their publication "
         "time cannot be verified to the second for free. Filings are committed to the repository (public domain); prices are downloaded by `glm-trading fetch`.")

    heading(doc, "3  Workflow and tools")
    picture(doc, wf, W)
    caption(doc, "Figure 1. Weekly workflow v6. Prices and filings meet only in the coded risk rules; the LLM never sets a position.")
    para(doc,
         "**Tools.** Python 3.11+, pandas/NumPy (indicators, simulation), yfinance, requests + Beautiful Soup/lxml (EDGAR), the openai client against the Óbuda "
         "University OE GenAI platform (OpenAI-compatible API, model `gpt-oss:120b`, knowledge cutoff June 2024), jsonschema, matplotlib, pytest. Separate modules for "
         "ingestion (`prices.py`, `edgar.py`), validation, indicators, evidence, LLM interface, risk rules, simulation and evaluation; one command line, `glm-trading`.")

    heading(doc, "4  Indicators")
    para(doc,
         "Code computes from bars up to the decision close: **60-day volatility** (annualised standard deviation of daily returns; drives rule R2), **200-day average** "
         "(close above/below), **RSI(14)**, **MACD histogram**, 1-month return, distance from the 52-week high, relative volume, and SPY versus its 200-day average. "
         "All but volatility are context for the LLM only: on 2000 – June 2024 data for 12 staples, the rank correlation of RSI, Bollinger z-score, momentum and "
         "distance from the 200-day average with next week's return was about −0.06, too weak to pay 10 bp per trade, while volatility predicted next month's "
         "volatility with +0.50. The 200-day average and RSI were verified by hand in unit tests.")

    heading(doc, "5  Prompt design")
    para(doc,
         "Two LLM stages with fixed, versioned prompts (`src/glm_trading/prompts/`, full text in the repository), temperature 0, a JSON schema enforced by the API and "
         "validated again by code, one corrective retry, then failure without a crash (→ R3). Every call is cached by a SHA-256 of model, messages and schema, so each "
         "run replays exactly; prompts were frozen by hash before the holdout run.")
    para(doc,
         "**Stage A, evidence extraction (one call per filing).** The filing text is wrapped in `<filing>` tags and declared DATA, not instructions (prompt-injection "
         "boundary). The model returns at most 8 price-relevant facts, each with an id, a one-sentence statement with its number and period (figures of an earlier "
         "period must start with \"Earlier period:\"), a category, a direction, and a **verbatim quote of 5–30 words**. Code searches the filing for every quote and "
         "discards facts it cannot find, so each usable fact is a verified source fact, cited as `<SEC accession>:<id>`. Verbatim excerpt:")
    excerpt(doc, prompt_line("evidence_system.md", "1. The filing text"), prompt_line("evidence_system.md", '- "quote"'))
    para(doc,
         "**Stage B, fundamental veto (one call per week).** The model receives seven market-context lines computed by code (each with an id such as `M:RSI14`) and "
         "every verified fact visible at the decision time; code marks facts from filings of the last 7 days as NEW, and a NEW fact as REPEAT when all its dollar "
         "amounts already appeared in an earlier filing. The system prompt works in three steps: (1) relevance: only NEW, non-REPEAT facts can support a red flag; "
         "(2) one event type (operating results, guidance, capital return, financing, M&A, legal/regulatory, accounting, management, other, none); (3) one of four "
         "states, YES / NO / UNCERTAIN / NOT_RELEVANT, with YES restricted to a closed list (guidance cut, a decline the company calls significant, large impairment or "
         "restatement, major legal blow, loss of a major customer or territory, going-concern or liquidity doubt, a per-share dividend cut, abrupt CEO/CFO exit) and "
         "buybacks, debt-financed payouts and ordinary variation explicitly excluded. Confidence is defined as the probability that an analyst would call it a severe "
         "negative surprise; the model must not use memory, must cite exact ids, and writes at most three sentences of rationale. Verbatim excerpts of the system "
         "prompt and the last line of the user message:")
    excerpt(doc, prompt_line("fundamental_system.md", '- "YES"'), prompt_line("fundamental_system.md", "- capital_return events"),
            prompt_line("fundamental_user.md", "Facts marked NEW"))
    para(doc, "Output: {ticker, decision_date, event_type, assessment, confidence, evidence_ids, rationale}. Code checks ticker, date and every cited id before use.")

    heading(doc, "6  Risk rules and decision synthesis")
    table(doc, ["Rule", "Definition (code, `risk.py`)"], [
        ["**R2** volatility target (sizing)", "target exposure = min(100 %, 5 % ÷ stock's 60-day volatility); rest in T-bills. Example: volatility 20 % → 25 % in the stock."],
        ["**R1** fundamental veto", "target = 0 % for the week if the LLM answers YES with confidence ≥ 0.6 and cites a NEW, non-REPEAT filing fact; otherwise logged as ignored."],
        ["**R3** data veto → NO_TRADE", "stale or invalid prices; no valid LLM answer after the retry; wrong ticker or date; an invented id; a red flag without a filing fact; evidence accepted after the cut-off."],
        ["Order band", "BUY or SELL only if the target differs from the current exposure by more than 10 points (or to enter/exit fully); otherwise HOLD."],
    ], [3.8, 13.8])
    para(doc,
         "**Uncertainty** is reported three ways: the four-state assessment, the defined confidence, and NO_TRADE. **Simulation and costs:** $10,000; fills at the next "
         "open; **10 bp transaction cost on every traded dollar, both ways**; cash earns the T-bill yield. **Baseline:** buy-and-hold from the first to the last "
         "execution open with the same costs. Prices are not dividend-adjusted for either side.")

    heading(doc, "7  Point-in-time controls and look-ahead bias")
    para(doc,
         "Only information public at 16:00 New York on the decision date is visible; execution is at the next open. An automated audit checks every logged decision "
         f"(no bar after the decision date, no visible or cited filing accepted after the cut-off, no execution on or before it): {H['audit']} violations on the holdout. "
         "The model cannot remember the outcome: every LLM decision falls after its June 2024 cutoff, and the pipeline refuses decision dates on or before "
         "2024-06-30. A probe forcing best guesses about COKE confirmed it knows neither the prices nor the 2025 events:")
    table(doc, ["Question to the model", "Truth", "Model's forced guess"], PROBE, [9.0, 3.6, 5.0])

    heading(doc, "8  Example decisions with supporting evidence")
    _examples(doc)

    heading(doc, "9  Historical evaluation")
    para(doc,
         "(1) **Research, prices only, no LLM:** 20 candidate rules from the literature on 12 staples, 2003 – June 2024, with costs, over the whole period and "
         "non-overlapping 3-year blocks. (2) **Development** on COKE, KO and PEP (July 2024 – December 2025) and COKE April – November 2026, where LLM errors were found "
         "and fixed. (3) **Freeze:** code, prompts and pass/fail tests committed before the holdout. (4) **Holdout** on nine unseen staples, run once. "
         "(5) **Ablation:** every run repeated without the LLM veto. Selected research results (median of 12 stocks, 2003 – June 2024):")
    table(doc, ["Rule (source)", "CAGR", "Sharpe", "Max drawdown", "3-year blocks with drawdown ≤ 10 %"],
          RESEARCH, [8.6, 1.7, 1.7, 2.3, 3.3])
    para(doc,
         "v5, the best rule for return, was tested first and **failed** its pre-registered holdout test (mean return "
         f"{pct(H['v5_ret'])} vs {pct(H['bh_ret'])}, {H['v5_wins']} wins of 9, mean drawdown {pct(H['v5_dd'])}): leverage did not survive falling staples and "
         "expensive borrowing. v6 was then chosen for the 5–10 % drawdown goal, with its own pre-registered test: drawdown ≤ 10 % on at least 7 of 9 stocks and a mean "
         "Calmar ratio above buy-and-hold.")

    heading(doc, "10  Results")
    picture(doc, hf, W)
    caption(doc, "Figure 2. Holdout, 78 weekly decisions per stock, net of costs (runs/v6/<ticker>/test/summary.json). Stocks sorted by buy-and-hold return.")
    s = lambda k, d=1: pct(H[k], d)
    table(doc, ["Mean of 9 holdout stocks", "v6", "v6 without LLM veto", "v5 (failed)", "Buy-and-hold"], [
        ["Total return", s("ret", 2), s("nv_ret", 2), s("v5_ret", 2), s("bh_ret", 2)],
        ["Sharpe ratio (annual)", f"{H['sharpe']:.2f}", f"{H['nv_sharpe']:.2f}", f"{H['v5_sharpe']:.2f}", f"{H['bh_sharpe']:.2f}"],
        ["Max drawdown (worst stock)", f"{s('dd')} ({pct(H['v6'][H['worst']]['strategy']['max_drawdown'])})",
         f"{s('nv_dd')} ({pct(H['nv'][H['nv_worst']]['strategy']['max_drawdown'])})", s("v5_dd"),
         f"{s('bh_dd')} ({pct(H['v6'][H['bh_worst']]['buy_and_hold']['max_drawdown'])})"],
        ["Calmar ratio (annual return ÷ max drawdown)", f"{H['calmar']:.2f}", f"{H['nv_calmar']:.2f}", f"{H['v5_calmar']:.2f}", f"{H['bh_calmar']:.2f}"],
        ["Stocks where return beat buy-and-hold", f"{H['wins']} of 9", "", f"{H['v5_wins']} of 9", ""],
    ], [6.0, 2.9, 3.0, 2.6, 3.1])
    a = H["assess"]
    after = [r["outcome_open_to_open"] for r in H["vetoes"]]
    dev = {t: summary("v6", t) for t in DEV}
    para(doc,
         f"**v6 passed both tests** (drawdown ≤ 10 % on {H['within10']} of 9, Calmar {H['calmar']:.2f} vs {H['bh_calmar']:.2f}). It beat buy-and-hold on every stock "
         "that fell or stayed flat and lost on the three that rose strongly (MO, MNST, WMT), holding on average "
         f"{H['exposure'] * 100:.0f} % of equity in the stock. **The LLM:** {H['calls']} weekly checks gave {a.get('NOT_RELEVANT', 0)} NOT_RELEVANT, "
         f"{a.get('NO', 0)} NO, {a.get('UNCERTAIN', 0)} UNCERTAIN and {a.get('YES', 0)} YES; {len(H['vetoes'])} vetoes (five guidance cuts, one impairment, one "
         f"sales decline), {sum(x < 0 for x in after)} followed by a falling week; {H['no_trade']} NO_TRADE weeks. With versus without the veto the mean return "
         f"differs by {abs(H['ret'] - H['nv_ret']) * 100:.2f} points: the result comes from the sizing rule. On the development stocks v6 trailed buy-and-hold when "
         f"they rose (COKE {pct(dev['COKE']['strategy']['total_return'])} vs {pct(dev['COKE']['buy_and_hold']['total_return'])}, KO "
         f"{pct(dev['KO']['strategy']['total_return'])} vs {pct(dev['KO']['buy_and_hold']['total_return'])}) and beat it when they fell (PEP "
         f"{pct(dev['PEP']['strategy']['total_return'])} vs {pct(dev['PEP']['buy_and_hold']['total_return'])}).")

    heading(doc, "11  Tests")
    para(doc,
         f"**{tests} automated tests** pass in under a second without network access: data validation (missing values, gaps, staleness, wrong company, a filing "
         "accepted after 16:00 on a Friday belongs to the next week), indicators against hand calculations, no future bar in a snapshot, LLM caching, retry and "
         "failure without a crash, quote verification, repeat marking, prompt-lock changes, execution at the next open and costs on both sides, every branch of R1–R3 "
         "including NO_TRADE on stale data and invalid LLM output, and an end-to-end run with a scripted LLM. Replaying a frozen run from the cache reproduces its "
         "decision log byte for byte.")

    heading(doc, "12  Limitations")
    bullets(doc, [
        "One 18-month holdout in a falling staples market; over 2003 – June 2024 v6 earned about half of buy-and-hold's return (4.1 % vs 8.9 % a year).",
        "Two workflows (v5, v6) were judged on the same holdout, which raises the chance that one passes by luck; v6 was nevertheless frozen before its results were read.",
        "Cash earned 4–5 % in T-bills; at near-zero rates the cash share would earn almost nothing. Dividends are ignored for both sides (2–3 % a year for buy-and-hold); "
        "10 bp understates the spread of a thinly traded stock such as COKE.",
        "The LLM sees only SEC filings; news between filings is invisible. Extraction can misread periods: code catches repeated dollar amounts, not every error "
        "(one KMB veto compared a nine-month figure with a full-year one). COKE, KO and PEP are development stocks, not out-of-sample.",
    ])

    heading(doc, "13  Conclusions")
    para(doc,
         "The LLM is useful here as a disciplined reader of dated filings, not as a forecaster: after fixes it produced no invalid answer in "
         f"{H['calls']} holdout weeks, ignored buybacks, debt and repeated figures, and flagged genuine guidance cuts, but a weekly reader acts after the market's first "
         "reaction, so its effect on return was nil. The drawdown goal was met out of sample by a simple coded volatility target; beating buy-and-hold on return was "
         "not robust (v5 failed). Verified source facts (quotes found by code) and model interpretations (assessment, confidence, rationale) are logged separately "
         "for every decision. **Reproduce:** `pip install -e .`, then `glm-trading --ticker PG run --period test --replay` (replays the frozen run from "
         "`runs/llm_cache/`), `python research/holdout_verdict.py v6`, `pytest`. Full specification: `docs/WORKFLOW.md`; design decisions: `docs/adr/`.")

    out = HERE / "report.docx"
    doc.save(out)
    return out


def _examples(doc):
    pg = next(r for r in decisions("v6", "PG") if r["decision_date"] == "2024-07-05")
    pep = next(r for r in decisions("v6", "PEP") if r["decision_date"] == "2024-10-11")
    ko = next(r for r in decisions("v6", "KO") if r["decision_date"] == "2025-10-24")
    coke4 = next(r for r in decisions("v4", "COKE") if r["decision_date"] == "2024-10-11")
    ev, f = fact("v6", "PEP", pep["llm"]["evidence_ids"][0])
    rows = [
        ["PG 2024-07-05", f"R2: {pg['reasons'][0].split(': ', 1)[1]}. No filing in the last 7 days; LLM: {pg['llm']['assessment']}.",
         f"BUY {pg['exposure_before'] * 100:.0f} → {pg['target_exposure'] * 100:.0f} %", pct(pg["outcome_open_to_open"])],
        ["PEP 2024-10-11", f"Source fact ({ev['form']} accepted {ev['accepted_utc'][:10]}, `{pep['llm']['evidence_ids'][0]}`): \"{f['quote']}\" "
         f"Model interpretation: {pep['llm']['assessment']}, {pep['llm']['event_type']}, confidence {pep['llm']['confidence']:.2f}, \"a cut in its own guidance\". "
         "R1 overrides R2.",
         f"SELL {pep['exposure_before'] * 100:.0f} → 0 %", pct(pep["outcome_open_to_open"])],
        ["KO 2025-10-24", "A new 10-Q repeats a $760 million trademark impairment booked in 2024; code marks it REPEAT. "
         f"LLM: {ko['llm']['assessment']} ({ko['llm']['event_type']}, citing a rise in gross margin). Before the REPEAT rule this filing caused a wrong veto.",
         f"HOLD {ko['target_exposure'] * 100:.0f} %", pct(ko["outcome_open_to_open"])],
        ["COKE 2024-10-11 (v4)", "The LLM answer left a required field empty twice (schema validation failed after the retry); R3 kept the position unchanged. "
         "This led to the empty-field repair in v5/v6: 0 invalid answers on the holdout.",
         f"NO_TRADE ({coke4['exposure_before'] * 100:.0f} % kept)", "–"],
    ]
    table(doc, ["Stock, date", "Evidence and reasoning (source facts vs model interpretation)", "Decision", "Next week"], rows, [2.5, 10.9, 2.6, 1.6], size=7.2)


def to_pdf(docx: Path) -> Path:
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)], check=True, capture_output=True)
    return docx.with_suffix(".pdf")


if __name__ == "__main__":
    d = build()
    print(d, to_pdf(d))
