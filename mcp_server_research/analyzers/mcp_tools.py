"""Count MCP tool registrations and detect MCP frameworks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import MCP_TOOL_PATTERNS, MCP_FRAMEWORK_PATTERNS
from ..file_iter import iter_source_files


def analyze_mcp_tools(repo_path: Path) -> dict[str, Any]:
    tool_count = 0
    tool_patterns_found: list[str] = []
    frameworks: set[str] = set()

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        for pat in MCP_TOOL_PATTERNS:
            matches = re.findall(pat, text, re.MULTILINE)
            if matches:
                tool_count += len(matches)
                tool_patterns_found.append(f"{pat}({len(matches)})")

        for pat in MCP_FRAMEWORK_PATTERNS:
            if re.search(pat, text, re.MULTILINE):
                frameworks.add(pat)

    framework_names: list[str] = []
    for pat in frameworks:
        if "FastMCP" in pat:
            framework_names.append("FastMCP")
        elif "McpServer" in pat:
            framework_names.append("McpServer")
        elif "Server" in pat:
            framework_names.append("Server")
        elif "ListToolsRequest" in pat or "CallToolRequest" in pat:
            framework_names.append("MCP-SDK")
        elif "tools/list" in pat or "tools/call" in pat:
            framework_names.append("MCP-protocol")

    return {
        "tool_count": tool_count,
        "mcp_tool_patterns_found": "; ".join(tool_patterns_found),
        "mcp_frameworks_detected": ";".join(sorted(set(framework_names))),
    }
