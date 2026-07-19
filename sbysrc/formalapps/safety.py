#
# V49 - Fault-injection / safety-mechanism verification (ISO 26262 FuSa flavour)
#
# Given an encoder `enc(data -> code)` and a checker/safety-mechanism
# `chk(code -> err)`, this app AUTO-GENERATES a formal fault-injection harness:
# it XORs the codeword with a symbolic weight-w fault vector (single or
# multi-bit stuck-at / bit-flip) and asks the stock yosys `sat` engine to prove
#
#     (fault has exactly w bits set)  |->  err
#
# i.e. "every injected weight-w fault is flagged by the safety mechanism".
#
#   * PROVEN     -> the mechanism has 100% detection of weight-w faults.
#   * UNDETECTED -> yosys returns a concrete counterexample; we decode the exact
#                   fault vector (which codeword bits) that slips through.
#
# This is a real diagnostic-coverage result, reproduced by the SAT engine, so it
# cannot be faked.  No external SMT solver is required (yosys built-in SAT).
#
# Example results this reproduces:
#   parity code : weight-1 PROVEN, weight-2 UNDETECTED (parity misses 2-bit)
#   SECDED      : weight-1 PROVEN, weight-2 PROVEN
#   stuck err=0 : weight-1 UNDETECTED (safety mechanism disconnected)
#

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

from .netlist import _find_yosys

_VERDICT_RE = re.compile(r"SAT proof finished - (no model found|model found)")
_SHOW_RE = re.compile(r"^\s*\\fault\s+\d+\s+[0-9a-fx]+\s+([01xz]+)\s*$")


def _popcount_expr(width):
    return " + ".join("fault[%d]" % i for i in range(width))


def gen_harness(enc, chk, data_w, code_w, weight,
                data_port="data", code_port="code", err_port="err"):
    """Return Verilog text for the weight-`weight` fault-injection harness."""
    pw = max(1, (code_w).bit_length())  # enough bits to hold popcount up to code_w
    return """// auto-generated fault-injection harness (V49), weight={w}
module fault_top(input [{K}-1:0] {dp}, input [{N}-1:0] fault);
    wire [{N}-1:0] code;
    {enc} u_enc(.{dp}({dp}), .{cp}(code));
    wire [{N}-1:0] corrupt = code ^ fault;
    wire {ep};
    {chk} u_chk(.{cp}(corrupt), .{ep}({ep}));
    // fault model: exactly {w} codeword bit(s) flipped
    wire [{PW}:0] fault_weight = {popc};
    always @* assume (fault_weight == {w});
    // safety mechanism must flag every injected fault
    always @* assert ({ep});
endmodule
""".format(w=weight, K=data_w, N=code_w, dp=data_port, cp=code_port,
           ep=err_port, enc=enc, chk=chk, PW=pw, popc=_popcount_expr(code_w))


def prove(sources, data_w, code_w, weight, enc="enc", chk="chk",
          data_port="data", code_port="code", err_port="err"):
    """
    Build the harness, run yosys sat, return a result dict:
      {"verdict": "PROVEN"|"UNDETECTED", "weight": w, "fault": "<bin>"|None,
       "faulted_bits": [i,...]}
    """
    yosys = _find_yosys()
    harness = gen_harness(enc, chk, data_w, code_w, weight,
                          data_port, code_port, err_port)
    with tempfile.TemporaryDirectory() as td:
        hpath = os.path.join(td, "fault_top.v")
        with open(hpath, "w") as f:
            f.write(harness)
        reads = "; ".join("read_verilog -formal %s" % s for s in list(sources) + [hpath])
        # yosys >= 0.4x represents formal constraints as $check cells, which the
        # `sat` engine has no model for.  async2sync first because chformal
        # refuses to lower an edge-triggered $check; both are what sby's own
        # core flow does before handing a design to an engine.
        script = ("%s; prep -top fault_top -flatten; async2sync; chformal -lower; "
                  "sat -prove-asserts -set-assumes -show fault" % reads)
        proc = subprocess.run([yosys, "-p", script],
                              capture_output=True, text=True)
        out = proc.stdout + proc.stderr
    m = _VERDICT_RE.search(out)
    if not m:
        raise RuntimeError("yosys sat produced no verdict:\n" + out[-2000:])
    if m.group(1) == "no model found":
        return {"verdict": "PROVEN", "weight": weight, "fault": None,
                "faulted_bits": []}
    # counterexample -> decode fault vector
    fault_bin = None
    for line in out.splitlines():
        sm = _SHOW_RE.match(line)
        if sm:
            fault_bin = sm.group(1)
            break
    faulted_bits = []
    if fault_bin:
        # yosys prints MSB..LSB
        for i, ch in enumerate(reversed(fault_bin)):
            if ch == "1":
                faulted_bits.append(i)
    return {"verdict": "UNDETECTED", "weight": weight, "fault": fault_bin,
            "faulted_bits": faulted_bits}


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.safety",
        description="Fault-injection safety-mechanism verification (V49)")
    ap.add_argument("sources", nargs="+", help="encoder+checker Verilog files")
    ap.add_argument("--data-width", type=int, required=True)
    ap.add_argument("--code-width", type=int, required=True)
    ap.add_argument("--weight", type=int, default=1,
                    help="number of simultaneously injected bit faults")
    ap.add_argument("--enc", default="enc", help="encoder module name")
    ap.add_argument("--chk", default="chk", help="checker module name")
    ap.add_argument("--data-port", default="data")
    ap.add_argument("--code-port", default="code")
    ap.add_argument("--err-port", default="err")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    res = prove(args.sources, args.data_width, args.code_width, args.weight,
                enc=args.enc, chk=args.chk, data_port=args.data_port,
                code_port=args.code_port, err_port=args.err_port)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))
    # exit 0 when the mechanism is proven to detect all weight-w faults.
    return 0 if res["verdict"] == "PROVEN" else 1


if __name__ == "__main__":
    sys.exit(main())
