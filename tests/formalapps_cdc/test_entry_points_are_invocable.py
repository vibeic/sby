# Copyright vibeic fork
# SPDX-License-Identifier: ISC
"""Every module with a `__main__` block must actually be invocable.

MEASURED 2026-08-12 on the shipped tree. `sbysrc/formalapps/cli.py` -- the
unified entry point the package README documents, and the one
`tools/formalapps/formalapps.py` routes to -- was missing `import sys`:

    $ python3 -m formalapps.cli --help
    NameError: name 'sys' is not defined. Did you forget to import 'sys'?

Six sibling modules (cdc, cdc_formal, mutation, rdc, safety, triage) all had
it. Only the front door did not.

WHY NOTHING CAUGHT IT, AND WHY --help IS THE RIGHT PROBE
--------------------------------------------------------
The failure is in the `if __name__ == "__main__":` tail, which no import-based
test ever executes: `import formalapps.cli` succeeds, `from .cli import main`
succeeds, and a unit test calling `main()` directly succeeds. The module is
fine in every way except the one that matters -- being run.

It is also silent in a specific, nasty way. CPython evaluates the callable
`sys.exit` BEFORE its argument `main()`, so the NameError fires first: main()
never runs, no analysis happens, stdout is zero bytes. A caller sees an empty
result and a non-zero rc, which reads like "the tool found nothing to say"
rather than "the tool did not start".

So the probe has to be a subprocess that actually runs the module, and `--help`
is the cheapest such probe: it needs no design, no simulator, no yosys, and it
exercises exactly the path that was broken (module body -> __main__ tail).
"""
import subprocess
import sys
from pathlib import Path

import pytest

# tests/formalapps_cdc/ -> tests/ -> repo root -> sbysrc/
SBYSRC = Path(__file__).resolve().parents[2] / "sbysrc"

MODULES = [
    "cli",          # the one that was broken
    # The launcher template, and what `python3 -m formalapps` runs. It carries a
    # __main__ block like the apps do, so the tree-derived check below sees it --
    # and it IS an entry point a user reaches, so it is probed rather than
    # filtered out. (It arrived with the `make install` fix that ships the
    # package; this list drifting is exactly what that check exists to notice.)
    "__main__",
    "cdc",
    "cdc_formal",
    "mutation",
    "rdc",
    "safety",
    "triage",
]


def _modules_with_main():
    """Derived from the tree, not hard-coded -- a new app is covered on arrival."""
    found = []
    for f in sorted((SBYSRC / "formalapps").glob("*.py")):
        if '__name__ == "__main__"' in f.read_text(encoding="utf-8", errors="replace"):
            found.append(f.stem)
    return found


def test_the_module_list_matches_the_tree():
    """If someone adds an app with a __main__ block, this test must notice."""
    assert sorted(_modules_with_main()) == sorted(MODULES), (
        "a formalapps module gained or lost its __main__ block; add it to "
        "MODULES so its entry point is probed too")


@pytest.mark.parametrize("mod", MODULES)
def test_module_runs_as_a_program(mod):
    """`python3 -m formalapps.<mod> --help` must start and exit cleanly."""
    r = subprocess.run(
        [sys.executable, "-m", f"formalapps.{mod}", "--help"],
        cwd=str(SBYSRC), capture_output=True, text=True, timeout=120)

    combined = (r.stdout or "") + (r.stderr or "")
    assert "NameError" not in combined, (
        f"formalapps.{mod} does not start: {combined.strip()[-400:]}")
    assert r.returncode == 0, (
        f"formalapps.{mod} --help exited {r.returncode}: "
        f"{combined.strip()[-400:]}")
    assert r.stdout.strip(), (
        f"formalapps.{mod} --help printed nothing on stdout -- a module whose "
        f"__main__ tail dies before main() produces exactly this")
