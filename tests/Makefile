test:

.PHONY: test clean refresh help

OS_NAME := $(shell python3 -c "import os;print(os.name)")
ifeq (nt,$(OS_NAME))
ifeq (quoted,$(shell echo "quoted"))
OS_NAME := nt-unix-like
endif
endif

ifeq (nt,$(OS_NAME))
$(error This Makefile requires unix-like tools and shell, e.g. MSYS2.)
endif

help:
	@cat make/help.txt

export SBY_WORKDIR_GITIGNORE := 1

ifeq ($(SBY_CMD),)
SBY_MAIN := $(realpath $(dir $(firstword $(MAKEFILE_LIST)))/../sbysrc/sby.py)
else
SBY_MAIN := $(realpath $(dir $(firstword $(MAKEFILE_LIST)))/make/run_sby.py)
endif

ifeq ($(SBY_EXAMPLES),)
EXAMPLE_DIR := ../docs/examples
else
EXAMPLE_DIR := $(SBY_EXAMPLES)
endif

CHECK_COLLECT := $(shell python3 make/collect_tests.py --check --output make/rules/collect.mk --examples $(EXAMPLE_DIR))
ifneq (,$(CHECK_COLLECT))
$(warning $(CHECK_COLLECT))
endif


ifeq (nt-unix-like,$(OS_NAME))
SBY_MAIN := $(shell cygpath -w $(SBY_MAIN))
endif
export SBY_MAIN

make/rules/collect.mk: make/collect_tests.py
	python3 make/collect_tests.py --output $@ --examples $(EXAMPLE_DIR)

make/rules/test/%.mk:
	python3 make/test_rules.py --rule $@ --source $<

ifneq (help,$(MAKECMDGOALS))

# This should run every time but only trigger anything depending on it whenever
# the script overwrites make/rules/found_tools. This doesn't really match how
# make targets usually work, so we manually shell out here.

FIND_TOOLS := $(shell python3 make/required_tools.py || echo error)

ifneq (,$(findstring error,$(FIND_TOOLS)))
$(error could not run 'python3 make/required_tools.py')
endif

ifneq (,$(FIND_TOOLS))
$(warning $(FIND_TOOLS))
endif

include make/rules/collect.mk

endif

# Test suites written as pytest modules instead of *.sby files.
#
# make/collect_tests.py globs for *.sby, so these directories contribute NO
# test target of their own: they appear in make/rules/collect.mk only as
# directory dependencies of the collector, which means `make test` -- and
# therefore `make ci`, the only thing .github/workflows/ci.yml runs -- would
# execute none of their tests.  Wire them in explicitly here.  Each entry gets
# a `<dir>/pytest` target, a `<dir>/test` alias (so `make -C tests/<dir> test`
# and the `<dir>/`-prefixed selection documented in make/help.txt both work),
# and a `<dir>/clean`; `test` and `clean` gain them as prerequisites.
#
# Add a directory here whenever its tests are pytest modules.
PYTEST_SUITES := formalapps formalapps_cdc

# Per-suite artefacts to remove on `clean`, on top of __pycache__/.pytest_cache.
PYTEST_ARTEFACTS_formalapps := formalapps_* run job.sby

define PYTEST_SUITE_RULES
.PHONY: $(1)/pytest $(1)/test $(1)/clean
$(1)/pytest:
	@python3 make/pytest_suite.py $(1)

$(1)/test: $(1)/pytest

$(1)/clean:
	rm -rf $$(addprefix $(1)/,__pycache__ .pytest_cache $$(PYTEST_ARTEFACTS_$(1)))

test: $(1)/pytest
clean: $(1)/clean
endef

$(foreach suite,$(PYTEST_SUITES),$(eval $(call PYTEST_SUITE_RULES,$(suite))))
