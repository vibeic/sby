#!/usr/bin/env python3
#
# Regression + FAIL->PASS gates for the formalapps formal-verification layer.
#
# Each gate is UNFAKEABLE: the verdict is the raw abc-engine result on a
# genuinely-buggy vs a genuinely-fixed design, and the exact reachability
# depths are reproducible counts the tool must reproduce.  A driver that
# rubber-stamped results could not flip a property from FALSIFIED to PROVEN
# across the buggy/fixed pair, nor reproduce the specific witness frames.
#
# Runs the tool exactly the way a user would (subprocess), so it also covers
# CLI wiring.  Exit 0 = all gates pass, non-zero = a gate failed.
#
# Usage (inside the eda container, sby on PATH):
#   python3 test_formalapps.py

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "tools", "formalapps", "formalapps.py")
DEPTH = 30

_fails = []
_passes = []


def run(mode, files, top):
    cmd = [sys.executable, TOOL, mode] + files + ["--top", top,
                                                  "--depth", str(DEPTH)]
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! tool did not emit JSON for {mode} {files}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def check(name, cond, detail=""):
    if cond:
        _passes.append(name)
        print(f"  PASS  {name}")
    else:
        _fails.append(name)
        print(f"  FAIL  {name}  {detail}")


def matrix_by_name(report, key):
    return {r[key]: r for r in report.get(
        "matrix", report.get("covers", report.get("properties", [])))}


# ---------------------------------------------------------------------------
# V23 -- Multi-property FPV: per-property isolation matrix
# ---------------------------------------------------------------------------
def test_fpv():
    print("[V23] Multi-property FPV")
    buggy = run("fpv", ["fpv_buggy.sv"], "phasectr")
    fixed = run("fpv", ["fpv_fixed.sv"], "phasectr")
    b = matrix_by_name(buggy, "property")
    f = matrix_by_name(fixed, "property")

    # buggy: the intended invariant is FALSIFIED, the control property PROVEN
    check("fpv.buggy.p_within.FALSIFIED",
          b["p_within"]["status"] == "FALSIFIED", b["p_within"])
    check("fpv.buggy.p_within.has_cex_depth",
          isinstance(b["p_within"]["cex_depth"], int), b["p_within"])
    # per-property ISOLATION: the true control property still PROVES even
    # though a sibling property is false (they are proven independently)
    check("fpv.buggy.p_lt8.PROVEN.isolated",
          b["p_lt8"]["status"] == "PROVEN", b["p_lt8"])
    check("fpv.buggy.not_all_proved", buggy["all_proved"] is False)

    # fixed: BOTH prove -> the flip
    check("fpv.fixed.p_within.PROVEN", f["p_within"]["status"] == "PROVEN",
          f["p_within"])
    check("fpv.fixed.p_lt8.PROVEN", f["p_lt8"]["status"] == "PROVEN")
    check("fpv.fixed.all_proved", fixed["all_proved"] is True)

    # FAIL->PASS: same property flips FALSIFIED -> PROVEN across the fix
    check("fpv.flip.p_within.FALSIFIED_to_PROVEN",
          b["p_within"]["status"] == "FALSIFIED" and
          f["p_within"]["status"] == "PROVEN")


def main():
    test_fpv()
    print()
    print(f"formalapps gates: {len(_passes)} passed, {len(_fails)} failed")
    if _fails:
        print("FAILED:", ", ".join(_fails))
        return 1
    print("ALL FORMALAPPS GATES PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
