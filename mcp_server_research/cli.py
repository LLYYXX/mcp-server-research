"""Command-line argument definitions."""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="mcp-server-research",
        description="Data collection and static analysis pipeline for MCP server implementation research.",
    )

    # ── Data sources ────────────────────────────────────────────────────
    src = p.add_argument_group("Data sources")
    src.add_argument("--mcpcorpus-dir", default=None,
                     help="Path to a local MCPCorpus directory.")
    src.add_argument("--mcpcorpus-file", default=None,
                     help="Path to a single MCPCorpus metadata file (JSON/CSV/Parquet).")
    src.add_argument("--mcpzoo-dir", default=None,
                     help="Path to a local MCPZoo directory.")
    src.add_argument("--mcpzoo-file", default=None,
                     help="Path to a single MCPZoo metadata file.")
    src.add_argument("--mcp-universe-dir", default=None,
                     help="Path to a local MCP-Universe directory.")
    src.add_argument("--registry-input-dir", default=None,
                     help="Directory containing exported registry files (JSON/CSV/YAML/HTML).")
    src.add_argument("--manual-tool-pipeline-file", default=None,
                     help="YAML or CSV file with manual automation toolchain annotations.")
    src.add_argument(
        "--extra-records-jsonl",
        default=None,
        help=(
            "Optional JSONL path: each object is appended to unified records "
            "(repo_url/repo_name/name, source_* fields). Deduplicated in merge phase."
        ),
    )

    # ── Repo management ─────────────────────────────────────────────────
    repo = p.add_argument_group("Repository management")
    repo.add_argument("--repos-cache", default="./repos_cache",
                      help="Directory to cache cloned repositories (default: ./repos_cache).")
    repo.add_argument("--results-dir", default="./results",
                      help="Directory for output files (default: ./results).")
    repo.add_argument("--sample-from", default=None,
                      choices=["mcpcorpus", "mcpzoo", "registries", "all"],
                      help="Restrict sampling to a single source.")
    repo.add_argument("--sample-size", type=int, default=0,
                      help="Number of repos to sample (0 = all).")
    repo.add_argument("--max-repos", type=int, default=0,
                      help="Hard cap on number of repos to process (0 = no cap).")
    repo.add_argument("--seed", type=int, default=42,
                      help="Random seed for reproducible sampling (default: 42).")
    repo.add_argument("--max-workers", type=int, default=4,
                      help="Concurrent workers for cloning/analysis (default: 4).")
    repo.add_argument("--github-token", default=None,
                      help="GitHub personal access token for API enrichment and higher rate limits.")
    repo.add_argument("--registry-max-pages", type=int, default=0,
                      help="Max pages to fetch from each registry API (0 = unlimited).")
    repo.add_argument("--stratified", action="store_true",
                      help=(
                          "Stratified cohort: Tier A (MCPCorpus+MCPZoo+Universe) and Tier B "
                          "(registries/live APIs). Targets set by --tier-a-target / "
                          "--tier-b-target. Overrides --sample-size / --sample-from."
                      ))
    repo.add_argument("--tier-a-target", type=int, default=500,
                      help="Stratified: target count of repos with URLs from Tier A (default: 500).")
    repo.add_argument("--tier-b-target", type=int, default=500,
                      help="Stratified: target count of repos with URLs from Tier B (default: 500).")

    # ── Mode control ─────────────────────────────────────────────────────
    mode = p.add_argument_group("Mode control")
    mode.add_argument("--metadata-only", action="store_true",
                      help="Metadata-only mode: load/merge/dedup data, skip clone & analysis.")
    mode.add_argument("--skip-clone", action="store_true",
                      help="Skip cloning; only analyse already-cached repos.")
    mode.add_argument("--analyze-local-only", action="store_true",
                      help="Only analyse repos that already exist in the cache.")

    repo.add_argument(
        "--rolling-repo-cache",
        action="store_true",
        help=(
            "Per-repo clone→analyse→evict under repos-cache; avoids filling disk "
            "with simultaneous clones (append repo_cache_roll_manifest.jsonl)."
        ),
    )

    # ── Timeout controls ─────────────────────────────────────────────────
    timeout = p.add_argument_group("Timeout controls")
    timeout.add_argument("--clone-timeout", type=int, default=120,
                         help="Per-repo git clone timeout in seconds (default: 120).")
    timeout.add_argument("--analysis-timeout", type=int, default=60,
                         help="Per-repo static analysis timeout in seconds (default: 60).")
    timeout.add_argument("--registry-request-timeout", type=int, default=30,
                         help="HTTP timeout for registry API requests in seconds (default: 30).")

    return p.parse_args(argv)
