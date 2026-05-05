"""Load and classify MCP-Universe benchmark servers."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .loader import load_file, discover_metadata_files

logger = logging.getLogger(__name__)

UNIVERSE_SERVERS = [
    {
        "name": "github-mcp-server",
        "domain": "Repository Management",
        "repo_url": "https://github.com/github/github-mcp-server",
        "underlying_abstraction": "GitHub REST/GraphQL API",
    },
    {
        "name": "yahoo-finance-mcp",
        "domain": "Financial Analysis",
        "repo_url": "https://github.com/nicholasxuu/yahoo-finance-mcp",
        "underlying_abstraction": "Yahoo Finance REST API",
    },
    {
        "name": "google-maps-mcp",
        "domain": "Location Navigation",
        "repo_url": "https://github.com/googlemaps/google-maps-mcp-server",
        "underlying_abstraction": "Google Maps REST API",
    },
    {
        "name": "playwright-mcp",
        "domain": "Browser Automation",
        "repo_url": "https://github.com/microsoft/playwright-mcp",
        "underlying_abstraction": "Playwright browser automation library",
    },
    {
        "name": "brave-search-mcp",
        "domain": "Web Searching",
        "repo_url": "https://github.com/nicholasgasior/brave-search-mcp-server",
        "underlying_abstraction": "Brave Search REST API",
    },
    {
        "name": "blender-mcp",
        "domain": "3D Design",
        "repo_url": "https://github.com/nicholasxuu/blender-mcp",
        "underlying_abstraction": "Blender Python scripting API",
    },
    {
        "name": "filesystem-mcp",
        "domain": "File Operations",
        "repo_url": "https://github.com/modelcontextprotocol/servers",
        "underlying_abstraction": "Local filesystem",
    },
    {
        "name": "sqlite-mcp",
        "domain": "Database",
        "repo_url": "https://github.com/modelcontextprotocol/servers",
        "underlying_abstraction": "SQLite database",
    },
    {
        "name": "slack-mcp",
        "domain": "Communication",
        "repo_url": "https://github.com/modelcontextprotocol/servers",
        "underlying_abstraction": "Slack Web API",
    },
    {
        "name": "fetch-mcp",
        "domain": "Web Fetching",
        "repo_url": "https://github.com/modelcontextprotocol/servers",
        "underlying_abstraction": "HTTP fetch",
    },
    {
        "name": "puppeteer-mcp",
        "domain": "Browser Automation",
        "repo_url": "https://github.com/modelcontextprotocol/servers",
        "underlying_abstraction": "Puppeteer browser automation library",
    },
]


def load_universe(directory: str | None = None) -> list[dict[str, Any]]:
    """Return MCP-Universe benchmark server records."""
    records = []
    if directory:
        d = Path(directory)
        if d.is_dir():
            for f in discover_metadata_files(d):
                recs = load_file(f)
                if recs:
                    logger.info("Universe: %d records from %s", len(recs), f.name)
                    records.extend(recs)

    if not records:
        records = [dict(r) for r in UNIVERSE_SERVERS]

    for r in records:
        r.setdefault("source_datasets", "")
        ds = set(filter(None, str(r["source_datasets"]).split(";")))
        ds.add("mcp-universe")
        r["source_datasets"] = ";".join(sorted(ds))
        r["source_tier"] = "A"

    logger.info("Universe: %d benchmark servers", len(records))
    return records


def build_universe_case_studies(
    universe_records: list[dict],
    repo_results: list[dict],
) -> list[dict[str, Any]]:
    """Produce universe_case_studies rows by matching analysis results."""
    result_by_url: dict[str, dict] = {}
    for r in repo_results:
        url = r.get("repo_url", "")
        if url:
            result_by_url[url] = r

    cases: list[dict] = []
    for srv in universe_records:
        url = srv.get("repo_url", "")
        analysis = result_by_url.get(url, {})
        abstraction = srv.get("underlying_abstraction", "")

        if "REST API" in abstraction or "Web API" in abstraction:
            cls = "API-backed"
        elif "browser" in abstraction.lower() or "playwright" in abstraction.lower() or "puppeteer" in abstraction.lower():
            cls = "browser/runtime-backed"
        elif "local" in abstraction.lower() or "filesystem" in abstraction.lower() or "sqlite" in abstraction.lower():
            cls = "local-application-backed"
        elif "scripting" in abstraction.lower() or "blender" in abstraction.lower():
            cls = "local-application-backed"
        else:
            cls = analysis.get("classification", "unknown")

        evidence_parts = []
        if analysis.get("has_http_client"):
            evidence_parts.append("has_http_client")
        if analysis.get("has_openapi_file"):
            evidence_parts.append("has_openapi_file")
        if analysis.get("has_local_tooling"):
            evidence_parts.append("has_local_tooling")
        if analysis.get("has_web_framework"):
            evidence_parts.append("has_web_framework")

        cases.append({
            "server_name": srv.get("name", ""),
            "domain": srv.get("domain", ""),
            "repo_url": url,
            "underlying_abstraction": abstraction,
            "classification": cls,
            "evidence": "; ".join(evidence_parts),
            "notes": "",
        })
    return cases
