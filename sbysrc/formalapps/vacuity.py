#
# V30 - vacuity / dead-antecedent detection.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .props import combined_statement, implication_antecedent, parse_properties
from .runner import _load_sources_from_files, _rewrite_file_set, run_sby_job


def app_vacuity(files, top, depth, engine, sby_exe):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    asserts = [p for p in props if p.kind == "assert"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_vac_")
    try:
        for i, tgt in enumerate(asserts):
            ante = implication_antecedent(tgt.cond)
            if ante is None:
                results.append({
                    "property": tgt.label,
                    "antecedent": None,
                    "status": "NOT_IMPLICATION",
                    "vacuous": False,
                    "witness_depth": None,
                })
                continue
            wd = os.path.join(tmp, f"v{i}_{tgt.label}")
            # reachability of the antecedent:  assert(!(A))
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p, a=ante: combined_statement(
                    p, f"!({a})", "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            if verdict == "FAIL":
                status, vac = "ANTECEDENT_REACHABLE", False
            elif verdict == "PASS":
                status, vac = "ANTECEDENT_UNREACHABLE", True
            else:
                status, vac = "UNKNOWN", False
            results.append({
                "property": tgt.label,
                "antecedent": ante,
                "status": status,
                "vacuous": vac,
                "witness_depth": frame if status == "ANTECEDENT_REACHABLE"
                else None,
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "app": "vacuity",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_asserts": len(results),
        "num_vacuous": sum(1 for r in results if r["vacuous"]),
        "properties": results,
    }
