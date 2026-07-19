#
# sby invocation: build a .sby script, run it, parse the verdict.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import os
import re
import shutil
import subprocess

from .props import parse_properties, rewrite_for_target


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


def _load_sources(paths):
    files = []
    combined = []
    for p in paths:
        with open(p) as f:
            content = f.read()
        files.append((os.path.basename(p), content))
        combined.append(content)
    return files, "\n".join(combined)


def _load_sources_from_files(files):
    combined = "\n".join(c for _, c in files)
    return files, combined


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
