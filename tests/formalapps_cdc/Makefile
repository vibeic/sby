# Gate for the CDC/RDC/safety/mutation/triage formal apps.
#
# This directory holds no *.sby files, so tests/make/collect_tests.py collects
# nothing from it.  It is instead listed in PYTEST_SUITES in ../Makefile, which
# is what puts it into the top-level `make test` / `make ci`; this shim just
# forwards the usual subdirectory targets there, exactly like every other test
# subdirectory.
#
#   make -C tests/formalapps_cdc test

SUBDIR=formalapps_cdc
include ../make/subdir.mk
