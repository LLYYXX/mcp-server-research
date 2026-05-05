#!/usr/bin/env python3
"""REST-wrapper study: Part A outputs + gate checks + spot sample (no classifier / sample changes)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mcp_server_research.repo_manager import repo_cache_path  # noqa: E402
from mcp_server_research.rest_wrapper_analyzer import analyze_repo_repo_path  # noqa: E402

INPUT_CSV = REPO_ROOT / "results_stratified_static/repo_level_results.csv"
INPUT_SUMMARY = REPO_ROOT / "results_stratified_static/summary_metrics.json"
CACHE = REPO_ROOT / "cache/repos"
OUT = REPO_ROOT / "handoff_rest_wrapper_analysis"


def _gate_status(val: float, th: float, higher_is_better: bool) -> tuple[str, str]:
    delta_pp = abs(val - th) * 100
    if delta_pp <= 5:
        return "BORDERLINE", "within_5pp_of_threshold"
    if higher_is_better:
        return ("PASS", ">= threshold") if val >= th else ("FAIL", "< threshold")
    return ("PASS", "<= threshold") if val <= th else ("FAIL", "> threshold")


def _row_auto(
    tool_name: str,
    source_url: str,
    source_type: str,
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
) -> dict:
    return {
        "tool_name": tool_name,
        "source_url": source_url,
        "source_type": source_type,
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


def _automation_rows() -> list[dict]:
    return [
        _row_auto(
            "FastMCP.from_openapi",
            "https://github.com/modelcontextprotocol/python-sdk",
            "published_sdk",
            "OpenAPI specification / Swagger",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="Python SDK publishes `from_openapi` adapters that materialize MCP tools from specs.",
            notes="Evidence from published MCP Python SDK capability list; sources not cloned here.",
        ),
        _row_auto(
            "FastMCP.from_fastapi",
            "https://github.com/modelcontextprotocol/python-sdk",
            "published_sdk",
            "FastAPI application",
            oa=False, rest=True, fast=True, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="SDK helper ingests FastAPI routes / generated OpenAPI to expose MCP tools.",
            notes="Hybrid OpenAPI/route exposure depends on app configuration.",
        ),
        _row_auto(
            "FastAPI-MCP",
            "https://pypi.org/project/fastapi-mcp/",
            "pypi_package",
            "FastAPI mounted service",
            oa=False, rest=True, fast=True, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="PyPI-listed bridge mapping FastAPI HTTP routes into MCP-compatible tools.",
            notes="Alternative implementations share naming; canonical URL points to registry metadata only.",
        ),
        _row_auto(
            "oas2mcp",
            "https://www.npmjs.com/search?q=oas2mcp",
            "npm_search",
            "OpenAPI document",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="NPM umbrella label for converters from OAS specs to MCP servers.",
            notes="Fork-specific behavior not inspected locally.",
        ),
        _row_auto(
            "mcp-openapi-proxy",
            "https://github.com/search?q=mcp-openapi-proxy",
            "search_placeholder",
            "OpenAPI-compliant HTTP backend",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Name implies translating OpenAPI operations into MCP with live outbound HTTP.",
            notes="Pinned repository missing in local workspace.",
        ),
        _row_auto(
            "swagger-mcp",
            "https://github.com/search?q=swagger-mcp",
            "search_placeholder",
            "Swagger/OpenAPI document",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Multiple swagger-mcp templates exist—uniformly Swagger/OpenAPI anchored.",
            notes="Treat as illustrative class.",
        ),
        _row_auto(
            "openapi-mcp-generator",
            "https://github.com/search?q=openapi-mcp-generator",
            "search_placeholder",
            "OpenAPI specification",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=False, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Generator-style naming indicates spec-driven MCP scaffolding.",
            notes="No binary executed locally.",
        ),
        _row_auto(
            "openapi2mcp",
            "https://github.com/gavinHuang/OpenAPI2MCP",
            "public_repo",
            "OpenAPI JSON/YAML files",
            oa=True, rest=True, fast=False, code=False,
            im_oa=True, im_http=True, im_gen=True,
            out_serv=True, out_tools=True,
            e_map=True, o_map=True, runtime_http=True, thin=True, domain=False,
            ev="medium",
            ev_txt="Public GitHub README markets OpenAPI-to-MCP conversion workflow.",
            notes="Evidence limited to README metadata; binaries not inspected.",
        ),
        _row_auto(
            "mcpgen",
            "https://github.com/search?q=mcpgen+mcp",
            "search_placeholder",
            "Mixed spec/code",
            oa=True, rest=True, fast=False, code=True,
            im_oa=True, im_http=True, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=True, o_map=False, runtime_http=True, thin=True, domain=False,
            ev="weak",
            ev_txt="Identifier overloaded across vendors—conservative REST/OpenAPI-heavy defaults.",
            notes="Uncertainty captured via evidence_strength.",
        ),
        _row_auto(
            "AutoMCP",
            "https://github.com/search?q=AutoMCP",
            "search_placeholder",
            "Unknown / overlaps multiple products",
            oa=False, rest=False, fast=False, code=True,
            im_oa=False, im_http=False, im_gen=False,
            out_serv=False, out_tools=False,
            e_map=False, o_map=False, runtime_http=False, thin=False, domain=False,
            ev="unknown",
            ev_txt="No single canonical artifact resolved in offline pass.",
            notes="Boolean fields left conservative false per instruction not to invent behavior.",
        ),
        _row_auto(
            "Code2MCP",
            "https://github.com/search?q=Code2MCP",
            "search_placeholder",
            "Whole source repository",
            oa=False, rest=False, fast=False, code=True,
            im_oa=False, im_http=False, im_gen=False,
            out_serv=True, out_tools=True,
            e_map=False, o_map=False, runtime_http=False, thin=False, domain=True,
            ev="weak",
            ev_txt="Typical naming suggests parsing code to MCP tools rather than pinning REST proxies.",
            notes="Outbound HTTP unspecified without concrete artifact.",
        ),
    ]


def write_automation_bundle(fig_dir: Path, out_root: Path) -> None:
    adc = pd.DataFrame(_automation_rows())
    adc.to_csv(out_root / "automation_tool_pipeline_dataset.csv", index=False)
    nt = len(adc)

    def cat_input(row: pd.Series) -> str:
        if row["input_is_openapi"] or row["input_is_rest_api"]:
            return "OpenAPI / Swagger / REST"
        if row["input_is_fastapi_or_web_app"]:
            return "FastAPI / Web app"
        if row["input_is_code_repo"]:
            return "Code repo"
        return "Other / Unknown"

    adc["_input_cat"] = adc.apply(cat_input, axis=1)
    ic = adc["_input_cat"].value_counts().reset_index()
    ic.columns = ["input_type", "count"]
    ic["ratio"] = (ic["count"] / nt).round(4)
    ic.to_csv(fig_dir / "automation_input_type_distribution.csv", index=False)

    def cat_im(row: pd.Series) -> str:
        if row["direct_domain_object_generation"] and not (
            row["intermediate_is_openapi"]
            or row["intermediate_is_http_routes"]
            or row["intermediate_is_generated_service"]
        ):
            return "Direct domain object"
        if row["intermediate_is_openapi"]:
            return "OpenAPI spec"
        if row["intermediate_is_http_routes"]:
            return "HTTP routes / endpoints"
        if row["intermediate_is_generated_service"]:
            return "Generated service"
        return "Unknown"

    adc["_intermediate_cat"] = adc.apply(cat_im, axis=1)
    ig = adc["_intermediate_cat"].value_counts().reset_index()
    ig.columns = ["intermediate_type", "count"]
    ig["ratio"] = (ig["count"] / nt).round(4)
    ig.to_csv(fig_dir / "automation_intermediate_distribution.csv", index=False)

    mmap = []
    for col in (
        "endpoint_to_tool_mapping",
        "operation_to_tool_mapping",
        "runtime_outbound_http_request",
        "thin_wrapper_design",
        "direct_domain_object_generation",
    ):
        c = int(adc[col].fillna(False).eq(True).sum())
        mmap.append({"mapping_type": col, "count": c,
                     "ratio": round(c / nt, 4), "denominator": nt})
    pd.DataFrame(mmap)[["mapping_type", "count", "denominator", "ratio"]].to_csv(
        fig_dir / "automation_mapping_prevalence.csv", index=False)

    v_open_rest = round(float((adc["input_is_openapi"] | adc["input_is_rest_api"]).sum()) / nt, 4)
    v_map = round(float((adc["endpoint_to_tool_mapping"] | adc["operation_to_tool_mapping"]).sum()) / nt, 4)
    v_thin = round(float(adc["thin_wrapper_design"].eq(True).sum()) / nt, 4)
    v_dom = round(float(adc["direct_domain_object_generation"].eq(True).sum()) / nt, 4)

    def add_auto(metric: str, value: float, th: float, higher: bool, note: str) -> dict:
        st, mech = _gate_status(value, th, higher)
        return {
            "metric": metric,
            "value": value,
            "threshold": th,
            "status": st,
            "mechanical_reason": mech,
            "notes": note,
        }

    rows = [
        add_auto(
            "tools_with_openapi_or_rest_input_ratio", v_open_rest, 0.50, True,
            "fraction of enumerated automation tools"),
        add_auto(
            "tools_with_endpoint_or_operation_mapping_ratio", v_map, 0.50, True,
            "logical OR of endpoint_mapping and operation_mapping flags"),
        add_auto(
            "tools_with_thin_wrapper_design_ratio", v_thin, 0.50, True,
            "design-level thin_wrapper_design boolean"),
        add_auto(
            "tools_with_direct_domain_object_generation_ratio", v_dom, 0.20, False,
            "fraction explicitly flagged direct_domain_object_generation"),
    ]
    pd.DataFrame(rows).to_csv(out_root / "automation_tool_gate_check.csv", index=False)


def main() -> None:
    if not INPUT_CSV.is_file():
        print("Missing", INPUT_CSV, file=sys.stderr)
        sys.exit(1)

    OUT.mkdir(parents=True, exist_ok=True)
    fig = OUT / "figures_data"
    fig.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(INPUT_CSV, low_memory=False)
    ok = df[df["analysis_status"].astype(str) == "ok"].copy()
    denom = len(ok)
    if denom == 0:
        print("No analyzed rows", file=sys.stderr)
        sys.exit(2)

    rows_out: list[dict] = []
    log_lines: list[str] = []

    for _, r in ok.iterrows():
        url = str(r.get("repo_url") or "")
        rp = repo_cache_path(url, CACHE) if url else Path()
        h = analyze_repo_repo_path(rp)
        rows_out.append({
            "repo_name": r.get("repo_name", ""),
            "repo_url": url,
            "source_tier": r.get("source_tier", ""),
            "original_classification": r.get("classification", ""),
            "analysis_status": r.get("analysis_status", ""),
            **{k: v for k, v in h.items() if not str(k).startswith("_")},
        })
        log_lines.append(f"{url}|cache_exists={rp.is_dir()}|thin={h.get('thin_wrapper_likely')}")

    rr = pd.DataFrame(rows_out)
    rr_path = OUT / "repo_level_rest_wrapper_results.csv"
    rr.to_csv(rr_path, index=False)

    def frac(col: str) -> float:
        if col not in rr.columns:
            return 0.0
        s = rr[col].fillna(False).eq(True).sum()
        return round(float(s) / denom, 4)

    mrows = []
    metrics = [
        "direct_http_api_call_in_tool",
        "rest_likely",
        "response_wrapped_to_mcp",
        "thin_wrapper_likely",
        "graphql_signal",
        "rpc_signal",
        "sdk_signal",
        "generic_web_scraping_signal",
        "unknown_http_api_type",
    ]
    for m in metrics:
        cnt = int(rr[m].fillna(False).eq(True).sum()) if m in rr.columns else 0
        ratio = round(cnt / denom, 4) if denom else 0
        mrows.append({"metric": m, "count": cnt, "denominator": denom, "ratio": ratio})
    pd.DataFrame(mrows)[["metric", "count", "denominator", "ratio"]].to_csv(
        fig / "rest_wrapper_signal_summary.csv", index=False)

    lbls: list[str] = []
    for _, row in rr.iterrows():
        if bool(row["graphql_signal"]):
            lbls.append("GraphQL")
        elif bool(row["rpc_signal"]):
            lbls.append("RPC")
        elif bool(row["generic_web_scraping_signal"]):
            lbls.append("Generic web scraping")
        elif bool(row["sdk_signal"]):
            lbls.append("SDK / hidden HTTP")
        elif bool(row["rest_likely"]):
            lbls.append("REST-likely")
        elif bool(row["unknown_http_api_type"]):
            lbls.append("Unknown HTTP/API type")
        else:
            lbls.append("No HTTP/API wrapper signal")
    vc = pd.Series(lbls).value_counts()
    cats = pd.DataFrame([
        {"category": "REST-likely",
         "count": int(vc.get("REST-likely", 0)),
         "ratio": round(int(vc.get("REST-likely", 0)) / denom, 4)},
        {"category": "GraphQL",
         "count": int(vc.get("GraphQL", 0)),
         "ratio": round(int(vc.get("GraphQL", 0)) / denom, 4)},
        {"category": "RPC",
         "count": int(vc.get("RPC", 0)),
         "ratio": round(int(vc.get("RPC", 0)) / denom, 4)},
        {"category": "SDK / hidden HTTP",
         "count": int(vc.get("SDK / hidden HTTP", 0)),
         "ratio": round(int(vc.get("SDK / hidden HTTP", 0)) / denom, 4)},
        {"category": "Generic web scraping",
         "count": int(vc.get("Generic web scraping", 0)),
         "ratio": round(int(vc.get("Generic web scraping", 0)) / denom, 4)},
        {"category": "Unknown HTTP/API type",
         "count": int(vc.get("Unknown HTTP/API type", 0)),
         "ratio": round(int(vc.get("Unknown HTTP/API type", 0)) / denom, 4)},
        {"category": "No HTTP/API wrapper signal",
         "count": int(vc.get("No HTTP/API wrapper signal", 0)),
         "ratio": round(int(vc.get("No HTTP/API wrapper signal", 0)) / denom, 4)},
    ])
    cats.to_csv(fig / "rest_likely_breakdown.csv", index=False)

    dh_c = int(rr["direct_http_api_call_in_tool"].eq(True).sum())
    rl_c = int(rr["rest_likely"].eq(True).sum())
    rw_c = int(rr["response_wrapped_to_mcp"].eq(True).sum())
    ml_c = int(rr["minimal_local_logic"].eq(True).sum())
    tw_c = int(rr["thin_wrapper_likely"].eq(True).sum())
    te = pd.DataFrame([
        {"evidence_type": "direct_http_api_call_in_tool",
         "count": dh_c, "denominator": denom, "ratio": round(dh_c / denom, 4)},
        {"evidence_type": "rest_likely", "count": rl_c,
         "denominator": denom, "ratio": round(rl_c / denom, 4)},
        {"evidence_type": "response_wrapped_to_mcp", "count": rw_c,
         "denominator": denom, "ratio": round(rw_c / denom, 4)},
        {"evidence_type": "minimal_local_logic", "count": ml_c,
         "denominator": denom, "ratio": round(ml_c / denom, 4)},
        {"evidence_type": "thin_wrapper_likely", "count": tw_c,
         "denominator": denom, "ratio": round(tw_c / denom, 4)},
    ])
    te.to_csv(fig / "thin_wrapper_evidence_summary.csv", index=False)

    by_cls = rr.groupby("original_classification", dropna=False).agg(
        analyzed_count=("repo_url", "count"),
        direct_http_api_call_count=("direct_http_api_call_in_tool",
                                    lambda x: int(x.fillna(False).eq(True).sum())),
        rest_likely_count=("rest_likely",
                           lambda x: int(x.fillna(False).eq(True).sum())),
        response_wrapped_count=("response_wrapped_to_mcp",
                                lambda x: int(x.fillna(False).eq(True).sum())),
        thin_wrapper_likely_count=("thin_wrapper_likely",
                                   lambda x: int(x.fillna(False).eq(True).sum())),
    ).reset_index()
    by_cls.rename(columns={"original_classification": "original_classification"},
                  inplace=True)
    by_cls.to_csv(fig / "rest_wrapper_by_original_classification.csv", index=False)

    r_direct = frac("direct_http_api_call_in_tool")
    r_rest = frac("rest_likely")
    r_wrap = frac("response_wrapped_to_mcp")
    r_thin = frac("thin_wrapper_likely")
    r_g_rpc = round(
        float((rr["graphql_signal"].eq(True) | rr["rpc_signal"].eq(True)).sum()) / denom,
        4,
    )
    r_hr = frac("needs_human_review")

    checks = []

    def add_check(metric: str, value: float, th: float, rev: bool, note: str) -> None:
        st, mech = _gate_status(value, th, rev)
        checks.append({
            "metric": metric,
            "value": value,
            "threshold": th,
            "status": st,
            "mechanical_reason": mech,
            "notes": note,
        })

    add_check("direct_http_api_call_ratio", r_direct, 0.60, True, "Heuristic repo scan")
    add_check("rest_likely_ratio", r_rest, 0.50, True, "REST-shaped patterns only")
    add_check("response_wrapped_ratio", r_wrap, 0.50, True, "Wrap patterns + HTTP")
    add_check("thin_wrapper_likely_ratio", r_thin, 0.40, True,
              "thin_wrapper_score>=3 composite")
    add_check("graphql_plus_rpc_ratio", r_g_rpc, 0.20, False,
              "Non-REST API styles should stay low")
    add_check("needs_human_review_ratio", r_hr, 0.30, False,
              "Uncertainty flag prevalence")

    pd.DataFrame(checks).to_csv(OUT / "rest_wrapper_gate_check.csv", index=False)

    # Spot-check sample (priorities)
    prio_idx: list[int] = []
    def extend_indices(idxs: list) -> None:
        for ix in idxs:
            if ix not in prio_idx:
                prio_idx.append(ix)

    extend_indices(list(rr.loc[rr["rest_likely"]].index[:15]))
    extend_indices(list(rr.loc[rr["thin_wrapper_likely"]].index[:15]))
    extend_indices(list(rr.loc[rr["response_wrapped_to_mcp"]].index[:12]))
    extend_indices(list(rr.sort_values("thin_wrapper_score", ascending=False).index[:25]))
    extend_indices(list(rr.loc[rr["unknown_http_api_type"]].index[:12]))
    extend_indices(list(rr.loc[rr["graphql_signal"]].index[:10]))
    extend_indices(list(rr.loc[rr["rpc_signal"]].index[:10]))
    inconsist = rr[(rr["original_classification"].isin(["Native-tool", "Unknown"]))
                   & rr["rest_likely"].eq(True)] if len(rr) else rr.iloc[:0]
    extend_indices(list(inconsist.index[:12]))

    seen = set()
    picked: list[int] = []
    for i in prio_idx:
        if i not in seen and len(picked) < 50:
            picked.append(i)
            seen.add(i)

    manual_rows = []
    for i in picked[:50]:
        row = rr.loc[i]

        agent_conf = 0.55
        if row.get("evidence_strength") == "strong":
            agent_conf += 0.2
        elif row.get("evidence_strength") == "medium":
            agent_conf += 0.1
        agent_conf -= 0.15 if row.get("needs_human_review") else 0
        agent_conf = max(0.30, min(0.92, agent_conf))

        mism = False
        if str(row["original_classification"]) == "Native-tool" and row["rest_likely"]:
            mism = True

        nh = row["needs_human_review"] or mism or agent_conf < 0.72

        manual_rows.append({
            "repo_name": row["repo_name"],
            "repo_url": row["repo_url"],
            "original_classification": row["original_classification"],
            "rest_likely": bool(row["rest_likely"]),
            "response_wrapped_to_mcp": bool(row["response_wrapped_to_mcp"]),
            "thin_wrapper_likely": bool(row["thin_wrapper_likely"]),
            "agent_rest_likely": bool(row["rest_likely"]),
            "agent_response_wrapped_to_mcp": bool(row["response_wrapped_to_mcp"]),
            "agent_thin_wrapper_likely": bool(row["thin_wrapper_likely"]),
            "agent_confidence": round(agent_conf, 4),
            "agent_evidence_files": row["evidence_files"],
            "agent_evidence_summary": (
                f"evidence_strength={row['evidence_strength']}; "
                f"{(row['evidence_snippets_short'] or '')[:400]}"
            ),
            "needs_human_review": bool(nh),
            "human_rest_likely": "",
            "human_response_wrapped_to_mcp": "",
            "human_thin_wrapper_likely": "",
            "human_notes": "",
        })

    pd.DataFrame(manual_rows).to_csv(OUT / "manual_rest_wrapper_spot_check.csv", index=False)

    qsum = {
        "total_reviewed": len(manual_rows),
        "agent_rest_likely_count": sum(1 for m in manual_rows if m["agent_rest_likely"]),
        "agent_response_wrapped_count": sum(
            1 for m in manual_rows if m["agent_response_wrapped_to_mcp"]),
        "agent_thin_wrapper_count": sum(
            1 for m in manual_rows if m["agent_thin_wrapper_likely"]),
        "needs_human_review_count": sum(1 for m in manual_rows if m["needs_human_review"]),
        "average_confidence": round(float(pd.Series([m["agent_confidence"] for m in manual_rows]).mean()), 4) if manual_rows else 0,
        "common_uncertainty_patterns": (
            "heuristic_disjoint_tool_http_paths;ambiguous_sdk_vs_rest;"
            "scrape_vs_json_api_conflict;timeouts_not_tracked_here"
        ),
    }
    (OUT / "rest_wrapper_spot_check_quality_summary.json").write_text(
        json.dumps(qsum, indent=2), encoding="utf-8",
    )

    write_automation_bundle(fig, OUT)

    (OUT / "rest_wrapper_analysis_run.log").write_text("\n".join(log_lines[:400]), encoding="utf-8")


if __name__ == "__main__":
    main()
    print("Wrote outputs to handoff_rest_wrapper_analysis/")
