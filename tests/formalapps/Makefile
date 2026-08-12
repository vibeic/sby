# Gate for the formalapps formal-verification layer.
#
# This directory holds no *.sby files, so tests/make/collect_tests.py collects
# nothing from it.  It is instead listed in PYTEST_SUITES in ../Makefile, which
# is what puts it into the top-level `make test` / `make ci`; this shim just
# forwards the usual subdirectory targets there, exactly like every other test
# subdirectory.
#
#   make -C tests/formalapps test
#
# The harness also still runs standalone, without make or pytest:
#
#   python3 test_formalapps.py

SUBDIR=formalapps
include ../make/subdir.mk
