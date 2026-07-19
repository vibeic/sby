#
# V19 - assertion IP for standard interfaces.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import re
import shutil
import tempfile

from .cover import app_cover
from .fpv import app_fpv
from .hdl import _decl, module_ports


PROTOCOLS = {
    "apb": {
        "doc": "AMBA APB completer (slave)",
        "signals": {
            "psel":    {"pattern": r"psel$",    "required": True},
            "penable": {"pattern": r"penable$", "required": True},
            "pready":  {"pattern": r"pready$",  "required": True},
            "pwrite":  {"pattern": r"pwrite$",  "required": True},
            "paddr":   {"pattern": r"paddr$",   "required": True},
            "pwdata":  {"pattern": r"pwdata$",  "required": False},
            "prdata":  {"pattern": r"prdata$",  "required": False},
            "pslverr": {"pattern": r"pslverr$", "required": False},
        },
        "helpers": [
            # consecutive access-phase cycles the completer has stalled for
            "    reg [15:0] aip_wait = 0;",
            "    always @(posedge {clk})",
            "        if ({psel} && {penable} && !{pready}) aip_wait <= aip_wait + 1;",
            "        else aip_wait <= 0;",
        ],
        "roles": {
            "completer": {
                "assume": [
                    ("r_penable_implies_psel",
                     "PENABLE is only asserted inside a selected transfer",
                     "!{penable} || {psel}"),
                    ("r_setup_then_access",
                     "a setup phase is always followed by its access phase",
                     "!({started} && {past_psel} && !{past_penable})"
                     " || ({psel} && {penable})"),
                    ("r_control_stable_until_ready",
                     "address and direction hold for the whole access phase",
                     "!({started} && {past_psel} && {past_penable}"
                     " && !{past_pready})"
                     " || ({psel} && {penable} && {paddr} == {past_paddr}"
                     " && {pwrite} == {past_pwrite})"),
                    ("r_penable_drops_after_ready",
                     "the access phase ends the cycle after PREADY",
                     "!({started} && {past_psel} && {past_penable}"
                     " && {past_pready}) || !{penable}"),
                ],
                "assert": [
                    ("a_pslverr_only_at_transfer_end",
                     "PSLVERR is only valid in the last cycle of a transfer",
                     "!{pslverr} || ({psel} && {penable} && {pready})"),
                    ("a_ready_within_max_wait",
                     "the completer responds within the wait-state budget",
                     "aip_wait <= {maxwait}"),
                ],
                "cover": [
                    ("c_transfer_completes",
                     "a full transfer is still reachable under the "
                     "environment constraints",
                     "{psel} && {penable} && {pready}"),
                ],
            },
        },
    },
    "valid_ready": {
        "doc": "valid/ready stream producer (AXI-Stream / Avalon-ST style)",
        "signals": {
            "valid": {"pattern": r"valid$", "required": True},
            "ready": {"pattern": r"ready$", "required": True},
            "data":  {"pattern": r"data$",  "required": True},
        },
        "helpers": [],
        "roles": {
            "producer": {
                # the consumer may stall arbitrarily -- a valid/ready sink has
                # no obligations at all, so this role constrains nothing
                "assume": [],
                "assert": [
                    ("a_valid_sticky",
                     "valid is never withdrawn before the handshake",
                     "!({started} && {past_valid} && !{past_ready})"
                     " || {valid}"),
                    ("a_data_stable_while_stalled",
                     "payload holds while the consumer stalls",
                     "!({started} && {past_valid} && !{past_ready})"
                     " || ({data} == {past_data})"),
                ],
                "cover": [
                    ("c_handshake",
                     "a transfer is still reachable",
                     "{valid} && {ready}"),
                    ("c_stall",
                     "a stalled cycle is still reachable -- otherwise the "
                     "stall properties above are vacuous",
                     "{valid} && !{ready}"),
                ],
            },
        },
    },
}


def detect_signals(ports, protocol, overrides=None):
    """Bind the protocol's signal roles to real DUT ports.

    Ports are matched case-insensitively on the protocol's name suffix, so the
    usual decorations (s_apb_psel, PSEL_i, io_valid) bind without a map.  An
    ambiguous match is an error rather than a guess, and an explicit override
    always wins.
    """
    spec = PROTOCOLS[protocol]["signals"]
    overrides = overrides or {}
    mapping, unbound, ambiguous = {}, [], {}
    for role, sdef in spec.items():
        if role in overrides:
            name = overrides[role]
            if name not in ports:
                raise ValueError(
                    f"--map binds {role} to '{name}', which is not a DUT port")
            mapping[role] = name
            continue
        pat = re.compile(sdef["pattern"], re.IGNORECASE)
        hits = [p for p in ports if pat.search(p)]
        if len(hits) == 1:
            mapping[role] = hits[0]
        elif len(hits) > 1:
            ambiguous[role] = sorted(hits)
        elif sdef["required"]:
            unbound.append(role)
    if unbound:
        raise ValueError(
            f"{protocol}: no DUT port matches required signal(s) "
            + ", ".join(unbound) + " -- bind them with --map")
    if ambiguous:
        raise ValueError(
            f"{protocol}: ambiguous binding for "
            + "; ".join(f"{r} -> {'/'.join(h)}" for r, h in ambiguous.items())
            + " -- disambiguate with --map")
    return mapping


def build_aip_checker(ports, dut_mod, protocol, role, mapping, clk,
                      max_wait=16):
    """Emit the AIP checker: the DUT driven by free interface inputs, plus the
    protocol's assume/assert/cover set instantiated on the bound signals."""
    rolespec = PROTOCOLS[protocol]["roles"][role]
    free_inputs = [(n, w) for n, (d, w) in ports.items()
                   if d == "input" and n != clk]
    outputs = [(n, w) for n, (d, w) in ports.items() if d == "output"]

    lines = ["`default_nettype none", "", "module aip_top ("]
    lines.append(",\n".join(
        [f"    input wire {_decl(1, clk)}"]
        + [f"    input wire {_decl(w, n)}" for n, w in free_inputs]))
    lines.append(");")
    for n, w in outputs:
        lines.append(f"    wire {_decl(w, n)};")
    conns = [f".{n}({n})" for n, _ in [(clk, 1)] + free_inputs + outputs]
    lines.append(f"    {dut_mod} dut (\n        "
                 + ",\n        ".join(conns) + "\n    );")

    # one registered copy per bound signal, and a flag saying those copies
    # hold a real previous value rather than their power-up value
    subs = {"clk": clk, "started": "aip_started",
            "maxwait": str(max_wait)}
    lines.append("    reg aip_started = 1'b0;")
    lines.append(f"    always @(posedge {clk}) aip_started <= 1'b1;")
    for srole, sname in sorted(mapping.items()):
        width = ports[sname][1]
        lines.append(f"    reg {_decl(width, 'aip_past_' + sname)};")
        lines.append(f"    always @(posedge {clk})"
                     f" aip_past_{sname} <= {sname};")
        subs[srole] = sname
        subs["past_" + srole] = f"aip_past_{sname}"
    for helper in PROTOCOLS[protocol]["helpers"]:
        lines.append(helper.format(**subs))

    emitted = []
    lines.append(f"    always @(posedge {clk}) begin")
    for kind in ("assume", "assert", "cover"):
        for label, doc, template in rolespec[kind]:
            try:
                expr = template.format(**subs)
            except KeyError as exc:
                # an optional signal the DUT does not have -- the property
                # that needs it is skipped, and said to be skipped
                emitted.append({"property": label, "kind": kind, "doc": doc,
                                "skipped": f"no signal bound for {exc}"})
                continue
            lines.append(f"        // {doc}")
            lines.append(f"        {label}: {kind} ({expr});")
            emitted.append({"property": label, "kind": kind, "doc": doc,
                            "skipped": None})
    lines.append("    end")
    lines += ["endmodule", "`default_nettype wire"]
    return "\n".join(lines) + "\n", emitted


def app_aip(files, top, protocol, role, depth, engine, sby_exe, clk="clk",
            overrides=None, max_wait=16, yosys_exe="yosys"):
    """Bind the protocol's assertion IP to the DUT and prove it.

    Assertions are proven with the per-property FPV isolation; cover points are
    classified with the reachability primitive.  An UNREACHABLE cover point
    means the assume set over-constrained the environment, which is reported as
    `vacuous: true` -- because assertions that pass under an impossible
    environment prove nothing.
    """
    if protocol not in PROTOCOLS:
        raise ValueError(f"unknown protocol {protocol!r} "
                         f"(have: {', '.join(sorted(PROTOCOLS))})")
    if role not in PROTOCOLS[protocol]["roles"]:
        raise ValueError(
            f"{protocol}: unknown role {role!r} "
            f"(have: {', '.join(PROTOCOLS[protocol]['roles'])})")

    tmp = tempfile.mkdtemp(prefix="formalapps_aip_")
    try:
        ports = module_ports(files, top, os.path.join(tmp, "ports"), yosys_exe)
        if clk not in ports:
            raise ValueError(f"clock port '{clk}' is not a DUT port")
        mapping = detect_signals(ports, protocol, overrides)
        checker, emitted = build_aip_checker(
            ports, top, protocol, role, mapping, clk, max_wait)
        allfiles = files + [("aip_top.sv", checker)]
        fpv = app_fpv(allfiles, "aip_top", depth, engine, sby_exe)
        cov = app_cover(allfiles, "aip_top", depth, engine, sby_exe)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    prop_status = {r["property"]: r for r in fpv["matrix"]}
    cov_status = {r["cover"]: r for r in cov["covers"]}
    checks, covers = [], []
    for e in emitted:
        if e["kind"] == "assume":
            continue
        if e["kind"] == "cover":
            r = cov_status.get(e["property"], {})
            covers.append({
                "cover": e["property"], "doc": e["doc"],
                "status": "SKIPPED" if e["skipped"] else
                          r.get("status", "MISSING"),
                "witness_depth": r.get("witness_depth"),
                "skipped": e["skipped"],
            })
        else:
            r = prop_status.get(e["property"], {})
            checks.append({
                "check": e["property"], "doc": e["doc"],
                "status": "SKIPPED" if e["skipped"] else
                          r.get("status", "MISSING"),
                "cex_depth": r.get("cex_depth"),
                "skipped": e["skipped"],
            })
    violated = [c["check"] for c in checks if c["status"] == "FALSIFIED"]
    dead = [c["cover"] for c in covers if c["status"] == "UNREACHABLE"]
    return {
        "app": "aip",
        "protocol": protocol,
        "role": role,
        "top": top,
        "depth": depth,
        "engine": engine,
        "signal_map": mapping,
        "num_assumptions": len(PROTOCOLS[protocol]["roles"][role]["assume"]),
        "num_checks": len(checks),
        "num_violated": len(violated),
        "violated": violated,
        "unreachable_covers": dead,
        # assertions that hold under an impossible environment prove nothing
        "vacuous": bool(dead),
        "compliant": not violated and not dead and bool(checks),
        "checks": checks,
        "covers": covers,
    }
