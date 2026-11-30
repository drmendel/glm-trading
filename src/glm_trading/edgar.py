"""SEC EDGAR Filings: listing, Availability Time, text extraction and point-in-time selection.

EDGAR's `acceptanceDateTime` is the moment the SEC accepted the filing, in UTC, to the second.
It is the Availability Time of a Filing. `filingDate` has no time of day and is never used.
"""

from __future__ import annotations

import json
import re
import time as _time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import warnings

import requests
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from .config import Config

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"


@dataclass(frozen=True)
class Filing:
    accession: str
    form: str
    items: str
    accepted_utc: str  # ISO 8601, UTC
    primary_document: str
    url: str

    @property
    def accepted(self) -> datetime:
        return datetime.fromisoformat(self.accepted_utc.replace("Z", "+00:00"))

    def accepted_local(self, tz: str) -> datetime:
        return self.accepted.astimezone(ZoneInfo(tz))


def decision_cutoff(day: date, cfg: Config) -> datetime:
    """The Decision Date's 16:00 New York moment as an aware datetime."""
    return datetime.combine(day, cfg.decision_time, tzinfo=ZoneInfo(cfg.market_tz))


def is_available(filing: Filing, day: date, cfg: Config) -> bool:
    return filing.accepted <= decision_cutoff(day, cfg)


def available_filings(filings: list[Filing], day: date, cfg: Config) -> list[Filing]:
    """Filings a Decision on `day` may use: accepted by the cut-off and not older than the max age."""
    cutoff = decision_cutoff(day, cfg)
    oldest = cutoff - timedelta(days=cfg.evidence_max_age_days)
    out = [f for f in filings if oldest <= f.accepted <= cutoff]
    return sorted(out, key=lambda f: f.accepted)


def _session(cfg: Config) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": cfg.sec_user_agent, "Accept-Encoding": "gzip, deflate"})
    return s


def _get(s: requests.Session, url: str) -> requests.Response:
    _time.sleep(0.15)  # stay well under the SEC's 10 requests/second limit
    r = s.get(url, timeout=60)
    r.raise_for_status()
    return r


def list_filings(cfg: Config, start: date, end: date, refresh: bool = False) -> list[Filing]:
    """OXY Filings of the configured forms accepted between `start` and `end` (inclusive)."""
    index_path = cfg.edgar_dir / "filings.json"
    if index_path.exists() and not refresh:
        return [Filing(**f) for f in json.loads(index_path.read_text())["filings"]]
    s = _session(cfg)
    sub = _get(s, SUBMISSIONS_URL.format(cik=cfg.cik)).json()
    check_identity(sub, cfg)
    r = sub["filings"]["recent"]
    out = []
    for i, form in enumerate(r["form"]):
        if form not in cfg.filing_forms:
            continue
        accepted = r["acceptanceDateTime"][i]
        acc_day = datetime.fromisoformat(accepted.replace("Z", "+00:00")).date()
        if not (start <= acc_day <= end):
            continue
        acc = r["accessionNumber"][i]
        doc = r["primaryDocument"][i]
        out.append(
            Filing(
                accession=acc,
                form=form,
                items=r["items"][i],
                accepted_utc=accepted,
                primary_document=doc,
                url=ARCHIVE_URL.format(cik=cfg.cik, acc=acc.replace("-", ""), doc=doc),
            )
        )
    out.sort(key=lambda f: f.accepted_utc)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(
            {"company": sub["name"], "cik": cfg.cik, "tickers": sub["tickers"], "filings": [asdict(f) for f in out]},
            indent=2,
        )
    )
    return out


class IdentityError(ValueError):
    pass


def check_identity(submissions: dict, cfg: Config) -> None:
    """Refuse to use filings that do not belong to the configured company and ticker."""
    if int(submissions.get("cik", -1)) != cfg.cik:
        raise IdentityError(f"CIK mismatch: {submissions.get('cik')} != {cfg.cik}")
    if cfg.ticker not in submissions.get("tickers", []):
        raise IdentityError(f"ticker {cfg.ticker} not in {submissions.get('tickers')}")
    if cfg.company_name not in submissions.get("name", "").upper():
        raise IdentityError(f"company name mismatch: {submissions.get('name')}")


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for tag in soup.find_all(lambda t: t.name and t.name.lower() in ("ix:header",)):
        tag.decompose()
    for tag in soup.find_all(style=re.compile(r"display:\s*none", re.I)):
        tag.decompose()
    text = soup.get_text(" ")
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()


def mdna_section(text: str) -> str:
    """The Management's Discussion and Analysis section of a 10-Q/10-K (skipping the table of contents)."""
    # A table-of-contents entry is followed within a few hundred characters by the next item
    # ("Item 7A" / "Item 3" / "Quantitative and Qualitative"); the real heading is followed by prose.
    toc_follow = re.compile(r"Item\s*7A|Item\s*3\b|Quantitative\s+and\s+Qualitative", re.I)
    # Prefer the numbered item heading ("Item 7. Management's ..." in a 10-K, "Item 2." in a 10-Q).
    heading = re.compile(r"Item\s*[27]\s*\.?\s*Management[’'`]?s\s+Discussion\s+and\s+Analysis", re.I)
    headed = [m.start() for m in heading.finditer(text) if not toc_follow.search(text[m.start() : m.start() + 400])]
    if headed:
        return text[headed[-1]:]
    pattern = re.compile(r"management[’'`s]{0,2}\s*s?\s*discussion\s+and\s+analysis", re.I)
    hits = [m.start() for m in pattern.finditer(text)]
    if not hits:
        return text
    for h, nxt in zip(hits, hits[1:] + [len(text)]):
        if toc_follow.search(text[h : h + 400]):
            continue
        if nxt - h > 5_000:
            return text[h:]
    return text[hits[-1]:]


def filing_text(filing: Filing, cfg: Config, refresh: bool = False) -> str:
    """Plain text an LLM reads for one Filing, cached under data/edgar/ (public domain, safe to commit)."""
    path = cfg.edgar_dir / "text" / f"{filing.accession}.txt"
    if path.exists() and not refresh:
        return path.read_text()
    s = _session(cfg)
    acc_dir = filing.accession.replace("-", "")
    parts = [html_to_text(_get(s, filing.url).text)]
    if filing.form.startswith("8-K"):
        idx = _get(s, INDEX_URL.format(cik=cfg.cik, acc=acc_dir)).json()
        names = [it["name"] for it in idx["directory"]["item"]]
        exhibit = re.compile(r"ex(hibit)?[-_]?99", re.I)
        for name in sorted(n for n in names if exhibit.search(n) and n.lower().endswith((".htm", ".html"))):
            body = html_to_text(_get(s, ARCHIVE_URL.format(cik=cfg.cik, acc=acc_dir, doc=name)).text)
            parts.append(f"=== EXHIBIT {name} ===\n{body}")
        text = "\n\n".join(parts)
    else:
        text = mdna_section(parts[0])
    text = text[: cfg.filing_text_max_chars]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return text
