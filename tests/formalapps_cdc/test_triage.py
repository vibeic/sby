"""V46 automated trace triage: unfakeable failing-property -> RTL line + cycle."""
from conftest import design
from formalapps import triage as tr


def test_bug_is_triaged_to_rtl_line_and_cycle():
    r = tr.triage([design("cnt_overflow.v")], "cnt_overflow", cycles=20)
    assert r["clean"] is False
    assert r["num_failing_asserts"] == 1
    f = r["failures"][0]
    # the failing assertion is on line 6 of the source
    assert f["src_line"] == 6
    assert f["src_file"].endswith("cnt_overflow.v")
    # deterministic first-failing clock cycle (registered CHECK deasserts at 8)
    assert f["first_fail_cycle"] == 8
    # the counterexample slice records the offending signal value
    assert f["trace_slice"]["count"] == 8
    # the minimal window shows the count ramping past 6
    counts = [w["signals"]["count"] for w in f["window"]]
    assert max(counts) >= 7


def test_fixed_is_clean():
    r = tr.triage([design("cnt_wrap.v")], "cnt_wrap", cycles=20)
    assert r["clean"] is True
    assert r["failures"] == []


def test_cli_exit_codes():
    assert tr.main([design("cnt_overflow.v"), "--top", "cnt_overflow",
                    "--cycles", "20"]) == 1
    assert tr.main([design("cnt_wrap.v"), "--top", "cnt_wrap",
                    "--cycles", "20"]) == 0
