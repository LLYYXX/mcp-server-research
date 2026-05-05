#!/usr/bin/env python3
"""REST/API-backed v2 handoff: same cohort (351 analysis_ok repos), revised gates (no cohort expansion)."""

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
from mcp_server_research.rest_api_backed_analyzer_v2 import analyze_rest_api_backed_v2  # noqa: E402

INPUT_CSV = REPO_ROOT / "results_stratified_static/repo_level_results.csv"
INPUT_SUMMARY = REPO_ROOT / "results_stratified_static/summary_metrics.json"
CACHE = REPO_ROOT / "cache/repos"
OUT = REPO_ROOT / "final_handoff_rest_api_backed_v2"
FIG = OUT / "figures_data"


def _truthy_flag(v: Any) -> bool:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return False
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return s in ("true", "1", "yes")


def _truthy_num_pos(v: Any) -> bool:
    try:
        return float(v) > 0
    except (TypeError, ValueError):
        return False


def _cohort_openapi_paths(orig: dict[str, Any]) -> bool:
    return (
        _truthy_flag(orig.get("has_openapi_file"))
        or _truthy_num_pos(orig.get("openapi_file_count"))
        or _truthy_flag(orig.get("has_swagger_file"))
        or _truthy_num_pos(orig.get("swagger_file_count"))
    )


def _cohort_openapi_text_signals(orig: dict[str, Any]) -> bool:
    return _truthy_flag(orig.get("has_openapi_keyword")) or _truthy_flag(
        orig.get("uses_openapi_generation")
    )


def merge_openapi(orig: dict[str, Any], row: dict[str, Any]) -> None:
    before = row.get("openapi_or_swagger_signal") is True
    augment = (
        _cohort_openapi_paths(orig)
        or _cohort_openapi_text_signals(orig)
    )
    if not augment:
        row["openapi_supplemented_from_repo_level_csv"] = False
        return
    extra: list[str] = []
    if _cohort_openapi_paths(orig):
        extra.append("cohort_openapi/swagger_path_flags_from_repo_level")
    if _cohort_openapi_text_signals(orig):
        extra.append("cohort_openapi_keyword_or_generation_from_repo_level")
    row["openapi_or_swagger_signal"] = True
    base = str(row.get("openapi_or_swagger_signals") or "")
    suf = ";".join(extra)
    row["openapi_or_swagger_signals"] = ";".join(
        x for x in [base.strip("; "), suf] if x
    ).strip(";")
    if not row.get("excluded_local_native_tool"):
        row["rest_api_backed_likely"] = True
        row["rest_api_backed_score"] = max(int(row.get("rest_api_backed_score") or 0), 2)
    row["openapi_supplemented_from_repo_level_csv"] = bool(not before and augment)


def substantiates(orig: dict[str, Any], r: dict[str, Any]) -> bool:
    return bool(
        r.get("direct_http_api_call_in_tool")
        or r.get("vendor_sdk_api_client")
        or r.get("generated_api_client")
        or r.get("openapi_impl_signal_from_scan")
        or _cohort_openapi_paths(orig)
        or _cohort_openapi_text_signals(orig)
        or r.get("rest_style_endpoint_visible")
        or r.get("graphql_primary")
        or r.get("rpc_primary")
        or (
            r.get("response_wrapped_to_mcp_v2")
            and (
                r.get("direct_http_api_call_in_tool")
                or r.get("vendor_sdk_api_client")
            )
        )
    )


def assign_review(orig: dict[str, Any], r: dict[str, Any]) -> None:
    high: list[str] = []
    evid = str(r.get("evidence_files") or "").strip()
    sub = substantiates(orig, r)

    if not evid:
        high.append("no_evidence_files")

    rab = bool(r.get("rest_api_backed_likely"))
    if rab and not sub:
        high.append("rest_api_backed_without_supported_implementation_signals")

    thin_like = bool(r.get("thin_wrapper_likely"))
    dh = bool(r.get("direct_http_api_call_in_tool"))
    vsdk = bool(r.get("vendor_sdk_api_client"))
    wrap2 = bool(r.get("response_wrapped_to_mcp_v2"))
    if thin_like and not dh and not vsdk and not wrap2:
        high.append("thin_wrapper_without_sdk_http_call_or_wrap_v2_signals")

    if (
        rab
        and bool(r.get("local_native_tool_signal"))
        and str(r.get("local_logic_level") or "") == "substantial"
        and not dh
        and not vsdk
    ):
        high.append("ambiguous_local_bulk_vs_weak_remote_api_signals")

    if not r.get("tool_file_present") and (
        bool(r.get("http_client_files_present")) or vsdk
    ):
        high.append("missing_tool_markers_with_network_hints")

    aux_hit = bool(r.get("readme_or_skipped_auxiliary_hit"))
    if aux_hit and rab and not sub:
        high.append("auxiliary_docs_or_example_path_marketing_signals_only")

    review_high = len(high) > 0
    medium: list[str] = []
    if not review_high:
        if str(r.get("local_logic_level") or "") == "substantial" and thin_like:
            medium.append("substantial_local_logic_under_thin_label")
        if int(r.get("direct_http_api_call_score") or 0) <= 1 and rab and not vsdk:
            medium.append("weak_remote_http_tool_alignment")
        if bool(r.get("sdk_hidden_transport")):
            medium.append("sdk_hidden_transport")
        if bool(r.get("unknown_api_type")):
            medium.append("unknown_api_type")
        if (
            bool(r.get("graphql_signal"))
            and not bool(r.get("graphql_primary"))
        ) or (
            bool(r.get("rpc_signal"))
            and not bool(r.get("rpc_primary"))
        ):
            medium.append("non_primary_transport_context")

    if review_high:
        lvl = "high"
    elif medium:
        lvl = "medium" if len(medium) >= 2 else "low"
    else:
        lvl = "none"

    r["review_level"] = lvl
    r["needs_human_review"] = lvl == "high"
    r["review_reason"] = ";".join(high)
    r["uncertainty_reason"] = ";".join(high + medium)


def _gate(val: float, th: float, higher_is_better: bool) -> tuple[str, str]:
    delta_pp = abs(val - th) * 100
    if delta_pp <= 5 and delta_pp >= 0:
        return "BORDERLINE", "within_5pp_of_threshold"
    if higher_is_better:
        return ("PASS", ">= threshold") if val >= th else ("FAIL", "< threshold")
    return ("PASS", "<= threshold") if val <= th else ("FAIL", "> threshold")


def _run_core() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)

    df_in = pd.read_csv(INPUT_CSV)
    ok = df_in[df_in["analysis_status"].astype(str) == "ok"].copy()
    den = len(ok)

    log_lines = [
        "run_started_utc "
        + datetime.now(timezone.utc).isoformat(),
        f"analysis_ok_denominator_used\t{den}",
    ]

    mcpcorp = ""
    try:
        with open(INPUT_SUMMARY, encoding="utf-8") as sf:
            sm = json.load(sf)
            mcpcorp = (
                "MCPCorpus/MCPZoo rows in summary_metrics: "
                f"{sm.get('total_servers_loaded_from_mcpcorpus', '?')}"
                f" / {sm.get('total_servers_loaded_from_mcpzoo', '?')}"
            )
    except OSError:
        sm = {}
        mcpcorp = "summary_metrics not read"

    rows: list[dict[str, Any]] = []

    for _, s in ok.iterrows():
        od = s.to_dict()
        url = str(od.get("repo_url") or "")
        rab = analyze_rest_api_backed_v2(repo_cache_path(url, CACHE))
        rab["openapi_supplemented_from_repo_level_csv"] = False

        rab["repo_name"] = str(od.get("repo_name") or "")
        rab["repo_url"] = url
        rab["source_tier"] = str(od.get("source_tier") or "")
        rab["source_datasets"] = str(od.get("source_datasets") or "")
        rab["source_registries"] = str(od.get("source_registries") or "")
        rab["sources"] = ";".join(
            str(x).strip()
            for x in (od.get("source_datasets"), od.get("source_registries"))
            if pd.notna(x) and str(x).strip()
        )
        rab["original_classification"] = str(od.get("classification") or "")
        rab["analysis_status"] = "ok"

        merge_openapi(od, rab)
        assign_review(od, rab)
        rows.append(rab)

    roster = pd.DataFrame(rows)
    roster_path = OUT / "repo_level_rest_api_backed_results_v2.csv"
    roster.to_csv(roster_path, index=False)

    rest_ratio = roster["rest_api_backed_likely"].astype(bool).mean()
    dh_sdk = roster["direct_http_api_call_in_tool"] | roster["vendor_sdk_api_client"]
    dh_sdk_ratio = dh_sdk.astype(bool).mean()
    wrap_v2_ratio = roster["response_wrapped_to_mcp_v2"].astype(bool).mean()
    thin_ratio = roster["thin_wrapper_likely"].astype(bool).mean()
    ex_ratio = roster["excluded_local_native_tool"].astype(bool).mean()

    gql_rpc_pri_ser = roster["graphql_primary"].astype(bool) | roster[
        "rpc_primary"
    ].astype(bool)
    gql_rpc_pri_ratio = float(gql_rpc_pri_ser.mean())

    review_high_ratio = roster["review_level"].astype(str).eq("high").mean()

    met_rows = [
        "direct_http_api_call_in_tool",
        "vendor_sdk_api_client",
        "external_web_service_client",
        "generated_api_client",
        "openapi_or_swagger_signal",
        "rest_style_endpoint_visible",
        "rest_api_backed_likely",
        "response_wrapped_to_mcp",
        "response_wrapped_to_mcp_v2",
        "thin_wrapper_likely",
        "graphql_signal",
        "graphql_primary",
        "rpc_signal",
        "rpc_primary",
        "excluded_local_native_tool",
        "unknown_api_type",
        "needs_human_review",
    ]

    ss = pd.DataFrame(
        {
            "metric": met_rows + ["review_high_only"],
            "count": (
                [int(roster[m].astype(bool).sum()) for m in met_rows]
                + [int(roster["review_level"].astype(str).eq("high").sum())]
            ),
            "denominator": den,
            "ratio": (
                [(roster[m].astype(bool).sum() / den if den else 0) for m in met_rows]
                + [
                    roster["review_level"].astype(str).eq("high").sum() / den
                    if den
                    else 0
                ]
            ),
        }
    )

    lvl_c = roster["review_level"].value_counts()
    for lbl, ct in lvl_c.items():
        ss = pd.concat(
            [
                ss,
                pd.DataFrame(
                    {
                        "metric": [f"review_level_count_{lbl}"],
                        "count": [int(ct)],
                        "denominator": [den],
                        "ratio": [float(ct / den if den else 0)],
                    }
                ),
            ],
            ignore_index=True,
        )
    ss.to_csv(FIG / "rest_api_backed_signal_summary_v2.csv", index=False)

    gqlp = roster["graphql_primary"].astype(bool)
    rpcp = roster["rpc_primary"].astype(bool)
    gql_sig = roster["graphql_signal"].astype(bool)
    rpc_sig = roster["rpc_signal"].astype(bool)
    cats = pd.DataFrame(
        {
            "category": [
                "both_graphql_primary_and_rpc_primary",
                "graphql_primary_only",
                "rpc_primary_only",
                "non_primary_but_broad_graphql_or_rpc_signal",
                "no_graphql_rpc_markers_observed",
            ],
            "count": [
                int((gqlp & rpcp).sum()),
                int((gqlp & ~rpcp).sum()),
                int((rpcp & ~gqlp).sum()),
                int((~gqlp & ~rpcp & (gql_sig | rpc_sig)).sum()),
                int((~gqlp & ~rpcp & (~gql_sig & ~rpc_sig)).sum()),
            ],
        },
    )
    cats["ratio"] = cats["count"] / den if den else 0
    cats.to_csv(FIG / "api_transport_primary_breakdown.csv", index=False)

    th = roster["thin_wrapper_reason"].astype(str).fillna("")
    th_counts = th[th.str.len() > 0].value_counts()
    thin_df = pd.DataFrame({"thin_wrapper_reason": th_counts.index, "count": th_counts.values})
    thin_df["denominator"] = den
    thin_df["ratio"] = thin_df["count"] / den if den else 0
    thin_df.to_csv(FIG / "thin_wrapper_reason_summary.csv", index=False)

    gates = pd.DataFrame(
        [
            {
                "metric": "rest_api_backed_likely_ratio",
                "value": round(float(rest_ratio), 6),
                "threshold": 0.60,
                "status": _gate(rest_ratio, 0.60, True)[0],
                "mechanical_reason": _gate(rest_ratio, 0.60, True)[1],
                "notes": f"denominator={den}",
            },
            {
                "metric": "direct_http_or_sdk_api_call_ratio",
                "value": round(float(dh_sdk_ratio), 6),
                "threshold": 0.60,
                "status": _gate(dh_sdk_ratio, 0.60, True)[0],
                "mechanical_reason": _gate(dh_sdk_ratio, 0.60, True)[1],
                "notes": "",
            },
            {
                "metric": "response_wrapped_to_mcp_v2_ratio",
                "value": round(float(wrap_v2_ratio), 6),
                "threshold": 0.50,
                "status": _gate(wrap_v2_ratio, 0.50, True)[0],
                "mechanical_reason": _gate(wrap_v2_ratio, 0.50, True)[1],
                "notes": "",
            },
            {
                "metric": "thin_wrapper_likely_ratio",
                "value": round(float(thin_ratio), 6),
                "threshold": 0.40,
                "status": _gate(thin_ratio, 0.40, True)[0],
                "mechanical_reason": _gate(thin_ratio, 0.40, True)[1],
                "notes": "",
            },
            {
                "metric": "excluded_local_native_tool_ratio",
                "value": round(float(ex_ratio), 6),
                "threshold": 0.35,
                "status": _gate(ex_ratio, 0.35, False)[0],
                "mechanical_reason": _gate(ex_ratio, 0.35, False)[1],
                "notes": "",
            },
            {
                "metric": "graphql_primary_plus_rpc_primary_ratio",
                "value": round(gql_rpc_pri_ratio, 6),
                "threshold": 0.25,
                "status": _gate(gql_rpc_pri_ratio, 0.25, False)[0],
                "mechanical_reason": _gate(gql_rpc_pri_ratio, 0.25, False)[1],
                "notes": "row-wise OR(primary_graphql OR primary_rpc)",
            },
            {
                "metric": "high_review_ratio",
                "value": round(float(review_high_ratio), 6),
                "threshold": 0.35,
                "status": _gate(review_high_ratio, 0.35, False)[0],
                "mechanical_reason": _gate(review_high_ratio, 0.35, False)[1],
                "notes": "review_level==high",
            },
        ]
    )
    gates.to_csv(OUT / "rest_api_backed_gate_check_v2.csv", index=False)

    passed = gates["status"].eq("PASS").sum()
    all_gate_pass = bool((gates["status"] == "PASS").all())
    reco = (
        "all_metrics_mechanical_gate_PASS"
        if all_gate_pass
        else "at_least_one_metric_gate_failed_or_BORDERLINE_requires_manual_table_read"
    )

    validation = {
        "validation_total_records": den,
        "cohort_notes": (
            "Identical stratified cohort; analysis_status ok filter only;"
            + " no cloning expansion."
        ),
        "repo_level_metric_high_review_ratio": round(float(review_high_ratio), 6),
        "repo_level_metric_graphql_primary_ratio": round(
            float(gqlp.astype(bool).mean()), 6
        ),
        "repo_level_metric_rpc_primary_ratio": round(
            float(rpcp.astype(bool).mean()), 6
        ),
        "needs_human_review_is_high_review_only_definition": True,
        "all_v2_gates_PASS": all_gate_pass,
        "gates_table_csv": str(OUT / "rest_api_backed_gate_check_v2.csv"),
        "gate_counts_PASS": int(passed),
        "gate_counts_total": int(len(gates)),
        "recommendation_stub_for_follow_on_automation_only": reco,
        "rest_api_backed_precision_estimate": None,
        "thin_wrapper_precision_estimate": None,
        "mcpcorp_mcpzoo_metadata_note": mcpcorp,
        "openapi_supplemented_via_repo_level_summary_flag_column": True,
        "thin_wrapper_precision_note": (
            "No separate manual audit rerun in v2 exporter; surrogate columns left null intentionally."
        ),
    }
    (OUT / "validation_summary_v2.json").write_text(
        json.dumps(validation, indent=2), encoding="utf-8"
    )

    final_md = [
        "# Final handoff (v2) — facts only",
        "",
        "## Input",
        f"- Repo cohort CSV `{INPUT_CSV}` filtered to analysis_status ok (N={den}).",
        f"- Repo cache `{CACHE}`.",
        f"- `summary_metrics` reference `{INPUT_SUMMARY}` ({mcpcorp}).",
        "",
        "## Key metric snapshots (computed on full roster)",
        f"- share rest_api_backed_likely: {rest_ratio:.4f}",
        f"- share response_wrapped_to_mcp_v2: {wrap_v2_ratio:.4f}",
        f"- share thin_wrapper_likely: {thin_ratio:.4f}",
        f"- review_level==high share: {review_high_ratio:.4f}",
        f"- graphql_primary ∪ rpc_primary share: {gql_rpc_pri_ratio:.4f}",
        "",
        "## Gate table",
        f"- Rows written to `{OUT / 'rest_api_backed_gate_check_v2.csv'}`. PASS count `{passed}` of `{len(gates)}`.",
        "",
        "## Outputs",
        f"- Repo rows: `{roster_path.name}`",
        "- Figures: figures_data/rest_api_backed_signal_summary_v2.csv, api_transport_primary_breakdown.csv, thin_wrapper_reason_summary.csv",
        f"- `{OUT / 'validation_summary_v2.json'}` lists mechanical gate references (no adjudicated precision here).",
        "",
        "## Method deltas vs handoff_v1",
        "- review_level replaces binary escalation; gates count only review_level high as needs_human_review.",
        "- GraphQL/RPC transport gate uses graphql_primary ∪ rpc_primary (tool-adjacency heuristics).",
        "- response_wrapped_to_mcp_v2 adds CallToolReturn/SDK-ish return patterns constrained to MCP-adjacent files.",
        "- thin_wrapper_reason enumerates heuristic thin modes.",
        "",
        "This artefact bundles tabular evidence for downstream independent judgment.",
    ]

    (OUT / "FINAL_HANDOFF_FOR_JUDGMENT_V2.md").write_text(
        "\n".join(final_md), encoding="utf-8"
    )

    log_lines += [
        f"written_repo_rows\t{roster_path}",
        f"gates_PASS\t{passed}/{len(gates)}",
        f"completed_utc\t{datetime.now(timezone.utc).isoformat()}",
    ]

    with open(OUT / "run_log.txt", "w", encoding="utf-8") as lf:
        lf.write("\n".join(log_lines))

    print("\n".join(log_lines))

    return 0


def main() -> int:
    return _run_core()


if __name__ == "__main__":
    sys.exit(main())
