"""Read-only OAM shadow report. Never opens or writes a database."""
from __future__ import annotations

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://api.finanstilsynet.dk/ESAP_PublicAPI/v1"
ALLOWED = {"api.finanstilsynet.dk", "saesappublicprd.blob.core.windows.net"}
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_DOCUMENTS = 6
MAX_BYTES = 8 * 1024 * 1024
NUMBER = r"(?:[0-9]{1,3}(?:[., ][0-9]{3})+|[0-9]+)"
TOTAL = re.compile(
    r"(?<![\w-])(?:holds?(?:\s+now)?\s+(?:a total of|in total)"
    r"|(?:ejer|besidder|beholder)(?:\s+(?:(?!ikke\b|i\s+alt\b)[\w./&-]+)){0,9}\s+i alt)"
    r"\s+(" + NUMBER + r")"
    r"\s*(?:stk\.?\s+)?(?:treasury shares|own shares|egne aktier)\b",
    re.IGNORECASE,
)
# DSV states the share count before the per-share denomination, not as DKK.
DSV_TOTAL = re.compile(
    r"\bDSV A/S holds a total of (" + NUMBER + r") shares of a nominal value of "
    r"DKK 1(?:[.,]00)? in DSV A/S\b",
    re.IGNORECASE,
)
PCT = re.compile(r"^[\s,]*(?:corresponding to|svarende til)\s+(\d{1,3}(?:[.,]\d+)?)\s*%", re.I)
CLASS = re.compile(r"\b(?:class\s+[A-Z]\s+(?:shares|stock)|[A-Z]-aktier|share class)\b", re.I)


def safe_url(url):
    p = urlsplit(url)
    if p.scheme != "https" or p.netloc not in ALLOWED or p.username or p.password:
        raise ValueError("Unapproved OAM document or redirect host")
    return urlunsplit((p.scheme, p.netloc, quote(p.path, safe="/%"), p.query, ""))


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, safe_url(newurl))


OPENER = build_opener(SafeRedirect())


def get_bytes(url, payload=None):
    headers = {"Accept-Language": "da-DK", "User-Agent": "OMXC25-Predictor-OAM-shadow/0.1"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    with OPENER.open(Request(safe_url(url), headers=headers, data=data), timeout=20) as res:
        raw = res.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("OAM response exceeds size limit")
    return raw


def api(path, payload=None):
    return json.loads(get_bytes(BASE + path, payload))


def parse_totals(text, issuer_id=None):
    """Only explicit issuer balances. Missing or conflicting values remain review items."""
    normalized = " ".join(text.replace("\u00ad", "").split())
    results = []
    patterns = (TOTAL, DSV_TOTAL) if issuer_id == "DK-58233528" else (TOTAL,)
    for m in (match for pattern in patterns for match in pattern.finditer(normalized)):
        n = int(re.sub(r"\D", "", m.group(1)))
        pct = PCT.match(normalized[m.end():m.end() + 120])
        p = Decimal(pct.group(1).replace(",", ".")) if pct else None
        if p is not None and (not 0 <= p <= 100 or (n == 0 and p != 0)):
            raise ValueError("Invalid reported percentage")
        results.append((n, p))
    return set(results)


def consolidate(totals):
    counts = {n for n, _ in totals}
    percents = {p for _, p in totals if p is not None}
    if not counts:
        return "NO_EXPLICIT_TOTAL", None, None
    if len(counts) != 1 or len(percents) > 1:
        return "CONFLICTING_TOTALS", None, None
    return "CANDIDATE", next(iter(counts)), next(iter(percents), None)


def search_rows(issuers, start, end, fetch=api):
    filters = [
        {"type": "dropdown", "key": "IssuerFilter", "options": list(issuers)},
        {"type": "dropdown", "key": "CategoryFilter", "options": ["ADIOSH"]},
        {"type": "daterange", "key": "PublicationDateFilter",
         "min": start.isoformat(), "max": end.isoformat()},
    ]
    seen = {}
    expected_count = None
    for page in range(1, MAX_PAGES + 1):
        obj = fetch("/api/esap/search", {"filters": filters, "page": page, "pageSize": PAGE_SIZE})
        paging, rows = obj["paging"], obj["data"]["rows"]
        if paging["page"] != page or paging["totalPages"] > MAX_PAGES:
            raise ValueError("Unexpected pagination; refusing to emit partial report")
        if expected_count is None:
            expected_count = paging["totalCount"]
        if expected_count != paging["totalCount"]:
            raise ValueError("OAM result changed during pagination; retry window")
        for row in rows:
            msg_id = row["id"]
            if not isinstance(msg_id, str) or not re.fullmatch(r"[0-9]+", msg_id):
                raise ValueError("Unexpected OAM id")
            if msg_id in seen and row != seen[msg_id]:
                raise ValueError("Conflicting metadata for duplicate OAM id")
            seen[msg_id] = row
        if page >= paging["totalPages"]:
            if len(seen) != expected_count:
                raise ValueError("Incomplete OAM result; retry window")
            return list(seen.values())
    raise ValueError("Pagination limit reached")


def details(msg_id):
    doc = api(f"/api/esap/details/{msg_id}")
    vals = {}
    links = set()
    for section in doc["sections"]:
        for element in section["elements"]:
            value = element.get("value", {})
            key = element.get("key", {}).get("name")
            if value.get("type") == "text":
                vals[section["heading"], key] = value["value"]
            elif value.get("type") == "link" and urlsplit(value["url"]).path.lower().endswith((".pdf", ".html", ".htm")):
                links.add(safe_url(value["url"]))
    if vals.get(("Indberetning", "Meddelelses-ID")) != msg_id:
        raise ValueError("OAM detail id does not match search row")
    return vals, sorted(links)


def attachment_body(raw, mime):
    """Unwrap the short form-data header used by some OAM attachments."""
    if not raw.startswith(b"Content-Disposition:"):
        return raw
    header, sep, body = raw.partition(b"\r\n\r\n")
    pattern = br"(?im)^Content-Type:[ \t]*" + re.escape(mime) + br"[ \t]*\r?$"
    if not sep or len(header) > 1024 or not re.search(pattern, header):
        raise ValueError("Unexpected OAM attachment content type")
    return body


def pdf_payload(raw):
    body = attachment_body(raw, b"application/pdf")
    if body.startswith(b"%PDF-"):
        return body
    raise ValueError("OAM attachment is not a PDF")


class AnnouncementText(HTMLParser):
    """Read plain text only; never render markup or load external resources."""

    SKIP = {"head", "script", "style", "template", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_payload_text(raw):
    body = attachment_body(raw, b"text/html").decode("utf-8-sig")
    if not re.match(r"\s*<(?:!doctype\s+html|html|head|body|p|div|h[1-6]|table)\b", body, re.I):
        raise ValueError("OAM attachment is not supported HTML")
    parser = AnnouncementText()
    parser.feed(body)
    parser.close()
    return " ".join(parser.parts)


def pdf_text(link):
    pdf = pdf_payload(get_bytes(link))
    run = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True,
                         check=True, timeout=15)
    return run.stdout.decode("utf-8")


def document_text(link):
    path = urlsplit(safe_url(link)).path.lower()
    if path.endswith(".pdf"):
        return pdf_text(link)
    if path.endswith((".html", ".htm")):
        return html_payload_text(get_bytes(link))
    raise ValueError("Unsupported OAM attachment format")


def inspect(row, issuers, require_share_class_review=frozenset()):
    msg_id = row["id"]
    result = {
        "oam_id": msg_id, "issuer": row["IssuerColumn"], "title": row["HeadlineColumn"],
        "published_local": row["PublicationDateColumn"], "registered_local": row["RegistrationDateColumn"],
        "details_url": f"{BASE}/api/esap/details/{msg_id}",
        "observation_as_of": None, "share_class": None, "total_shares_held": None,
        "reported_pct": None, "documents": [], "used_documents": [], "reason": None,
    }
    try:
        vals, links = details(msg_id)
        issuer_id = vals[("Udsteder", "CVR-nr.")]
        result["issuer_id"] = issuer_id
        result["lei"] = vals.get(("Udsteder", "LEI-kode"))
        if issuer_id not in issuers or vals.get(("Indberetning", "Type")) != "Egne aktier":
            raise ValueError("OAM issuer or category not in the expected filter")
        result["tickers"] = list(issuers[issuer_id])
        result["documents"] = links
        if len(issuers[issuer_id]) != 1 or issuer_id in require_share_class_review:
            result["status"] = "SHARE_CLASS_REVIEW"
            return result
        if not links:
            result["status"] = "NO_SUPPORTED_DOCUMENT"
            return result
        if len(links) > MAX_DOCUMENTS:
            raise ValueError("Too many attachments; manual review required")
        found = set()
        for link in links:
            text = document_text(link)
            values = parse_totals(text, issuer_id)
            if values:
                if CLASS.search(" ".join(text.split())):
                    result["status"] = "SHARE_CLASS_REVIEW"
                    return result
                result["used_documents"].append(link)
                found |= values
        status, n, pct = consolidate(found)
        result.update(status=status, total_shares_held=n, reported_pct=str(pct) if pct is not None else None)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        result.update(status="REVIEW_ERROR", reason=str(exc)[:240])
    return result


def summarize(issuers, observations):
    output = []
    for key, tickers in issuers.items():
        matches = [r for r in observations if r.get("issuer_id") == key]
        matches.sort(key=lambda r: datetime.strptime(r["published_local"], "%d-%m-%Y %H:%M:%S"), reverse=True)
        latest = matches[0] if matches else {}
        output.append({"issuer_id": key, "tickers": list(tickers), "latest_oam_id": latest.get("oam_id"),
                       "status": latest.get("status", "NO_NEW_MATCH_KEEP_BASELINE"),
                       "candidate_shares": latest.get("total_shares_held"),
                       "candidate_pct": latest.get("reported_pct")})
    return output


def load_issuer_policy(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    result = {}
    class_review = set()
    for row in rows:
        key = row["issuer_id"].strip()
        tickers = tuple(x.strip() for x in row["tickers"].split("|"))
        if not key or not all(tickers) or key in result:
            raise ValueError("Empty or duplicate issuer mapping")
        flag = row.get("require_share_class_review", "false").strip().lower()
        if flag not in {"true", "false"}:
            raise ValueError(f"Invalid share-class review setting for {key}")
        if flag == "true" or len(tickers) > 1:
            class_review.add(key)
        result[key] = tickers
    if not result:
        raise ValueError("Empty issuer allowlist")
    return result, frozenset(class_review)


def load_issuers(path):
    return load_issuer_policy(path)[0]


def rows_available_as_of(rows, as_of):
    """For historical playback, exclude notices not yet registered on that date."""
    return [row for row in rows if datetime.strptime(
        row["RegistrationDateColumn"], "%d-%m-%Y %H:%M:%S").date() <= as_of]


def read_baselines(database, issuers, as_of):
    """Report latest prior rows as recorded; don't choose between conflicting sources."""
    import duckdb

    all_tickers = sorted({t for tickers in issuers.values() for t in tickers})
    with duckdb.connect(str(database), read_only=True) as db:
        rows = db.execute("""
            SELECT ticker, as_of_date, shares, share_pct, source_type, source
            FROM treasury_shares
            WHERE ticker IN (SELECT unnest(?)) AND as_of_date <= ?
            QUALIFY as_of_date = max(as_of_date) OVER (PARTITION BY ticker)
            ORDER BY ticker, source
        """, [all_tickers, as_of]).fetchall()
    result = {ticker: [] for ticker in all_tickers}
    for ticker, prior_date, shares, pct, source_type, source in rows:
        result[ticker].append({"as_of": str(prior_date), "shares": shares,
                               "pct": pct, "source_type": source_type, "source": source})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(ZoneInfo("Europe/Copenhagen")).date())
    parser.add_argument("--lookback", type=int, default=14)
    parser.add_argument("--issuer-map", type=Path, default=ROOT / "config/oam_treasury_pilot.csv")
    parser.add_argument("--baseline-db", type=Path, help="Optional DuckDB to read in read-only mode")
    args = parser.parse_args()
    if not 1 <= args.lookback <= 90:
        parser.error("--lookback must be 1–90 days")
    if not shutil.which("pdftotext"):
        parser.error("pdftotext is required (Linux: poppler-utils)")
    issuers, require_share_class_review = load_issuer_policy(args.issuer_map)
    start = args.as_of - timedelta(days=args.lookback)
    rows = rows_available_as_of(search_rows(issuers, start, args.as_of), args.as_of)
    with ThreadPoolExecutor(max_workers=2) as pool:
        observations = list(pool.map(lambda row: inspect(row, issuers, require_share_class_review), rows))
    summary = summarize(issuers, observations)
    if args.baseline_db:
        baselines = read_baselines(args.baseline_db, issuers, args.as_of)
        for row in summary:
            row["previous"] = {ticker: baselines[ticker] for ticker in row["tickers"]}
    print(json.dumps({"mode": "report_only", "date_range": [str(start), str(args.as_of)],
                      "issuers": summary, "observations": observations},
                     ensure_ascii=False, indent=2))
    if any(row["status"] == "REVIEW_ERROR" for row in observations):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
