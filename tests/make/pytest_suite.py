"""Run one pytest-based test suite as a make target.

`make/collect_tests.py` discovers tests by globbing for `*.sby` files.  A test
directory whose tests are written as pytest modules therefore contributes no
test target at all -- it shows up in `make/rules/collect.mk` only as a
directory dependency of the collector itself -- so `make test` and `make ci`
(the only thing .github/workflows/ci.yml runs) execute none of them.
`tests/Makefile` wires such directories to this runner via `PYTEST_SUITES`.

Dependency handling mirrors `make/required_tools.py`:

  * pytest not importable -> print a clear SKIPPING line and exit 0, so a
    machine without pytest degrades to a skip rather than a hard failure,
  * unless NOSKIP is set (`make ci` runs `make test NOSKIP=1`), in which case
    the missing dependency is an error, matching what `make help` promises for
    `make ci`.

A suite that collects zero tests is ALWAYS an error, never a silent success:
running nothing while reporting success is precisely the failure mode this
runner exists to prevent.
"""

import os
import subprocess
import sys
from pathlib import Path

# pytest's documented exit code for "no tests were collected".
PYTEST_NO_TESTS_COLLECTED = 5


def noskip():
    """True when the caller asked for missing dependencies to be errors."""
    return "NOSKIP" in os.environ.get("MAKEFLAGS", "") or bool(
        os.environ.get("NOSKIP")
    )


def have_pytest():
    try:
        import pytest  # noqa: F401
    except ImportError:
        return False
    return True


def main(argv):
    if len(argv) != 1:
        print(f"usage: {sys.argv[0]} <suite-directory>", file=sys.stderr)
        return 2

    suite = Path(argv[0])

    if not suite.is_dir():
        print(f"ERROR: pytest suite directory {suite} does not exist", file=sys.stderr)
        return 1

    if not have_pytest():
        print()
        print(f"SKIPPING {suite}: python module `pytest` not found")
        if noskip():
            print("NOSKIP was set, treating this as an error")
        print()
        return 1 if noskip() else 0

    command = [
        sys.executable,
        "-m",
        "pytest",
        "-v",
        # keep the source tree free of .pytest_cache droppings
        "-p",
        "no:cacheprovider",
    ]

    print(f"cd {suite} && {' '.join(command)}", flush=True)
    returncode = subprocess.call(command, cwd=suite, close_fds=False)

    if returncode == PYTEST_NO_TESTS_COLLECTED:
        print(
            f"ERROR: pytest collected no tests in {suite}; "
            "the suite is wired up but empty",
            file=sys.stderr,
        )
        return 1

    return returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
