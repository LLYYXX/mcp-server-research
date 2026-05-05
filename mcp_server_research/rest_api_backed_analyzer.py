"""Broad REST/API-backed static signals for MCP server repos (cache scan only)."""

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


def _skip(rel: str) -> bool:
    if Path(rel).name.upper().startswith("README"):
        return True
    if _EXTRA_DIR_RE.search(rel):
        return True
    if _TEST_FILE_RE.search(rel):
        return True
    return False


def _http_pats() -> list[re.Pattern[bytes]]:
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


def _tool_pats() -> list[re.Pattern[bytes]]:
    acc: list[re.Pattern[bytes]] = []
    for p in MCP_TOOL_PATTERNS + MCP_FRAMEWORK_PATTERNS:
        try:
            acc.append(re.compile(p.encode()))
        except re.error:
            pass
    return acc


HTTP_PATS = _http_pats()
TOOL_PATS = _tool_pats()

_VENDOR_SDK = [
    rb"@octokit|octokit",
    rb"slack_sdk|@slack/bolt|@slack/web-api",
    rb"\bstripe\b",
    rb"@notionhq|notion-client",
    rb"airtable",
    rb"jira-client|confluence|@atlaskit",
    rb"@linear/sdk|linear\.app",
    rb"@shopify/shopify-api",
    rb"hubspot",
    rb"jsforce|salesforce",
    rb"google\.apis|google-api-nodejs|google\.golang\.org/genproto|google\.cloud\.go",
    rb"@google-cloud/",
    rb"dropbox",
    rb"@figma|figma-api",
    rb"postman",
    rb"apify-client|@apify/",
    rb"browserbase|@browserbasehq",
    rb"oxylabs|brightdata",
    rb"\bopenai\b|\bAnthropic\b|@anthropic-ai|@google/generative-ai|\bgemini\b",
    rb"@aws-sdk/",
    rb"firebase-admin|firebase/|@firebase/",
]
GEN_CLIENT = [
    rb"openapi-generator|openapi_generator|openapi-generator-cli",
    rb"@openapitools/",
    rb"swagger-codegen",
    rb"protobuf\.json|protobuf\.Grpc|grpc\.clients",
]
EXT_SERVICE = [
    rb"https?://[^\s\"'<>]+/(?:api/v|v\d+/|graphql|rpc|rest\b)",
    rb"\.(?:googleapis\.com|amazonaws\.com|azure-api\.net|cloudfunctions\.net|supabase\.co|neon\.tech)",
]
_REST_STYLE = re.compile(
    rb"(?:GET|POST|PUT|PATCH|DELETE)\s+['\"]/(?:api/|v\d+/|graphql|swagger|openapi|repos/|issues/|search|orders|users|items)"
)
_REST_PATH_QUOTED = re.compile(
    rb"['\"]/(?:api/|v\d+/|rest/|graphql|repos|issues|search|orders|items|files|projects)[^'\"]{0,120}['\"]"
)
_OPENAPI_KW = re.compile(rb"openapi|swagger|operationId|components/schemas", re.I)
_GQL = [
    re.compile(rb"/graphql['\"]?", re.I),
    re.compile(rb"\bgql`"),
    re.compile(rb"GraphQLClient|graphql-request|@apollo/"),
]
_RPC = [
    re.compile(rb"\bgrpc\b|google\.protobuf", re.I),
    re.compile(rb"jsonrpc|JSON-RPC", re.I),
    re.compile(rb"\btwirp\b"),
]
_SCRAPE = [re.compile(rb"BeautifulSoup|cheerio|html\.parser|selectolax", re.I)]
_WRAP = [
    re.compile(rb"return\s+.*\.json\s*\(", re.I),
    re.compile(rb"TextContent\s*\(", re.I),
    re.compile(rb"content\s*=\s*\["),
]
_LOCALHOST_ONLY = re.compile(rb"localhost|127\.0\.0\.1")


def _any(data: bytes, pats: list[re.Pattern[bytes]]) -> bool:
    return any(p.search(data) for p in pats)


def _match_files(data: bytes, rel: str, rx: re.Pattern[bytes]) -> list[str]:
    if rx.search(data):
        return [rel]
    return []


def analyze_rest_api_backed(repo_root: Path) -> dict[str, Any]:
    if not repo_root.is_dir():
        return _empty("missing_cache")

    http_files: set[str] = set()
    tool_files: set[str] = set()
    http_tool_same: set[str] = set()
    sdk_files: list[str] = []
    gen_files: list[str] = []
    ext_hits: list[str] = []
    openapi_hits: list[str] = []
    rest_style_hits: list[str] = []
    gql_h: list[str] = []
    rpc_h: list[str] = []
    scr_h: list[str] = []
    wrap_h: list[str] = []
    http_snips: list[str] = []
    local_score = 0
    browser_hits = 0
    subprocess_hits = 0
    sqlite_hits = 0
    fs_hits = 0

    for fpath in iter_source_files(repo_root):
        rel = fpath.relative_to(repo_root).as_posix()
        if _skip(rel):
            continue
        try:
            sz = fpath.stat().st_size
            if sz <= 0 or sz > MAX_FILE_SIZE:
                continue
        except OSError:
            continue
        try:
            data = fpath.read_bytes()
        except OSError:
            continue

        has_t = any(p.search(data) for p in TOOL_PATS)
        has_h = any(p.search(data) for p in HTTP_PATS)
        if has_t:
            tool_files.add(rel)
        if has_h:
            http_files.add(rel)
        if has_t and has_h:
            http_tool_same.add(rel)

        if has_h and len(http_snips) < 4:
            for p in HTTP_PATS[:10]:
                m = p.search(data)
                if m:
                    frag = data[max(0, m.start() - 30) : m.end() + 80]
                    http_snips.append(
                        f"{rel}:{frag.decode('utf-8', errors='replace')[:180]}"
                    )
                    break

        for rx in _VENDOR_SDK:
            if re.search(rx, data):
                sdk_files.append(rel)
                break
        for gen_pat in GEN_CLIENT:
            if re.search(gen_pat, data):
                gen_files.append(rel)
                break
        for rx in EXT_SERVICE:
            if re.search(rx, data):
                ext_hits.append(rel)
                break

        if _OPENAPI_KW.search(data) or rel.endswith(("openapi.yaml", "openapi.yml", "openapi.json")):
            openapi_hits.append(rel)
        if _REST_STYLE.search(data) or _REST_PATH_QUOTED.search(data):
            rest_style_hits.append(rel)
        if _any(data, _GQL):
            gql_h.append(rel)
        if _any(data, _RPC):
            rpc_h.append(rel)
        if _any(data, _SCRAPE):
            scr_h.append(rel)
        if _any(data, _WRAP):
            wrap_h.append(rel)

        for cat, plist in LOCAL_TOOLING_PATTERNS.items():
            for px in plist[:10]:
                try:
                    local_score += len(re.compile(px.encode()).findall(data[:250_000]))
                except re.error:
                    pass
            if cat == "browser_automation":
                for px in plist:
                    try:
                        browser_hits += len(re.compile(px.encode()).findall(data[:120_000]))
                    except re.error:
                        pass
            if cat == "subprocess":
                for px in plist:
                    try:
                        subprocess_hits += len(re.compile(px.encode()).findall(data[:120_000]))
                    except re.error:
                        pass
            if cat == "sqlite":
                for px in plist:
                    try:
                        sqlite_hits += len(re.compile(px.encode()).findall(data[:120_000]))
                    except re.error:
                        pass
            if cat == "filesystem":
                for px in plist:
                    try:
                        fs_hits += len(re.compile(px.encode()).findall(data[:120_000]))
                    except re.error:
                        pass

    ext_http = bool(http_files)
    localhost_only_guess = (
        ext_http
        and not sdk_files
        and not ext_hits
        and not rest_style_hits
    )

    dh_score = 0
    dh_sig: list[str] = []
    if http_tool_same:
        dh_score = 3
        dh_sig.append("http_tool_same_file")
    elif tool_files and http_files:
        adj = False
        for tp in list(tool_files)[:100]:
            td = str(Path(tp).parent)
            for hp in list(http_files)[:180]:
                hd = str(Path(hp).parent)
                if td == hd or td.startswith(hd + "/") or hd.startswith(td + "/"):
                    adj = True
                    break
            if adj:
                break
        dh_score = 2 if adj else 1
        dh_sig.append("http_adjacent_tools" if adj else "http_remote_from_tools")
    elif http_files:
        dh_score = 1
        dh_sig.append("http_without_tool_markers")
    direct_http = (dh_score >= 2) or bool(http_tool_same)

    vs_score = min(3, len(set(sdk_files)))
    vendor_sdk = vs_score > 0
    vendor_sig = ";".join(sorted(set(sdk_files))[:20])

    gen_client = len(set(gen_files)) > 0
    gen_sig = ";".join(sorted(set(gen_files))[:15])

    ext_ws = bool(ext_hits) or (vendor_sdk and ext_http)
    ext_sig = ";".join(sorted(set(ext_hits))[:15])

    openapi_sig = bool(openapi_hits)
    openapi_s = ";".join(sorted(set(openapi_hits))[:20])

    rest_vis = len(set(rest_style_hits)) > 0
    rest_vis_s = ";".join(sorted(set(rest_style_hits))[:20])

    wrap_score = len(set(wrap_h))
    response_wrapped = wrap_score > 0 and ext_http
    wrap_s = ";".join(sorted(set(wrap_h))[:20])

    graphql = len(gql_h) > 0
    rpc = len(rpc_h) > 0
    scrape = len(scr_h) >= 2 and len(rest_style_hits) < 2
    gql_s = ";".join(sorted(set(gql_h))[:15])
    rpc_s = ";".join(sorted(set(rpc_h))[:15])
    scr_s = ";".join(sorted(set(scr_h))[:15])

    sdk_hidden = vendor_sdk and not rest_vis and not direct_http

    local_native_signal = (
        (browser_hits >= 4 or subprocess_hits >= 6 or sqlite_hits >= 4 or fs_hits >= 15)
        and local_score >= 8
    )

    excluded = (
        not ext_http
        and not vendor_sdk
        and not gen_client
        and not openapi_sig
        and local_native_signal
    ) or (
        browser_hits >= 8
        and not vendor_sdk
        and not direct_http
        and local_score > 30
    )

    if tool_files and not http_files and not vendor_sdk and local_score > 20:
        excluded = excluded or True

    if local_score <= 4 and (direct_http or vendor_sdk):
        excluded = False

    if local_score >= 40 and not (direct_http or vendor_sdk or gen_client):
        excluded = True

    if local_score < 12:
        lvl = "none"
    elif local_score < 28:
        lvl = "light"
    elif local_score < 55:
        lvl = "moderate"
    else:
        lvl = "substantial"
    if browser_hits > 6 or subprocess_hits > 8:
        if lvl == "none":
            lvl = "light"
        elif lvl == "light":
            lvl = "moderate"
        elif lvl == "moderate":
            lvl = "substantial"

    local_logic_sigs = (
        f"local_score~{local_score};browser~{browser_hits};subprocess~{subprocess_hits};"
        f"sqlite~{sqlite_hits};fs~{fs_hits}"
    )

    api_for_wrap = direct_http or vendor_sdk or ext_ws or gen_client or openapi_sig or rest_vis

    rab_bits = [
        direct_http and not localhost_only_guess,
        vendor_sdk,
        ext_ws,
        gen_client,
        openapi_sig,
        rest_vis,
        response_wrapped and api_for_wrap,
    ]
    rab_score = sum(bool(x) for x in rab_bits)

    rest_api_backed = (rab_score > 0) and (not excluded)

    if graphql or rpc:
        rab_score = max(rab_score, 1)
        if not excluded:
            rest_api_backed = True

    if scrape and not (direct_http or vendor_sdk or rest_vis):
        rest_api_backed = False
        rab_score = min(rab_score, 1)

    unknown = (
        ext_http
        and not rest_api_backed
        and not excluded
        and not graphql
        and not rpc
        and not scrape
    )

    tw = 0
    tw_sigs: list[str] = []
    if direct_http or vendor_sdk:
        tw += 1
        tw_sigs.append("direct_http_or_sdk")
    if rest_api_backed:
        tw += 1
        tw_sigs.append("rest_api_backed")
    if response_wrapped:
        tw += 1
        tw_sigs.append("response_wrapped")
    if lvl in ("none", "light") and ext_http:
        tw += 1
        tw_sigs.append("light_local_logic")

    thin_likely = tw >= 3

    evid = sorted(set(http_tool_same) | set(wrap_h) | set(openapi_hits))[:22]
    ev_strength = "weak"
    if http_tool_same and rest_api_backed:
        ev_strength = "strong"
    elif direct_http and response_wrapped:
        ev_strength = "medium"
    elif vendor_sdk:
        ev_strength = "medium"

    nh = False
    ur: list[str] = []
    if not evid:
        nh = True
        ur.append("no_evidence_file_list")
    if sdk_hidden:
        nh = True
        ur.append("sdk_hidden_transport")
    if graphql and scrape:
        nh = True
        ur.append("graphql_vs_scrape_conflict_risk")
    if unknown:
        nh = True
        ur.append("unknown_api_type")
    if lvl == "substantial" and thin_likely:
        nh = True
        ur.append("substantial_local_vs_thin_wrapper")
    if dh_score <= 1 and rest_api_backed and not vendor_sdk:
        nh = True
        ur.append("weak_http_tool_linkage")
    if not tool_files and ext_http:
        nh = True
        ur.append("no_tool_markers_found")

    return {
        "direct_http_api_call_in_tool": direct_http,
        "direct_http_api_call_score": dh_score,
        "direct_http_api_call_signals": ";".join(dh_sig) if dh_sig else "none",
        "vendor_sdk_api_client": vendor_sdk,
        "vendor_sdk_api_client_score": vs_score,
        "vendor_sdk_api_client_signals": vendor_sig,
        "external_web_service_client": ext_ws,
        "external_web_service_client_score": min(3, len(set(ext_hits)) + (2 if vendor_sdk else 0)),
        "external_web_service_client_signals": ext_sig,
        "generated_api_client": gen_client,
        "generated_api_client_signals": gen_sig,
        "openapi_or_swagger_signal": openapi_sig,
        "openapi_or_swagger_signals": openapi_s,
        "rest_style_endpoint_visible": rest_vis,
        "rest_style_endpoint_signals": rest_vis_s,
        "rest_api_backed_likely": rest_api_backed,
        "rest_api_backed_score": rab_score,
        "rest_api_backed_signals": ";".join(
            [n for n, v in zip(
                ("direct_http", "vendor_sdk", "ext_service", "gen_client",
                 "openapi", "rest_style", "wrap_api"),
                rab_bits,
            ) if v]
        ),
        "response_wrapped_to_mcp": response_wrapped,
        "response_wrapped_to_mcp_score": min(wrap_score, 30),
        "response_wrapped_to_mcp_signals": wrap_s,
        "thin_wrapper_score": tw,
        "thin_wrapper_likely": thin_likely,
        "thin_wrapper_signals": ";".join(tw_sigs),
        "local_logic_level": lvl,
        "local_logic_signals": local_logic_sigs,
        "graphql_signal": graphql,
        "graphql_signals": gql_s,
        "rpc_signal": rpc,
        "rpc_signals": rpc_s,
        "sdk_hidden_transport": sdk_hidden,
        "generic_web_scraping_signal": scrape,
        "generic_web_scraping_signals": scr_s,
        "local_native_tool_signal": local_native_signal,
        "local_native_tool_signals": f"browser={browser_hits};subprocess={subprocess_hits}",
        "unknown_api_type": unknown,
        "excluded_local_native_tool": excluded,
        "evidence_files": ";".join(evid),
        "evidence_snippets_short": " | ".join(http_snips[:3])[:1800],
        "evidence_strength": ev_strength,
        "needs_human_review": nh,
        "uncertainty_reason": ";".join(ur) if ur else "",
    }


def _empty(reason: str) -> dict[str, Any]:
    empties = {k: "" for k in (
        "vendor_sdk_api_client_signals",
        "external_web_service_client_signals", "generated_api_client_signals",
        "openapi_or_swagger_signals", "rest_style_endpoint_signals",
        "rest_api_backed_signals", "response_wrapped_to_mcp_signals",
        "thin_wrapper_signals", "local_logic_signals", "graphql_signals",
        "rpc_signals", "generic_web_scraping_signals", "local_native_tool_signals",
        "evidence_files", "evidence_snippets_short", "uncertainty_reason",
    )}
    empties["direct_http_api_call_signals"] = reason
    out: dict[str, Any] = {**empties}
    out.update({
        "direct_http_api_call_in_tool": False,
        "direct_http_api_call_score": 0,
        "vendor_sdk_api_client": False,
        "vendor_sdk_api_client_score": 0,
        "external_web_service_client": False,
        "external_web_service_client_score": 0,
        "generated_api_client": False,
        "openapi_or_swagger_signal": False,
        "rest_style_endpoint_visible": False,
        "rest_api_backed_likely": False,
        "rest_api_backed_score": 0,
        "response_wrapped_to_mcp": False,
        "response_wrapped_to_mcp_score": 0,
        "thin_wrapper_score": 0,
        "thin_wrapper_likely": False,
        "local_logic_level": "unclear",
        "graphql_signal": False,
        "rpc_signal": False,
        "sdk_hidden_transport": False,
        "generic_web_scraping_signal": False,
        "local_native_tool_signal": False,
        "unknown_api_type": True,
        "excluded_local_native_tool": False,
        "evidence_strength": "none",
        "needs_human_review": True,
    })
    return out
