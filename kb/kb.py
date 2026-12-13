#!/usr/bin/env python3
"""Local knowledge base over every project source, for fast question answering.

One SQLite file (kb/glm_kb.db) holds:
  * typed tables for the numbers (prices, filings, evidence facts, decisions,
    trades, equity curves, run metrics, LLM calls and cached responses), and
  * a full-text index (FTS5, bm25) over every text source: course slides,
    lecture transcript, project brief, report, README, glossary, ADRs, prompts,
    source code, SEC filing text, extracted facts and decision rationales.

Usage:
  python3 -I kb/kb.py build                 # (re)build from the sources, ~seconds
  python3 -I kb/kb.py search "stop loss" [-n 10] [--kind slides]
  python3 -I kb/kb.py sql "select * from run_metrics where metric like 'strategy.%'"
  python3 -I kb/kb.py schema

Standard library only; PDFs go through `pdftotext` (poppler).
The database contains licensed course material and Yahoo prices: keep it local.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

KB_DIR = Path(__file__).resolve().parent
PROJECT = KB_DIR.parent  # the glm-trading checkout this kb/ folder lives in
DB_PATH = KB_DIR / "glm_kb.db"


def course_root() -> Path:
    """Main checkout (holds the course PDFs and transcript, which git ignores)."""
    try:
        common = subprocess.run(
            ["git", "-C", str(PROJECT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        return Path(common).parent
    except Exception:
        return PROJECT


SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);

-- every text source; one row per file / filing / run artefact
CREATE TABLE documents(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,      -- slides|brief|transcript|report|readme|glossary|adr|prompt|code|filing|evidence|rationale
  title TEXT NOT NULL,
  path TEXT,
  ref TEXT,                -- accession / run id / etc.
  date TEXT                -- ISO date when the document has one
);
-- searchable pieces of documents
CREATE TABLE chunks(
  id INTEGER PRIMARY KEY,
  doc_id INTEGER NOT NULL REFERENCES documents(id),
  seq INTEGER NOT NULL,
  locator TEXT,            -- 'p.12', 'lines 40-71', 'chars 0-2000', 'F3' ...
  text TEXT NOT NULL
);
CREATE INDEX chunks_doc ON chunks(doc_id, seq);
CREATE VIRTUAL TABLE chunks_fts USING fts5(
  title, text,
  tokenize='porter unicode61 remove_diacritics 2'
);

CREATE TABLE prices(symbol TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER,
  PRIMARY KEY(symbol, date)) WITHOUT ROWID;

CREATE TABLE filings(
  accession TEXT PRIMARY KEY, ticker TEXT, company TEXT, cik INTEGER, form TEXT, items TEXT,
  accepted_utc TEXT, accepted_date TEXT, primary_document TEXT, url TEXT, text_chars INTEGER, text_path TEXT);
CREATE INDEX filings_ticker_date ON filings(ticker, accepted_utc);

-- per-filing LLM extraction results, per evidence set (runs/v1/evidence, runs/v2/evidence, runs/v3/evidence ...)
CREATE TABLE evidence_filings(
  evidence_set TEXT, filing_id TEXT, ticker TEXT, form TEXT, accepted_utc TEXT, ok INTEGER, error TEXT,
  summary TEXT, n_facts INTEGER, n_rejected INTEGER, PRIMARY KEY(evidence_set, filing_id));
CREATE TABLE evidence_facts(
  evidence_set TEXT, filing_id TEXT, fact_id TEXT, category TEXT, direction TEXT, statement TEXT, quote TEXT,
  rejected INTEGER DEFAULT 0, PRIMARY KEY(evidence_set, filing_id, fact_id, rejected));

-- run = 'v1/test', 'v2/design', ...  (v1 = LLM-chooses-trade workflow, v2 = default-long + red flag)
CREATE TABLE runs(run TEXT PRIMARY KEY, version TEXT, period TEXT, mode TEXT, model TEXT,
  evaluation_start TEXT, evaluation_end TEXT, n_decisions INTEGER, run_json TEXT, summary_json TEXT);
CREATE TABLE run_metrics(run TEXT, metric TEXT, value REAL, text_value TEXT, PRIMARY KEY(run, metric));

CREATE TABLE decisions(
  run TEXT, decision_date TEXT, position_before TEXT, proposed TEXT, final TEXT, rules_fired TEXT,
  reasons TEXT, execution_day TEXT, outcome_open_to_open REAL, outcome_window_end TEXT,
  close REAL, week_return REAL, rsi14 REAL, sma20 REAL, sma50 REAL, sma200 REAL, atr14 REAL, atr_pct REAL,
  oil_date TEXT, oil_close REAL, oil_sma200 REAL, oil_change_1w REAL, oil_change_4w REAL,
  llm_ok INTEGER, llm_decision TEXT, material_negative INTEGER, confidence REAL, evidence_ids TEXT,
  rationale TEXT, risks TEXT, filings_visible TEXT, n_facts_visible INTEGER, raw TEXT,
  PRIMARY KEY(run, decision_date));

CREATE TABLE trades(run TEXT, n INTEGER, entry_day TEXT, entry_price REAL, exit_day TEXT, exit_price REAL,
  exit_reason TEXT, stop REAL, target REAL, gross_return REAL, PRIMARY KEY(run, n));
CREATE TABLE equity(run TEXT, date TEXT, strategy REAL, buy_and_hold REAL, long INTEGER,
  PRIMARY KEY(run, date)) WITHOUT ROWID;

CREATE TABLE llm_calls(run TEXT, n INTEGER, stage TEXT, meta TEXT, key TEXT, cached INTEGER, model TEXT,
  latency_s REAL, prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER, PRIMARY KEY(run, n));
CREATE TABLE llm_cache(key TEXT PRIMARY KEY, created_utc TEXT, model TEXT, temperature REAL, latency_s REAL,
  system_prompt TEXT, user_prompt TEXT, response TEXT, raw TEXT);
CREATE TABLE prompt_locks(version TEXT, prompt TEXT, sha256 TEXT, PRIMARY KEY(version, prompt));

-- convenience views
CREATE VIEW v_filing_facts AS
  SELECT f.ticker, f.form, f.accepted_utc, e.evidence_set, e.filing_id, e.fact_id, e.category, e.direction,
         e.statement, e.quote, e.rejected
  FROM evidence_facts e LEFT JOIN filings f ON f.accession = e.filing_id;
CREATE VIEW v_run_overview AS
  SELECT r.run, r.period, r.evaluation_start, r.evaluation_end, r.n_decisions,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='strategy.total_return') AS strategy_return,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='buy_and_hold.total_return') AS bh_return,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='strategy.max_drawdown') AS strategy_mdd,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='buy_and_hold.max_drawdown') AS bh_mdd,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='strategy.sharpe') AS strategy_sharpe,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='strategy.time_in_market') AS time_in_market,
    (SELECT value FROM run_metrics m WHERE m.run=r.run AND metric='trades.n_trades') AS n_trades
  FROM runs r;
"""


class Builder:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.counts: dict[str, int] = {}

    def doc(self, kind: str, title: str, path: Path | str | None, pieces, ref=None, date=None) -> int:
        """Insert a document and its (locator, text) chunks; returns doc id."""
        cur = self.db.execute(
            "INSERT INTO documents(kind,title,path,ref,date) VALUES(?,?,?,?,?)",
            (kind, title, str(path) if path else None, ref, date),
        )
        doc_id = cur.lastrowid
        rows = [(doc_id, i, loc, txt) for i, (loc, txt) in enumerate(pieces) if txt and txt.strip()]
        self.db.executemany("INSERT INTO chunks(doc_id,seq,locator,text) VALUES(?,?,?,?)", rows)
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return doc_id


# ---------- text helpers ----------

def chunk_chars(text: str, size: int = 2000, overlap: int = 200):
    text = " ".join(text.split())
    i = 0
    while i < len(text):
        j = min(len(text), i + size)
        if j < len(text):  # break on a sentence / word boundary
            k = text.rfind(". ", i + size // 2, j)
            j = k + 1 if k != -1 else (text.rfind(" ", i + size // 2, j) if text.rfind(" ", i + size // 2, j) != -1 else j)
        yield f"chars {i}-{j}", text[i:j].strip()
        if j >= len(text):
            break
        i = max(j - overlap, i + 1)


def chunk_lines(lines: list[str], size: int = 1500):
    buf, start, n = [], 1, 0
    for no, line in enumerate(lines, 1):
        if not buf:
            start = no
        buf.append(line.rstrip())
        n += len(line)
        if n >= size:
            yield f"lines {start}-{no}", "\n".join(buf)
            buf, n = [], 0
    if buf:
        yield f"lines {start}-{len(lines)}", "\n".join(buf)


def chunk_markdown(text: str, size: int = 2500):
    """Split on headings, then cap length."""
    sections, cur = [], []
    for line in text.splitlines():
        if line.startswith("#") and cur:
            sections.append("\n".join(cur))
            cur = []
        cur.append(line)
    if cur:
        sections.append("\n".join(cur))
    for i, s in enumerate(sections):
        head = s.splitlines()[0].lstrip("# ").strip()[:80] if s.strip() else f"section {i}"
        if len(s) <= size:
            yield head, s
        else:
            for loc, part in chunk_chars(s, size, 200):
                yield f"{head} / {loc}", part


def pdf_pages(path: Path):
    n = 0
    info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
    for line in info.splitlines():
        if line.startswith("Pages:"):
            n = int(line.split()[1])
    for p in range(1, n + 1):
        txt = subprocess.run(["pdftotext", "-layout", "-f", str(p), "-l", str(p), str(path), "-"],
                             capture_output=True, text=True).stdout
        # collapse runs of spaces from the layout mode but keep lines
        txt = "\n".join(" ".join(l.split()) for l in txt.splitlines() if l.strip())
        yield f"p.{p}", txt


def jl(path: Path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def flatten(prefix: str, obj, out: dict):
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten(f"{prefix}.{k}" if prefix else str(k), v, out)
    else:
        out[prefix] = obj


# ---------- loaders ----------

def load_documents(b: Builder, root: Path):
    for pdf in sorted(root.glob("*.pdf")):
        kind = "brief" if "Pathway" in pdf.name else "slides"
        title = pdf.stem.replace("_", " ")
        b.doc(kind, title, pdf, pdf_pages(pdf))
    for t in sorted(root.glob("transcript*.txt")):
        lines = t.read_text(encoding="utf-8").splitlines()
        b.doc("transcript", f"Lecture transcript ({t.stem}, Hungarian)", t, chunk_lines(lines))

    rep = PROJECT / "report" / "report.pdf"
    if rep.exists():
        b.doc("report", "Project report (report.pdf)", rep, pdf_pages(rep))
    for name, kind in (("README.md", "readme"), ("GLOSSARY.md", "glossary")):
        p = PROJECT / name
        if p.exists():
            b.doc(kind, name, p, chunk_markdown(p.read_text(encoding="utf-8")))
    for p in sorted((PROJECT / "docs" / "adr").glob("*.md")):
        b.doc("adr", f"ADR {p.stem}", p, chunk_markdown(p.read_text(encoding="utf-8")), date=p.stem[:8])
    for p in sorted((PROJECT / "src" / "glm_trading" / "prompts").glob("*.md")):
        b.doc("prompt", f"prompt {p.stem}", p, chunk_markdown(p.read_text(encoding="utf-8"), 4000))
    for p in sorted(list((PROJECT / "src" / "glm_trading").glob("*.py")) + list((PROJECT / "tests").glob("*.py"))
                    + list((PROJECT / "report").glob("*.py"))):
        lines = p.read_text(encoding="utf-8").splitlines()
        b.doc("code", str(p.relative_to(PROJECT)), p, chunk_lines(lines, 2500))
    patch = PROJECT / "runs" / "v1" / "v1-uncommitted-changes.patch"
    if patch.exists():
        b.doc("code", "runs/v1/v1-uncommitted-changes.patch (v1 final code)", patch,
              chunk_lines(patch.read_text(encoding="utf-8").splitlines(), 2500))


def load_prices(b: Builder):
    rows = []
    for p in sorted((PROJECT / "data" / "cache").glob("*.csv")):
        sym = p.stem.replace("_", "=")  # CL_F -> CL=F
        with open(p, newline="") as fh:
            for r in csv.DictReader(fh):
                vol = fnum(r.get("Volume"))
                rows.append((sym, r["Date"][:10], fnum(r["Open"]), fnum(r["High"]), fnum(r["Low"]),
                             fnum(r["Close"]), int(vol) if vol is not None else None))
    b.db.executemany("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?,?,?)", rows)
    b.counts["price_rows"] = len(rows)


def load_filings(b: Builder) -> dict[str, str]:
    """Returns accession -> ticker."""
    acc2t = {}
    for idx in sorted((PROJECT / "data" / "edgar").glob("*/filings.json")):
        tdir = idx.parent
        d = json.loads(idx.read_text(encoding="utf-8"))
        ticker = tdir.name
        for f in d["filings"]:
            acc = f["accession"]
            acc2t[acc] = ticker
            tp = tdir / "text" / f"{acc}.txt"
            text = tp.read_text(encoding="utf-8", errors="replace") if tp.exists() else ""
            b.db.execute("INSERT OR REPLACE INTO filings VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                acc, ticker, d.get("company"), d.get("cik"), f.get("form"), f.get("items"),
                f.get("accepted_utc"), (f.get("accepted_utc") or "")[:10], f.get("primary_document"),
                f.get("url"), len(text), str(tp) if tp.exists() else None))
            if text:
                title = f"{ticker} {f.get('form')} {(f.get('accepted_utc') or '')[:10]} ({acc}) items {f.get('items') or '-'}"
                b.doc("filing", title, tp, chunk_chars(text), ref=acc, date=(f.get("accepted_utc") or "")[:10])
    return acc2t


def load_evidence(b: Builder, acc2t: dict[str, str]):
    for edir in sorted((PROJECT / "runs").glob("*/evidence*")):
        if not edir.is_dir():
            continue
        eset = f"{edir.parent.name}/{edir.name}"
        for p in sorted(edir.glob("*.json")):
            e = json.loads(p.read_text(encoding="utf-8"))
            fid = e.get("filing_id") or p.stem
            facts = e.get("facts") or []
            rejected = e.get("rejected") or []
            ticker = acc2t.get(fid)
            b.db.execute("INSERT OR REPLACE INTO evidence_filings VALUES(?,?,?,?,?,?,?,?,?,?)", (
                eset, fid, ticker, e.get("form"), e.get("accepted_utc"), int(bool(e.get("ok"))),
                json.dumps(e.get("error")) if e.get("error") else None, e.get("summary"),
                len(facts), len(rejected)))
            pieces = [("summary", e.get("summary") or "")]
            for rej, lst in ((0, facts), (1, rejected)):
                for i, fct in enumerate(lst):
                    if not isinstance(fct, dict):
                        fct = {"statement": str(fct)}
                    fact_id = fct.get("id") or f"R{i + 1}"
                    b.db.execute("INSERT OR REPLACE INTO evidence_facts VALUES(?,?,?,?,?,?,?,?)", (
                        eset, fid, fact_id, fct.get("category"), fct.get("direction"),
                        fct.get("statement"), fct.get("quote"), rej))
                    if not rej:
                        pieces.append((fact_id, f"[{fct.get('category')}/{fct.get('direction')}] "
                                                f"{fct.get('statement')}\nQuote: \"{fct.get('quote')}\""))
            date = (e.get("accepted_utc") or "")[:10]
            b.doc("evidence", f"{eset} facts: {ticker or ''} {e.get('form')} {date} ({fid})", p, pieces,
                  ref=fid, date=date)


def load_runs(b: Builder):
    for run_dir in sorted((PROJECT / "runs").glob("v*/*")):
        if not run_dir.is_dir() or not (run_dir / "decisions.jsonl").exists():
            continue
        version = run_dir.parent.name
        run = f"{version}/{run_dir.name}"
        rj = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
        sj = json.loads((run_dir / "summary.json").read_text()) if (run_dir / "summary.json").exists() else {}

        decs = list(jl(run_dir / "decisions.jsonl"))
        ev = sj.get("evaluation") or [rj.get("evaluation_start"), rj.get("evaluation_end")]
        b.db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?)", (
            run, version, rj.get("period") or sj.get("period"), rj.get("mode"), rj.get("model"),
            ev[0] if ev else None, ev[1] if ev else None, len(decs), json.dumps(rj), json.dumps(sj)))

        flat: dict = {}
        for k in ("strategy", "buy_and_hold", "trades", "decisions"):
            flatten(k, sj.get(k), flat)
        flat["lookahead_audit_problems"] = len(sj.get("lookahead_audit_problems") or [])
        for k, v in flat.items():
            b.db.execute("INSERT OR REPLACE INTO run_metrics VALUES(?,?,?,?)", (
                run, k, v if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
                None if isinstance(v, (int, float)) and not isinstance(v, bool) else json.dumps(v)))

        rationale_pieces = []
        for d in decs:
            s = d.get("snapshot") or {}
            llm = d.get("llm") or {}
            mn = llm.get("material_negative")
            b.db.execute(f"INSERT OR REPLACE INTO decisions VALUES({','.join('?' * 33)})", (
                run, d["decision_date"], d.get("position_before"), d.get("proposed"), d.get("final"),
                ",".join(d.get("rules_fired") or []),
                json.dumps((d.get("reasons") or []) + (d.get("gate_reasons") or []), ensure_ascii=False),
                d.get("execution_day"), fnum(d.get("outcome_open_to_open")), d.get("outcome_window_end"),
                s.get("close"), s.get("week_return"), s.get("rsi14"), s.get("sma20"), s.get("sma50"),
                s.get("sma200"), s.get("atr14"), s.get("atr_pct"), s.get("oil_date"), s.get("oil_close"),
                s.get("oil_sma200"), s.get("oil_change_1w"), s.get("oil_change_4w"),
                int(bool(d.get("llm_ok"))), llm.get("decision"), None if mn is None else int(mn),
                fnum(llm.get("confidence")), ",".join(llm.get("evidence_ids") or []),
                llm.get("rationale"), json.dumps(llm.get("risks"), ensure_ascii=False) if llm.get("risks") else None,
                ",".join(d.get("filings_visible") or []),
                d.get("facts_visible", d.get("catalog_size")), json.dumps(d, ensure_ascii=False)))
            if llm.get("rationale"):
                head = (f"proposed {d.get('proposed')} final {d.get('final')} rules {','.join(d.get('rules_fired') or []) or '-'}"
                        f" conf {llm.get('confidence')}" + (f" material_negative {mn}" if mn is not None else ""))
                rationale_pieces.append((d["decision_date"], f"{head}\n{llm['rationale']}"))
        if rationale_pieces:
            b.doc("rationale", f"{run} weekly decision rationales", run_dir / "decisions.jsonl",
                  rationale_pieces, ref=run)

        if (run_dir / "trades.csv").exists():
            with open(run_dir / "trades.csv", newline="") as fh:
                for n, r in enumerate(csv.DictReader(fh), 1):
                    ep, xp = fnum(r.get("entry_price")), fnum(r.get("exit_price"))
                    b.db.execute("INSERT INTO trades VALUES(?,?,?,?,?,?,?,?,?,?)", (
                        run, n, r.get("entry_day"), ep, r.get("exit_day"), xp, r.get("exit_reason"),
                        fnum(r.get("stop")), fnum(r.get("target")), (xp / ep - 1) if ep and xp else None))
        if (run_dir / "equity.csv").exists():
            with open(run_dir / "equity.csv", newline="") as fh:
                b.db.executemany("INSERT OR REPLACE INTO equity VALUES(?,?,?,?,?)", [
                    (run, r["date"], fnum(r["strategy"]), fnum(r["buy_and_hold"]), int(r.get("long") == "True"))
                    for r in csv.DictReader(fh)])
        calls = list(jl(run_dir / "llm_calls.jsonl")) if (run_dir / "llm_calls.jsonl").exists() else []
        insert_calls(b, run, calls)

    for p in sorted((PROJECT / "runs").glob("*/extraction_calls.jsonl")):
        insert_calls(b, f"{p.parent.name}/extraction", list(jl(p)))
    for p in sorted((PROJECT / "runs").glob("*/prompts.lock.json")):
        for k, v in json.loads(p.read_text()).items():
            b.db.execute("INSERT OR REPLACE INTO prompt_locks VALUES(?,?,?)", (p.parent.name, k, str(v)))


def insert_calls(b: Builder, run: str, calls: list[dict]):
    for n, c in enumerate(calls, 1):
        u = c.get("usage") or {}
        b.db.execute("INSERT OR REPLACE INTO llm_calls VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
            run, n, c.get("stage"), json.dumps(c.get("meta"), ensure_ascii=False), c.get("key"),
            int(bool(c.get("cached"))), c.get("model"), fnum(c.get("latency_s")),
            u.get("prompt_tokens"), u.get("completion_tokens"), u.get("total_tokens")))


def load_llm_cache(b: Builder):
    n = 0
    for p in sorted((PROJECT / "runs" / "llm_cache").glob("*.json")):
        c = json.loads(p.read_text(encoding="utf-8"))
        msgs = c.get("messages") or []
        sys_p = "\n\n".join(m.get("content", "") for m in msgs if m.get("role") == "system")
        usr_p = "\n\n".join(m.get("content", "") for m in msgs if m.get("role") == "user")
        resp = c.get("response")
        if not isinstance(resp, str):
            resp = json.dumps(resp, ensure_ascii=False)
        b.db.execute("INSERT OR REPLACE INTO llm_cache VALUES(?,?,?,?,?,?,?,?,?)", (
            c.get("key") or p.stem, c.get("created_utc"), c.get("requested_model"), fnum(c.get("temperature")),
            fnum(c.get("latency_s")), sys_p, usr_p, resp, json.dumps(c, ensure_ascii=False)))
        n += 1
    b.counts["llm_cache"] = n


def build():
    t0 = time.time()
    root = course_root()
    tmp = DB_PATH.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    b = Builder(db)
    load_documents(b, root)
    load_prices(b)
    acc2t = load_filings(b)
    load_evidence(b, acc2t)
    load_runs(b)
    load_llm_cache(b)
    db.execute("INSERT INTO chunks_fts(rowid,title,text) SELECT c.id, d.title, c.text "
               "FROM chunks c JOIN documents d ON d.id=c.doc_id")
    db.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize')")
    for k, v in {"built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "course_root": str(root), "project_root": str(PROJECT),
                 "counts": json.dumps(b.counts)}.items():
        db.execute("INSERT INTO meta VALUES(?,?)", (k, v))
    db.commit()
    db.execute("ANALYZE")
    db.execute("VACUUM")
    db.close()
    tmp.replace(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                        "AND name NOT LIKE 'chunks_fts%' AND name!='sqlite_stat1' ORDER BY name")]
    print(f"built {DB_PATH} in {time.time() - t0:.1f}s ({DB_PATH.stat().st_size / 1e6:.1f} MB)")
    for t in tables:
        print(f"  {t:18s} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]:>8}")
    print("  documents by kind:", json.dumps(b.counts))


# ---------- query side ----------

def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        sys.exit(f"{DB_PATH} missing: run `python3 -I {Path(__file__).relative_to(Path.cwd()) if DB_PATH.is_relative_to(Path.cwd()) else __file__} build`")
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    return con


def is_fts_syntax(q: str) -> bool:
    return any(tok in q for tok in ('"', " OR ", " AND ", " NOT ", "NEAR(", "*", ":"))


def words(q: str) -> list[str]:
    return [t for t in "".join(ch if ch.isalnum() else " " for ch in q).split() if t]


def stem_prefix(t: str) -> str:
    """Crude prefix for inflected words (Hungarian suffixes, plurals): 'hallucináció' -> 'halluci*'."""
    return f'"{t[:max(5, len(t) - 5)]}"*' if len(t) > 6 else f'"{t}"*'


def search(q: str, n: int, kind: str | None, full: bool):
    con = connect()
    sql = ("SELECT d.kind, d.title, c.locator, d.path, "
           + ("c.text" if full else "snippet(chunks_fts, 1, '«', '»', ' … ', 40)")
           + ", bm25(chunks_fts, 2.0, 1.0) AS score FROM chunks_fts "
           "JOIN chunks c ON c.id = chunks_fts.rowid JOIN documents d ON d.id = c.doc_id "
           "WHERE chunks_fts MATCH ?" + (" AND d.kind = ?" if kind else "") + " ORDER BY score LIMIT ?")
    if is_fts_syntax(q):
        attempts = [(q, None)]
    else:
        ws = words(q)
        attempts = [
            (" ".join(f'"{w}"' for w in ws), None),
            (" ".join(stem_prefix(w) for w in ws), "(no exact match; matched word prefixes)"),
            (" OR ".join(stem_prefix(w) for w in ws), "(no chunk has all terms; showing chunks with any)"),
        ]
    rows = []
    for match, note in attempts:
        rows = con.execute(sql, [match] + ([kind] if kind else []) + [n]).fetchall()
        if rows:
            if note:
                print(note + "\n")
            break
    for k, title, loc, path, text, score in rows:
        print(f"[{k}] {title} — {loc}  ({score:.1f})\n    {path}")
        print("    " + text.replace("\n", "\n    ") + "\n")
    if not rows:
        print("no matches")


def run_sql(q: str):
    con = connect()
    cur = con.execute(q)
    cols = [c[0] for c in cur.description or []]
    rows = cur.fetchall()
    if not cols:
        return
    out = [[("" if v is None else (f"{v:.6g}" if isinstance(v, float) else str(v))) for v in r] for r in rows]
    widths = [min(60, max([len(c)] + [len(r[i]) for r in out])) for i, c in enumerate(cols)]
    print(" | ".join(c.ljust(w) for c, w in zip(cols, widths)))
    print("-+-".join("-" * w for w in widths))
    for r in out:
        print(" | ".join((v if len(v) <= w else v[: w - 1] + "…").replace("\n", " ").ljust(w)
                         for v, w in zip(r, widths)))
    print(f"({len(rows)} rows)")


def schema():
    con = connect()
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type IN ('table','view') "
                                 "AND name NOT LIKE 'chunks_fts_%' AND name NOT LIKE 'sqlite_%' ORDER BY type, name"):
        print(sql + ";\n")
    for k, v in con.execute("SELECT key, value FROM meta"):
        print(f"-- {k}: {v}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=8)
    s.add_argument("--kind", help="slides|brief|transcript|report|readme|glossary|adr|prompt|code|filing|evidence|rationale")
    s.add_argument("--full", action="store_true", help="print whole chunks instead of snippets")
    q = sub.add_parser("sql")
    q.add_argument("query")
    sub.add_parser("schema")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build()
    elif a.cmd == "search":
        search(a.query, a.n, a.kind, a.full)
    elif a.cmd == "sql":
        run_sql(a.query)
    else:
        schema()


if __name__ == "__main__":
    main()
