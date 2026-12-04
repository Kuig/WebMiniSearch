"""Streamlit interface: settings in the sidebar, queries and ranked results in the main area."""
from __future__ import annotations

from dataclasses import replace

import streamlit as st

from webminisearch import ai_client, engine, logger
from webminisearch.ai_client import prepare_ai_process
from webminisearch.bibtex import BIBTEX_MODES
from webminisearch.config import SAFESEARCH_LEVELS, SETTING_BOUNDS, WEIGHT_BOUNDS, SearchConfig, config_path
from webminisearch.models import SearchReport, SourceInfo
from webminisearch.render import (
    bibtex_caption,
    escape_markdown,
    failure_lines,
    format_ranks,
    metadata_parts,
    render_bibtex,
    render_json,
    render_markdown,
)
from webminisearch.sources import GROUPS, list_sources

logger.set_backend("streamlit")
prepare_ai_process()
st.set_page_config(page_title="WebMiniSearch", page_icon=":material/travel_explore:", layout="wide")

_SETTING_FIELDS = ("max_results", "rrf_k", "timeout", "max_retries", "max_workers",
                   "duckduckgo_region", "duckduckgo_safesearch", "wikimedia_language", "stackexchange_site",
                   "google_ai_model", "google_ai_timeout")
"""Settings edited by one sidebar widget each, under a session-state key of the same name."""

_BIBTEX_LABELS = {"off": "No BibTeX", "entries": "BibTeX", "abstracts": "BibTeX with abstracts"}


def _load_config() -> tuple[SearchConfig, str | None]:
    """Load the settings; a broken file falls back to the defaults, with the reason to show."""
    try:
        return SearchConfig.load(), None
    except Exception as exc:
        return SearchConfig(), engine.describe_error(exc)


def _sidebar_config(base: SearchConfig, infos: list[SourceInfo]) -> SearchConfig:
    """Build the configuration the sidebar describes, used both to search and to save.

    A weight equal to its source's default is left out, and weights of sources
    this version does not know are kept from the loaded configuration.
    """
    defaults = {info.name: info.default_weight for info in infos}
    weights = dict(base.source_weights)
    for name in defaults:
        weights[name] = float(st.session_state[f"weight_{name}"])
    return replace(
        base,
        default_sources=list(st.session_state.sources),
        source_weights={name: w for name, w in weights.items() if w != defaults.get(name)},
        **{name: st.session_state[name] for name in _SETTING_FIELDS},
    )


@st.cache_data(ttl=3600, show_spinner="Listing the Gemini models...", show_time=True)
def _google_models() -> tuple[list[str], str | None]:
    """List the Gemini models once per hour; a failure is cached too, as its message.

    Returns:
        The model ids and ``None``, or an empty list and the error message.
    """
    try:
        return ai_client.list_google_models(), None
    except Exception as exc:
        return [], engine.describe_error(exc)


def _model_options(listed: list[str], current: str) -> list[str]:
    """Return the listed models, with the current one added so a saved choice is never lost."""
    return listed if current in listed else [current, *listed]


def _select_group(group: str, usable: list[str]) -> None:
    """Replace the selected sources with the usable members of a group."""
    st.session_state.sources = [name for name in GROUPS[group] if name in usable]


def _source_label(info: SourceInfo) -> str:
    details = []
    if info.upstream != info.name:
        details.append(f"{info.upstream} results")
    if info.note:
        details.append(info.note)
    return f"{info.name} ({'; '.join(details)})" if details else info.name


def _bounds(name: str) -> dict[str, int]:
    low, high = SETTING_BOUNDS[name]
    return {"min_value": low, "max_value": high}


def _global_table(report: SearchReport) -> list[dict]:
    return [
        {
            "rank": r.global_rank,
            "title": r.title,
            "url": r.url,
            "pdf": r.pdf_url,
            "score": r.score,
            "lists": f"{r.appearances}/{report.lists_ok}",
            "citations": r.citation_count,
            "sources": r.sources,
            "ranks": format_ranks(r, report),
        }
        for r in report.results
    ]


def _query_table(report: SearchReport, query: str) -> list[dict]:
    rows = []
    for r in report.results:
        ranking = r.ranking_for(query)
        if ranking is None:
            continue
        row = {"rank": ranking.fused_rank, "title": r.title, "url": r.url, "pdf": r.pdf_url, "score": ranking.score}
        row.update({source: ranking.source_ranks.get(source) for source in report.sources})
        rows.append(row)
    return sorted(rows, key=lambda row: row["rank"])


_COLUMNS = {
    "rank": st.column_config.NumberColumn("Rank", width="small"),
    "title": st.column_config.TextColumn("Title", width="large"),
    "url": st.column_config.LinkColumn("Link", width="medium"),
    "pdf": st.column_config.LinkColumn("PDF", display_text="PDF", width="small"),
    "score": st.column_config.NumberColumn("Score", format="%.4f", width="small"),
    "lists": st.column_config.TextColumn("Lists", width="small"),
    "citations": st.column_config.NumberColumn("Citations", width="small"),
    "sources": st.column_config.ListColumn("Sources"),
    "ranks": st.column_config.TextColumn("Ranks per query and source", width="large"),
}

config, config_error = _load_config()
infos = list_sources(config)
info_by_name = {i.name: i for i in infos}
usable = [i.name for i in infos if i.usable]

st.session_state.setdefault("report", None)
st.session_state.setdefault("error", None)
st.session_state.setdefault("queries", "")
st.session_state.setdefault("bibtex", "off")
st.session_state.setdefault("sources", [i.name for i in infos if i.in_default and i.usable])
for field_name in _SETTING_FIELDS:
    st.session_state.setdefault(field_name, getattr(config, field_name))
for info in infos:
    st.session_state.setdefault(f"weight_{info.name}", float(info.weight))

with st.sidebar:
    st.header("Settings")
    if config_error:
        st.error(f"Settings could not be loaded, the defaults are in use: {config_error}. "
                 f"Saving will overwrite {config_path()}.")
    st.multiselect(
        "Sources", options=usable, format_func=lambda n: _source_label(info_by_name[n]), key="sources",
        help="Each source is queried with every query. Sources whose required API key is missing are not listed.",
    )
    with st.container(horizontal=True):
        for group, members in GROUPS.items():
            usable_members = [m for m in members if m in usable]
            st.button(
                group, key=f"group_{group}", on_click=_select_group, args=(group, usable),
                disabled=not usable_members,
                help=f"Select {', '.join(usable_members) or 'no usable source'}",
            )
    st.number_input("Results per source and query", **_bounds("max_results"), key="max_results")
    st.number_input(
        "Fusion constant k", **_bounds("rrf_k"), key="rrf_k",
        help="Score = sum of weight / (k + rank). Larger k rewards agreement between lists; "
             "smaller k gives top positions more weight.",
    )
    with st.expander("Source weights"):
        for info in infos:
            st.number_input(info.name, min_value=WEIGHT_BOUNDS[0], max_value=WEIGHT_BOUNDS[1], step=0.1,
                            key=f"weight_{info.name}")
    with st.expander("Network and region"):
        st.number_input("Timeout (seconds)", **_bounds("timeout"), key="timeout")
        st.number_input("Retries", **_bounds("max_retries"), key="max_retries",
                        help="Retries on rate limits and server errors. Some sources require more and get them anyway.")
        st.number_input("Parallel requests", **_bounds("max_workers"), key="max_workers")
        st.text_input("DuckDuckGo region", key="duckduckgo_region", help="Such as us-en, uk-en or it-it.")
        st.segmented_control("DuckDuckGo safe search", options=list(SAFESEARCH_LEVELS), required=True,
                             key="duckduckgo_safesearch")
        st.text_input("Wikimedia language", key="wikimedia_language",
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
        st.number_input("Gemini timeout per attempt (seconds)", **_bounds("google_ai_timeout"),
                        key="google_ai_timeout")
    if st.button("Save settings", icon=":material/save:", key="save_settings", width="stretch"):
        try:
            to_save = _sidebar_config(config, infos)
            to_save.validate()
            st.toast(f"Settings saved to {to_save.save(config_path())}", icon=":material/check:")
        except Exception as exc:
            st.error(f"Settings not saved: {engine.describe_error(exc)}")

st.title("WebMiniSearch")
st.text_area("Queries, one per line", key="queries", height=120,
             placeholder="retrieval augmented generation\nRAG survey")
st.segmented_control(
    "BibTeX", options=list(BIBTEX_MODES), format_func=_BIBTEX_LABELS.get, required=True, key="bibtex",
    help="Build a BibTeX entry for every result: from the DOI's agency when a DOI is known, "
         "else from the sources' metadata, else from the title and URL. DOI lookups run one at a time, "
         "about one to four seconds each. With abstracts, each entry gets the abstract (registered with "
         "the DOI, else reported by a source), or the snippet as annote, at no extra cost.",
)

if st.button("Search", type="primary", icon=":material/search:", key="search"):
    queries = [line for line in st.session_state.queries.splitlines() if line.strip()]
    if not queries:
        st.session_state.report, st.session_state.error = None, "Enter at least one query."
    elif not st.session_state.sources:
        st.session_state.report, st.session_state.error = None, "Select at least one source."
    else:
        run_config = _sidebar_config(config, infos)
        with st.status("Searching", expanded=False) as status:
            try:
                st.session_state.report = engine.search(
                    queries, run_config.default_sources, config=run_config, bibtex=st.session_state.bibtex,
                )
                st.session_state.error = None
                status.update(label="Search complete", state="complete")
            except Exception as exc:
                st.session_state.report, st.session_state.error = None, engine.describe_error(exc)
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
        st.warning("\n".join(failure_lines(report)),
                   title=f"{len(report.failures)} request(s) failed; the other lists are still ranked")

    with st.container(horizontal=True):
        st.download_button("Download JSON", render_json(report), file_name="search_report.json",
                           mime="application/json", icon=":material/download:", on_click="ignore")
        st.download_button("Download Markdown", render_markdown(report), file_name="search_report.md",
                           mime="text/markdown", icon=":material/download:", on_click="ignore")
        bib_text = render_bibtex(report)
        if bib_text:
            st.download_button("Download BibTeX", bib_text, file_name="search_report.bib",
                               mime="application/x-bibtex", icon=":material/download:", on_click="ignore")

    labels = ["Global ranking", *(f"{report.query_label(q)}: {escape_markdown(q)}" for q in report.queries)]
    if report.answers:
        labels.append("AI answers")
    tabs = st.tabs(labels)
    with tabs[0]:
        if report.results:
            st.dataframe(_global_table(report), column_config=_COLUMNS, hide_index=True,
                         alt="Results ranked over every query and source")
            st.subheader("Details")
            for r in report.results:
                with st.expander(f"{r.global_rank}. {escape_markdown(r.title)}"):
                    st.markdown(f"[{escape_markdown(r.url)}]({r.url})")
                    if r.pdf_url:
                        st.markdown(f"[PDF]({r.pdf_url})")
                    meta = metadata_parts(r, max_authors=5)
                    if meta:
                        st.caption(escape_markdown(" · ".join(meta)))
                    if r.snippet:
                        st.text(r.snippet)
                    st.caption(escape_markdown(f"Score {r.score:.4f} · {format_ranks(r, report)}"))
                    if r.bibtex:
                        st.caption(escape_markdown(bibtex_caption(r.bibtex)))
                        st.code(r.bibtex.text, language="latex")
        else:
            st.info("No results.")
    if report.answers:
        with tabs[-1]:
            for answer in report.answers:
                with st.container(border=True):
                    st.subheader(f"{report.query_label(answer.query) or '?'}: {escape_markdown(answer.query)}")
                    st.caption(answer.source)
                    st.markdown(answer.text or "_No answer text._")
                    if answer.search_suggestions:
                        st.html(answer.search_suggestions)
                    elif answer.search_queries:
                        st.caption(escape_markdown("Searched for: " + ", ".join(answer.search_queries)))
    for tab, query in zip(tabs[1:1 + len(report.queries)], report.queries):
        with tab:
            table = _query_table(report, query)
            if not table:
                st.info("No results for this query.")
            else:
                source_columns = {s: st.column_config.NumberColumn(s, width="small") for s in report.sources}
                st.dataframe(table, column_config={**_COLUMNS, **source_columns}, hide_index=True,
                             alt=f"Results ranked for the query {query}")
