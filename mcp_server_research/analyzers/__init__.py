"""Static analysis engine for MCP server repositories."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .openapi import analyze_openapi
from .http_client import analyze_http_client
from .web_framework import analyze_web_framework
from .routes import analyze_routes
from .mcp_tools import analyze_mcp_tools
from .local_tooling import analyze_local_tooling
from .double_serialization import analyze_double_serialization

logger = logging.getLogger(__name__)

ALL_ANALYZERS = [
    ("openapi", analyze_openapi),
    ("http_client", analyze_http_client),
    ("web_framework", analyze_web_framework),
    ("routes", analyze_routes),
    ("mcp_tools", analyze_mcp_tools),
    ("local_tooling", analyze_local_tooling),
    ("double_serialization", analyze_double_serialization),
]


def run_all_analyzers(repo_path: Path) -> dict[str, Any]:
    """Run every analyzer on *repo_path* and return merged feature dict."""
    result: dict[str, Any] = {}
    for name, fn in ALL_ANALYZERS:
        try:
            result.update(fn(repo_path))
        except Exception as exc:
            logger.warning("Analyzer %s failed on %s: %s", name, repo_path, exc)

    route_count = result.get("route_count", 0)
    tool_count = result.get("tool_count", 0)
    if route_count > 0 and tool_count > 0:
        ratio = tool_count / route_count
        result["route_tool_ratio"] = round(ratio, 4)
        result["route_tool_abs_diff"] = abs(tool_count - route_count)
        result["route_tool_near_1_to_1"] = 0.75 <= ratio <= 1.33
    else:
        result["route_tool_ratio"] = None
        result["route_tool_abs_diff"] = None
        result["route_tool_near_1_to_1"] = False

    return result
