"""Download open-access papers from several repositories. See README.md.

    python paper_downloader.py --out DIR 10.1371/journal.pone.0000308 1706.03762
    python paper_downloader.py --out DIR --file ids.txt
    python paper_downloader.py --out DIR --search "reversal curse language models" --limit 5
"""
import argparse
import csv
import html
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, quote_plus, urljoin

import requests

EMAIL = os.environ.get("PAPER_EMAIL")
CORE_KEY = os.environ.get("CORE_API_KEY")
S2_KEY = os.environ.get("S2_API_KEY")
MAX_BYTES = 100 * 1024 * 1024
ARXIV = re.compile(r"^(?:arxiv:|https?://arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)?"
                   r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?:\.pdf)?$", re.I)

session = requests.Session()
session.headers["User-Agent"] = "paper-downloader/1.0"


class Paper:
    title = year = authors = bibtex = None


def get(url, **kwargs):
    """GET with two retries on rate limits and server errors."""
    for attempt in range(3):
        r = session.get(url, timeout=30, **kwargs)
        if r.status_code not in (429, 500, 502, 503) or attempt == 2:
            r.raise_for_status()
            return r
        time.sleep(5 * (attempt + 1))


def parse_id(text):
    """Return ('arxiv', id) or ('doi', doi)."""
    text = re.sub(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)", "", text.strip(), flags=re.I)
    m = ARXIV.match(text)
    if m:
        return "arxiv", m.group(1)
    if re.match(r"^10\.\d{4,9}/\S+$", text):
        return "doi", text
    raise ValueError("not a DOI or arXiv id")


# Each source yields (url, version) for copies the repository itself marks as open.
# version: "published", "accepted", "submitted" (preprint) or "" when the source does not say.
# A url may be a repository landing page; see citation_pdf_url.
VERSION_RANK = {"published": 0, "accepted": 1, "": 2, "submitted": 3}


def version_of(location):
    return (location.get("version") or "").removesuffix("Version")


def by_version(found):
    return sorted(found, key=lambda c: VERSION_RANK.get(c[1], 2))


def arxiv(kind, ident):
    if kind == "arxiv":
        yield f"https://arxiv.org/pdf/{ident}", "submitted"


def openalex(kind, ident):
    if kind == "doi":
        work = get(f"https://api.openalex.org/works/doi:{quote(ident)}").json()
        found = []
        for loc in [work.get("best_oa_location")] + (work.get("locations") or []):
            if not (loc and loc.get("is_oa")):
                continue
            if loc.get("pdf_url"):
                found.append((loc["pdf_url"], version_of(loc)))
            if (loc.get("source") or {}).get("type") == "repository" and loc.get("landing_page_url"):
                found.append((loc["landing_page_url"], version_of(loc)))
        yield from by_version(found)


def europepmc(kind, ident):
    if kind == "doi":
        data = get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                   params={"query": f'DOI:"{ident}"', "format": "json", "resultType": "core"}).json()
        for hit in data["resultList"]["result"]:
            for url in (hit.get("fullTextUrlList") or {}).get("fullTextUrl", []):
                if url.get("documentStyle") == "pdf" and url.get("availabilityCode") in ("OA", "F"):
                    yield url["url"], ""


def semanticscholar(kind, ident):
    key = f"DOI:{ident}" if kind == "doi" else f"ARXIV:{ident}"
    data = get(f"https://api.semanticscholar.org/graph/v1/paper/{quote(key, safe=':/')}",
               params={"fields": "openAccessPdf,externalIds"}, headers={"x-api-key": S2_KEY} if S2_KEY else {}).json()
    url = (data.get("openAccessPdf") or {}).get("url")
    if url:
        yield url, ""
    preprint = (data.get("externalIds") or {}).get("ArXiv")
    if kind == "doi" and preprint:
        yield f"https://arxiv.org/pdf/{preprint}", "submitted"


def unpaywall(kind, ident):
    if kind == "doi" and EMAIL:
        data = get(f"https://api.unpaywall.org/v2/{quote(ident)}", params={"email": EMAIL}).json()
        found = []
        for loc in data.get("oa_locations") or []:
            if loc.get("url_for_pdf"):
                found.append((loc["url_for_pdf"], version_of(loc)))
            if loc.get("host_type") == "repository" and loc.get("url"):
                found.append((loc["url"], version_of(loc)))
        yield from by_version(found)


def core(kind, ident):
    if kind == "doi" and CORE_KEY:
        data = get("https://api.core.ac.uk/v3/search/works", params={"q": f'doi:"{ident}"'},
                   headers={"Authorization": f"Bearer {CORE_KEY}"}).json()
        for hit in data.get("results", []):
            if hit.get("downloadUrl"):
                yield hit["downloadUrl"], ""


SOURCES = [arxiv, openalex, europepmc, unpaywall, semanticscholar, core]


def metadata(kind, ident):
    paper = Paper()
    try:
        if kind == "doi":
            base = f"https://api.crossref.org/works/{quote(ident)}"
            paper.title = (get(base).json()["message"].get("title") or [None])[0]
            paper.bibtex = get(base + "/transform/application/x-bibtex").content.decode("utf-8")
            year = re.search(r"\byear\s*=\s*\{?(\d{4})", paper.bibtex)
            paper.year = year and year.group(1)
        else:
            feed = ET.fromstring(get("https://export.arxiv.org/api/query", params={"id_list": ident}).content)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            entry = feed.find("a:entry", ns)
            paper.title = " ".join(entry.findtext("a:title", "", ns).split())
            names = [a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns)]
            paper.year = entry.findtext("a:published", "", ns)[:4]
            paper.authors = " and ".join(names)
            key = re.sub(r"\W", "_", ident)
            paper.bibtex = (f"@misc{{arxiv_{key},\n  title = {{{paper.title}}},\n  author = {{{paper.authors}}},\n"
                            f"  year = {{{paper.year}}},\n  eprint = {{{ident}}},\n  archivePrefix = {{arXiv}}\n}}\n")
    except Exception as e:
        print(f"  metadata unavailable: {type(e).__name__}")
    return paper


def filename(paper, ident):
    stem = re.sub(r"[^\w\-. ]", "_", paper.title) if paper.title else "paper"
    tag = re.sub(r"[^\w.-]", "_", ident)
    return f"{stem[:80].strip(' .')}__{tag}.pdf"


# The checks below (title_matches, check_pdf, bot_wall) are adapted from
# fulltext-article-downloader, Copyright 2025 Anubhav Jain, BSD 3-Clause.
# Licence text: LICENSE-fulltext-article-downloader (next to this file)
MARKUP = re.compile(r"<[^>]+>|&[a-z]+;|&#\d+;")
SUPPLEMENT = re.compile(r"supporting information|supplementary (?:information|materials?|data|text|note)|"
                        r"electronic supplementary|reporting summary", re.I)
SUPPLEMENT_COVER = re.compile(r"in\s+the\s+format\s+provided\s+by\s+the\s+authors", re.I)
BOT_WALLS = {
    "Radware": ("perfdrive.com", "bot manager captcha"),
    "Cloudflare": ("/cdn-cgi/challenge-platform", "just a moment...", "attention required! | cloudflare"),
    "PerimeterX": ("perimeterx", "px-captcha"),
    "Imperva": ("_incapsula_", "incapsula incident"),
}


def title_matches(text, title, threshold=0.6):
    """True when most title words are in text, also trying with spacing removed."""
    words = lambda t: set(re.findall(r"[^\W_]{3,}", t.casefold()))
    wanted = words(MARKUP.sub(" ", title))
    if not wanted:
        return True
    squashed = re.sub(r"[\W_]", "", text.casefold())
    long_words = [w for w in wanted if len(w) >= 4] or list(wanted)
    return max(len(wanted & words(text)) / len(wanted),
               sum(w in squashed for w in long_words) / len(long_words)) >= threshold


def check_pdf(path, title):
    """Return why the file is not the wanted article, or None. title None skips the title test."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    try:
        reader = PdfReader(path, strict=False)
        pages = len(reader.pages)
        text = " ".join(reader.pages[i].extract_text() or "" for i in range(min(2, pages)))
    except Exception:
        return "unreadable PDF"
    if not text.strip():  # a scan cannot be checked; one or two such pages are a cover or stub
        return None if pages >= 3 else "no text and fewer than three pages"
    if SUPPLEMENT.search(text.lstrip()[:250]) or SUPPLEMENT_COVER.search(text[:800]):
        return "supplement, not the article"
    if title and not title_matches(text, title):
        return "title not in first pages"
    return None


def bot_wall(response, body=b""):
    """Name the bot-protection service that answered instead of the file, or None."""
    if (response.headers.get("cf-mitigated") or "").lower() == "challenge":
        return "Cloudflare"
    seen = (response.url or "").lower() + " " + body[:4096].decode("utf-8", "ignore").lower()
    return next((name for name, marks in BOT_WALLS.items() if any(m in seen for m in marks)), None)


class CitationPdf(HTMLParser):
    link = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or "").lower() == "citation_pdf_url" and not self.link:
            self.link = a.get("content")


def citation_pdf_url(page, base):
    """The PDF a landing page declares for indexers, as an absolute URL, or None."""
    parser = CitationPdf()
    parser.feed(page.decode("utf-8", "replace"))
    return urljoin(base, parser.link) if parser.link else None


class Refused(Exception):
    """Why a url gave no usable PDF. link: PDF declared by the landing page."""

    def __init__(self, reason, link=None):
        super().__init__(reason)
        self.link = link


def save_pdf(url, target, title, check=True):
    """Stream url to target. Raise Refused unless it is a PDF of the wanted article."""
    if not url.lower().startswith(("http://", "https://")):
        raise Refused("not a web address")
    part = target.with_suffix(".part")
    try:
        with get(url, stream=True) as r:
            size = 0
            with part.open("wb") as f:
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise Refused("too large")
                    f.write(chunk)
            with part.open("rb") as f:
                head = f.read(1024 * 1024)
            if not head.startswith(b"%PDF"):
                link = citation_pdf_url(head, r.url)
                wall = None if link else bot_wall(r, head)
                raise Refused(f"{wall} bot-protection challenge" if wall else "not a PDF", link)
        reason = check_pdf(part, title) if check else None
        if reason:
            raise Refused(f"rejected, {reason}")
        part.replace(target)
    except requests.HTTPError as e:
        try:
            body = e.response.content[:4096]
        except requests.RequestException:
            body = b""
        wall = bot_wall(e.response, body)
        raise Refused(f"{wall} bot-protection challenge" if wall else f"HTTP {e.response.status_code}")
    finally:
        part.unlink(missing_ok=True)


def candidates(kind, ident, notes):
    """(source, url, version) in the order to try: published copies as each source
    reports them, the rest afterwards, best version first."""
    later = []
    for source in SOURCES:
        try:
            for url, version in source(kind, ident):
                if version == "published":
                    yield source.__name__, url, version
                else:
                    later.append((source.__name__, url, version))
        except Exception as e:
            notes.append(f"{source.__name__} lookup: {type(e).__name__}")
    yield from sorted(later, key=lambda c: VERSION_RANK.get(c[2], 2))


def fetch(text, out, check=True):
    row = {"input": text, "title": "", "year": "", "status": "not found", "source": "", "url": "", "file": "", "notes": ""}
    try:
        kind, ident = parse_id(text)
    except ValueError as e:
        row.update(status="invalid", notes=str(e))
        return row, None
    paper = metadata(kind, ident)
    row.update(title=paper.title or "", year=paper.year or "")
    target = out / filename(paper, ident)
    if target.exists():
        row.update(status="already there", file=target.name)
        return row, paper.bibtex
    notes, tried = [], set()
    # An arXiv id names its file directly, so only DOI results are matched by title.
    title = paper.title if kind == "doi" else None

    def attempt(url):
        if url in tried:
            return False
        tried.add(url)
        save_pdf(url, target, title, check)
        return True

    for source, url, version in candidates(kind, ident, notes):
        while url:
            try:
                if attempt(url):
                    row.update(status="downloaded", source=source, url=url, file=target.name,
                               notes=f"version: {version or 'unknown'}")
                    return row, paper.bibtex
                break
            except Refused as e:
                notes.append(f"{source}: {e}")
                url = e.link
            except requests.RequestException as e:
                notes.append(f"{source}: {type(e).__name__}")
                break
    row["notes"] = "; ".join(notes)
    return row, paper.bibtex


def search(query, limit):
    data = get("https://api.openalex.org/works",
               params={"search": query, "filter": "is_oa:true,has_doi:true", "per-page": limit}).json()
    return [w["doi"] for w in data["results"]]


def missing_page(report):
    """Write nao_encontrados.html from the whole report: ids never obtained in any run. Returns their rows."""
    latest, got = {}, set()
    with report.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                key = parse_id(r["input"])
            except ValueError:
                continue
            latest[key] = r
            if r["status"] in ("downloaded", "already there"):
                got.add(key)
    missing = [(k, r) for k, r in latest.items() if k not in got]
    items = []
    for (kind, ident), r in missing:
        title = html.escape(r["title"] or ident)
        publisher = ("https://arxiv.org/abs/" if kind == "arxiv" else "https://doi.org/") + quote(ident, safe="/")
        scholar = "https://scholar.google.com/scholar?q=" + quote_plus(r["title"] or ident)
        year = f" ({html.escape(r['year'])})" if r["year"] else ""
        items.append(f'<li><b>{title}</b>{year}<br><code>{html.escape(ident)}</code><br>'
                     f'<a href="{html.escape(publisher)}" target="_blank" rel="noreferrer">Editora (pode exigir assinatura)</a> | '
                     f'<a href="{html.escape(scholar)}" target="_blank" rel="noreferrer">Buscar no Google Scholar</a></li>')
    body = f"<ol>{''.join(items)}</ol>" if items else "<p>Nada pendente.</p>"
    (report.parent / "nao_encontrados.html").write_text(
        '<!DOCTYPE html>\n<html lang="pt-BR"><meta charset="utf-8"><title>Papers não encontrados</title>'
        '<style>body{font:16px/1.5 sans-serif;max-width:50em;margin:2em auto;padding:0 1em}li{margin-bottom:1em}</style>'
        f"<h1>Papers não encontrados ({len(missing)})</h1>{body}</html>\n", encoding="utf-8")
    return [(ident, r) for (_, ident), r in missing]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ids", nargs="*", help="DOIs, arXiv ids or their URLs")
    ap.add_argument("--file", type=Path, help="text file, one id per line, # for comments")
    ap.add_argument("--search", help="search OpenAlex for open-access works")
    ap.add_argument("--limit", type=int, default=5, help="maximum search results (default 5, max 50)")
    ap.add_argument("--no-check", action="store_true", help="keep any PDF, without the title and supplement checks")
    ap.add_argument("--out", type=Path, required=True, help="download folder, away from any scripts")
    args = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")

    ids = list(args.ids)
    if args.file:
        ids += [l.strip() for l in args.file.read_text(encoding="utf-8-sig").splitlines()
                if l.strip() and not l.startswith("#")]
    if args.search:
        ids += search(args.search, max(1, min(args.limit, 50)))
    if not ids:
        ap.error("give ids, --file or --search")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    rows = []
    bib_path = out / "bibtex.bib"
    old_bib = bib_path.read_text(encoding="utf-8") if bib_path.exists() else ""
    for n, text in enumerate(dict.fromkeys(ids), 1):
        row, bib = fetch(text, out, not args.no_check)
        rows.append(row)
        print(f"[{n}] {row['status']}: {text} {row['source']} {row['notes'] if row['status'] == 'downloaded' else ''}", flush=True)
        if bib and bib.strip() not in old_bib:
            old_bib += bib.strip() + "\n\n"
        time.sleep(1)
    bib_path.write_text(old_bib, encoding="utf-8")

    report = out / "report.csv"
    new = not report.exists()
    with report.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        if new:
            w.writeheader()
        w.writerows(rows)
    got = sum(r["status"] in ("downloaded", "already there") for r in rows)
    print(f"{got}/{len(rows)} available in {out}")
    missing = missing_page(report)
    if missing:
        print(f"\nNot found ({len(missing)}, all runs in this folder):")
        for ident, r in missing:
            print(f"  - {ident}  {r['title']}")
        print(f"Links for manual download: {out / 'nao_encontrados.html'}")
    return 0 if got == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
