"""Builds report/report.pdf from report/report.tex and the committed run outputs.

Usage:  python report/build_report.py      (needs a TeX installation with latexmk, pdflatex and bibtex)

Every number in the results is computed here from runs/ and data/ and written to report/generated/ as LaTeX
macros and tables; report.tex contains no hand-typed result. The sizing-rule study (2003 - June 2024) is printed by
research/v6_research.py and the memorization probe by research/memorization_probe.py; their numbers are copied into
report.tex and documented in docs/WORKFLOW.md (sections 4 and 8).
"""

from __future__ import annotations

import json
import shutil
import statistics as st
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = ROOT / "runs" / "v6"
GEN = HERE / "generated"
sys.path.insert(0, str(HERE))
from figures import holdout_figure  # noqa: E402

HOLDOUT = ["PG", "CL", "KMB", "GIS", "HSY", "MO", "MNST", "WMT", "COST"]
DEV = ["COKE", "KO", "PEP"]


# ---------------------------------------------------------------- data
def summary(ticker: str, period: str = "test") -> dict:
    return json.loads((RUNS / ticker / period / "summary.json").read_text())


def decisions(ticker: str, period: str = "test") -> list[dict]:
    return [json.loads(l) for l in (RUNS / ticker / period / "decisions.jsonl").read_text().splitlines()]


def decision(ticker: str, date: str) -> dict:
    return next(r for r in decisions(ticker) if r["decision_date"] == date)


def fact(ticker: str, fact_id: str) -> tuple[dict, dict]:
    acc, fid = fact_id.split(":")
    ev = json.loads((RUNS / ticker / "evidence" / f"{acc}.json").read_text())
    return ev, next(f for f in ev["facts"] if f["id"] == fid)


def n_tests() -> int:
    """Tests pytest collects, parametrised cases included."""
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT, capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[-1].split()[0])


# ---------------------------------------------------------------- LaTeX formatting
def esc(s: str) -> str:
    rep = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
           "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "\u2011": "-", "\u2013": "--", "\u2014": "---"}
    return "".join(rep.get(c, c) for c in s)


def num(x: float, d: int = 1, sign: bool = True) -> str:
    """A number in math mode with a true minus sign."""
    return f"${x:{'+' if sign else ''}.{d}f}$"


def pct(x: float, d: int = 1, sign: bool = True) -> str:
    return num(x * 100, d, sign) + r"\,\%"


def macro(name: str, value) -> str:
    return f"\\newcommand{{\\{name}}}{{{value}}}"


# ---------------------------------------------------------------- generated content
def results() -> dict:
    s = {t: summary(t) for t in HOLDOUT}
    nv = {t: summary(t, "test_no_llm_veto") for t in HOLDOUT}
    mean = lambda d, part, key: st.mean(x[part][key] for x in d.values())
    calmar = lambda d, part: st.mean(x[part]["ann_return"] / abs(x[part]["max_drawdown"]) for x in d.values())
    worst = lambda d, part: min(d, key=lambda t: d[t][part]["max_drawdown"])
    calls, nt, assess, vetoes = 0, 0, {}, []
    for t in HOLDOUT:
        d = s[t]["decisions"]
        calls += d["llm_calls"]
        nt += d["final_counts"].get("NO_TRADE", 0)
        for k, v in d["assessments"].items():
            assess[k] = assess.get(k, 0) + v
        vetoes += [r for r in decisions(t) if any("R1 red flag accepted" in x for x in r["reasons"])]
    return dict(s=s, nv=nv, mean=mean, calmar=calmar, worst=worst, calls=calls, nt=nt, assess=assess, vetoes=vetoes)


def write_numbers(R: dict) -> None:
    s, nv, mean, calmar, worst = R["s"], R["nv"], R["mean"], R["calmar"], R["worst"]
    filings = [len(json.loads((ROOT / "data" / "edgar" / t / "filings.json").read_text())["filings"]) for t in DEV + HOLDOUT]
    w, wb = worst(s, "strategy"), worst(s, "buy_and_hold")
    dev = {t: summary(t) for t in DEV}
    m = [
        macro("nTests", n_tests()),
        macro("nDecisions", s["PG"]["decisions"]["n_decisions"]),
        macro("FilMin", min(filings)), macro("FilMax", max(filings)), macro("FilTotal", sum(filings)),
        macro("nCalls", R["calls"]), macro("nNotRel", R["assess"].get("NOT_RELEVANT", 0)), macro("nNo", R["assess"].get("NO", 0)),
        macro("nUnc", R["assess"].get("UNCERTAIN", 0)), macro("nYes", R["assess"].get("YES", 0)),
        macro("nVeto", len(R["vetoes"])), macro("nVetoDown", sum(r["outcome_open_to_open"] < 0 for r in R["vetoes"])),
        macro("nNoTrade", R["nt"]),
        macro("HoRet", pct(mean(s, "strategy", "total_return"))), macro("HoBhRet", pct(mean(s, "buy_and_hold", "total_return"))),
        macro("HoSharpe", num(mean(s, "strategy", "sharpe"), 2, False)), macro("HoBhSharpe", num(mean(s, "buy_and_hold", "sharpe"), 2, False)),
        macro("HoDD", pct(mean(s, "strategy", "max_drawdown"))), macro("HoBhDD", pct(mean(s, "buy_and_hold", "max_drawdown"))),
        macro("HoWorst", pct(s[w]["strategy"]["max_drawdown"])), macro("HoWorstT", w),
        macro("HoBhWorst", pct(s[wb]["buy_and_hold"]["max_drawdown"])), macro("HoBhWorstT", wb),
        macro("HoCalmar", num(calmar(s, "strategy"), 2, False)), macro("HoBhCalmar", num(calmar(s, "buy_and_hold"), 2, False)),
        macro("HoWins", sum(s[t]["strategy"]["total_return"] > s[t]["buy_and_hold"]["total_return"] for t in HOLDOUT)),
        macro("HoWithin", sum(s[t]["strategy"]["max_drawdown"] >= -0.10 for t in HOLDOUT)),
        macro("HoExpo", f"{mean(s, 'strategy', 'avg_exposure') * 100:.0f}\\,\\%"),
        macro("HoAudit", sum(len(s[t]["lookahead_audit_problems"]) for t in HOLDOUT)),
        macro("HoVetoEffect", f"{abs(mean(s, 'strategy', 'total_return') - mean(nv, 'strategy', 'total_return')) * 100:.2f}"),
    ]
    for t in DEV:
        m += [macro(f"Dev{t}", pct(dev[t]["strategy"]["total_return"])), macro(f"Dev{t}Bh", pct(dev[t]["buy_and_hold"]["total_return"]))]
    (GEN / "numbers.tex").write_text("% generated by report/build_report.py -- do not edit\n" + "\n".join(m) + "\n")


def write_results_table(R: dict) -> None:
    s, nv, mean, calmar, worst = R["s"], R["nv"], R["mean"], R["calmar"], R["worst"]
    w, wn, wb = worst(s, "strategy"), worst(nv, "strategy"), worst(s, "buy_and_hold")
    wins = lambda d: sum(d[t]["strategy"]["total_return"] > d[t]["buy_and_hold"]["total_return"] for t in HOLDOUT)
    within = lambda d, part: sum(d[t][part]["max_drawdown"] >= -0.10 for t in HOLDOUT)
    rows = [
        ("Total return", pct(mean(s, "strategy", "total_return"), 2), pct(mean(nv, "strategy", "total_return"), 2), pct(mean(s, "buy_and_hold", "total_return"), 2)),
        ("Sharpe ratio (annualised)", num(mean(s, "strategy", "sharpe"), 2, False), num(mean(nv, "strategy", "sharpe"), 2, False), num(mean(s, "buy_and_hold", "sharpe"), 2, False)),
        ("Maximum drawdown", pct(mean(s, "strategy", "max_drawdown")), pct(mean(nv, "strategy", "max_drawdown")), pct(mean(s, "buy_and_hold", "max_drawdown"))),
        ("Worst maximum drawdown", f"{pct(s[w]['strategy']['max_drawdown'])} ({w})", f"{pct(nv[wn]['strategy']['max_drawdown'])} ({wn})", f"{pct(s[wb]['buy_and_hold']['max_drawdown'])} ({wb})"),
        ("Calmar ratio", num(calmar(s, "strategy"), 2, False), num(calmar(nv, "strategy"), 2, False), num(calmar(s, "buy_and_hold"), 2, False)),
        (r"Stocks with drawdown $\le 10\,\%$", f"{within(s, 'strategy')} of 9", f"{within(nv, 'strategy')} of 9", f"{within(s, 'buy_and_hold')} of 9"),
        ("Stocks with return above buy-and-hold", f"{wins(s)} of 9", f"{wins(nv)} of 9", "--"),
        ("Mean exposure to the stock", f"{mean(s, 'strategy', 'avg_exposure') * 100:.0f}\\,\\%", f"{mean(nv, 'strategy', 'avg_exposure') * 100:.0f}\\,\\%", r"100\,\%"),
    ]
    body = "\n".join(" & ".join(r) + r" \\" for r in rows)
    (GEN / "tab_results.tex").write_text(
        "% generated by report/build_report.py -- do not edit\n"
        "\\begin{tabular}{@{}lrrr@{}}\n\\toprule\n"
        "Mean over nine holdout stocks & Workflow & Without LLM veto & Buy-and-hold \\\\\n\\midrule\n"
        f"{body}\n\\bottomrule\n\\end{{tabular}}\n")


def write_examples() -> None:
    def row(t, date, fact_text, interp):
        r = decision(t, date)
        dec = f"{r['final']} {r['exposure_before'] * 100:.0f}\\,\\%\\,$\\to$\\,{r['target_exposure'] * 100:.0f}\\,\\%"
        if r["final"] == "HOLD":
            dec = f"HOLD {r['target_exposure'] * 100:.0f}\\,\\%"
        return f"{t}\\newline {date} & {fact_text} & {interp} & {dec} & {pct(r['outcome_open_to_open'])} \\\\"

    def quoted(t, fid):
        ev, f = fact(t, fid)
        return f"{ev['form']}, accepted {ev['accepted_utc'][:10]}: ``{esc(f['quote'])}''"

    def interp(r, extra=""):
        L = r["llm"]
        return f"{L['assessment'].replace('_', chr(92) + '_')}, {L['event_type'].replace('_', ' ')}, conf.\\ {L['confidence']:.2f}{extra}"

    pg, mo, gis, kmb, ko = (decision("PG", "2024-07-05"), decision("MO", "2025-05-02"), decision("GIS", "2025-03-21"),
                            decision("KMB", "2024-12-13"), decision("KO", "2025-10-24"))
    rep_fid = next(fid for fid in _ko_repeat_ids(ko))
    rows = [
        row("PG", "2024-07-05", "No filing accepted in the previous 7 days.", interp(pg) + ". R2: 5\\,\\% $\\div$ 11\\,\\% volatility."),
        row("MO", "2025-05-02", quoted("MO", mo["llm"]["evidence_ids"][0]), interp(mo, "; large impairment.")),
        row("GIS", "2025-03-21", quoted("GIS", [i for i in gis["llm"]["evidence_ids"] if not i.startswith("M:")][0]), interp(gis, "; cut of own outlook.")),
        row("KMB", "2024-12-13", quoted("KMB", kmb["llm"]["evidence_ids"][0]), interp(kmb, "; reads a nine-month total as a 26\\,\\% sales decline (misinterpretation).")),
        row("KO", "2025-10-24", quoted("KO", rep_fid) + " (marked REPEAT by code)", interp(ko, "; cites a rise in gross margin.")),
    ]
    (GEN / "tab_examples.tex").write_text(
        "% generated by report/build_report.py -- do not edit\n"
        "\\begin{tabularx}{\\linewidth}{@{}>{\\raggedright\\arraybackslash}p{1.45cm}LL>{\\raggedright\\arraybackslash}p{1.75cm}r@{}}\n\\toprule\n"
        "Stock, date & Verified source fact & Model interpretation & Decision & Next week \\\\\n\\midrule\n"
        + "\n".join(rows) + "\n\\bottomrule\n\\end{tabularx}\n")


def _ko_repeat_ids(r):
    """KO's NEW-but-repeated impairment fact visible in that week."""
    for acc_dir in [RUNS / "KO" / "evidence"]:
        for p in sorted(acc_dir.glob("*.json")):
            ev = json.loads(p.read_text())
            if ev["accepted_utc"][:10] == "2025-10-23":
                for f in ev["facts"]:
                    if "760 million" in f["quote"] or "760 million" in f["statement"]:
                        yield f"{ev['filing_id']}:{f['id']}"


def prompt_line(name: str, start: str) -> str:
    """The first line of a frozen prompt file that starts with `start` (after indentation), verbatim."""
    text = (ROOT / "src" / "glm_trading" / "prompts" / name).read_text()
    return next(l.strip() for l in text.splitlines() if l.strip().startswith(start))


def write_prompts() -> None:
    """Verbatim excerpts of the frozen prompts, one macro per line."""
    lines = {
        "PromptAData": prompt_line("evidence_system.md", "1. The filing text"),
        "PromptAQuote": prompt_line("evidence_system.md", '- "quote"'),
        "PromptBYes": prompt_line("fundamental_system.md", '- "YES"'),
        "PromptBNever": prompt_line("fundamental_system.md", "- capital_return events"),
        "PromptBConf": prompt_line("fundamental_system.md", '4. "confidence"'),
        "PromptBUser": prompt_line("fundamental_user.md", "Facts marked NEW"),
    }
    (GEN / "prompts.tex").write_text("% generated by report/build_report.py -- do not edit\n"
                                     + "\n".join(macro(k, esc(v)) for k, v in lines.items()) + "\n")


def build() -> Path:
    GEN.mkdir(exist_ok=True)
    R = results()
    write_numbers(R)
    write_prompts()
    write_results_table(R)
    write_examples()
    s = R["s"]
    holdout_figure(GEN / "holdout.pdf", [
        {"t": t, "ret": s[t]["strategy"]["total_return"] * 100, "bh_ret": s[t]["buy_and_hold"]["total_return"] * 100,
         "dd": s[t]["strategy"]["max_drawdown"] * 100, "bh_dd": s[t]["buy_and_hold"]["max_drawdown"] * 100} for t in HOLDOUT])
    build_dir = HERE / "build"
    subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"-outdir={build_dir}", "report.tex"],
                   cwd=HERE, check=True, capture_output=True)
    out = HERE / "report.pdf"
    shutil.copy(build_dir / "report.pdf", out)
    return out


if __name__ == "__main__":
    print(build())
