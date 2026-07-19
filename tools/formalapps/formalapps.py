#!/usr/bin/env python3
#
# SymbiYosys (sby) -- formal-application layer
#
# Copyright (C) 2016  Claire Xenia Wolf <claire@yosyshq.com>
# formalapps extension (C) 2026  vibeic
#
# Permission to use, copy, modify, and/or distribute this software for any
# purpose with or without fee is hereby granted, provided that the above
# copyright notice and this permission notice appear in all copies.
#
# THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
# WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
# MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
# ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
# WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
# ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
# OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
#
# formalapps -- reusable formal-verification "apps" on top of the sby core
# engine, wiring capabilities the plugin/spec layers need but that stock sby
# only exposes as raw modes:
#
#   fpv      Multi-property FPV: prove every labeled assert *in isolation* and
#            emit a per-property PASS/FAIL(+cex depth) status matrix + proof
#            summary (commercial: JasperGold FPV proof mgmt / VC Formal).
#
#   cover    Formal cover / reachability: prove each labeled cover point either
#            reachable (with the exact witness depth) or provably UNREACHABLE
#            (unbounded safety proof of its negation).  (commercial: JasperGold
#            cover / VC Formal FTA.)
#
#   unr      Formal-coverage / unreachability (FCA/UNR): the same reachability
#            analysis, reported as *signed coverage exclusions* -- each cover
#            bin proven unreachable becomes an exclusion that can be dropped
#            from coverage closure.  (commercial: VC Formal FCA / JasperGold
#            UNR / Questa CoverCheck.)
#
#   vacuity  Vacuity / dead-antecedent detection: for each implication assert
#            (A |-> B / A |=> B) prove whether the antecedent A is reachable at
#            all.  An unreachable antecedent means the assert passes only
#            vacuously -- false confidence.  (commercial: JasperGold vacuity /
#            VC Formal.)
#
#   sec      Sequential equivalence: prove two designs equivalent over their
#            whole interface -- different state encoding, pre-vs-post ECO,
#            retiming, clock gating, and with --latency a different pipeline
#            depth.  (commercial: JasperGold SEC / VC Formal SEQ / Questa
#            SLEC / OneSpin EC.)
#
#   frv      Formal register verification: prove a register map's RW/RO/W1C/
#            W1S/RC field semantics, reset values and address decode against
#            the DUT's own bus.  (commercial: VC Formal FRV / JasperGold CSR.)
#
#   aep      Auto-extracted structural properties: find the control state with
#            NO spec input, then classify every encoding reachable or dead, and
#            every reachable one as a sink or not.  (commercial: VC Formal AEP
#            / JasperGold Superlint / AutoProve.)
#
#   conn     Formal connectivity: prove a connectivity map's pin-to-pin routes,
#            each under its own condition and fixed latency.  (commercial: VC
#            Formal CC / JasperGold Connectivity.)
#
#   aip      Assertion IP: a reusable protocol property library bound to the
#            DUT by interface detection, with the other side's obligations
#            assumed, the DUT's asserted, and cover points that keep the
#            assumptions from silently making the checks vacuous.
#            (commercial: VC Formal AIP / JasperGold AIP / Questa QVIP.)
#
# The property-level apps reduce to one honest engine primitive that works with
# the owned abc PDR/BMC engine (no external SMT solver required):
#
#     reach(cond)  ==  falsify  assert(!cond)
#         cex @ frame N  =>  cond REACHABLE at depth N  (witness)
#         unbounded PASS =>  cond provably UNREACHABLE
#
# so a genuinely-reachable point yields a counterexample and a genuinely-
# unreachable point yields a proof -- the verdict is the raw engine result and
# cannot be faked by the driver.

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


# ---------------------------------------------------------------------------
# property extraction
# ---------------------------------------------------------------------------

# a labeled inline/concurrent SVA property:  <label> : (assert|assume|cover) ...
# The label is required -- it is how the plugin's spec/AEP generators name each
# emitted property, and how the status matrix is keyed.
_PROP_HEAD = re.compile(
    r"(?P<label>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*"
    r"(?P<kind>assert|assume|cover)\b",
)


class Property:
    __slots__ = ("label", "kind", "cond", "start", "end", "is_concurrent")

    def __init__(self, label, kind, cond, start, end, is_concurrent):
        self.label = label
        self.kind = kind
        self.cond = cond.strip()
        self.start = start          # char offset of the label
        self.end = end              # char offset just past the terminating ';'
        self.is_concurrent = is_concurrent

    def __repr__(self):
        return f"<Property {self.label} {self.kind}>"


def _match_paren(text, i):
    """text[i] must be '(' -- return index just past the matching ')'."""
    assert text[i] == "("
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == '"':
            # skip string literals.  NB: Verilog uses ' only for sized
            # literals (3'd4, 8'hFF) -- it is *not* a char-literal delimiter,
            # so it must not be treated as a quote here.
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 1
                i += 1
        i += 1
    raise ValueError("unbalanced parentheses in property body")


def _strip_comments(text):
    """Return text with // and /* */ comments blanked (newlines preserved) so
    offsets stay stable."""
    out = []
    i, n = 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two == "//":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
        elif two == "/*":
            out.append("  ")
            i += 2
            while i < n and text[i:i + 2] != "*/":
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("  ")
                i += 2
        elif text[i] == '"':
            q = text[i]
            out.append(text[i])
            i += 1
            while i < n and text[i] != q:
                if text[i] == "\\" and i + 1 < n:
                    out.append(text[i]); out.append(text[i + 1]); i += 2; continue
                out.append(text[i]); i += 1
            if i < n:
                out.append(text[i]); i += 1
        else:
            out.append(text[i]); i += 1
    return "".join(out)


def parse_properties(text):
    """Extract every labeled assert/assume/cover statement from Verilog text.

    Supports both immediate  ``lbl: assert(cond);``  and concurrent
    ``lbl: assert property(cond);`` forms.  Returns a list of Property, in
    source order.  Comment regions are ignored.
    """
    scan = _strip_comments(text)
    props = []
    for m in _PROP_HEAD.finditer(scan):
        label = m.group("label")
        kind = m.group("kind")
        j = m.end()
        # optional 'property' keyword (concurrent assertion)
        concurrent = False
        mk = re.match(r"\s*property\b", scan[j:])
        if mk:
            concurrent = True
            j += mk.end()
        # optional 'final' / whitespace, then the '('
        mp = re.match(r"\s*\(", scan[j:])
        if not mp:
            continue
        open_i = j + mp.end() - 1
        try:
            close_i = _match_paren(scan, open_i)
        except ValueError:
            continue
        cond = text[open_i + 1:close_i - 1]
        # terminating ';'
        semi = scan.find(";", close_i)
        if semi < 0:
            continue
        props.append(Property(label, kind, cond, m.start(), semi + 1, concurrent))
    return props


# ---------------------------------------------------------------------------
# SVA implication antecedent (for vacuity)
# ---------------------------------------------------------------------------

def implication_antecedent(cond):
    """If cond is an SVA implication (A |-> B or A |=> B) return the antecedent
    expression A (clocking/disable prefixes stripped), else None."""
    body = cond
    # strip a leading clocking event  @(...)
    m = re.match(r"\s*@\s*\(", body)
    if m:
        body = body[_match_paren(body, m.end() - 1):]
    # strip a leading  disable iff (...)
    m = re.match(r"\s*disable\s+iff\s*\(", body)
    if m:
        body = body[_match_paren(body, m.end() - 1):]
    # find top-level implication operator
    depth = 0
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and body[i:i + 3] == "|->":
            return body[:i].strip()
        elif depth == 0 and body[i:i + 3] == "|=>":
            return body[:i].strip()
        i += 1
    return None


# ---------------------------------------------------------------------------
# per-property design rewriting
# ---------------------------------------------------------------------------

def _blank_span(text, start, end):
    """Replace text[start:end] with whitespace of identical newline structure
    so line numbers are preserved and the statement disappears."""
    chunk = text[start:end]
    repl = "".join("\n" if ch == "\n" else " " for ch in chunk)
    return text[:start] + repl + text[end:]


def rewrite_for_target(text, props, target, transform):
    """Produce a variant of `text` in which every property except `target`
    (and every ``assume``, which is a constraint that must be kept) is turned
    into an inert, trivially-true assertion, and `target` is rewritten by
    ``transform(prop) -> new_statement_text``.

    Non-target asserts/covers are replaced (rather than blanked) because a
    labeled property may be the *body* of an ``always`` block -- deleting it
    would leave a dangling ``always @(posedge clk)`` and break the parse.
    Substituting a trivially-true ``assert(1)`` keeps the statement position
    valid and can never itself fail, so the isolated target's PASS/FAIL verdict
    is unaffected.  Offsets are preserved by processing right-to-left.
    """
    edits = []
    for p in props:
        if p is target:
            edits.append((p.start, p.end, transform(p)))
        elif p.kind == "assume":
            continue  # keep constraints
        else:
            edits.append((p.start, p.end, combined_statement(p, "1'b1",
                                                              "assert")))
    for start, end, newtext in sorted(edits, key=lambda e: -e[0]):
        # pad to preserve newline count of the original span (keeps line nums)
        orig_nl = text[start:end].count("\n")
        new_nl = newtext.count("\n")
        if new_nl < orig_nl:
            newtext = newtext + "\n" * (orig_nl - new_nl)
        text = text[:start] + newtext + text[end:]
    return text


# ---------------------------------------------------------------------------
# sby driver
# ---------------------------------------------------------------------------

_FRAME_RE = re.compile(r"asserted in frame (\d+)")


def run_sby_script(workdir, files, script, depth, engine, sby_exe="sby",
                   mode="prove"):
    """Write a .sby job whose [script] section is `script` (a list of yosys
    commands) and run it.  Returns (verdict, frame, logtext) where verdict is
    in {'PASS','FAIL','ERROR'} and frame is the cex depth (int) or None.

    This is the single point at which a verdict is obtained: every app reduces
    to a yosys script plus the raw engine result, so no app can invent one.
    """
    os.makedirs(workdir, exist_ok=True)
    filenames = []
    for name, content in files:
        with open(os.path.join(workdir, name), "w") as f:
            f.write(content)
        filenames.append(name)

    sby_text = (
        "[options]\n"
        f"mode {mode}\n"
        f"depth {depth}\n"
        "aigsmt none\n"
        "\n"
        "[engines]\n"
        f"{engine}\n"
        "\n"
        "[script]\n"
        + "\n".join(script) + "\n"
        "\n"
        "[files]\n"
        + "\n".join(filenames) + "\n"
    )
    job = os.path.join(workdir, "job.sby")
    with open(job, "w") as f:
        f.write(sby_text)

    outdir = os.path.join(workdir, "run")
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    proc = subprocess.run(
        [sby_exe, "-f", "-d", outdir, job],
        cwd=workdir, capture_output=True, text=True,
    )
    log = proc.stdout + proc.stderr
    frame = None
    m = _FRAME_RE.search(log)
    if m:
        frame = int(m.group(1))
    if re.search(r"returned PASS", log) or re.search(r"DONE \(PASS", log):
        verdict = "PASS"
    elif re.search(r"returned FAIL", log) or re.search(r"DONE \(FAIL", log):
        verdict = "FAIL"
    else:
        verdict = "ERROR"
    return verdict, frame, log


def run_sby_job(workdir, files, top, depth, engine, sby_exe="sby",
                read_opts="-formal"):
    """Prove every assertion in a plain file set with `top` as the top module.
    Thin wrapper over run_sby_script for the read/prep script every
    property-level app uses."""
    names = [name for name, _ in files]
    script = [f"read {read_opts} " + " ".join(names), f"prep -top {top}"]
    return run_sby_script(workdir, files, script, depth, engine, sby_exe)


# ---------------------------------------------------------------------------
# apps
# ---------------------------------------------------------------------------

def _load_sources(paths):
    files = []
    combined = []
    for p in paths:
        with open(p) as f:
            content = f.read()
        files.append((os.path.basename(p), content))
        combined.append(content)
    return files, "\n".join(combined)


def _rewrite_file_set(files, target_file_content, target_props, target,
                      transform):
    """files is list of (name, content); rewrite only the file that contains
    `target`.  We identify it by matching content object identity via
    target_file_content (the concatenated text was used for parsing, but each
    property records offsets into that concat).  To keep this robust we re-parse
    per-file and rewrite the file that actually holds a property with the same
    label+kind."""
    out = []
    for name, content in files:
        fprops = parse_properties(content)
        tgt = None
        for fp in fprops:
            if fp.label == target.label and fp.kind == target.kind:
                tgt = fp
                break
        if tgt is not None:
            content = rewrite_for_target(content, fprops, tgt, transform)
        else:
            # blank every non-assume property in files that don't hold target
            content = rewrite_for_target(
                content, fprops, None, lambda p: "")
        out.append((name, content))
    return out


def app_fpv(files, top, depth, engine, sby_exe):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    asserts = [p for p in props if p.kind == "assert"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_fpv_")
    try:
        for i, tgt in enumerate(asserts):
            wd = os.path.join(tmp, f"p{i}_{tgt.label}")
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p: combined_statement(p, p.cond, "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            proven = verdict == "PASS"
            results.append({
                "property": tgt.label,
                "kind": "assert",
                "status": "PROVEN" if proven else (
                    "FALSIFIED" if verdict == "FAIL" else "ERROR"),
                "cex_depth": frame if verdict == "FAIL" else None,
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    all_proved = all(r["status"] == "PROVEN" for r in results) and results
    return {
        "app": "fpv",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_properties": len(results),
        "all_proved": bool(all_proved),
        "matrix": results,
    }


def app_cover(files, top, depth, engine, sby_exe, as_unr=False):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    covers = [p for p in props if p.kind == "cover"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_cover_")
    try:
        for i, tgt in enumerate(covers):
            wd = os.path.join(tmp, f"c{i}_{tgt.label}")
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p: combined_statement(
                    p, f"!({p.cond})", "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            if verdict == "FAIL":
                status = "REACHABLE"
            elif verdict == "PASS":
                status = "UNREACHABLE"
            else:
                status = "UNKNOWN"
            results.append({
                "cover": tgt.label,
                "status": status,
                "witness_depth": frame if status == "REACHABLE" else None,
                "exclusion": (status == "UNREACHABLE"),
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    reached = [r for r in results if r["status"] == "REACHABLE"]
    unreach = [r for r in results if r["status"] == "UNREACHABLE"]
    out = {
        "app": "unr" if as_unr else "cover",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_covers": len(results),
        "num_reachable": len(reached),
        "num_unreachable": len(unreach),
        "covers": results,
    }
    if as_unr:
        out["signed_exclusions"] = [r["cover"] for r in unreach]
    return out


def app_vacuity(files, top, depth, engine, sby_exe):
    _, combined = _load_sources_from_files(files)
    props = parse_properties(combined)
    asserts = [p for p in props if p.kind == "assert"]
    results = []
    tmp = tempfile.mkdtemp(prefix="formalapps_vac_")
    try:
        for i, tgt in enumerate(asserts):
            ante = implication_antecedent(tgt.cond)
            if ante is None:
                results.append({
                    "property": tgt.label,
                    "antecedent": None,
                    "status": "NOT_IMPLICATION",
                    "vacuous": False,
                    "witness_depth": None,
                })
                continue
            wd = os.path.join(tmp, f"v{i}_{tgt.label}")
            # reachability of the antecedent:  assert(!(A))
            rewritten = _rewrite_file_set(
                files, combined, props, tgt,
                transform=lambda p, a=ante: combined_statement(
                    p, f"!({a})", "assert"))
            verdict, frame, log = run_sby_job(
                wd, rewritten, top, depth, engine, sby_exe)
            if verdict == "FAIL":
                status, vac = "ANTECEDENT_REACHABLE", False
            elif verdict == "PASS":
                status, vac = "ANTECEDENT_UNREACHABLE", True
            else:
                status, vac = "UNKNOWN", False
            results.append({
                "property": tgt.label,
                "antecedent": ante,
                "status": status,
                "vacuous": vac,
                "witness_depth": frame if status == "ANTECEDENT_REACHABLE"
                else None,
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "app": "vacuity",
        "top": top,
        "depth": depth,
        "engine": engine,
        "num_asserts": len(results),
        "num_vacuous": sum(1 for r in results if r["vacuous"]),
        "properties": results,
    }


# ---------------------------------------------------------------------------
# sequential equivalence checking (SEC)
# ---------------------------------------------------------------------------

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


def _decl(width, name):
    return f"[{width - 1}:0] {name}" if width > 1 else name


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


# ---------------------------------------------------------------------------
# formal register verification (FRV)
# ---------------------------------------------------------------------------
#
# The register map is the contract; the checker is a shadow model of that
# contract, and every assertion compares the DUT's *bus-observable* read data
# against the shadow.  Nothing is asserted about the shadow itself -- an
# assertion over the model alone would prove nothing about the design.
#
# Supported field access types (IEEE 1685 / SystemRDL naming):
#   RW   software reads and writes the field
#   RO   software reads it; a software write must not change it
#   W1C  writing a 1 clears the bit, writing a 0 leaves it
#   W1S  writing a 1 sets the bit, writing a 0 leaves it
#   RC   reading the field clears it
#
# A field that hardware can also drive declares "hw_set": an expression over
# the DUT's own inputs.  Update precedence in the shadow -- and therefore the
# contract the DUT must implement -- is  reset > hw_set > software effect.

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


# ---------------------------------------------------------------------------
# assertion IP for standard interfaces (AIP)
# ---------------------------------------------------------------------------
#
# A protocol has two sides, and a formal check of one side is only meaningful
# if the other side's obligations are CONSTRAINED -- otherwise the free
# environment violates the protocol first and every check fails spuriously.
# So each role in the library carries three property sets:
#
#   assume   what the OTHER side must do (the environment constraint)
#   assert   what the DUT must do        (the actual check)
#   cover    a scenario that must remain REACHABLE under those assumptions
#
# The cover set is what keeps the assume set honest: an over-constrained
# environment makes every assert pass vacuously, and it shows up immediately
# as an unreachable cover point.
#
# Templates are plain Verilog expressions over placeholder signal names; the
# generated checker also provides, for every mapped signal S, a registered
# copy `past_S`, a `started` flag (past values are meaningful) and any
# protocol-specific helper (e.g. the APB wait-state counter).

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


# ---------------------------------------------------------------------------
# auto-extracted structural properties (AEP)
# ---------------------------------------------------------------------------
#
# Properties that are always worth proving and need NO spec input at all: the
# tool walks the elaborated design, finds the control state, and asks the
# engine two questions about every encoding of it.
#
#     is this encoding reachable at all?     unreachable => dead encoding, and
#                                            a signed coverage exclusion (V26)
#     can the design ever leave it?          it cannot   => the state is a sink
#                                            (deadlock) reachable only out of
#                                            reset
#
# Both reduce to the same reachability primitive the other apps use, so every
# finding is the engine's, not the detector's.  The detector only decides WHAT
# to ask about; a false candidate costs a few proofs, never a false finding.
#
# NB yosys' own `fsm_detect` is not usable here: it answers "would recoding
# this register pay off", not "is this the control state" -- it declines
# registers that carry an initialization value, which is most reset-less formal
# RTL.  So the candidate detector below is structural and independent of it.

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


# ---------------------------------------------------------------------------
# formal connectivity checking (CC)
# ---------------------------------------------------------------------------
#
# At SoC scale most "wiring" is not a wire: a pin reaches a core through muxes,
# retiming registers and mode logic, and the question "is pad 3 actually
# connected to the core input in test mode" stops being answerable by reading
# the netlist.  A connectivity map states the intent -- destination, source,
# the condition it holds under, and how many cycles late it arrives -- and each
# entry becomes one labeled, independently-provable obligation.
#
# Each obligation is an ordinary assert proven by the same per-property FPV
# isolation as everything else here, so one broken route can neither mask nor
# be masked by another, and a violation comes back with a counterexample rather
# than a diff.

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


# ---------------------------------------------------------------------------
# statement reconstruction helpers
# ---------------------------------------------------------------------------

def combined_statement(prop, cond, kind):
    """Rebuild a property statement with a (possibly new) condition, preserving
    the concurrent/immediate flavour and the original label."""
    if prop.is_concurrent:
        return f"{prop.label}: {kind} property ({cond});"
    return f"{prop.label}: {kind} ({cond});"


def _load_sources_from_files(files):
    combined = "\n".join(c for _, c in files)
    return files, combined


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        prog="formalapps",
        description="Formal-verification apps (FPV / cover / UNR / vacuity) "
                    "on top of the sby core engine.")
    ap.add_argument("mode",
                    choices=["fpv", "cover", "unr", "vacuity", "sec",
                             "frv", "aip", "aep", "conn"])
    ap.add_argument("files", nargs="*", help="Verilog/SV source files")
    ap.add_argument("--top", help="top module name")
    ap.add_argument("--depth", type=int, default=20,
                    help="bounded depth / engine unroll (default 20)")
    ap.add_argument("--engine", default=None,
                    help="sby engine line (default: 'abc pdr' for an unbounded "
                         "proof, 'abc bmc3' for a bounded --bounded run)")
    ap.add_argument("--sby", default="sby", help="path to the sby executable")
    ap.add_argument("--yosys", default="yosys", help="path to yosys (sec)")
    ap.add_argument("--json", metavar="FILE", help="write JSON report here")
    # sec
    ap.add_argument("--gold", nargs="+", metavar="FILE",
                    help="sec: reference design source files")
    ap.add_argument("--gate", nargs="+", metavar="FILE",
                    help="sec: implementation design source files")
    ap.add_argument("--gold-top", help="sec: reference top module")
    ap.add_argument("--gate-top", help="sec: implementation top module")
    ap.add_argument("--latency", type=int, default=0,
                    help="sec: cycles the implementation lags the reference")
    ap.add_argument("--reset", metavar="PORT",
                    help="sec: reset input driven active for --reset-cycles")
    ap.add_argument("--reset-cycles", type=int, default=0,
                    help="sec: length of the common reset pulse")
    # frv
    ap.add_argument("--regmap", metavar="FILE",
                    help="frv: register-map JSON (the contract to prove)")
    ap.add_argument("--frv-reset-cycles", type=int, default=2,
                    help="frv: length of the driven reset pulse (default 2)")
    # aip
    ap.add_argument("--protocol", help="aip: protocol name (%s)"
                    % ", ".join(sorted(PROTOCOLS)))
    ap.add_argument("--role", help="aip: which side of the protocol the DUT is")
    ap.add_argument("--clk", default="clk", help="aip: DUT clock port")
    ap.add_argument("--map", metavar="FILE",
                    help="aip: JSON {signal_role: dut_port} overriding "
                         "automatic interface detection")
    ap.add_argument("--max-wait", type=int, default=16,
                    help="aip: wait-state budget for response checks")
    # aep
    ap.add_argument("--rst", metavar="PORT",
                    help="aep: reset input; deadlock then means 'cannot be "
                         "left except through reset'")
    ap.add_argument("--rst-active-low", action="store_true",
                    help="aep: the reset port is active-low")
    ap.add_argument("--conn", metavar="FILE",
                    help="conn: connectivity-map JSON (the intent to prove)")
    ap.add_argument("--max-state-bits", type=int, default=5,
                    help="aep: widest state register to enumerate (default 5)")
    ap.add_argument("--reset-active-low", action="store_true",
                    help="sec: the reset port is active-low")
    ap.add_argument("--bounded", action="store_true",
                    help="sec: bmc instead of an unbounded proof; the report "
                         "then says BOUNDED_EQUIVALENT, never EQUIVALENT")
    args = ap.parse_args()

    # PDR is an unbounded safety engine and rejects bmc mode; bmc3 is the
    # bounded one.  Only the default is mode-dependent -- an explicit --engine
    # is always honoured as given.
    if args.engine is None:
        args.engine = "abc bmc3" if args.bounded else "abc pdr"

    if args.mode == "sec":
        if not (args.gold and args.gate and args.gold_top and args.gate_top):
            ap.error("sec requires --gold/--gate and --gold-top/--gate-top")
        gold_files, _ = _load_sources(args.gold)
        gate_files, _ = _load_sources(args.gate)
        report = app_sec(
            gold_files, gate_files, args.gold_top, args.gate_top,
            args.depth, args.engine, args.sby,
            latency=args.latency, reset=args.reset,
            reset_cycles=args.reset_cycles,
            reset_active_low=args.reset_active_low,
            yosys_exe=args.yosys,
            mode="bmc" if args.bounded else "prove")
        text = json.dumps(report, indent=2)
        print(text)
        if args.json:
            with open(args.json, "w") as f:
                f.write(text + "\n")
        return 0 if report["status"] in ("EQUIVALENT",
                                         "BOUNDED_EQUIVALENT") else 1

    if not args.top:
        ap.error(f"{args.mode} requires --top")
    if not args.files:
        ap.error(f"{args.mode} requires source files")
    files, _ = _load_sources(args.files)

    if args.mode == "conn":
        if not args.conn:
            ap.error("conn requires --conn")
        with open(args.conn) as f:
            connmap = json.load(f)
        report = app_conn(files, args.top, connmap, args.depth, args.engine,
                          args.sby, clk=args.clk)
    elif args.mode == "aep":
        report = app_aep(files, args.top, args.depth, args.engine, args.sby,
                         clk=args.clk, rst=args.rst,
                         rst_active_low=args.rst_active_low,
                         max_bits=args.max_state_bits,
                         reset_cycles=args.frv_reset_cycles,
                         yosys_exe=args.yosys)
    elif args.mode == "aip":
        if not (args.protocol and args.role):
            ap.error("aip requires --protocol and --role")
        overrides = None
        if args.map:
            with open(args.map) as f:
                overrides = json.load(f)
        report = app_aip(files, args.top, args.protocol, args.role,
                         args.depth, args.engine, args.sby, clk=args.clk,
                         overrides=overrides, max_wait=args.max_wait,
                         yosys_exe=args.yosys)
    elif args.mode == "frv":
        if not args.regmap:
            ap.error("frv requires --regmap")
        with open(args.regmap) as f:
            regmap = json.load(f)
        report = app_frv(files, args.top, regmap, args.depth, args.engine,
                         args.sby, reset_cycles=args.frv_reset_cycles,
                         yosys_exe=args.yosys)
    elif args.mode == "fpv":
        report = app_fpv(files, args.top, args.depth, args.engine, args.sby)
    elif args.mode == "cover":
        report = app_cover(files, args.top, args.depth, args.engine, args.sby,
                           as_unr=False)
    elif args.mode == "unr":
        report = app_cover(files, args.top, args.depth, args.engine, args.sby,
                           as_unr=True)
    else:
        report = app_vacuity(files, args.top, args.depth, args.engine, args.sby)

    text = json.dumps(report, indent=2)
    print(text)
    if args.json:
        with open(args.json, "w") as f:
            f.write(text + "\n")

    # exit status: non-zero if the app found a problem, so it can gate CI
    if args.mode in ("fpv", "frv"):
        return 0 if report["all_proved"] else 1
    if args.mode == "aip":
        return 0 if report["compliant"] else 1
    if args.mode == "aep":
        return 1 if report["findings"] else 0
    if args.mode == "conn":
        return 0 if report["all_connected"] else 1
    if args.mode == "vacuity":
        return 1 if report["num_vacuous"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
