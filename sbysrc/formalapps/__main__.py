#!/usr/bin/env python3
#
# SymbiYosys (sby) -- formal-application layer
#
# Copyright (C) 2016  Claire Xenia Wolf <claire@yosyshq.com>
# formalapps extension (C) 2026  vibeic
#
# Permission to use, copy, modify, and/or distribute this software for any
# purpose with or without fee is hereby granted, provided that the above
# copyright notice and this permission notice appear in all copies.
#
# THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
# WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
# MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
# ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
# WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
# ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
# OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
#
# The launcher template for the `formalapps` executable, and the module the
# package runs as under `python3 -m formalapps`.  It is the exact analogue of
# sbysrc/sby.py: `make install` rewrites the yosys-sys-path marker below into a
# real sys.path extension and drops the result in $(PREFIX)/bin/formalapps, so
# the executable finds the installed package the same way `sby` finds the
# installed sby_*.py modules -- relative to its own location, with no
# PYTHONPATH and no cwd requirement.
#
# In the source tree that marker is just a comment, so this file is directly
# runnable there too (`python3 -m formalapps ...` from sbysrc/).  The import
# below is absolute rather than relative precisely so the rewritten copy, which
# is a standalone script with no package context, keeps working.
#
import os
import sys
##yosys-sys-path##
from formalapps.cli import main

if __name__ == "__main__":
    sys.exit(main())
