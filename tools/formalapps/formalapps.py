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
# Thin entry point.  Every app now lives in the `formalapps` package alongside
# sby's own importable modules (sbysrc/formalapps/) -- see that package's
# __init__.py for the app catalog and the shared-primitive layout.  This file
# exists only so the tool keeps its familiar invocation:
#
#     python3 tools/formalapps/formalapps.py fpv design.sv --top dut
#
import os
import sys

sys.path.insert(0, os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "sbysrc")))

from formalapps.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
