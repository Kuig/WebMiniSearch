"""CVE records through the NVD CVE API 2.0."""
from __future__ import annotations

import re
import time
from typing import Any

from webminisearch.config import SearchConfig
from webminisearch.models import SearchHit
from webminisearch.sources.base import Source, SourceError, fact_snippet, parse_count, parse_year, plain_text

_SEARCH_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,}\b", re.IGNORECASE)
_METRICS = ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2")


def _severity(metrics: dict[str, Any]) -> str:
    """Return ``CRITICAL 9.8`` from the newest CVSS version a record carries, or ``""``."""
    for version in _METRICS:
        for metric in metrics.get(version) or []:
            data = metric.get("cvssData") or {}
            severity = data.get("baseSeverity") or metric.get("baseSeverity")
            score = data.get("baseScore")
            if severity or score is not None:
                return " ".join(str(v) for v in (severity, score) if v is not None)
    return ""


def parse_nvd(data: Any) -> list[SearchHit]:
    """Turn a CVE API response into hits.

    The title is the CVE id with CISA's vulnerability name when it has one,
    otherwise the start of the description; the snippet opens with the CVSS
    severity.

    Args:
        data: Decoded JSON.

    Returns:
        Hits in API order.
    """
    hits: list[SearchHit] = []
    for vulnerability in data.get("vulnerabilities") or []:
        cve = vulnerability.get("cve") or {}
        cve_id = cve.get("id", "")
        description = next(
            (d.get("value", "") for d in cve.get("descriptions") or [] if d.get("lang") == "en"), ""
        )
        name = plain_text(cve.get("cisaVulnerabilityName") or description, 80)
        hits.append(SearchHit(
            title=f"{cve_id}: {name}" if name else cve_id,
            url=f"https://nvd.nist.gov/vuln/detail/{cve_id}",
            snippet=fact_snippet([_severity(cve.get("metrics") or {})], description),
            year=parse_year(cve.get("published")),
            venue="NVD",
        ))
    return hits


class NvdSource(Source):
    """CVE records from the US National Vulnerability Database.

    A query holding CVE ids fetches those records. Any other query must match
    every word in the description, and the API lists matches oldest first
    with no other order: when they exceed one page, a second request fetches
    the newest ones instead, listed newest first. Without a key the API allows
    5 requests in 30 seconds, so requests are 6 seconds apart, the second
    one included; a key raises the limit to 50.
    """

    name = "nvd"
    kind = "standards"
    description = "CVE vulnerability records (NVD CVE API 2.0)"
    upstream = "nvd"
    key_field = "nvd_api_key"
    default_weight = 0.75
    min_interval = 6.0

    def search(self, query: str, max_results: int, config: SearchConfig) -> list[SearchHit]:
        cve_ids = list(dict.fromkeys(m.upper() for m in _CVE_RE.findall(query)))
        if cve_ids:
            hits: list[SearchHit] = []
            for index, cve_id in enumerate(cve_ids[:max_results]):
                if index:
                    time.sleep(self.min_interval)
                hits.extend(parse_nvd(self._fetch({"cveId": cve_id}, config)))
            return hits
        if not query.strip():
            raise SourceError("empty query")
        params = {"keywordSearch": query.strip(), "resultsPerPage": max_results}
        data = self._fetch(params, config)
        total = parse_count(data.get("totalResults")) or 0
        if total > max_results:
            time.sleep(self.min_interval)
            data = self._fetch({**params, "startIndex": total - max_results}, config)
        return list(reversed(parse_nvd(data)))

    def _fetch(self, params: dict[str, Any], config: SearchConfig) -> Any:
        headers = {"apiKey": config.nvd_api_key} if config.nvd_api_key else None
        return self._get_json(_SEARCH_URL, params, config, headers=headers)
