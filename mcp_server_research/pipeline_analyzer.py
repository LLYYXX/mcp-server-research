"""Automation toolchain / tool-pipeline analysis."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

KNOWN_TOOLS: list[dict[str, str]] = [
    {
        "tool_name": "AutoMCP",
        "source_type": "repo",
        "source_url": "https://github.com/contextco/AutoMCP",
        "input_type": "code repo",
        "intermediate_representation": "generated service",
        "output_type": "MCP server",
        "service_intermediate_present": "true",
        "openapi_intermediate_present": "false",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "FastMCP.from_openapi",
        "source_type": "package",
        "source_url": "https://github.com/jlowin/fastmcp",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP tools",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "FastMCP.from_fastapi",
        "source_type": "package",
        "source_url": "https://github.com/jlowin/fastmcp",
        "input_type": "FastAPI app",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP tools",
        "service_intermediate_present": "true",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "FastAPI-MCP",
        "source_type": "package",
        "source_url": "https://github.com/tadata-ru/fastapi_mcp",
        "input_type": "FastAPI app",
        "intermediate_representation": "HTTP routes",
        "output_type": "MCP server",
        "service_intermediate_present": "true",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "oas2mcp",
        "source_type": "package",
        "source_url": "https://github.com/nicholaswmin/oas2mcp",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP server",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "Code2MCP",
        "source_type": "repo",
        "source_url": "",
        "input_type": "code repo",
        "intermediate_representation": "unknown",
        "output_type": "MCP tools",
        "service_intermediate_present": "unknown",
        "openapi_intermediate_present": "unknown",
        "direct_domain_object_generation": "unknown",
    },
    {
        "tool_name": "openapi2mcp",
        "source_type": "package",
        "source_url": "https://github.com/nicholaswmin/openapi2mcp",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP tools",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "mcp-openapi-proxy",
        "source_type": "package",
        "source_url": "https://github.com/matthewhand/mcp-openapi-proxy",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP server",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "openapi-mcp-server",
        "source_type": "package",
        "source_url": "",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP server",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "mcpgen",
        "source_type": "package",
        "source_url": "",
        "input_type": "OpenAPI",
        "intermediate_representation": "normalized API catalog",
        "output_type": "MCP server",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
    {
        "tool_name": "Swagger MCP Server",
        "source_type": "repo",
        "source_url": "",
        "input_type": "OpenAPI",
        "intermediate_representation": "OpenAPI",
        "output_type": "MCP server",
        "service_intermediate_present": "false",
        "openapi_intermediate_present": "true",
        "direct_domain_object_generation": "false",
    },
]

_EVIDENCE_KEYWORDS: dict[str, list[str]] = {
    "AutoMCP": ["automcp", "auto_mcp", "auto-mcp"],
    "FastMCP.from_openapi": ["from_openapi", "FastMCP.from_openapi"],
    "FastMCP.from_fastapi": ["from_fastapi", "FastMCP.from_fastapi"],
    "FastAPI-MCP": ["fastapi_mcp", "fastapi-mcp", "FastAPIMCP"],
    "oas2mcp": ["oas2mcp"],
    "Code2MCP": ["code2mcp"],
    "openapi2mcp": ["openapi2mcp"],
    "mcp-openapi-proxy": ["mcp-openapi-proxy", "mcp_openapi_proxy"],
    "openapi-mcp-server": ["openapi-mcp-server"],
    "mcpgen": ["mcpgen"],
    "Swagger MCP Server": ["swagger-mcp", "swagger_mcp_server"],
}


def merge_keyword_scan_into_repo_dir(
    repo_dir: Path,
    tool_evidence: dict[str, list[str]],
) -> None:
    """Scan one clone for automation-tool keywords; merge unique repo basename hits."""
    name = repo_dir.name
    for f in repo_dir.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in (
            ".py",
            ".ts",
            ".tsx",
            ".js",
            ".jsx",
            ".go",
            ".java",
        ):
            continue
        try:
            if f.stat().st_size > 1_000_000:
                continue
        except OSError:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace").lower()
        except Exception:
            continue
        for tool_name, keywords in _EVIDENCE_KEYWORDS.items():
            for kw in keywords:
                if kw.lower() in text:
                    ev = tool_evidence.setdefault(tool_name, [])
                    if name not in ev:
                        ev.append(name)
                    break


def build_pipeline_results(
    manual_file: str | None,
    repos_cache: Path,
    pre_scanned_keyword_hits: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """Build tool_pipeline_results from known tools + optional manual + repo evidence."""
    results = [dict(t) for t in KNOWN_TOOLS]

    if manual_file:
        _merge_manual(results, Path(manual_file))

    if pre_scanned_keyword_hits:
        for r in results:
            ev = list(dict.fromkeys(pre_scanned_keyword_hits.get(r["tool_name"], [])))
            r["evidence_keywords_found"] = ";".join(sorted(ev))[:500]
            r.setdefault("notes", "")
        return results

    _scan_repos_for_evidence(results, repos_cache)

    return results


def _merge_manual(results: list[dict], path: Path) -> None:
    if not path.exists():
        logger.warning("Manual pipeline file not found: %s", path)
        return

    from .sources.loader import load_file
    manual = load_file(path)
    existing = {r["tool_name"]: r for r in results}
    for m in manual:
        name = m.get("tool_name", "")
        if name in existing:
            for k, v in m.items():
                if v and (not existing[name].get(k) or existing[name][k] == "unknown"):
                    existing[name][k] = v
        else:
            results.append(m)
    logger.info("Merged %d manual pipeline entries", len(manual))


def _scan_repos_for_evidence(results: list[dict], repos_cache: Path) -> None:
    if not repos_cache.exists():
        return

    tool_evidence: dict[str, list[str]] = {r["tool_name"]: [] for r in results}
    repo_dirs = [d for d in repos_cache.iterdir() if d.is_dir() and (d / ".git").exists()]

    for repo_dir in repo_dirs[:200]:
        for f in repo_dir.rglob("*"):
            if not f.is_file() or f.suffix not in (".py", ".ts", ".js", ".go", ".java"):
                continue
            if f.stat().st_size > 1_000_000:
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace").lower()
            except Exception:
                continue
            for tool_name, keywords in _EVIDENCE_KEYWORDS.items():
                for kw in keywords:
                    if kw.lower() in text:
                        tool_evidence[tool_name].append(repo_dir.name)
                        break

    for r in results:
        name = r["tool_name"]
        ev = tool_evidence.get(name, [])
        r["evidence_keywords_found"] = ";".join(sorted(set(ev)))[:500]
        r.setdefault("notes", "")
