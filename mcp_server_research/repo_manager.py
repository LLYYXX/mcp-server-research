"""Repository deduplication, normalisation, cloning, caching, and checkpointing."""

from __future__ import annotations

import json
import logging
import random
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_GITHUB_RE = re.compile(
    r"https?://github\.com/([\w.\-]+)/([\w.\-]+)", re.IGNORECASE
)


def normalize_repo_url(url: str) -> str:
    """Canonical form: https://github.com/owner/repo (lowercase, no .git)."""
    if not url:
        return ""
    url = url.strip().rstrip("/")
    m = _GITHUB_RE.search(url)
    if m:
        owner = m.group(1).lower()
        repo = m.group(2).lower().removesuffix(".git")
        return f"https://github.com/{owner}/{repo}"
    return url


def repo_cache_path(url: str, cache_dir: Path) -> Path:
    """Derive local cache path from a repo URL."""
    norm = normalize_repo_url(url)
    m = _GITHUB_RE.search(norm)
    if m:
        return cache_dir / f"{m.group(1)}__{m.group(2)}"
    safe = re.sub(r"[^\w]", "_", norm)
    return cache_dir / safe


def tree_has_source_files(repo_path: Path) -> bool:
    """True if *repo_path* contains at least one scannable source file."""
    from .file_iter import iter_source_files

    it = iter(iter_source_files(repo_path))
    try:
        next(it)
        return True
    except StopIteration:
        return False


def _canonical_id(rec: dict[str, Any]) -> str:
    """Derive a dedup key: repo_url > package_url > homepage_url > name."""
    for field in ("repo_url", "package_url", "homepage_url"):
        val = str(rec.get(field, "") or "").strip()
        if val:
            return val.lower().rstrip("/")
    name = str(rec.get("name", "") or "").strip().lower()
    return name


def merge_and_deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge records by normalised repo URL (or fallback key), combining metadata."""
    by_key: dict[str, dict[str, Any]] = {}

    for rec in records:
        raw_url = str(rec.get("repo_url", "") or "")
        norm = normalize_repo_url(raw_url)

        # Primary key: normalised repo_url; fallback: package_url / name
        key = norm if norm else _canonical_id(rec)
        if not key:
            continue

        if key in by_key:
            existing = by_key[key]
            for field in ("name", "description", "language", "stars", "tags",
                          "package_url", "homepage_url", "repo_url"):
                if not existing.get(field) and rec.get(field):
                    existing[field] = rec[field]
            for ds_field in ("source_datasets", "source_registries"):
                old = set(filter(None, str(existing.get(ds_field, "")).split(";")))
                new = set(filter(None, str(rec.get(ds_field, "")).split(";")))
                merged = sorted(old | new)
                if merged:
                    existing[ds_field] = ";".join(merged)
            if rec.get("source_tier") == "A":
                existing["source_tier"] = "A"
        else:
            entry = {**rec}
            if norm:
                entry["repo_url"] = norm
            by_key[key] = entry

    with_url = sum(1 for v in by_key.values() if v.get("repo_url"))
    without_url = len(by_key) - with_url
    logger.info(
        "Merge: %d input records → %d unique servers (%d with repo URL, %d without)",
        len(records), len(by_key), with_url, without_url,
    )
    return list(by_key.values())


def stratified_sample_by_tier(
    tier_a_records: list[dict[str, Any]],
    tier_b_records: list[dict[str, Any]],
    *,
    tier_a_target: int = 500,
    tier_b_target: int = 500,
    seed: int = 42,
    exclude_overlap_url_in_b: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Sample Tier A then Tier B repos with URLs; dedupe within each tier independently.

    If ``exclude_overlap_url_in_b`` is True, Tier B excludes normalised URLs already
    sampled in Tier A (extra B replacements are drawn from the remaining Tier B pool).
    """
    rng = random.Random(seed)

    merged_a = merge_and_deduplicate(tier_a_records)
    merged_b = merge_and_deduplicate(tier_b_records)

    pool_a = [r for r in merged_a if str(r.get("repo_url") or "").strip()]
    pool_b = [r for r in merged_b if str(r.get("repo_url") or "").strip()]

    meta: dict[str, Any] = {
        "tier_a_loaded_unique_with_url": len(pool_a),
        "tier_a_target": tier_a_target,
        "tier_b_loaded_unique_with_url": len(pool_b),
        "tier_b_target": tier_b_target,
        "tier_a_shortfall_below_target": max(0, tier_a_target - len(pool_a)),
    }

    n_a_take = min(tier_a_target, len(pool_a))
    sample_a = rng.sample(pool_a, n_a_take) if n_a_take > 0 else []
    urls_a = {normalize_repo_url(str(r.get("repo_url", ""))) for r in sample_a}

    if exclude_overlap_url_in_b and urls_a:
        remainder_b = [
            r for r in pool_b
            if normalize_repo_url(str(r.get("repo_url", ""))) not in urls_a
        ]
        overlap_excluded_from_b_pool = len(pool_b) - len(remainder_b)
    else:
        remainder_b = list(pool_b)
        overlap_excluded_from_b_pool = 0

    meta["overlap_urls_excluded_from_tier_b_pool"] = overlap_excluded_from_b_pool
    meta["tier_b_pool_after_exclude_a_urls"] = len(remainder_b)
    meta["tier_b_shortfall_below_target"] = max(0, tier_b_target - len(remainder_b))

    n_b_take = min(tier_b_target, len(remainder_b))
    sample_b = rng.sample(remainder_b, n_b_take) if n_b_take > 0 else []

    meta.update({
        "tier_a_sampled": len(sample_a),
        "tier_b_sampled": len(sample_b),
        "combined_sample_rows": len(sample_a) + len(sample_b),
    })

    logger.info(
        "Stratified sample: Tier A %d/%d (pool URLs=%d) + Tier B %d/%d (pool=%d)",
        len(sample_a), tier_a_target, len(pool_a),
        len(sample_b), tier_b_target, len(remainder_b),
    )
    return sample_a + sample_b, meta


def sample_repos(
    records: list[dict[str, Any]],
    sample_from: str | None = None,
    sample_size: int = 0,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Optionally filter by source and sample reproducibly."""
    pool = records
    if sample_from:
        pool = [
            r for r in records
            if sample_from in str(r.get("source_datasets", ""))
            or sample_from in str(r.get("source_registries", ""))
        ]
        logger.info("Filtered to source=%s: %d records", sample_from, len(pool))

    if sample_size and sample_size < len(pool):
        rng = random.Random(seed)
        pool = rng.sample(pool, sample_size)
        logger.info("Sampled %d records (seed=%d)", sample_size, seed)

    return pool


def clone_repo(url: str, cache_dir: Path, timeout: int = 120) -> tuple[str, str]:
    """Shallow-clone a repo. Returns (status, error_message).

    status is ``cached`` when an existing ``.git`` was reused (no new clone);
    ``ok`` when a fresh clone succeeded; ``failed`` otherwise.
    """
    dest = repo_cache_path(url, cache_dir)
    if dest.exists() and (dest / ".git").exists():
        return "cached", ""

    dest.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", "--single-branch", url, str(dest)],
            capture_output=True, text=True, timeout=timeout,
        )
        if (dest / ".git").exists():
            return "ok", ""
        return "failed", "clone produced no .git directory"
    except subprocess.TimeoutExpired:
        return "failed", f"clone timed out after {timeout}s"
    except Exception as exc:
        return "failed", str(exc)


def load_checkpoint(results_dir: Path) -> dict[str, dict[str, str]]:
    cp_path = results_dir / "checkpoint.json"
    if cp_path.exists():
        try:
            with open(cp_path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    return {}


def save_checkpoint(results_dir: Path, data: dict) -> None:
    cp_path = results_dir / "checkpoint.json"
    with open(cp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)


def append_roll_manifest(results_dir: Path, normalized_url: str, reason: str) -> None:
    """Append one JSON line (rolling cache eviction bookkeeping)."""
    if not normalized_url:
        return
    results_dir.mkdir(parents=True, exist_ok=True)
    mf = results_dir / "repo_cache_roll_manifest.jsonl"
    line = json.dumps(
        {
            "normalized_repo_url": normalized_url,
            "evicted_at_utc": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
        },
        ensure_ascii=False,
    )
    with open(mf, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def evict_repo_cache_dir(dest: Path) -> None:
    """Remove a clone directory (best-effort)."""
    import shutil

    if dest and dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
