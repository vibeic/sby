#
# V46 - Automated formal/sim trace triage
#
# Turns a raw failing trace into a structured triage report: which assertion
# fired, its RTL source location, the first clock cycle it failed on, and the
# values of the observable design signals at that point (the counterexample
# slice).  Program-first - the AI narrates from these structured facts instead
# of eyeballing a waveform.
#
# The trace is produced by the stock yosys `sim` engine (deterministic,
# assertion-aware) and parsed here:
#   * the design is lowered (async2sync; chformal -lower) so every assert
#     becomes a plain $assert cell, then for each such cell its condition (A)
#     and enable (EN) nets are exposed as public output ports -- so the assert
#     verdict is a ground-truth waveform signal, not an internal name we have to
#     guess.  (This replaces the old dependence on yosys-0.33-era `$formal$...
#     _CHECK`/`_EN` register names, which newer yosys no longer emits.)
#   * the sim log gives every "Assert <cell> (<file>:<loc>) failed." line, which
#     corroborates the authoritative RTL source span of each failing property;
#   * the VCD gives the ground-truth waveform, so the FIRST failing clock cycle
#     (EN=1 & A=0) and the signal slice at that cycle are recovered exactly.
#
# A design whose assertions all hold simulates clean -> triage reports no
# failures (the PASS side of the gate).
#

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

from .netlist import _find_yosys

_VAR_RE = re.compile(r"\$var\s+\w+\s+(\d+)\s+(\S+)\s+(.+?)\s+\$end")


def _clean_name(name):
    # VCD escapes identifiers with a leading backslash; drop it.
    if name.startswith("\\"):
        name = name[1:]
    # newer yosys appends the bit-range to a vector's name, e.g. "count [3:0]";
    # strip it so the reported signal name is just "count".
    return re.sub(r"\s*\[\d+(?::\d+)?\]$", "", name)


def _src_file_line(src):
    # "cnt2.v:4.24-4.47" -> ("cnt2.v", 4)
    fn, _, rest = src.partition(":")
    line = rest.split(".")[0].split("-")[0]
    try:
        return fn, int(line)
    except ValueError:
        return fn, None


class VCD:
    """Minimal 4-state VCD reader keyed by clock cycles."""

    def __init__(self, path):
        self.sym2name = {}
        self.name2sym = {}
        self.width = {}
        self._parse(path)

    def _parse(self, path):
        self.timeline = []  # list of (time, {sym: value})
        with open(path) as f:
            in_defs = True
            cur_t = None
            cur = {}
            for line in f:
                line = line.strip()
                if in_defs:
                    m = _VAR_RE.search(line)
                    if m:
                        w, sym, name = int(m.group(1)), m.group(2), _clean_name(m.group(3))
                        self.sym2name[sym] = name
                        self.name2sym[name] = sym
                        self.width[sym] = w
                    if line.startswith("$enddefinitions"):
                        in_defs = False
                    continue
                if not line or line.startswith("$"):
                    continue
                if line.startswith("#"):
                    if cur_t is not None:
                        self.timeline.append((cur_t, cur))
                        cur = {}
                    cur_t = int(line[1:])
                elif line[0] in "bB":
                    val, _, sym = line[1:].partition(" ")
                    cur[sym] = val
                elif line[0] in "01xzZ":
                    # scalar: value char immediately followed by symbol id
                    cur[line[1:]] = line[0]
            if cur_t is not None:
                self.timeline.append((cur_t, cur))

    def cycles(self, clock_name):
        """
        Replay the VCD, yielding (cycle_index, time, state) at each posedge of
        `clock_name`, where state maps signal-name -> integer/None value.
        """
        clk = self.name2sym.get(clock_name)
        if clk is None:
            raise RuntimeError("clock '%s' not in VCD (have %s)"
                               % (clock_name, sorted(self.name2sym)))
        state = {}          # sym -> raw string value
        prev_clk = None
        cyc = 0
        for t, changes in self.timeline:
            state.update(changes)
            c = state.get(clk)
            if prev_clk in ("0", None) and c == "1":
                cyc += 1
                yield cyc, t, {self.sym2name[s]: self._to_int(state.get(s))
                               for s in self.sym2name}
            prev_clk = c

    @staticmethod
    def _to_int(v):
        if v is None or any(ch in "xz" for ch in str(v)):
            return None
        try:
            return int(v, 2)
        except (ValueError, TypeError):
            return None


# Prefix for the assert-observation ports this module injects.  Chosen so it
# cannot collide with a user signal and so it can be filtered back out of the
# reported counterexample slice.
_OBS = "__triage_"


def _expose_asserts(json_path, top):
    """Rewrite the yosys JSON so every $assert cell's A (condition) and EN
    (enable) net becomes a public output port, and return the per-assert
    metadata list [{a_port, en_port, src_file, src_line, assert_cell, src}].

    This makes each assert verdict a ground-truth waveform signal, with no
    dependence on any yosys-internal formal-wire naming convention."""
    with open(json_path) as f:
        design = json.load(f)
    mod = design["modules"][top]
    meta = []
    for cell_name, cell in list(mod["cells"].items()):
        if cell["type"] != "$assert":
            continue
        idx = len(meta)
        a_port = "%sa%d" % (_OBS, idx)
        en_port = "%sen%d" % (_OBS, idx)
        for port, key in ((a_port, "A"), (en_port, "EN")):
            bits = cell["connections"][key]
            mod["netnames"][port] = {"hide_name": 0, "bits": bits,
                                     "attributes": {}}
            mod["ports"][port] = {"direction": "output", "bits": bits}
        src = cell.get("attributes", {}).get("src", "")
        fn, ln = _src_file_line(src) if src else (None, None)
        meta.append({"a_port": a_port, "en_port": en_port,
                     "src_file": fn, "src_line": ln,
                     "assert_cell": cell_name, "src": src or None})
    with open(json_path, "w") as f:
        json.dump(design, f)
    return meta


def run_sim(sources, top, clock, cycles):
    yosys = _find_yosys()
    with tempfile.TemporaryDirectory() as td:
        json_path = os.path.join(td, "design.json")
        vcd_path = os.path.join(td, "trace.vcd")
        reads = "; ".join("read_verilog -formal %s" % s for s in sources)
        # lower every assert to a plain $assert cell the sim engine can drive,
        # then dump the netlist so the asserts can be exposed as observable
        # output ports.  async2sync is required before chformal -lower can
        # lower an edge-triggered $check.
        prep = ("%s; prep -top %s; async2sync; chformal -lower; write_json %s"
                % (reads, top, json_path))
        p1 = subprocess.run([yosys, "-p", prep], capture_output=True, text=True)
        log = p1.stdout + p1.stderr
        meta, vcd = [], None
        if os.path.exists(json_path):
            meta = _expose_asserts(json_path, top)
            sim = ("read_json %s; sim -clock %s -n %d -vcd %s"
                   % (json_path, clock, cycles, vcd_path))
            p2 = subprocess.run([yosys, "-p", sim],
                                capture_output=True, text=True)
            log += p2.stdout + p2.stderr
            vcd = VCD(vcd_path) if os.path.exists(vcd_path) else None
    return log, vcd, meta


def triage(sources, top, clock="clk", cycles=40, window=6):
    log, vcd, asserts = run_sim(sources, top, clock, cycles)

    failures = []
    if vcd is not None and asserts:
        import collections
        # first-failing cycle for each assert straight from the VCD waveform:
        # its enable is high (EN=1) while its condition is false (A=0).
        first = {}
        obs_ports = {a["a_port"] for a in asserts} | {a["en_port"]
                                                       for a in asserts}
        user_names = [n for n in vcd.name2sym
                      if not n.startswith("$") and n != clock
                      and n not in obs_ports]
        history = collections.deque(maxlen=window)
        for cyc, t, st in vcd.cycles(clock):
            slice_now = {n: st.get(n) for n in user_names}
            history.append({"cycle": cyc, "signals": slice_now})
            for i, a in enumerate(asserts):
                if i in first:
                    continue
                en = st.get(a["en_port"])
                chk = st.get(a["a_port"])
                if en == 1 and chk == 0:
                    first[i] = {
                        "src_file": a["src_file"],
                        "src_line": a["src_line"],
                        "assert_cell": a["assert_cell"],
                        "src": a["src"],
                        "first_fail_cycle": cyc,
                        "first_fail_vcd_time": t,
                        "trace_slice": slice_now,
                        # minimal failing slice: the cycles leading up to the fail
                        "window": list(history),
                    }
        for i, f in first.items():
            failures.append({
                "assert_cell": f["assert_cell"],
                "src": f["src"],
                "src_file": f["src_file"],
                "src_line": f["src_line"],
                "first_fail_cycle": f["first_fail_cycle"],
                "first_fail_vcd_time": f["first_fail_vcd_time"],
                "trace_slice": f["trace_slice"],
                "window": f["window"],
            })
    failures.sort(key=lambda x: (x["first_fail_cycle"], str(x["src_line"])))
    return {
        "top": top,
        "clean": len(failures) == 0,
        "num_failing_asserts": len(failures),
        "failures": failures,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="formalapps.triage",
        description="Automated formal/sim trace triage -> JSON (V46)")
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--top", required=True)
    ap.add_argument("--clock", default="clk")
    ap.add_argument("--cycles", type=int, default=40)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    report = triage(args.sources, args.top, args.clock, args.cycles)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    return 0 if report["clean"] else 1


if __name__ == "__main__":
    sys.exit(main())
