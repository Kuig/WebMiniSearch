# Configuration reference

Every setting of `config.json` and every key of `secrets.json`, with their defaults. A minimal setup is in the [README](../README.md#configuration).

## `config.json`

Not versioned: copy `config.json.example` to start, or save the settings from the GUI, which writes the file. A missing file, or a missing key, takes the default below. Unknown keys are ignored with a warning, and so are API keys written here.

```json
{
    "default_sources": ["duckduckgo", "wikipedia", "semantic_scholar", "openalex"],
    "max_results": 10,
    "rrf_k": 60,
    "source_weights": {},
    "timeout": 20,
    "max_retries": 2,
    "max_workers": 8,
    "region": "us-en",
    "safesearch": "moderate",
    "wikipedia_language": "en",
    "stackexchange_site": "stackoverflow",
    "google_ai_model": "gemini-3.5-flash",
    "google_ai_timeout": 60
}
```

| Key | Meaning |
|---|---|
| `default_sources` | Sources and groups searched when none are given |
| `max_results` | Results requested from each source for each query (1 to 100) |
| `rrf_k` | Fusion constant `k` |
| `source_weights` | Per-source score multiplier, for example `{"crossref": 0.5}`; missing sources keep their default weight (see [Ranking](../README.md#ranking)) |
| `timeout`, `max_retries` | Per-request timeout in seconds, and retries on rate limits and server errors |
| `max_workers` | Requests run in parallel |
| `region`, `safesearch` | Passed to DuckDuckGo (`region` as `us-en`, `it-it`, ...; `safesearch` as `on`, `moderate`, `off`) |
| `wikipedia_language` | Language of the Wikimedia sources, such as `en` or `it`: the Wikipedia and Wiktionary edition and the Wikidata labels |
| `stackexchange_site` | Stack Exchange site searched by `stackexchange`, such as `stackoverflow`, `superuser` or `serverfault` |
| `google_ai_model`, `google_ai_timeout` | Gemini model used by `google_ai`, and the seconds allowed for one call, searches included |

## `secrets.json` and environment variables

API keys go in `secrets.json` at the project root (never committed; start from `secrets.json.example`), or in environment variables, which take precedence:

```json
{
    "semantic_scholar_api_key": "your-semantic-scholar-api-key-here",
    "openalex_api_key": "your-openalex-api-key-here",
    "google_api_key": "your-google-api-key-here",
    "stackexchange_api_key": "your-stackexchange-api-key-here",
    "github_token": "your-github-token-here",
    "nvd_api_key": "your-nvd-api-key-here"
}
```

| Key | Environment variable |
|---|---|
| `semantic_scholar_api_key` | `SEMANTIC_SCHOLAR_API_KEY` |
| `openalex_api_key` | `OPENALEX_API_KEY` |
| `google_api_key` | `GOOGLE_API_KEY` |
| `stackexchange_api_key` | `STACKEXCHANGE_API_KEY` |
| `github_token` | `GITHUB_TOKEN` |
| `nvd_api_key` | `NVD_API_KEY` |

Every key but Google's is optional and only raises the source's limits; the Google key is needed only by `google_ai`. A value still holding the template placeholder is ignored with a warning. The Google key is read by the AI client itself, from `GOOGLE_API_KEY` or from `secrets.json` in the **current working directory**: run the tool from the project folder, give the MCP server that folder as its working directory, or set the environment variable. Both files are looked up in the current working directory first, then at the project root. Saving from the GUI never writes the keys into `config.json`.
