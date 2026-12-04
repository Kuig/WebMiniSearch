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
from typing import Any

from webminisearch.logger import log_warning

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LANGUAGE_RE = re.compile(r"^[a-z][a-z\-]{1,15}$")
_SITE_RE = re.compile(r"^[a-z][a-z0-9.\-]{1,63}$")
_PLACEHOLDER_RE = re.compile(r"^your-.*-here$")

SAFESEARCH_LEVELS: tuple[str, ...] = ("on", "moderate", "off")

SETTING_BOUNDS: dict[str, tuple[int, int]] = {
    "max_results": (1, 100),
    "rrf_k": (0, 1000),
    "timeout": (1, 600),
    "max_retries": (0, 10),
    "max_workers": (1, 64),
    "google_ai_timeout": (1, 600),
}
"""Inclusive range of every integer setting, shared by :meth:`SearchConfig.validate` and the GUI."""

WEIGHT_BOUNDS: tuple[float, float] = (0.0, 10.0)
"""Inclusive range of a value in ``source_weights``."""

_TEXT_SETTINGS = ("duckduckgo_region", "duckduckgo_safesearch", "wikimedia_language",
                  "stackexchange_site", "google_ai_model")


def _secret(env_var: str, client_resolved: bool = False) -> Any:
    """Declare a credential field and the environment variable that overrides it.

    Args:
        env_var: The environment variable.
        client_resolved: The key is sent by the AI client, which reads it on
            its own from the variable or from ``secrets.json`` in the current
            working directory; its state is computed the same way.
    """
    return field(default=None, metadata={"env": env_var, "client_resolved": client_resolved})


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
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _existing(path: str | Path | None, file_name: str, what: str) -> Path | None:
    """Return the file to read, ``None`` when an implicit one is absent.

    Raises:
        FileNotFoundError: When an explicit ``path`` does not exist.
    """
    resolved = _resolve(path, file_name)
    if resolved.exists():
        return resolved
    if path is not None:
        raise FileNotFoundError(f"{what} not found: {resolved}")
    return None


def load_secrets(path: str | Path | None = None) -> dict[str, str]:
    """Load API keys from environment variables and ``secrets.json``.

    A key the AI client sends itself (``google_api_key``) is read as the
    client reads it: from its environment variable, or from ``secrets.json``
    in the current working directory, whatever ``path`` says. Its state then
    matches what the client will find.

    Args:
        path: Explicit path to the secrets file. ``None`` looks in the current
            working directory, then at the project root.

    Returns:
        A mapping from credential field name to key, holding only the keys
        that are set. Environment variables take precedence over the file.

    Raises:
        FileNotFoundError: When an explicit ``path`` does not exist.
        ValueError: When a file is not a JSON object.
    """
    resolved = _existing(path, "secrets.json", "Secrets file")
    file_data: dict = {}
    if resolved is not None:
        file_data = _read_json_object(resolved)
        unknown = sorted(set(file_data) - set(SECRET_ENV_VARS))
        if unknown:
            log_warning(f"Ignoring unknown keys in {resolved}: {', '.join(unknown)}")
    client_file = Path.cwd() / "secrets.json"
    client_data = _read_json_object(client_file) if client_file.exists() else {}
    secrets: dict[str, str] = {}
    for name, env_var in SECRET_ENV_VARS.items():
        stored = client_data if name in CLIENT_RESOLVED_SECRETS else file_data
        value = os.environ.get(env_var) or stored.get(name)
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
        duckduckgo_region: DuckDuckGo region code, such as ``us-en`` or ``it-it``.
        duckduckgo_safesearch: DuckDuckGo safe search: ``on``, ``moderate`` or ``off``.
        wikimedia_language: Language of the Wikimedia sources, such as ``en`` or
            ``it``: the Wikipedia and Wiktionary edition, and the Wikidata label language.
        stackexchange_site: Stack Exchange site searched by ``stackexchange``,
            such as ``stackoverflow`` or ``superuser``.
        google_ai_model: Gemini model used by the ``google_ai`` source.
        google_ai_timeout: Seconds allowed for each attempt of a Gemini call,
            searches included; a retried call can take a multiple of it.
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
    duckduckgo_region: str = "us-en"
    duckduckgo_safesearch: str = "moderate"
    wikimedia_language: str = "en"
    stackexchange_site: str = "stackoverflow"
    google_ai_model: str = "gemini-3.6-flash"
    google_ai_timeout: int = 60
    semantic_scholar_api_key: str | None = _secret("SEMANTIC_SCHOLAR_API_KEY")
    openalex_api_key: str | None = _secret("OPENALEX_API_KEY")
    google_api_key: str | None = _secret("GOOGLE_API_KEY", client_resolved=True)
    stackexchange_api_key: str | None = _secret("STACKEXCHANGE_API_KEY")
    github_token: str | None = _secret("GITHUB_TOKEN")
    nvd_api_key: str | None = _secret("NVD_API_KEY")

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

        Raises:
            FileNotFoundError: When an explicit path does not exist.
            ValueError: When a file is not a JSON object.
        """
        resolved = _existing(path, "config.json", "Configuration file")
        known: dict = {}
        if resolved is not None:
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
        """Check the type and range of every setting.

        Raises:
            ValueError: If a setting has the wrong type or is out of range.
        """
        for name, (low, high) in SETTING_BOUNDS.items():
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be an integer, got {value!r}")
            if not low <= value <= high:
                raise ValueError(f"{name} must be between {low} and {high}, got {value}")
        for name in _TEXT_SETTINGS:
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be a string, got {getattr(self, name)!r}")
        if not isinstance(self.default_sources, list) or not all(isinstance(n, str) for n in self.default_sources):
            raise ValueError(f"default_sources must be a list of names, got {self.default_sources!r}")
        if not self.google_ai_model.strip():
            raise ValueError("google_ai_model must not be empty")
        if self.duckduckgo_safesearch not in SAFESEARCH_LEVELS:
            raise ValueError(f"duckduckgo_safesearch must be one of {', '.join(SAFESEARCH_LEVELS)}, "
                             f"got {self.duckduckgo_safesearch!r}")
        if not _LANGUAGE_RE.match(self.wikimedia_language):
            raise ValueError(f"wikimedia_language must be a language code such as 'en', "
                             f"got {self.wikimedia_language!r}")
        if not _SITE_RE.match(self.stackexchange_site):
            raise ValueError(f"stackexchange_site must be a site name such as 'stackoverflow', "
                             f"got {self.stackexchange_site!r}")
        self._validate_weights()

    def _validate_weights(self) -> None:
        if not isinstance(self.source_weights, dict):
            raise ValueError(f"source_weights must map source names to numbers, got {self.source_weights!r}")
        low, high = WEIGHT_BOUNDS
        for name, weight in self.source_weights.items():
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValueError(f"source_weights[{name!r}] must be a number, got {weight!r}")
            if not low <= weight <= high:
                raise ValueError(f"source_weights[{name!r}] must be between {low:g} and {high:g}, got {weight}")


SECRET_ENV_VARS: dict[str, str] = {f.name: f.metadata["env"] for f in fields(SearchConfig) if "env" in f.metadata}
"""Credential fields of :class:`SearchConfig` and the environment variable that overrides each."""

CLIENT_RESOLVED_SECRETS: frozenset[str] = frozenset(
    f.name for f in fields(SearchConfig) if f.metadata.get("client_resolved")
)
"""Credentials the AI client reads on its own, from the environment or ``secrets.json`` in the working directory."""
