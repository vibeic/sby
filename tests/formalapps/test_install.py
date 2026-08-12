#!/usr/bin/env python3
#
# FAIL->PASS gate: `make install` must actually SHIP the formalapps package.
#
# sbysrc/formalapps/__init__.py says the package sits in sbysrc/ so that it
# lands "alongside sby's own importable modules".  For a long time it did not:
# the install target globbed `sbysrc/sby_*.py` only, so nothing named
# formalapps reached $(PREFIX)/share/yosys/python3 and no formalapps
# executable reached $(PREFIX)/bin.  Everything still looked fine in a source
# checkout, because `import formalapps` works there from the cwd alone -- the
# defect was only observable in an INSTALLED tree.  That is exactly what this
# gate measures: it installs into a throwaway prefix and then exercises the
# result from an unrelated cwd with the source tree kept off sys.path.
#
# The two assertions that cannot be satisfied by accident:
#
#   * `import formalapps` succeeds with cwd=/ and PYTHONPATH pointing ONLY at
#     the installed module dir, and the resolved __file__ is under the prefix
#     (so we are importing the INSTALLED copy, not the source tree);
#   * $(PREFIX)/bin/formalapps runs with cwd=/, an EMPTY PYTHONPATH and the
#     source tree nowhere in sight -- which can only work if the
#     ##yosys-sys-path## substitution was applied to it, the same way `sby`
#     gets it.
#
# Needs no formal engine, no yosys and no solver: it is a packaging gate.
#
# Usage:
#   python3 test_install.py

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
SRCPKG = os.path.join(ROOT, "sbysrc", "formalapps")

_fails = []
_passes = []


def check(cond, label, detail=""):
    if cond:
        _passes.append(label)
        print(f"  PASS  {label}")
    else:
        _fails.append(label)
        print(f"  FAIL  {label}")
        if detail:
            for line in str(detail).rstrip().splitlines():
                print(f"        {line}")


def clean_env(**overrides):
    """A process environment with the source tree scrubbed out.

    PYTHONPATH is emptied unless overridden, so nothing can smuggle the
    checkout onto sys.path and make an uninstalled package look installed."""
    env = dict(os.environ)
    env.pop("PYTHONHOME", None)
    env["PYTHONPATH"] = ""
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(overrides)
    return env


def main():
    tmp = tempfile.mkdtemp(prefix="sby_install_gate_")
    prefix = os.path.join(tmp, "prefix")
    try:
        print(f"make install PREFIX={prefix}")
        proc = subprocess.run(
            ["make", "-C", ROOT, "install", "PREFIX=" + prefix],
            capture_output=True, text=True)
        check(proc.returncode == 0, "make install exits 0",
              proc.stdout[-2000:] + proc.stderr[-2000:])
        if proc.returncode != 0:
            return 1

        moddir = os.path.join(prefix, "share", "yosys", "python3")
        instpkg = os.path.join(moddir, "formalapps")

        # 1. every source module of the package is present in the install
        want = sorted(f for f in os.listdir(SRCPKG) if f.endswith(".py"))
        got = sorted(f for f in os.listdir(instpkg)) if os.path.isdir(
            instpkg) else []
        missing = [f for f in want if f not in got]
        check(not missing,
              f"all {len(want)} formalapps modules installed",
              "missing: " + ", ".join(missing) if missing
              else f"install dir absent: {instpkg}"
              if not os.path.isdir(instpkg) else "")

        # no build residue smuggled in by a directory-wide copy
        check("__pycache__" not in got,
              "install carries no __pycache__ residue", str(got))

        # 2. import works from an unrelated cwd, and resolves to the INSTALL
        code = "import formalapps, sys; print(formalapps.__file__)"
        proc = subprocess.run([sys.executable, "-c", code], cwd="/",
                              capture_output=True, text=True,
                              env=clean_env(PYTHONPATH=moddir))
        resolved = proc.stdout.strip()
        check(proc.returncode == 0 and resolved.startswith(instpkg + os.sep),
              "import formalapps from cwd=/ resolves to the installed copy",
              (proc.stderr or "") + f"\n__file__={resolved!r}")

        # 3. the launcher exists, is executable, and got the sys.path sed
        launcher = os.path.join(prefix, "bin", "formalapps")
        check(os.path.isfile(launcher) and os.access(launcher, os.X_OK),
              "$(PREFIX)/bin/formalapps installed and executable",
              f"missing: {launcher}")
        if os.path.isfile(launcher):
            body = open(launcher).read()
            check("##yosys-sys-path##" not in body
                  and "sys.path += [os.path.dirname(__file__)" in body,
                  "launcher got the ##yosys-sys-path## substitution",
                  "the marker is still literal in the installed launcher")

            # 4. and it RUNS with no PYTHONPATH and no source tree in reach
            proc = subprocess.run([launcher, "--help"], cwd="/",
                                  capture_output=True, text=True,
                                  env=clean_env())
            out = proc.stdout + proc.stderr
            check(proc.returncode == 0 and "fpv" in out,
                  "bin/formalapps --help runs with cwd=/ and empty PYTHONPATH",
                  out[-2000:])

            # 5. it is a real entry point, not just a help screen: a mode that
            #    needs no engine must reach argparse's own validation.
            proc = subprocess.run([launcher, "fpv"], cwd="/",
                                  capture_output=True, text=True,
                                  env=clean_env())
            out = proc.stdout + proc.stderr
            check(proc.returncode != 0 and "requires --top" in out,
                  "bin/formalapps dispatches into the CLI (fpv needs --top)",
                  out[-2000:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print(f"{len(_passes)} passed, {len(_fails)} failed")
    for f in _fails:
        print(f"  FAILED: {f}")
    return 1 if _fails else 0


def test_install_ships_the_formalapps_package():
    """pytest entry point for the gate above.

    `tests/Makefile`'s PYTEST_SUITES runs this directory under pytest. A module
    with no `test_*` function is collected and contributes NOTHING, so without
    this wrapper the install gate would be wired into `make ci` and still never
    assert anything -- the same shape as the defect the suite exists to catch.
    Measured while merging the install and test-wiring changes: `main()` alone
    left pytest reporting 8 tests from this directory instead of 9.
    """
    assert main() == 0, "see the per-check output above"


if __name__ == "__main__":
    sys.exit(main())
