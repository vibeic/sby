#
# V40 - Clock-domain-crossing structural analysis: glitch / reconvergence /
#       combinational CDC, hierarchical roll-up and waiver management
#
# A clock-domain crossing exists when the output of a flip-flop clocked by
# CLK_A is captured (through combinational logic only) by a flip-flop clocked
# by a different CLK_B.  Finding the crossing is the easy half; the half that
# decides whether a CDC report is worth reading is the CLASSIFICATION, because
# a checker that flags every crossing is exactly as useless as one that flags
# none - real designs are full of crossings that are correctly synchronised.
#
# So each crossing is classified against the destination structure:
#
#   UNSYNCHRONIZED  the destination is not a >=2-stage flop chain in its own
#                   domain.  One flop is not a synchroniser: its output can
#                   still be metastable when it is used.
#   GLITCH_PRONE    combinational logic sits in the crossing path.  A
#                   synchroniser samples whatever it is given, and combinational
#                   logic between two source flops can produce a transient the
#                   source domain never intended to publish -- this is the
#                   "combinational CDC" case, and it is a real bug even when the
#                   destination synchroniser is textbook-correct.
#   RECONVERGENCE   two or more bits crossing the SAME domain boundary are
#                   synchronised SEPARATELY and then recombine in downstream
#                   combinational logic.  Each synchroniser resolves
#                   independently, so the destination can observe a combination
#                   of source bits that never existed at the source (gray-code
#                   and one-hot encodings exist precisely to avoid this).
#   OK              a clean >=2-stage synchroniser with no combinational logic
#                   in the path and no reconvergence.
#
# The stage chain is only followed while it stays clean: if a synchroniser's
# first stage fans out anywhere other than the next stage, the chain stops
# there, because that fan-out is consuming a possibly-metastable value.
#
# Everything here is purely structural over the coarse yosys netlist -- no SAT,
# no SMT -- so the reported counts are exact and reproducible.
#
# Waivers are matched by fnmatch glob on the source/destination net names.  A
# waiver that matches nothing is reported as STALE rather than silently
# ignored, so a waiver file cannot rot into a blanket suppression.
#

import argparse
import fnmatch
import json
import sys

from .netlist import load_netlist

# ports at which a flip-flop captures data (an async-reset or clock port is not
# a data crossing)
_DATA_PORTS = ("D", "AD", "EN")


def _instance_map(nl):
    """bit -> instance path, from the hierarchical net names yosys keeps after
    `flatten`.  A bit is usually visible under several names; the dotted ones
    are the ones that say which instance the logic came from."""
    inst = {}
    for name, net in nl.netnames.items():
        if "." not in name:
            continue
        path = name.rsplit(".", 1)[0]
        for b in net.get("bits", []):
            if not isinstance(b, str):
                inst.setdefault(b, path)
    return inst


def _clk(nl, ff):
    return nl.net_name(ff.clk) if ff.clk is not None else None


def sync_chain(nl, ff):
    """Follow a synchroniser chain forward from `ff` while it stays clean.

    Returns (depth, last_ff).  The chain only advances through a flop whose Q
    goes to exactly one further flop in the same clock domain with no
    combinational logic in between: any other fan-out means a possibly
    metastable value is already being consumed, so the chain ends there.
    """
    depth = 1
    cur = ff
    seen = {ff.name}
    while True:
        sinks, traversed = nl.comb_fanout_to_ffs(cur.q_bits)
        if traversed:
            break
        data_sinks = [(f, p) for f, p in sinks if p in _DATA_PORTS]
        if len(sinks) != 1 or len(data_sinks) != 1:
            break
        nxt, _port = data_sinks[0]
        if nxt.name in seen or _clk(nl, nxt) != _clk(nl, cur):
            break
        seen.add(nxt.name)
        cur = nxt
        depth += 1
    return depth, cur


def find_cdcs(nl):
    """Return the list of clock-domain crossings, each already classified."""
    inst = _instance_map(nl)
    crossings = []
    for src in nl.ffs:
        src_clk = _clk(nl, src)
        if src_clk is None:
            continue
        sinks, traversed = nl.comb_fanout_to_ffs(src.q_bits)
        for dst, port in sinks:
            if port not in _DATA_PORTS:
                continue
            if dst.name == src.name:
                continue
            dst_clk = _clk(nl, dst)
            if dst_clk is None or dst_clk == src_clk:
                continue
            # Combinational logic between THIS source and THIS destination.
            # `traversed` is the whole fan-out cone of the source, so it would
            # over-report a source that reaches one flop directly and another
            # through logic; the crossing is direct exactly when the
            # destination's capture port is wired to the source's Q bits.
            capture = nl.cells[dst.name]["connections"].get(port, [])
            direct = bool(set(capture) & set(src.q_bits))
            comb = [] if direct else sorted(traversed)
            depth, last = sync_chain(nl, dst)
            issues = []
            if depth < 2:
                issues.append("UNSYNCHRONIZED")
            if comb:
                issues.append("GLITCH_PRONE")
            src_q = nl.net_name(src.q_bits[0]) if src.q_bits else None
            dst_q = nl.net_name(dst.q_bits[0]) if dst.q_bits else None
            crossings.append({
                "src_ff": src.name,
                "src_ff_q": src_q,
                "src_clock": src_clk,
                "dst_ff": dst.name,
                "dst_ff_q": dst_q,
                "dst_clock": dst_clk,
                "dst_port": port,
                "sync_depth": depth,
                "sync_last_ff": last.name,
                "comb_in_path": comb,
                "instance": inst.get(dst.q_bits[0]) if dst.q_bits else None,
                "issues": issues,
                "status": "OK" if not issues else issues[0],
            })
    seen = set()
    uniq = []
    for c in crossings:
        key = (c["src_ff"], c["dst_ff"], c["dst_port"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    uniq.sort(key=lambda c: (c["src_clock"], c["dst_clock"],
                             c["src_ff"], c["dst_ff"]))
    return uniq


def find_reconvergence(nl, crossings):
    """Find separately-synchronised bits of one domain boundary that recombine.

    Two crossings reconverge when their synchroniser chains END in different
    flops and the combinational cones fed by those two end-stages overlap: the
    destination is then computing on two values that resolved independently.
    """
    groups = {}
    for c in crossings:
        if c["sync_depth"] < 2:
            continue
        groups.setdefault((c["src_clock"], c["dst_clock"]), []).append(c)

    by_name = {ff.name: ff for ff in nl.ffs}
    findings = []
    for (src_clk, dst_clk), members in sorted(groups.items()):
        cones = {}
        for c in members:
            last = by_name.get(c["sync_last_ff"])
            if last is None:
                continue
            _sinks, traversed = nl.comb_fanout_to_ffs(last.q_bits)
            cones[c["sync_last_ff"]] = (c, set(traversed))
        names = sorted(cones)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                shared = cones[a][1] & cones[b][1]
                if not shared:
                    continue
                findings.append({
                    "src_clock": src_clk,
                    "dst_clock": dst_clk,
                    "sync_a": a,
                    "sync_a_src": cones[a][0]["src_ff_q"],
                    "sync_b": b,
                    "sync_b_src": cones[b][0]["src_ff_q"],
                    "shared_logic": sorted(shared),
                })
    return findings


def apply_waivers(crossings, reconvergences, waivers):
    """Mark findings a waiver covers, and return the waivers that matched
    nothing.  Matching is fnmatch glob on the source/destination net names."""
    used = set()

    def match(w, src, dst, port):
        if not fnmatch.fnmatch(src or "", w.get("src", "*")):
            return False
        if not fnmatch.fnmatch(dst or "", w.get("dst", "*")):
            return False
        if "port" in w and w["port"] != port:
            return False
        return True

    for c in crossings:
        if not c["issues"]:
            continue
        for i, w in enumerate(waivers):
            if match(w, c["src_ff_q"], c["dst_ff_q"], c["dst_port"]):
                c["status"] = "WAIVED"
                c["waiver_reason"] = w.get("reason", "")
                used.add(i)
                break
    for r in reconvergences:
        for i, w in enumerate(waivers):
            if match(w, r["sync_a_src"], r["sync_b_src"], None):
                r["status"] = "WAIVED"
                r["waiver_reason"] = w.get("reason", "")
                used.add(i)
                break
    return [w for i, w in enumerate(waivers) if i not in used]


def analyze(sources, top=None, waivers=None):
    nl = load_netlist(sources, top=top, extra_yosys=["flatten"])
    crossings = find_cdcs(nl)
    reconvergences = find_reconvergence(nl, crossings)
    for r in reconvergences:
        r.setdefault("status", "RECONVERGENCE")
    stale = apply_waivers(crossings, reconvergences, list(waivers or []))
    return nl, crossings, reconvergences, stale


def build_report(nl, crossings, reconvergences, stale):
    violations = [c for c in crossings
                  if c["issues"] and c["status"] != "WAIVED"]
    live_reconv = [r for r in reconvergences if r["status"] != "WAIVED"]
    by_instance = {}
    for c in violations:
        by_instance[c["instance"] or "(top)"] = \
            by_instance.get(c["instance"] or "(top)", 0) + 1
    return {
        "top": nl.top,
        "num_flops": len(nl.ffs),
        "clock_domains": sorted({c["src_clock"] for c in crossings}
                                | {c["dst_clock"] for c in crossings}),
        "num_crossings": len(crossings),
        "num_unsynchronized": sum(1 for c in crossings
                                  if "UNSYNCHRONIZED" in c["issues"]),
        "num_glitch_prone": sum(1 for c in crossings
                                if "GLITCH_PRONE" in c["issues"]),
        "num_reconvergence": len(live_reconv),
        "num_waived": sum(1 for c in crossings if c["status"] == "WAIVED")
                      + sum(1 for r in reconvergences
                            if r["status"] == "WAIVED"),
        "num_violations": len(violations) + len(live_reconv),
        "by_instance": by_instance,
        "crossings": crossings,
        "reconvergences": reconvergences,
        "stale_waivers": stale,
        "unknown_cell_types": sorted(nl.unknown_cell_types),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.cdc",
        description="Clock-domain-crossing structural analysis: glitch / "
                    "reconvergence / combinational CDC + waivers (V40)")
    ap.add_argument("sources", nargs="+", help="Verilog/RTLIL source files")
    ap.add_argument("--top", default=None, help="top module name")
    ap.add_argument("--waivers", default=None,
                    help="JSON waiver file: {\"waivers\": [{\"src\": glob, "
                         "\"dst\": glob, \"reason\": str}]}")
    ap.add_argument("--json", default=None, help="write report JSON here")
    args = ap.parse_args(argv)

    waivers = []
    if args.waivers:
        with open(args.waivers) as f:
            waivers = json.load(f).get("waivers", [])

    nl, crossings, reconvergences, stale = analyze(
        args.sources, top=args.top, waivers=waivers)
    report = build_report(nl, crossings, reconvergences, stale)

    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))

    if stale:
        print("CDC: %d stale waiver(s) matched nothing" % len(stale),
              file=sys.stderr)
    if report["num_violations"]:
        print("CDC: %d unwaived violation(s) in %d crossing(s)"
              % (report["num_violations"], report["num_crossings"]),
              file=sys.stderr)
        return 1
    print("CDC: clean (%d crossing(s), all synchronised or waived)"
          % report["num_crossings"], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
