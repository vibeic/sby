# Copyright vibeic fork
# SPDX-License-Identifier: ISC
"""Every mode the CLI declares must be reachable through the documented call.

MEASURED 2026-08-12 on the shipped tree, at HEAD 1230919:

    $ python3 tools/formalapps/formalapps.py cdc dut.v --top dut
    formalapps: error: argument mode: invalid choice: 'cdc'
        (choose from 'fpv', 'cover', 'unr', 'vacuity', 'sec', 'frv', 'aip',
         'aep', 'conn')                                             [rc=2]

Six apps -- rdc (V39), cdc (V40), cdc_formal (V38), safety (V49), mutation
(V50), triage (V46) -- lived in the package, each with a complete argparse
front end and a `main()`, each with its own passing unit tests, and none of
them was reachable through `tools/formalapps/formalapps.py`, the invocation the
README documents.  `cli.py`'s `choices` list simply did not name them.

WHY THE EXISTING TESTS DID NOT CATCH IT
---------------------------------------
test_rdc.py and friends call `rdc.main([...])` -- the app's own entry point --
so they prove the app works, not that the front door opens onto it.
test_entry_points_are_invocable.py runs `python3 -m formalapps.<mod> --help`,
which is the OTHER door.  Nothing exercised the documented one.

WHAT THIS TEST PINS, AND WHY IT CANNOT BE SATISFIED CHEAPLY
-----------------------------------------------------------
Adding the six names to `choices` alone would silence the invalid-choice error
while every structural mode fell through the flat parser's if/elif chain into
the trailing `else` -- i.e. `formalapps cdc ...` would quietly run the VACUITY
app.  So dispatch is checked by identity, not by absence of an error:

  * each structural mode's `--help` must print THAT APP's usage line
    (`usage: formalapps.cdc`), which only the app's own parser emits;
  * `cli.STRUCTURAL_MODES[mode]` must be that module's own `main`, so the CLI
    cannot drift into a second, divergent copy of the app's option set;
  * a real design is pushed through the front door end to end and must
    reproduce the app's exact finding count and exit code.

The mode list is never written down here: it is read from `formalapps.cli`
and cross-checked against the package directory, so an app added tomorrow is
covered the moment it lands -- if it is not wired into the CLI, the
"unreachable" test names it.
"""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import design
from formalapps import cli

# tests/formalapps_cdc/ -> tests/ -> repo root
ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "formalapps" / "formalapps.py"
PKG = ROOT / "sbysrc" / "formalapps"


def _run(*args):
    """Invoke the tool exactly the way the README tells a user to."""
    r = subprocess.run([sys.executable, str(TOOL), *args],
                       capture_output=True, text=True, timeout=600,
                       cwd=str(ROOT))
    return r


def _standalone_app_modules():
    """Package modules that carry their own command-line front end.

    Derived from the tree rather than hard-coded, so a new app is covered on
    arrival.  `cli` itself is the front door, not an app behind it.
    """
    found = []
    for f in sorted(PKG.glob("*.py")):
        if f.stem in ("__init__", "cli"):
            continue
        src = f.read_text(encoding="utf-8", errors="replace")
        if 'if __name__ == "__main__":' in src and "\ndef main(" in src:
            found.append(f.stem)
    return found


APP_MODULES = _standalone_app_modules()

# No mode name is written down in this file.  `cli.MODES` / `cli.STRUCTURAL_
# MODES` are the package's own declarations and the package directory is the
# cross-check.  The getattr fallbacks exist only so that a tree which declares
# nothing at all still reports the real dispatch defect below instead of dying
# with an AttributeError at collection time; test_cli_declares_its_mode_list is
# what reports the missing declaration itself.
DECLARED_MODES = tuple(getattr(cli, "MODES", ())) or tuple(APP_MODULES)
STRUCTURAL_MODES = dict(getattr(cli, "STRUCTURAL_MODES", {})) or \
    {m: None for m in APP_MODULES}


def test_cli_declares_its_mode_list():
    """The declarations this file derives its coverage from must exist."""
    assert getattr(cli, "MODES", None), (
        "formalapps.cli declares no MODES tuple, so nothing can enumerate the "
        "modes it dispatches")
    assert getattr(cli, "STRUCTURAL_MODES", None), (
        "formalapps.cli declares no STRUCTURAL_MODES registry")
    assert set(cli.STRUCTURAL_MODES) <= set(cli.MODES)


@pytest.mark.parametrize("mode", DECLARED_MODES)
def test_every_declared_mode_is_dispatchable(mode):
    """`formalapps <mode> --help` must be accepted, and reach the right parser.

    A structural mode is handled by the app's own argparse (prog
    `formalapps.<mode>`); a property-level mode is handled by the shared flat
    parser (prog `formalapps`).  Asserting WHICH parser answered is what makes
    a choices-only fix insufficient.
    """
    r = _run(mode, "--help")
    combined = (r.stdout or "") + (r.stderr or "")

    assert "invalid choice" not in combined, (
        f"mode {mode!r} is declared but the CLI rejects it: "
        f"{combined.strip()[-300:]}")
    assert r.returncode == 0, (
        f"formalapps {mode} --help exited {r.returncode}: "
        f"{combined.strip()[-300:]}")

    expected_prog = f"formalapps.{mode}" if mode in STRUCTURAL_MODES \
        else "formalapps"
    first = r.stdout.splitlines()[0] if r.stdout.splitlines() else ""
    assert first.startswith(f"usage: {expected_prog} "), (
        f"formalapps {mode} --help was answered by the wrong parser: "
        f"expected `usage: {expected_prog} ...`, got {first!r}")


@pytest.mark.parametrize("mode", sorted(STRUCTURAL_MODES))
def test_structural_mode_dispatches_to_the_apps_own_main(mode):
    """One definition of the app's command line: the app's own `main`."""
    mod = importlib.import_module(f"formalapps.{mode}")
    assert STRUCTURAL_MODES[mode] is mod.main, (
        f"cli dispatches {mode!r} somewhere other than formalapps.{mode}.main")


def test_no_app_module_is_unreachable_from_the_cli():
    """A new app that nobody wired into the CLI is named here, on arrival."""
    unreachable = sorted(set(APP_MODULES) - set(DECLARED_MODES))
    assert not unreachable, (
        "these formalapps modules have their own command-line front end but "
        f"no CLI mode dispatches to them: {unreachable}. Add each to "
        "cli.STRUCTURAL_MODES so `formalapps <mode> ...` reaches it.")


def test_every_declared_structural_mode_still_has_its_module():
    """The reverse drift: a declared mode whose app lost its front end."""
    missing = sorted(set(STRUCTURAL_MODES) - set(APP_MODULES))
    assert not missing, (
        f"cli declares structural mode(s) {missing} with no app module "
        "carrying a main() front end")


def test_an_undeclared_mode_is_still_rejected():
    """The parser must not have been loosened into accepting anything."""
    r = _run("no_such_app", "--help")
    combined = (r.stdout or "") + (r.stderr or "")
    assert r.returncode != 0, "an unknown mode was accepted"
    assert "invalid choice" in combined, combined.strip()[-300:]


@pytest.mark.parametrize("mode", sorted(STRUCTURAL_MODES))
def test_a_structural_mode_out_of_position_is_an_error_not_a_wrong_app(mode,
                                                                      tmp_path):
    """`formalapps --json r.json cdc ...` must not silently run another app.

    The structural modes are dispatched off the first token; reaching the flat
    parser with one of them means the command line was written in a shape this
    CLI cannot honour.  Saying so is the only safe answer -- the if/elif chain
    below would otherwise hand `cdc` to the vacuity app.
    """
    r = _run("--json", str(tmp_path / "r.json"), mode, "--top", "dut")
    combined = (r.stdout or "") + (r.stderr or "")
    assert r.returncode != 0, (
        f"`formalapps --json ... {mode} ...` was accepted and ran something: "
        f"{combined.strip()[-300:]}")
    assert "must come first" in combined, combined.strip()[-300:]


def test_front_door_runs_the_app_end_to_end_and_returns_its_verdict():
    """Not just --help: a real design through the documented invocation.

    rdc_bug.v has exactly one reset-domain crossing and rdc_fixed.v has none
    (tests/formalapps_cdc/test_rdc.py pins the same counts against the app's
    own API).  Reproducing both through `formalapps rdc` proves the front door
    reaches the real analysis and propagates the app's CI exit code.
    """
    bug = _run("rdc", design("rdc_bug.v"), "--top", "rdc_bug")
    assert bug.returncode == 1, (bug.stdout or "") + (bug.stderr or "")
    report = json.loads(bug.stdout)
    assert report["num_rdc"] == 1
    assert report["crossings"][0]["src_reset"] == "rst_a"
    assert report["crossings"][0]["dst_reset"] == "rst_b"

    fixed = _run("rdc", design("rdc_fixed.v"), "--top", "rdc_fixed")
    assert fixed.returncode == 0, (fixed.stdout or "") + (fixed.stderr or "")
    assert json.loads(fixed.stdout)["num_rdc"] == 0


def test_front_door_and_module_door_agree():
    """`formalapps cdc ...` and `python3 -m formalapps.cdc ...` are one app."""
    args = [design("cdc_unsync.v"), "--top", "cdc_unsync"]
    front = _run("cdc", *args)
    module = subprocess.run(
        [sys.executable, "-m", "formalapps.cdc", *args],
        cwd=str(ROOT / "sbysrc"), capture_output=True, text=True, timeout=600,
        env={**os.environ, "PYTHONPATH": str(ROOT / "sbysrc")})
    assert front.returncode == module.returncode, (
        f"front door rc={front.returncode} module door rc={module.returncode}")
    assert json.loads(front.stdout) == json.loads(module.stdout)
