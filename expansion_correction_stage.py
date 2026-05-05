#!/usr/bin/env python3
"""Correction / supplementation stage: probe data sources, optional URL checks (static / HTTP only).

Does not run MCP servers or dynamic MCP invocation.

Writes:
  final_final_claim_handoff/source_acquisition_report.csv
Optional (--probe-automation-urls):
  final_final_claim_handoff/automation_tool_url_probe.csv
  final_final_claim_handoff/supplementation_run_log.txt

Optional (--regenerate-final-handoff): runs build_final_final_handoff.py as subprocess.
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
FINAL_FINAL = ROOT / "final_final_claim_handoff"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def head_or_get_status(url: str, timeout_sec: float = 12.0) -> tuple[int | None, str]:
    if not url or not str(url).strip().startswith(("http://", "https://")):
        return None, "not_an_http_url"
    u = str(url).strip()

    try:
        req = Request(u, method="HEAD")
        with urlopen(req, timeout=timeout_sec) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            return int(code), "ok_head"
    except HTTPError as e:
        ec = int(e.code) if e.code is not None else None
        try:
            r2 = Request(u, method="GET", headers={"Range": "bytes=0-0"})
            with urlopen(r2, timeout=timeout_sec) as resp2:
                gc = int(getattr(resp2, "status", None) or resp2.getcode())
                return gc, f"head_http_{ec}_range_get_ok"
        except BaseException:
            return ec, f"http_error_after_head:{e!s}"
    except URLError as e:
        return None, f"url_error:{getattr(e, 'reason', e)!s}"
    except BaseException as e:
        return None, f"exception:{type(e).__name__}:{e}"


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys = sorted({k for row in rows for k in row})
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_local_registry_file_count(registry_dir: Path) -> tuple[int, str]:
    """Count records from filesystem exports only (no live APIs)."""
    from mcp_server_research.sources.loader import discover_metadata_files, load_file

    n = 0
    parts: list[str] = []
    for fpath in sorted(discover_metadata_files(registry_dir), key=lambda p: p.as_posix())[:180]:
        n += len(load_file(fpath))
        parts.append(fpath.name)
    note = f"parsed_files(up_to180)={'|'.join(parts)}"
    if len(list(discover_metadata_files(registry_dir))) > 180:
        note += ";truncated_discovery_list"
    return n, note


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe-automation-urls", action="store_true")
    ap.add_argument(
        "--registry-max-pages-live",
        type=int,
        default=2,
        help="Page cap for live Official + Smithery fetch (each). Use 0 for full crawl.",
    )
    ap.add_argument("--live-fetch-timeout", type=int, default=35)
    ap.add_argument(
        "--github-token-env",
        default="GITHUB_TOKEN",
        help="Env var holding optional Bearer token for registry APIs.",
    )
    ap.add_argument("--regenerate-final-handoff", action="store_true")
    args = ap.parse_args()

    token = os.environ.get(args.github_token_env) or os.environ.get("GITHUB_TOKEN")
    FINAL_FINAL.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []

    # MCPCorpus
    mcp_dir, mcp_file = os.environ.get("MCPCorpus_DIR"), os.environ.get("MCPCorpus_FILE")
    try:
        from mcp_server_research.sources.mcpcorpus import load_mcpcorpus

        rec = load_mcpcorpus(mcp_dir, mcp_file)
        st = "ok" if rec else ("partial_env_path_no_records" if (mcp_dir or mcp_file) else "not_configured")
        fr = "" if rec or st == "partial_env_path_no_records" else ""
        if st == "not_configured":
            fr = "MCPCorpus_DIR_and_MCPCorpus_FILE_unset"
        rows.append(
            {
                "source_id": "mcpcorpus",
                "attempted_at_utc": utc_now_iso(),
                "status": st,
                "record_count_estimate": len(rec),
                "path_or_endpoint": str(mcp_file or mcp_dir or ""),
                "failure_reason": fr,
                "notes": "Tier A corpus; hydrate via env vars.",
            },
        )
    except Exception as exc:
        rows.append(
            {
                "source_id": "mcpcorpus",
                "attempted_at_utc": utc_now_iso(),
                "status": "error",
                "record_count_estimate": 0,
                "path_or_endpoint": str(mcp_file or mcp_dir or ""),
                "failure_reason": repr(exc),
                "notes": "",
            },
        )

    # MCPZoo
    zp, zf = os.environ.get("MCPZOO_DIR"), os.environ.get("MCPZOO_FILE")
    try:
        from mcp_server_research.sources.mcpzoo import load_mcpzoo

        zk, _ = load_mcpzoo(zp, zf)
        st = "ok" if zk else ("partial_env_path_no_records" if (zp or zf) else "not_configured")
        fr = "MCPZOO_DIR_and_MCPZOO_FILE_unset" if st == "not_configured" else ""
        rows.append(
            {
                "source_id": "mcpzoo",
                "attempted_at_utc": utc_now_iso(),
                "status": st,
                "record_count_estimate": len(zk),
                "path_or_endpoint": str(zp or zf or ""),
                "failure_reason": fr,
                "notes": "Tier A zoo.",
            },
        )
    except Exception as exc:
        rows.append(
            {
                "source_id": "mcpzoo",
                "attempted_at_utc": utc_now_iso(),
                "status": "error",
                "record_count_estimate": 0,
                "path_or_endpoint": f"{zp}:{zf}",
                "failure_reason": repr(exc),
                "notes": "",
            },
        )

    # MCP-Universe
    ux = os.environ.get("MCP_UNIVERSE_DIR")
    try:
        from mcp_server_research.sources.universe import load_universe

        ue = load_universe(ux)
        st = "ok_external_dir" if ux and ue else "ok_builtin_list"
        fr = ""
        if not ue:
            st = "empty"
            fr = "load_universe_returned_no_rows"
        rows.append(
            {
                "source_id": "mcp_universe",
                "attempted_at_utc": utc_now_iso(),
                "status": st,
                "record_count_estimate": len(ue),
                "path_or_endpoint": ux or "builtin_benchmark_list_in_code",
                "failure_reason": fr,
                "notes": "",
            },
        )
    except Exception as exc:
        rows.append(
            {
                "source_id": "mcp_universe",
                "attempted_at_utc": utc_now_iso(),
                "status": "error",
                "record_count_estimate": 0,
                "path_or_endpoint": str(ux or ""),
                "failure_reason": repr(exc),
                "notes": "",
            },
        )

    # Local registry export dir (filesystem only counts)
    reg_env = os.environ.get("REGISTRY_EXPORT_DIR")
    reg_dir = Path(reg_env) if reg_env else ROOT / "registry_exports"
    if reg_dir.is_dir():
        try:
            cnt, note = load_local_registry_file_count(reg_dir)
            rows.append(
                {
                    "source_id": "local_registry_export_files_only",
                    "attempted_at_utc": utc_now_iso(),
                    "status": "ok" if cnt else "empty_exports",
                    "record_count_estimate": cnt,
                    "path_or_endpoint": str(reg_dir.resolve()),
                    "failure_reason": ""
                    if cnt
                    else "no_records_parsed_under_discover_metadata_files",
                    "notes": note,
                },
            )
        except Exception as exc:
            rows.append(
                {
                    "source_id": "local_registry_export_files_only",
                    "attempted_at_utc": utc_now_iso(),
                    "status": "error",
                    "record_count_estimate": 0,
                    "path_or_endpoint": str(reg_dir.resolve()),
                    "failure_reason": repr(exc),
                    "notes": "",
                },
            )
    else:
        rows.append(
            {
                "source_id": "local_registry_export_files_only",
                "attempted_at_utc": utc_now_iso(),
                "status": "missing_directory",
                "record_count_estimate": 0,
                "path_or_endpoint": str(reg_dir.resolve()),
                "failure_reason": "directory_not_present_set_REGISTRY_EXPORT_DIR_or_add_registry_exports",
                "notes": "",
            },
        )

    # Live Official registry
    try:
        from mcp_server_research.sources import registry as regmod

        off = regmod._fetch_official_registry(
            token,
            max_pages=args.registry_max_pages_live,
            request_timeout=args.live_fetch_timeout,
        )
        rows.append(
            {
                "source_id": "live_official_registry_rest",
                "attempted_at_utc": utc_now_iso(),
                "status": "ok" if len(off) else "empty_or_http_block",
                "record_count_estimate": len(off),
                "path_or_endpoint": "https://registry.modelcontextprotocol.io/v0.1/servers",
                "failure_reason": ""
                if len(off)
                else "zero_rows_check_network_or_auth_logs",
                "notes": f"max_pages_live={args.registry_max_pages_live};0_means_full_crawl_per_loader",
            },
        )
    except Exception as exc:
        rows.append(
            {
                "source_id": "live_official_registry_rest",
                "attempted_at_utc": utc_now_iso(),
                "status": "error",
                "record_count_estimate": 0,
                "path_or_endpoint": "https://registry.modelcontextprotocol.io/v0.1/servers",
                "failure_reason": repr(exc),
                "notes": "",
            },
        )

    # Live Smithery
    try:
        from mcp_server_research.sources import registry as regmod

        sm = regmod._fetch_smithery(
            token,
            max_pages=args.registry_max_pages_live,
            request_timeout=args.live_fetch_timeout,
        )
        rows.append(
            {
                "source_id": "live_smithery_rest",
                "attempted_at_utc": utc_now_iso(),
                "status": "ok" if len(sm) else "empty_or_http_block",
                "record_count_estimate": len(sm),
                "path_or_endpoint": "https://api.smithery.ai/servers",
                "failure_reason": "" if len(sm) else "zero_rows_check_network",
                "notes": f"max_pages_live={args.registry_max_pages_live};0_means_full_crawl_per_loader",
            },
        )
    except Exception as exc:
        rows.append(
            {
                "source_id": "live_smithery_rest",
                "attempted_at_utc": utc_now_iso(),
                "status": "error",
                "record_count_estimate": 0,
                "path_or_endpoint": "https://api.smithery.ai/servers",
                "failure_reason": repr(exc),
                "notes": "",
            },
        )

    rows.append(
        {
            "source_id": "_supplementation_metadata",
            "attempted_at_utc": utc_now_iso(),
            "status": "informational",
            "record_count_estimate": 0,
            "path_or_endpoint": str(Path(__file__).resolve()),
            "failure_reason": "",
            "notes": (
                f"Live fetch row counts above used registry_max_pages_live={args.registry_max_pages_live} "
                "(each API). Values are partial when max_pages_live>0. Use 0 for full crawl matching "
                "pipeline default unlimited; rerun stricter/smokier budgets by CLI."
            ),
        },
    )


    write_csv(FINAL_FINAL / "source_acquisition_report.csv", rows)

    (FINAL_FINAL / "supplementation_run_log.txt").write_text(
        f"{utc_now_iso()}\nargv={' '.join(sys.argv)}\ngithub_token_env_set={bool(token)}\n",
        encoding="utf-8",
    )

    if args.probe_automation_urls:
        csv_in = FINAL_FINAL / "automation_tool_pipeline_dataset_verified.csv"
        fb = ROOT / "final_strong_claim_handoff" / "automation_tool_pipeline_dataset_final.csv"
        path_csv = csv_in if csv_in.exists() else fb
        import pandas as pd

        df = pd.read_csv(path_csv, low_memory=False)
        url_key = "evidence_url" if "evidence_url" in df.columns else "source_url"
        probs: list[dict[str, Any]] = []
        for _, r in df.iterrows():
            u = str(r.get(url_key, "") or "").strip()
            code, detail = head_or_get_status(u)
            probs.append(
                {
                    "tool_name": r.get("tool_name"),
                    "url_probe": u,
                    "http_status_last": "" if code is None else code,
                    "probe_detail": detail,
                    "verified_strength": r.get(
                        "evidence_strength_verified",
                        r.get("evidence_strength", ""),
                    ),
                },
            )
        write_csv(FINAL_FINAL / "automation_tool_url_probe.csv", probs)

    if args.regenerate_final_handoff:
        subprocess.run(
            [sys.executable, str(ROOT / "build_final_final_handoff.py")],
            cwd=str(ROOT),
            check=False,
        )


if __name__ == "__main__":
    main()
