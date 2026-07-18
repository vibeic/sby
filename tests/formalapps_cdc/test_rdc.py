"""V39 reset-domain-crossing detector: unfakeable FAIL->PASS + exact count."""
from conftest import design
from formalapps import rdc


def _n(sources, top):
    _, crossings = rdc.analyze(sources, top=top)
    return crossings


def test_bug_reports_one_crossing():
    c = _n([design("rdc_bug.v")], "rdc_bug")
    assert len(c) == 1
    x = c[0]
    assert x["src_reset"] == "rst_a"
    assert x["dst_reset"] == "rst_b"
    assert x["dst_port"] == "D"


def test_fixed_is_clean():
    # same design collapsed onto a single reset domain -> 0 crossings.
    assert _n([design("rdc_fixed.v")], "rdc_fixed") == []


def test_multi_reports_exact_count():
    # two independent crossings a->x and p->y; the count must be exactly 2,
    # proving the detector counts real structure, not a boolean.
    c = _n([design("rdc_multi.v")], "rdc_multi")
    assert len(c) == 2
    dirs = sorted((x["src_reset"], x["dst_reset"]) for x in c)
    assert dirs == [("rst_a", "rst_b"), ("rst_b", "rst_a")]


def test_cli_exit_codes():
    assert rdc.main([design("rdc_bug.v"), "--top", "rdc_bug"]) == 1
    assert rdc.main([design("rdc_fixed.v"), "--top", "rdc_fixed"]) == 0
