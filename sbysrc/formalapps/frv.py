#
# V27 - formal register verification.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import shutil
import tempfile

from .fpv import app_fpv
from .hdl import _decl, module_ports


_ACCESS_TYPES = ("RW", "RO", "W1C", "W1S", "RC")


def _sw_effect(access, width, shadow, wdata_slice, sw_write, sw_read):
    """Return the software-side next-value expression for one field."""
    if access == "RW":
        return f"{sw_write} ? {wdata_slice} : {shadow}"
    if access == "RO":
        return shadow
    if access == "W1C":
        return f"{sw_write} ? ({shadow} & ~{wdata_slice}) : {shadow}"
    if access == "W1S":
        return f"{sw_write} ? ({shadow} | {wdata_slice}) : {shadow}"
    if access == "RC":
        return f"{sw_read} ? {width}'d0 : {shadow}"
    raise ValueError(f"unsupported access type {access!r}")


def build_frv_checker(ports, dut_mod, regmap, reset_cycles=2):
    """Emit the FRV checker: the DUT driven by free bus inputs, a shadow model
    of the register-map contract, and two labeled, independently-provable
    assertions per field.

        <reg>_<field>_reset  the field reads back its reset value on the first
                             cycle after reset is released
        <reg>_<field>_value  every read of the field's address returns exactly
                             what the access-type contract says it should --
                             which also proves address decode, because the
                             shadow only responds to this field's address
    """
    iface = regmap["interface"]
    clk = iface["clk"]
    rst = iface["rst"]
    rst_low = bool(iface.get("rst_active_low", False))
    addr = iface["addr"]
    wdata = iface["wdata"]
    rdata = iface["rdata"]
    sw_wr = iface["write"]
    sw_rd = iface["read"]

    for req in (clk, rst, addr, wdata, sw_wr, sw_rd):
        if req not in ports:
            raise ValueError(f"interface signal '{req}' is not a DUT port")
    if ports.get(rdata, (None, 0))[0] != "output":
        raise ValueError(f"read-data signal '{rdata}' is not a DUT output")

    addr_w = ports[addr][1]
    driven = {clk, rst}
    free_inputs = [(n, w) for n, (d, w) in ports.items()
                   if d == "input" and n not in driven]
    outputs = [(n, w) for n, (d, w) in ports.items() if d == "output"]

    lines = ["`default_nettype none", "", "module frv_top ("]
    lines.append(",\n".join(
        [f"    input wire {_decl(1, clk)}"]
        + [f"    input wire {_decl(w, n)}" for n, w in free_inputs]))
    lines.append(");")

    cw = max(1, (reset_cycles + 1).bit_length())
    lines += [
        f"    reg [{cw - 1}:0] frv_rst_cnt = 0;",
        f"    always @(posedge {clk})",
        f"        if (frv_rst_cnt < {reset_cycles})"
        f" frv_rst_cnt <= frv_rst_cnt + 1;",
        f"    wire frv_in_reset = (frv_rst_cnt < {reset_cycles});",
        f"    wire {rst} = " + ("~frv_in_reset;" if rst_low
                                else "frv_in_reset;"),
        "    reg frv_was_reset = 1'b1;",
        f"    always @(posedge {clk}) frv_was_reset <= frv_in_reset;",
        "    wire frv_first_after_reset = frv_was_reset && !frv_in_reset;",
        "",
    ]
    for n, w in outputs:
        lines.append(f"    wire {_decl(w, n)};")
    conns = [f".{n}({n})" for n, _ in
             [(clk, 1), (rst, 1)] + free_inputs + outputs]
    lines.append(f"    {dut_mod} dut (\n        "
                 + ",\n        ".join(conns) + "\n    );")
    lines.append("")

    props = []
    for reg in regmap["registers"]:
        rname = reg["name"]
        raddr = reg["address"]
        sel = f"({addr} == {addr_w}'d{raddr})"
        for fld in reg["fields"]:
            fname = fld["name"]
            lsb = fld["lsb"]
            width = fld.get("width", 1)
            msb = lsb + width - 1
            access = fld["access"].upper()
            if access not in _ACCESS_TYPES:
                raise ValueError(
                    f"{rname}.{fname}: unsupported access {access!r} "
                    f"(supported: {', '.join(_ACCESS_TYPES)})")
            reset_val = fld.get("reset", 0)
            hw_set = fld.get("hw_set")

            sig = f"frv_{rname}_{fname}"
            slice_rd = f"{rdata}[{msb}:{lsb}]" if width > 1 \
                else f"{rdata}[{lsb}]"
            slice_wd = f"{wdata}[{msb}:{lsb}]" if width > 1 \
                else f"{wdata}[{lsb}]"
            wr_hit = f"({sw_wr} && {sel})"
            rd_hit = f"({sw_rd} && {sel})"
            reset_lit = f"{width}'d{reset_val}"

            nxt = "(" + _sw_effect(access, width, sig, slice_wd,
                                   wr_hit, rd_hit) + ")"
            if hw_set:
                nxt = f"({hw_set}) ? {{{width}{{1'b1}}}} : {nxt}"

            lines += [
                f"    reg {_decl(width, sig)};",
                f"    always @(posedge {clk})",
                f"        if (frv_in_reset) {sig} <= {reset_lit};",
                f"        else {sig} <= {nxt};",
            ]
            # the contract is checked only where the DUT makes it observable:
            # on a read of this field's address
            lines += [
                f"    always @(posedge {clk}) begin",
                f"        {sig}_reset: assert (!(frv_first_after_reset"
                f" && {rd_hit}) || ({slice_rd} == {reset_lit}));",
                f"        {sig}_value: assert (!(!frv_in_reset && {rd_hit})"
                f" || ({slice_rd} == {sig}));",
                "    end",
                "",
            ]
            props.append({"register": rname, "field": fname,
                          "access": access, "reset": reset_val,
                          "address": raddr,
                          "reset_property": f"{sig}_reset",
                          "value_property": f"{sig}_value"})

    lines += ["endmodule", "`default_nettype wire"]
    return "\n".join(lines) + "\n", props


def app_frv(files, top, regmap, depth, engine, sby_exe, reset_cycles=2,
            yosys_exe="yosys"):
    """Prove the register-map contract against the DUT.  Each contract is one
    labeled assertion, proven in isolation by the same per-property FPV
    machinery, so one broken field cannot mask or be masked by another."""
    tmp = tempfile.mkdtemp(prefix="formalapps_frv_")
    try:
        ports = module_ports(files, top, os.path.join(tmp, "ports"), yosys_exe)
        checker, fields = build_frv_checker(ports, top, regmap, reset_cycles)
        fpv = app_fpv(files + [("frv_top.sv", checker)], "frv_top",
                      depth, engine, sby_exe)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    status = {r["property"]: r for r in fpv["matrix"]}
    contracts = []
    for f in fields:
        for kind, key in (("reset", "reset_property"),
                          ("value", "value_property")):
            r = status.get(f[key], {})
            contracts.append({
                "register": f["register"],
                "field": f["field"],
                "access": f["access"],
                "address": f["address"],
                "contract": kind,
                "property": f[key],
                "status": r.get("status", "MISSING"),
                "cex_depth": r.get("cex_depth"),
            })
    violated = [c for c in contracts if c["status"] != "PROVEN"]
    return {
        "app": "frv",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_fields": len(fields),
        "num_contracts": len(contracts),
        "num_violated": len(violated),
        "all_proved": not violated and bool(contracts),
        "violated": [f"{c['register']}.{c['field']}:{c['contract']}"
                     for c in violated],
        "contracts": contracts,
    }
