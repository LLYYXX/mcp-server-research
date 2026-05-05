"""Dataset coverage and source overlap analysis."""

from __future__ import annotations

import logging
from itertools import combinations
from typing import Any

import pandas as pd

from .repo_manager import normalize_repo_url

logger = logging.getLogger(__name__)

ALL_SOURCES = [
    "mcpcorpus", "mcpzoo",
    "official_registry", "smithery", "mcpservers",
    "pulsemcp", "mcprun", "mcphub", "mcpserverfinder",
]


def build_coverage_report(
    all_records: list[dict[str, Any]],
    repo_results: list[dict[str, Any]],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Build (coverage_df, overlap_summary, pair_overlap)."""

    # Index all server records by canonical URL / name
    servers: dict[str, dict[str, Any]] = {}  # key = canonical_id
    for rec in all_records:
        url = normalize_repo_url(str(rec.get("repo_url", "") or ""))
        name = str(rec.get("name", "") or "").strip()
        cid = url or name or str(id(rec))
        if cid not in servers:
            servers[cid] = {
                "canonical_server_id": cid,
                "server_name": name,
                "repo_url": url,
                "has_repo_url": bool(url),
            }
            for src in ALL_SOURCES:
                servers[cid][f"in_{src}"] = False

        entry = servers[cid]
        if not entry["server_name"] and name:
            entry["server_name"] = name
        if not entry["repo_url"] and url:
            entry["repo_url"] = url
            entry["has_repo_url"] = True
        # source_tier: A wins over B
        rec_tier = str(rec.get("source_tier", "")).strip()
        if rec_tier == "A":
            entry["source_tier"] = "A"
        elif "source_tier" not in entry:
            entry["source_tier"] = rec_tier or ""

        datasets = str(rec.get("source_datasets", "")).split(";")
        registries = str(rec.get("source_registries", "")).split(";")
        for src in datasets + registries:
            src = src.strip()
            col = f"in_{src}" if f"in_{src}" in entry else None
            if not col:
                for known in ALL_SOURCES:
                    if known in src:
                        col = f"in_{known}"
                        break
            if col:
                entry[col] = True

    # Match analysis results
    analysed_urls = {normalize_repo_url(r.get("repo_url", "")) for r in repo_results if r.get("repo_url")}
    for entry in servers.values():
        url = entry.get("repo_url", "")
        entry["cloned"] = url in analysed_urls
        entry["analyzed"] = any(
            r.get("analysis_status") == "ok"
            for r in repo_results
            if normalize_repo_url(r.get("repo_url", "")) == url
        )
        src_list = [s for s in ALL_SOURCES if entry.get(f"in_{s}")]
        entry["source_count"] = len(src_list)
        entry["sources"] = ";".join(src_list)

    coverage_df = pd.DataFrame(list(servers.values()))

    # ── Overlap summary ─────────────────────────────────────────────────
    summary_rows = []
    for src in ALL_SOURCES:
        col = f"in_{src}"
        if col in coverage_df.columns:
            cnt = int(coverage_df[col].sum())
        else:
            cnt = 0
        summary_rows.append({"source": src, "server_count": cnt})
    overlap_summary = pd.DataFrame(summary_rows)

    # ── Pairwise overlap ────────────────────────────────────────────────
    pair_rows = []
    for a, b in combinations(ALL_SOURCES, 2):
        col_a = f"in_{a}"
        col_b = f"in_{b}"
        if col_a in coverage_df.columns and col_b in coverage_df.columns:
            set_a = set(coverage_df[coverage_df[col_a]]["canonical_server_id"])
            set_b = set(coverage_df[coverage_df[col_b]]["canonical_server_id"])
            inter = len(set_a & set_b)
            union = len(set_a | set_b)
            jaccard = inter / union if union else 0.0
        else:
            inter = 0
            union = 0
            jaccard = 0.0
        pair_rows.append({
            "source_a": a,
            "source_b": b,
            "intersection": inter,
            "union": union,
            "jaccard": round(jaccard, 4),
        })
    pair_overlap = pd.DataFrame(pair_rows)

    return coverage_df, overlap_summary, pair_overlap
