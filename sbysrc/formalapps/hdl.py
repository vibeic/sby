#
# HDL-level primitives: port interfaces, declarations, state-register
# detection and statement injection.  Shared by every app that builds a harness.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import json
import os
import re
import subprocess

from .props import _strip_comments


def _decl(width, name):
    return f"[{width - 1}:0] {name}" if width > 1 else name


def module_ports(files, top, workdir, yosys_exe="yosys"):
    """Return {port_name: (direction, width)} for `top`, via yosys' own
    elaboration -- so the interface we compare is the interface yosys sees,
    not a regex guess at the Verilog header."""
    os.makedirs(workdir, exist_ok=True)
    names = []
    for name, content in files:
        with open(os.path.join(workdir, name), "w") as f:
            f.write(content)
        names.append(name)
    out = os.path.join(workdir, "ports.json")
    cmd = "; ".join([
        "read_verilog -formal " + " ".join(names),
        f"hierarchy -check -top {top}",
        "proc",
        f"write_json {out}",
    ])
    proc = subprocess.run([yosys_exe, "-q", "-p", cmd], cwd=workdir,
                          capture_output=True, text=True)
    if not os.path.exists(out):
        raise RuntimeError(
            f"yosys could not elaborate top module '{top}':\n"
            + (proc.stdout + proc.stderr)[-2000:])
    with open(out) as f:
        design = json.load(f)
    mod = design["modules"].get(top)
    if mod is None:
        raise RuntimeError(f"module '{top}' missing from the yosys design")
    ports = {}
    for pname, pdef in mod.get("ports", {}).items():
        ports[pname] = (pdef["direction"], len(pdef["bits"]))
    return ports


def map_ports(gold_ports, gate_ports):
    """Map gold ports onto gate ports by name.  Returns
    (inputs, outputs, unmatched) where inputs/outputs are lists of
    (name, width) present on BOTH sides with the same direction and width, and
    unmatched lists every port that could not be paired -- reported, never
    silently dropped: an unmapped output means the two designs were NOT
    compared over their whole interface."""
    inputs, outputs, unmatched = [], [], []
    for name, (direction, width) in gold_ports.items():
        other = gate_ports.get(name)
        if other is None:
            unmatched.append({"port": name, "side": "gold",
                              "reason": "absent in gate"})
            continue
        if other[0] != direction or other[1] != width:
            unmatched.append({
                "port": name, "side": "both",
                "reason": f"gold {direction}[{width}] vs "
                          f"gate {other[0]}[{other[1]}]"})
            continue
        if direction == "input":
            inputs.append((name, width))
        elif direction == "output":
            outputs.append((name, width))
        else:
            unmatched.append({"port": name, "side": "both",
                              "reason": f"unsupported direction {direction}"})
    for name in gate_ports:
        if name not in gold_ports:
            unmatched.append({"port": name, "side": "gate",
                              "reason": "absent in gold"})
    return inputs, outputs, unmatched


_DFF_TYPES = ("$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe",
              "$aldff", "$aldffe", "$dffsr", "$dffsre")


def detect_state_registers(files, top, workdir, yosys_exe="yosys",
                           min_bits=2, max_bits=5):
    """Find candidate control-state registers in the elaborated design.

    A candidate is a named net that is (a) the Q of a flip-flop and (b) decoded
    -- compared for equality, or used as a mux/case selector.  That is the
    structural signature of control state as opposed to a datapath register.
    Returns a list of {name, width, values} sorted by name.
    """
    os.makedirs(workdir, exist_ok=True)
    names = []
    for name, content in files:
        with open(os.path.join(workdir, name), "w") as f:
            f.write(content)
        names.append(name)
    out = os.path.join(workdir, "netlist.json")
    cmd = "; ".join([
        "read_verilog -formal " + " ".join(names),
        f"hierarchy -check -top {top}",
        "proc",
        "opt_clean",
        f"write_json {out}",
    ])
    proc = subprocess.run([yosys_exe, "-q", "-p", cmd], cwd=workdir,
                          capture_output=True, text=True)
    if not os.path.exists(out):
        raise RuntimeError(
            f"yosys could not elaborate '{top}':\n"
            + (proc.stdout + proc.stderr)[-2000:])
    with open(out) as f:
        mod = json.load(f)["modules"][top]

    # every bit vector that comes out of a flip-flop
    reg_bits = set()
    for cell in mod.get("cells", {}).values():
        if cell["type"] in _DFF_TYPES:
            q = cell["connections"].get("Q", [])
            reg_bits.add(tuple(q))

    # every bit that is decoded somewhere
    decoded = set()
    for cell in mod.get("cells", {}).values():
        ports = []
        if cell["type"] in ("$eq", "$ne", "$eqx", "$nex"):
            ports = ["A", "B"]
        elif cell["type"] in ("$mux", "$pmux", "$bmux", "$demux"):
            ports = ["S"]
        for p in ports:
            for bit in cell["connections"].get(p, []):
                if isinstance(bit, int):
                    decoded.add(bit)

    candidates = []
    for name, net in mod.get("netnames", {}).items():
        if name.startswith("$"):
            continue
        bits = tuple(net["bits"])
        if bits not in reg_bits:
            continue
        if not (min_bits <= len(bits) <= max_bits):
            continue
        if not any(b in decoded for b in bits if isinstance(b, int)):
            continue
        candidates.append({"name": name, "width": len(bits),
                           "values": 1 << len(bits)})
    return sorted(candidates, key=lambda c: c["name"])


_MODULE_RE_TMPL = r"\bmodule\s+{}\b"


def inject_statements(files, top, statements, clk, decls=()):
    """Return the file set with `decls` and a clocked block of `statements`
    added inside `top`, just before its `endmodule`.

    The properties AEP emits talk about a register inside the design, so they
    have to live inside the module -- yosys has no verific `bind`.  Comment
    regions are blanked before the boundary search so a commented-out
    `endmodule` cannot be mistaken for the real one.
    """
    block = [""] + list(decls) + [f"    always @(posedge {clk}) begin"] \
        + [f"        {s}" for s in statements] + ["    end", ""]
    text_block = "\n".join(block)
    out, injected = [], False
    for name, content in files:
        scan = _strip_comments(content)
        m = re.search(_MODULE_RE_TMPL.format(re.escape(top)), scan)
        if m and not injected:
            end = re.search(r"\bendmodule\b", scan[m.end():])
            if end is None:
                raise ValueError(f"module '{top}' has no endmodule")
            at = m.end() + end.start()
            content = content[:at] + text_block + content[at:]
            injected = True
        out.append((name, content))
    if not injected:
        raise ValueError(f"could not find module '{top}' in the sources")
    return out
