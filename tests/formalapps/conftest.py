"""Make test_formalapps.py's recorded gate failures visible to pytest.

test_formalapps.py was written to run standalone (`python3 test_formalapps.py`):
its `check()` helper RECORDS a failure in the module-level `_fails` list and
prints it, and only `main()` turns a non-empty list into a non-zero exit code.

Collected by pytest the very same `test_*` functions return normally no matter
what `check()` recorded, so every gate would report PASS while failing -- and
this directory is now part of `make test` / `make ci` (see PYTEST_SUITES in
../Makefile).  This hook calls the test and then fails it with whatever
`check()` appended, so running the suite under pytest is exactly as strict as
running the script.  The standalone entry point is untouched.
"""

import inspect

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    fails = getattr(pyfuncitem.module, "_fails", None)

    # Only handle this harness' own zero-argument gate functions; anything
    # else falls through to pytest's default call.
    if not isinstance(fails, list) or inspect.signature(pyfuncitem.obj).parameters:
        return None

    already_recorded = len(fails)
    pyfuncitem.obj()
    new_fails = fails[already_recorded:]

    assert not new_fails, (
        f"{len(new_fails)} formalapps gate(s) failed: " + ", ".join(new_fails)
    )
    return True
