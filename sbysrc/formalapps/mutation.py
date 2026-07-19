#
# V50 - Mutation coverage ("does the testbench actually catch injected bugs?")
#
# Bakes the stock yosys `mutate` command (the mcy engine, which ships in the
# yosys sby already drives) into a self-contained mutation-coverage grader:
#
#   1. enumerate N mutations inside the DUT module (`mutate -list`);
#   2. for each mutation, apply it and ask whether the assertion suite under
#      test catches it (yosys `sat -prove-asserts` -> FAIL == killed);
#   3. do the same with a REFERENCE oracle suite to decide which mutations are
#      real, behaviour-changing bugs (an equivalent mutation nobody can catch is
#      excluded from the denominator - the standard mutation-score convention).
#
#   mutation score = |killed by suite AND real| / |real bugs|
#
# All verdicts are reproduced by the yosys SAT engine (no external solver), so
# the score - and the list of surviving mutations - cannot be faked.
#
# Unfakeable FAIL->PASS: a weak suite scores < 100% and the tool names the
# escaped mutations; the strong suite scores 100%.
#

import argparse
import json
import re
import subprocess
import sys

from .netlist import _find_yosys

_VERDICT_RE = re.compile(r"SAT proof finished - (no model found|model found)")
_CELL_RE = re.compile(r"-cell\s+(\S+)")
_MODE_RE = re.compile(r"-mode\s+(\S+)")


def _yosys(script):
    yosys = _find_yosys()
    proc = subprocess.run([yosys, "-p", script], capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def _reads(sources, formal_last=None):
    """Build read_verilog commands; `formal_last` files are read with -formal."""
    cmds = []
    for s in sources:
        flag = "-formal " if formal_last and s in formal_last else ""
        cmds.append("read_verilog %s%s" % (flag, s))
    return "; ".join(cmds)


def list_mutations(dut_sources, dut_module, n, seed=0):
    """Enumerate up to N mutations inside `dut_module`."""
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        mut = os.path.join(td, "mut.txt")
        script = ("%s; hierarchy -top %s; proc; opt_clean; "
                  "mutate -list %d -seed %d -module %s -o %s"
                  % (_reads(dut_sources), dut_module, n, seed, dut_module, mut))
        rc, out = _yosys(script)
        if rc != 0:
            raise RuntimeError("mutate -list failed:\n" + out[-1500:])
        with open(mut) as f:
            lines = [ln.strip() for ln in f if ln.strip().startswith("mutate ")]
    return lines


def _killed(dut_sources, tb_sources, top, dut_module, mutation_cmd):
    """True if the assertion suite catches this mutation (assert violated)."""
    # async2sync + chformal -lower: yosys >= 0.4x emits $check cells, which the
    # `sat` engine has no model for, and lowering an edge-triggered $check
    # requires the async2sync first.
    script = ("%s; hierarchy -top %s; proc; opt_clean; %s; "
              "flatten; opt; async2sync; chformal -lower; "
              "sat -prove-asserts -set-assumes"
              % (_reads(dut_sources + tb_sources, formal_last=set(tb_sources)),
                 top, mutation_cmd))
    rc, out = _yosys(script)
    m = _VERDICT_RE.search(out)
    if not m:
        raise RuntimeError("no sat verdict for mutation:\n%s\n%s"
                           % (mutation_cmd, out[-1200:]))
    return m.group(1) == "model found"  # FAIL == killed


def grade(dut_sources, tb_sources, oracle_sources, top, dut_module,
          n=32, seed=0):
    """
    Grade `tb_sources` mutation coverage using `oracle_sources` as the reference
    that defines real (behaviour-changing) bugs.  Returns a report dict.
    """
    muts = list_mutations(dut_sources, dut_module, n, seed)
    results = []
    real = 0
    covered = 0
    escapes = []
    for cmd in muts:
        killed_tb = _killed(dut_sources, tb_sources, top, dut_module, cmd)
        killed_oracle = _killed(dut_sources, oracle_sources, top, dut_module, cmd)
        mode = (_MODE_RE.search(cmd) or [None, None])[1]
        cell = (_CELL_RE.search(cmd) or [None, None])[1]
        entry = {"mode": mode, "cell": cell,
                 "killed_by_suite": killed_tb, "real_bug": killed_oracle}
        results.append(entry)
        if killed_oracle:
            real += 1
            if killed_tb:
                covered += 1
            else:
                escapes.append({"mode": mode, "cell": cell, "mutation": cmd})
    score = (covered / real) if real else None
    return {
        "top": top,
        "dut_module": dut_module,
        "num_mutations": len(muts),
        "real_bugs": real,
        "equivalent_mutations": len(muts) - real,
        "covered": covered,
        "escaped": len(escapes),
        "mutation_score": score,
        "escapes": escapes,
        "detail": results,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.mutation",
        description="Mutation-coverage grader for an assertion suite (V50)")
    ap.add_argument("--dut", nargs="+", required=True, help="DUT sources")
    ap.add_argument("--tb", nargs="+", required=True,
                    help="assertion suite under grading")
    ap.add_argument("--oracle", nargs="+", required=True,
                    help="reference suite that defines real bugs")
    ap.add_argument("--top", default="tb")
    ap.add_argument("--dut-module", default="dut")
    ap.add_argument("--num", type=int, default=32)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-score", type=float, default=None,
                    help="exit nonzero if mutation score below this")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    report = grade(args.dut, args.tb, args.oracle, args.top, args.dut_module,
                   args.num, args.seed)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    if args.min_score is not None and report["mutation_score"] is not None:
        return 0 if report["mutation_score"] >= args.min_score else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
