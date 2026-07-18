"""V50 mutation coverage: unfakeable weak(<1.0)->strong(1.0) mutation score."""
from conftest import design
from formalapps import mutation as mut

DUT = design("mut_dut.v")
STRONG = design("mut_tb_strong.v")
WEAK = design("mut_tb_weak.v")


def _grade(tb, oracle, n=24, seed=1):
    return mut.grade([DUT], [tb], [oracle], "tb", "dut", n=n, seed=seed)


def test_strong_suite_kills_every_real_bug():
    r = _grade(STRONG, STRONG)
    assert r["num_mutations"] > 0
    assert r["real_bugs"] == r["num_mutations"]     # XOR: no equivalent mutants
    assert r["escaped"] == 0
    assert r["mutation_score"] == 1.0


def test_weak_suite_lets_bit1_mutations_escape():
    r = _grade(WEAK, STRONG)
    assert r["real_bugs"] == r["num_mutations"]
    assert r["escaped"] > 0
    assert r["mutation_score"] < 1.0
    # every escape is caught by the oracle but missed by the weak suite
    for e in r["escapes"]:
        assert e["mode"] is not None and e["cell"] is not None


def test_min_score_cli_gate():
    # weak suite must FAIL a 100%-coverage gate; strong suite must PASS it.
    assert mut.main(["--dut", DUT, "--tb", WEAK, "--oracle", STRONG,
                     "--num", "24", "--seed", "1", "--min-score", "1.0"]) == 1
    assert mut.main(["--dut", DUT, "--tb", STRONG, "--oracle", STRONG,
                     "--num", "24", "--seed", "1", "--min-score", "1.0"]) == 0
