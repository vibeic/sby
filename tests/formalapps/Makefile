# Self-contained gate for the formalapps formal-verification layer.
#
# This directory is intentionally NOT wired into the parent `make test`
# collector: it holds no *.sby files, so tests/make/collect_tests.py adds
# nothing from here and the existing suite is byte-for-byte unchanged.  The
# gate is driven by a Python harness that invokes the formalapps tool exactly
# as a user would (sby must be on PATH -- e.g. inside the eda container).
#
#   make -C tests/formalapps test

PYTHON ?= python3

.PHONY: test clean

test:
	$(PYTHON) test_formalapps.py

clean:
	rm -rf formalapps_* run job.sby
