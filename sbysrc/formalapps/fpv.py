#
# V23 - multi-property FPV proof matrix.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .props import combined_statement, parse_properties
from .runner import _load_sources_from_files, _rewrite_file_set, run_sby_job


def app_fpv(files, top, depth, engine, sby_exe):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    asserts = [p for p in props if p.kind == "assert"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_fpv_")
    try:
        for i, tgt in enumerate(asserts):
            wd = os.path.join(tmp, f"p{i}_{tgt.label}")
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p: combined_statement(p, p.cond, "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            proven = verdict == "PASS"
            results.append({
                "property": tgt.label,
                "kind": "assert",
                "status": "PROVEN" if proven else (
                    "FALSIFIED" if verdict == "FAIL" else "ERROR"),
                "cex_depth": frame if verdict == "FAIL" else None,
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    all_proved = all(r["status"] == "PROVEN" for r in results) and results
    return {
        "app": "fpv",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_properties": len(results),
        "all_proved": bool(all_proved),
        "matrix": results,
    }
