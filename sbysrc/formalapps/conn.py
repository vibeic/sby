#
# V28 - formal connectivity checking.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

from .fpv import app_fpv
from .hdl import _decl, inject_statements


def build_conn_statements(connections, clk):
    """Turn a connectivity map into (decls, statements, meta).

    Each entry is  dst == src  under an optional condition, optionally after a
    fixed latency.  A latency entry registers the source that many times and
    compares against the delayed copy, with the comparison masked until the
    delay chain has flushed -- comparing an unflushed pipeline would be a false
    counterexample, not a broken route.
    """
    decls, stmts, meta = [], [], []
    max_lat = max((int(c.get("latency", 0)) for c in connections), default=0)
    if max_lat:
        cw = max(1, (max_lat + 1).bit_length())
        decls += [
            f"    reg [{cw - 1}:0] conn_cnt = 0;",
            f"    always @(posedge {clk})",
            f"        if (conn_cnt < {max_lat}) conn_cnt <= conn_cnt + 1;",
            f"    wire conn_ready = (conn_cnt >= {max_lat});",
        ]
    for i, c in enumerate(connections):
        if "src" not in c or "dst" not in c:
            raise ValueError(f"connection {i} needs both 'src' and 'dst'")
        name = c.get("name") or f"c{i}"
        label = f"conn_{name}"
        src, dst = c["src"], c["dst"]
        lat = int(c.get("latency", 0))
        width = int(c.get("width", 1))
        when = c.get("when")

        observed = src
        for stage in range(1, lat + 1):
            reg = f"{label}_d{stage}"
            decls += [
                f"    reg {_decl(width, reg)};",
                f"    always @(posedge {clk}) {reg} <= {observed};",
            ]
            observed = reg

        guard = []
        if lat:
            guard.append("conn_ready")
        if when:
            guard.append(f"({when})")
        cond = " && ".join(guard) if guard else "1'b1"
        stmts.append(f"{label}: assert (!({cond}) || ({dst} == {observed}));")
        meta.append({"connection": name, "src": src, "dst": dst,
                     "when": when, "latency": lat, "property": label})
    return decls, stmts, meta


def app_conn(files, top, connmap, depth, engine, sby_exe, clk="clk"):
    """Prove every entry of a connectivity map against the design."""
    connections = connmap.get("connections", [])
    if not connections:
        raise ValueError("connectivity map has no 'connections'")
    clk = connmap.get("clk", clk)
    decls, stmts, meta = build_conn_statements(connections, clk)
    fpv = app_fpv(inject_statements(files, top, stmts, clk, decls),
                  top, depth, engine, sby_exe)
    status = {r["property"]: r for r in fpv["matrix"]}

    routes = []
    for m in meta:
        r = status.get(m["property"], {})
        routes.append(dict(m, status=r.get("status", "MISSING"),
                           cex_depth=r.get("cex_depth")))
    broken = [r for r in routes if r["status"] != "PROVEN"]
    return {
        "app": "conn",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_connections": len(routes),
        "num_proven": sum(1 for r in routes if r["status"] == "PROVEN"),
        "num_broken": len(broken),
        "all_connected": not broken and bool(routes),
        "broken": [r["connection"] for r in broken],
        "connections": routes,
    }
