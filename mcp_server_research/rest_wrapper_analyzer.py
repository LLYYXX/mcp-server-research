"""REST/API thin-wrapper static heuristics (no MCP invocation, no classifier changes)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .constants import (
    HTTP_CLIENT_PATTERNS_GO,
    HTTP_CLIENT_PATTERNS_JS,
    HTTP_CLIENT_PATTERNS_PYTHON,
    LOCAL_TOOLING_PATTERNS,
    MCP_FRAMEWORK_PATTERNS,
    MCP_TOOL_PATTERNS,
    MAX_FILE_SIZE,
)
from .file_iter import iter_source_files

_EXTRA_DIR_RE = re.compile(
    r"(^|/)(tests?|__tests__|testing|docs?|documentation|examples?|example|"
    r"fixtures?|testdata|e2e|spec|stories|storybook|samples?|demos?|"
    r"benchmarks?|mocks?|fakes?|__mocks__)(/|$)",
    re.I,
)
_TEST_FILE_RE = re.compile(
    r"(^|/)(test_[^/]+\.py|[^/]+_test\.py|[^/]+\.test\.[^/]+|[^/]+\.spec\.[^/]+|"
    r"[^/]+_test\.go|conftest\.py)$",
    re.I,
)


def _should_skip_path(rel: str) -> bool:
    bn = Path(rel).name
    if bn.upper().startswith("README"):
        return True
    if _EXTRA_DIR_RE.search(rel):
        return True
    if _TEST_FILE_RE.search(rel):
        return True
    return False


def _http_byte_patterns() -> list[re.Pattern[bytes]]:
    acc: list[re.Pattern[bytes]] = []
    for section in HTTP_CLIENT_PATTERNS_PYTHON.values():
        for pat in section:
            if isinstance(pat, str):
                try:
                    acc.append(re.compile(pat.encode()))
                except re.error:
                    pass
    for section in HTTP_CLIENT_PATTERNS_JS.values():
        for pat in section:
            if isinstance(pat, str):
                try:
                    acc.append(re.compile(pat.encode()))
                except re.error:
                    pass
    for section in HTTP_CLIENT_PATTERNS_GO.values():
        for pat in section:
            if isinstance(pat, str):
                try:
                    acc.append(re.compile(pat.encode()))
                except re.error:
                    pass
    return acc


def _tool_frame_patterns() -> list[re.Pattern[bytes]]:
    acc: list[re.Pattern[bytes]] = []
    for p in MCP_TOOL_PATTERNS + MCP_FRAMEWORK_PATTERNS:
        try:
            acc.append(re.compile(p.encode()))
        except re.error:
            pass
    return acc


_HTTP_PATS = _http_byte_patterns()
_TOOL_PATS = _tool_frame_patterns()

_REST_PATH_HINT = re.compile(
    rb"['\"]/(?:api|v\d+|rest|repos|issues|users|search|organizations|projects)"
    rb"[^'\"]{0,200}['\"]"
)
_REST_JSON = re.compile(rb"(?:\.json\s*\(|application/json)", re.I)

_GQL_PATS = [
    re.compile(rb"\bgraphql\b", re.I),
    re.compile(rb"\bgql`"),
    re.compile(rb"/graphql['\"]?", re.I),
    re.compile(rb"GraphQLClient"),
    re.compile(rb"graphql-tag"),
    re.compile(rb"ApolloClient|@apollo/"),
]

_RPC_PATS = [
    re.compile(rb"\bgrpc\b"),
    re.compile(rb"google\.protobuf"),
    re.compile(rb"json\s*rpc|jsonrpc", re.I),
    re.compile(rb"XML-RPC|xmlrpc", re.I),
    re.compile(rb"\btwirp\b"),
]

_SDK_PATS = [
    re.compile(rb"\b(openai\b|anthropic\b|slack_sdk\b|boto3\b)", re.I),
    re.compile(rb"azure\.|google\.cloud|@aws-sdk/"),
    re.compile(rb"@octokit/|octokit"),
]

_SCRAPE_PATS = [
    re.compile(rb"BeautifulSoup"),
    re.compile(rb"\bcheerio\b"),
    re.compile(rb"html\.parser|selectolax", re.I),
]

_WRAP_PATS = [
    re.compile(rb"return\s+.*\.json\s*\(", re.I),
    re.compile(rb"return\s+await\s+.*\.json\s*\(", re.I),
    re.compile(rb"return\s+json\.dumps\s*\(", re.I),
    re.compile(rb"return\s+JSON\.stringify\s*\(", re.I),
    re.compile(rb"TextContent\s*\(", re.I),
    re.compile(rb"content\s*=\s*\["),
]


def _b_any(data: bytes, plist: list[re.Pattern[bytes]]) -> bool:
    return any(p.search(data) for p in plist)


def _snippet(data: bytes, pos: int, w: int = 140) -> str:
    frag = data[max(0, pos - 40) : min(len(data), pos + w)]
    try:
        s = frag.decode("utf-8", errors="replace")
    except Exception:
        s = repr(frag[:80])
    return re.sub(r"\s+", " ", s)[:200]


def _empty(reason: str) -> dict[str, Any]:
    return {
        "direct_http_api_call_in_tool": False,
        "direct_http_api_call_score": 0,
        "direct_http_api_call_signals": reason,
        "rest_likely": False,
        "rest_likely_score": 0,
        "rest_likely_signals": "",
        "graphql_signal": False,
        "graphql_signals": "",
        "rpc_signal": False,
        "rpc_signals": "",
        "sdk_signal": False,
        "sdk_signals": "",
        "generic_web_scraping_signal": False,
        "generic_web_scraping_signals": "",
        "unknown_http_api_type": False,
        "response_wrapped_to_mcp": False,
        "response_wrapped_to_mcp_score": 0,
        "response_wrapped_to_mcp_signals": "",
        "thin_wrapper_score": 0,
        "thin_wrapper_likely": False,
        "thin_wrapper_signals": "",
        "evidence_files": "",
        "evidence_snippets_short": "",
        "evidence_strength": "none",
        "needs_human_review": True,
        "minimal_local_logic": False,
    }


def analyze_repo_repo_path(repo_root: Path) -> dict[str, Any]:
    if not repo_root.is_dir():
        return _empty("empty_cache")

    tool_files: set[str] = set()
    http_files: set[str] = set()
    same_http_tool: set[str] = set()

    graphql_entries: list[str] = []
    rpc_entries: list[str] = []
    sdk_entries: list[str] = []
    scrape_entries: list[str] = []
    rest_tagged: list[str] = []
    openapi_in_code_files: list[str] = []
    wrap_files: list[str] = []
    snippets: list[str] = []

    dh_signals: list[str] = []
    local_hits_total = 0

    http_pats = _HTTP_PATS
    tool_pats = _TOOL_PATS

    for fpath in iter_source_files(repo_root):
        rel = fpath.relative_to(repo_root).as_posix()
        if _should_skip_path(rel):
            continue
        try:
            if fpath.stat().st_size > MAX_FILE_SIZE or fpath.stat().st_size <= 0:
                continue
        except OSError:
            continue
        try:
            data = fpath.read_bytes()
        except OSError:
            continue

        has_tool = any(p.search(data) for p in tool_pats)
        has_http = any(p.search(data) for p in http_pats)

        if has_tool:
            tool_files.add(rel)
        if has_http:
            http_files.add(rel)
        if has_tool and has_http:
            same_http_tool.add(rel)

        if re.search(rb"swagger|openapi", data, re.I):
            openapi_in_code_files.append(rel)

        gql = _b_any(data, _GQL_PATS)
        rpc = _b_any(data, _RPC_PATS)
        sdk_hit = _b_any(data, _SDK_PATS)
        scr_hit = _b_any(data, _SCRAPE_PATS)

        if gql:
            graphql_entries.append(rel)
        if rpc:
            rpc_entries.append(rel)
        if sdk_hit:
            sdk_entries.append(rel)
        if scr_hit:
            scrape_entries.append(rel)

        if has_http:
            tags: list[str] = []
            if _REST_PATH_HINT.search(data):
                tags.append("resource_like_path_literal")
            if _REST_JSON.search(data):
                tags.append("json_response_handling")
            if re.search(rb"\b(GET|POST|PUT|PATCH|DELETE)\b", data) and _REST_PATH_HINT.search(data):
                tags.append("method_with_path")
            if re.search(rb"swagger|openapi", data, re.I):
                tags.append("openapi_swagger_in_code")

            if not gql and not rpc:
                rest_tagged.extend(tags)

        if _b_any(data, _WRAP_PATS):
            wrap_files.append(rel)

        for plist in LOCAL_TOOLING_PATTERNS.values():
            for px in plist[:8]:
                try:
                    rx = re.compile(px.encode())
                except re.error:
                    continue
                local_hits_total += len(rx.findall(data[:200_000]))

        if len(snippets) < 4 and has_http:
            for p in http_pats[:12]:
                m = p.search(data)
                if m:
                    snippets.append(f"{rel}:{_snippet(data, m.start())}")
                    break

    direct_score = 0
    if same_http_tool:
        direct_score = 3
        dh_signals.append("http_and_mcp_patterns_same_impl_file")
    elif tool_files and http_files:
        adjacent = False
        for tp in list(tool_files)[:120]:
            tdir = str(Path(tp).parent)
            for hp in list(http_files)[:200]:
                hdir = str(Path(hp).parent)
                if tdir == hdir or tdir.startswith(hdir + "/") or hdir.startswith(tdir + "/"):
                    adjacent = True
                    break
            if adjacent:
                break
        if adjacent:
            direct_score = 2
            dh_signals.append("http_near_tool_directories")
        else:
            direct_score = 1
            dh_signals.append("http_and_tools_remote_modules")

    elif http_files and not tool_files:
        direct_score = 0
        dh_signals.append("http_without_explicit_tool_decorators_seen")

    direct_bool = (direct_score >= 3) or (direct_score == 2 and bool(tool_files)) or bool(same_http_tool)

    graphql_signal = bool(graphql_entries)
    rpc_signal = bool(rpc_entries)

    openapi_boost = len(set(openapi_in_code_files))
    rest_likely_score = len(set(rest_tagged)) + min(4, openapi_boost)

    rest_likely = (
        bool(http_files)
        and rest_likely_score >= 2
        and not graphql_signal
        and not rpc_signal
    )

    n_restuniq = len(set(rest_tagged))
    scrape_filecount = len(set(scrape_entries))
    generic_web_scraping_signal = (
        scrape_filecount >= 2
        and n_restuniq <= 2
        and not graphql_signal
        and not rpc_signal
    )

    sdk_signal = bool(sdk_entries) and not graphql_signal and not rpc_signal

    if generic_web_scraping_signal:
        sdk_signal = False

    unknown_http_api_type = (
        bool(http_files)
        and not rest_likely
        and not graphql_signal
        and not rpc_signal
        and not generic_web_scraping_signal
    )

    has_http_evidence = bool(http_files)

    response_wrapped_score = len(set(wrap_files))
    response_wrapped = bool(wrap_files) and has_http_evidence

    MINIMAL_LOCAL_THRESHOLD = 8
    minimal_local_logic = bool(has_http_evidence and local_hits_total <= MINIMAL_LOCAL_THRESHOLD)

    thin_signals: list[str] = []
    tw = 0
    if direct_bool:
        tw += 1
        thin_signals.append("direct_http_in_tool_adjacent")
    if rest_likely:
        tw += 1
        thin_signals.append("rest_likely")
    if response_wrapped:
        tw += 1
        thin_signals.append("response_wrapped_to_mcp")
    if minimal_local_logic and has_http_evidence:
        tw += 1
        thin_signals.append("minimal_local_logic_heuristic")

    thin_wrapper_score = tw
    thin_wrapper_likely = thin_wrapper_score >= 3

    ev_paths = sorted(set(same_http_tool) | set(wrap_files) | set(openapi_in_code_files))[:22]

    ev_strength = "none"
    if same_http_tool and rest_likely:
        ev_strength = "strong"
    elif direct_bool and response_wrapped:
        ev_strength = "medium"
    elif has_http_evidence:
        ev_strength = "weak"

    needs_review = (
        not has_http_evidence
        or direct_score <= 1 and not openapi_boost
        or (graphql_signal and rest_likely)
        or (unknown_http_api_type and thin_wrapper_likely)
    )

    return {
        "direct_http_api_call_in_tool": bool(direct_bool),
        "direct_http_api_call_score": int(direct_score),
        "direct_http_api_call_signals": ";".join(dh_signals) if dh_signals else "none_observed",
        "rest_likely": bool(rest_likely),
        "rest_likely_score": int(rest_likely_score),
        "rest_likely_signals": ";".join(sorted(set(rest_tagged))[:35]) if rest_tagged else "none",
        "graphql_signal": bool(graphql_signal),
        "graphql_signals": ";".join(sorted(set(graphql_entries))[:24]),
        "rpc_signal": bool(rpc_signal),
        "rpc_signals": ";".join(sorted(set(rpc_entries))[:24]),
        "sdk_signal": bool(sdk_signal),
        "sdk_signals": ";".join(sorted(set(sdk_entries))[:24]),
        "generic_web_scraping_signal": bool(generic_web_scraping_signal),
        "generic_web_scraping_signals": ";".join(sorted(set(scrape_entries))[:24]),
        "unknown_http_api_type": bool(unknown_http_api_type),
        "response_wrapped_to_mcp": bool(response_wrapped),
        "response_wrapped_to_mcp_score": int(min(response_wrapped_score, 20)),
        "response_wrapped_to_mcp_signals": ";".join(sorted(set(wrap_files))[:30]),
        "thin_wrapper_score": int(thin_wrapper_score),
        "thin_wrapper_likely": bool(thin_wrapper_likely),
        "thin_wrapper_signals": ";".join(thin_signals),
        "evidence_files": ";".join(ev_paths),
        "evidence_snippets_short": " | ".join(snippets[:3])[:1600],
        "evidence_strength": ev_strength,
        "needs_human_review": bool(needs_review),
        "minimal_local_logic": bool(minimal_local_logic),
    }
