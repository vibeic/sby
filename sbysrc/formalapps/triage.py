#
# V46 - Automated formal/sim trace triage
#
# Turns a raw failing trace into a structured triage report: which assertion
# fired, its RTL source location, the first clock cycle it failed on, and the
# values of the observable design signals at that point (the counterexample
# slice).  Program-first - the AI narrates from these structured facts instead
# of eyeballing a waveform.
#
# The trace is produced by the stock yosys `sim -a` engine (deterministic,
# assertion-aware) and parsed here:
#   * the sim log gives every "Assert <cell> (<file>:<loc>) failed." line -> the
#     authoritative RTL source span of each failing property;
#   * the VCD gives the ground-truth waveform, including the registered assert
#     CHECK/EN signals, so the FIRST failing clock cycle and the signal slice at
#     that cycle are recovered exactly.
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

_ASSERT_LOG_RE = re.compile(r"Assert\s+(\S+)\s+\(([^)]+)\)\s+failed")
_VAR_RE = re.compile(r"\$var\s+\w+\s+(\d+)\s+(\S+)\s+(.+?)\s+\$end")


def _clean_name(name):
    # VCD escapes identifiers with a leading backslash; drop it.
    return name[1:] if name.startswith("\\") else name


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


def _assert_ids(vcd):
    """Group VCD $formal CHECK/EN pairs by their assert id + source line."""
    pairs = {}
    for name in vcd.name2sym:
        for suf in ("_CHECK", "_EN"):
            if name.endswith(suf) and "$formal$" in name:
                base = name[: -len(suf)]
                pairs.setdefault(base, {})[suf] = name
    out = {}
    for base, d in pairs.items():
        if "_CHECK" in d and "_EN" in d:
            m = re.search(r"\$formal\$([^$]+):(\d+)\$", base)
            fl = (m.group(1), int(m.group(2))) if m else (None, None)
            out[base] = {"check": d["_CHECK"], "en": d["_EN"],
                         "src_file": fl[0], "src_line": fl[1]}
    return out


def run_sim(sources, top, clock, cycles):
    yosys = _find_yosys()
    with tempfile.TemporaryDirectory() as td:
        vcd_path = os.path.join(td, "trace.vcd")
        reads = "; ".join("read_verilog -formal %s" % s for s in sources)
        script = ("%s; prep -top %s; sim -clock %s -n %d -vcd %s -a"
                  % (reads, top, clock, cycles, vcd_path))
        proc = subprocess.run([yosys, "-p", script],
                              capture_output=True, text=True)
        log = proc.stdout + proc.stderr
        vcd = VCD(vcd_path) if os.path.exists(vcd_path) else None
    return log, vcd


def triage(sources, top, clock="clk", cycles=40, window=6):
    log, vcd = run_sim(sources, top, clock, cycles)

    # authoritative RTL source spans from the sim log
    log_asserts = {}
    for m in _ASSERT_LOG_RE.finditer(log):
        cell, src = m.group(1), m.group(2)
        fn, ln = _src_file_line(src)
        log_asserts[(fn, ln)] = {"assert_cell": cell, "src": src,
                                 "src_file": fn, "src_line": ln}

    failures = []
    if vcd is not None:
        import collections
        aids = _assert_ids(vcd)
        # first-failing cycle for each assert straight from the VCD waveform
        first = {}
        user_names = [n for n in vcd.name2sym
                      if not n.startswith("$") and n != clock]
        history = collections.deque(maxlen=window)
        for cyc, t, st in vcd.cycles(clock):
            slice_now = {n: st.get(n) for n in user_names}
            history.append({"cycle": cyc, "signals": slice_now})
            for base, a in aids.items():
                if base in first:
                    continue
                chk = st.get(a["check"])
                en = st.get(a["en"])
                if en == 1 and chk == 0:
                    first[base] = {
                        "src_file": a["src_file"],
                        "src_line": a["src_line"],
                        "first_fail_cycle": cyc,
                        "first_fail_vcd_time": t,
                        "trace_slice": slice_now,
                        # minimal failing slice: the cycles leading up to the fail
                        "window": list(history),
                    }
        for base, f in first.items():
            key = (f["src_file"], f["src_line"])
            meta = log_asserts.get(key, {})
            failures.append({
                "assert_cell": meta.get("assert_cell"),
                "src": meta.get("src"),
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
