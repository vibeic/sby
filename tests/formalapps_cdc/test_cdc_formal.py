"""V38 functional CDC: prove the contracts the structural pass cannot see.

The headline gate is the pair at the bottom: two designs whose STRUCTURAL CDC
verdicts are identical and clean, which the functional proof separates.
"""
from conftest import design
from formalapps import cdc, cdc_formal as cf

DEPTH = 20


def _gray(name, signal="ptr", clk="clk", depth=DEPTH):
    return cf.analyze_gray([design(name + ".v")], name, signal, clk, depth)


def _hs(name):
    res = cf.analyze_handshake([design(name + ".v")], name,
                               "req", "ack", "data", "clk", DEPTH)
    return {r["property"]: r for r in res}


def test_gray_pointer_is_proven_unbounded():
    r = _gray("cdcf_gray_ok")
    assert r["verdict"] == "PROVEN"
    assert r["unbounded"] is True


def test_binary_pointer_violates_multibit_coherency():
    # 0011 -> 0100 changes three bits at once
    r = _gray("cdcf_gray_bug")
    assert r["verdict"] == "VIOLATED"
    assert r["unbounded"] is False


def test_shallow_check_never_claims_a_proof():
    # HONESTY: the same broken design, checked too shallowly to reach the
    # violation, must come back BOUNDED_OK -- never PROVEN.
    assert _gray("cdcf_gray_bug", depth=1)["verdict"] == "BOUNDED_OK"
    assert _gray("cdcf_gray_bug", depth=2)["verdict"] == "BOUNDED_OK"
    # ... and deep enough, it finds it
    assert _gray("cdcf_gray_bug", depth=3)["verdict"] == "VIOLATED"


def test_correct_handshake_proves_both_contracts():
    r = _hs("cdcf_hs_ok")
    assert r["req_stable"]["verdict"] == "PROVEN"
    assert r["data_stable"]["verdict"] == "PROVEN"
    assert all(v["unbounded"] for v in r.values())


def test_broken_handshake_violates_both_contracts():
    # req is a one-cycle pulse that ignores ack, and the payload is reloaded
    # under an outstanding request
    r = _hs("cdcf_hs_bug")
    assert r["req_stable"]["verdict"] == "VIOLATED"
    assert r["data_stable"]["verdict"] == "VIOLATED"


def test_properties_are_proven_independently():
    # each contract gets its own harness and its own verdict, so the report
    # names WHICH contract broke rather than a single boolean
    rep = cf.build_report("cdcf_hs_bug",
                          cf.analyze_handshake([design("cdcf_hs_bug.v")],
                                               "cdcf_hs_bug", "req", "ack",
                                               "data", "clk", DEPTH))
    assert rep["num_properties"] == 2
    assert sorted(rep["violated"]) == ["data_stable", "req_stable"]
    assert rep["all_proven"] is False


def test_functional_check_finds_what_structural_cannot():
    # THE POINT OF V38.  Two async-FIFO pointer crossings, both with a perfect
    # two-stage synchroniser and nothing combinational in the path: the
    # STRUCTURAL verdicts are identical and clean.  Only the data contract
    # separates them -- binary pointer corrupts, gray pointer does not.
    verdicts = {}
    for name in ("cdcf_ptr_binary", "cdcf_ptr_gray"):
        nl, crossings, reconv, stale = cdc.analyze([design(name + ".v")],
                                                   top=name)
        structural = cdc.build_report(nl, crossings, reconv, stale)
        assert structural["num_crossings"] == 1
        assert structural["num_violations"] == 0
        assert crossings[0]["sync_depth"] == 2
        assert crossings[0]["comb_in_path"] == []
        verdicts[name] = _gray(name, clk="clk_a")["verdict"]

    assert verdicts["cdcf_ptr_binary"] == "VIOLATED"
    assert verdicts["cdcf_ptr_gray"] == "PROVEN"


def test_cli_exit_codes():
    assert cf.main([design("cdcf_gray_ok.v"), "--top", "cdcf_gray_ok",
                    "--gray", "ptr"]) == 0
    assert cf.main([design("cdcf_gray_bug.v"), "--top", "cdcf_gray_bug",
                    "--gray", "ptr"]) == 1
