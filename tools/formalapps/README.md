# formalapps — formal-verification apps on the sby core engine

`formalapps` layers the reusable *formal applications* that commercial formal
tools ship (JasperGold / VC Formal / Questa Formal) on top of the sby core
engine, wiring capabilities that stock sby only exposes as raw engine modes.

All four apps reduce to a single honest engine primitive that needs **no
external SMT solver** — it runs on the owned `abc` PDR/BMC engine:

```
reach(cond)  ==  falsify  assert(!cond)
    cex @ frame N   =>  cond is REACHABLE at depth N   (witness)
    unbounded PASS  =>  cond is provably UNREACHABLE
```

Because the verdict is the raw engine result, a genuinely-reachable point
yields a counterexample and a genuinely-unreachable point yields a proof — the
driver cannot fabricate either.

## Apps

| mode      | app                                     | commercial analogue                         |
|-----------|-----------------------------------------|---------------------------------------------|
| `fpv`     | Multi-property FPV: prove every labeled `assert` **in isolation**, emit a per-property PASS / FAIL(+cex depth) matrix | JasperGold FPV proof mgmt · VC Formal |
| `cover`   | Formal cover / reachability: each `cover` point reachable (with witness depth) or provably unreachable | JasperGold cover · VC Formal FTA |
| `unr`     | Formal-coverage / unreachability (FCA/UNR): report each provably-unreachable bin as a **signed coverage exclusion** | VC Formal FCA · JasperGold UNR · Questa CoverCheck |
| `vacuity` | Vacuity / dead-antecedent: for each `A \|-> B` prove whether the antecedent `A` is reachable at all; an unreachable antecedent means the property passes only vacuously | JasperGold vacuity · VC Formal |

## Input contract

Properties are **inline labeled SVA** in the RTL:

```verilog
p_range : assert (state <= LAST);        // immediate, inside always
p_hs    : assert property (req |-> ack); // concurrent
cov_full: cover  (fifo_count == DEPTH);
a_stable: assume (!reset |=> $stable(cfg));
```

This is exactly the form the plugin's spec→SVA and auto-extracted-property
generators emit, and it keeps internal signals in scope (yosys has no verific
`bind`).  `assume` constraints are always preserved when a property is
isolated; every other property is replaced by an inert `assert(1'b1)` so the
design still elaborates and only the property under test can fail.

## Usage

```
formalapps fpv     design.sv ...  --top TOP [--depth N] [--engine "abc pdr"]
formalapps cover   design.sv ...  --top TOP
formalapps unr     design.sv ...  --top TOP
formalapps vacuity design.sv ...  --top TOP  [--json report.json]
```

Exit status is CI-friendly: `fpv` returns non-zero if any property is not
proved; `vacuity` returns non-zero if any property is vacuous.

## Gate

`tests/formalapps/` proves each app FAIL→PASS on a buggy/fixed design pair with
exact, reproducible verdicts and witness depths:

```
make -C tests/formalapps test
```
