#
# V18 - auto-extracted structural properties.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .cover import app_cover
from .fpv import app_fpv
from .hdl import detect_state_registers, inject_statements


def app_aep(files, top, depth, engine, sby_exe, clk="clk", rst=None,
            rst_active_low=False, max_bits=5, reset_cycles=2,
            yosys_exe="yosys"):
    """Auto-extract and prove structural properties -- no spec input.

    For every candidate control-state register, every encoding is classified
    REACHABLE (with a witness depth) or UNREACHABLE (a dead encoding, and a
    signed coverage exclusion), and every reachable encoding is checked for
    being a sink the design can never leave except through reset.
    """
    tmp = tempfile.mkdtemp(prefix="formalapps_aep_")
    try:
        regs = detect_state_registers(files, top, os.path.join(tmp, "det"),
                                      yosys_exe, max_bits=max_bits)
        rst_expr = None
        if rst:
            rst_expr = f"!{rst}" if rst_active_low else f"{rst}"

        # Without a reset the initial state is unconstrained, so EVERY
        # encoding is trivially reachable at depth 1 and nothing is ever a
        # sink -- the analysis would be worthless and, worse, silently clean.
        # A reset pulse is therefore assumed (not driven: the design keeps its
        # own reset port) for the first cycles, after which reset is free
        # again, which is the real operating condition.
        decls, guard_stmts = [], []
        if rst_expr:
            decls = [
                f"    reg [7:0] aep_init_cnt = 8'd0;",
                f"    always @(posedge {clk})",
                f"        if (aep_init_cnt < 8'd{reset_cycles})"
                f" aep_init_cnt <= aep_init_cnt + 8'd1;",
                f"    wire aep_active = (aep_init_cnt >= 8'd{reset_cycles});",
            ]
            guard_stmts = [
                f"aep_assume_reset: assume (!(aep_init_cnt < "
                f"8'd{reset_cycles}) || ({rst_expr}));",
            ]

        # the reset only lands on the first clock edge, so nothing before the
        # pulse has flushed says anything about the design's real states
        active = "aep_active && " if rst_expr else ""

        # one pass: every encoding's reachability
        cover_stmts, cover_of = list(guard_stmts), {}
        for reg in regs:
            for v in range(reg["values"]):
                label = f"aep_{reg['name']}_reach_{v}"
                cover_stmts.append(
                    f"{label}: cover ({active} ({reg['name']} == "
                    f"{reg['width']}'d{v}));")
                cover_of[(reg["name"], v)] = label
        if not regs:
            return {"app": "aep", "top": top, "depth": depth,
                    "engine": engine, "reset_gated": bool(rst_expr),
                    "initial_state_constrained": bool(rst_expr),
                    "num_state_registers": 0,
                    "state_registers": [], "num_dead_encodings": 0,
                    "num_deadlocks": 0, "findings": [], "states": []}
        cov = app_cover(
            inject_statements(files, top, cover_stmts, clk, decls),
            top, depth, engine, sby_exe)
        cov_status = {r["cover"]: r for r in cov["covers"]}

        # Second pass: can the design leave each *reachable* encoding?
        #
        # "was in v last cycle" is registered and the check is an ordinary
        # immediate assert, rather than an SVA |=>: a concurrent property
        # loses its clocking event when the isolation pass replaces its
        # siblings, and the whole point of this layer is that every property
        # is proven in isolation.
        stay_stmts, stay_decls, stay_of = list(guard_stmts), list(decls), {}
        for reg in regs:
            for v in range(reg["values"]):
                c = cov_status.get(cover_of[(reg["name"], v)], {})
                if c.get("status") != "REACHABLE":
                    continue
                label = f"aep_{reg['name']}_stay_{v}"
                flag = f"aep_prev_{reg['name']}_{v}"
                here = f"({reg['name']} == {reg['width']}'d{v})"
                entered = f"{here} && {active}!({rst_expr})" if rst_expr \
                    else here
                stay_decls += [
                    f"    reg {flag} = 1'b0;",
                    f"    always @(posedge {clk}) {flag} <= {entered};",
                ]
                stay_stmts.append(f"{label}: assert (!{flag} || {here});")
                stay_of[(reg["name"], v)] = label
        stay_status = {}
        if len(stay_stmts) > len(guard_stmts):
            fpv = app_fpv(
                inject_statements(files, top, stay_stmts, clk, stay_decls),
                top, depth, engine, sby_exe)
            stay_status = {r["property"]: r for r in fpv["matrix"]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    states, findings = [], []
    for reg in regs:
        for v in range(reg["values"]):
            c = cov_status.get(cover_of[(reg["name"], v)], {})
            reachable = c.get("status") == "REACHABLE"
            entry = {
                "register": reg["name"],
                "encoding": v,
                "reachable": reachable,
                "witness_depth": c.get("witness_depth"),
                "terminal": None,
            }
            if not reachable:
                findings.append({
                    "kind": "dead_encoding",
                    "register": reg["name"], "encoding": v,
                    "detail": "no reachable state assigns this encoding; it "
                              "is dead logic and a signed coverage exclusion",
                })
            else:
                s = stay_status.get(stay_of.get((reg["name"], v)), {})
                # PROVEN "stays put" == the design can never leave it
                entry["terminal"] = s.get("status") == "PROVEN"
                if entry["terminal"]:
                    findings.append({
                        "kind": "deadlock",
                        "register": reg["name"], "encoding": v,
                        "detail": "reachable, and no input sequence leaves it"
                                  + (" except through reset" if rst_expr
                                     else ""),
                    })
            states.append(entry)

    return {
        "app": "aep",
        "top": top,
        "depth": depth,
        "engine": engine,
        "reset_gated": bool(rst_expr),
        # without this the initial state is free and every encoding looks
        # reachable -- the report says so rather than quietly reporting clean
        "initial_state_constrained": bool(rst_expr),
        "num_state_registers": len(regs),
        "state_registers": [r["name"] for r in regs],
        "num_dead_encodings": sum(1 for f in findings
                                  if f["kind"] == "dead_encoding"),
        "num_deadlocks": sum(1 for f in findings if f["kind"] == "deadlock"),
        "findings": findings,
        "states": states,
    }
