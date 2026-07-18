#
# SymbiYosys - vibeic formal-apps: shared yosys netlist front-end
#
# Loads an RTL design through yosys into a coarse (`proc; opt`) RTLIL netlist,
# then exposes exactly the structural primitives the formal apps need:
#
#   * flip-flop enumeration with async-reset / clock domain info
#   * a bit-accurate combinational data-flow graph (Q -> ... -> D) that STOPS at
#     flip-flop boundaries, so "does source-FF fan into dest-FF" is answerable
#     without an external SMT solver.
#
# The cell-port direction tables below are the canonical RTLIL cell set (stable
# across yosys releases).  Unknown cell types are reported, not silently
# mis-modelled, so a detector never invents a false data path.
#

import json
import os
import shutil
import subprocess
import tempfile

# ---------------------------------------------------------------------------
# Canonical RTLIL cell output ports (everything else on a cell is an input).
# ---------------------------------------------------------------------------

# Combinational cells: single 'Y' output unless listed explicitly.
_COMB_Y = {
    "$not", "$pos", "$neg", "$reduce_and", "$reduce_or", "$reduce_xor",
    "$reduce_xnor", "$reduce_bool", "$logic_not", "$and", "$or", "$xor",
    "$xnor", "$shl", "$shr", "$sshl", "$sshr", "$shift", "$shiftx",
    "$logic_and", "$logic_or", "$lt", "$le", "$eq", "$ne", "$eqx", "$nex",
    "$ge", "$gt", "$add", "$sub", "$mul", "$div", "$mod", "$divfloor",
    "$modfloor", "$pow", "$mux", "$pmux", "$bmux", "$demux", "$bwmux",
    "$bweqx", "$lut", "$sop", "$macc", "$concat",
}

_COMB_MULTI = {
    "$fa": {"Y", "C"},
    "$lcu": {"CO"},
    "$alu": {"Y", "CO", "X"},
    "$slice": {"Y"},
}

# Flip-flop / latch cells -> output port is 'Q'.
FF_TYPES = {
    "$dff", "$dffe", "$adff", "$adffe", "$aldff", "$aldffe", "$sdff",
    "$sdffe", "$sdffce", "$dffsr", "$dffsre", "$dlatch", "$adlatch",
    "$dlatchsr", "$sr", "$ff",
}

# Which FF control ports are ASYNCHRONOUS reset/load sources (define a reset
# domain for RDC).  Synchronous reset (SRST) is intentionally excluded - it does
# not create an asynchronous reset-domain crossing.
ASYNC_RESET_PORTS = {
    "$adff": ("ARST",),
    "$adffe": ("ARST",),
    "$adlatch": ("ARST",),
    "$dffsr": ("SET", "CLR"),
    "$dffsre": ("SET", "CLR"),
    "$dlatchsr": ("SET", "CLR"),
    "$aldff": ("ALOAD",),
    "$aldffe": ("ALOAD",),
    "$sr": ("SET", "CLR"),
}

SYNC_RESET_PORTS = {
    "$sdff": ("SRST",),
    "$sdffe": ("SRST",),
    "$sdffce": ("SRST",),
}

CLOCK_PORTS = ("CLK",)


def output_ports(cell_type):
    """Return the set of output-port names for an internal RTLIL cell type."""
    if cell_type in FF_TYPES:
        return {"Q"}
    if cell_type in _COMB_Y:
        return {"Y"}
    if cell_type in _COMB_MULTI:
        return set(_COMB_MULTI[cell_type])
    return None  # unknown / user cell


# ---------------------------------------------------------------------------
# Constant bit ids used by yosys JSON ("0","1","x","z").
# ---------------------------------------------------------------------------
_CONST_BITS = {"0", "1", "x", "z", 0, 1}


def _is_const(bit):
    return isinstance(bit, str)


class FlipFlop:
    __slots__ = ("name", "type", "q_bits", "d_bits", "clk", "arst_bits",
                 "srst_bits", "raw")

    def __init__(self, name, ctype, conn):
        self.name = name
        self.type = ctype
        self.raw = conn
        self.q_bits = list(conn.get("Q", []))
        self.d_bits = list(conn.get("D", conn.get("AD", [])))
        clk = conn.get("CLK", [])
        self.clk = clk[0] if clk else None
        self.arst_bits = []
        for port in ASYNC_RESET_PORTS.get(ctype, ()):
            self.arst_bits += [b for b in conn.get(port, []) if not _is_const(b)]
        self.srst_bits = []
        for port in SYNC_RESET_PORTS.get(ctype, ()):
            self.srst_bits += [b for b in conn.get(port, []) if not _is_const(b)]

    @property
    def async_reset(self):
        """Primary async-reset net bit (defines this FF's reset domain), or None."""
        return self.arst_bits[0] if self.arst_bits else None


class Netlist:
    """Coarse-RTLIL structural view of a single top module."""

    def __init__(self, jmod, top):
        self.top = top
        self.jmod = jmod
        self.cells = jmod.get("cells", {})
        self.ports = jmod.get("ports", {})
        self.netnames = jmod.get("netnames", {})
        self.unknown_cell_types = set()

        # bit -> best human name (prefer top-level input ports).
        self._bit_name = {}
        port_bits = set()
        for pn, pv in self.ports.items():
            for b in pv.get("bits", []):
                if not _is_const(b):
                    port_bits.add(b)
                    self._bit_name.setdefault(b, pn)
        for nn, nv in self.netnames.items():
            bits = nv.get("bits", [])
            for i, b in enumerate(bits):
                if _is_const(b) or b in port_bits:
                    continue
                self._bit_name.setdefault(b, nn if len(bits) == 1 else "%s[%d]" % (nn, i))

        # Enumerate flip-flops.
        self.ffs = []
        for cname, cell in self.cells.items():
            ctype = cell["type"]
            if ctype in FF_TYPES:
                self.ffs.append(FlipFlop(cname, ctype, cell["connections"]))

        # Combinational driver map: bit -> (cell_name, cell_type).  Only comb
        # cells and only their output bits.  FF Q bits are recorded separately.
        self._comb_driver = {}
        self._ff_by_qbit = {}
        for ff in self.ffs:
            for b in ff.q_bits:
                if not _is_const(b):
                    self._ff_by_qbit[b] = ff
        for cname, cell in self.cells.items():
            ctype = cell["type"]
            outs = output_ports(ctype)
            if outs is None:
                self.unknown_cell_types.add(ctype)
                continue
            if ctype in FF_TYPES:
                continue
            for port in outs:
                for b in cell["connections"].get(port, []):
                    if not _is_const(b):
                        self._comb_driver[b] = (cname, ctype)

        # Combinational fan-in map: for each comb cell, its input bits.
        self._comb_inputs = {}
        for cname, cell in self.cells.items():
            ctype = cell["type"]
            outs = output_ports(ctype)
            if outs is None or ctype in FF_TYPES:
                continue
            in_bits = []
            for port, bits in cell["connections"].items():
                if port in outs:
                    continue
                in_bits += [b for b in bits if not _is_const(b)]
            self._comb_inputs[cname] = in_bits

        # bit -> list of comb cells that read it (input fan-out).
        self._comb_readers = {}
        for cname, in_bits in self._comb_inputs.items():
            for b in in_bits:
                self._comb_readers.setdefault(b, []).append(cname)

        # bit -> list of (ff, port) that read it as an input (D / EN / etc.).
        self._ff_readers = {}
        for ff in self.ffs:
            cell = self.cells[ff.name]
            outs = {"Q"}
            for port, bits in cell["connections"].items():
                if port in outs:
                    continue
                for b in bits:
                    if not _is_const(b):
                        self._ff_readers.setdefault(b, []).append((ff, port))

    def bit_name(self, bit):
        if _is_const(bit):
            return "1'b%s" % bit
        return self._bit_name.get(bit, "$bit%d" % bit)

    def net_name(self, bit):
        """Coarse net name (no bit-index) for grouping resets/clocks."""
        n = self.bit_name(bit)
        return n.split("[")[0]

    def comb_fanout_to_ffs(self, start_bits):
        """
        From a set of start bits, follow combinational logic (stopping at FF
        boundaries) and return the set of (ff, port) sinks reached, plus the set
        of comb cells traversed (for the data-path slice).
        """
        seen_bits = set()
        stack = [b for b in start_bits if not _is_const(b)]
        sinks = set()
        traversed = set()
        while stack:
            b = stack.pop()
            if b in seen_bits:
                continue
            seen_bits.add(b)
            for ff, port in self._ff_readers.get(b, []):
                sinks.add((ff, port))
            for cname in self._comb_readers.get(b, []):
                traversed.add(cname)
                cell = self.cells[cname]
                for oport in output_ports(cell["type"]):
                    for ob in cell["connections"].get(oport, []):
                        if not _is_const(ob) and ob not in seen_bits:
                            stack.append(ob)
        return sinks, traversed


def _find_yosys():
    y = os.environ.get("YOSYS", "yosys")
    if shutil.which(y) is None and not os.path.isabs(y):
        raise RuntimeError("yosys not found in PATH (set $YOSYS)")
    return y


def load_netlist(sources, top=None, extra_yosys=None):
    """
    Read `sources` (list of verilog/RTLIL paths) into a coarse RTLIL netlist and
    return a Netlist for the top module.

    `extra_yosys` is an optional list of yosys commands run right after read
    (e.g. `["chformal -assert2assume"]`); it must not remove FFs.
    """
    yosys = _find_yosys()
    with tempfile.TemporaryDirectory() as td:
        jpath = os.path.join(td, "netlist.json")
        cmds = []
        for s in sources:
            cmds.append("read_verilog -formal %s" % s)
        cmds.append("hierarchy -check" + (" -top %s" % top if top else " -auto-top"))
        cmds += (extra_yosys or [])
        # proc + light opt keeps $adff/$dffsr reset semantics intact.
        cmds += ["proc", "opt -nodffe -nosdff", "write_json %s" % jpath]
        script = "; ".join(cmds)
        proc = subprocess.run([yosys, "-q", "-p", script],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError("yosys failed:\n%s\n%s" % (proc.stdout, proc.stderr))
        with open(jpath) as f:
            data = json.load(f)
    mods = data["modules"]
    if top is None:
        # pick the module that is not instantiated anywhere (the real top).
        instantiated = set()
        for mv in mods.values():
            for cv in mv.get("cells", {}).values():
                instantiated.add(cv["type"])
        cands = [m for m in mods if m not in instantiated]
        top = cands[0] if cands else next(iter(mods))
    return Netlist(mods[top], top)
