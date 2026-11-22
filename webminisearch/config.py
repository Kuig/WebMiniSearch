"""Configuration and credentials.

Settings come from ``config.json`` and credentials from ``secrets.json``, both
looked up first in the current working directory and then at the project root.
An environment variable always wins over ``secrets.json``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from webminisearch.logger import log_warning

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LANGUAGE_RE = re.compile(r"^[a-z][a-z\-]{1,15}$")
_SITE_RE = re.compile(r"^[a-z][a-z0-9.\-]{1,63}$")
_PLACEHOLDER_RE = re.compile(r"^your-.*-here$")

SAFESEARCH_LEVELS: tuple[str, ...] = ("on", "moderate", "off")

SECRET_ENV_VARS: dict[str, str] = {
    "semantic_scholar_api_key": "SEMANTIC_SCHOLAR_API_KEY",
    "openalex_api_key": "OPENALEX_API_KEY",
    "google_api_key": "GOOGLE_API_KEY",
    "stackexchange_api_key": "STACKEXCHANGE_API_KEY",
    "github_token": "GITHUB_TOKEN",
    "nvd_api_key": "NVD_API_KEY",
}
"""Credential fields of :class:`SearchConfig` and the environment variable that overrides each."""


def _resolve(path: str | Path | None, file_name: str) -> Path:
    if path is not None:
        return Path(path)
    cwd_path = Path.cwd() / file_name
    return cwd_path if cwd_path.exists() else _PROJECT_ROOT / file_name


def config_path(path: str | Path | None = None) -> Path:
    """Return the configuration file to read and write.

    Args:
        path: Explicit path; ``None`` picks ``config.json`` in the current
            working directory when it exists, otherwise at the project root.

    Returns:
        The resolved path, which may not exist yet.
    """
    return _resolve(path, "config.json")


def _read_json_object(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def load_secrets(path: str | Path | None = None) -> dict[str, str]:
    """Load API keys from environment variables and ``secrets.json``.

    Args:
        path: Explicit path to the secrets file. ``None`` looks in the current
            working directory, then at the project root.

    Returns:
        A mapping from credential field name to key, holding only the keys
        that are set. Environment variables take precedence over the file.
    """
    resolved = _resolve(path, "secrets.json")
    file_data: dict = {}
    if resolved.exists():
        file_data = _read_json_object(resolved)
        unknown = sorted(set(file_data) - set(SECRET_ENV_VARS))
        if unknown:
            log_warning(f"Ignoring unknown keys in {resolved}: {', '.join(unknown)}")
    secrets: dict[str, str] = {}
    for name, env_var in SECRET_ENV_VARS.items():
        value = os.environ.get(env_var) or file_data.get(name)
        if not isinstance(value, str) or not value.strip():
            continue
        if _PLACEHOLDER_RE.match(value.strip()):
            log_warning(f"Ignoring {name}: it still holds the template placeholder")
            continue
        secrets[name] = value.strip()
    return secrets


@dataclass
class SearchConfig:
    """Search settings, with the API keys merged in.

    Attributes:
        default_sources: Sources and groups used when a search names none.
        max_results: Results requested from each source for each query.
        rrf_k: Reciprocal Rank Fusion constant; larger values flatten the
            advantage of top positions and reward agreement between lists.
        source_weights: Per-source multiplier of the fusion score; a missing source
            uses its own ``Source.default_weight``.
        timeout: Network timeout in seconds for each request.
        max_retries: Retries on rate limits, server errors and dropped connections.
        max_workers: Parallel (query, source) requests.
        region: DuckDuckGo region code, such as ``us-en`` or ``it-it``.
        safesearch: DuckDuckGo safe search: ``on``, ``moderate`` or ``off``.
        wikipedia_language: Language of the Wikimedia sources, such as ``en`` or
            ``it``: the Wikipedia and Wiktionary edition, and the Wikidata label language.
        stackexchange_site: Stack Exchange site searched by ``stackexchange``,
            such as ``stackoverflow`` or ``superuser``.
        google_ai_model: Gemini model used by the ``google_ai`` source.
        google_ai_timeout: Seconds allowed for one Gemini call, searches included.
        semantic_scholar_api_key: Semantic Scholar key (from secrets only).
        openalex_api_key: OpenAlex key (from secrets only).
        google_api_key: Google AI key (from secrets only). Shown for its state;
            the AI client resolves the key it sends on its own.
        stackexchange_api_key: Stack Exchange app key (from secrets only).
        github_token: GitHub token (from secrets only).
        nvd_api_key: NVD API key (from secrets only).
    """

    default_sources: list[str] = field(
        default_factory=lambda: ["duckduckgo", "wikipedia", "semantic_scholar", "openalex"]
    )
    max_results: int = 10
    rrf_k: int = 60
    source_weights: dict[str, float] = field(default_factory=dict)
    timeout: int = 20
    max_retries: int = 2
    max_workers: int = 8
    region: str = "us-en"
    safesearch: str = "moderate"
    wikipedia_language: str = "en"
    stackexchange_site: str = "stackoverflow"
    google_ai_model: str = "gemini-3.5-flash"
    google_ai_timeout: int = 60
    semantic_scholar_api_key: str | None = None
    openalex_api_key: str | None = None
    google_api_key: str | None = None
    stackexchange_api_key: str | None = None
    github_token: str | None = None
    nvd_api_key: str | None = None

    @classmethod
    def load(
        cls,
        path: str | Path | None = None,
        secrets_path: str | Path | None = None,
    ) -> SearchConfig:
        """Load settings from ``config.json`` and merge in the API keys.

        Args:
            path: Explicit path to the configuration file. ``None`` looks in the
                current working directory, then at the project root.
            secrets_path: Explicit path to the secrets file, resolved the same way.

        Returns:
            A SearchConfig populated from the file, falling back to field
            defaults for any missing key, with credentials from
            :func:`load_secrets`.
        """
        resolved = config_path(path)
        known: dict = {}
        if resolved.exists():
            data = _read_json_object(resolved)
            settings = {f.name for f in fields(cls)} - set(SECRET_ENV_VARS)
            known = {k: v for k, v in data.items() if k in settings}
            unknown = sorted(set(data) - set(known))
            if unknown:
                log_warning(f"Ignoring unknown keys in {resolved}: {', '.join(unknown)}")
        return cls(**known, **load_secrets(secrets_path))

    def save(self, path: str | Path | None = None) -> Path:
        """Write the settings to ``config.json``, leaving the API keys out.

        The file is rewritten from the dataclass, so keys it held that are not
        settings (already ignored by :meth:`load`) are dropped.

        Args:
            path: Target file; ``None`` resolves it as :func:`config_path` does.

        Returns:
            The path written.
        """
        target = config_path(path)
        data = {k: v for k, v in asdict(self).items() if k not in SECRET_ENV_VARS}
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.write("\n")
        return target

    def validate(self) -> None:
        """Check that the numeric settings are usable.

        Raises:
            ValueError: If a setting is out of range.
        """
        if not 1 <= self.max_results <= 100:
            raise ValueError(f"max_results must be between 1 and 100, got {self.max_results}")
        if self.rrf_k < 0:
            raise ValueError(f"rrf_k must be zero or positive, got {self.rrf_k}")
        if self.timeout <= 0:
            raise ValueError(f"timeout must be positive, got {self.timeout}")
        if not self.google_ai_model.strip():
            raise ValueError("google_ai_model must not be empty")
        if self.google_ai_timeout <= 0:
            raise ValueError(f"google_ai_timeout must be positive, got {self.google_ai_timeout}")
        if self.max_retries < 0:
            raise ValueError(f"max_retries must be zero or positive, got {self.max_retries}")
        if self.max_workers < 1:
            raise ValueError(f"max_workers must be at least 1, got {self.max_workers}")
        if self.safesearch not in SAFESEARCH_LEVELS:
            raise ValueError(f"safesearch must be one of {', '.join(SAFESEARCH_LEVELS)}, got {self.safesearch!r}")
        if not _LANGUAGE_RE.match(self.wikipedia_language):
            raise ValueError(f"wikipedia_language must be a language code such as 'en', got {self.wikipedia_language!r}")
        if not _SITE_RE.match(self.stackexchange_site):
            raise ValueError(f"stackexchange_site must be a site name such as 'stackoverflow', "
                             f"got {self.stackexchange_site!r}")
        negative = sorted(name for name, weight in self.source_weights.items() if weight < 0)
        if negative:
            raise ValueError(f"source_weights must not be negative: {', '.join(negative)}")
