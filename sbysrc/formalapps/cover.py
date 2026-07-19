#
# V24/V26 - formal cover reachability + UNR signed exclusions.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .props import combined_statement, parse_properties
from .runner import _load_sources_from_files, _rewrite_file_set, run_sby_job


def app_cover(files, top, depth, engine, sby_exe, as_unr=False):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    covers = [p for p in props if p.kind == "cover"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_cover_")
    try:
        for i, tgt in enumerate(covers):
            wd = os.path.join(tmp, f"c{i}_{tgt.label}")
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p: combined_statement(
                    p, f"!({p.cond})", "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            if verdict == "FAIL":
                status = "REACHABLE"
            elif verdict == "PASS":
                status = "UNREACHABLE"
            else:
                status = "UNKNOWN"
            results.append({
                "cover": tgt.label,
                "status": status,
                "witness_depth": frame if status == "REACHABLE" else None,
                "exclusion": (status == "UNREACHABLE"),
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    reached = [r for r in results if r["status"] == "REACHABLE"]
    unreach = [r for r in results if r["status"] == "UNREACHABLE"]
    out = {
        "app": "unr" if as_unr else "cover",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_covers": len(results),
        "num_reachable": len(reached),
        "num_unreachable": len(unreach),
        "covers": results,
    }
    if as_unr:
        out["signed_exclusions"] = [r["cover"] for r in unreach]
    return out
