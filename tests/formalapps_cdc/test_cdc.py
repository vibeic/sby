"""V40 CDC structural analysis: both directions + exact counts + waivers.

A CDC checker that flags every crossing is exactly as useless as one that
flags nothing, so every fault case below is paired with a clean design that
MUST come back with zero violations.
"""
import json
import os

from conftest import design
from formalapps import cdc

WAIVERS = os.path.join(os.path.dirname(__file__), "waivers")


def _report(name, top=None, waivers=None):
    nl, crossings, reconv, stale = cdc.analyze(
        [design(name + ".v")], top=top or name, waivers=waivers)
    return cdc.build_report(nl, crossings, reconv, stale)


def test_unsynchronized_crossing_is_flagged():
    r = _report("cdc_unsync")
    assert r["num_crossings"] == 1
    assert r["num_unsynchronized"] == 1
    assert r["num_violations"] == 1
    c = r["crossings"][0]
    assert c["src_clock"] == "clk_a" and c["dst_clock"] == "clk_b"
    assert c["sync_depth"] == 1
    assert c["issues"] == ["UNSYNCHRONIZED"]


def test_two_stage_synchronizer_is_clean():
    # THE OTHER DIRECTION: a correct 2-FF synchroniser is still a crossing,
    # and it must produce zero violations.
    r = _report("cdc_sync2")
    assert r["num_crossings"] == 1
    assert r["crossings"][0]["sync_depth"] == 2
    assert r["crossings"][0]["issues"] == []
    assert r["num_violations"] == 0


def test_combinational_cdc_is_flagged_despite_correct_synchronizer():
    # The synchroniser is textbook-correct (depth 2), but the value it samples
    # is combinational -- glitch detection has to be orthogonal to sync depth.
    r = _report("cdc_comb")
    assert r["num_crossings"] == 2
    assert r["num_unsynchronized"] == 0
    assert r["num_glitch_prone"] == 2
    assert r["num_violations"] == 2
    for c in r["crossings"]:
        assert c["sync_depth"] == 2
        assert c["issues"] == ["GLITCH_PRONE"]
        assert c["comb_in_path"]


def test_reconvergence_is_flagged_despite_correct_synchronizers():
    # Both bits are properly synchronised -- no unsync, no glitch -- and the
    # finding is that they resolve independently and then recombine.
    r = _report("cdc_reconv")
    assert r["num_crossings"] == 2
    assert r["num_unsynchronized"] == 0
    assert r["num_glitch_prone"] == 0
    assert r["num_reconvergence"] == 1
    assert r["num_violations"] == 1
    f = r["reconvergences"][0]
    assert {f["sync_a_src"], f["sync_b_src"]} == {"a0", "a1"}
    assert f["shared_logic"]


def test_single_synchronized_bit_has_no_reconvergence():
    # ... and one synchronised bit alone must NOT be called reconvergent.
    assert _report("cdc_sync2")["num_reconvergence"] == 0


def test_classification_is_per_path_not_per_source():
    # One source flop reaching the destination domain BOTH directly and
    # through logic: only the second crossing is glitch-prone.  Classifying by
    # the source's whole fan-out cone would wrongly flag both.
    r = _report("cdc_mixed")
    assert r["num_crossings"] == 3
    assert r["num_glitch_prone"] == 2
    clean = [c for c in r["crossings"] if not c["issues"]]
    assert len(clean) == 1
    assert clean[0]["src_ff_q"] == "a" and clean[0]["comb_in_path"] == []
    # the SAME source flop is glitch-prone into the other destination
    gated = [c for c in r["crossings"]
             if c["src_ff_q"] == "a" and c["issues"]]
    assert len(gated) == 1 and gated[0]["issues"] == ["GLITCH_PRONE"]


def test_hierarchical_rollup_attributes_the_instance():
    r = _report("cdc_hier")
    assert r["num_violations"] == 1
    assert r["by_instance"] == {"u_dst": 1}


def test_waiver_suppresses_and_records_the_reason():
    with open(os.path.join(WAIVERS, "cdc_unsync_waived.json")) as f:
        waivers = json.load(f)["waivers"]
    r = _report("cdc_unsync", waivers=waivers)
    assert r["num_violations"] == 0
    assert r["num_waived"] == 1
    assert r["crossings"][0]["status"] == "WAIVED"
    assert "quasi-static" in r["crossings"][0]["waiver_reason"]
    assert r["stale_waivers"] == []


def test_stale_waiver_is_reported_not_silently_ignored():
    # A waiver file that no longer matches anything must not read as clean:
    # the violation stays, and the dead waiver is named.
    with open(os.path.join(WAIVERS, "cdc_stale.json")) as f:
        waivers = json.load(f)["waivers"]
    r = _report("cdc_unsync", waivers=waivers)
    assert r["num_violations"] == 1
    assert r["num_waived"] == 0
    assert len(r["stale_waivers"]) == 1


def test_cli_exit_codes():
    assert cdc.main([design("cdc_unsync.v"), "--top", "cdc_unsync"]) == 1
    assert cdc.main([design("cdc_sync2.v"), "--top", "cdc_sync2"]) == 0
    assert cdc.main([design("cdc_reconv.v"), "--top", "cdc_reconv"]) == 1
