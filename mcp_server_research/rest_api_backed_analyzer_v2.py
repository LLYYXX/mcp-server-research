"""REST/API-backed static analysis v2: review levels, primary GraphQL/RPC, wrap v2, thin reasons."""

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


def _skip_impl(rel: str) -> bool:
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
    rb"openapi.*generated|Generated.*API",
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

_GQL_BROAD = [
    re.compile(rb"/graphql['\"]?", re.I),
    re.compile(rb"\bgql`"),
    re.compile(rb"GraphQLClient|graphql-request|@apollo/"),
]

_GQL_PRIMARY = [
    re.compile(rb"['\"]https?://[^'\"]+/graphql['\"]", re.I),
    re.compile(rb"\w+\s*\(\s*['\"]https?://[^'\"]*/graphql", re.I),
    re.compile(rb"fetch\s*\([^)]*/graphql"),
    re.compile(rb"graphql\.requests\.|GraphQLClient\s*\(|graphql\s*=\s*Client", re.I),
    re.compile(rb"gql`"),
    re.compile(rb"@apollo/client"),
    re.compile(rb"graphql-request"),
    re.compile(rb"(?:mutation|query)\s+\w+\s*\{", re.I),
]

_RPC_BROAD = [
    re.compile(rb"\bgrpc\.(Dial|NewClient|Credentials|metadata)\b", re.I),
    re.compile(rb'"google\.grpc|@grpc/grpc-js', re.I),
    re.compile(rb"jsonrpc|JSON-RPC|\bXMLRPC|xmlrpc|Xmlrpc", re.I),
    re.compile(rb"\btwirp\b"),
    re.compile(rb"\.Stub\s*\(|ClientStub\b", re.I),
]

_RPC_PRIMARY = [
    re.compile(rb"grpc\.(Dial|DialContext|NewClient)\b"),
    re.compile(rb"grpc\.(insecure_channel|secure_channel|aio\.insecure_channel)\b"),
    re.compile(rb"@grpc/grpc-js|GrpcClient|ClientReadableStream\b", re.I),
    re.compile(rb"New[A-Za-z0-9_]*Client\b\s*\(.*grpc", re.I),
    re.compile(rb"jsonrpc\.(request|call)|JSON-RPC|XML-RPC|xmlrpc\.client", re.I),
    re.compile(rb"twirp\.(New|Client)", re.I),
]

_SCRAPE = [re.compile(rb"BeautifulSoup|cheerio|html\.parser|selectolax", re.I)]

_WRAP_LEGACY = [
    re.compile(rb"return\s+.*\.json\s*\(", re.I),
    re.compile(rb"TextContent\s*\(", re.I),
    re.compile(rb"content\s*=\s*\["),
]

_WRAP_V2_EXTRA = [
    re.compile(rb"return\s+await\s+[^\n;]+\.json\s*\(", re.I),
    re.compile(rb"return\s+json\.dumps\s*\(", re.I),
    re.compile(rb"return\s+JSON\.stringify\s*\(", re.I),
    re.compile(rb"CallToolResult\s*\(", re.I),
    re.compile(rb"return\s+[^\n;]+\.model_dump\s*\(", re.I),
    re.compile(rb"return\s+[^\n;]+\.to_json\s*\(", re.I),
    re.compile(rb"return\s+str\s*\(\s*\w+\s*\)", re.I),
]

_WRAP_V2_ALL = _WRAP_LEGACY + _WRAP_V2_EXTRA

# Tags for heuristic response-wrapping provenance (static pattern hits only).
_WRAP_REASON_TAGS_LEGACY: list[tuple[str, list[re.Pattern[bytes]]]] = [
    ("wrap_legacy_return_dot_json", _WRAP_LEGACY[:1]),
    ("wrap_legacy_textcontent", _WRAP_LEGACY[1:2]),
    ("wrap_legacy_content_list", _WRAP_LEGACY[2:]),
]
_WRAP_REASON_TAGS_V2_EXTRA: list[tuple[str, list[re.Pattern[bytes]]]] = [
    ("wrap_v2_await_dot_json", _WRAP_V2_EXTRA[:1]),
    ("wrap_v2_json_dumps", _WRAP_V2_EXTRA[1:2]),
    ("wrap_v2_json_stringify", _WRAP_V2_EXTRA[2:3]),
    ("wrap_v2_call_tool_result", _WRAP_V2_EXTRA[3:4]),
    ("wrap_v2_model_dump", _WRAP_V2_EXTRA[4:5]),
    ("wrap_v2_to_json", _WRAP_V2_EXTRA[5:6]),
    ("wrap_v2_str_return", _WRAP_V2_EXTRA[6:]),
]


def _collect_wrap_reason_tags(data: bytes) -> set[str]:
    tags: set[str] = set()
    for tag, plist in _WRAP_REASON_TAGS_LEGACY + _WRAP_REASON_TAGS_V2_EXTRA:
        if plist and any(p.search(data) for p in plist):
            tags.add(tag)
    return tags


def _any(data: bytes, pats: list[re.Pattern[bytes]]) -> bool:
    return any(p.search(data) for p in pats)


def _snippet(data: bytes, m: re.Match[bytes]) -> bytes:
    return data[max(0, m.start() - 40) : m.end() + 120]


_AUX_MARKERS_OPENAPI_HTTP = [
    rb"openapi", rb"swagger", rb"mcp", rb"MODEL_CONTEXT_PROTOCOL", rb"REST API", rb"graphql",
]


def analyze_rest_api_backed_v2(repo_root: Path) -> dict[str, Any]:
    """Return enriched column bundle for repo-level CSV (before pipeline OpenAPI merge)."""

    if not repo_root.is_dir():
        return _empty_row("missing_cache")

    http_files: set[str] = set()
    tool_files: set[str] = set()
    http_tool_same: set[str] = set()
    sdk_hit_files: list[str] = []
    gen_files: list[str] = []
    ext_hits: list[str] = []
    openapi_hits: list[str] = []
    rest_style_hits: list[str] = []
    gql_broad_h: list[str] = []
    gql_primary_h: list[str] = []
    rpc_broad_h: list[str] = []
    rpc_primary_h: list[str] = []
    scr_h: list[str] = []
    wrap_legacy_h: list[str] = []
    wrap_v2_h: list[str] = []
    wrap_reason_tags_repo: set[str] = set()
    http_snips: list[str] = []
    local_score = 0
    browser_hits = 0
    subprocess_hits = 0
    sqlite_hits = 0
    fs_hits = 0

    for fpath in iter_source_files(repo_root):
        rel = fpath.relative_to(repo_root).as_posix()
        if _skip_impl(rel):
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
            for p in HTTP_PATS[:12]:
                m = p.search(data)
                if m:
                    frag = _snippet(data, m).decode("utf-8", errors="replace")[:220]
                    http_snips.append(f"{rel}:{frag}")
                    break

        hit_sdk = False
        for rx in _VENDOR_SDK:
            if re.search(rx, data):
                sdk_hit_files.append(rel)
                hit_sdk = True
                break
        del hit_sdk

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
        if _any(data, _GQL_BROAD):
            gql_broad_h.append(rel)
        rpc_b_here = _any(data, _RPC_BROAD)
        if rpc_b_here:
            rpc_broad_h.append(rel)
        if _any(data, _WRAP_LEGACY):
            wrap_legacy_h.append(rel)
        if _any(data, _WRAP_V2_ALL):
            wrap_v2_h.append(rel)
            wrap_reason_tags_repo.update(_collect_wrap_reason_tags(data))
        if _any(data, _SCRAPE):
            scr_h.append(rel)

        for cat, plist in LOCAL_TOOLING_PATTERNS.items():
            for px in plist[:12]:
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

    tool_parents: set[str] = set()
    for tf in tool_files:
        tool_parents.add(str(Path(tf).parent))
        gp = Path(tf).parent.parent
        tool_parents.add(str(gp))

    for fpath in iter_source_files(repo_root):
        rel = fpath.relative_to(repo_root).as_posix()
        if _skip_impl(rel):
            continue
        if str(Path(rel).parent) not in tool_parents and rel not in tool_files and rel not in http_tool_same:
            continue
        try:
            data = fpath.read_bytes()
        except OSError:
            continue
        if len(data) > MAX_FILE_SIZE:
            continue
        if _any(data, _GQL_PRIMARY):
            gql_primary_h.append(rel)
        if _any(data, _RPC_PRIMARY):
            rpc_primary_h.append(rel)

    aux_readme_signals = False
    for fpath, rel in _iter_aux_readme(repo_root):
        try:
            chunk = fpath.read_bytes()[:65536]
        except OSError:
            continue
        low = chunk.lower()
        if any(m in low for m in _AUX_MARKERS_OPENAPI_HTTP):
            aux_readme_signals = True
            break

    ext_http = bool(http_files)
    localhost_only_guess = ext_http and not sdk_hit_files and not ext_hits and not rest_style_hits

    dh_score = 0
    dh_sig: list[str] = []
    if http_tool_same:
        dh_score = 3
        dh_sig.append("http_tool_same_file")
    elif tool_files and http_files:
        adj = False
        for tp in list(tool_files)[:120]:
            td = str(Path(tp).parent)
            for hp in list(http_files)[:200]:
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
    vendor_sdk = len(set(sdk_hit_files)) > 0
    vendor_sig = ";".join(sorted(set(sdk_hit_files))[:22])
    gen_client = len(set(gen_files)) > 0
    gen_sig = ";".join(sorted(set(gen_files))[:15])

    openapi_impl = len(set(openapi_hits)) > 0

    rest_vis = len(set(rest_style_hits)) > 0
    ext_ws = bool(ext_hits) or (vendor_sdk and ext_http)

    wrap_score_legacy = len(set(wrap_legacy_h))
    wrap_v2_score = len(set(wrap_v2_h))

    api_for_wrap = (
        direct_http or vendor_sdk or ext_ws or gen_client or openapi_impl or rest_vis
    )
    response_wrapped_to_mcp = wrap_score_legacy > 0 and ext_http
    response_wrapped_to_mcp_v2 = wrap_v2_score > 0 and api_for_wrap

    graphql_signal = len(set(gql_broad_h)) > 0
    graphql_primary = len(set(gql_primary_h)) > 0
    rpc_signal = len(set(rpc_broad_h)) > 0
    rpc_primary = len(set(rpc_primary_h)) > 0

    scrape = len(scr_h) >= 2 and len(rest_style_hits) < 2
    sdk_hidden = vendor_sdk and not rest_vis and not direct_http

    local_native_signal = (
        (browser_hits >= 4 or subprocess_hits >= 6 or sqlite_hits >= 4 or fs_hits >= 15)
        and local_score >= 8
    )

    openapi_sig = openapi_impl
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

    rab_bits = [
        direct_http and not localhost_only_guess,
        vendor_sdk,
        ext_ws,
        gen_client,
        openapi_sig,
        rest_vis,
        response_wrapped_to_mcp_v2 and api_for_wrap,
    ]
    rab_score = sum(bool(x) for x in rab_bits)

    rest_api_backed = (rab_score > 0) and (not excluded)

    if graphql_primary or rpc_primary:
        rab_score = max(rab_score, 1)
        if not excluded:
            rest_api_backed = True

    if scrape and not (direct_http or vendor_sdk or rest_vis):
        rest_api_backed = False

    unknown_api_type = (
        ext_http
        and not rest_api_backed
        and not excluded
        and not graphql_signal
        and not rpc_signal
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
    if response_wrapped_to_mcp_v2:
        tw += 1
        tw_sigs.append("response_wrapped_v2")
    if lvl in ("none", "light") and ext_http:
        tw += 1
        tw_sigs.append("light_local_logic")

    thin_wrapper_likely = tw >= 3

    if thin_wrapper_likely:
        if vendor_sdk and response_wrapped_to_mcp_v2 and lvl in ("none", "light"):
            thin_wrapper_reason = "sdk_call_plus_direct_return"
        elif direct_http and response_wrapped_to_mcp_v2 and lvl in ("none", "light"):
            thin_wrapper_reason = "api_call_plus_direct_return"
        elif direct_http and response_wrapped_to_mcp_v2 and lvl == "moderate":
            thin_wrapper_reason = "api_call_plus_light_transform"
        elif vendor_sdk:
            thin_wrapper_reason = "service_client_adapter"
        else:
            thin_wrapper_reason = "unclear_but_likely"
    else:
        thin_wrapper_reason = ""

    impl_evidence_paths = set(http_tool_same) | set(sdk_hit_files) | set(openapi_hits)
    impl_evidence_paths |= set(gql_primary_h) | set(rpc_primary_h)
    if direct_http:
        impl_evidence_paths |= set(http_files)
    if response_wrapped_to_mcp_v2:
        impl_evidence_paths |= set(wrap_v2_h)

    evidence_files = sorted(impl_evidence_paths)[:22]
    ev_strength = "weak"
    if http_tool_same and rest_api_backed:
        ev_strength = "strong"
    elif direct_http and response_wrapped_to_mcp_v2:
        ev_strength = "medium"
    elif vendor_sdk:
        ev_strength = "medium"

    openapi_from_impl_scan_only = openapi_impl

    ext_sig = ";".join(sorted(set(ext_hits))[:15])
    ext_ws_score = min(3, len(set(ext_hits)) + (1 if (vendor_sdk and ext_http) else 0))

    if graphql_primary and rpc_primary:
        primary_non_rest_transport = "graphql_and_rpc_primary"
    elif graphql_primary:
        primary_non_rest_transport = "graphql_primary"
    elif rpc_primary:
        primary_non_rest_transport = "rpc_primary"
    else:
        primary_non_rest_transport = ""

    response_wrapping_reason = (
        ";".join(sorted(wrap_reason_tags_repo))[:500]
        if wrap_reason_tags_repo
        else ""
    )

    local_native_signals = (
        f"browser_hits={browser_hits};subprocess={subprocess_hits};"
        f"sqlite={sqlite_hits};fs={fs_hits};local_score={local_score}"
    )

    return {
        "direct_http_api_call_in_tool": direct_http,
        "direct_http_api_call_score": dh_score,
        "direct_http_api_call_signals": ";".join(dh_sig) if dh_sig else "none",
        "vendor_sdk_api_client": vendor_sdk,
        "vendor_sdk_api_client_score": min(3, len(set(sdk_hit_files))),
        "vendor_sdk_api_client_signals": vendor_sig,
        "external_web_service_client": ext_ws,
        "external_web_service_client_score": ext_ws_score,
        "external_web_service_client_signals": ext_sig,
        "generated_api_client": gen_client,
        "generated_api_client_signals": gen_sig,
        "openapi_or_swagger_signal": openapi_sig,
        "openapi_impl_scan_only_before_merge": openapi_from_impl_scan_only,
        "openapi_or_swagger_signals": ";".join(sorted(set(openapi_hits))[:20]),
        "rest_style_endpoint_visible": rest_vis,
        "rest_style_endpoint_signals": ";".join(sorted(set(rest_style_hits))[:20]),
        "rest_api_backed_likely": rest_api_backed,
        "rest_api_backed_score": rab_score,
        "rest_api_backed_signals": ";".join(
            n
            for n, v in zip(
                (
                    "direct_http",
                    "vendor_sdk",
                    "ext_service",
                    "gen_client",
                    "openapi",
                    "rest_style",
                    "wrap_v2_api",
                ),
                rab_bits,
            )
            if v
        ),
        "response_wrapped_to_mcp": response_wrapped_to_mcp,
        "response_wrapped_to_mcp_score": min(wrap_score_legacy, 30),
        "response_wrapped_to_mcp_signals": ";".join(sorted(set(wrap_legacy_h))[:20]),
        "response_wrapped_to_mcp_v2": response_wrapped_to_mcp_v2,
        "response_wrapped_to_mcp_v2_score": min(wrap_v2_score, 40),
        "response_wrapped_to_mcp_v2_signals": ";".join(sorted(set(wrap_v2_h))[:25]),
        "response_wrapping_reason": response_wrapping_reason,
        "thin_wrapper_score": tw,
        "thin_wrapper_likely": thin_wrapper_likely,
        "thin_wrapper_reason": thin_wrapper_reason,
        "thin_wrapper_signals": ";".join(tw_sigs),
        "local_logic_level": lvl,
        "local_logic_signals": f"local~{local_score};browser={browser_hits};sub={subprocess_hits}",
        "local_native_tool_signals": local_native_signals,
        "graphql_signal": graphql_signal,
        "graphql_signals": ";".join(sorted(set(gql_broad_h))[:15]),
        "graphql_primary": graphql_primary,
        "graphql_primary_signals": ";".join(sorted(set(gql_primary_h))[:15]),
        "rpc_signal": rpc_signal,
        "rpc_signals": ";".join(sorted(set(rpc_broad_h))[:18]),
        "rpc_primary": rpc_primary,
        "rpc_primary_signals": ";".join(sorted(set(rpc_primary_h))[:15]),
        "primary_non_rest_transport": primary_non_rest_transport,
        "sdk_hidden_transport": sdk_hidden,
        "generic_web_scraping_signal": scrape,
        "generic_web_scraping_signals": ";".join(sorted(set(scr_h))[:12]),
        "local_native_tool_signal": local_native_signal,
        "unknown_api_type": unknown_api_type,
        "excluded_local_native_tool": excluded,
        "tool_file_present": len(tool_files) > 0,
        "tool_file_count": len(tool_files),
        "review_level": "",
        "review_reason": "",
        "review_reasons": "",
        "needs_human_review": False,
        "evidence_files": ";".join(evidence_files),
        "evidence_snippets_short": " | ".join(http_snips[:3])[:1800],
        "evidence_strength": ev_strength,
        "uncertainty_reason": "",
        "aux_marketing_signals": aux_readme_signals,
        "readme_or_skipped_auxiliary_hit": aux_readme_signals,
        "openapi_impl_signal_from_scan": openapi_from_impl_scan_only,
        "http_client_files_present": ext_http,
    }


def _iter_aux_readme(repo_root: Path):
    skip_parts = {"node_modules", ".git"}
    for f in repo_root.rglob("*"):
        if not f.is_file():
            continue
        if any(p in skip_parts or p.startswith(".") for p in f.relative_to(repo_root).parts):
            continue
        rel = f.relative_to(repo_root).as_posix()
        lower = rel.lower()
        nm = Path(rel).name.upper()
        if nm.startswith("README"):
            yield f, rel
        elif "/docs/" in lower or "/documentation/" in lower:
            if f.suffix.lower() in {".md", ".rst", ".txt", ".markdown"}:
                yield f, rel
        elif _EXTRA_DIR_RE.search(lower) and f.suffix.lower() in {
            ".md",
            ".rst",
            ".py",
            ".ts",
            ".tsx",
            ".java",
            ".go",
        }:
            yield f, rel


def _empty_row(reason: str) -> dict[str, Any]:
    z: dict[str, Any] = {k: "" for k in (
        "vendor_sdk_api_client_signals", "generated_api_client_signals",
        "openapi_or_swagger_signals", "rest_style_endpoint_signals",
        "rest_api_backed_signals", "response_wrapped_to_mcp_signals",
        "response_wrapped_to_mcp_v2_signals",
        "thin_wrapper_signals", "local_logic_signals", "graphql_signals",
        "graphql_primary_signals",
        "rpc_signals", "rpc_primary_signals",
        "external_web_service_client_signals",
        "generic_web_scraping_signals", "evidence_files", "evidence_snippets_short",
        "thin_wrapper_reason",
        "review_reason",
        "review_reasons",
        "response_wrapping_reason",
        "primary_non_rest_transport",
        "local_native_tool_signals",
        "uncertainty_reason",
    )}
    z["direct_http_api_call_signals"] = reason
    z.update(
        {
            "direct_http_api_call_in_tool": False,
            "direct_http_api_call_score": 0,
            "vendor_sdk_api_client": False,
            "vendor_sdk_api_client_score": 0,
            "external_web_service_client": False,
            "external_web_service_client_score": 0,
            "generated_api_client": False,
            "openapi_or_swagger_signal": False,
            "openapi_impl_scan_only_before_merge": False,
            "rest_style_endpoint_visible": False,
            "rest_api_backed_likely": False,
            "rest_api_backed_score": 0,
            "response_wrapped_to_mcp": False,
            "response_wrapped_to_mcp_score": 0,
            "response_wrapped_to_mcp_v2": False,
            "response_wrapped_to_mcp_v2_score": 0,
            "thin_wrapper_score": 0,
            "thin_wrapper_likely": False,
            "local_logic_level": "unclear",
            "graphql_signal": False,
            "graphql_primary": False,
            "rpc_signal": False,
            "rpc_primary": False,
            "sdk_hidden_transport": False,
            "generic_web_scraping_signal": False,
            "local_native_tool_signal": False,
            "unknown_api_type": False,
            "excluded_local_native_tool": False,
            "review_level": "high",
            "needs_human_review": True,
            "evidence_strength": "none",
            "aux_marketing_signals": False,
            "readme_or_skipped_auxiliary_hit": False,
            "openapi_impl_signal_from_scan": False,
            "openapi_supplemented_from_repo_level_csv": False,
            "http_client_files_present": False,
            "tool_file_present": False,
            "tool_file_count": 0,
        }
    )
    return z
