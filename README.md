# paper_downloader

Downloads open-access PDFs by DOI, arXiv id or search, with BibTeX and a CSV report.

    python <path to AI_research>/SHARED/paper_downloader/paper_downloader.py --out DIR 10.1371/journal.pone.0000308 1706.03762
    ... --out DIR --file ids.txt
    ... --out DIR --search "reversal curse language models" --limit 5

Sources, tried in this order: arXiv, OpenAlex, Europe PMC, Unpaywall, Semantic Scholar, CORE. Metadata: Crossref and arXiv.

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

## Limits

Only open copies are fetched; Sci-Hub and Anna's Archive are deliberately not sources. A paper with no open copy is reported as `not found`; get it through a library, the publisher or the authors.

Needs `requests` from the main Python, so do not run with `-I`. Downloaded PDFs are untrusted: keep them away from scripts. To read them, see `../pdf_text/README.md`.
