# paper_downloader

Downloads open-access PDFs by DOI, arXiv id or search, with BibTeX and a CSV report.

    python <path to AI_research>/SHARED/paper_downloader/paper_downloader.py --out DIR 10.1371/journal.pone.0000308 1706.03762
    ... --out DIR --file ids.txt
    ... --out DIR --search "reversal curse language models" --limit 5

Sources, tried in this order: arXiv, OpenAlex, Europe PMC, Unpaywall, Semantic Scholar, CORE. Metadata: Crossref and arXiv.

For a DOI, a copy that a source marks as published is taken first; otherwise the order of preference is accepted manuscript, unstated, preprint (including the arXiv copy listed by Semantic Scholar). `report.csv` records the version in `notes`; check it before citing page or theorem numbers. A repository landing page is followed to the PDF it declares (`citation_pdf_url`).

Each PDF is checked: supplements, unreadable files and, for DOIs, files without the title in the first two pages are rejected and the next copy is tried. The check can be wrong (translated or reworded titles), so `--no-check` turns it off. A file already in DIR is not rechecked. Bot-protection challenges are named in `notes` and not worked around.

Optional environment variables:

| Variable | Effect |
| --- | --- |
| `PAPER_EMAIL` | enables Unpaywall, which requires a contact e-mail; it is sent to that service |
| `CORE_API_KEY` | enables CORE |
| `S2_API_KEY` | higher Semantic Scholar rate limit |

Output in DIR: the PDFs, `bibtex.bib`, `report.csv` (appended at each run; says which source served each file). Exit code 1 if anything was not obtained.

Papers not obtained are listed at the end of the run and in `DIR/nao_encontrados.html`, with a publisher link (may need a subscription) and a Google Scholar search link for each. The page covers every run in that folder. A manual download is not detected, so that entry stays on the page.

## Origin

Based on [PyPaperBot](https://github.com/ferru97/PyPaperBot) by ferru97: the idea of fetching papers by identifier or search and writing BibTeX and a CSV report comes from it. The code here is separate and does not need PyPaperBot installed.

Also based on [fulltext-article-downloader](https://github.com/computron/fulltext-article-downloader) (`fulltext_article_downloader`), Copyright 2025 Anubhav Jain, BSD 3-Clause ([licence](LICENSE-fulltext-article-downloader)). Adapted from it: the PDF check (title and supplement tests), the version ranking of open copies, following a landing page's `citation_pdf_url`, the arXiv copy listed by Semantic Scholar, and bot-protection detection. The code here is separate and does not need that package installed.

## Limits

Only open copies are fetched; Sci-Hub and Anna's Archive are deliberately not sources. A paper with no open copy is reported as `not found`; get it through a library, the publisher or the authors.

Needs `requests` and, for the PDF check, `pypdf` (skipped if absent) from the main Python, so do not run with `-I`. Downloaded PDFs are untrusted: keep them away from scripts. To read them, see `../pdf_text/README.md`.
