"""Enrich repo records with metadata from the GitHub REST API."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

logger = logging.getLogger(__name__)

_GITHUB_REPO_RE = re.compile(
    r"https?://github\.com/([\w.\-]+)/([\w.\-]+)", re.IGNORECASE
)


def _parse_owner_repo(url: str) -> tuple[str, str] | None:
    m = _GITHUB_REPO_RE.search(url)
    if m:
        return m.group(1), m.group(2).rstrip("/").removesuffix(".git")
    return None


def enrich_with_github(
    records: list[dict[str, Any]],
    token: str,
    batch_size: int = 80,
) -> list[dict[str, Any]]:
    """Fetch stars, language, description, topics for records missing them."""
    try:
        import requests
    except ImportError:
        logger.warning("requests not installed; skipping GitHub enrichment")
        return records

    session = requests.Session()
    session.headers["Accept"] = "application/vnd.github+json"
    session.headers["Authorization"] = f"Bearer {token}"

    enriched = 0
    for rec in records:
        url = rec.get("repo_url", "")
        parsed = _parse_owner_repo(url)
        if not parsed:
            continue
        needs = (
            not rec.get("stars")
            or not rec.get("language")
            or not rec.get("description")
        )
        if not needs:
            continue

        owner, repo = parsed
        api_url = f"https://api.github.com/repos/{owner}/{repo}"
        try:
            resp = session.get(api_url, timeout=15)
            if resp.status_code == 403:
                reset = resp.headers.get("X-RateLimit-Reset")
                if reset:
                    wait = max(int(reset) - int(time.time()), 1)
                    logger.warning("GitHub rate limit; sleeping %ds", wait)
                    time.sleep(wait)
                    resp = session.get(api_url, timeout=15)
            if resp.status_code != 200:
                continue
            data = resp.json()
            if not rec.get("stars"):
                rec["stars"] = data.get("stargazers_count", "")
            if not rec.get("language"):
                rec["language"] = data.get("language", "")
            if not rec.get("description"):
                rec["description"] = data.get("description", "")
            if not rec.get("tags"):
                topics = data.get("topics", [])
                if topics:
                    rec["tags"] = ";".join(topics)
            enriched += 1
        except Exception as exc:
            logger.debug("GitHub enrichment failed for %s: %s", url, exc)

        if enriched >= batch_size:
            break

    logger.info("GitHub enrichment: updated %d records", enriched)
    return records
