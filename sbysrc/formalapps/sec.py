#
# V42 - sequential equivalence checking.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .hdl import _decl, map_ports, module_ports
from .runner import run_sby_script


def build_sec_miter(gold_mod, gate_mod, inputs, outputs, latency,
                    reset=None, reset_cycles=0, reset_active_low=False):
    """Emit the SEC miter: both designs driven by the *same* free inputs, the
    gold outputs delayed by `latency` cycles, and one assertion per output pair
    that only fires once the pipeline is full.

    A non-zero `latency` is how pre-vs-post pipelining / retiming is compared:
    gate output at cycle t is required to equal gold output at cycle t-latency.
    Any mismatch at any reachable cycle falsifies the assertion, so the verdict
    is the engine's, not the generator's.
    """
    if not outputs:
        raise ValueError("no output port pairs to compare -- nothing to prove")

    clk_name = None
    for name, width in inputs:
        if width == 1 and name in ("clk", "clock", "i_clk", "clk_i"):
            clk_name = name
            break
    if clk_name is None:
        raise ValueError(
            "could not identify a 1-bit clock input among "
            + ", ".join(n for n, _ in inputs)
            + " -- SEC needs a common clock for the two designs")

    lines = ["`default_nettype none", "", "module sec_miter ("]
    driven = {clk_name}
    if reset is not None and reset_cycles > 0:
        driven.add(reset)
    free_inputs = [(n, w) for n, w in inputs if n not in driven]
    port_decls = [f"    input wire {_decl(w, n)}" for n, w in
                  [(clk_name, 1)] + free_inputs]
    lines.append(",\n".join(port_decls))
    lines.append(");")

    # a driven, deterministic reset pulse so both designs start from the same
    # architectural state (SEC compares behaviour after a common reset)
    if reset is not None and reset_cycles > 0:
        cw = max(1, (reset_cycles + 1).bit_length())
        lines += [
            f"    reg [{cw - 1}:0] rst_cnt = 0;",
            f"    always @(posedge {clk_name})",
            f"        if (rst_cnt < {reset_cycles}) rst_cnt <= rst_cnt + 1;",
            f"    wire rst_active = (rst_cnt < {reset_cycles});",
            f"    wire {reset} = "
            + (f"~rst_active;" if reset_active_low else "rst_active;"),
        ]

    for n, w in outputs:
        lines.append(f"    wire {_decl(w, 'gold_' + n)};")
        lines.append(f"    wire {_decl(w, 'gate_' + n)};")

    def inst(prefix, mod):
        conns = [f".{n}({n})" for n, _ in inputs]
        conns += [f".{n}({prefix}_{n})" for n, _ in outputs]
        return f"    {mod} {prefix}_i (\n        " + \
               ",\n        ".join(conns) + "\n    );"

    lines.append(inst("gold", gold_mod))
    lines.append(inst("gate", gate_mod))

    # align the gold outputs to the gate's pipeline depth
    aligned = {}
    if latency > 0:
        for n, w in outputs:
            for stage in range(1, latency + 1):
                src = f"gold_{n}" if stage == 1 else f"gold_{n}_d{stage - 1}"
                lines.append(f"    reg {_decl(w, f'gold_{n}_d{stage}')};")
                lines.append(f"    always @(posedge {clk_name})"
                             f" gold_{n}_d{stage} <= {src};")
            aligned[n] = f"gold_{n}_d{latency}"
    else:
        for n, _ in outputs:
            aligned[n] = f"gold_{n}"

    # comparison is masked until the alignment pipeline (and the reset pulse)
    # has been flushed -- comparing undefined pipeline stages would be a false
    # counterexample, not a real inequivalence
    warmup = latency + (reset_cycles if reset is not None else 0)
    if warmup > 0:
        cw = max(1, (warmup + 1).bit_length())
        lines += [
            f"    reg [{cw - 1}:0] sec_cnt = 0;",
            f"    always @(posedge {clk_name})",
            f"        if (sec_cnt < {warmup}) sec_cnt <= sec_cnt + 1;",
            f"    wire sec_valid = (sec_cnt >= {warmup});",
        ]
    else:
        lines.append("    wire sec_valid = 1'b1;")

    lines.append(f"    always @(posedge {clk_name}) begin")
    for n, _ in outputs:
        lines.append(
            f"        sec_{n}: assert (!sec_valid || "
            f"(gate_{n} == {aligned[n]}));")
    lines.append("    end")
    lines.append("endmodule")
    lines.append("`default_nettype wire")
    return "\n".join(lines) + "\n"


def app_sec(gold_files, gate_files, gold_top, gate_top, depth, engine,
            sby_exe, latency=0, reset=None, reset_cycles=0,
            reset_active_low=False, yosys_exe="yosys", mode="prove"):
    """Sequential equivalence check of two designs (RTL-vs-RTL, pre-vs-post
    ECO, retiming, clock-gating).

        mode prove  -> PASS means UNBOUNDED equivalence (an actual proof)
        mode bmc    -> PASS means equivalence only up to `depth` cycles, and
                       the verdict is reported as BOUNDED_EQUIVALENT so the
                       weaker claim can never be read as a proof.
    """
    tmp = tempfile.mkdtemp(prefix="formalapps_sec_")
    try:
        gold_ports = module_ports(gold_files, gold_top,
                                  os.path.join(tmp, "gold"), yosys_exe)
        gate_ports = module_ports(gate_files, gate_top,
                                  os.path.join(tmp, "gate"), yosys_exe)
        inputs, outputs, unmatched = map_ports(gold_ports, gate_ports)

        miter = build_sec_miter(
            "__sec_gold", "__sec_gate", inputs, outputs, latency,
            reset=reset, reset_cycles=reset_cycles,
            reset_active_low=reset_active_low)

        wd = os.path.join(tmp, "miter")
        os.makedirs(wd, exist_ok=True)
        files = []
        gold_names, gate_names = [], []
        for name, content in gold_files:
            files.append(("gold_" + name, content))
            gold_names.append("gold_" + name)
        for name, content in gate_files:
            files.append(("gate_" + name, content))
            gate_names.append("gate_" + name)
        files.append(("sec_miter.sv", miter))

        # read each side separately and rename its top, so gold and gate may
        # share module names (the pre/post-ECO case)
        script = [
            "read_verilog -formal " + " ".join(gold_names),
            f"hierarchy -top {gold_top}",
            "proc",
            "design -stash gold",
            "read_verilog -formal " + " ".join(gate_names),
            f"hierarchy -top {gate_top}",
            "proc",
            "design -stash gate",
            f"design -copy-from gold -as __sec_gold {gold_top}",
            f"design -copy-from gate -as __sec_gate {gate_top}",
            "read_verilog -formal sec_miter.sv",
            "prep -top sec_miter",
        ]
        verdict, frame, log = run_sby_script(
            wd, files, script, depth, engine, sby_exe, mode=mode)

        if verdict == "PASS":
            status = "EQUIVALENT" if mode == "prove" else "BOUNDED_EQUIVALENT"
        elif verdict == "FAIL":
            status = "NOT_EQUIVALENT"
        else:
            status = "ERROR"
        return {
            "app": "sec",
            "gold_top": gold_top,
            "gate_top": gate_top,
            "latency": latency,
            "depth": depth,
            "engine": engine,
            "proof_mode": mode,
            "unbounded": mode == "prove",
            "status": status,
            "cex_depth": frame if status == "NOT_EQUIVALENT" else None,
            "num_inputs_mapped": len(inputs),
            "num_outputs_compared": len(outputs),
            "outputs_compared": [n for n, _ in outputs],
            "unmatched_ports": unmatched,
            "interface_complete": not unmatched,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
