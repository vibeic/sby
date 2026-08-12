#
# Unified formalapps command-line entry point.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import argparse
import json
import sys

from . import cdc, cdc_formal, mutation, rdc, safety, triage
from .aep import app_aep
from .aip import PROTOCOLS, app_aip
from .conn import app_conn
from .cover import app_cover
from .fpv import app_fpv
from .frv import app_frv
from .runner import _load_sources
from .sec import app_sec
from .vacuity import app_vacuity

# The property-level apps.  They all take the same shape of command line
# (sources + --top + engine knobs), so one flat parser below serves all of them.
PROPERTY_MODES = ("fpv", "cover", "unr", "vacuity", "sec", "frv", "aip",
                  "aep", "conn")

# The structural / netlist-level apps.  Each of these already owns a COMPLETE
# argparse front end and a main(argv) of its own, so this CLI hands the rest of
# the command line to the app verbatim instead of copying its options into the
# flat parser -- options that would not merge cleanly anyway (--top is optional
# for cdc/rdc but required for cdc_formal/triage, mutation takes no positional
# sources at all and three mandatory source lists, safety needs --data-width,
# and cdc's --waivers has no meaning for any other mode).  Delegating keeps ONE
# definition of each app's interface: the app's own.
STRUCTURAL_MODES = {
    "rdc": rdc.main,                # V39 reset-domain crossings
    "cdc": cdc.main,                # V40 clock-domain crossings + waivers
    "cdc_formal": cdc_formal.main,  # V38 functional CDC contracts
    "safety": safety.main,          # V49 fault-injection safety mechanisms
    "mutation": mutation.main,      # V50 mutation coverage
    "triage": triage.main,          # V46 formal/sim trace triage
}

# Every mode this CLI dispatches.  tests/formalapps_cdc/test_cli_dispatch.py
# derives its coverage from these declarations and cross-checks them against
# the package contents, so a newly-added app is probed the moment it arrives.
MODES = PROPERTY_MODES + tuple(STRUCTURAL_MODES)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # A structural app parses its own command line, so it has to be dispatched
    # BEFORE the flat parser below gets a chance to reject flags that belong to
    # the app rather than to this file.
    if argv and argv[0] in STRUCTURAL_MODES:
        return STRUCTURAL_MODES[argv[0]](argv[1:])

    ap = argparse.ArgumentParser(
        prog="formalapps",
        description="Formal-verification apps (FPV / cover / UNR / vacuity / "
                    "SEC / FRV / AEP / conn / AIP, plus the structural RDC / "
                    "CDC / safety / mutation / triage apps) on top of the sby "
                    "core engine.",
        epilog="the structural apps carry their own options -- run "
               "`formalapps <mode> --help` for %s"
               % ", ".join(STRUCTURAL_MODES))
    ap.add_argument("mode", choices=list(MODES))
    ap.add_argument("files", nargs="*", help="Verilog/SV source files")
    ap.add_argument("--top", help="top module name")
    ap.add_argument("--depth", type=int, default=20,
                    help="bounded depth / engine unroll (default 20)")
    ap.add_argument("--engine", default=None,
                    help="sby engine line (default: 'abc pdr' for an unbounded "
                         "proof, 'abc bmc3' for a bounded --bounded run)")
    ap.add_argument("--sby", default="sby", help="path to the sby executable")
    ap.add_argument("--yosys", default="yosys", help="path to yosys (sec)")
    ap.add_argument("--json", metavar="FILE", help="write JSON report here")
    # sec
    ap.add_argument("--gold", nargs="+", metavar="FILE",
                    help="sec: reference design source files")
    ap.add_argument("--gate", nargs="+", metavar="FILE",
                    help="sec: implementation design source files")
    ap.add_argument("--gold-top", help="sec: reference top module")
    ap.add_argument("--gate-top", help="sec: implementation top module")
    ap.add_argument("--latency", type=int, default=0,
                    help="sec: cycles the implementation lags the reference")
    ap.add_argument("--reset", metavar="PORT",
                    help="sec: reset input driven active for --reset-cycles")
    ap.add_argument("--reset-cycles", type=int, default=0,
                    help="sec: length of the common reset pulse")
    # frv
    ap.add_argument("--regmap", metavar="FILE",
                    help="frv: register-map JSON (the contract to prove)")
    ap.add_argument("--frv-reset-cycles", type=int, default=2,
                    help="frv: length of the driven reset pulse (default 2)")
    # aip
    ap.add_argument("--protocol", help="aip: protocol name (%s)"
                    % ", ".join(sorted(PROTOCOLS)))
    ap.add_argument("--role", help="aip: which side of the protocol the DUT is")
    ap.add_argument("--clk", default="clk", help="aip: DUT clock port")
    ap.add_argument("--map", metavar="FILE",
                    help="aip: JSON {signal_role: dut_port} overriding "
                         "automatic interface detection")
    ap.add_argument("--max-wait", type=int, default=16,
                    help="aip: wait-state budget for response checks")
    # aep
    ap.add_argument("--rst", metavar="PORT",
                    help="aep: reset input; deadlock then means 'cannot be "
                         "left except through reset'")
    ap.add_argument("--rst-active-low", action="store_true",
                    help="aep: the reset port is active-low")
    ap.add_argument("--conn", metavar="FILE",
                    help="conn: connectivity-map JSON (the intent to prove)")
    ap.add_argument("--max-state-bits", type=int, default=5,
                    help="aep: widest state register to enumerate (default 5)")
    ap.add_argument("--reset-active-low", action="store_true",
                    help="sec: the reset port is active-low")
    ap.add_argument("--bounded", action="store_true",
                    help="sec: bmc instead of an unbounded proof; the report "
                         "then says BOUNDED_EQUIVALENT, never EQUIVALENT")
    args = ap.parse_args(argv)

    # A structural mode is listed in `choices` so it shows up in --help and in
    # the invalid-choice message, but it is only ever handled by the delegation
    # above.  Reaching here means it was not the first token (e.g.
    # `formalapps --json r.json cdc ...`), and every branch below would then
    # treat it as a property-level mode.  Say so instead of running the wrong
    # app.
    if args.mode in STRUCTURAL_MODES:
        ap.error("%s parses its own command line, so the mode must come "
                 "first: `formalapps %s ...`" % (args.mode, args.mode))

    # PDR is an unbounded safety engine and rejects bmc mode; bmc3 is the
    # bounded one.  Only the default is mode-dependent -- an explicit --engine
    # is always honoured as given.
    if args.engine is None:
        args.engine = "abc bmc3" if args.bounded else "abc pdr"

    if args.mode == "sec":
        if not (args.gold and args.gate and args.gold_top and args.gate_top):
            ap.error("sec requires --gold/--gate and --gold-top/--gate-top")
        gold_files, _ = _load_sources(args.gold)
        gate_files, _ = _load_sources(args.gate)
        report = app_sec(
            gold_files, gate_files, args.gold_top, args.gate_top,
            args.depth, args.engine, args.sby,
            latency=args.latency, reset=args.reset,
            reset_cycles=args.reset_cycles,
            reset_active_low=args.reset_active_low,
            yosys_exe=args.yosys,
            mode="bmc" if args.bounded else "prove")
        text = json.dumps(report, indent=2)
        print(text)
        if args.json:
            with open(args.json, "w") as f:
                f.write(text + "\n")
        return 0 if report["status"] in ("EQUIVALENT",
                                         "BOUNDED_EQUIVALENT") else 1

    if not args.top:
        ap.error(f"{args.mode} requires --top")
    if not args.files:
        ap.error(f"{args.mode} requires source files")
    files, _ = _load_sources(args.files)

    if args.mode == "conn":
        if not args.conn:
            ap.error("conn requires --conn")
        with open(args.conn) as f:
            connmap = json.load(f)
        report = app_conn(files, args.top, connmap, args.depth, args.engine,
                          args.sby, clk=args.clk)
    elif args.mode == "aep":
        report = app_aep(files, args.top, args.depth, args.engine, args.sby,
                         clk=args.clk, rst=args.rst,
                         rst_active_low=args.rst_active_low,
                         max_bits=args.max_state_bits,
                         reset_cycles=args.frv_reset_cycles,
                         yosys_exe=args.yosys)
    elif args.mode == "aip":
        if not (args.protocol and args.role):
            ap.error("aip requires --protocol and --role")
        overrides = None
        if args.map:
            with open(args.map) as f:
                overrides = json.load(f)
        report = app_aip(files, args.top, args.protocol, args.role,
                         args.depth, args.engine, args.sby, clk=args.clk,
                         overrides=overrides, max_wait=args.max_wait,
                         yosys_exe=args.yosys)
    elif args.mode == "frv":
        if not args.regmap:
            ap.error("frv requires --regmap")
        with open(args.regmap) as f:
            regmap = json.load(f)
        report = app_frv(files, args.top, regmap, args.depth, args.engine,
                         args.sby, reset_cycles=args.frv_reset_cycles,
                         yosys_exe=args.yosys)
    elif args.mode == "fpv":
        report = app_fpv(files, args.top, args.depth, args.engine, args.sby)
    elif args.mode == "cover":
        report = app_cover(files, args.top, args.depth, args.engine, args.sby,
                           as_unr=False)
    elif args.mode == "unr":
        report = app_cover(files, args.top, args.depth, args.engine, args.sby,
                           as_unr=True)
    else:
        report = app_vacuity(files, args.top, args.depth, args.engine, args.sby)

    text = json.dumps(report, indent=2)
    print(text)
    if args.json:
        with open(args.json, "w") as f:
            f.write(text + "\n")

    # exit status: non-zero if the app found a problem, so it can gate CI
    if args.mode in ("fpv", "frv"):
        return 0 if report["all_proved"] else 1
    if args.mode == "aip":
        return 0 if report["compliant"] else 1
    if args.mode == "aep":
        return 1 if report["findings"] else 0
    if args.mode == "conn":
        return 0 if report["all_connected"] else 1
    if args.mode == "vacuity":
        return 1 if report["num_vacuous"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
