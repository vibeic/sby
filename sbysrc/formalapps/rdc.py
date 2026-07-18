#
# V39 - Reset-Domain-Crossing (RDC) structural detector
#
# A reset-domain crossing exists when the output of a flip-flop that is
# asynchronously reset by reset R_src is captured (through combinational logic
# only) by a flip-flop whose async-reset domain is different from R_src (a
# different async reset, or none at all).  When R_src asserts, the source flop
# changes its output asynchronously to the destination clock; if the
# destination is not held in the same reset it can capture a changing value and
# go metastable.
#
# This is a purely structural check over the coarse yosys netlist - no SMT
# solver needed - so the reported crossing count is exact and reproducible:
#
#   * a design with two different async resets and a data path between their
#     domains reports N > 0 crossings;
#   * the same design collapsed onto a single reset domain (or with the source
#     re-synchronised into the destination domain) reports 0.
#
# Optionally emits SVA that a downstream sby run can use for functional RDC
# proof (`--emit-sva`).
#

import argparse
import json
import sys

from .netlist import load_netlist


def find_rdcs(nl):
    """Return a list of RDC crossing dicts for netlist `nl`."""
    crossings = []
    for src in nl.ffs:
        src_rst = src.async_reset
        if src_rst is None:
            continue  # source flop has no async reset -> not a reset-domain source
        src_rst_name = nl.net_name(src_rst)
        sinks, _ = nl.comb_fanout_to_ffs(src.q_bits)
        for dst, port in sinks:
            # only data-capture ports create a data reset-domain crossing.
            if port not in ("D", "AD", "EN"):
                continue
            if dst.name == src.name:
                continue
            dst_rst = dst.async_reset
            dst_rst_name = nl.net_name(dst_rst) if dst_rst is not None else None
            if dst_rst_name == src_rst_name:
                continue  # same async-reset domain -> no crossing
            crossings.append({
                "src_ff": src.name,
                "src_ff_q": nl.net_name(src.q_bits[0]) if src.q_bits else None,
                "src_reset": src_rst_name,
                "dst_ff": dst.name,
                "dst_ff_q": nl.net_name(dst.q_bits[0]) if dst.q_bits else None,
                "dst_port": port,
                "dst_reset": dst_rst_name,
            })
    # de-duplicate on (src_ff, dst_ff, dst_port)
    seen = set()
    uniq = []
    for c in crossings:
        key = (c["src_ff"], c["dst_ff"], c["dst_port"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    uniq.sort(key=lambda c: (c["src_reset"] or "", str(c["dst_reset"]),
                             c["src_ff"], c["dst_ff"]))
    return uniq


def emit_sva(nl, crossings):
    """Emit a bind-able SVA module skeleton for each crossing (functional RDC)."""
    lines = ["// auto-generated RDC assertions (V39)"]
    for i, c in enumerate(crossings):
        src_q = c["src_ff_q"]
        dst_q = c["dst_ff_q"]
        rst = c["src_reset"]
        # While the source reset is asserted the destination data must be stable
        # (a proper reset-domain isolation holds the crossing data steady).
        lines.append(
            "// rdc_%d: %s (rst %s) -> %s\n"
            "// assert property (@(posedge clk) %s |-> $stable(%s));"
            % (i, src_q, rst, dst_q, rst, dst_q))
    return "\n".join(lines) + "\n"


def analyze(sources, top=None):
    nl = load_netlist(sources, top=top)
    crossings = find_rdcs(nl)
    return nl, crossings


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.rdc",
        description="Reset-domain-crossing structural detector (V39)")
    ap.add_argument("sources", nargs="+", help="Verilog/RTLIL source files")
    ap.add_argument("--top", default=None, help="top module name")
    ap.add_argument("--json", default=None, help="write report JSON to this path")
    ap.add_argument("--emit-sva", default=None, help="write SVA skeleton to path")
    args = ap.parse_args(argv)

    nl, crossings = analyze(args.sources, top=args.top)

    report = {
        "top": nl.top,
        "num_flops": len(nl.ffs),
        "num_rdc": len(crossings),
        "crossings": crossings,
        "unknown_cell_types": sorted(nl.unknown_cell_types),
    }
    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2)
    if args.emit_sva:
        with open(args.emit_sva, "w") as f:
            f.write(emit_sva(nl, crossings))

    print(json.dumps(report, indent=2))
    if crossings:
        print("RDC: %d reset-domain crossing(s) found" % len(crossings),
              file=sys.stderr)
        return 1
    print("RDC: clean (0 crossings)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
