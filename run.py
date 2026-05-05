#!/usr/bin/env python3
"""Entry point for the MCP Server Research Pipeline."""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pandas as pd
from tqdm import tqdm

from mcp_server_research.cli import parse_args
from mcp_server_research.sources.mcpcorpus import load_mcpcorpus
from mcp_server_research.sources.mcpzoo import load_mcpzoo
from mcp_server_research.sources.universe import load_universe, build_universe_case_studies
from mcp_server_research.sources.registry import load_registries
from mcp_server_research.sources.github_enrichment import enrich_with_github
from mcp_server_research.repo_manager import (
    append_roll_manifest,
    clone_repo,
    evict_repo_cache_dir,
    load_checkpoint,
    merge_and_deduplicate,
    normalize_repo_url,
    repo_cache_path,
    sample_repos,
    save_checkpoint,
    stratified_sample_by_tier,
    tree_has_source_files,
)
from mcp_server_research.analyzers import run_all_analyzers
from mcp_server_research.classifier import classify
from mcp_server_research.pipeline_analyzer import (
    build_pipeline_results,
    merge_keyword_scan_into_repo_dir,
)
from mcp_server_research.coverage import build_coverage_report
from mcp_server_research.output import generate_all_outputs
from mcp_server_research.rest_api_backed_analyzer_v2 import (
    analyze_rest_api_backed_v2,
)


class _AnalysisTimeout(Exception):
    pass


def setup_logging(results_dir: Path) -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    log_path = results_dir / "analysis_log.txt"
    handlers = [
        logging.FileHandler(log_path, mode="a", encoding="utf-8"),
        logging.StreamHandler(sys.stderr),
    ]
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def _run_analysis_with_timeout(
    repo_path: Path, timeout_sec: int
) -> dict[str, Any]:
    """Run all analyzers with a bounded wait (threading; safe under parallel pools)."""
    if timeout_sec <= 0:
        return run_all_analyzers(repo_path)

    holder: dict[str, Any] = {}
    exc_box: list[BaseException] = []

    def _runner() -> None:
        try:
            holder["res"] = run_all_analyzers(repo_path)
        except BaseException as exc:  # noqa: BLE001
            exc_box.append(exc)

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=timeout_sec)
    if t.is_alive():
        raise _AnalysisTimeout("analysis timed out")
    if exc_box:
        raise exc_box[0]
    return holder["res"]


def _empty_classification_row() -> dict[str, Any]:
    return {
        "classification": "",
        "classification_score": "",
        "classification_reasons": "",
        "_api_score": "",
        "_native_score": "",
    }


def _normalize_clone_status(raw: str, has_git: bool, has_sources: bool) -> str:
    """Align clone_status with how sources were obtained for analysis."""
    if not has_sources:
        return raw if raw else "skipped"
    if has_git:
        if raw == "failed":
            return "cached"
        if raw in ("ok", "cached"):
            return raw
        if raw == "skipped":
            return "cached"
        return raw if raw else "cached"
    return "source_available_no_git"


def main() -> None:
    args = parse_args()
    results_dir = Path(args.results_dir)
    setup_logging(results_dir)
    logger = logging.getLogger("pipeline")
    start = time.time()

    metadata_only = args.metadata_only
    skip_clone = args.skip_clone or metadata_only
    clone_timeout = args.clone_timeout
    analysis_timeout = args.analysis_timeout
    registry_request_timeout = args.registry_request_timeout

    logger.info(
        "Mode: %s | clone_timeout=%ds | analysis_timeout=%ds | registry_request_timeout=%ds",
        "metadata-only" if metadata_only else ("skip-clone" if skip_clone else "full"),
        clone_timeout, analysis_timeout, registry_request_timeout,
    )

    # ── 1. Load data sources ────────────────────────────────────────────
    logger.info("Loading data sources …")
    mcpcorpus_records = load_mcpcorpus(args.mcpcorpus_dir, args.mcpcorpus_file)
    mcpzoo_records, mcpzoo_subsets = load_mcpzoo(args.mcpzoo_dir, args.mcpzoo_file)
    universe_records = load_universe(args.mcp_universe_dir)
    registry_records = load_registries(
        args.registry_input_dir, args.github_token,
        max_pages=args.registry_max_pages,
        request_timeout=registry_request_timeout,
    )

    extras: list[dict[str, Any]] = []
    extra_path_str = getattr(args, "extra_records_jsonl", None)
    if extra_path_str:
        xp = Path(extra_path_str)
        if xp.is_file():
            from mcp_server_research.sources.loader import load_file

            extras = load_file(xp)
            logger.info("Merged %d extra records from JSON/JSONL: %s", len(extras), xp)

    logger.info(
        "Loaded: MCPCorpus=%d  MCPZoo=%d  Universe=%d  Registries=%d extra=%d",
        len(mcpcorpus_records), len(mcpzoo_records),
        len(universe_records), len(registry_records), len(extras),
    )

    all_records = mcpcorpus_records + mcpzoo_records + universe_records + registry_records + extras
    stratification_meta: dict[str, Any] | None = None

    tier_a_sources = mcpcorpus_records + mcpzoo_records + universe_records
    tier_b_sources = registry_records

    if args.stratified:
        sampled, stratification_meta = stratified_sample_by_tier(
            tier_a_sources,
            tier_b_sources,
            tier_a_target=args.tier_a_target,
            tier_b_target=args.tier_b_target,
            seed=args.seed,
        )
        merged_n = len(merge_and_deduplicate(all_records))
        logger.info("After full merge (reference): %d unique servers", merged_n)
    else:
        merged = merge_and_deduplicate(all_records)
        logger.info("After dedup: %d unique servers", len(merged))

        # ── 3. Sample ───────────────────────────────────────────────────────
        sampled = sample_repos(
            merged,
            sample_from=args.sample_from,
            sample_size=args.sample_size,
            seed=args.seed,
        )
    if args.max_repos and len(sampled) > args.max_repos:
        sampled = sampled[: args.max_repos]
    logger.info("Repos to process: %d", len(sampled))

    # ── metadata-only: emit rows without clone/analysis ─────────────────
    repo_results: list[dict] = []
    repos_cache = Path(args.repos_cache)
    repos_cache.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(results_dir)

    pipeline_keyword_hits: dict[str, list[str]] = {}

    if metadata_only:
        logger.info("Metadata-only mode: skipping clone and static analysis.")
        for rec in sampled:
            repo_results.append({
                "repo_url": rec.get("repo_url", ""),
                "repo_name": rec.get("repo_name", rec.get("name", "")),
                "source_tier": rec.get("source_tier", ""),
                "source_datasets": rec.get("source_datasets", ""),
                "source_registries": rec.get("source_registries", ""),
                "language": rec.get("language", ""),
                "stars": rec.get("stars", ""),
                "description": rec.get("description", ""),
                "clone_status": "metadata_only",
                "analysis_status": "metadata_only",
            })
    else:
        # ── 4. GitHub enrichment ────────────────────────────────────────
        if args.github_token and not skip_clone:
            logger.info("Enriching metadata via GitHub API …")
            sampled = enrich_with_github(sampled, args.github_token)

        chk_lock = threading.Lock()
        rolling_enabled = (
            bool(getattr(args, "rolling_repo_cache", False))
            and not skip_clone
            and not getattr(args, "analyze_local_only", False)
        )
        pipeline_kw_lock = threading.Lock()

        logger.info("rolling_repo_cache=%s", rolling_enabled)

        # ── 5. Clone ────────────────────────────────────────────────────
        if not skip_clone and not rolling_enabled:
            logger.info("Cloning repositories (workers=%d, timeout=%ds) …",
                        args.max_workers, clone_timeout)
            clone_targets = [
                r for r in sampled
                if r.get("repo_url")
                and checkpoint.get(str(r["repo_url"]), {}).get("clone_status")
                not in ("ok", "cached")
            ]
            with ThreadPoolExecutor(max_workers=args.max_workers) as pool:
                futures = {
                    pool.submit(clone_repo, r["repo_url"], repos_cache,
                                timeout=clone_timeout): r
                    for r in clone_targets
                }
                for fut in tqdm(as_completed(futures), total=len(futures),
                                desc="Cloning"):
                    rec = futures[fut]
                    url = rec["repo_url"]
                    try:
                        status, msg = fut.result()
                        checkpoint[url] = {"clone_status": status,
                                           "error_message": msg}
                    except Exception as exc:
                        checkpoint[url] = {"clone_status": "failed",
                                           "error_message": str(exc)}
                    save_checkpoint(results_dir, checkpoint)

        # ── 6. Analyse ──────────────────────────────────────────────────
        logger.info("Running static analysis (timeout=%ds) …", analysis_timeout)
        analyse_targets = sampled if not args.analyze_local_only else [
            r for r in sampled
            if repo_cache_path(r.get("repo_url", ""), repos_cache).exists()
        ]

        analysis_timeouts = 0

        def _analyse_one(rec: dict[str, Any]) -> tuple[int, dict[str, Any], int]:
            """Return (preserved index, analysis row, timeout increment)."""
            idx = rec["_sc_index"]
            del rec["_sc_index"]
            url_raw = rec.get("repo_url", "")
            url = (
                ""
                if url_raw is None or (isinstance(url_raw, float) and pd.isna(url_raw))
                else str(url_raw).strip()
            )
            row: dict[str, Any] = {
                "repo_url": url if url else None,
                "repo_name": rec.get("repo_name", rec.get("name", "")),
                "source_tier": rec.get("source_tier", ""),
                "source_datasets": rec.get("source_datasets", ""),
                "source_registries": rec.get("source_registries", ""),
                "language": rec.get("language", ""),
                "stars": rec.get("stars", ""),
                "description": rec.get("description", ""),
            }
            if not url:
                row["clone_status"] = "skipped"
                row["analysis_status"] = "not_analyzed"
                row.update(_empty_classification_row())
                return idx, row, 0

            timeouts_here = 0
            rpath = repo_cache_path(url, repos_cache)
            try:
                if not skip_clone and rolling_enabled:
                    if not (rpath.exists() and (rpath / ".git").exists()):
                        st, msg = clone_repo(
                            url, repos_cache, timeout=clone_timeout
                        )
                        with chk_lock:
                            prev = dict(checkpoint.get(url, {}))
                            prev["clone_status"] = st
                            prev["error_message"] = msg
                            checkpoint[url] = prev
                            save_checkpoint(results_dir, checkpoint)

                cp = checkpoint.get(url, {}) or checkpoint.get(url_raw, {})
                raw_clone = str(cp.get("clone_status", "skipped") or "skipped")

                has_git = rpath.exists() and (rpath / ".git").exists()
                has_sources = rpath.exists() and tree_has_source_files(rpath)

                if not has_sources:
                    row["clone_status"] = raw_clone
                    row["analysis_status"] = "not_analyzed"
                    row.update(_empty_classification_row())
                    return idx, row, timeouts_here

                row["clone_status"] = _normalize_clone_status(
                    raw_clone, has_git, has_sources
                )

                try:
                    features = _run_analysis_with_timeout(
                        rpath, analysis_timeout
                    )
                    row.update(features)
                    row["analysis_status"] = "ok"
                    classification = classify(row)
                    row.update(classification)
                    try:
                        row.update(analyze_rest_api_backed_v2(rpath))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "analyze_rest_api_backed_v2 failed for %s: %s",
                            url,
                            exc,
                        )
                except _AnalysisTimeout:
                    timeouts_here = 1
                    logger.warning(
                        "Analysis timed out for %s after %ds",
                        url,
                        analysis_timeout,
                    )
                    row["analysis_status"] = "timeout"
                    row["error_message"] = (
                        f"analysis timed out after {analysis_timeout}s"
                    )
                    row.update(_empty_classification_row())
                except Exception as exc:
                    logger.warning("Analysis failed for %s: %s", url, exc)
                    row["analysis_status"] = "failed"
                    row["error_message"] = str(exc)
                    row.update(_empty_classification_row())
            finally:
                if rolling_enabled and not skip_clone:
                    rp = repo_cache_path(url, repos_cache)
                    if rp.exists():
                        if tree_has_source_files(rp):
                            with pipeline_kw_lock:
                                merge_keyword_scan_into_repo_dir(
                                    rp, pipeline_keyword_hits
                                )
                        evict_repo_cache_dir(rp)
                        append_roll_manifest(
                            results_dir,
                            normalize_repo_url(url),
                            f"post_analyse:{row.get('analysis_status', '?')}",
                        )

            return idx, row, timeouts_here

        indexed_targets: list[dict[str, Any]] = []
        for i, r in enumerate(analyse_targets):
            rr = dict(r)
            rr["_sc_index"] = i
            indexed_targets.append(rr)

        by_idx: dict[int, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=args.max_workers) as pool:
            futures = [pool.submit(_analyse_one, rec) for rec in indexed_targets]
            for fut in tqdm(
                as_completed(futures),
                total=len(futures),
                desc="Analysing",
            ):
                idx, row, to_inc = fut.result()
                analysis_timeouts += to_inc
                by_idx[idx] = row

        repo_results.extend(by_idx[k] for k in sorted(by_idx.keys()))

        if analysis_timeouts:
            logger.info("Analysis timeouts: %d", analysis_timeouts)

    # ── 7. Pipeline analysis ────────────────────────────────────────────
    kw_arg = pipeline_keyword_hits if pipeline_keyword_hits else None
    pipeline_results = build_pipeline_results(
        args.manual_tool_pipeline_file,
        repos_cache,
        pre_scanned_keyword_hits=kw_arg,
    )

    # ── 8. Universe case studies ────────────────────────────────────────
    universe_cases = build_universe_case_studies(universe_records, repo_results)

    # ── 9. Coverage ─────────────────────────────────────────────────────
    coverage_df, overlap_summary, pair_overlap = build_coverage_report(
        all_records, repo_results
    )

    # ── 10. Outputs ─────────────────────────────────────────────────────
    generate_all_outputs(
        results_dir=results_dir,
        repo_results=repo_results,
        all_records=all_records,
        mcpcorpus_records=mcpcorpus_records,
        mcpzoo_records=mcpzoo_records,
        mcpzoo_subsets=mcpzoo_subsets,
        registry_records=registry_records,
        pipeline_results=pipeline_results,
        universe_cases=universe_cases,
        coverage_df=coverage_df,
        overlap_summary=overlap_summary,
        pair_overlap=pair_overlap,
        stratification_meta=stratification_meta,
    )

    elapsed = time.time() - start
    mode_label = "metadata-only" if metadata_only else (
        "skip-clone" if skip_clone else "full")
    logger.info("Pipeline finished in %.1f s (mode=%s).  Results in %s",
                elapsed, mode_label, results_dir)


if __name__ == "__main__":
    main()
