"""Load server records from MCP registries, hubs, and directories."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from .loader import load_file, discover_metadata_files

logger = logging.getLogger(__name__)

_SOURCE_NAME_MAP = {
    "smithery": "smithery",
    "pulsemcp": "pulsemcp",
    "pulse": "pulsemcp",
    "mcpservers": "mcpservers",
    "mcphub": "mcphub",
    "mcpserverfinder": "mcpserverfinder",
    "finder": "mcpserverfinder",
    "official": "official_registry",
    "registry": "official_registry",
    "mcprun": "mcprun",
    "mcp.run": "mcprun",
    "opentools": "opentools",
    "mcphunt": "mcphunt",
    "mcp.ing": "mcping",
    "mcping": "mcping",
    "toolbase": "toolbase",
}

_GITHUB_RE = re.compile(r"https?://github\.com/[\w.\-]+/[\w.\-]+", re.IGNORECASE)

_REGISTRY_API = "https://registry.modelcontextprotocol.io"
_SMITHERY_API = "https://api.smithery.ai"


def _guess_source_name(path: Path) -> str:
    stem = path.stem.lower()
    for kw, name in _SOURCE_NAME_MAP.items():
        if kw in stem:
            return name
    for parent in path.parents:
        nm = parent.name.lower()
        for kw, name in _SOURCE_NAME_MAP.items():
            if kw in nm:
                return name
    return "unknown_registry"


def _normalize(record: dict[str, Any], source_name: str) -> dict[str, Any]:
    flat = dict(record)
    # Official MCP Registry nests the server spec under "server"
    if "server" in flat and isinstance(flat["server"], dict):
        nested = flat.pop("server")
        for k, v in nested.items():
            if k not in flat or not flat[k]:
                flat[k] = v
    # Flatten packages[0] to extract package_url / registry info
    pkgs = flat.pop("packages", None)
    if isinstance(pkgs, list) and pkgs:
        p0 = pkgs[0] if isinstance(pkgs[0], dict) else {}
        if not flat.get("package_url") and p0.get("identifier"):
            reg_type = p0.get("registryType", "")
            ident = p0.get("identifier", "")
            if reg_type == "npm":
                flat.setdefault("package_url", f"https://www.npmjs.com/package/{ident}")
            elif reg_type == "pypi":
                flat.setdefault("package_url", f"https://pypi.org/project/{ident}")

    out: dict[str, Any] = {}
    for k, v in flat.items():
        key = k.lower().strip()
        if key in ("github_url", "github", "repo", "repository", "repo_url",
                    "source_url", "homepage"):
            val = str(v or "")
            m = _GITHUB_RE.search(val)
            if m:
                out.setdefault("repo_url", m.group(0))
        elif key in ("name", "title", "server_name", "displayname", "qualifiedname"):
            out.setdefault("name", str(v or ""))
        elif key in ("description", "desc", "summary"):
            out.setdefault("description", v)
        elif key in ("language", "lang", "primary_language"):
            out.setdefault("language", v)
        elif key in ("stars", "star", "stargazers_count"):
            out.setdefault("stars", v)
        elif key in ("tags", "tag", "categories", "category"):
            out.setdefault("tags", v)
        elif key in ("package_url", "npm", "pypi"):
            out.setdefault("package_url", v)

    out.setdefault("source_registries", "")
    sr = set(filter(None, str(out["source_registries"]).split(";")))
    sr.add(source_name)
    out["source_registries"] = ";".join(sorted(sr))
    out["source_tier"] = "B"
    return out


def _fetch_official_registry(
    token: str | None = None,
    max_pages: int = 0,
    request_timeout: int = 30,
) -> list[dict]:
    """Fetch servers from the official MCP registry REST API (v0.1, cursor-based)."""
    try:
        import requests
    except ImportError:
        logger.warning("requests not installed; skipping official registry fetch")
        return []

    records = []
    base_url = f"{_REGISTRY_API}/v0.1/servers"
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    params: dict[str, Any] = {"limit": 100}

    page = 0
    try:
        while True:
            page += 1
            resp = requests.get(base_url, params=params, headers=headers,
                                timeout=request_timeout)
            if resp.status_code != 200:
                logger.warning("Official registry HTTP %d (page %d)", resp.status_code, page)
                break
            data = resp.json()
            items = data.get("servers", data.get("items", []))
            if isinstance(data, list):
                items = data
            if not items:
                break
            for item in items:
                if isinstance(item, dict):
                    records.append(_normalize(item, "official_registry"))
            logger.info("Official registry: page %d, %d servers so far", page, len(records))
            metadata = data.get("metadata", {}) if isinstance(data, dict) else {}
            next_cursor = metadata.get("nextCursor")
            if next_cursor and (max_pages <= 0 or page < max_pages):
                params["cursor"] = next_cursor
            else:
                break
        logger.info("Official registry: fetched %d servers in %d pages", len(records), page)
    except Exception as exc:
        logger.warning("Official registry fetch failed: %s", exc)
    return records


def _fetch_smithery(
    token: str | None = None,
    max_pages: int = 0,
    request_timeout: int = 30,
) -> list[dict]:
    """Fetch servers from the Smithery API."""
    try:
        import requests
    except ImportError:
        return []

    records = []
    url = f"{_SMITHERY_API}/servers"
    params: dict[str, Any] = {"pageSize": 100, "page": 1}
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        while True:
            resp = requests.get(url, params=params, headers=headers,
                                timeout=request_timeout)
            if resp.status_code != 200:
                logger.warning("Smithery HTTP %d", resp.status_code)
                break
            data = resp.json()
            items = data if isinstance(data, list) else data.get("servers", data.get("items", []))
            if not items:
                break
            for item in items:
                if isinstance(item, dict):
                    records.append(_normalize(item, "smithery"))
            if isinstance(data, dict) and data.get("next") and (max_pages <= 0 or params["page"] < max_pages):
                params["page"] = params["page"] + 1
            else:
                break
        logger.info("Smithery: fetched %d servers", len(records))
    except Exception as exc:
        logger.warning("Smithery fetch failed: %s", exc)
    return records


def load_registries(
    input_dir: str | None = None,
    github_token: str | None = None,
    max_pages: int = 0,
    request_timeout: int = 30,
) -> list[dict[str, Any]]:
    """Load registry records from local exports and live APIs."""
    records: list[dict] = []

    # Local exports
    if input_dir:
        d = Path(input_dir)
        if d.is_dir():
            for f in discover_metadata_files(d):
                source_name = _guess_source_name(f)
                recs = load_file(f)
                for r in recs:
                    records.append(_normalize(r, source_name))
                logger.info("Registry: %d records from %s (source=%s)",
                            len(recs), f.name, source_name)
        else:
            logger.warning("Registry input dir not found: %s", d)

    # Live APIs (best-effort)
    records.extend(_fetch_official_registry(
        github_token, max_pages=max_pages, request_timeout=request_timeout))
    records.extend(_fetch_smithery(
        github_token, max_pages=max_pages, request_timeout=request_timeout))

    logger.info("Registries: total %d records", len(records))
    return records
