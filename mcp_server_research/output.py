"""Generate all output files: CSV, JSONL, JSON, figures_data/."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def generate_all_outputs(
    results_dir: Path,
    repo_results: list[dict],
    all_records: list[dict],
    mcpcorpus_records: list[dict],
    mcpzoo_records: list[dict],
    mcpzoo_subsets: dict[str, int],
    registry_records: list[dict],
    pipeline_results: list[dict],
    universe_cases: list[dict],
    coverage_df: pd.DataFrame,
    overlap_summary: pd.DataFrame,
    pair_overlap: pd.DataFrame,
    stratification_meta: dict[str, Any] | None = None,
) -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = results_dir / "figures_data"
    fig_dir.mkdir(exist_ok=True)

    df = pd.DataFrame(repo_results)

    # 1. repo_level_results.csv
    csv_path = results_dir / "repo_level_results.csv"
    df.to_csv(csv_path, index=False)
    logger.info("Wrote %s (%d rows)", csv_path, len(df))

    # 2. repo_level_results.jsonl
    jsonl_path = results_dir / "repo_level_results.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as fh:
        for row in repo_results:
            fh.write(json.dumps(_serializable(row), ensure_ascii=False) + "\n")
    logger.info("Wrote %s", jsonl_path)

    # 3. registry_server_index.csv
    reg_df = pd.DataFrame(all_records)
    reg_path = results_dir / "registry_server_index.csv"
    reg_df.to_csv(reg_path, index=False)
    logger.info("Wrote %s (%d rows)", reg_path, len(reg_df))

    # 4. dataset_coverage_report.csv
    cov_path = results_dir / "dataset_coverage_report.csv"
    coverage_df.to_csv(cov_path, index=False)
    logger.info("Wrote %s", cov_path)

    # 5. tool_pipeline_results.csv
    pip_path = results_dir / "tool_pipeline_results.csv"
    pd.DataFrame(pipeline_results).to_csv(pip_path, index=False)
    logger.info("Wrote %s", pip_path)

    # 6. universe_case_studies.csv
    uni_path = results_dir / "universe_case_studies.csv"
    pd.DataFrame(universe_cases).to_csv(uni_path, index=False)
    logger.info("Wrote %s", uni_path)

    # 7. summary_metrics.json
    summary = _build_summary(df, mcpcorpus_records, mcpzoo_records, registry_records,
                             stratification_meta=stratification_meta)
    sum_path = results_dir / "summary_metrics.json"
    with open(sum_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    logger.info("Wrote %s", sum_path)

    # 9. figures_data/
    _write_figures_data(fig_dir, df, pipeline_results, universe_cases,
                        overlap_summary, pair_overlap, mcpzoo_subsets)

    # 10. figures_data/coverage_loss_by_tier.csv
    _write_coverage_loss(fig_dir, all_records, df)

    _write_signal_prevalence_by_tier(fig_dir, df)

    # 11. manual_spot_check_sample.csv
    _write_spot_check(results_dir, df)

    logger.info("All outputs written to %s", results_dir)


def _build_summary(
    df: pd.DataFrame,
    mcpcorpus: list[dict],
    mcpzoo: list[dict],
    registries: list[dict],
    stratification_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    analysed = df[df.get("analysis_status", pd.Series(dtype=str)) == "ok"] if "analysis_status" in df.columns else df
    total = len(df)

    s: dict[str, Any] = {}
    s["total_servers_loaded_from_mcpcorpus"] = len(mcpcorpus)
    s["total_servers_loaded_from_mcpzoo"] = len(mcpzoo)
    s["total_servers_loaded_from_registries"] = len(registries)
    s["total_unique_servers"] = total
    s["total_unique_repo_urls"] = int(df["repo_url"].nunique()) if "repo_url" in df.columns else 0
    clone_succ = {"ok", "cached", "source_available_no_git"}
    s["total_repos_cloned"] = int(df["clone_status"].isin(clone_succ).sum()) if "clone_status" in df.columns else 0
    s["total_repos_analyzed"] = int((df.get("analysis_status") == "ok").sum()) if "analysis_status" in df.columns else 0
    s["clone_failures"] = int((df.get("clone_status") == "failed").sum()) if "clone_status" in df.columns else 0
    s["analysis_failures"] = int(df.get("analysis_status").isin(["failed", "timeout"]).sum()) if "analysis_status" in df.columns else 0

    if "classification" in df.columns:
        mask_ok = df.get("analysis_status", pd.Series(dtype=str)) == "ok"
        cls_subset = df.loc[mask_ok, "classification"]
        nonempty = cls_subset.notna() & (cls_subset.astype(str).str.strip() != "")
        cls_counts = cls_subset.loc[nonempty].value_counts()
        for label in ("API-first", "Native-tool", "Hybrid", "Unknown"):
            key = label.lower().replace("-", "_") + "_count"
            s[key] = int(cls_counts.get(label, 0))
        analyzed_total = s["total_repos_analyzed"] or 1
        s["api_first_ratio"] = round(s["api_first_count"] / analyzed_total, 4)
        s["native_tool_ratio"] = round(s["native_tool_count"] / analyzed_total, 4)
        s["hybrid_ratio"] = round(s["hybrid_count"] / analyzed_total, 4)
    else:
        for label in ("api_first", "native_tool", "hybrid", "unknown"):
            s[f"{label}_count"] = 0
            if label != "unknown":
                s[f"{label}_ratio"] = 0.0

    an = analysed
    s["openapi_usage_ratio"] = _ratio(an, "has_openapi_file")
    s["http_client_usage_ratio"] = _ratio(an, "has_http_client")
    s["web_framework_usage_ratio"] = _ratio(an, "has_web_framework")
    s["route_tool_near_1_to_1_count"] = int(
        an["route_tool_near_1_to_1"].fillna(False).eq(True).sum()
    ) if "route_tool_near_1_to_1" in an.columns else 0
    rt_denom = int((an.get("route_count", 0) > 0).sum()) if "route_count" in an.columns else 1
    s["route_tool_near_1_to_1_ratio"] = round(s["route_tool_near_1_to_1_count"] / max(rt_denom, 1), 4)

    for col, prefix in [("route_count", "route"), ("tool_count", "tool")]:
        if col in an.columns:
            vals = pd.to_numeric(an[col], errors="coerce").dropna()
            s[f"average_{prefix}_count"] = round(float(vals.mean()), 2) if len(vals) else 0
            s[f"median_{prefix}_count"] = round(float(vals.median()), 2) if len(vals) else 0
        else:
            s[f"average_{prefix}_count"] = 0
            s[f"median_{prefix}_count"] = 0

    # Correlation
    if "route_count" in an.columns and "tool_count" in an.columns:
        r = pd.to_numeric(an["route_count"], errors="coerce")
        t = pd.to_numeric(an["tool_count"], errors="coerce")
        mask = r.notna() & t.notna() & (r > 0) & (t > 0)
        if mask.sum() >= 3:
            from scipy.stats import pearsonr, spearmanr
            rv, tv = r[mask].values, t[mask].values
            s["pearson_route_tool_correlation"] = round(float(pearsonr(rv, tv)[0]), 4)
            s["spearman_route_tool_correlation"] = round(float(spearmanr(rv, tv)[0]), 4)
        else:
            s["pearson_route_tool_correlation"] = None
            s["spearman_route_tool_correlation"] = None
    else:
        s["pearson_route_tool_correlation"] = None
        s["spearman_route_tool_correlation"] = None

    if "double_serialization_score" in an.columns:
        ds = pd.to_numeric(an["double_serialization_score"], errors="coerce").fillna(0)
        s["double_serialization_mean_score"] = round(float(ds.mean()), 4)
        s["double_serialization_high_score_ratio"] = round(float((ds > 0.5).mean()), 4)
    else:
        s["double_serialization_mean_score"] = 0
        s["double_serialization_high_score_ratio"] = 0

    # ── Per-tier breakdown ──────────────────────────────────────────────
    if "source_tier" in df.columns:
        for tier, label in [("A", "primary_dataset"), ("B", "registry_supplement")]:
            tier_df = df[df["source_tier"] == tier]
            tier_an = tier_df[tier_df.get("analysis_status", pd.Series(dtype=str)) == "ok"] \
                if "analysis_status" in tier_df.columns else tier_df
            prefix = f"tier_{label}"
            s[f"{prefix}_total"] = len(tier_df)
            s[f"{prefix}_analyzed"] = len(tier_an)
            if "classification" in tier_an.columns and len(tier_an) > 0:
                ts = tier_an["classification"]
                tvalid = tier_an.loc[ts.notna() & (ts.astype(str).str.strip() != "")]
                if len(tvalid) > 0:
                    cls = tvalid["classification"].value_counts()
                    denom = len(tvalid) or 1
                    s[f"{prefix}_api_first_count"] = int(cls.get("API-first", 0))
                    s[f"{prefix}_native_tool_count"] = int(cls.get("Native-tool", 0))
                    s[f"{prefix}_hybrid_count"] = int(cls.get("Hybrid", 0))
                    s[f"{prefix}_api_first_ratio"] = round(s[f"{prefix}_api_first_count"] / denom, 4)
                else:
                    s[f"{prefix}_api_first_count"] = 0
                    s[f"{prefix}_native_tool_count"] = 0
                    s[f"{prefix}_hybrid_count"] = 0
                    s[f"{prefix}_api_first_ratio"] = 0.0
            else:
                s[f"{prefix}_api_first_count"] = 0
                s[f"{prefix}_native_tool_count"] = 0
                s[f"{prefix}_hybrid_count"] = 0
                s[f"{prefix}_api_first_ratio"] = 0.0
            s[f"{prefix}_openapi_ratio"] = _ratio(tier_an, "has_openapi_file")
            s[f"{prefix}_http_client_ratio"] = _ratio(tier_an, "has_http_client")

    if stratification_meta:
        sm = dict(stratification_meta)
        sm["cohort_execution_from_repo_level_csv"] = _stratified_cohort_facts(df)
        s["stratified_sampling"] = sm

    return s


def _stratified_cohort_facts(df: pd.DataFrame) -> dict[str, Any]:
    """Explicit tier-level denominators for clone vs analysis in the stratified cohort."""
    clone_succ = frozenset({"ok", "cached", "source_available_no_git"})
    cs = df.get("clone_status")
    ast = df.get("analysis_status")
    st = df.get("source_tier")

    has_url_s = pd.Series([False] * len(df))
    if "repo_url" in df.columns:
        ru = df["repo_url"].astype(str)
        has_url_s = df["repo_url"].notna() & ru.str.strip().ne("") & ~ru.str.lower().isin(["nan", ""])

    glob = {
        "all_tiers_sample_rows": len(df),
        "all_tiers_rows_with_repo_url": int(has_url_s.sum()),
        "all_tiers_clone_succeeded_rows": int(cs.isin(tuple(clone_succ)).sum()) if cs is not None else 0,
        "all_tiers_analysis_ok_rows": int((ast == "ok").sum()) if ast is not None else 0,
        "analyzed_denominator_definition": (
            "Count of rows with analysis_status==ok in repo_level_results (sampled cohort)."
        ),
    }
    facts: dict[str, Any] = {"global": glob}

    if st is None or ast is None or cs is None:
        return facts

    for tier in ("A", "B"):
        m = st.astype(str) == tier
        n = int(m.sum())
        if n == 0:
            facts[f"tier_{tier}"] = {
                "sample_rows": 0,
                "rows_with_repo_url": 0,
                "clone_attempted": 0,
                "clone_succeeded": 0,
                "clone_failed": 0,
                "analysis_ok": 0,
                "analyzed_denominator": 0,
            }
            continue
        url_n = int((m & has_url_s).sum())
        c_m = cs[m]
        a_m = ast[m]
        facts[f"tier_{tier}"] = {
            "sample_rows": n,
            "rows_with_repo_url": url_n,
            "clone_attempted": url_n,
            "clone_succeeded": int(c_m.isin(tuple(clone_succ)).sum()),
            "clone_failed": int((c_m == "failed").sum()),
            "analysis_ok": int((a_m == "ok").sum()),
            "analyzed_denominator": int((a_m == "ok").sum()),
            "analyzed_denominator_note": (
                f"Tier {tier}: same as analysis_ok for prevalence tables in this pipeline."
            ),
        }
    return facts


def _write_signal_prevalence_by_tier(fig_dir: Path, df: pd.DataFrame) -> None:
    """Boolean / threshold signal rates among analysis_status==ok rows, split by source_tier."""
    if "source_tier" not in df.columns or "analysis_status" not in df.columns:
        pd.DataFrame(
            columns=[
                "source_tier", "metric", "numerator", "denominator", "prevalence",
            ],
        ).to_csv(fig_dir / "signal_prevalence_by_tier.csv", index=False)
        return

    df_ok = df[df["analysis_status"].astype(str) == "ok"].copy()
    bool_cols = [
        "has_http_client",
        "has_openapi_file",
        "has_web_framework",
        "has_local_tooling",
        "route_tool_near_1_to_1",
    ]
    rows: list[dict[str, Any]] = []

    for tier in ("A", "B"):
        sub = df_ok[df_ok["source_tier"].astype(str) == tier]
        denom = len(sub)
        rows.append({
            "source_tier": tier,
            "metric": "analyzed_rows",
            "numerator": denom,
            "denominator": denom,
            "prevalence": 1.0 if denom else 0.0,
        })
        for col in bool_cols:
            if col not in sub.columns or denom == 0:
                rows.append({
                    "source_tier": tier, "metric": col, "numerator": 0,
                    "denominator": denom, "prevalence": 0.0,
                })
                continue
            num = int(sub[col].fillna(False).eq(True).sum())
            rows.append({
                "source_tier": tier,
                "metric": col,
                "numerator": num,
                "denominator": denom,
                "prevalence": round(num / denom, 4),
            })

        if denom == 0:
            for extra in (
                "route_count_gt_0",
                "tool_count_gt_0",
                "double_serialization_score_gt_0",
            ):
                rows.append({
                    "source_tier": tier, "metric": extra, "numerator": 0,
                    "denominator": 0, "prevalence": 0.0,
                })
            continue

        rc = pd.to_numeric(sub.get("route_count", 0), errors="coerce").fillna(0)
        tc = pd.to_numeric(sub.get("tool_count", 0), errors="coerce").fillna(0)
        dss = pd.to_numeric(sub.get("double_serialization_score", 0), errors="coerce").fillna(0)

        for name, mask in (
            ("route_count_gt_0", rc > 0),
            ("tool_count_gt_0", tc > 0),
            ("double_serialization_score_gt_0", dss > 0),
        ):
            num = int(mask.sum())
            rows.append({
                "source_tier": tier,
                "metric": name,
                "numerator": num,
                "denominator": denom,
                "prevalence": round(num / denom, 4),
            })

        rows.append({
            "source_tier": tier,
            "metric": "mean_double_serialization_score",
            "numerator": "",
            "denominator": denom,
            "prevalence": round(float(dss.mean()), 6) if denom else 0.0,
        })

    outp = pd.DataFrame(rows)
    outp.to_csv(fig_dir / "signal_prevalence_by_tier.csv", index=False)


def _ratio(df: pd.DataFrame, col: str) -> float:
    if col not in df.columns or len(df) == 0:
        return 0.0
    s = df[col]
    true_n = int(s.fillna(False).eq(True).sum())
    return round(true_n / max(len(df), 1), 4)


def _write_figures_data(
    fig_dir: Path,
    df: pd.DataFrame,
    pipeline: list[dict],
    universe: list[dict],
    overlap_summary: pd.DataFrame,
    pair_overlap: pd.DataFrame,
    mcpzoo_subsets: dict[str, int],
) -> None:
    df_ok = df[df.get("analysis_status", pd.Series(dtype=str)) == "ok"].copy()

    # 1. classification_counts.csv
    if "classification" in df.columns and len(df_ok) > 0:
        cls_series = df_ok["classification"]
        nonempty = cls_series.notna() & (cls_series.astype(str).str.strip() != "")
        counts = df_ok.loc[nonempty, "classification"].value_counts().reset_index()
        counts.columns = ["classification", "count"]
    else:
        counts = pd.DataFrame(columns=["classification", "count"])
    counts.to_csv(fig_dir / "classification_counts.csv", index=False)

    # 1b. classification_by_tier.csv
    if "classification" in df.columns and "source_tier" in df.columns:
        if len(df_ok) > 0:
            cls_series = df_ok["classification"]
            nonempty = cls_series.notna() & (cls_series.astype(str).str.strip() != "")
            tier_df_ok = df_ok.loc[nonempty]
            if len(tier_df_ok) > 0:
                tier_cls = tier_df_ok.groupby(["source_tier", "classification"]).size().reset_index(name="count")
            else:
                tier_cls = pd.DataFrame(columns=["source_tier", "classification", "count"])
        else:
            tier_cls = pd.DataFrame(columns=["source_tier", "classification", "count"])
        tier_cls.to_csv(fig_dir / "classification_by_tier.csv", index=False)
    else:
        pd.DataFrame(columns=["source_tier", "classification", "count"]).to_csv(
            fig_dir / "classification_by_tier.csv", index=False)

    # 2. route_tool_scatter.csv (include tier for stratified plots)
    base_cols = ["repo_url", "route_count", "tool_count"]
    extra_cols = [c for c in ("source_tier", "classification") if c in df_ok.columns]
    scatter_cols = base_cols + extra_cols
    if all(c in df_ok.columns for c in base_cols) and len(df_ok) > 0:
        df_ok[scatter_cols].to_csv(fig_dir / "route_tool_scatter.csv", index=False)
    elif all(c in df.columns for c in base_cols):
        pd.DataFrame(columns=scatter_cols).to_csv(fig_dir / "route_tool_scatter.csv", index=False)
    else:
        pd.DataFrame(columns=scatter_cols).to_csv(fig_dir / "route_tool_scatter.csv", index=False)

    # 3. framework_distribution.csv
    fw_counts: dict[str, int] = {}
    if "web_frameworks" in df_ok.columns:
        for val in df_ok["web_frameworks"].dropna():
            for fw in str(val).split(";"):
                fw = fw.strip()
                if fw:
                    fw_counts[fw] = fw_counts.get(fw, 0) + 1
    fw_df = pd.DataFrame([
        {"framework": k, "count": v} for k, v in sorted(fw_counts.items(), key=lambda x: -x[1])
    ]) if fw_counts else pd.DataFrame(columns=["framework", "count"])
    fw_df.to_csv(fig_dir / "framework_distribution.csv", index=False)

    # 4. openapi_usage.csv (strict True only; denominator = analyzed rows)
    oa_cols = ["has_openapi_file", "has_swagger_file", "uses_openapi_generation", "has_openapi_keyword"]
    avail = [c for c in oa_cols if c in df.columns]
    analyzed_total = len(df_ok)
    oa_rows = []
    for c in avail:
        col = df_ok[c] if c in df_ok.columns else pd.Series(dtype=object)
        true_count = int(col.fillna(False).eq(True).sum()) if len(col) else 0
        oa_rows.append({"signal": c, "true_count": true_count, "analyzed_total": analyzed_total})
    pd.DataFrame(
        oa_rows or [],
        columns=["signal", "true_count", "analyzed_total"],
    ).to_csv(fig_dir / "openapi_usage.csv", index=False)

    # 5. double_serialization_distribution.csv
    if "double_serialization_score" in df_ok.columns and len(df_ok) > 0:
        ds = pd.to_numeric(df_ok["double_serialization_score"], errors="coerce").fillna(0)
        bins = [0, 0.01, 0.33, 0.67, 1.01]
        labels = ["0", "low", "medium", "high"]
        df_ds = pd.DataFrame({"score": ds})
        df_ds["bucket"] = pd.cut(ds, bins=bins, labels=labels, right=False)
        dist = df_ds["bucket"].value_counts().reset_index()
        dist.columns = ["bucket", "count"]
    else:
        dist = pd.DataFrame(columns=["bucket", "count"])
    dist.to_csv(fig_dir / "double_serialization_distribution.csv", index=False)

    # 6. automation_pipeline_summary.csv
    pd.DataFrame(pipeline).to_csv(fig_dir / "automation_pipeline_summary.csv", index=False)

    # 7. universe_classification_counts.csv
    if universe:
        uni_df = pd.DataFrame(universe)
        if "classification" in uni_df.columns:
            uc = uni_df["classification"].value_counts().reset_index()
            uc.columns = ["classification", "count"]
            uc.to_csv(fig_dir / "universe_classification_counts.csv", index=False)

    # 8-9. overlap files
    overlap_summary.to_csv(fig_dir / "source_overlap_summary.csv", index=False)
    pair_overlap.to_csv(fig_dir / "source_pair_overlap.csv", index=False)

    # 10. mcpzoo_subset_summary.csv
    if mcpzoo_subsets:
        sub_df = pd.DataFrame([
            {"subset": k, "count": v} for k, v in sorted(mcpzoo_subsets.items())
        ])
    else:
        sub_df = pd.DataFrame(columns=["subset", "count"])
    sub_df.to_csv(fig_dir / "mcpzoo_subset_summary.csv", index=False)

    logger.info("Wrote %d files to %s", len(list(fig_dir.iterdir())), fig_dir)


def _write_coverage_loss(fig_dir: Path, all_records: list[dict], df: pd.DataFrame) -> None:
    """Write coverage_loss_by_tier.csv showing funnel from loaded → analyzed."""
    from .repo_manager import normalize_repo_url

    clone_succ_status = frozenset({"ok", "cached", "source_available_no_git"})
    rows = []
    for tier in ("A", "B", ""):
        tier_label = tier if tier else "Unknown"
        loaded = [r for r in all_records if str(r.get("source_tier", "")).strip() == tier]
        seen_keys: set[str] = set()
        unique: list[dict] = []
        for r in loaded:
            url = normalize_repo_url(str(r.get("repo_url", "") or ""))
            name = str(r.get("name", "") or "").strip().lower()
            key = url or name
            if key and key not in seen_keys:
                seen_keys.add(key)
                unique.append(r)
        n_loaded = len(loaded)
        n_unique = len(unique)
        n_with_url_meta = sum(1 for r in unique if normalize_repo_url(str(r.get("repo_url", "") or "")))

        if "source_tier" not in df.columns:
            tier_df = pd.DataFrame()
        elif tier:
            tier_df = df[df["source_tier"].astype(str) == tier]
        else:
            tier_df = df[~df["source_tier"].astype(str).isin(["A", "B"])]

        if len(tier_df) == 0:
            rows.append({
                "source_tier": tier_label,
                "loaded_servers": n_loaded,
                "unique_servers": n_unique,
                "with_repo_url": n_with_url_meta,
                "no_repo_url_count": max(n_unique - n_with_url_meta, 0),
                "clone_attempted": 0,
                "clone_succeeded": 0,
                "cache_reused_count": 0,
                "clone_failed_count": 0,
                "analysis_attempted": 0,
                "analysis_succeeded": 0,
                "analysis_failed_count": 0,
                "repo_url_ratio": round(n_with_url_meta / max(n_unique, 1), 4),
                "clone_success_ratio": None,
                "analysis_success_ratio": None,
            })
            continue

        has_repo_row = (
            tier_df["repo_url"].notna()
            & (tier_df["repo_url"].astype(str).str.strip() != "")
            & (tier_df["repo_url"].astype(str).str.lower() != "nan")
        )
        n_clone_attempted = int(has_repo_row.sum())

        cs = tier_df["clone_status"] if "clone_status" in tier_df.columns else pd.Series(dtype=str)
        n_clone_succeeded = int(cs.isin(tuple(clone_succ_status)).sum())
        cache_reused = int((cs == "cached").sum())
        n_clone_failed = int((cs == "failed").sum())

        ast = tier_df["analysis_status"] if "analysis_status" in tier_df.columns else pd.Series(dtype=str)
        analysis_attempted = int(ast.isin(["ok", "failed", "timeout"]).sum())
        n_analysis_ok = int((ast == "ok").sum())
        n_analysis_fail = int(ast.isin(["failed", "timeout"]).sum())

        clone_sr_raw = n_clone_succeeded / n_clone_attempted if n_clone_attempted > 0 else None
        clone_success_ratio = round(min(1.0, clone_sr_raw), 4) if clone_sr_raw is not None else None

        analysis_sr_raw = n_analysis_ok / analysis_attempted if analysis_attempted > 0 else None
        analysis_success_ratio = round(min(1.0, analysis_sr_raw), 4) if analysis_sr_raw is not None else None

        rows.append({
            "source_tier": tier_label,
            "loaded_servers": n_loaded,
            "unique_servers": n_unique,
            "with_repo_url": n_with_url_meta,
            "no_repo_url_count": max(n_unique - n_with_url_meta, 0),
            "clone_attempted": n_clone_attempted,
            "clone_succeeded": n_clone_succeeded,
            "cache_reused_count": cache_reused,
            "clone_failed_count": n_clone_failed,
            "analysis_attempted": analysis_attempted,
            "analysis_succeeded": n_analysis_ok,
            "analysis_failed_count": n_analysis_fail,
            "repo_url_ratio": round(n_with_url_meta / max(n_unique, 1), 4),
            "clone_success_ratio": clone_success_ratio,
            "analysis_success_ratio": analysis_success_ratio,
        })

    pd.DataFrame(rows).to_csv(fig_dir / "coverage_loss_by_tier.csv", index=False)


def _write_spot_check(results_dir: Path, df: pd.DataFrame) -> None:
    """Generate manual_spot_check_sample.csv for researcher inspection."""
    base_cols = [
        "repo_name", "repo_url", "source_tier", "auto_classification",
        "classification_reasons", "key_signals", "suggested_files_to_inspect",
        "manual_classification", "manual_is_correct", "manual_notes",
    ]
    if "classification" not in df.columns or len(df) == 0:
        pd.DataFrame(columns=base_cols).to_csv(results_dir / "manual_spot_check_sample.csv", index=False)
        return

    df_ok = df[df.get("analysis_status", pd.Series(dtype=str)) == "ok"]
    cls_s = df_ok["classification"]
    df_cls = df_ok.loc[
        cls_s.notna() & (cls_s.astype(str).str.strip() != "")
    ]
    if len(df_cls) == 0:
        pd.DataFrame(columns=base_cols).to_csv(results_dir / "manual_spot_check_sample.csv", index=False)
        return

    sample_ids: list[int] = []
    for cls_label in ("API-first", "Native-tool", "Hybrid", "Unknown"):
        subset = df_cls[df_cls["classification"] == cls_label]
        sample_ids.extend(subset.head(5).index.tolist())

    if "double_serialization_score" in df_cls.columns:
        high_ds = df_cls[pd.to_numeric(df_cls["double_serialization_score"], errors="coerce") > 0.5]
        sample_ids.extend(high_ds.head(5).index.tolist())
    if "route_tool_near_1_to_1" in df_cls.columns:
        near = df_cls[df_cls["route_tool_near_1_to_1"].fillna(False).eq(True)]
        sample_ids.extend(near.head(5).index.tolist())

    selected = df_cls.loc[sorted(set(sample_ids))]

    def _key_signals(row: pd.Series) -> str:
        parts = []
        for col in ("has_openapi_file", "has_http_client", "has_web_framework",
                    "has_local_tooling", "route_tool_near_1_to_1"):
            val = row.get(col)
            if val is True or val == 1:
                parts.append(col)
        for col in ("openapi_score", "route_count", "tool_count",
                    "double_serialization_score", "local_tooling_score"):
            val = row.get(col)
            if val and val != 0:
                parts.append(f"{col}={val}")
        return "; ".join(parts)

    out_rows = []
    for _, row in selected.iterrows():
        out_rows.append({
            "repo_name": row.get("repo_name", ""),
            "repo_url": row.get("repo_url", ""),
            "source_tier": row.get("source_tier", ""),
            "auto_classification": row.get("classification", ""),
            "classification_reasons": row.get("classification_reasons", ""),
            "key_signals": _key_signals(row),
            "suggested_files_to_inspect": "",
            "manual_classification": "",
            "manual_is_correct": "",
            "manual_notes": "",
        })

    pd.DataFrame(out_rows, columns=base_cols).to_csv(
        results_dir / "manual_spot_check_sample.csv", index=False)
    logger.info("Wrote manual_spot_check_sample.csv (%d rows)", len(out_rows))


def _serializable(obj: Any) -> Any:
    """Make an object JSON-serializable."""
    if isinstance(obj, dict):
        return {k: _serializable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serializable(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if pd.isna(obj):
        return None
    return obj
