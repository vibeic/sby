#!/usr/bin/env python3
#
# Regression + FAIL->PASS gates for the formalapps formal-verification layer.
#
# Each gate is UNFAKEABLE: the verdict is the raw abc-engine result on a
# genuinely-buggy vs a genuinely-fixed design, and the exact reachability
# depths are reproducible counts the tool must reproduce.  A driver that
# rubber-stamped results could not flip a property from FALSIFIED to PROVEN
# across the buggy/fixed pair, nor reproduce the specific witness frames.
#
# Runs the tool exactly the way a user would (subprocess), so it also covers
# CLI wiring.  Exit 0 = all gates pass, non-zero = a gate failed.
#
# Usage (inside the eda container, sby on PATH):
#   python3 test_formalapps.py

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "tools", "formalapps", "formalapps.py")
DEPTH = 30

_fails = []
_passes = []


def load_tool_module():
    """Import the app modules in-process, for the checks that need no engine.

    The apps live in the `formalapps` package next to sby's own importable
    modules; TOOL is only a thin CLI shim onto it.  Returns a namespace that
    exposes every app's symbols flat, the way the single-file tool used to."""
    import importlib
    import types
    sbysrc = os.path.normpath(os.path.join(HERE, "..", "..", "sbysrc"))
    if sbysrc not in sys.path:
        sys.path.insert(0, sbysrc)
    flat = types.SimpleNamespace()
    for name in ("props", "hdl", "runner", "fpv", "cover", "vacuity",
                 "sec", "frv", "aip", "aep", "conn", "cli"):
        mod = importlib.import_module("formalapps." + name)
        for attr in vars(mod):
            if not attr.startswith("__"):
                setattr(flat, attr, getattr(mod, attr))
    return flat


def run(mode, files, top):
    cmd = [sys.executable, TOOL, mode] + files + ["--top", top,
                                                  "--depth", str(DEPTH)]
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! tool did not emit JSON for {mode} {files}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def check(name, cond, detail=""):
    if cond:
        _passes.append(name)
        print(f"  PASS  {name}")
    else:
        _fails.append(name)
        print(f"  FAIL  {name}  {detail}")


def matrix_by_name(report, key):
    return {r[key]: r for r in report.get(
        "matrix", report.get("covers", report.get("properties", [])))}


# ---------------------------------------------------------------------------
# V23 -- Multi-property FPV: per-property isolation matrix
# ---------------------------------------------------------------------------
def test_fpv():
    print("[V23] Multi-property FPV")
    buggy = run("fpv", ["fpv_buggy.sv"], "phasectr")
    fixed = run("fpv", ["fpv_fixed.sv"], "phasectr")
    b = matrix_by_name(buggy, "property")
    f = matrix_by_name(fixed, "property")

    # buggy: the intended invariant is FALSIFIED, the control property PROVEN
    check("fpv.buggy.p_within.FALSIFIED",
          b["p_within"]["status"] == "FALSIFIED", b["p_within"])
    check("fpv.buggy.p_within.has_cex_depth",
          isinstance(b["p_within"]["cex_depth"], int), b["p_within"])
    # per-property ISOLATION: the true control property still PROVES even
    # though a sibling property is false (they are proven independently)
    check("fpv.buggy.p_lt8.PROVEN.isolated",
          b["p_lt8"]["status"] == "PROVEN", b["p_lt8"])
    check("fpv.buggy.not_all_proved", buggy["all_proved"] is False)

    # fixed: BOTH prove -> the flip
    check("fpv.fixed.p_within.PROVEN", f["p_within"]["status"] == "PROVEN",
          f["p_within"])
    check("fpv.fixed.p_lt8.PROVEN", f["p_lt8"]["status"] == "PROVEN")
    check("fpv.fixed.all_proved", fixed["all_proved"] is True)

    # FAIL->PASS: same property flips FALSIFIED -> PROVEN across the fix
    check("fpv.flip.p_within.FALSIFIED_to_PROVEN",
          b["p_within"]["status"] == "FALSIFIED" and
          f["p_within"]["status"] == "PROVEN")


# ---------------------------------------------------------------------------
# V24 / V26 -- Formal cover reachability + UNR signed exclusions
# ---------------------------------------------------------------------------
def test_unr():
    print("[V24/V26] Formal cover / unreachability (UNR)")
    mod5 = run("unr", ["unr_mod5.sv"], "bins")
    mod7 = run("unr", ["unr_mod7.sv"], "bins")
    c5 = matrix_by_name(mod5, "cover")
    c7 = matrix_by_name(mod7, "cover")

    # mod-5: bin@2 reachable (witness), bin@6 provably unreachable -> exclusion
    check("unr.mod5.cov_v2.REACHABLE", c5["cov_v2"]["status"] == "REACHABLE")
    check("unr.mod5.cov_v2.has_witness",
          isinstance(c5["cov_v2"]["witness_depth"], int))
    check("unr.mod5.cov_v6.UNREACHABLE",
          c5["cov_v6"]["status"] == "UNREACHABLE")
    check("unr.mod5.cov_v6.signed_exclusion",
          "cov_v6" in mod5.get("signed_exclusions", []))
    check("unr.mod5.exactly_one_exclusion",
          mod5["num_unreachable"] == 1 and mod5["num_reachable"] == 1,
          mod5)

    # mod-7: bin@6 now REACHABLE -> must NOT be excluded (proves the tool
    # actually proves unreachability instead of rubber-stamping exclusions)
    check("unr.mod7.cov_v6.REACHABLE", c7["cov_v6"]["status"] == "REACHABLE")
    check("unr.mod7.cov_v6.NOT_excluded",
          "cov_v6" not in mod7.get("signed_exclusions", []))
    check("unr.mod7.zero_exclusions", mod7["num_unreachable"] == 0, mod7)

    # FAIL->PASS flip: same bin UNREACHABLE(excluded) -> REACHABLE(witness)
    check("unr.flip.cov_v6.exclusion_to_reachable",
          c5["cov_v6"]["status"] == "UNREACHABLE" and
          c7["cov_v6"]["status"] == "REACHABLE")


# ---------------------------------------------------------------------------
# V30 -- Vacuity / dead-antecedent detection
# ---------------------------------------------------------------------------
def test_vacuity():
    print("[V30] Vacuity / dead-antecedent detection")
    bad = run("vacuity", ["vacuity_bad.sv"], "gated")
    good = run("vacuity", ["vacuity_good.sv"], "gated")
    b = matrix_by_name(bad, "property")
    g = matrix_by_name(good, "property")

    # over-constrained: antecedent unreachable -> vacuous pass flagged
    check("vac.bad.v_gated.vacuous", b["v_gated"]["vacuous"] is True)
    check("vac.bad.v_gated.ANTECEDENT_UNREACHABLE",
          b["v_gated"]["status"] == "ANTECEDENT_UNREACHABLE")
    check("vac.bad.num_vacuous==1", bad["num_vacuous"] == 1)

    # fixed: antecedent reachable -> non-vacuous
    check("vac.good.v_gated.non_vacuous", g["v_gated"]["vacuous"] is False)
    check("vac.good.v_gated.ANTECEDENT_REACHABLE",
          g["v_gated"]["status"] == "ANTECEDENT_REACHABLE")
    check("vac.good.num_vacuous==0", good["num_vacuous"] == 0)

    # FAIL->PASS flip: vacuous -> non-vacuous across the fix
    check("vac.flip.vacuous_to_live",
          b["v_gated"]["vacuous"] is True and
          g["v_gated"]["vacuous"] is False)


# ---------------------------------------------------------------------------
# V42 -- Sequential equivalence checking (SEC)
# ---------------------------------------------------------------------------
def run_sec(gate, latency=0, extra=()):
    cmd = [sys.executable, TOOL, "sec",
           "--gold", "sec_gold.sv", "--gate", gate,
           "--gold-top", "seq_gold", "--gate-top", "seq_gate",
           "--reset", "rst", "--reset-cycles", "2",
           "--latency", str(latency), "--depth", str(DEPTH)] + list(extra)
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! sec did not emit JSON for {gate}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def test_sec():
    print("[V42] Sequential equivalence checking (SEC)")
    onehot = run_sec("sec_gate_onehot.sv")
    ecobug = run_sec("sec_gate_eco_bug.sv")
    pipe0 = run_sec("sec_gate_pipe.sv", latency=0)
    pipe1 = run_sec("sec_gate_pipe.sv", latency=1)
    drift = run_sec("sec_gate_iface_drift.sv")
    bounded = run_sec("sec_gate_onehot.sv", extra=["--bounded"])

    # different state encoding (binary counter vs one-hot) is still proven
    # equivalent -- the sequential part of SEC, which bit-level CEC cannot do
    check("sec.onehot.EQUIVALENT", onehot["status"] == "EQUIVALENT", onehot)
    check("sec.onehot.unbounded", onehot["unbounded"] is True)
    check("sec.onehot.interface_complete",
          onehot["interface_complete"] is True and
          onehot["num_outputs_compared"] == 1, onehot)

    # a dropped enable in the implementation is caught with a cex
    check("sec.ecobug.NOT_EQUIVALENT",
          ecobug["status"] == "NOT_EQUIVALENT", ecobug)
    check("sec.ecobug.has_cex_depth",
          isinstance(ecobug["cex_depth"], int), ecobug)

    # latency alignment: the SAME implementation is inequivalent at latency 0
    # and equivalent at latency 1.  Nothing but a real comparison of the two
    # state trajectories can produce this flip -- a driver that rubber-stamped
    # verdicts would have to give the same answer for both runs.
    check("sec.pipe.latency0.NOT_EQUIVALENT",
          pipe0["status"] == "NOT_EQUIVALENT", pipe0)
    check("sec.pipe.latency1.EQUIVALENT",
          pipe1["status"] == "EQUIVALENT", pipe1)
    check("sec.flip.latency_alignment",
          pipe0["status"] == "NOT_EQUIVALENT" and
          pipe1["status"] == "EQUIVALENT")

    # partial interface coverage is DISCLOSED, not silently ignored
    check("sec.drift.interface_incomplete",
          drift["interface_complete"] is False, drift)
    check("sec.drift.names_unmatched_port",
          any(u["port"] == "parity" for u in drift["unmatched_ports"]), drift)

    # honesty: a bounded run may never claim an unbounded proof
    check("sec.bounded.BOUNDED_EQUIVALENT",
          bounded["status"] == "BOUNDED_EQUIVALENT", bounded)
    check("sec.bounded.not_unbounded", bounded["unbounded"] is False, bounded)


# ---------------------------------------------------------------------------
# V27 -- Formal CSR / register verification (FRV)
# ---------------------------------------------------------------------------
def run_frv(design):
    cmd = [sys.executable, TOOL, "frv", design, "--top", "csr",
           "--regmap", "frv_regmap.json", "--depth", str(DEPTH)]
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! frv did not emit JSON for {design}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def contracts_by_key(report):
    return {f"{c['register']}.{c['field']}:{c['contract']}": c
            for c in report["contracts"]}


def test_frv():
    print("[V27] Formal CSR / register verification (FRV)")
    fixed = run_frv("frv_csr_fixed.sv")
    buggy = run_frv("frv_csr_buggy.sv")
    alias = run_frv("frv_csr_alias.sv")
    f = contracts_by_key(fixed)
    b = contracts_by_key(buggy)

    # the compliant CSR proves its whole map: 5 fields x 2 contracts
    check("frv.fixed.all_proved", fixed["all_proved"] is True, fixed)
    check("frv.fixed.contract_count",
          fixed["num_fields"] == 5 and fixed["num_contracts"] == 10, fixed)
    check("frv.fixed.zero_violations", fixed["num_violated"] == 0, fixed)

    # each injected fault falsifies exactly the contract it breaks
    check("frv.buggy.RO_field_writable",
          b["ctrl.mode:value"]["status"] == "FALSIFIED", b["ctrl.mode:value"])
    check("frv.buggy.W1C_implemented_as_RW",
          b["stat.err:value"]["status"] == "FALSIFIED", b["stat.err:value"])
    check("frv.buggy.RC_never_cleared",
          b["stat.ovf:value"]["status"] == "FALSIFIED", b["stat.ovf:value"])
    check("frv.buggy.wrong_reset_value",
          b["cfg.thr:reset"]["status"] == "FALSIFIED", b["cfg.thr:reset"])
    check("frv.buggy.violation_count", buggy["num_violated"] == 5, buggy)
    check("frv.buggy.has_cex_depths",
          all(isinstance(b[k]["cex_depth"], int) for k in buggy["violated"]),
          buggy["violated"])

    # ISOLATION: the one field that is correct in the buggy design still
    # proves, and its RO neighbour in the same register does not drag it down
    check("frv.buggy.ctrl_en.still_PROVEN",
          b["ctrl.en:value"]["status"] == "PROVEN" and
          b["ctrl.en:reset"]["status"] == "PROVEN", b["ctrl.en:value"])

    # a pure address-decode fault falsifies exactly one contract -- proving
    # the value contract really does cover decode, and nothing else moved
    check("frv.alias.exactly_one_violation",
          alias["num_violated"] == 1 and
          alias["violated"] == ["cfg.thr:value"], alias["violated"])

    # FAIL->PASS: every contract broken in the buggy CSR proves in the fixed
    # one, with the same register map and the same engine
    check("frv.flip.buggy_to_fixed",
          all(f[k]["status"] == "PROVEN" for k in buggy["violated"]) and
          buggy["num_violated"] == 5 and fixed["num_violated"] == 0)


# ---------------------------------------------------------------------------
# V19 -- Assertion IP for standard interfaces (AIP)
# ---------------------------------------------------------------------------
def run_aip(design, top, protocol, role, depth=40):
    cmd = [sys.executable, TOOL, "aip", design, "--top", top,
           "--protocol", protocol, "--role", role, "--depth", str(depth)]
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! aip did not emit JSON for {design}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def checks_by_name(report):
    return {c["check"]: c for c in report["checks"]}


def covers_by_name(report):
    return {c["cover"]: c for c in report["covers"]}


def test_aip():
    print("[V19] Assertion IP for standard interfaces")
    sgood = run_aip("aip_stream_good.sv", "stream_src", "valid_ready",
                    "producer")
    sbad = run_aip("aip_stream_bad.sv", "stream_src", "valid_ready",
                   "producer")
    spre = run_aip("aip_stream_prefixed.sv", "stream_src", "valid_ready",
                   "producer")
    agood = run_aip("aip_apb_good.sv", "apb_slave", "apb", "completer")
    abad = run_aip("aip_apb_bad.sv", "apb_slave", "apb", "completer")
    adead = run_aip("aip_apb_deadlock.sv", "apb_slave", "apb", "completer")

    # valid/ready: the compliant producer proves both obligations
    check("aip.stream.good.compliant", sgood["compliant"] is True, sgood)
    # ... and the two classic violations are each caught, separately
    sb = checks_by_name(sbad)
    check("aip.stream.bad.valid_withdrawn",
          sb["a_valid_sticky"]["status"] == "FALSIFIED",
          sb["a_valid_sticky"])
    check("aip.stream.bad.payload_moved_while_stalled",
          sb["a_data_stable_while_stalled"]["status"] == "FALSIFIED",
          sb["a_data_stable_while_stalled"])
    check("aip.stream.bad.has_cex_depths",
          all(isinstance(sb[k]["cex_depth"], int) for k in sbad["violated"]))

    # interface DETECTION: the same IP binds AXI-Stream-decorated names with
    # no map, and proves the same two properties
    check("aip.detect.axis_names",
          spre["signal_map"] == {"valid": "m_axis_tvalid",
                                 "ready": "m_axis_tready",
                                 "data": "m_axis_tdata"}, spre["signal_map"])
    check("aip.detect.same_verdict", spre["compliant"] is True, spre)

    # APB: the compliant completer proves both checks under the four
    # requester assumptions, and the transfer scenario stays reachable
    check("aip.apb.good.compliant", agood["compliant"] is True, agood)
    check("aip.apb.good.assumptions_present",
          agood["num_assumptions"] == 4, agood)
    check("aip.apb.good.not_vacuous", agood["vacuous"] is False, agood)

    ab = checks_by_name(abad)
    check("aip.apb.bad.pslverr_outside_transfer",
          ab["a_pslverr_only_at_transfer_end"]["status"] == "FALSIFIED",
          ab["a_pslverr_only_at_transfer_end"])
    check("aip.apb.bad.stalls_past_budget",
          ab["a_ready_within_max_wait"]["status"] == "FALSIFIED",
          ab["a_ready_within_max_wait"])
    # the wait-budget cex depth is a reproducible count, not a verdict: the
    # completer must be seen stalling for more than the 16-cycle budget
    check("aip.apb.bad.budget_cex_depth_exceeds_budget",
          ab["a_ready_within_max_wait"]["cex_depth"] > 16,
          ab["a_ready_within_max_wait"])

    # VACUITY GUARD: a completer that never completes a transfer satisfies the
    # transfer-end check trivially -- the cover set catches it and the run is
    # reported vacuous instead of clean
    ad = checks_by_name(adead)
    check("aip.apb.deadlock.pslverr_check_passes_trivially",
          ad["a_pslverr_only_at_transfer_end"]["status"] == "PROVEN", ad)
    check("aip.apb.deadlock.flagged_vacuous",
          adead["vacuous"] is True and
          adead["unreachable_covers"] == ["c_transfer_completes"], adead)
    check("aip.apb.deadlock.not_compliant",
          adead["compliant"] is False, adead)

    # ambiguity is an error, never a guess (pure-Python, no engine needed)
    fa = load_tool_module()
    ports = {"clk": ("input", 1), "valid": ("input", 1),
             "in_valid": ("input", 1), "ready": ("output", 1),
             "data": ("input", 8)}
    try:
        fa.detect_signals(ports, "valid_ready")
        ambiguous_rejected = False
    except ValueError as exc:
        ambiguous_rejected = "ambiguous" in str(exc)
    check("aip.detect.ambiguity_is_an_error", ambiguous_rejected)
    # ... and an explicit map resolves it
    resolved = fa.detect_signals(ports, "valid_ready",
                                 {"valid": "in_valid"})
    check("aip.detect.map_overrides_detection",
          resolved["valid"] == "in_valid", resolved)


# ---------------------------------------------------------------------------
# V18 -- Auto-extracted structural properties (AEP)
# ---------------------------------------------------------------------------
def run_aep(design, extra=()):
    cmd = [sys.executable, TOOL, "aep", design, "--top", "ctrl",
           "--depth", str(DEPTH)] + list(extra)
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! aep did not emit JSON for {design}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def states_by_encoding(report):
    return {s["encoding"]: s for s in report["states"]}


def test_aep():
    print("[V18] Auto-extracted structural properties (AEP)")
    rst = ["--rst", "rst"]
    good = run_aep("aep_fsm_good.sv", rst)
    lock = run_aep("aep_fsm_deadlock.sv", rst)
    dead = run_aep("aep_fsm_dead_state.sv", rst)
    unconstrained = run_aep("aep_fsm_good.sv")
    g = states_by_encoding(good)
    l = states_by_encoding(lock)
    d = states_by_encoding(dead)

    # the control state is found with NO spec input and NO assertions in the
    # RTL -- yosys' own fsm_detect declines this register
    check("aep.detect.finds_state_register",
          good["state_registers"] == ["state"], good["state_registers"])

    # the healthy FSM: four live states, walked in order, and nothing stuck
    check("aep.good.no_deadlocks", good["num_deadlocks"] == 0, good)
    check("aep.good.witness_depths_walk_the_fsm",
          [g[v]["witness_depth"] for v in range(4)] == [3, 4, 5, 6],
          [g[v]["witness_depth"] for v in range(4)])
    # the four unused encodings of the 3-bit register are dead logic --
    # signed coverage exclusions, found without being told the encoding
    check("aep.good.four_dead_encodings",
          good["num_dead_encodings"] == 4 and
          all(not g[v]["reachable"] for v in (4, 5, 6, 7)), good)

    # DEADLOCK: the same encoding is reachable in both designs, but in the
    # broken one no input sequence leaves it
    check("aep.deadlock.detected", lock["num_deadlocks"] == 1, lock)
    check("aep.flip.state3_nonterminal_to_terminal",
          g[3]["terminal"] is False and l[3]["terminal"] is True)
    check("aep.deadlock.same_state_still_reachable",
          l[3]["reachable"] is True and l[3]["witness_depth"] == 6, l[3])

    # DEAD STATE: an impossible entry condition makes the state unreachable
    check("aep.flip.state3_reachable_to_dead",
          g[3]["reachable"] is True and d[3]["reachable"] is False)
    check("aep.dead_state.five_dead_encodings",
          dead["num_dead_encodings"] == 5, dead)
    # ... and the tool derives the CONSEQUENCE on its own: with FIN
    # unreachable, WAITD can never be left either.  Nothing in the detector
    # knows that; only the engine can find it.
    check("aep.dead_state.cascading_deadlock_found",
          d[2]["terminal"] is True and g[2]["terminal"] is False, d[2])

    # NEGATIVE CONTROL: an accumulator is a register but not control state.
    # A detector that flagged every flip-flop would report the 256 "dead
    # encodings" of this 8-bit register; the real one reports nothing.
    datapath = run_aep("aep_datapath.sv", rst)
    check("aep.datapath.no_state_registers",
          datapath["num_state_registers"] == 0 and
          datapath["findings"] == [], datapath)

    # HONESTY: without a reset the initial state is free, so every encoding is
    # trivially reachable at depth 1 -- the report says the analysis was
    # unconstrained instead of quietly reporting a clean design
    check("aep.unconstrained.disclosed",
          unconstrained["initial_state_constrained"] is False and
          good["initial_state_constrained"] is True, unconstrained)
    check("aep.unconstrained.everything_looks_reachable",
          unconstrained["num_dead_encodings"] == 0 and
          all(s["witness_depth"] == 1 for s in unconstrained["states"]),
          unconstrained["num_dead_encodings"])


# ---------------------------------------------------------------------------
# V28 -- Formal connectivity checking (CC)
# ---------------------------------------------------------------------------
def run_conn(design, connmap="conn_map.json"):
    cmd = [sys.executable, TOOL, "conn", design, "--top", "soc_top",
           "--conn", connmap, "--depth", str(DEPTH)]
    proc = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  ! conn did not emit JSON for {design}:")
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        raise


def test_conn():
    print("[V28] Formal connectivity checking")
    good = run_conn("conn_soc_good.sv")
    bug = run_conn("conn_soc_bug.sv")
    lat0 = run_conn("conn_soc_good.sv", "conn_map_lat0.json")
    g = {c["connection"]: c for c in good["connections"]}
    b = {c["connection"]: c for c in bug["connections"]}

    # every route in the map proves: two conditional mux routes, a direct
    # route, a tie-off, and a route that arrives a cycle late
    check("conn.good.all_connected", good["all_connected"] is True, good)
    check("conn.good.route_count",
          good["num_connections"] == 5 and good["num_proven"] == 5, good)

    # ISOLATION: the mis-route is localised to the CONDITION, not just the
    # destination -- the same destination under the other mode still proves
    check("conn.bug.exactly_the_misrouted_mode",
          bug["broken"] == ["mode1_pad1"], bug["broken"])
    check("conn.bug.same_dst_other_mode_still_proven",
          b["mode0_pad0"]["status"] == "PROVEN", b["mode0_pad0"])
    check("conn.bug.has_cex_depth",
          isinstance(b["mode1_pad1"]["cex_depth"], int), b["mode1_pad1"])
    check("conn.bug.unrelated_routes_unaffected",
          all(b[k]["status"] == "PROVEN"
              for k in ("direct_pad2", "tieoff", "retimed_scan")), bug)

    # the latency claim is load-bearing: asserting the SAME registered path is
    # combinational falsifies it, so `latency` is really modelled rather than
    # being decoration on a comparison that would pass either way
    check("conn.latency_is_load_bearing",
          g["retimed_scan"]["status"] == "PROVEN" and
          lat0["connections"][0]["status"] == "FALSIFIED", lat0)


def main():
    test_fpv()
    test_unr()
    test_vacuity()
    test_sec()
    test_frv()
    test_aip()
    test_aep()
    test_conn()
    print()
    print(f"formalapps gates: {len(_passes)} passed, {len(_fails)} failed")
    if _fails:
        print("FAILED:", ", ".join(_fails))
        return 1
    print("ALL FORMALAPPS GATES PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
