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
# All four apps reduce to one honest engine primitive that works with the
# owned abc PDR/BMC engine (no external SMT solver required):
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


def run_sby_job(workdir, files, top, depth, engine, sby_exe="sby",
                read_opts="-formal"):
    """Write a .sby job for one rewritten design and run it.  Returns
    (verdict, frame, logtext) where verdict in {'PASS','FAIL','ERROR'} and
    frame is the cex depth (int) or None."""
    os.makedirs(workdir, exist_ok=True)
    filenames = []
    for idx, (name, content) in enumerate(files):
        path = os.path.join(workdir, name)
        with open(path, "w") as f:
            f.write(content)
        filenames.append(name)

    read_line = f"read {read_opts} " + " ".join(filenames)
    sby_text = (
        "[options]\n"
        "mode prove\n"
        f"depth {depth}\n"
        "aigsmt none\n"
        "\n"
        "[engines]\n"
        f"{engine}\n"
        "\n"
        "[script]\n"
        f"{read_line}\n"
        f"prep -top {top}\n"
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
    ap.add_argument("mode", choices=["fpv", "cover", "unr", "vacuity"])
    ap.add_argument("files", nargs="+", help="Verilog/SV source files")
    ap.add_argument("--top", required=True, help="top module name")
    ap.add_argument("--depth", type=int, default=20,
                    help="bounded depth / engine unroll (default 20)")
    ap.add_argument("--engine", default="abc pdr",
                    help="sby engine line (default: 'abc pdr')")
    ap.add_argument("--sby", default="sby", help="path to the sby executable")
    ap.add_argument("--json", metavar="FILE", help="write JSON report here")
    args = ap.parse_args()

    files, _ = _load_sources(args.files)

    if args.mode == "fpv":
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
    if args.mode == "fpv":
        return 0 if report["all_proved"] else 1
    if args.mode == "vacuity":
        return 1 if report["num_vacuous"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
