#!/usr/bin/env python3
"""Acquire MCP metadata from registry APIs, optional MCPCorpus/MCPZoo, and local exports."""

from __future__ import annotations

import json
import os
import re
import subprocess
import traceback
from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse
from urllib.request import Request, urlopen

import pandas as pd

from mcp_server_research.repo_manager import normalize_repo_url


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


GITHUB_RE = re.compile(
    r"https?://github\.com/([\w.\-]+)/([\w.\-]+)",
    re.I,
)
GIT_SSH_RE = re.compile(r"git@github\.com:([\w.\-]+)/([\w.\-]+?)(?:\.git)?$", re.I)


def normalize_repo_url_full(raw: str | None) -> str:
    """Strip git+, query, fragment; handle git@; then repo_manager normalize."""
    if not raw or not str(raw).strip():
        return ""
    u = str(raw).strip()
    if u.startswith("git+"):
        u = u[4:]
    if GIT_SSH_RE.match(u):
        m = GIT_SSH_RE.match(u)
        if m:
            u = f"https://github.com/{m.group(1)}/{m.group(2)}"
    p = urlparse(u)
    p = p._replace(fragment="", query="")
    u = urlunparse(p).rstrip("/")
    return normalize_repo_url(u)


def github_from_text(s: str) -> str:
    m = GITHUB_RE.search(s or "")
    return normalize_repo_url_full(m.group(0)) if m else ""


def is_client_heuristic(name: str, desc: str, tags: str) -> bool:
    blob = f"{name or ''} {desc or ''} {tags or ''}".lower()
    if "mcp client" in blob and "server" not in blob:
        return True
    return "client sdk" in blob and "mcp server" not in blob


def is_server_heuristic(rec: dict[str, Any]) -> bool:
    if rec.get("is_client"):
        return False
    if rec.get("artifact_type") == "client":
        return False
    return True


def flatten_record(
    *,
    source_name: str,
    source_type: str,
    source_tier: str,
    repo_url: str,
    server_name: str,
    description: str,
    tags: str,
    homepage_url: str,
    package_url: str,
    raw_url: str,
    artifact_type: str,
    is_client: bool,
    is_server: bool,
    is_runnable_if_known: bool,
    metadata_only: bool,
    raw_record: dict | None,
) -> dict[str, Any]:
    nurl = normalize_repo_url_full(repo_url) or github_from_text(
        f"{homepage_url} {package_url} {raw_url} {description}",
    )
    sid = f"{source_name}:{hash(nurl or server_name)}"
    return {
        "source_name": source_name,
        "source_type": source_type,
        "source_tier": source_tier,
        "server_id": str(abs(hash(sid)))[:16],
        "server_name": server_name,
        "repo_url": repo_url,
        "normalized_repo_url": nurl,
        "homepage_url": homepage_url or "",
        "package_url": package_url or "",
        "raw_url": raw_url or "",
        "description": description or "",
        "tags": tags or "",
        "artifact_type": artifact_type,
        "is_server": is_server,
        "is_client": is_client,
        "is_runnable_if_known": is_runnable_if_known,
        "metadata_only": metadata_only,
        "raw_record": json.dumps(raw_record or {}, ensure_ascii=False)[:8000],
    }


def to_pipeline_row(flat: dict[str, Any]) -> dict[str, Any]:
    """Shape for run.py merge."""
    reg = flat["source_name"]
    tier = flat["source_tier"]
    datasets = ""
    if "mcpcorpus" in reg:
        datasets = "mcpcorpus"
    if "mcpzoo" in reg:
        datasets = (datasets + ";mcpzoo").strip(";")
    ds = flat.get("source_datasets") if "source_datasets" in flat else datasets
    out = {
        "repo_url": flat.get("normalized_repo_url") or normalize_repo_url_full(flat.get("repo_url")),
        "repo_name": flat.get("server_name") or flat.get("repo_url") or "",
        "name": flat.get("server_name") or "",
        "source_tier": tier,
        "source_datasets": ds or "",
        "source_registries": reg if tier == "B" or "registry" in flat.get("source_type", "") else "",
        "description": flat.get("description", ""),
    }
    # dataset-style sources use source_datasets slot
    if tier == "A" and not out["source_datasets"]:
        out["source_datasets"] = reg
        out["source_registries"] = ""
    if tier == "B" and not out["source_registries"]:
        out["source_registries"] = reg
    return out


def try_huggingface_mcpcorpus(out_dir: Path) -> tuple[int, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        from datasets import load_dataset  # type: ignore

        for did in ("Snak1nya/MCPCorpus", "snakinya/MCPCorpus", "Snakinya/MCPCorpus"):
            try:
                ds = load_dataset(did, trust_remote_code=True)
                path = out_dir / "mcpcorpus_hf_all_splits.jsonl"
                n = 0
                with path.open("w", encoding="utf-8") as fh:
                    for split in ds:
                        for row in ds[split]:
                            if not isinstance(row, dict):
                                row = dict(row)
                            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                            n += 1
                return n, f"hf_dataset_ok:{did}:{path}"
            except Exception:
                continue
        return 0, "hf_all_ids_failed"
    except Exception as exc:
        return 0, f"huggingface_import_or_load_error:{exc!r}"


def try_git_clone_corpus(out_dir: Path) -> tuple[int, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "_git_mcpcorpus"
    if (target / ".git").exists():
        return 0, "git_clone_already_present"
    url = "https://github.com/Snakinya/MCPCorpus"
    cmd = ["git", "clone", "--depth", "1", url, str(target)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=600, text=True)
        return 1, "git_clone_ok:" + str(target)
    except Exception as exc:
        return 0, f"git_clone_failed:{exc!r}"


def scan_tree_for_server_rows(
    root: Path,
    source_name: str,
    source_type: str,
    source_tier: str,
) -> tuple[list[dict[str, Any]], int]:
    """Return (rows, damaged_json_skipped_count)."""
    from mcp_server_research.sources.loader import discover_metadata_files, load_file

    rows: list[dict[str, Any]] = []
    if not root.is_dir():
        return rows, 0

    damaged = 0
    for fp in discover_metadata_files(root)[:500]:
        try:
            chunk = load_file(fp)
        except Exception:
            damaged += 1
            continue
        for rec in chunk:
            if not isinstance(rec, dict):
                continue

            ru = (
                str(rec.get("repo_url") or rec.get("github_url") or rec.get("url") or "")
                .strip()
                or github_from_text(json.dumps(rec, ensure_ascii=False)[:20000])
            )

            nm = str(rec.get("name") or rec.get("title") or rec.get("server_name") or "")
            desc = str(rec.get("description") or rec.get("summary") or "")
            tags = str(rec.get("tags") or rec.get("categories") or "")
            client = is_client_heuristic(nm, desc, tags)

            rows.append(
                flatten_record(
                    source_name=source_name,
                    source_type=source_type,
                    source_tier=source_tier,
                    repo_url=ru,
                    server_name=nm,
                    description=desc[:2000],
                    tags=tags[:2000],
                    homepage_url=str(rec.get("homepage_url") or rec.get("homepage") or ""),
                    package_url=str(rec.get("package_url") or rec.get("npm") or rec.get("pypi") or ""),
                    raw_url=str(rec.get("package_url") or rec.get("homepage") or ru),
                    artifact_type="server" if not client else "client",
                    is_client=client,
                    is_server=not client,
                    is_runnable_if_known=bool(rec.get("runnable") or rec.get("interactable")),
                    metadata_only=True,
                    raw_record=rec,
                ),
            )

    return rows, damaged


def mcpzoo_top1k_records_list(raw_obj: Any) -> list[dict[str, Any]]:
    if isinstance(raw_obj, list):
        return [x for x in raw_obj if isinstance(x, dict)]
    if isinstance(raw_obj, dict):
        for key in ("servers", "data", "items", "results"):
            if key in raw_obj and isinstance(raw_obj[key], list):
                return [x for x in raw_obj[key] if isinstance(x, dict)]
    return []


def github_from_all_strings(rec: dict[str, Any]) -> str:
    parts: list[str] = []
    for v in rec.values():
        if isinstance(v, str) and v.strip():
            parts.append(v)
        elif isinstance(v, (list, tuple)):
            for x in v:
                if isinstance(x, str) and x.strip():
                    parts.append(x)
    return github_from_text("\n".join(parts))


def load_mcpzoo_top1k(path: Path) -> list[dict[str, Any]]:
    """Parse MCPZoo top-1k JSON into flattened server rows (metadata_only)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = mcpzoo_top1k_records_list(raw)
    out: list[dict[str, Any]] = []
    for idx, rec in enumerate(items):
        rank = idx + 1
        sn = (
            str(rec.get("serverName") or rec.get("server_name") or rec.get("name") or "")
            .strip()
        )
        desc = str(rec.get("description") or "").strip()
        ov = str(rec.get("overview") or "").strip()
        blob_desc = (desc + "\n" + ov).strip()[:8000]
        ru = (
            str(
                rec.get("repo_url")
                or rec.get("github_url")
                or rec.get("source_url")
                or rec.get("source")
                or "",
            ).strip()
        )
        if not ru:
            ru = github_from_all_strings(rec)
        hp = str(rec.get("homepage_url") or rec.get("homepage") or "").strip()
        pkg = str(rec.get("package_url") or rec.get("npm") or rec.get("pypi") or "").strip()
        tags = str(rec.get("tags") or rec.get("categories") or "").strip()
        if isinstance(rec.get("tags"), list):
            tags = ";".join(str(x) for x in rec["tags"] if str(x).strip())
        runnable = bool(rec.get("runnable") or rec.get("interactable"))
        client = is_client_heuristic(sn, blob_desc, tags)
        row = flatten_record(
            source_name="MCPZoo_top1k",
            source_type="dataset",
            source_tier="A",
            repo_url=ru,
            server_name=sn or (ru or f"rank_{rank}"),
            description=blob_desc[:2000],
            tags=tags[:2000],
            homepage_url=hp,
            package_url=pkg,
            raw_url=ru or hp or pkg,
            artifact_type="server" if not client else "client",
            is_client=client,
            is_server=not client,
            is_runnable_if_known=runnable,
            metadata_only=True,
            raw_record=rec,
        )
        row["mcpzoo_rank_if_available"] = rank
        row["mcpzoo_runnable_if_known"] = runnable
        out.append(row)
    return out


def probe_mcpzoo_website(paths_to_try: list[str]) -> tuple[str, str, str]:
    base = "https://security.fudan.edu.cn/zoo"
    try:
        req = Request(base, headers={"User-Agent": "mcp-research-acquire/1.0"})
        with urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return "website_unreachable", "", repr(exc)

    hrefs = set(re.findall(r'href=["\']([^"\']+)["\']', html, flags=re.I))

    for cand in paths_to_try:
        if cand in hrefs or any(cand in h for h in hrefs):

            return (
                "website_found_candidate_link",
                cand,
                "",
            )

    candidates: list[str] = []
    if base not in candidates:
        candidates.append(base)
    candidates.extend(paths_to_try)

    for rel in candidates:

        u = rel if rel.startswith("http") else f"https://security.fudan.edu.cn{rel if rel.startswith('/') else '/' + rel}"
        try:

            r2 = Request(u, headers={"User-Agent": "mcp-research-acquire/1.0"})



            with urlopen(r2, timeout=20) as rr:



                if rr.status in (200, 206, 302):


                    return ("metadata_url_probed", u, f"status_{rr.status}")

        except Exception:
            continue



    return ("website_found_metadata_url_not_discovered", base, "no_static_metadata_hit")


def load_export_dir(root: Path) -> list[dict[str, Any]]:
    rows, _skipped = scan_tree_for_server_rows(
        root,
        source_name=f"local_export:{root.name}",
        source_type="local_export",
        source_tier="B",
    )
    return rows


def fetch_live_registry_subset(max_pages: int, timeout: int) -> list[dict[str, Any]]:
    from mcp_server_research.sources.registry import _fetch_official_registry, _fetch_smithery

    token = os.environ.get("GITHUB_TOKEN")
    off = _fetch_official_registry(token, max_pages=max_pages, request_timeout=timeout)
    sm = _fetch_smithery(token, max_pages=max_pages, request_timeout=timeout)
    rows: list[dict[str, Any]] = []

    for rec in off:
        nm = str(rec.get("name") or rec.get("title") or "")
        ru = normalize_repo_url_full(str(rec.get("repo_url") or ""))
        desc = str(rec.get("description") or "")
        rows.append(
            flatten_record(
                source_name="official_registry",
                source_type="registry_api",
                source_tier="B",
                repo_url=ru,
                server_name=nm,
                description=desc,
                tags="",
                homepage_url="",
                package_url=str(rec.get("package_url") or ""),
                raw_url="",
                artifact_type="server",
                is_client=False,
                is_server=True,
                is_runnable_if_known=False,
                metadata_only=True,
                raw_record=rec,
            ),
        )


    for rec in sm:
        nm = str(rec.get("name") or "")
        ru = normalize_repo_url_full(str(rec.get("repo_url") or ""))
        rows.append(
            flatten_record(
                source_name="smithery",
                source_type="registry_api",
                source_tier="B",
                repo_url=ru,
                server_name=nm,
                description=str(rec.get("description") or ""),
                tags="",
                homepage_url="",
                package_url=str(rec.get("package_url") or ""),
                raw_url="",
                artifact_type="server",
                is_client=False,
                is_server=True,
                is_runnable_if_known=False,
                metadata_only=True,
                raw_record=rec,
            ),
        )

    return rows


def acquisition_report_row(
    *,
    source_name: str,
    source_type: str,
    source_tier: str,
    attempted: bool,
    status: str,
    loaded: int,
    servers: int,
    clients: int,
    repos: int,
    unique_repos: int,
    failure: str,
    cmd: str,
    cfg: str,
    notes: str,
) -> dict[str, Any]:
    return {
        "source_name": source_name,
        "source_type": source_type,
        "source_tier": source_tier,
        "attempted": attempted,
        "status": status,
        "loaded_records": loaded,
        "server_records": servers,
        "client_records": clients,
        "repo_url_count": repos,
        "unique_repo_url_count": unique_repos,
        "failure_reason": failure,
        "command_attempted": cmd,
        "config_used": cfg,
        "notes": notes,
    }


def run_acquisition(
    *,
    project_root: Path,
    acq_dir: Path,
    registry_max_pages: int,
    registry_timeout: int,
    mcpzoo_top1k_json: Path | None = None,
) -> dict[str, Path]:
    acq_dir.mkdir(parents=True, exist_ok=True)

    server_rows: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []

    data_mc = project_root / "data_sources" / "MCPCorpus"


    data_zoo = project_root / "data_sources" / "MCPZoo"


    ext_mc = project_root / "external" / "MCPCorpus"


    ext_zoo = project_root / "external" / "MCPZoo"


    corp_env = os.environ.get("MCPCORPUS_DIR") or os.environ.get("MCPCorpus_DIR")


    zoo_env = os.environ.get("MCPZOO_DIR")


    # MCPCorpus ------------------------------------------------------------

    corp_paths = [Path(p) for p in [corp_env, str(data_mc), str(ext_mc)] if p]

    corp_loaded = 0

    hf_note = ""




    n_hf, hf_msg = try_huggingface_mcpcorpus(data_mc)




    if n_hf > 0:



        corp_loaded += n_hf




        hf_note = hf_msg



        report.append(
            acquisition_report_row(
                source_name="MCPCorpus_hf",
                source_type="dataset",
                source_tier="A",
                attempted=True,
                status="ok",
                loaded=n_hf,

                servers=n_hf,
                clients=0,
                repos=n_hf,
                unique_repos=0,
                failure="",
                cmd="datasets.load_dataset(...) write jsonl",
                cfg="data_sources/MCPCorpus",
                notes=hf_note,
            ),
        )



    else:


        report.append(
            acquisition_report_row(
                source_name="MCPCorpus_hf",
                source_type="dataset",
                source_tier="A",

                attempted=True,
                status="failed",
                loaded=0,

                servers=0,
                clients=0,
                repos=0,
                unique_repos=0,

                failure=hf_msg,

                cmd="datasets.load_dataset",

                cfg="Snak1nya/MCPCorpus_and_variants",
                notes="",
            ),
        )



    gn, gm = try_git_clone_corpus(data_mc)




    if gn:




        report.append(
            acquisition_report_row(
                source_name="MCPCorpus_git",

                source_type="dataset",
                source_tier="A",
                attempted=True,
                status="ok",
                loaded=1,

                servers=0,
                clients=0,

                repos=0,
                unique_repos=0,
                failure="",
                cmd="git clone depth=1 Snakinya/MCPCorpus",
                cfg=str(data_mc),
                notes=gm,

            ),
        )



    else:


        report.append(
            acquisition_report_row(
                source_name="MCPCorpus_git",
                source_type="dataset",
                source_tier="A",

                attempted=True,
                status="failed",
                loaded=0,

                servers=0,
                clients=0,
                repos=0,
                unique_repos=0,
                failure=gm,
                cmd="git clone",
                cfg=str(ext_mc),
                notes="",
            ),
        )



    mc_total_scan = mc_srv = mc_cli = mc_repos = 0
    mc_u: set[str] = set()
    mc_damaged_json = 0
    for cp in corp_paths:
        if cp and cp.is_dir():
            sub, dmg = scan_tree_for_server_rows(cp, "mcpcorpus_tree", "dataset", "A")
            mc_damaged_json += dmg
            mc_total_scan += len(sub)
            mc_srv += sum(1 for r in sub if r["is_server"])
            mc_cli += sum(1 for r in sub if r["is_client"])
            for r in sub:
                if r.get("normalized_repo_url"):
                    mc_repos += 1
                    mc_u.add(str(r["normalized_repo_url"]))
            server_rows.extend(sub)

    report.append(
        acquisition_report_row(
            source_name="MCPCorpus_dirs",
            source_type="dataset",
            source_tier="A",
            attempted=bool(corp_paths),
            status="ok" if mc_total_scan else "empty_or_missing",
            loaded=mc_total_scan,
            servers=mc_srv,
            clients=mc_cli,
            repos=mc_repos,
            unique_repos=len(mc_u),
            failure=(
                ""
                if corp_paths
                else "no_local_corpus_dir_under_env_or_defaults"
            ),
            cmd="scan_tree_for_server_rows",
            cfg=";".join(str(p) for p in corp_paths),
            notes=(
                f"{hf_note};damaged_json_skipped_count={mc_damaged_json}"
                if hf_note
                else f"damaged_json_skipped_count={mc_damaged_json}"
            ),
        ),
    )



    # MCPZoo ---------------------------------------------------------------

    zoo_paths = [Path(p) for p in [zoo_env, str(data_zoo), str(ext_zoo)] if p]

    paths_try = [



        "/metadata.json",


        "/metadata.csv",



        "/dataset.zip",


        "/servers.json",

        "/data.json",
        "/download",
        "/api/servers",
    ]


    zs, zu, zf = probe_mcpzoo_website(paths_try)




    report.append(
        acquisition_report_row(
            source_name="MCPZoo_fudan_portal",
            source_type="hub",
            source_tier="A",
            attempted=True,
            status=zs,

            loaded=1 if zs.startswith("metadata_url") else 0,
            servers=0,
            clients=0,

            repos=0,
            unique_repos=0,
            failure=zf,
            cmd="GET_security.fudan.edu.cn_zoo",

            cfg=zu,
            notes="",


        ),

    )



    z_scan = z_srv = z_repos = 0
    z_u: set[str] = set()
    for zp in zoo_paths:
        if zp and zp.is_dir():
            sub, _zd = scan_tree_for_server_rows(zp, "mcpzoo_tree", "dataset", "A")
            z_scan += len(sub)
            z_srv += sum(1 for r in sub if r["is_server"])
            for r in sub:
                if r.get("normalized_repo_url"):
                    z_repos += 1
                    z_u.add(str(r["normalized_repo_url"]))
            server_rows.extend(sub)

    report.append(
        acquisition_report_row(
            source_name="MCPZoo_dirs",
            source_type="dataset",
            source_tier="A",
            attempted=True,
            status="ok" if z_scan else "empty_or_missing",
            loaded=z_scan,
            servers=z_srv,
            clients=z_scan - z_srv,
            repos=z_repos,
            unique_repos=len(z_u),
            failure="" if z_scan or zoo_paths else "MCPZOO_DIR_and_data_sources_missing",
            cmd="scan_tree_for_server_rows",
            cfg=";".join(str(p) for p in zoo_paths),
            notes=zs,
        ),
    )



    report.append(
        acquisition_report_row(
            source_name="MCPZoo_full_metadata",
            source_type="dataset",
            source_tier="A",
            attempted=True,
            status="not_loaded",
            loaded=0,
            servers=0,
            clients=0,
            repos=0,
            unique_repos=0,
            failure="full_mcpzoo_metadata_not_in_pipeline_not_required",
            cmd="",
            cfg="security.fudan.edu.cn zoo portal only probes; no downloadable full corpus",
            notes=(
                "MCPZoo_top1k downloadable sample may be merged separately;"
                " do not imply full MCPZoo coverage"
            ),
        ),
    )



    top1k_path = mcpzoo_top1k_json or (project_root / "mcp_servers_top1k.json")


    if top1k_path.is_file():



        try:



            tk_rows = load_mcpzoo_top1k(top1k_path)



            tk_srv = sum(1 for r in tk_rows if r["is_server"])



            tk_cli = len(tk_rows) - tk_srv



            tk_u = len({r["normalized_repo_url"] for r in tk_rows if r["normalized_repo_url"]})



            tk_repos = sum(1 for r in tk_rows if r["normalized_repo_url"])




            server_rows.extend(tk_rows)


            report.append(



                acquisition_report_row(
                    source_name="MCPZoo_top1k",
                    source_type="dataset",
                    source_tier="A",
                    attempted=True,
                    status="ok_top1k_metadata",
                    loaded=1000,
                    servers=tk_srv,
                    clients=tk_cli,
                    repos=tk_repos,
                    unique_repos=tk_u,
                    failure="",
                    cmd="parse_json_static_file",
                    cfg=str(top1k_path.resolve()),
                    notes="top-1k downloadable metadata sample; not full MCPZoo",
                ),
            )


        except Exception as exc:



            report.append(



                acquisition_report_row(
                    source_name="MCPZoo_top1k",
                    source_type="dataset",
                    source_tier="A",
                    attempted=True,
                    status="failed",
                    loaded=0,
                    servers=0,
                    clients=0,
                    repos=0,
                    unique_repos=0,
                    failure=repr(exc),
                    cmd="parse_json_static_file",
                    cfg=str(top1k_path.resolve()),
                    notes="parser_error",
                ),
            )



    else:



        report.append(



            acquisition_report_row(
                source_name="MCPZoo_top1k",
                source_type="dataset",
                source_tier="A",
                attempted=True,
                status="failed",
                loaded=0,
                servers=0,
                clients=0,
                repos=0,
                unique_repos=0,
                failure="mcp_servers_top1k.json_missing",
                cmd="",
                cfg=str(top1k_path.resolve()),
                notes="expected project_root/mcp_servers_top1k.json",
            ),
        )



    # Local registry exports

    reg_dir = project_root / "registry_exports"

    if reg_dir.is_dir():
        ex = load_export_dir(reg_dir)
        server_rows.extend(ex)
        uq = len({r["normalized_repo_url"] for r in ex if r["normalized_repo_url"]})

        report.append(
            acquisition_report_row(
                source_name="registry_exports",
                source_type="local_export",
                source_tier="B",
                attempted=True,
                status="ok",
                loaded=len(ex),
                servers=len(ex),
                clients=0,

                repos=len([r for r in ex if r["normalized_repo_url"]]),

                unique_repos=uq,
                failure="",
                cmd="discover_metadata_files",
                cfg=str(reg_dir),
                notes="",
            ),
        )

    else:
        report.append(
            acquisition_report_row(
                source_name="registry_exports",
                source_type="local_export",
                source_tier="B",
                attempted=True,
                status="missing_directory",

                loaded=0,
                servers=0,
                clients=0,
                repos=0,

                unique_repos=0,

                failure="registry_exports_dir_absent",
                cmd="",
                cfg=str(reg_dir),
                notes="",
            ),
        )





    # Live registry snapshot for index (bounded by max_pages)





    live_rows = fetch_live_registry_subset(registry_max_pages, registry_timeout)



    server_rows.extend(live_rows)



    off_n = len([r for r in live_rows if r["source_name"] == "official_registry"])


    sm_n = len([r for r in live_rows if r["source_name"] == "smithery"])


    report.append(
        acquisition_report_row(
            source_name="official_registry_api",
            source_type="registry",
            source_tier="B",
            attempted=True,

            status="ok" if off_n else "empty",
            loaded=off_n,
            servers=off_n,
            clients=0,

            repos=off_n,

            unique_repos=len({r["normalized_repo_url"] for r in live_rows if r["source_name"] == "official_registry" and r["normalized_repo_url"]}),


            failure="" if off_n else "no_rows",
            cmd="_fetch_official_registry",
            cfg=f"max_pages={registry_max_pages}",

            notes="0_pages_means_unlimited_in_fetcher",
        ),
    )



    report.append(
        acquisition_report_row(
            source_name="smithery_api",
            source_type="registry",
            source_tier="B",
            attempted=True,
            status="ok" if sm_n else "empty",
            loaded=sm_n,
            servers=sm_n,
            clients=0,

            repos=sm_n,
            unique_repos=len({r["normalized_repo_url"] for r in live_rows if r["source_name"] == "smithery" and r["normalized_repo_url"]}),

            failure="" if sm_n else "no_rows",
            cmd="_fetch_smithery",
            cfg=f"max_pages={registry_max_pages}",

            notes="",
        ),
    )



    pd.DataFrame(report).to_csv(acq_dir / "source_acquisition_report.csv", index=False)



    for r in server_rows:
        r.setdefault("mcpzoo_rank_if_available", "")
        r.setdefault("mcpzoo_runnable_if_known", False)



    idx = pd.DataFrame(server_rows)


    idx.to_csv(acq_dir / "server_source_index.csv", index=False)


    # Dedupe cohort

    servers_only = idx[(idx["is_server"]) & (idx["normalized_repo_url"].astype(str).str.len() > 0)]


    def nm_has(name: str, needle: str) -> bool:
        return needle in (name or "").lower()

    by_url = servers_only.groupby("normalized_repo_url")
    dedup_rows = []
    for nurl, grp in by_url:
        names = sorted(set(grp["source_name"].tolist()))
        cnt = len(names)
        has_mc = any(nm_has(n, "mcpcorpus") for n in names)


        has_top1k = "MCPZoo_top1k" in names


        has_of = "official_registry" in names


        has_sm = "smithery" in names


        has_hub = any("local_export" in (n or "") for n in names) or any(
            (n or "")
            not in {
                "official_registry",
                "smithery",
                "MCPZoo_top1k",
                "mcpzoo_tree",
                "mcpcorpus_tree",
                "MCPZoo_fudan_portal",
            }
            and "mcpcorpus" not in (n or "").lower()
            and "mcpzoo" not in (n or "").lower()
            and "registry" not in (n or "").lower()
            for n in names
        )


        ranks: list[int] = []
        for _, row in grp.iterrows():
            if str(row.get("source_name", "")) == "MCPZoo_top1k":
                rv = row.get("mcpzoo_rank_if_available")
                if rv is not None and str(rv).strip() != "":
                    try:
                        ranks.append(int(float(rv)))
                    except (TypeError, ValueError):
                        pass
        min_rank = min(ranks) if ranks else ""
        zrun = False
        if "MCPZoo_top1k" in set(grp["source_name"].tolist()):
            subg = grp.loc[grp["source_name"].eq("MCPZoo_top1k")]
            if len(subg) and "mcpzoo_runnable_if_known" in subg.columns:
                zrun = bool(subg["mcpzoo_runnable_if_known"].fillna(False).astype(bool).any())



        tiers = ";".join(sorted(set(grp["source_tier"])))


        dedup_rows.append(
            {
                "normalized_repo_url": nurl,

                "source_names": ";".join(names),
                "source_count": cnt,

                "has_mcpcorpus": has_mc,
                "has_mcpzoo_top1k": has_top1k,

                "has_official_registry": has_of,
                "has_smithery": has_sm,
                "has_other_hub": has_hub,
                "source_tiers": tiers,
                "mcpzoo_rank_if_available": min_rank,
                "mcpzoo_runnable_if_known": zrun,
                "selected_for_analysis": True,
                "selection_reason": "github_url_present_and_is_server_row",
            },

        )



    dd = pd.DataFrame(dedup_rows)


    dd.to_csv(acq_dir / "deduped_repo_cohort.csv", index=False)



    # overlap pairs

    buckets: dict[str, set[str]] = defaultdict(set)


    for _, r in servers_only.iterrows():


        buckets[str(r["source_name"])].add(str(r["normalized_repo_url"]))



    pairs_out = []



    for a, b in combinations(sorted(buckets.keys()), 2):



        ia = buckets[a] & buckets[b]



        pairs_out.append(
            {

                "source_a": a,

                "source_b": b,

                "intersection_count": len(ia),
                "union_hint": len(buckets[a]) + len(buckets[b]) - len(ia),

            },


        )


    pd.DataFrame(pairs_out).to_csv(acq_dir / "source_overlap_summary.csv", index=False)



    # pipeline extras from dedup (server rows only)

    extras: list[dict[str, Any]] = []



    for _, r in servers_only.drop_duplicates(subset=["normalized_repo_url"]).iterrows():


        fl = r.to_dict()


        fl["source_datasets"] = fl["source_name"] if fl["source_tier"] == "A" else ""


        pr = to_pipeline_row(fl)


        extras.append(pr)



    ex_path = acq_dir / "extra_pipeline_records.jsonl"



    with ex_path.open("w", encoding="utf-8") as fh:




        for row in extras:


            fh.write(json.dumps(row, ensure_ascii=False) + "\n")






    (acq_dir / "acquisition_log.txt").write_text(
        f"{utc()}\nregistry_max_pages={registry_max_pages}\nregistry_timeout={registry_timeout}\n",
        encoding="utf-8",
    )



    return {


        "acquisition_dir": acq_dir,


        "extra_jsonl": ex_path,


        "dedup_csv": acq_dir / "deduped_repo_cohort.csv",


    }



if __name__ == "__main__":


    import argparse


    ap = argparse.ArgumentParser()


    ap.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parent)


    ap.add_argument("--acq-dir", type=Path, default=None)


    ap.add_argument("--registry-max-pages", type=int, default=0)



    ap.add_argument("--registry-timeout", type=int, default=35)


    ns = ap.parse_args()


    root = ns.project_root.resolve()


    acq = ns.acq_dir or (root / "results_all_sources" / "acquisition")


    run_acquisition(





        project_root=root,





        acq_dir=acq,





        registry_max_pages=ns.registry_max_pages,





        registry_timeout=ns.registry_timeout,

    )


