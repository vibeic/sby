"""V49 fault-injection safety-mechanism proof: unfakeable PROVEN/UNDETECTED."""
from conftest import design
from formalapps import safety

PAR = design("parity_code.v")
SEC = design("secded_code.v")
STK = design("stuck_code.v")


def test_disconnected_mechanism_misses_single_fault():
    # BUG: err tied to 0 -> a single-bit fault is undetected (concrete cex).
    r = safety.prove([STK], 4, 5, weight=1)
    assert r["verdict"] == "UNDETECTED"
    assert len(r["faulted_bits"]) == 1


def test_parity_detects_all_single_faults():
    # FIX: real parity mechanism -> every single-bit fault flagged (proven).
    r = safety.prove([PAR], 4, 5, weight=1)
    assert r["verdict"] == "PROVEN"


def test_parity_misses_a_double_fault():
    # Coverage grading: single parity provably misses some 2-bit fault; the
    # tool returns the exact undetected 2-bit vector.
    r = safety.prove([PAR], 4, 5, weight=2)
    assert r["verdict"] == "UNDETECTED"
    assert len(r["faulted_bits"]) == 2


def test_secded_detects_all_double_faults():
    # Upgrade parity -> SECDED (distance 4): all 1- and 2-bit faults detected.
    assert safety.prove([SEC], 4, 8, weight=1)["verdict"] == "PROVEN"
    assert safety.prove([SEC], 4, 8, weight=2)["verdict"] == "PROVEN"


def test_cli_exit_codes():
    assert safety.main([PAR, "--data-width", "4", "--code-width", "5",
                        "--weight", "1"]) == 0
    assert safety.main([PAR, "--data-width", "4", "--code-width", "5",
                        "--weight", "2"]) == 1
