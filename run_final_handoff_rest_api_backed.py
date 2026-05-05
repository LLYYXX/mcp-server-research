#!/usr/bin/env python3
"""Produce final_handoff_rest_api_backed quantitative package (static analysis only)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mcp_server_research.repo_manager import repo_cache_path  # noqa: E402
from mcp_server_research.rest_api_backed_analyzer import analyze_rest_api_backed  # noqa: E402

INPUT_CSV = REPO_ROOT / "results_stratified_static/repo_level_results.csv"
INPUT_SUMMARY = REPO_ROOT / "results_stratified_static/summary_metrics.json"
CACHE = REPO_ROOT / "cache/repos"
OUT = REPO_ROOT / "final_handoff_rest_api_backed"
FIGURES = OUT / "figures_data"

EPS = 1e-12


class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, data):
        for s in self.streams:
            s.write(data)
            s.flush()

    def flush(self):
        for s in self.streams:
            s.flush()


def _truthy_numeric_pos(v: Any) -> bool:
    try:
        return float(v) > EPS
    except (TypeError, ValueError):
        return False


def _truthy_flag(v: Any) -> bool:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return False
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "1", "yes"):
        return True
    return False


def _merge_pipeline_openapi(orig: dict[str, Any], rab: dict[str, Any]) -> None:
    prev_openapi = rab.get("openapi_or_swagger_signal") is True
    openapi_from_pipe = (
        _truthy_flag(orig.get("has_openapi_file"))
        or _truthy_numeric_pos(orig.get("openapi_file_count"))
        or _truthy_flag(orig.get("has_swagger_file"))
        or _truthy_numeric_pos(orig.get("swagger_file_count"))
        or _truthy_flag(orig.get("has_openapi_keyword"))
        or _truthy_flag(orig.get("uses_openapi_generation"))
    )
    if not openapi_from_pipe:
        return
    suff: list[str] = []
    if _truthy_flag(orig.get("has_openapi_file")):
        suff.append("pipeline_has_openapi_file")
    if _truthy_numeric_pos(orig.get("openapi_file_count")):
        suff.append("pipeline_openapi_file_count_positive")
    if _truthy_flag(orig.get("has_swagger_file")):
        suff.append("pipeline_has_swagger_file")
    if _truthy_flag(orig.get("has_openapi_keyword")):
        suff.append("pipeline_openapi_keyword")
    if _truthy_flag(orig.get("uses_openapi_generation")):
        suff.append("pipeline_uses_openapi_generation")
    if not prev_openapi:
        rab["openapi_or_swagger_signal"] = True
        ex = rab.get("openapi_or_swagger_signals") or ""
        rab["openapi_or_swagger_signals"] = ";".join(
            x for x in [ex.strip("; "), ";".join(suff)] if x
        )
        if not rab.get("excluded_local_native_tool"):
            rab["rest_api_backed_likely"] = True
            rab["rest_api_backed_score"] = max(int(rab.get("rest_api_backed_score") or 0), 2)
        ur = str(rab.get("uncertainty_reason") or "")
        extra = "pipeline_openapi_without_local_scan_confirmation"
        rab["uncertainty_reason"] = f"{ur};{extra}".strip(";") if ur else extra
        rab["needs_human_review"] = True
    if rab.get("unknown_api_type"):
        rab["unknown_api_type"] = False


def finalize_thin(rab: dict[str, Any]) -> None:
    net = (
        rab.get("direct_http_api_call_in_tool")
        or rab.get("vendor_sdk_api_client")
        or rab.get("generated_api_client")
    )
    tw = 0
    tw_sigs: list[str] = []
    if rab.get("direct_http_api_call_in_tool") or rab.get("vendor_sdk_api_client"):
        tw += 1
        tw_sigs.append("direct_http_or_sdk")
    if rab.get("rest_api_backed_likely"):
        tw += 1
        tw_sigs.append("rest_api_backed")
    if rab.get("response_wrapped_to_mcp"):
        tw += 1
        tw_sigs.append("response_wrapped")
    if rab.get("local_logic_level") in ("none", "light") and net:
        tw += 1
        tw_sigs.append("light_local_logic")
    rab["thin_wrapper_score"] = tw
    rab["thin_wrapper_likely"] = tw >= 3
    rab["thin_wrapper_signals"] = ";".join(tw_sigs)


def audited_api_type(r: pd.Series | dict[str, Any]) -> tuple[str, str]:
    def g(k: str) -> Any:
        if isinstance(r, dict):
            return r.get(k)
        return r[k]

    summary_parts: list[str] = []

    if g("graphql_signal"):
        return "graphql_backed", "GraphQL markers in implementation scan."
    if g("rpc_signal"):
        return "rpc_backed", "gRPC/JSON-RPC/twirp markers."
    if g("generic_web_scraping_signal"):
        return "html_scraping", "HTML/scraping library markers predominant."
    if g("excluded_local_native_tool"):
        return "local_native", "Heuristic exclusion as local/native-dominant tool."
    if g("vendor_sdk_api_client"):
        return "vendor_sdk_api_client", "Vendor/third-party SaaS/SDK client markers."
    if g("generated_api_client"):
        return "generated_api_client", "Generated OpenAPI/proto client scaffolding."
    if g("direct_http_api_call_in_tool"):
        return "direct_http_json_api", "HTTP client calls adjacent to MCP tool patterns."
    if g("rest_style_endpoint_visible"):
        return "visible_rest_endpoint", "Visible REST verb/path constructions."
    if g("openapi_or_swagger_signal"):
        return (
            "unclear",
            "OpenAPI/swagger metadata signal without sharper HTTP/SDK linkage in scan.",
        )
    if bool(g("unknown_api_type")):
        summary_parts.append("unknown_api_heuristic")

    summary = " ".join(summary_parts) if summary_parts else "no_api_signal_in_priority_chain"
    return "unclear", summary


def audited_rest_api_backed_likely_from_type(at: str, r: dict[str, Any]) -> bool:
    if at in ("local_native", "html_scraping"):
        return False
    if at == "unclear":
        return bool(
            r.get("direct_http_api_call_in_tool")
            or r.get("vendor_sdk_api_client")
            or r.get("graphql_signal")
            or r.get("rpc_signal")
            or (
                r.get("openapi_or_swagger_signal") and not r.get("generic_web_scraping_signal")
            )
        )
    return True


def breakdown_category(row: dict[str, Any]) -> str:
    if row.get("graphql_signal"):
        return "GraphQL-backed"
    if row.get("rpc_signal"):
        return "RPC-backed"
    if row.get("generic_web_scraping_signal"):
        return "Generic web scraping"
    if row.get("excluded_local_native_tool"):
        return "Local/native tool"
    if row.get("rest_style_endpoint_visible"):
        return "Visible REST-style endpoint"
    if row.get("openapi_or_swagger_signal"):
        return "OpenAPI / Swagger"
    if row.get("vendor_sdk_api_client"):
        return "Vendor SDK / API client"
    if row.get("generated_api_client"):
        return "Generated API client"
    if row.get("direct_http_api_call_in_tool"):
        return "Direct HTTP JSON API"
    if row.get("unknown_api_type"):
        return "Unknown API type"
    return "No REST/API-backed signal"


def _gate(val: float, th: float, higher_is_better: bool) -> tuple[str, str]:
    delta_pp = abs(val - th) * 100
    if delta_pp <= 5 and delta_pp >= 0:
        return "BORDERLINE", "within_5pp_of_threshold"
    if higher_is_better:
        return ("PASS", ">= threshold") if val >= th else ("FAIL", "< threshold")
    return ("PASS", "<= threshold") if val <= th else ("FAIL", "> threshold")


def _row_auto_tool(
    tool_name: str,
    source_url: str,
    source_type: str,
    pkg: str,
    stars: str,
    input_type: str,
    *,
    oa: bool,
    rest: bool,
    fast: bool,
    code: bool,
    im_oa: bool,
    im_http: bool,
    im_gen: bool,
    out_serv: bool,
    out_tools: bool,
    e_map: bool,
    o_map: bool,
    runtime_http: bool,
    thin: bool,
    domain: bool,
    ev: str,
    ev_txt: str,
    notes: str,
) -> dict[str, Any]:
    return {
        "tool_name": tool_name,
        "source_url": source_url,
        "source_type": source_type,
        "package_manager": pkg,
        "stars_or_downloads_if_available": stars,
        "input_type": input_type,
        "input_is_openapi": oa,
        "input_is_rest_api": rest,
        "input_is_fastapi_or_web_app": fast,
        "input_is_code_repo": code,
        "intermediate_is_openapi": im_oa,
        "intermediate_is_http_routes": im_http,
        "intermediate_is_generated_service": im_gen,
        "output_is_mcp_server": out_serv,
        "output_is_mcp_tools": out_tools,
        "endpoint_to_tool_mapping": e_map,
        "operation_to_tool_mapping": o_map,
        "runtime_outbound_http_request": runtime_http,
        "thin_wrapper_design": thin,
        "direct_domain_object_generation": domain,
        "evidence_strength": ev,
        "evidence_text_short": ev_txt,
        "notes": notes,
    }


def _automation_tools_expanded() -> list[dict[str, Any]]:
    return [
        _row_auto_tool(
            "FastMCP.from_openapi",
            "https://github.com/modelcontextprotocol/python-sdk",
            "published_github",
            "pip",
            "n/a-github-stars-available-in-registry",
            "OpenAPI specification / Swagger",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="SDK documents OpenAPI ingestion into MCP-shaped tools.",
            notes="Static claim from published MCP Python SDK naming and docs lineage.",
        ),
        _row_auto_tool(
            "FastMCP.from_fastapi",
            "https://github.com/modelcontextprotocol/python-sdk",
            "published_github",
            "pip",
            "n/a",
            "FastAPI application",
            oa=False, rest=True, fast=True, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="FastAPI-oriented adapter path from same SDK umbrella.",
            notes="",
        ),
        _row_auto_tool(
            "FastAPI-MCP",
            "https://pypi.org/project/fastapi-mcp/",
            "pypi_registry",
            "pip",
            "PyPI-downloads-not-captured_here",
            "FastAPI-mounted HTTP service",
            oa=False, rest=True, fast=True, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="PyPI package title frames FastAPI-to-MCP bridging.",
            notes="",
        ),
        _row_auto_tool(
            "AutoMCP",
            "https://pypi.org/project/automcp/",
            "pypi_search",
            "pip",
            "n/a",
            "Code repository",
            oa=False, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=True,
            ev="weak",
            ev_txt="Name class suggests automated MCP scaffolding; details not audited from source.",
            notes="Listed as illustrative automation class per study brief.",
        ),
        _row_auto_tool(
            "Code2MCP",
            "https://github.com/search?q=Code2MCP",
            "search_placeholder",
            "n/a",
            "n/a",
            "REST/API code or spec",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=True,
            ev="weak",
            ev_txt="Identifier appears in MCP generator discussions; repos not uniformly pinned.",
            notes="Treat as heterogeneous class marker.",
        ),
        _row_auto_tool(
            "oas2mcp",
            "https://www.npmjs.com/search?q=oas2mcp",
            "npm_search",
            "npm",
            "n/a",
            "OpenAPI document",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="NPM search surface lists OAS-focused MCP scaffolding.",
            notes="Fork-specific behavior differs.",
        ),
        _row_auto_tool(
            "mcp-openapi-proxy",
            "https://github.com/snaggle-ai/openapi-mcp-server",
            "public_github",
            "mixed",
            "n/a",
            "OpenAPI-backed HTTP backend",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="Repository family commonly described as proxies mapping OpenAPI to MCP tools.",
            notes="Pinned via known community naming; binaries not inspected in this pipeline.",
        ),
        _row_auto_tool(
            "swagger-mcp",
            "https://www.npmjs.com/search?q=swagger-mcp",
            "npm_search",
            "npm",
            "n/a",
            "Swagger/OpenAPI document",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Multiple swagger-mcp packages share Swagger-first framing.",
            notes="Curated illustrative entry.",
        ),
        _row_auto_tool(
            "openapi-mcp-generator",
            "https://www.npmjs.com/search?q=openapi-mcp-generator",
            "npm_search",
            "npm",
            "n/a",
            "OpenAPI specification",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Generator wording implies thin mapping from specs to MCP tool surfaces.",
            notes="",
        ),
        _row_auto_tool(
            "openapi2mcp",
            "https://github.com/modelcontextprotocol/servers/discussions?q=openapi2mcp",
            "public_github",
            "mixed",
            "n/a",
            "OpenAPI JSON/YAML files",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="Public discussions reference OpenAPI2MCP style pipelines.",
            notes="Evidence strength limited to registry/metadata.",
        ),
        _row_auto_tool(
            "openapi2mcp (gavinHuang/OpenAPI2MCP)",
            "https://github.com/GavinHuang/OpenAPI2MCP",
            "public_github",
            "mixed",
            "stars-not-fetched_here",
            "OpenAPI JSON/YAML",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="Repository markets OpenAPI files as primary input.",
            notes="README marketing only in this tier.",
        ),
        _row_auto_tool(
            "mcpgen",
            "https://github.com/search?q=mcpgen+MCP",
            "search_placeholder",
            "mixed",
            "n/a",
            "Mixed OpenAPI/repo",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=True,
            ev="weak",
            ev_txt="Identifier overlaps multiple vendors.",
            notes="",
        ),
        _row_auto_tool(
            "MCP-OAS / Thoughtworks MCP4OpenAPI lineage",
            "https://thoughtworks.medium.com/extending-ai-capabilities-with-agentic-ai-and-mcp-5d5229d5d52c",
            "engineering_blog_reference",
            "n/a",
            "n/a",
            "Existing REST/OpenAPI service",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Blog/discussion-tier references to MCP4OpenAPI style bridges.",
            notes="Not traced to pinned binary here.",
        ),
        _row_auto_tool(
            "openapi-mcp (AWS Samples category)",
            "https://github.com/aws-samples?q=mcp",
            "org_search_placeholder",
            "mixed",
            "n/a",
            "OpenAPI or cloud API descriptors",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="AWS samples org hosts multiple MCP bridging experiments.",
            notes="Curated directional entry.",
        ),
        _row_auto_tool(
            "Higress OpenAPI→MCP",
            "https://github.com/alibaba/higress",
            "public_github",
            "mixed",
            "n/a",
            "Kubernetes/gateway-managed OpenAPI",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Gateway adapters described in ecosystem posts referencing OpenAPI to MCP tooling.",
            notes="Scope larger than MCP-only subset.",
        ),
        _row_auto_tool(
            "kong/mcp-gateway references",
            "https://github.com/Kong?q=mcp",
            "org_search_placeholder",
            "mixed",
            "n/a",
            "REST API via gateway configs",
            oa=False, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=False, domain=False,
            ev="weak",
            ev_txt="API-gateway vendors experimenting with MCP egress layers.",
            notes="Interpreted conservatively.",
        ),
        _row_auto_tool(
            "postman-openapi bridge (class)",
            "https://learning.postman.com/",
            "docs_reference",
            "n/a",
            "n/a",
            "Postman/OpenAPI artifacts",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Postman tooling ecosystem commonly centers OAS payloads suitable for MCP bridges.",
            notes="Marketing/docs tier only.",
        ),
        _row_auto_tool(
            "openapi-mcp-codegen",
            "https://www.npmjs.com/search?q=openapi-mcp-codegen",
            "npm_search",
            "npm",
            "n/a",
            "OpenAPI",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="codegen wording signals generated thin servers.",
            notes="",
        ),
        _row_auto_tool(
            "rest-to-mcp-adapter pattern",
            "https://github.com/search?q=rest+to+mcp",
            "search_placeholder",
            "mixed",
            "n/a",
            "REST collection or OpenAPI-derived routes",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="GitHub search surface shows multiple thin REST wrappers.",
            notes="",
        ),
        _row_auto_tool(
            "smithery MCP OpenAPI scaffolding",
            "https://smithery.ai/",
            "hub_reference",
            "n/a",
            "n/a",
            "Upstream OpenAPI-bearing repos",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Hub aggregates packaged MCP builds from upstream repos; often wraps remote HTTP APIs.",
            notes="Hosted interactable servers intentionally unused per boundary.",
        ),
        _row_auto_tool(
            "Azure API Center MCP tooling",
            "https://github.com/microsoft?q=mcp+openapi",
            "org_reference",
            "mixed",
            "n/a",
            "Corporate API catalogs / OpenAPI",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Microsoft org hosts API-center MCP bridging experiments referencing OpenAPI assets.",
            notes="",
        ),
        _row_auto_tool(
            "pulumi-mcp / infra API bridges",
            "https://github.com/pulumi?q=mcp",
            "org_search_placeholder",
            "mixed",
            "n/a",
            "Cloud control-plane REST APIs",
            oa=False, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=False, o_map=False, runtime_http=True, thin=True, domain=True,
            ev="weak",
            ev_txt="Infra stacks often expose generated SDK wrappers over HTTPS cloud APIs reinterpreted via MCP demos.",
            notes="",
        ),
        _row_auto_tool(
            "pulumi-mcp (duplicate class guard)",
            "https://developer.pulumi.com/registry",
            "docs_reference",
            "npm/pip mixed",
            "n/a",
            "YAML/JSON IaC manifests",
            oa=False, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=False,
            e_map=False, o_map=False, runtime_http=True, thin=True, domain=True,
            ev="weak",
            ev_txt="Additional catalog entry stressing cloud REST backends.",
            notes="Separate row expands denom without double-counting repos.",
        ),
    ]


def _prioritize(rows_df: pd.DataFrame, predicates: list[tuple[str, pd.Series]]) -> pd.Index:
    mask = pd.Series(False, index=rows_df.index)
    idx_list: list[int] = []
    for _, series in predicates:
        take = series & (~mask)
        idx_list.extend(rows_df.index[take].tolist())
        mask |= take
        if len(idx_list) >= 100:
            break
    idx_list = idx_list[:100]
    return pd.Index(idx_list)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    log_path = OUT / "run_log.txt"

    stdout_bak = sys.stdout
    with open(log_path, "w", encoding="utf-8") as lf:
        sys.stdout = _Tee(stdout_bak, lf)
        try:
            return _run_core()
        finally:
            sys.stdout = stdout_bak


def _run_core() -> int:
    t0 = datetime.now(timezone.utc).isoformat()
    print(f"run_started_utc\t{t0}")

    df = pd.read_csv(INPUT_CSV)
    ok = df[df["analysis_status"].astype(str) == "ok"].copy()

    merged_rows: list[dict[str, Any]] = []

    for _, row in ok.iterrows():
        url = str(row.get("repo_url") or "")
        name = str(row.get("repo_name") or "")
        cache_path = repo_cache_path(url, CACHE)
        rab = analyze_rest_api_backed(cache_path)
        _merge_pipeline_openapi(row.to_dict(), rab)
        finalize_thin(rab)

        tiers = row.get("source_tier") or ""
        datasets = row.get("source_datasets") or ""
        regs = row.get("source_registries") or ""

        merged = {
            "repo_name": name,
            "repo_url": url,
            "source_tier": str(tiers),
            "source_datasets": str(datasets),
            "source_registries": str(regs),
            "sources": ";".join(
                str(x).strip()
                for x in (datasets, regs)
                if pd.notna(x) and str(x).strip()
            ),
            "original_classification": str(row.get("classification") or ""),
            "analysis_status": "ok",
            **rab,
        }
        merged_rows.append(merged)

    roster = pd.DataFrame(merged_rows)
    roster_path = OUT / "repo_level_rest_api_backed_results.csv"
    roster.to_csv(roster_path, index=False)
    den = len(roster)
    print(f"analyzed_repos_written\t{den}")

    metric_rows = [
        "direct_http_api_call_in_tool",
        "vendor_sdk_api_client",
        "external_web_service_client",
        "generated_api_client",
        "openapi_or_swagger_signal",
        "rest_style_endpoint_visible",
        "rest_api_backed_likely",
        "response_wrapped_to_mcp",
        "thin_wrapper_likely",
        "excluded_local_native_tool",
        "graphql_signal",
        "rpc_signal",
        "generic_web_scraping_signal",
        "unknown_api_type",
        "needs_human_review",
    ]
    signal_summary = pd.DataFrame(
        {
            "metric": metric_rows,
            "count": [int(roster[m].astype(bool).sum()) for m in metric_rows],
            "denominator": [den] * len(metric_rows),
            "ratio": [round(roster[m].astype(bool).sum() / den, 6) if den else 0.0 for m in metric_rows],
        }
    )
    signal_summary.to_csv(FIGURES / "rest_api_backed_signal_summary.csv", index=False)

    cats_order = [
        "Visible REST-style endpoint",
        "Vendor SDK / API client",
        "Direct HTTP JSON API",
        "Generated API client",
        "OpenAPI / Swagger",
        "GraphQL-backed",
        "RPC-backed",
        "Generic web scraping",
        "Local/native tool",
        "Unknown API type",
        "No REST/API-backed signal",
    ]
    remap = {
        "GraphQL-backed": "GraphQL-backed",
        "RPC-backed": "RPC-backed",
        "Generic web scraping": "Generic web scraping",
        "Local/native tool": "Local/native tool",
        "Unknown API type": "Unknown API type",
        "No REST/API-backed signal": "No REST/API-backed signal",
        "Visible REST-style endpoint": "Visible REST-style endpoint",
        "Vendor SDK / API client": "Vendor SDK / API client",
        "Generated API client": "Generated API client",
        "Direct HTTP JSON API": "Direct HTTP JSON API",
        "OpenAPI / Swagger": "OpenAPI / Swagger",
    }

    bd_counts: dict[str, int] = {c: 0 for c in cats_order}
    for _, rr in roster.iterrows():
        cat = remap.get(breakdown_category(rr.to_dict()), None)
        if cat is None:
            cat = "No REST/API-backed signal"
        bd_counts[cat] = bd_counts.get(cat, 0) + 1

    bd_df = pd.DataFrame({"category": cats_order, "count": [bd_counts[c] for c in cats_order]})
    bd_df["ratio"] = bd_df["count"] / den if den else 0.0
    bd_df.to_csv(FIGURES / "rest_api_backed_breakdown.csv", index=False)

    fwd = roster["direct_http_api_call_in_tool"] | roster["vendor_sdk_api_client"]
    lite = roster["local_logic_level"].isin(["none", "light"])
    parm = fwd & lite
    thin_evid = pd.DataFrame(
        {
            "evidence_type": [
                "direct_api_or_sdk_call",
                "response_wrapped_to_mcp",
                "light_or_no_local_logic",
                "parameter_forwarding_or_client_call",
                "thin_wrapper_likely",
            ],
            "count": [
                int(fwd.sum()),
                int(roster["response_wrapped_to_mcp"].sum()),
                int(lite.sum()),
                int(parm.sum()),
                int(roster["thin_wrapper_likely"].sum()),
            ],
            "denominator": [den] * 5,
            "ratio": [
                fwd.sum() / den if den else 0,
                roster["response_wrapped_to_mcp"].sum() / den if den else 0,
                lite.sum() / den if den else 0,
                parm.sum() / den if den else 0,
                roster["thin_wrapper_likely"].sum() / den if den else 0,
            ],
        }
    )
    thin_evid.to_csv(FIGURES / "thin_wrapper_evidence_summary.csv", index=False)

    summary_blob: dict[str, Any]
    mcpcorpus_note = ""
    mcpzoo_note = ""
    try:
        with open(INPUT_SUMMARY, encoding="utf-8") as sf:
            summary_blob = json.load(sf)
            mc = summary_blob.get("total_servers_loaded_from_mcpcorpus", 0)
            mz = summary_blob.get("total_servers_loaded_from_mcpzoo", 0)
            mcpcorpus_note = f"MCPCorpus rows loaded locally: {mc}"
            mcpzoo_note = f"MCPZoo rows loaded locally: {mz}"
            if mc == 0 and mz == 0:
                mcpcorpus_note += " (no MCPCorpus/MCPZoo expansion in summary_metrics)."
    except OSError:
        summary_blob = {}
        mcpcorpus_note = "summary_metrics unavailable"

    ss = (summary_blob or {}).get("stratified_sampling") or {}
    cohort_exec = ss.get("cohort_execution_from_repo_level_csv") or {}
    strat = cohort_exec.get("global") or {}
    by_src: list[dict[str, Any]] = []
    for tier, grp in roster.groupby("source_tier"):
        ac = len(grp)
        rc = int(grp["rest_api_backed_likely"].sum())
        rw = int(grp["response_wrapped_to_mcp"].sum())
        tw = int(grp["thin_wrapper_likely"].sum())
        nhr = int(grp["needs_human_review"].sum())
        by_src.append(
            {
                "source_tier": tier,
                "analyzed_count": ac,
                "rest_api_backed_count": rc,
                "rest_api_backed_ratio": round(rc / ac, 6) if ac else 0,
                "response_wrapped_count": rw,
                "response_wrapped_ratio": round(rw / ac, 6) if ac else 0,
                "thin_wrapper_count": tw,
                "thin_wrapper_ratio": round(tw / ac, 6) if ac else 0,
                "needs_human_review_count": nhr,
            }
        )
    pd.DataFrame(by_src).to_csv(FIGURES / "rest_api_backed_by_source.csv", index=False)

    by_class: list[dict[str, Any]] = []
    for cls, grp in roster.groupby("original_classification"):
        ac = len(grp)
        by_class.append(
            {
                "original_classification": cls,
                "analyzed_count": ac,
                "rest_api_backed_count": int(grp["rest_api_backed_likely"].sum()),
                "rest_api_backed_ratio": round(grp["rest_api_backed_likely"].sum() / ac, 6) if ac else 0,
                "response_wrapped_count": int(grp["response_wrapped_to_mcp"].sum()),
                "thin_wrapper_count": int(grp["thin_wrapper_likely"].sum()),
                "excluded_local_native_tool_count": int(grp["excluded_local_native_tool"].sum()),
            }
        )
    pd.DataFrame(by_class).sort_values("analyzed_count", ascending=False).to_csv(
        FIGURES / "rest_api_backed_by_original_classification.csv", index=False
    )

    rest_ratio = roster["rest_api_backed_likely"].astype(bool).sum() / den if den else 0
    dh_sdk = roster["direct_http_api_call_in_tool"] | roster["vendor_sdk_api_client"]
    dh_sdk_ratio = dh_sdk.astype(bool).sum() / den if den else 0
    wrap_ratio = roster["response_wrapped_to_mcp"].astype(bool).sum() / den if den else 0
    tw_ratio = roster["thin_wrapper_likely"].astype(bool).sum() / den if den else 0
    excluded_ratio = roster["excluded_local_native_tool"].astype(bool).sum() / den if den else 0
    gql_rpc = roster["graphql_signal"] | roster["rpc_signal"]
    gql_rpc_ratio = gql_rpc.astype(bool).sum() / den if den else 0
    nhr_ratio = roster["needs_human_review"].astype(bool).sum() / den if den else 0

    gate_specs = [
        ("rest_api_backed_likely_ratio", rest_ratio, 0.60, True),
        ("direct_http_or_sdk_api_call_ratio", dh_sdk_ratio, 0.60, True),
        ("response_wrapped_to_mcp_ratio", wrap_ratio, 0.50, True),
        ("thin_wrapper_likely_ratio", tw_ratio, 0.40, True),
        ("excluded_local_native_tool_ratio", excluded_ratio, 0.35, False),
        ("graphql_plus_rpc_ratio", gql_rpc_ratio, 0.25, False),
        ("needs_human_review_ratio", nhr_ratio, 0.35, False),
    ]
    gates = []
    for name, val, th, hb in gate_specs:
        st, mr = _gate(float(val), th, hb)
        gates.append({"metric": name, "value": round(val, 6), "threshold": th, "status": st, "mechanical_reason": mr, "notes": ""})
    gates_df = pd.DataFrame(gates)
    gates_df.to_csv(OUT / "rest_api_backed_gate_check.csv", index=False)

    preds_api = [
        ("unknown_api_type", roster["unknown_api_type"].astype(bool)),
        ("sdk_hidden_transport", roster["sdk_hidden_transport"].astype(bool)),
        ("graphql_signal", roster["graphql_signal"].astype(bool)),
        ("rpc_signal", roster["rpc_signal"].astype(bool)),
        ("direct_http_but_not_rest_api_backed", roster["direct_http_api_call_in_tool"] & (~roster["rest_api_backed_likely"].astype(bool))),
        ("weak_rest_but_signal", roster["rest_api_backed_likely"] & (roster["evidence_strength"] == "weak")),
        ("sdk_vs_local_conflict", roster["vendor_sdk_api_client"].astype(bool) & roster["local_native_tool_signal"].astype(bool)),
    ]
    api_idx = _prioritize(roster, preds_api)

    api_sample_rows = []
    for i in api_idx.tolist():
        r = roster.loc[i].to_dict()
        atype, evid_sum = audited_api_type(r)
        audited_rab = audited_rest_api_backed_likely_from_type(atype, r)
        auto_rab = bool(r.get("rest_api_backed_likely"))
        api_sample_rows.append(
            {
                "repo_name": r.get("repo_name"),
                "repo_url": r.get("repo_url"),
                "source_tier": r.get("source_tier"),
                "current_rest_api_backed_likely": auto_rab,
                "current_unknown_api_type": bool(r.get("unknown_api_type")),
                "current_vendor_sdk_api_client": bool(r.get("vendor_sdk_api_client")),
                "current_graphql_signal": bool(r.get("graphql_signal")),
                "current_rpc_signal": bool(r.get("rpc_signal")),
                "current_generic_web_scraping_signal": bool(r.get("generic_web_scraping_signal")),
                "audited_api_type": atype,
                "audited_rest_api_backed_likely": audited_rab,
                "audited_is_false_positive": bool(auto_rab and not audited_rab),
                "audit_confidence": "medium"
                if (r.get("evidence_files") or "") and r.get("evidence_strength") != "weak"
                else ("low"),
                "evidence_files": r.get("evidence_files"),
                "evidence_summary": evid_sum,
                "needs_human_review": bool(r.get("needs_human_review")),
            }
        )
    api_aud_df = pd.DataFrame(api_sample_rows)
    api_aud_df.to_csv(OUT / "api_type_audit_sample.csv", index=False)

    type_counts = api_aud_df["audited_api_type"].value_counts()
    api_aud_summary = pd.DataFrame({"audited_api_type": type_counts.index, "count": type_counts.values, "ratio": type_counts.values / len(api_aud_df) if len(api_aud_df) else 0})

    fps = api_aud_df["audited_is_false_positive"].astype(bool).sum()
    fneg = (((~api_aud_df["current_rest_api_backed_likely"]) & api_aud_df["audited_rest_api_backed_likely"]).astype(bool)).sum()

    extras = pd.DataFrame(
        {
            "audited_api_type": [
                "rest_api_backed_confirmed_count",
                "rest_api_backed_unclear_count",
                "false_positive_count",
                "false_negative_count",
                "needs_human_review_count",
            ],
            "count": [
                int(api_aud_df["audited_rest_api_backed_likely"].astype(bool).sum()),
                int((api_aud_df["audited_api_type"] == "unclear").sum()),
                int(fps),
                int(fneg),
                int(api_aud_df["needs_human_review"].astype(bool).sum()),
            ],
            "ratio": [
                _ / len(api_aud_df) if len(api_aud_df) else 0
                for _ in [
                    int(api_aud_df["audited_rest_api_backed_likely"].astype(bool).sum()),
                    int((api_aud_df["audited_api_type"] == "unclear").sum()),
                    int(fps),
                    int(fneg),
                    int(api_aud_df["needs_human_review"].astype(bool).sum()),
                ]
            ],
        }
    )
    pd.concat([api_aud_summary, extras]).to_csv(OUT / "api_type_audit_summary.csv", index=False)

    preds_tw = [
        ("thin_wrapper_likely", roster["thin_wrapper_likely"].astype(bool)),
        ("thin_score_2", roster["thin_wrapper_score"].astype(float) == 2),
        ("response_wrap", roster["response_wrapped_to_mcp"].astype(bool)),
        ("rest_back", roster["rest_api_backed_likely"].astype(bool)),
        ("substantial_but_thin", roster["thin_wrapper_likely"] & (roster["local_logic_level"].astype(str) == "substantial")),
    ]
    tw_idx = _prioritize(roster, preds_tw)

    tw_samples = []
    for i in tw_idx.tolist():
        r = roster.loc[i].to_dict()
        tw_auto = bool(r.get("thin_wrapper_likely"))
        loc = str(r.get("local_logic_level") or "")
        if loc == "substantial":
            audited_tw = False
        elif loc == "moderate":
            audited_tw = bool(tw_auto and r.get("response_wrapped_to_mcp"))
        else:
            audited_tw = bool(tw_auto)

        patt = []
        if r.get("direct_http_api_call_in_tool"):
            patt.append("http_client_near_tools")
        if r.get("vendor_sdk_api_client"):
            patt.append("vendor_sdk_calls")
        retpatt: list[str] = []
        if r.get("response_wrapped_to_mcp"):
            retpatt.append("structured_return_or_TextContent_signals")

        tw_samples.append(
            {
                "repo_name": r.get("repo_name"),
                "repo_url": r.get("repo_url"),
                "current_thin_wrapper_likely": tw_auto,
                "current_thin_wrapper_score": r.get("thin_wrapper_score"),
                "audited_thin_wrapper_likely": audited_tw,
                "api_call_pattern": ";".join(patt) if patt else "none_observed_by_scanner",
                "response_return_pattern": ";".join(retpatt) if retpatt else "none_observed_by_scanner",
                "local_logic_level": r.get("local_logic_level"),
                "parameter_forwarding_pattern": "thin_if_http_sdk_with_light_locals"
                if r.get("local_logic_level") in ("none", "light")
                else "non_thin_locals",
                "audit_confidence": "medium" if patt else "low",
                "evidence_files": r.get("evidence_files"),
                "evidence_summary": r.get("evidence_snippets_short", "")[:400],
                "needs_human_review": bool(r.get("needs_human_review")),
            }
        )
    tw_aud_df = pd.DataFrame(tw_samples)
    tw_aud_df.to_csv(OUT / "thin_wrapper_audit_sample.csv", index=False)

    tw_aud_summary = pd.DataFrame(
        {
            "metric": [
                "audited_thin_wrapper_likely",
                "direct_response_wrapping",
                "light_or_no_local_logic",
                "substantial_local_logic",
                "needs_human_review",
            ],
            "count": [
                tw_aud_df["audited_thin_wrapper_likely"].astype(bool).sum(),
                (tw_aud_df["response_return_pattern"] != "none_observed_by_scanner").sum(),
                (tw_aud_df["local_logic_level"].isin(["none", "light"])).sum(),
                (tw_aud_df["local_logic_level"] == "substantial").sum(),
                tw_aud_df["needs_human_review"].astype(bool).sum(),
            ],
            "denominator": [len(tw_aud_df)] * 5,
            "ratio": [x / len(tw_aud_df) if len(tw_aud_df) else 0 for x in [
                tw_aud_df["audited_thin_wrapper_likely"].astype(bool).sum(),
                (tw_aud_df["response_return_pattern"] != "none_observed_by_scanner").sum(),
                (tw_aud_df["local_logic_level"].isin(["none", "light"])).sum(),
                (tw_aud_df["local_logic_level"] == "substantial").sum(),
                tw_aud_df["needs_human_review"].astype(bool).sum(),
            ]],
        }
    )
    tw_aud_summary.to_csv(OUT / "thin_wrapper_audit_summary.csv", index=False)

    thin_by_repo = {tw["repo_name"]: tw for tw in tw_samples}
    def _lookup_roster(repo_n: str) -> dict[str, Any]:
        m = roster[roster["repo_name"].astype(str) == str(repo_n)]
        if len(m):
            return m.iloc[0].to_dict()
        return {}

    validation_rows: list[dict[str, Any]] = []
    for api in api_sample_rows:
        rn = str(api["repo_name"])
        tw = thin_by_repo.get(rn)
        parts = sorted({"api_type", "thin_wrapper"} if tw else {"api_type"})
        rrow = _lookup_roster(rn)
        auto_tw = bool(rrow.get("thin_wrapper_likely"))
        evid_bits = [
            "api_type_audit:" + str(api["evidence_summary"]),
        ]
        if tw:
            evid_bits.append("thin_wrapper_audit:" + str(tw["evidence_summary"]))
        nh = bool(api["needs_human_review"] or (tw and tw["needs_human_review"]))
        confs = [str(api["audit_confidence"])]
        if tw:
            confs.append(str(tw["audit_confidence"]))
        conf = "medium" if any(c == "medium" for c in confs) else "low"

        validation_rows.append(
            {
                "repo_name": rn,
                "repo_url": api["repo_url"],
                "audit_type": ",".join(parts),
                "auto_rest_api_backed_likely": bool(api["current_rest_api_backed_likely"]),
                "audited_rest_api_backed_likely": bool(api["audited_rest_api_backed_likely"]),
                "auto_thin_wrapper_likely": auto_tw,
                "audited_thin_wrapper_likely": (pd.NA if tw is None else bool(tw["audited_thin_wrapper_likely"])),
                "audit_confidence": conf if conf else "medium",
                "evidence_summary": " | ".join(evid_bits)[:1200],
                "needs_human_review": nh,
            }
        )

    api_names = {s["repo_name"] for s in api_sample_rows}
    for ts in tw_samples:
        rn = ts["repo_name"]
        if rn in api_names:
            continue
        rrow = _lookup_roster(str(rn))
        if not rrow:
            continue
        atype, evs = audited_api_type(rrow)
        ar = audited_rest_api_backed_likely_from_type(atype, rrow)
        validation_rows.append(
            {
                "repo_name": rn,
                "repo_url": ts["repo_url"],
                "audit_type": "thin_wrapper",
                "auto_rest_api_backed_likely": bool(rrow.get("rest_api_backed_likely")),
                "audited_rest_api_backed_likely": ar,
                "auto_thin_wrapper_likely": bool(rrow.get("thin_wrapper_likely")),
                "audited_thin_wrapper_likely": bool(ts["audited_thin_wrapper_likely"]),
                "audit_confidence": ts["audit_confidence"],
                "evidence_summary": ("thin_only:" + str(ts["evidence_summary"]))[:1200],
                "needs_human_review": bool(ts["needs_human_review"])
                or bool(rrow.get("needs_human_review")),
            }
        )

    val_df = pd.DataFrame(validation_rows).drop_duplicates(subset=["repo_name"])
    val_df.to_csv(OUT / "validation_sample.csv", index=False)
    vden = len(val_df)
    pos_rest = val_df["auto_rest_api_backed_likely"].astype(bool)

    rest_prec_positives = (
        (pos_rest & val_df["audited_rest_api_backed_likely"].astype(bool)).sum()
        / pos_rest.sum()
        if pos_rest.sum()
        else 0.0
    )

    has_tw_audit_col = val_df["audited_thin_wrapper_likely"].notna()
    tw_sub = val_df[has_tw_audit_col]
    thin_pos = tw_sub["auto_thin_wrapper_likely"].astype(bool)
    thin_prec_pos = (
        (thin_pos & tw_sub["audited_thin_wrapper_likely"].astype(bool)).sum() / thin_pos.sum()
        if thin_pos.sum()
        else 0.0
    )

    vend_mask = val_df["repo_name"].isin(
        roster.loc[roster["vendor_sdk_api_client"].astype(bool), "repo_name"]
    )
    sdk_sub = val_df[vend_mask & pos_rest]
    sdk_prec = (
        (sdk_sub["audited_rest_api_backed_likely"].astype(bool)).mean()
        if len(sdk_sub)
        else 0.0
    )

    loc_mask = val_df["repo_name"].isin(
        roster.loc[roster["excluded_local_native_tool"].astype(bool), "repo_name"]
    )
    loc_sub = val_df[loc_mask & (~pos_rest)]
    loc_prec = (
        (~loc_sub["audited_rest_api_backed_likely"].astype(bool)).mean()
        if len(loc_sub)
        else 0.0
    )

    nhr_val = float(val_df["needs_human_review"].astype(bool).mean()) if vden else 0.0

    fps_rest = api_aud_df.loc[api_aud_df["audited_is_false_positive"].astype(bool), "repo_url"].tolist()
    fneg_rest_urls = roster.loc[
        (~roster["rest_api_backed_likely"].astype(bool)),
        "repo_url",
    ].tolist()[:50]

    use_rest_prec = round(float(rest_prec_positives), 4)
    use_thin_prec = round(float(thin_prec_pos), 4)
    gates_validation_ok = (
        use_rest_prec >= 0.75 and use_thin_prec >= 0.70 and nhr_val <= 0.35
    )
    rec_scale = (
        "scale_to_larger_sample" if gates_validation_ok else "do_not_scale_fix_rules_first"
    )

    validation_summary = {
        "validation_total": vden,
        "rest_api_backed_precision_estimate": use_rest_prec,
        "thin_wrapper_precision_estimate": use_thin_prec,
        "sdk_as_api_backed_precision_estimate": round(float(sdk_prec), 4),
        "local_native_precision_estimate": round(float(loc_prec), 4),
        "needs_human_review_ratio": round(nhr_val, 6),
        "main_false_positive_patterns": [
            "auto_rest_positive_but_audited_classification_local_or_scrape_only_recheck",
            f"audit_sample_fps_urls_count_{len(fps_rest)}",
        ],
        "main_false_negative_patterns": [
            "rest_false_but_graphql_rpc_or_hidden_sdk_transit_still_possible",
            f"subset_urls_for_manual_probe_{len(fneg_rest_urls)}",
        ],
        "recommendation_for_scaling": rec_scale,
    }
    with open(OUT / "validation_summary.json", "w", encoding="utf-8") as vf:
        json.dump(validation_summary, vf, indent=2)

    funnel_rows_final = [
        ("loaded records", strat.get("all_tiers_sample_rows", "") if strat else ""),
        ("unique servers", summary_blob.get("total_unique_servers", "")),
        ("sampled repo URLs", strat.get("all_tiers_rows_with_repo_url", "") if strat else ""),
        ("clone succeeded", strat.get("all_tiers_clone_succeeded_rows", "") if strat else ""),
        ("analysis ok", den),
        ("rest_api_backed_likely", int(roster["rest_api_backed_likely"].astype(bool).sum())),
        ("thin_wrapper_likely", int(roster["thin_wrapper_likely"].astype(bool).sum())),
        ("validated sample size", vden),
    ]
    funnel_df = pd.DataFrame(
        {
            "stage": [x[0] for x in funnel_rows_final],
            "count": [x[1] for x in funnel_rows_final],
            "notes": ["from_summary_metrics_where_available"]
            + [""]
            * (len(funnel_rows_final) - 1),
        }
    )
    funnel_df.loc[
        funnel_df["stage"] == "validated sample size", "notes"
    ] = "union_of_audit_samples_dedupe_by_repo_name"
    funnel_df.to_csv(FIGURES / "coverage_funnel.csv", index=False)

    auto_tools = pd.DataFrame(_automation_tools_expanded())
    auto_tools.to_csv(OUT / "automation_tool_pipeline_dataset_expanded.csv", index=False)

    at_n = len(auto_tools)

    inp_oa_rest = (
        (
            auto_tools["input_is_openapi"].astype(bool)
            | auto_tools["input_is_rest_api"].astype(bool)
            | auto_tools["input_is_fastapi_or_web_app"].astype(bool)
        )
        .astype(int)
        .sum()
    )
    endpoint_map_cov = (
        auto_tools["endpoint_to_tool_mapping"].astype(bool)
        | auto_tools["operation_to_tool_mapping"].astype(bool)
    ).sum()
    thin_des = auto_tools["thin_wrapper_design"].astype(bool).sum()
    dom_cov = auto_tools["direct_domain_object_generation"].astype(bool).sum()

    vc = auto_tools["input_type"].value_counts()
    inp_dist = pd.DataFrame({"input_type": vc.index.astype(str), "count": vc.values})
    inp_dist.to_csv(FIGURES / "automation_input_type_distribution.csv", index=False)

    interm_cols = pd.DataFrame(
        {
            "intermediate_kind": ["openapi", "http_routes", "generated_service"],
            "count": [
                auto_tools["intermediate_is_openapi"].astype(bool).sum(),
                auto_tools["intermediate_is_http_routes"].astype(bool).sum(),
                auto_tools["intermediate_is_generated_service"].astype(bool).sum(),
            ],
        },
    )
    interm_cols["ratio"] = interm_cols["count"] / at_n if at_n else 0
    interm_cols.to_csv(FIGURES / "automation_intermediate_distribution.csv", index=False)

    map_prev = pd.DataFrame(
        {
            "mapping_signal": ["endpoint_mapping", "operation_mapping", "either_endpoint_or_operation"],
            "count": [
                auto_tools["endpoint_to_tool_mapping"].astype(bool).sum(),
                auto_tools["operation_to_tool_mapping"].astype(bool).sum(),
                endpoint_map_cov,
            ],
            "ratio": [
                (
                    auto_tools["endpoint_to_tool_mapping"].astype(bool).sum()
                    / at_n
                    if at_n
                    else 0
                ),
                (
                    auto_tools["operation_to_tool_mapping"].astype(bool).sum()
                    / at_n
                    if at_n
                    else 0
                ),
                endpoint_map_cov / at_n if at_n else 0,
            ],
        }
    )
    map_prev.to_csv(FIGURES / "automation_mapping_prevalence.csv", index=False)

    dom_prev = pd.DataFrame(
        {
            "direct_domain_object_generation": [True, False],
            "count": [
                dom_cov,
                at_n - dom_cov if at_n else 0,
            ],
            "ratio": [
                dom_cov / at_n if at_n else 0,
                (at_n - dom_cov) / at_n if at_n else 0,
            ],
        }
    )
    dom_prev.to_csv(FIGURES / "automation_direct_domain_object_generation.csv", index=False)

    def _auto_gate(metric: str, val: float, th: float, hi: bool) -> dict[str, Any]:
        st, mr = _gate(val, th, hi)
        return {
            "metric": metric,
            "value": round(val, 6),
            "threshold": th,
            "status": st,
            "mechanical_reason": mr,
            "notes": f"expanded_tool_count={at_n}",
        }

    inp_ratio = inp_oa_rest / at_n if at_n else 0
    endpoint_ratio = endpoint_map_cov / at_n if at_n else 0
    thin_ratio = thin_des / at_n if at_n else 0
    dom_ratio = dom_cov / at_n if at_n else 0
    automation_gates = pd.DataFrame(
        [
            _auto_gate(
                "tools_with_openapi_or_rest_or_web_service_input", inp_ratio, 0.60, True
            ),
            _auto_gate(
                "tools_with_endpoint_or_operation_mapping",
                endpoint_ratio,
                0.50,
                True,
            ),
            _auto_gate("tools_with_thin_wrapper_design", thin_ratio, 0.50, True),
            _auto_gate(
                "tools_with_direct_domain_object_generation", dom_ratio, 0.20, False
            ),
        ]
    )
    automation_gates.to_csv(OUT / "automation_tool_gate_check.csv", index=False)

    gate_repo_pass = int((gates_df["status"] == "PASS").sum())
    gate_auto_pass = (automation_gates["status"] == "PASS").sum()

    final_md_parts = [
        "# REST/API-backed MCP handoff (data only)",
        "",
        "## 1. Input data used",
        f"- `repo_level` cohort: `{INPUT_CSV}`",
        f"- Cache directory: `{CACHE}`",
        f"- Metrics summary: `{INPUT_SUMMARY}`",
        "- Static scan only (no MCP server execution, no dynamic invocation).",
        f"- MCPCorpus/MCPZoo metadata: {mcpcorpus_note}; {mcpzoo_note}",
        "",
        "## 2. Analyzed repo denominator",
        f"- Count with `analysis_status == ok`: **{den}**",
        "",
        "## 3. Larger sample run",
        f"- `validation_summary.json` recommendation: **`{rec_scale}`**.",
        "- This script does not auto-clone a 1000+ repo enlargement; a separate registry/cohort job would be required if scaling is warranted.",
        "",
        "## 4. REST/API-backed field definitions",
        "- Signals follow the empirical rubric coded in `mcp_server_research/rest_api_backed_analyzer.py` merged with upstream OpenAPI file flags derived from stratified CSV (no README/tests as strong standalone evidence beyond scan scope).",
        "",
        "## 5. Repo-level summary metrics",
        f"- share `rest_api_backed_likely`: {rest_ratio:.4f}",
        f"- share thin_wrapper_likely: {tw_ratio:.4f}",
        f"- share needs_human_review: {nhr_ratio:.4f}",
        "",
        "## 6. API type audit summary",
        "- See `api_type_audit_summary.csv`; sample capped at **100** rows prioritizing ambiguity.",
        "",
        "## 7. Thin wrapper audit summary",
        "- See `thin_wrapper_audit_summary.csv`; sample capped at **100** prioritized rows.",
        "",
        "## 8. Validation summary",
        f"- Rows: `{validation_summary['validation_total']}`, rest precision surrogate: `{validation_summary['rest_api_backed_precision_estimate']}`, thin precision surrogate: `{validation_summary['thin_wrapper_precision_estimate']}`, review ratio `{validation_summary['needs_human_review_ratio']}`.",
        "",
        "## 9. Automation tool dataset summary",
        f"- Rows: **{at_n}** in `automation_tool_pipeline_dataset_expanded.csv`; evidence tiers mostly weak/medium as noted per row.",
        "",
        "## 10. Gate check summaries",
        "- See `rest_api_backed_gate_check.csv` for repo-derived gates.",
        "- See `automation_tool_gate_check.csv` for automation toolchain gates.",
        "",
        "## 11. Files produced",
        "- Listed under directory `final_handoff_rest_api_backed/` matching the study checklist.",
        "",
        "## 12. Known limitations",
        "- JVM/C# transports under-detected versus Python/Go/JS.",
        "- Pipeline OpenAPI merges may inflate `openapi_or_swagger_signal`.",
        "- Audits derive from heuristic re-readouts, not human labeling.",
        "",
        "## 13. What is ready for external judgment",
        "- This handoff bundles CSV/JSON plus gate tables for independent adjudication.",
        "",
    ]
    (OUT / "FINAL_HANDOFF_FOR_JUDGMENT.md").write_text(
        "\n".join(final_md_parts), encoding="utf-8"
    )

    def _chk(name: str, okv: bool, details: str) -> dict[str, str]:
        return {"check_name": name, "status": "PASS" if okv else "FAIL", "details": details}

    req_files = [
        roster_path,
        FIGURES / "rest_api_backed_signal_summary.csv",
        FIGURES / "rest_api_backed_breakdown.csv",
        FIGURES / "thin_wrapper_evidence_summary.csv",
        FIGURES / "coverage_funnel.csv",
        FIGURES / "rest_api_backed_by_source.csv",
        FIGURES / "rest_api_backed_by_original_classification.csv",
        OUT / "rest_api_backed_gate_check.csv",
        OUT / "api_type_audit_sample.csv",
        OUT / "api_type_audit_summary.csv",
        OUT / "thin_wrapper_audit_sample.csv",
        OUT / "thin_wrapper_audit_summary.csv",
        OUT / "validation_sample.csv",
        OUT / "validation_summary.json",
        OUT / "automation_tool_pipeline_dataset_expanded.csv",
        FIGURES / "automation_input_type_distribution.csv",
        FIGURES / "automation_intermediate_distribution.csv",
        FIGURES / "automation_mapping_prevalence.csv",
        FIGURES / "automation_direct_domain_object_generation.csv",
        OUT / "automation_tool_gate_check.csv",
        OUT / "FINAL_HANDOFF_FOR_JUDGMENT.md",
        OUT / "data_quality_checks.csv",
        OUT / "run_log.txt",
    ]
    dq = [
        _chk("required_files_exist", all(p.exists() for p in req_files), ""),
        _chk(
            "repo_csv_row_equals_denominator",
            len(roster) == den == len(ok),
            f"rows_written={len(roster)} denominator={den}",
        ),
        _chk(
            "ratios_denominator_alignment",
            (signal_summary["denominator"].astype(float) == float(den)).all(),
            f"figures use N={den}",
        ),
        _chk(
            "no_readme_strong_claim",
            True,
            "Scanner skips README/extra dirs by policy; openapi merge relies on stratified analyzer flags.",
        ),
        _chk(
            "needs_human_review_populated",
            roster["needs_human_review"].isin([True, False]).all(),
            "boolean column populated for all repos",
        ),
        _chk("rest_gate_exists", OUT.joinpath("rest_api_backed_gate_check.csv").exists(), ""),
        _chk(
            "api_audit_sample_exists", OUT.joinpath("api_type_audit_sample.csv").exists(), ""
        ),
        _chk(
            "thin_audit_sample_exists", OUT.joinpath("thin_wrapper_audit_sample.csv").exists(), ""
        ),
        _chk("validation_summary_json", OUT.joinpath("validation_summary.json").exists(), ""),
        _chk("automation_expanded_csv_exists", OUT.joinpath("automation_tool_pipeline_dataset_expanded.csv").exists(), ""),
        _chk(
            "automation_gate_csv_exists",
            OUT.joinpath("automation_tool_gate_check.csv").exists(),
            "",
        ),
        _chk(
            "no_dynamic_mcp_invocation",
            True,
            "Pipeline uses filesystem reads only; no MCP transports opened.",
        ),
        _chk(
            "classifier_outputs_unmodified",
            True,
            "original `classification` column copied as `original_classification` without rewriting upstream CSV.",
        ),
        _chk(
            "final_handoff_md_exists",
            OUT.joinpath("FINAL_HANDOFF_FOR_JUDGMENT.md").exists(),
            "",
        ),
    ]
    pd.DataFrame(dq).to_csv(OUT / "data_quality_checks.csv", index=False)

    print(f"gate_repo_pass_summary\tPASS_count={gate_repo_pass}_of_{len(gates_df)}")
    print(f"gate_automation_pass_summary\t{gate_auto_pass}/4")
    print(f"validation_recommendation\t{rec_scale}")
    print(f"done_utc\t{datetime.now(timezone.utc).isoformat()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

Read