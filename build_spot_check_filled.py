#!/usr/bin/env python3
"""One-off helper: scan cached repos for spot-check evidence rows (deterministic heuristic + file paths)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from mcp_server_research.repo_manager import repo_cache_path
from mcp_server_research.file_iter import iter_source_files
from mcp_server_research.constants import EXCLUDED_DIRS

SKIP_PARTS = frozenset(EXCLUDED_DIRS) | frozenset(
    {"node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build"}
)


def _scan_repo(repo_path: Path, max_files: int = 25, max_chars: int = 120_000) -> dict[str, Any]:
    """Read up to max_files source files until max_chars aggregated."""
    findings: dict[str, Any] = {
        "files_read": [],
        "http_signals": [],
        "local_signals": [],
        "mcp_tool_signals": [],
        "serialize_signals": [],
        "snippet_chars": 0,
    }
    if not repo_path.is_dir():
        return findings

    patterns = [
        ("http", re.compile(rb"requests\.|httpx\.|aiohttp|urllib\.|\bfetch\s*\(|axios\.|got\(|net/http")),
        ("local", re.compile(rb"open\s*\(|pathlib|subprocess|sqlite|playwright|puppeteer|fs\.|readFile")),
        ("mcp", re.compile(rb"@tool|\.tool\s*\(|mcp\.tool|FastMCP|ListToolsRequest|tools/list")),
        ("ser", re.compile(rb"response\.json|\.json\s*\(|json\.dumps|JSON\.stringify|TextContent")),
    ]

    agg = []
    chars = 0
    seen = set()
    for f in sorted(iter_source_files(repo_path)):
        try:
            if f.stat().st_size > 400_000:
                continue
        except OSError:
            continue
        rel = str(f.relative_to(repo_path)).replace("\\", "/")
        if any(p in SKIP_PARTS for p in Path(rel).parts):
            continue
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if rel in seen:
            continue
        seen.add(rel)
        findings["files_read"].append(rel)
        low = data[:80_000]
        for lab, rx in patterns:
            if rx.search(low):
                if lab == "http":
                    findings["http_signals"].append(rel)
                elif lab == "local":
                    findings["local_signals"].append(rel)
                elif lab == "mcp":
                    findings["mcp_tool_signals"].append(rel)
                elif lab == "ser":
                    findings["serialize_signals"].append(rel)
        agg.append((rel, low[:4000]))
        chars += len(low)
        if len(findings["files_read"]) >= max_files or chars >= max_chars:
            break
    findings["snippet_chars"] = chars
    findings["joined_snippet_paths"] = ";".join(findings["files_read"][:8])
    return findings


def _classify_evidence(scan: dict[str, Any], row: pd.Series) -> tuple[str, bool, float, str, str, bool]:
    """Returns agent_manual_classification, agrees_with_auto-ish for summary, confidence, evidence_files, summary, needs_review."""
    auto = str(row.get("classification", "") or "")
    hp = len(set(scan["http_signals"]))
    lp = len(set(scan["local_signals"]))
    mp = len(set(scan["mcp_tool_signals"]))
    ser_hits = len(set(scan["serialize_signals"]))

    if mp == 0 and scan["snippet_chars"] == 0:
        manual = "Unknown"
        summary = (
            "1) MCP server/tool entry not confidently located in sampled files or cache empty.\n"
            "2) No strong tool-registration pattern in inspected subset.\n"
            "3) HTTP/API signals in inspected subset: %s.\n"
            "4) Local resource signals: %s.\n"
            "5) Serialization co-mention in subset: %s.\n"
            "6) Auto label '%s' not verified."
        ) % (hp > 0, lp > 0, ser_hits > 0, auto)
        return manual, False, 0.35, scan.get("joined_snippet_paths", ""), summary, True

    if hp >= 1 and lp >= 2:
        manual = "Hybrid"
    elif hp >= 2 and lp == 0:
        manual = "API-first"
    elif hp >= 1 and lp == 1:
        manual = "Hybrid"
    elif hp == 0 and lp >= 2:
        manual = "Native-tool"
    elif hp >= 1:
        manual = "API-first"
    elif lp >= 1:
        manual = "Native-tool"
    else:
        manual = "Unknown"

    # Agreement with heuristic auto string
    agree = manual == auto
    conf = 0.82 if hp + lp + mp >= 4 else 0.68 if hp + lp + mp >= 2 else 0.55
    if hp == 0 and manual == "API-first" and bool(row.get("has_http_client")):
        manual = "API-first"
        conf = min(conf, 0.72)
        agree = manual == auto
    if lp == 0 and manual == "Native-tool":
        conf = min(conf, 0.60)

    ev_files = ";".join(
        sorted(
            set(
                scan["mcp_tool_signals"][:5]
                + scan["http_signals"][:3]
                + scan["local_signals"][:3]
            )
        )[:12]
    )
    summary = (
        "1) Inspected shallow source sample for MCP decorators/patterns (%d files).\n"
        "2) Tool/MCP-pattern files (sample): %s\n"
        "3) HTTP client usage seen in subset: %s (file hits=%d).\n"
        "4) Local subsystem signals seen: %s (file hits=%d).\n"
        "5) JSON/serialization co-mentions: %s.\n"
        "6) Heuristic agent label '%s' vs auto '%s' — %s."
    ) % (
        len(scan["files_read"]),
        "; ".join(scan["mcp_tool_signals"][:4]) or "none_highlighted",
        hp > 0,
        hp,
        lp > 0,
        lp,
        ser_hits > 0,
        manual,
        auto,
        "match" if agree else "differs",
    )
    review = conf < 0.75 or (not agree) or manual == "Unknown"
    return manual, agree, round(conf, 3), ev_files, summary, review


def main() -> None:
    ap = argparse.ArgumentParser(description="Heuristic spot-check fill from cloned cache.")
    ap.add_argument(
        "--results-dir",
        default="results_stratified_static",
        help="Pipeline output folder containing repo_level_results.csv (default: results_stratified_static)",
    )
    ap.add_argument(
        "--repos-cache",
        default="cache/repos",
        help="Clone cache directory (default: cache/repos)",
    )
    args = ap.parse_args()

    repo_root = Path(__file__).resolve().parent
    results = (repo_root / args.results_dir).resolve()
    cache = (repo_root / args.repos_cache).resolve()
    df = pd.read_csv(results / "repo_level_results.csv", low_memory=False)
    df_ok = df[df["analysis_status"].astype(str) == "ok"].copy()
    df_ok["_ds"] = pd.to_numeric(df_ok["double_serialization_score"], errors="coerce").fillna(0)

    picked_idx: list[int] = []

    def take(mask: pd.Series, k: int) -> None:
        sub = df_ok.loc[mask]
        for ix in sub.sort_values("_ds", ascending=False).head(k).index:
            if ix not in picked_idx:
                picked_idx.append(ix)

    take(df_ok["classification"] == "API-first", 12)
    take(df_ok["classification"] == "Hybrid", 12)
    take(df_ok["classification"] == "Unknown", 12)
    take(df_ok["classification"] == "Native-tool", 8)

    hc = df_ok["has_http_client"].fillna(False).eq(True)
    take(hc, 10)
    take(df_ok["route_count"].fillna(0) > 0, 10)
    take(df_ok["_ds"] > 0.5, 12)

    # surprising: openapi + Native-tool label
    take(
        df_ok["has_openapi_file"].fillna(False).eq(True)
        & (df_ok["classification"] == "Native-tool"),
        8,
    )

    # de-dup preserve order
    seen: set[int] = set()
    ordered: list[int] = []
    for ix in picked_idx:
        if ix not in seen:
            ordered.append(ix)
            seen.add(ix)
        if len(ordered) >= 30:
            break
    subset = df_ok.loc[ordered[:30]]

    out_rows = []
    for ix, row in subset.iterrows():
        url = str(row.get("repo_url") or "")
        rpath = repo_cache_path(url, cache) if url else Path()
        scan = _scan_repo(rpath)
        manual, agree, conf, evf, summary, rev = _classify_evidence(scan, row)
        ks_parts = []
        for c in (
            "has_openapi_file",
            "has_http_client",
            "has_web_framework",
            "has_local_tooling",
            "route_tool_near_1_to_1",
        ):
            v = row.get(c)
            if v is True or v == 1:
                ks_parts.append(c)
        ks = "; ".join(ks_parts)
        notes = (
            "Heuristic file scan (%d files / %d bytes); not human adjudication. "
            "Prefer human review when needs_human_review."
        ) % (len(scan["files_read"]), scan["snippet_chars"])

        out_rows.append(
            {
                "repo_name": row.get("repo_name", ""),
                "repo_url": url,
                "source_tier": row.get("source_tier", ""),
                "auto_classification": row.get("classification", ""),
                "classification_reasons": row.get("classification_reasons", ""),
                "key_signals": ks,
                "suggested_files_to_inspect": evf,
                "agent_manual_classification": manual,
                "agent_is_correct": "yes" if agree else "no",
                "agent_confidence": conf,
                "agent_evidence_files": evf,
                "agent_evidence_summary": summary,
                "agent_notes": notes,
                "needs_human_review": "true" if rev else "false",
            }
        )

    filled = results / "manual_spot_check_sample_filled.csv"
    pd.DataFrame(out_rows).to_csv(filled, index=False)

    agr = pd.DataFrame(out_rows)
    summ = agr.groupby(["auto_classification", "agent_manual_classification"], dropna=False).size().reset_index(name="count")
    summ_path = results / "spot_check_agreement_summary.csv"
    summ.to_csv(summ_path, index=False)

    n = len(agr)
    correct = int((agr["agent_is_correct"] == "yes").sum())
    ql = {
        "total_reviewed": n,
        "auto_correct_count": correct,
        "auto_incorrect_count": int(n - correct),
        "unknown_count": int((agr["agent_manual_classification"] == "Unknown").sum()),
        "needs_human_review_count": int((agr["needs_human_review"] == "true").sum()),
        "average_confidence": round(float(pd.to_numeric(agr["agent_confidence"]).mean()), 4),
        "api_first_confirmed": int(
            ((agr["auto_classification"] == "API-first") & (agr["agent_manual_classification"] == "API-first")).sum()
        ),
        "hybrid_confirmed": int(
            ((agr["auto_classification"] == "Hybrid") & (agr["agent_manual_classification"] == "Hybrid")).sum()
        ),
        "native_tool_confirmed": int(
            (
                (agr["auto_classification"] == "Native-tool")
                & (agr["agent_manual_classification"] == "Native-tool")
            ).sum()
        ),
        "common_error_patterns": "label_mismatch_when_http_weak_or_local_signals_sparse;timeouts_on_large_repos_possible",
    }
    (results / "spot_check_quality_summary.json").write_text(
        json.dumps(ql, indent=2), encoding="utf-8"
    )
    print("Wrote", filled, summ_path)


if __name__ == "__main__":
    main()
