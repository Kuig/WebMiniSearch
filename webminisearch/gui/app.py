"""Streamlit interface: settings in the sidebar, queries and ranked results in the main area."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd
import streamlit as st

from webminisearch import ai_client, engine, logger
from webminisearch.ai_client import prepare_ai_process
from webminisearch.config import SAFESEARCH_LEVELS, SearchConfig, config_path
from webminisearch.models import SearchReport, SourceInfo
from webminisearch.render import bibtex_caption, format_ranks, render_bibtex, render_markdown
from webminisearch.sources import GROUPS, SOURCES, list_sources, resolve_sources

logger.set_backend("streamlit")
prepare_ai_process()
st.set_page_config(page_title="WebMiniSearch", page_icon=":material/travel_explore:", layout="wide")


def _default_sources(config: SearchConfig, available: list[str]) -> list[str]:
    try:
        names = [s.name for s in resolve_sources(config.default_sources)]
    except ValueError:
        return []
    return [n for n in names if n in available]


_SETTING_FIELDS = ("max_results", "rrf_k", "timeout", "max_retries", "max_workers",
                   "region", "safesearch", "wikipedia_language", "stackexchange_site",
                   "google_ai_model", "google_ai_timeout")
"""Settings edited by one sidebar widget each, under a session-state key of the same name."""


def _sidebar_config(base: SearchConfig, available: list[str]) -> SearchConfig:
    """Build the configuration the sidebar describes, used both to search and to save.

    A weight equal to its source's default is left out, and weights of sources
    not available here are kept from the loaded configuration.
    """
    weights = dict(base.source_weights)
    for name in available:
        weights[name] = float(st.session_state[f"weight_{name}"])
    return replace(
        base,
        default_sources=list(st.session_state.sources),
        source_weights={
            name: w for name, w in weights.items()
            if name not in SOURCES or w != SOURCES[name].default_weight
        },
        **{name: st.session_state[name] for name in _SETTING_FIELDS},
    )


@st.cache_data(ttl=3600, show_spinner=False)
def _google_models() -> tuple[list[str], str | None]:
    """List the Gemini models once per hour; a failure is cached too, as its message.

    Returns:
        The model ids and ``None``, or an empty list and the error message.
    """
    try:
        return ai_client.list_google_models(), None
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


def _model_options(listed: list[str], current: str) -> list[str]:
    """Return the listed models, with the current one added so a saved choice is never lost."""
    return listed if current in listed else [current, *listed]


def _select_group(group: str, available: list[str]) -> None:
    """Replace the selected sources with the available members of a group."""
    st.session_state.sources = [name for name in GROUPS[group] if name in available]


def _source_label(info: SourceInfo) -> str:
    details = []
    if info.upstream != info.name:
        details.append(f"{info.upstream} results")
    if info.note:
        details.append(info.note)
    return f"{info.name} ({'; '.join(details)})" if details else info.name


def _global_table(report: SearchReport) -> pd.DataFrame:
    return pd.DataFrame([
        {
            "rank": r.global_rank,
            "title": r.title,
            "url": r.url,
            "score": r.score,
            "lists": f"{r.appearances}/{report.lists_ok}",
            "citations": r.citation_count,
            "sources": r.sources,
            "ranks": format_ranks(r, report.queries),
        }
        for r in report.results
    ])


def _query_table(report: SearchReport, query: str) -> pd.DataFrame:
    rows = []
    for r in report.results:
        ranking = next((q for q in r.per_query if q.query == query), None)
        if ranking is None:
            continue
        row = {"rank": ranking.fused_rank, "title": r.title, "url": r.url, "score": ranking.score}
        row.update({source: ranking.source_ranks.get(source) for source in report.sources})
        rows.append(row)
    return pd.DataFrame(rows).sort_values("rank") if rows else pd.DataFrame()


_COLUMNS = {
    "rank": st.column_config.NumberColumn("Rank", width="small"),
    "title": st.column_config.TextColumn("Title", width="large"),
    "url": st.column_config.LinkColumn("Link", width="medium"),
    "score": st.column_config.NumberColumn("Score", format="%.4f", width="small"),
    "lists": st.column_config.TextColumn("Lists", width="small"),
    "citations": st.column_config.NumberColumn("Citations", width="small"),
    "sources": st.column_config.ListColumn("Sources"),
    "ranks": st.column_config.TextColumn("Ranks per query and source", width="large"),
}

config = SearchConfig.load()
infos = list_sources(config)
info_by_name = {i.name: i for i in infos}
available = [i.name for i in infos if i.available]

st.session_state.setdefault("report", None)
st.session_state.setdefault("error", None)
st.session_state.setdefault("queries", "")
st.session_state.setdefault("include_bibtex", False)
st.session_state.setdefault("include_abstracts", False)
st.session_state.setdefault("sources", _default_sources(config, available))
for field_name in _SETTING_FIELDS:
    st.session_state.setdefault(field_name, getattr(config, field_name))
for name in available:
    st.session_state.setdefault(f"weight_{name}", float(config.source_weights.get(name, SOURCES[name].default_weight)))

with st.sidebar:
    st.header("Settings")
    st.multiselect(
        "Sources", options=available, format_func=lambda n: _source_label(info_by_name[n]), key="sources",
        help="Each source is queried with every query.",
    )
    with st.container(horizontal=True):
        for group, members in GROUPS.items():
            usable_members = [m for m in members if m in available]
            st.button(
                group, key=f"group_{group}", on_click=_select_group, args=(group, available),
                disabled=not usable_members,
                help=f"Select {', '.join(usable_members) or 'no available source'}",
            )
    st.number_input("Results per source and query", min_value=1, max_value=100, key="max_results")
    st.number_input(
        "Fusion constant k", min_value=0, max_value=1000, key="rrf_k",
        help="Score = sum of weight / (k + rank). Larger k rewards agreement between lists; "
             "smaller k gives top positions more weight.",
    )
    with st.expander("Source weights"):
        for name in available:
            st.number_input(name, min_value=0.0, max_value=10.0, step=0.1, key=f"weight_{name}")
    with st.expander("Network and region"):
        st.number_input("Timeout (seconds)", min_value=1, max_value=600, key="timeout")
        st.number_input("Retries", min_value=0, max_value=10, key="max_retries",
                        help="Retries on rate limits and server errors. Some sources require more and get them anyway.")
        st.number_input("Parallel requests", min_value=1, max_value=64, key="max_workers")
        st.text_input("Region", key="region", help="DuckDuckGo region, such as us-en, uk-en or it-it.")
        st.segmented_control("Safe search", options=list(SAFESEARCH_LEVELS), required=True, key="safesearch")
        st.text_input("Wikimedia language", key="wikipedia_language",
                      help="Language of Wikipedia, Wiktionary and the Wikidata labels, such as en or it.")
        st.text_input("Stack Exchange site", key="stackexchange_site",
                      help="Site searched by stackexchange, such as stackoverflow, superuser or serverfault.")
    with st.expander("Google AI"):
        listed_models, models_error = _google_models()
        st.selectbox(
            "Gemini model", options=_model_options(listed_models, st.session_state.google_ai_model),
            key="google_ai_model", accept_new_options=True,
            help="Model used by the google_ai source; every query is a billed call. "
                 "Pick a listed model or type another id.",
        )
        if models_error:
            st.caption(f"Model list unavailable: {models_error}")
        if st.button("Refresh models", icon=":material/refresh:", key="refresh_models", type="tertiary"):
            _google_models.clear()
            st.rerun()
        st.number_input("Gemini timeout (seconds)", min_value=1, max_value=600, key="google_ai_timeout")
    if st.button("Save settings", icon=":material/save:", key="save_settings", width="stretch"):
        try:
            to_save = _sidebar_config(config, available)
            to_save.validate()
            st.toast(f"Settings saved to {to_save.save(config_path())}", icon=":material/check:")
        except Exception as exc:
            st.error(f"Settings not saved: {exc}")

st.title("WebMiniSearch")
st.text_area("Queries, one per line", key="queries", height=120,
             placeholder="retrieval augmented generation\nRAG survey")
with st.container(horizontal=True):
    st.checkbox("Include BibTeX", key="include_bibtex",
                help="Build a BibTeX entry for every result: from the DOI's agency when a DOI is known, "
                     "else from the sources' metadata, else from the title and URL. "
                     "DOI lookups run one at a time, about one to four seconds each.")
    st.checkbox("With abstracts", key="include_abstracts", disabled=not st.session_state.include_bibtex,
                help="Put the abstract in each entry (registered with the DOI, else reported by a source), "
                     "or the snippet as annote when there is none. Costs no extra request.")

if st.button("Search", type="primary", icon=":material/search:", key="search"):
    queries = [line for line in st.session_state.queries.splitlines() if line.strip()]
    if not queries:
        st.session_state.report, st.session_state.error = None, "Enter at least one query."
    elif not st.session_state.sources:
        st.session_state.report, st.session_state.error = None, "Select at least one source."
    else:
        run_config = _sidebar_config(config, available)
        with st.status("Searching", expanded=False) as status:
            try:
                with_bibtex = st.session_state.include_bibtex
                st.session_state.report = engine.search(
                    queries, run_config.default_sources, config=run_config, bibtex=with_bibtex,
                    bibtex_abstracts=with_bibtex and st.session_state.include_abstracts,
                )
                st.session_state.error = None
                status.update(label="Search complete", state="complete")
            except Exception as exc:
                st.session_state.report, st.session_state.error = None, str(exc)
                status.update(label="Search failed", state="error")

if st.session_state.error:
    st.error(st.session_state.error)

report: SearchReport | None = st.session_state.report
if report is not None:
    with st.container(horizontal=True):
        st.metric("Results", len(report.results), border=True)
        st.metric("Lists returned", f"{report.lists_ok}/{report.lists_total}", border=True)
        st.metric("Queries", len(report.queries), border=True)

    if report.failures:
        st.warning(
            "\n".join(f"- `{f.source}` for `{f.query}`: {f.error}" for f in report.failures),
            title=f"{len(report.failures)} request(s) failed; the other lists are still ranked",
        )

    with st.container(horizontal=True):
        st.download_button("Download JSON", report.to_json(), file_name="search_report.json",
                           mime="application/json", icon=":material/download:", on_click="ignore")
        st.download_button("Download Markdown", render_markdown(report), file_name="search_report.md",
                           mime="text/markdown", icon=":material/download:", on_click="ignore")
        bib_text = render_bibtex(report)
        if bib_text:
            st.download_button("Download BibTeX", bib_text, file_name="search_report.bib",
                               mime="application/x-bibtex", icon=":material/download:", on_click="ignore")

    labels = ["Global ranking", *(f"q{i}: {q}" for i, q in enumerate(report.queries, start=1))]
    if report.answers:
        labels.append("AI answers")
    tabs = st.tabs(labels)
    with tabs[0]:
        if report.results:
            st.dataframe(_global_table(report), column_config=_COLUMNS, hide_index=True,
                         alt="Results ranked over every query and source")
            st.subheader("Details")
            for r in report.results:
                with st.expander(f"{r.global_rank}. {r.title}"):
                    st.markdown(f"[{r.url}]({r.url})")
                    citations = f"{r.citation_count} citations" if r.citation_count is not None else ""
                    meta = [p for p in (", ".join(r.authors[:5]), r.venue, str(r.year) if r.year else "",
                                        citations, f"DOI {r.doi}" if r.doi else "") if p]
                    if meta:
                        st.caption(" · ".join(meta))
                    if r.snippet:
                        st.text(r.snippet)
                    st.caption(f"Score {r.score:.4f} · {format_ranks(r, report.queries)}")
                    if r.bibtex:
                        st.caption(bibtex_caption(r.bibtex))
                        st.code(r.bibtex.text, language="latex")
        else:
            st.info("No results.")
    if report.answers:
        with tabs[-1]:
            numbers = {q: i for i, q in enumerate(report.queries, start=1)}
            for answer in report.answers:
                with st.container(border=True):
                    st.subheader(f"q{numbers.get(answer.query, '?')}: {answer.query}")
                    st.caption(answer.source)
                    st.markdown(answer.text or "_No answer text._")
                    if answer.search_suggestions:
                        st.html(answer.search_suggestions)
                    elif answer.search_queries:
                        st.caption("Searched for: " + ", ".join(answer.search_queries))
    for tab, query in zip(tabs[1:1 + len(report.queries)], report.queries):
        with tab:
            table = _query_table(report, query)
            if table.empty:
                st.info("No results for this query.")
            else:
                source_columns = {s: st.column_config.NumberColumn(s, width="small") for s in report.sources}
                st.dataframe(table, column_config={**_COLUMNS, **source_columns}, hide_index=True,
                             alt=f"Results ranked for the query {query}")
