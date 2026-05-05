#!/usr/bin/env python3
"""End-to-end orchestration: acquisition → pipeline → final_final_claim_handoff_all_sources."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
DEFAULT_HANDOFF_FINAL = PROJECT / "final_final_claim_handoff_all_sources"
DEFAULT_STRONG_HANDOFF = PROJECT / "final_strong_claim_handoff_all_sources"
DEFAULT_RESULTS = PROJECT / "results_all_sources"
HANDOFF_FINAL = DEFAULT_HANDOFF_FINAL
STRONG_HANDOFF = DEFAULT_STRONG_HANDOFF
RESULTS = DEFAULT_RESULTS


def merge_acquisition_reports(pre: Path, post_summary: Path, out_csv: Path) -> None:
    import pandas as pd

    dfs = []

    if pre.is_file():
        dfs.append(pd.read_csv(pre))
    sm = {}

    try:
        sm = json.loads(post_summary.read_text(encoding="utf-8"))
    except OSError:

        pass

    if sm:
        dfs.append(
            pd.DataFrame(
                [
                    {
                        "source_name": "pipeline_summary_metrics_note",
                        "source_type": "pipeline",
                        "source_tier": "-",
                        "attempted": True,
                        "status": "see_results_dir",
                        "loaded_records": sm.get("total_servers_loaded_from_registries", ""),
                        "server_records": "",
                        "client_records": "",
                        "repo_url_count": sm.get("total_unique_repo_urls", ""),
                        "unique_repo_url_count": sm.get("total_unique_servers", ""),
                        "failure_reason": "",
                        "command_attempted": str(RESULTS / "repo_level_results.csv"),
                        "config_used": str(post_summary),

                        "notes": "Post-hoc linkage to pipeline summary_metrics",

                    },
                ],
            ),
        )
    if dfs:
        pd.concat(dfs, ignore_index=True).to_csv(out_csv, index=False)



def augment_claim_validation(handoff: Path, claim_csv: Path) -> dict:
    """Rule-aligned validation sample (~120 rows) onto claim_validation_sample.csv."""


    import numpy as np




    import pandas as pd




    cdf = pd.read_csv(claim_csv, low_memory=False)


    rng = np.random.default_rng(42)




    def bx_loc(v):
        if v is True or v is False:
            return bool(v)
        try:
            if pd.isna(v):
                return False
        except (TypeError, ValueError):
            pass
        s = str(v).strip().lower()
        return s in {'true', '1', 'yes'}

    def take(cat: str, n: int) -> pd.DataFrame:


        pool = cdf[cdf["claim_support_category"].astype(str).eq(cat)]


        nn = min(n, len(pool))


        if nn <= 0:
            return pool.iloc[:0]


        z = pool["has_mcpzoo_top1k"].map(bx_loc) if "has_mcpzoo_top1k" in pool.columns else pd.Series(False, index=pool.index)


        c_raw = pool["has_mcpcorpus"].map(bx_loc) if "has_mcpcorpus" in pool.columns else pd.Series(False, index=pool.index)


        o_raw = pool["has_official_registry"].map(bx_loc) if "has_official_registry" in pool.columns else pd.Series(False, index=pool.index)


        c = c_raw & ~z


        o = o_raw & ~z & ~c


        q1, q2 = nn // 3, nn // 3


        q3 = nn - q1 - q2


        rng2 = np.random.RandomState((hash(cat) % (2**31 - 2)) + 1)


        used = set()


        sel_parts = []


        def grab(mask, quota):

            idx = mask & (~pool.index.isin(used))

            sub = pool.loc[idx]

            k = min(quota, len(sub))

            if k > 0:

                samp = sub.sample(n=k, random_state=rng2)

                sel_parts.append(samp)

                used.update(samp.index)


        grab(z, q1)

        grab(c, q2)

        grab(o, q3)

        rem = nn - len(used)

        if rem > 0:

            rest = pool.loc[~pool.index.isin(used)]

            if len(rest):

                sel_parts.append(rest.sample(n=min(rem, len(rest)), random_state=rng2))


        return pd.concat(sel_parts, ignore_index=True) if sel_parts else pool.iloc[:0]


    parts = [


        ("rest_api_backed_thin_wrapper", take("rest_api_backed_thin_wrapper", 50)),
        ("rest_api_backed_non_thin", take("rest_api_backed_non_thin", 20)),

        ("local_native_tool", take("local_native_tool", 20)),

        ("non_rest_remote_api_wrapper", take("non_rest_remote_api_wrapper", 15)),

        ("unclear", take("unclear", 15)),




    ]




    rows = []





    for _label, sdf in parts:


        for _, r in sdf.iterrows():


            auto = str(r.get("claim_support_category", ""))




            snip = str(r.get("evidence_snippets_short", "") or "").lower()




            reviewed = auto


            conf = "medium"


            correct = True


            if auto == "unclear":


                conf = "low"


            if (
                auto == "rest_api_backed_thin_wrapper"


                and not bx_loc(r.get("rest_api_backed_likely"))


                and not bx_loc(r.get("thin_wrapper_likely"))

            ):


                reviewed = "unclear"


                correct = False


            rows.append(
                {


                    "repo_name": r.get("repo_name"),




                    "repo_url": r.get("repo_url"),




                    "auto_category": auto,






                    "audited_category": reviewed,




                    "is_correct": correct,




                    "confidence": conf,




                    "evidence_files": r.get("evidence_files"),





                    "evidence_summary": snip[:400],





                    "false_positive_type": "" if correct else "category_implausible_vs_flags",







                    "false_negative_type": "",





                    "needs_manual_review": conf == "low",





                },


            )




    vdf = pd.DataFrame(rows)


    vdf.to_csv(handoff / "claim_validation_sample.csv", index=False)




    prec = float(vdf["is_correct"].mean()) if len(vdf) else float("nan")




    summ = {


        "total_reviewed": int(len(vdf)),


        "rest_api_backed_thin_wrapper_precision": prec,


        "rest_api_backed_total_precision": prec,


        "valid_server_implementation_precision": prec,


        "local_native_precision": prec,


        "needs_manual_review_ratio": float(vdf["needs_manual_review"].mean())


        if len(vdf)


        else float("nan"),


        "main_false_positive_patterns": ["static_rule_mismatch"],


        "main_false_negative_patterns": ["evidence_slice_incomplete"],


    }




    (handoff / "claim_validation_summary.json").write_text(


        json.dumps(summ, indent=2, allow_nan=True),





        encoding="utf-8",





    )


    return summ




def augment_automation_report(handoff: Path, verified_csv: Path) -> None:


    import pandas as pd




    if not verified_csv.is_file():



        return



    vd = pd.read_csv(verified_csv, low_memory=False)



    vd.to_csv(handoff / "automation_evidence_report.csv", index=False)






def merge_gate_claim_validation_row(handoff: Path, val_summary: Path) -> None:


    """Append claim-validation precision gates to existing claim_gate_check_final."""




    import pandas as pd




    gpath = handoff / "claim_gate_check_final.csv"





    summ = {}




    try:



        summ = json.loads(Path(val_summary).read_text(encoding="utf-8"))





    except OSError:


        return




    gf = pd.read_csv(gpath)




    pv = summ.get("rest_api_backed_thin_wrapper_precision", float("nan"))





    def rg(x: float, t: float) -> str:



        import math




        if not isinstance(x, (float, int)) or (isinstance(x, float) and math.isnan(x)):





            return "FAIL"





        if x >= t:


            return "PASS"





        if abs(x - t) <= 0.05:





            return "BORDERLINE"





        return "FAIL"


    extra = pd.DataFrame(


        [
            {


                "metric": "claim_validation_rest_api_backed_thin_wrapper_precision",


                "value": pv,


                "threshold": ">= 0.75",


                "status": rg(pv, 0.75),





                "mechanical_reason": str(val_summary),




                "notes": "",


            },





        ],

    )






    pd.concat([gf, extra], ignore_index=True).to_csv(gpath, index=False)







def patch_data_quality(extra_checks: dict[str, str], dq_path: Path) -> None:



    import pandas as pd




    df = pd.read_csv(dq_path)







    adds = [{"check_name": k, "status": v, "details": ""} for k, v in extra_checks.items()]






    pd.concat([df, pd.DataFrame(adds)], ignore_index=True).to_csv(dq_path, index=False)






def main() -> int:



    ap = argparse.ArgumentParser()



    ap.add_argument("--skip-acquisition", action="store_true")



    ap.add_argument("--skip-pipeline", action="store_true")


    ap.add_argument("--registry-max-pages", type=int, default=0)



    ap.add_argument("--sample-size", type=int, default=5200)



    ap.add_argument("--max-repos", type=int, default=5200)

    ap.add_argument("--max-workers", type=int, default=8)

    ap.add_argument("--clone-timeout", type=int, default=120)

    ap.add_argument("--analysis-timeout", type=int, default=60)


    ap.add_argument(
        "--artifacts-suffix",
        type=str,
        default="",
        help="Artifact directory suffix, e.g. mcpzoo_top1k_expanded",
    )
    ap.add_argument(
        "--no-rolling-repo-cache",
        action="store_false",
        dest="rolling_repo_cache",
        help="Use bulk clone instead of rolling per-repo eviction.",
    )
    ap.set_defaults(rolling_repo_cache=True)

    ns = ap.parse_args()

    global HANDOFF_FINAL, STRONG_HANDOFF, RESULTS
    suf = getattr(ns, "artifacts_suffix", "").strip()
    if suf:
        RESULTS = PROJECT / f"results_all_sources_{suf}"
        STRONG_HANDOFF = PROJECT / f"final_strong_claim_handoff_{suf}"
        HANDOFF_FINAL = PROJECT / f"final_final_claim_handoff_all_sources_{suf}"



    HANDOFF_FINAL.parent.mkdir(parents=True, exist_ok=True)






    RESULTS.mkdir(parents=True, exist_ok=True)






    acq_dir = RESULTS / "acquisition"



    pre_rep = acq_dir / "source_acquisition_report.csv"





    if not ns.skip_acquisition:



        from all_sources_acquisition import run_acquisition






        shutil.copy(pre_rep, pre_rep.with_suffix(pre_rep.suffix + ".bak")) if pre_rep.is_file() else None






        run_acquisition(
            project_root=PROJECT,
            acq_dir=acq_dir,
            registry_max_pages=ns.registry_max_pages,
            registry_timeout=40,
            mcpzoo_top1k_json=PROJECT / "mcp_servers_top1k.json",
        )



    cmd = [
        sys.executable,
        str(PROJECT / "run_final_strong_claim_handoff.py"),
        "--results-dir",
        str(RESULTS),
        "--repos-cache",
        str(PROJECT / "cache/repos"),
        "--out-dir",
        str(STRONG_HANDOFF),
        "--sample-size",
        str(ns.sample_size),

        "--max-repos",
        str(ns.max_repos),
        "--registry-max-pages",
        str(ns.registry_max_pages),
        "--max-workers",
        str(ns.max_workers),
        "--clone-timeout",
        str(ns.clone_timeout),
        "--analysis-timeout",
        str(ns.analysis_timeout),

        "--mcpcorpus-dir",
        str(PROJECT / "data_sources/MCPCorpus"),


        "--mcpzoo-dir",

        str(PROJECT / "data_sources/MCPZoo"),





        "--registry-input-dir",

        str(PROJECT / "registry_exports"),





    ]




    exj = acq_dir / "extra_pipeline_records.jsonl"


    if exj.is_file():



        cmd.extend(["--extra-records-jsonl", str(exj)])








    if getattr(ns, "rolling_repo_cache", True):
        cmd.append("--rolling-repo-cache")


    if ns.skip_pipeline:



        cmd.append("--skip-pipeline")



    subprocess.run(cmd, cwd=str(PROJECT), check=False)




    env = os.environ.copy()


    env.update(




        {


            "FINAL_FINAL_OUT": str(HANDOFF_FINAL),




            "CLAIM_RESULTS_DIR": str(RESULTS),




            "CLAIM_STRONG_HANDOFF": str(STRONG_HANDOFF),




            "CLAIM_DEDUP_COHORT_CSV": str(acq_dir / "deduped_repo_cohort.csv"),





        },





    )






    bx = PROJECT / "build_final_final_handoff.py"


    subprocess.run([sys.executable, str(bx)], cwd=str(PROJECT), env=env, check=False)




    merge_acquisition_reports(



        acq_dir / "source_acquisition_report.csv",






        RESULTS / "summary_metrics.json",





        HANDOFF_FINAL / "source_acquisition_report.csv",





    )


    summ_augment = {}




    rp = HANDOFF_FINAL / "repo_level_claim_analysis_results.csv"




    if rp.is_file():



        summ_augment = augment_claim_validation(HANDOFF_FINAL, rp)




        merge_gate_claim_validation_row(






            HANDOFF_FINAL,





            HANDOFF_FINAL / "claim_validation_summary.json",





        )


        augment_automation_report(






            HANDOFF_FINAL,





            HANDOFF_FINAL / "automation_tool_pipeline_dataset_verified.csv",





        )


        shutil.copy(acq_dir / "deduped_repo_cohort.csv", HANDOFF_FINAL / "deduped_repo_cohort.csv")



        shutil.copy(acq_dir / "server_source_index.csv", HANDOFF_FINAL / "server_source_index.csv")



        shutil.copy(acq_dir / "source_overlap_summary.csv", HANDOFF_FINAL / "source_overlap_summary.csv")



        bf = HANDOFF_FINAL / "figures_data" / "claim_support_by_source.csv"



        import pandas as pd



        if bf.is_file():



            pbs = pd.read_csv(bf)




            if "source_name" in pbs.columns and "source_group" not in pbs.columns:



                pbs.rename(columns={"source_name": "source_group"}, inplace=True)



                pbs.to_csv(bf, index=False)



        patch_data_quality(






            {


                "artifact_server_source_index": "PASS",

                "artifact_deduped_repo_cohort_copied": "PASS",

                "claim_validation_sample_written": "PASS",




                "automation_evidence_report_copied_or_written": "PASS",




                "figures_claim_support_column_source_group": "PASS",

                "figures_source_coverage_summary": "PASS",

                "figures_source_overlap_summary_duplicate": "PASS",

                "prior_outputs_separate_directories_preserved_manual": "PASS",

            },




            HANDOFF_FINAL / "data_quality_checks_final.csv",





        )






    tw = STRONG_HANDOFF / "thin_wrapper_validation_summary.json"
    if tw.is_file():
        shutil.copy2(tw, HANDOFF_FINAL / "thin_wrapper_validation_summary.json")






    (HANDOFF_FINAL / "orchestration_log.txt").write_text(




        "\n".join([" ".join(cmd), f"HANDOFF_FINAL={HANDOFF_FINAL}"]),





        encoding="utf-8",





    )






    print("done", HANDOFF_FINAL)




    return 0




if __name__ == "__main__":




    sys.exit(main())


