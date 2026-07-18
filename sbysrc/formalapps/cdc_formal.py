#
# V38 - Functional (formal) CDC: prove the contracts a structural CDC check
#       can only assume
#
# The structural pass (V40) can see that a crossing exists and that it has a
# two-flop synchroniser on the far side.  What it cannot see is whether the
# VALUE being handed across is safe to hand across, and that is where the real
# async-FIFO and handshake bugs live.  This app takes a crossing and discharges
# the contract with the engine:
#
#   gray       At most one bit of the crossing bus may change per source-clock
#              cycle.  A synchroniser resolves each bit independently, so if
#              two bits change together the destination can latch a value that
#              never existed at the source.  This is exactly why async-FIFO
#              pointers are gray-coded, and a binary pointer is the classic
#              bug: it looks perfect to every structural check, because the
#              synchroniser IS correct -- the data is not.
#
#   handshake  While a request is outstanding and unacknowledged, the request
#              must stay asserted and the payload must not move.  This is the
#              MCP / req-ack data handoff contract; violating it means the
#              destination samples a payload the source has already replaced.
#
# Each property is proven in its own harness, so each gets its own verdict and
# one broken contract can neither mask nor be masked by another.
#
# Verdicts are the engine's, in three honest levels:
#
#   VIOLATED     bounded model check found a concrete counterexample
#   PROVEN       no counterexample AND temporal induction closes -> unbounded
#   BOUNDED_OK   no counterexample up to `depth`, but induction did not close.
#                Reported as its own verdict and never as PROVEN, so a weaker
#                result cannot be read as a proof.
#
# Runs on the stock yosys `sat` engine; no external SMT solver required.
#

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

from .netlist import _find_yosys, load_netlist

_MODEL_RE = re.compile(r"SAT proof finished - (no model found|model found)")
_INDUCT_OK_RE = re.compile(r"Induction step proven: SUCCESS!")


def dut_ports(sources, top):
    """Return [(name, direction, width)] for the module under test."""
    nl = load_netlist(sources, top=top)
    out = []
    for name, pdef in nl.ports.items():
        out.append((name, pdef["direction"], len(pdef["bits"])))
    return sorted(out)


def _decl(width, name):
    return "[%d:0] %s" % (width - 1, name) if width > 1 else name


def gen_harness(top, ports, clk, taps, decls, guard, expr,
                harness_top="cdc_formal_top"):
    """Build a harness that instantiates the DUT with every input free, taps
    the observed outputs, and asserts one property.

    `taps` maps DUT output port -> local wire name.  Outputs that are not
    tapped are simply left unconnected.
    """
    inputs = [(n, w) for n, d, w in ports if d == "input" and n != clk]
    lines = ["// auto-generated functional-CDC harness (V38)",
             "module %s (" % harness_top]
    lines.append(",\n".join(
        ["    input " + _decl(1, clk)]
        + ["    input " + _decl(w, n) for n, w in inputs]))
    lines.append(");")
    for port, wire in sorted(taps.items()):
        width = next(w for n, _d, w in ports if n == port)
        lines.append("    wire %s;" % _decl(width, wire))
    conns = [".%s(%s)" % (clk, clk)] + [".%s(%s)" % (n, n) for n, _ in inputs]
    conns += [".%s(%s)" % (p, w) for p, w in sorted(taps.items())]
    lines.append("    %s dut (\n        %s\n    );" % (top, ",\n        ".join(conns)))
    lines += ["    reg cdc_started = 1'b0;",
              "    always @(posedge %s) cdc_started <= 1'b1;" % clk]
    lines += decls
    lines.append("    always @* if (cdc_started && (%s)) assert (%s);"
                 % (guard, expr))
    lines += ["endmodule"]
    return "\n".join(lines) + "\n"


def gray_property(ports, signal, clk):
    """At most one bit of `signal` changes per source-clock cycle."""
    width = next((w for n, d, w in ports if n == signal and d == "output"),
                 None)
    if width is None:
        raise ValueError("'%s' is not an output port of the design" % signal)
    if width < 2:
        raise ValueError("'%s' is %d bit wide; the multi-bit coherency "
                         "contract needs at least 2 bits" % (signal, width))
    decls = [
        "    reg %s;" % _decl(width, "cdc_prev"),
        "    always @(posedge %s) cdc_prev <= cdc_sig;" % clk,
        "    wire %s = cdc_sig ^ cdc_prev;" % _decl(width, "cdc_chg"),
    ]
    # (x & (x-1)) == 0  <=>  x has at most one bit set
    return {
        "taps": {signal: "cdc_sig"},
        "decls": decls,
        "guard": "1'b1",
        "expr": "(cdc_chg & (cdc_chg - 1)) == 0",
    }


def handshake_properties(ports, req, ack, data, clk):
    """While a request is outstanding, it stays asserted and its payload is
    stable.  Returns {property_name: spec}."""
    def width_of(name, want):
        for n, d, w in ports:
            if n == name:
                if d != want:
                    raise ValueError("'%s' is a DUT %s, expected %s"
                                     % (name, d, want))
                return w
        raise ValueError("'%s' is not a port of the design" % name)

    width_of(req, "output")
    width_of(ack, "input")
    dw = width_of(data, "output")

    common = [
        "    reg cdc_prev_req = 1'b0;",
        "    reg cdc_prev_ack = 1'b0;",
        "    always @(posedge %s) begin" % clk,
        "        cdc_prev_req <= cdc_req;",
        "        cdc_prev_ack <= %s;" % ack,
        "    end",
    ]
    outstanding = "cdc_prev_req && !cdc_prev_ack"
    return {
        "req_stable": {
            "taps": {req: "cdc_req"},
            "decls": common,
            "guard": outstanding,
            "expr": "cdc_req",
        },
        "data_stable": {
            "taps": {req: "cdc_req", data: "cdc_data"},
            "decls": common + [
                "    reg %s;" % _decl(dw, "cdc_prev_data"),
                "    always @(posedge %s) cdc_prev_data <= cdc_data;" % clk,
            ],
            "guard": outstanding,
            "expr": "cdc_data == cdc_prev_data",
        },
    }


def _run_yosys(yosys, sources, harness_path, tail):
    reads = "; ".join("read_verilog -formal %s" % s
                      for s in list(sources) + [harness_path])
    # `chformal -lower` turns the $check cells this yosys emits back into
    # $assert, which is what the sat pass consumes.
    script = ("%s; prep -top cdc_formal_top -flatten; chformal -lower; %s"
              % (reads, tail))
    proc = subprocess.run([yosys, "-p", script], capture_output=True,
                          text=True)
    return proc.stdout + proc.stderr


def prove(sources, top, spec, clk, depth=20):
    """Discharge one property.  Bounded model check first (a counterexample is
    definitive), then temporal induction to lift a clean bounded result to an
    unbounded proof."""
    yosys = _find_yosys()
    ports = dut_ports(sources, top)
    harness = gen_harness(top, ports, clk, spec["taps"], spec["decls"],
                          spec["guard"], spec["expr"])
    with tempfile.TemporaryDirectory() as td:
        hpath = os.path.join(td, "cdc_formal_top.v")
        with open(hpath, "w") as f:
            f.write(harness)
        bmc = _run_yosys(yosys, sources, hpath,
                         "sat -seq %d -prove-asserts -set-assumes" % depth)
        m = _MODEL_RE.search(bmc)
        if not m:
            raise RuntimeError("yosys sat produced no verdict:\n"
                               + bmc[-2000:])
        if m.group(1) == "model found":
            return {"verdict": "VIOLATED", "depth": depth, "unbounded": False}
        ind = _run_yosys(yosys, sources, hpath,
                         "sat -tempinduct -prove-asserts -set-assumes")
        if _INDUCT_OK_RE.search(ind):
            return {"verdict": "PROVEN", "depth": depth, "unbounded": True}
        return {"verdict": "BOUNDED_OK", "depth": depth, "unbounded": False}


def analyze_gray(sources, top, signal, clk, depth=20):
    ports = dut_ports(sources, top)
    res = prove(sources, top, gray_property(ports, signal, clk), clk, depth)
    res.update({"property": "gray", "signal": signal, "top": top})
    return res


def analyze_handshake(sources, top, req, ack, data, clk, depth=20):
    ports = dut_ports(sources, top)
    specs = handshake_properties(ports, req, ack, data, clk)
    out = []
    for name in sorted(specs):
        res = prove(sources, top, specs[name], clk, depth)
        res.update({"property": name, "top": top})
        out.append(res)
    return out


def build_report(top, results):
    violated = [r for r in results if r["verdict"] == "VIOLATED"]
    return {
        "top": top,
        "num_properties": len(results),
        "num_violated": len(violated),
        "all_proven": bool(results) and all(r["verdict"] == "PROVEN"
                                            for r in results),
        "violated": [r["property"] for r in violated],
        "properties": results,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.cdc_formal",
        description="Functional (formal) CDC: prove multi-bit coherency and "
                    "handshake contracts on a crossing (V38)")
    ap.add_argument("sources", nargs="+", help="Verilog/RTLIL source files")
    ap.add_argument("--top", required=True, help="module under test")
    ap.add_argument("--clk", default="clk", help="source-domain clock port")
    ap.add_argument("--depth", type=int, default=20,
                    help="bounded model-check depth (default 20)")
    ap.add_argument("--gray", metavar="SIGNAL",
                    help="prove the multi-bit coherency contract on this "
                         "output bus (async-FIFO pointer style)")
    ap.add_argument("--req", help="handshake: request output")
    ap.add_argument("--ack", help="handshake: acknowledge input")
    ap.add_argument("--data", help="handshake: payload output")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    results = []
    if args.gray:
        results.append(analyze_gray(args.sources, args.top, args.gray,
                                    args.clk, args.depth))
    if args.req or args.ack or args.data:
        if not (args.req and args.ack and args.data):
            ap.error("the handshake contract needs --req, --ack and --data")
        results += analyze_handshake(args.sources, args.top, args.req,
                                     args.ack, args.data, args.clk,
                                     args.depth)
    if not results:
        ap.error("nothing to prove: pass --gray and/or --req/--ack/--data")

    report = build_report(args.top, results)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))

    if report["num_violated"]:
        print("CDC-formal: %d contract(s) VIOLATED" % report["num_violated"],
              file=sys.stderr)
        return 1
    print("CDC-formal: %d contract(s) hold" % report["num_properties"],
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
