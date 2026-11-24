# BibTeX entries

A search can add a BibTeX entry to every result. It is off by default:
- CLI: `--bibtex` adds the entries to the report, `--format bibtex` prints only them, as a `.bib` file; `--bibtex-abstracts` adds abstracts too;
- MCP: `bibtex="entries"` adds them, `output_format="bibtex"` returns only them; `bibtex="abstracts"` adds abstracts too;
- library: `search(..., bibtex="entries")` or `attach_bibtex(results, config)`; abstracts with `bibtex="abstracts"` in either;
- GUI: pick **BibTeX** or **BibTeX with abstracts** under the queries.

The abstract option implies the entries.

Entries are classic BibTeX, which works with bibtex/natbib and with biblatex/biber. Files are UTF-8: accented letters are kept as they are.

## Where the fields come from

Each result goes down this chain and stops at the first step that works. The entry's `origin` says which one was used, and `note` says why an earlier step failed.

| Origin | Used when | Fields |
|---|---|---|
| `doi` | A DOI is known and its registration agency answers with metadata | Everything the agency has registered: type, authors and editors, title, journal or book, volume, number, pages, publisher, year, month, ISBN/ISSN, DOI |
| `metadata` | The DOI step failed or there was no DOI, and the result comes from an academic source or has an arXiv id | Type from the sources' publication type, authors, title, venue and publisher, volume, number, pages, year, DOI, arXiv eprint, URL |
| `web` | Every other result | Title, the site as `howpublished`, author and year when the source reports them (GitHub owner and creation year, for example), URL, `note = {Accessed: YYYY-MM-DD}` |

The DOI step tries these DOIs, in order:
1. the result's own DOI;
2. a DOI found in one of its URLs: a `doi.org` link, or a publisher URL such as `dl.acm.org/doi/10.1145/...`, without view suffixes such as `/full` or `/pdf`;
3. for an arXiv paper, the DataCite DOI `10.48550/arxiv.<id>` that arXiv registers for every preprint.

A DOI is looked up through content negotiation on doi.org, which covers Crossref, DataCite (arXiv, Zenodo), mEDRA, JaLC and the other agencies. The record is asked for as CSL-JSON.
- doi.org gets a HEAD request first, and the answer is followed only when it points to a known metadata service.
- An agency that offers no metadata would send the request on to the publisher's page, so that page is never downloaded. The tool downloads no page at all: web entries are built from the search results alone.
- Rate limits, server errors and dropped connections are retried as `max_retries` says, for the HEAD request too.
- A DOI that is not registered moves on to the next candidate, and so does any other failure (a network error, a rate limit, a record that cannot be read). When no candidate works, the result falls back to `metadata` or `web`, and the reason goes in `note`. A failure never costs the rest of the report.

When the agency registered a work without its authors, the authors reported by the sources are used, if there are any.

## Abstracts

Abstracts are off by default, because they make entries long and most styles never print them. When they are on:
1. the abstract registered with the DOI comes first, when the agency has one: DataCite always has one for arXiv, Crossref only when the publisher deposited it;
2. otherwise, the whole abstract a search source reported (arXiv, Semantic Scholar, OpenAlex, Crossref, Europe PMC, IETF RFC), at any origin. The 500-character snippet is not used for this;
3. a result with neither keeps its snippet in `annote`. Standard styles do not print that field, and annotated styles and reference managers keep it. The snippet does not go in `note`, because styles print `note` in the bibliography and it already holds the access date of web entries.

Abstracts cost no extra request: the DOI record is the one the entry is built from, and the sources' abstracts are already in their search answers. A leading "Abstract" heading is dropped, markup is stripped, and the text is escaped like any other field.

## Types

| Agency type (CSL or Crossref) | BibTeX |
|---|---|
| `article-journal`, `journal-article` | `article` (`journal`) |
| `paper-conference`, `proceedings-article` | `inproceedings` (`booktitle`) |
| `book`, `monograph`, `edited-book`, `reference-book` | `book` |
| `chapter`, `book-chapter`, `book-section` | `incollection` (`booktitle`) |
| `report` | `techreport` (`institution`), RFCs for example |
| `thesis`, `dissertation` | `phdthesis` (`school`) |
| anything else, and every arXiv preprint | `misc` (`howpublished`) |

At the `metadata` step the sources' publication type maps the same way: `article`, `conference-paper` (`inproceedings`), `chapter` (`incollection`), `book`, `report` (`techreport`), `thesis` (`phdthesis`). An article, paper or chapter needs a venue other than arXiv; without one it falls back as below. A result without a type becomes an `article` when it has a venue, except a preprint outside arXiv (a preprint server named as venue), which stays a `misc` with the venue as `howpublished`.

An arXiv preprint gets `howpublished = {arXiv preprint arXiv:<id>}`, plus `eprint` and `archivePrefix` for biblatex. When there are no authors, the editors take their place, except in edited volumes: an RFC's editor, for example, becomes its author.

## Keys and formatting

- **Keys** are made of the first author's family name, the year and the first significant title word, in lowercase ASCII: `lecun2015deep`.
  - Without an author, the site's name takes the author's place (`wikipediaretrieval`). Without either, the title word comes before the year (`master2024`).
  - Keys are unique within a report: a repeated key gets `a`, `b`, ... appended.
- **Names** from the DOI record are written `Family, Given`; names from the sources are kept as `Given Family`, which BibTeX reads the same way (Europe PMC's are built from its first and last name fields). An organisation is escaped and wrapped in braces, and so is a name holding the word "and" (`{Bill and Melinda Gates Foundation}`), which BibTeX would otherwise split into several people.
- **Escaping**: `& % $ # _ { } ~ ^ \` are escaped. `url`, `doi` and `eprint` are written as they are.
- **Titles**: a word with a capital after its first letter (`BERT`, `AlphaFold`, `iPhone`) is wrapped in braces, so a style cannot change its case.
- **Pages** use `--`, and months use the `jan`...`dec` macros.

## Limits

- At the `metadata` step, a conference is told from a journal only when a source reports the type (Semantic Scholar, OpenAlex, Crossref); otherwise the venue becomes `journal` in an `@article`. arXiv's `journal_ref` is a free-text reference, and it ends up there as it is. Volume, number and pages may come from different sources, each the first in rank order that reported it.
- No title search on Crossref is attempted when the DOI is missing, because it could match a different paper.
- DOI lookups run one at a time, because Crossref's public pool allows one concurrent request and five a second. A lookup takes about one to four seconds, so ten scholarly results take some tens of seconds. Successful records are cached while the process runs, so a second GUI search does not repeat them. Web results need no request.
- Web entries carry no author or date unless the source reports them. Reading them from the page itself would mean downloading it, which this tool never does.
