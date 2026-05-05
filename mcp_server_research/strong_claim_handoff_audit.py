"""Static-only audit helpers for strong-claim handoff (transport + thin-wrapper)."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from mcp_server_research.rest_api_backed_analyzer_v2 import _GQL_PRIMARY, _RPC_PRIMARY

_HTTPISH = re.compile(
    rb"fetch\s*\(|axios\.|requests\.|httpx\.|urllib|http\.Client|http\.Get\b",
    re.I,
)
_CONTROL = re.compile(
    rb"\b(if|elif|else|for|while|switch|match|await|Promise\.|async\s+)"
)

SCRAPERS = [re.compile(rb"BeautifulSoup|cheerio|selectolax|html\.parser", re.I)]


def _read_evidence_slices(
    repo_root: Path, paths: list[str], cap_each: int = 160_000
) -> tuple[bytes, str]:
    acc = bytearray()
    used: list[str] = []
    for rel in paths[:18]:
        p = repo_root / rel.strip()
        if not p.is_file():
            continue
        try:
            chunk = p.read_bytes()[:cap_each]
            acc.extend(chunk)
            used.append(rel)
        except OSError:
            continue
    return bytes(acc), ";".join(used)[:380]


def audit_transport(repo_root: Path, row: dict[str, Any]) -> dict[str, Any]:
    ev_files = [
        x.strip()
        for x in str(row.get("evidence_files") or "").split(";")
        if x.strip()
    ]
    blob, evid_used = _read_evidence_slices(repo_root, ev_files)

    curr_gql = bool(row.get("graphql_primary"))
    curr_rpc = bool(row.get("rpc_primary"))
    gql_pat = curr_gql or any(p.search(blob) for p in _GQL_PRIMARY)
    rpc_pri_hit = curr_rpc or any(p.search(blob) for p in _RPC_PRIMARY)

    grpc_hi = bool(
        re.search(rb"grpc\.(Dial|NewClient|\w+\.Stub\b|insecure_channel)", blob)
        or re.search(rb"@grpc/grpc-js", blob, re.I)
    )
    twirp_hi = bool(re.search(rb"\btwirp\b", blob, re.I))
    jr_hi = bool(
        re.search(rb"JSON-RPC|\bjsonrpc\b|jsonrpc\.(request|call)", blob, re.I)
    )
    xml_hi = bool(
        re.search(rb"\bXMLRPC|XML-RPC|\bXmlrpc\b|xmlrpc\.client", blob, re.I)
    )
    scrape_hi = any(p.search(blob) for p in SCRAPERS)
    vendor_hi = bool(row.get("vendor_sdk_api_client"))
    rest_hi = bool(
        vendor_hi or _HTTPISH.search(blob)
        or bool(row.get("direct_http_api_call_in_tool"))
        or bool(row.get("rest_style_endpoint_visible"))
    )
    ctrl_hits = len(_CONTROL.findall(blob[:420_000]))
    scrape_flag = bool(row.get("generic_web_scraping_signal"))

    audited_type = "unclear"
    is_primary = curr_gql or curr_rpc
    is_fp = False
    conf = "low"
    notes: list[str] = []

    if scrape_hi and scrape_flag and not rest_hi:
        audited_type = "scraping"
        is_primary = True
        conf = "medium"
        notes.append("multiple_html_parser_markers")
    elif grpc_hi or twirp_hi:
        audited_type = "grpc_or_protobuf_rpc"
        is_primary = True
        conf = "medium"
        notes.append("grpc_or_twirp_pattern")
    elif xml_hi and not grpc_hi:
        audited_type = "xml_rpc"
        is_primary = True
        conf = "medium"
    elif jr_hi and not grpc_hi:
        audited_type = "json_rpc"
        is_primary = True
        conf = "medium"
    elif gql_pat and re.search(rb"/graphql", blob, re.I):
        audited_type = "graphql"
        is_primary = True
        conf = "medium"
    elif rpc_pri_hit and not gql_pat:
        audited_type = "generic_rpc"
        is_primary = True
        conf = "low"
        notes.append("rpc_primary_pattern_ambiguous_transport_family")
    elif vendor_hi and not rest_hi:
        audited_type = "vendor_sdk_api_client"
        is_primary = True
        conf = "low"
    elif rest_hi:
        audited_type = "rest_or_http_json_api"
        is_primary = not (curr_gql or curr_rpc)
        if curr_gql or curr_rpc:
            is_fp = True
            notes.append("auto_primary_flags_vs_http_heavy_slice")
        conf = "low"
    elif bool(row.get("local_native_tool_signal")) and ctrl_hits > 80:
        audited_type = "local_native"
        is_primary = False
        notes.append("local_native_bulk_control_flow")
    elif not blob:
        audited_type = "unclear"
        is_primary = bool(curr_gql or curr_rpc)
        notes.append("no_readable_evidence_files")

    confirmed_types = frozenset(
        {"graphql", "json_rpc", "grpc_or_protobuf_rpc", "xml_rpc", "generic_rpc"}
    )
    if (curr_gql or curr_rpc) and audited_type in confirmed_types:
        is_fp = False

    summary = (
        f"type={audited_type};blob={len(blob)};g_auto={curr_gql};"
        f"rpc_auto={curr_rpc}"
    )

    return {
        "audited_transport_type": audited_type,
        "audited_is_primary_transport": is_primary,
        "audited_is_false_positive": is_fp,
        "audit_confidence": conf,
        "evidence_files": evid_used,
        "evidence_summary": summary[:950],
        "notes": ";".join(notes)[:500],
    }


def audit_thin_wrapper(
    repo_root: Path, row: dict[str, Any], thin_auto: bool
) -> dict[str, Any]:
    ev_files = [
        x.strip()
        for x in str(row.get("evidence_files") or "").split(";")
        if x.strip()
    ]
    blob, evid_used = _read_evidence_slices(repo_root, ev_files, cap_each=260_000)
    lvl = str(row.get("local_logic_level") or "")
    ctl = len(_CONTROL.findall(blob))

    fp = thin_auto and ctl > 420 and lvl not in {"substantial"}
    audited_thin = thin_auto and not fp

    fn = False
    if (
        not thin_auto
        and bool(row.get("rest_api_backed_likely"))
        and lvl in {"none", "light"}
        and ctl < 120
    ):
        fn = True

    manual = lvl == "substantial" or ctl > 620

    return {
        "audited_thin_wrapper_likely": audited_thin,
        "api_or_sdk_call_pattern": bool(
            (_HTTPISH.search(blob) if blob else None)
            or row.get("vendor_sdk_api_client")
        ),
        "response_return_pattern": bool(
            re.search(rb"return\s+|CallToolResult|TextContent\s*\(", blob, re.I)
            if blob
            else False
        ),
        "local_logic_level_audited": (
            "substantial" if ctl > 620 else ("moderate" if ctl > 300 else lvl or "unknown")
        ),
        "parameter_forwarding_pattern": bool(
            re.search(rb"MCP\b|StructuredContent|arguments", blob, re.I)
            if blob
            else False
        ),
        "audit_confidence": "medium" if len(blob) > 4000 else "low",
        "evidence_files": evid_used,
        "evidence_summary": (
            f"thin_auto={thin_auto};ctl_est={ctl};blob_bytes={len(blob)}"
        )[:950],
        "false_positive": bool(fp),
        "false_negative": bool(fn),
        "needs_manual_review": bool(manual),
    }


def augment_automation_dataset(base_csv: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if base_csv.is_file():
        with open(base_csv, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rows.append(dict(row))

    fieldnames = list(rows[0].keys()) if rows else []
    tmpl = dict.fromkeys(fieldnames or [
        "tool_name", "source_url", "source_type", "package_manager",
        "stars_or_downloads_if_available",
        "input_type", "input_is_openapi", "input_is_rest_api",
        "input_is_fastapi_or_web_app", "input_is_code_repo",
        "intermediate_is_openapi", "intermediate_is_http_routes",
        "intermediate_is_generated_service",
        "output_is_mcp_server", "output_is_mcp_tools",
        "endpoint_to_tool_mapping", "operation_to_tool_mapping",
        "runtime_outbound_http_request", "thin_wrapper_design",
        "direct_domain_object_generation", "evidence_strength",
        "evidence_text_short", "notes",
    ])

    def mk(**kw: Any) -> dict[str, Any]:
        d = tmpl.copy()
        d.update(**kw)
        return d

    extras = [
        mk(
            tool_name="pypi search: mcp openapi proxy",
            source_url="https://pypi.org/search/?q=mcp+openapi",
            source_type="pypi_registry",
            package_manager="pip",
            stars_or_downloads_if_available="n/a",
            input_type="OpenAPI-backed HTTP",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="pypi search aggregates OpenAPI MCP packages",
            notes="aggregator row",
        ),
        mk(
            tool_name="github topics: fastapi+mcp cluster",
            source_url="https://github.com/topics/fastapi+mcp",
            source_type="github_topics",
            package_manager="mixed",
            stars_or_downloads_if_available="n/a",
            input_type="FastAPI-oriented HTTP service",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=True,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="topic cluster tying FastAPI to MCP scaffolding",
            notes="non-pinned multiplicity",
        ),
        mk(
            tool_name="MCP upstream servers/OpenAPI bridging class",
            source_url=(
                "https://github.com/modelcontextprotocol/"
                "servers/tree/main/"
            ),
            source_type="public_github",
            package_manager="npm",
            stars_or_downloads_if_available="n/a",
            input_type="OpenAPI / REST HTTP upstream",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="medium",
            evidence_text_short="Official MCP servers repository hosts HTTP bridge patterns",
            notes="catalog-level entry under modelcontextprotocol org",
        ),
        mk(
            tool_name="npm search: openapi mcp generator cluster",
            source_url="https://www.npmjs.com/search?q=openapi+mcp",
            source_type="npm_registry",
            package_manager="npm",
            stars_or_downloads_if_available="n/a",
            input_type="OpenAPI document",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=False,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="npm keyword search aggregates spec-to-MCP scaffolding",
            notes="heterogeneous forks",
        ),
        mk(
            tool_name="OpenAPI MCP bridge (engineering blog trail)",
            source_url=(
                "https://thoughtworks.medium.com/"
                "extending-ai-capabilities-with-agentic-ai-and-mcp-5d5229d5d52c"
            ),
            source_type="engineering_blog_reference",
            package_manager="n/a",
            stars_or_downloads_if_available="n/a",
            input_type="Existing REST/OpenAPI service",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=False,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="Blog references MCP bridging over REST catalog patterns",
            notes="marketing/docs-tier only",
        ),
        mk(
            tool_name="Postman MCP / OpenAPI interoperability class",
            source_url="https://learning.postman.com/",
            source_type="docs_reference",
            package_manager="n/a",
            stars_or_downloads_if_available="n/a",
            input_type="Postman collections derived from REST/OpenAPI",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=False,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=False,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=False,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="Vendor docs commonly frame OpenAPI-aligned HTTP exports",
            notes="cannot single-package pin",
        ),
        mk(
            tool_name="Azure API Center MCP experiment class",
            source_url=(
                "https://github.com/"
                "search?q=api-center+mcp+openapi&type=repositories"
            ),
            source_type="github_search_reference",
            package_manager="mixed",
            stars_or_downloads_if_available="n/a",
            input_type="Corporate API catalogs / OpenAPI",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="Microsoft org hosts API-catalog MCP bridging discussions",
            notes="scoped as search surface",
        ),
        mk(
            tool_name="Higress MCP adapter references",
            source_url="https://github.com/alibaba/higress",
            source_type="public_github",
            package_manager="go",
            stars_or_downloads_if_available="n/a",
            input_type="Gateway-managed OpenAPI/HTTP backends",
            input_is_openapi=True,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="Gateway projects surface OpenAPI-aligned proxies",
            notes="gateway scope wider than MCP",
        ),
        mk(
            tool_name="Kong API gateway MCP exploratory class",
            source_url=(
                "https://github.com/Kong?q=mcp&type=repositories"
            ),
            source_type="github_org_reference",
            package_manager="mixed",
            stars_or_downloads_if_available="n/a",
            input_type="REST API egress via gateway semantics",
            input_is_openapi=False,
            input_is_rest_api=True,
            input_is_fastapi_or_web_app=False,
            input_is_code_repo=True,
            intermediate_is_openapi=True,
            intermediate_is_http_routes=True,
            intermediate_is_generated_service=True,
            output_is_mcp_server=True,
            output_is_mcp_tools=True,
            endpoint_to_tool_mapping=True,
            operation_to_tool_mapping=True,
            runtime_outbound_http_request=True,
            thin_wrapper_design=True,
            direct_domain_object_generation=False,
            evidence_strength="weak",
            evidence_text_short="Org search aggregates REST-side MCP egress experiments",
            notes="heterogeneous pinning",
        ),
    ]

    seen = {(str(r.get("tool_name")), str(r.get("source_url"))) for r in rows}
    for extra in extras:
        key = (str(extra.get("tool_name")), str(extra.get("source_url")))
        if key not in seen:
            rows.append(extra)
            seen.add(key)

    return rows
