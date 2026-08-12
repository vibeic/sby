# formalapps — formal-verification apps on the sby core engine

`formalapps` layers the reusable *formal applications* that commercial formal
tools ship (JasperGold / VC Formal / Questa Formal) on top of the sby core
engine, wiring capabilities that stock sby only exposes as raw engine modes.

The property-level apps reduce to a single honest engine primitive that needs
**no external SMT solver** — it runs on the owned `abc` PDR/BMC engine:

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
| `sec`     | Sequential equivalence: prove two designs equivalent over their whole interface — different state encoding, pre-vs-post ECO, retiming, clock gating, and (with `--latency`) different pipeline depth | JasperGold SEC · VC Formal SEQ · Questa SLEC · OneSpin EC |
| `frv`     | Formal register verification: prove a register map's RW/RO/W1C/W1S/RC field semantics, reset values and address decode against the DUT's own bus | VC Formal FRV · JasperGold CSR |
| `aep`     | Auto-extracted structural properties: find the control state with no spec input, then classify every encoding reachable / dead and every reachable one as a sink or not | VC Formal AEP · JasperGold Superlint/AutoProve |
| `conn`    | Formal connectivity: prove a connectivity map's pin-to-pin routes, each under its own condition and latency | VC Formal CC · JasperGold Connectivity |
| `aip`     | Assertion IP: a reusable protocol property library bound to the DUT by interface detection, with the other side's obligations assumed and the DUT's asserted | VC Formal AIP · JasperGold AIP · Questa QVIP |

The structural / netlist-level apps drive the stock `yosys` binary directly —
coarse RTLIL for structural analysis, the built-in `sat` engine for proofs, so
again no external SMT solver.  Each owns its own option set, so
`formalapps <mode>` hands the rest of the command line straight to that app and
`formalapps <mode> --help` prints the app's own help:

| mode         | app                                                                     |
|--------------|-------------------------------------------------------------------------|
| `rdc`        | Reset-domain crossings: a flop async-reset by `R_src` captured, through combinational logic only, by a flop in a *different* async-reset domain (V39) |
| `cdc`        | Clock-domain crossings classified `UNSYNCHRONIZED` / `GLITCH_PRONE` / `RECONVERGENCE` / `OK`, with per-instance roll-up and glob waivers — a waiver matching nothing is reported `STALE`, never silently dropped (V40) |
| `cdc_formal` | Functional CDC: *prove* the multi-bit coherency (`--gray`) and req/ack/data handshake (`--req/--ack/--data`) contracts a structural check cannot see; verdicts are `VIOLATED` / `BOUNDED_OK` / `PROVEN` (V38) |
| `safety`     | Fault-injection / safety-mechanism verification: prove a checker flags every weight-`w` fault injected into its encoder's codeword, or decode the exact fault vector that slips through (V49) |
| `mutation`   | Mutation coverage: mutate the DUT with yosys `mutate` and grade an assertion suite against an oracle suite that defines which mutations are real bugs (V50) |
| `triage`     | Automated formal/sim trace triage: which assertion fired, its RTL source span, the first failing cycle and the counterexample signal slice, as structured JSON (V46) |

### `conn` — formal connectivity checking

At SoC scale most "wiring" is not a wire: a pin reaches a core through muxes,
retiming registers and mode logic, and *"is pad 3 actually connected to the
core input in test mode"* stops being answerable by reading the netlist.  A
connectivity map states the intent and each entry becomes one labeled,
independently-provable obligation.

```
formalapps conn soc.v --top soc_top --conn conn_map.json
```

```json
{"clk": "clk", "connections": [
  {"name":"mode1_pad1","dst":"core_a","src":"pad_in[1]","when":"sel == 2'd1"},
  {"name":"retimed","dst":"scan_q","src":"scan_d","latency":1}
]}
```

`when` scopes the obligation to a mode, so the same destination can carry a
different route per mode and a mis-route is localised to the *condition*.
`latency N` registers the source N times and compares against the delayed copy,
masked until the delay chain has flushed — comparing an unflushed pipeline
would be a false counterexample, not a broken route.

### `aep` — auto-extracted structural properties

Properties that are always worth proving and need **no spec input at all**.
The tool walks the elaborated design, finds candidate control-state registers
— a named net that is the Q of a flip-flop *and* is decoded (compared for
equality, or used as a mux/case selector) — and asks the engine two questions
about every encoding:

| question                        | a "yes" means                                            |
|---------------------------------|----------------------------------------------------------|
| is this encoding reachable?     | no → dead logic, and a signed coverage exclusion (`unr`)  |
| can the design ever leave it?   | no → a sink the design cannot escape except through reset |

```
formalapps aep dut.v --top DUT [--clk clk] --rst rst [--rst-active-low] \
                     [--max-state-bits 5]
```

`--rst` matters: without a reset the initial state is unconstrained, so every
encoding is trivially reachable at depth 1 and nothing is ever a sink.  Rather
than reporting that as a clean design, the report carries
`initial_state_constrained: false`.  With `--rst`, a reset pulse is *assumed*
(the design keeps its own reset port) for the first cycles and reset is free
again afterwards, which is the real operating condition.

yosys' own `fsm_detect` is **not** usable for this: it answers "would recoding
this register pay off", not "is this the control state", and declines
registers that carry an initialization value — which is most reset-less formal
RTL.  The candidate detector here is structural and independent of it.

The detector only decides *what* to ask about; every finding is the engine's,
so a false candidate costs a few proofs and never a false finding.

### `aip` — assertion IP for standard interfaces

A protocol has two sides, and checking one side is only meaningful if the other
side is **constrained** — otherwise the free environment violates the protocol
first and every check fails spuriously.  So each role in the library carries
three property sets:

| set      | meaning                                                    |
|----------|------------------------------------------------------------|
| `assume` | what the *other* side must do — the environment constraint |
| `assert` | what the DUT must do — the actual check                    |
| `cover`  | a scenario that must stay REACHABLE under those assumptions |

The cover set is what keeps the assume set honest: an over-constrained
environment makes every assert pass vacuously, and shows up immediately as an
unreachable cover point (`vacuous: true`, and the run is not compliant).

```
formalapps aip dut.v --top DUT --protocol apb --role completer \
                     [--clk clk] [--max-wait 16] [--map map.json]
```

Signals bind by case-insensitive suffix, so decorated names (`s_apb_psel`,
`m_axis_tvalid`, `PSEL_i`) bind with no map at all.  An **ambiguous** match is
an error rather than a guess; `--map {"valid": "in_valid"}` resolves it.

| protocol       | role        | checks                                                                  |
|----------------|-------------|-------------------------------------------------------------------------|
| `apb`          | `completer` | PSLVERR only in the last cycle of a transfer; response within the wait-state budget — under four assumed requester obligations (PENABLE implies PSEL, setup→access, control stable until PREADY, PENABLE drops after PREADY) |
| `valid_ready`  | `producer`  | valid never withdrawn before the handshake; payload stable while stalled — a sink has no obligations, so this role assumes nothing |

Adding a protocol is a data-only change to `PROTOCOLS`.

### `sec` — sequential equivalence

The two designs are read separately and their tops renamed, so gold and gate
may share a module name (the pre/post-ECO case).  They are then driven from one
set of free inputs, and each output pair is asserted equal at every reachable
cycle.  The interface comes from yosys' own elaboration, and every port that
cannot be paired by name + direction + width is listed in `unmatched_ports`
with `interface_complete: false` — a run that compared only part of the
interface can never read as a clean proof.

```
formalapps sec --gold ref.v --gate impl.v --gold-top REF --gate-top IMPL \
               [--latency N] [--reset rst --reset-cycles 2] [--bounded]
```

`--latency N` requires `gate(t) == gold(t-N)`, with the comparison masked until
the alignment pipeline and the reset pulse have flushed — this is how a design
that gained a pipeline stage is compared.  `--bounded` runs bmc instead of pdr
and reports `BOUNDED_EQUIVALENT`, never `EQUIVALENT`, so the weaker claim
cannot be misread as a proof.

### `frv` — formal register verification

The register map is the contract; the checker is a shadow model of it, and
every assertion compares the DUT's **bus-observable** read data against that
shadow — nothing is asserted about the model alone.  Two independently-provable
contracts are emitted per field: `reset` (the field reads back its reset value
on the first cycle after reset) and `value` (every read returns what the access
type says it should, which also proves address decode, since the shadow only
responds to that field's address).

```
formalapps frv csr.v --top csr --regmap regmap.json [--frv-reset-cycles 2]
```

```json
{
  "interface": {"clk":"clk","rst":"rst","addr":"addr","wdata":"wdata",
                "rdata":"rdata","write":"wr","read":"rd"},
  "registers": [
    {"name":"stat","address":1,"fields":[
      {"name":"err","lsb":0,"width":1,"access":"W1C","reset":0,
       "hw_set":"hw_err"}]}
  ]
}
```

Access types are `RW`, `RO`, `W1C`, `W1S`, `RC`.  A field hardware can also
drive declares `hw_set`, an expression over the DUT's inputs; update precedence
in the contract is **reset > hw_set > software effect**.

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

Every app is reached through the one front door, `formalapps <mode> ...`
(`python3 tools/formalapps/formalapps.py <mode> ...`):

```
formalapps fpv     design.sv ...  --top TOP [--depth N] [--engine "abc pdr"]
formalapps cover   design.sv ...  --top TOP
formalapps unr     design.sv ...  --top TOP
formalapps vacuity design.sv ...  --top TOP  [--json report.json]
formalapps frv     csr.sv        --top TOP  --regmap regmap.json
formalapps sec  --gold ref.v --gate impl.v --gold-top REF --gate-top IMPL
formalapps aip     dut.v         --top TOP  --protocol apb --role completer
formalapps aep     dut.v         --top TOP  --rst rst
formalapps conn    soc.v         --top TOP  --conn conn_map.json

formalapps rdc        dut.v ...  [--top TOP] [--emit-sva rdc.sva]
formalapps cdc        dut.v ...  [--top TOP] [--waivers waivers.json]
formalapps cdc_formal dut.v ...  --top TOP  --gray wptr_gray
formalapps cdc_formal dut.v ...  --top TOP  --req req --ack ack --data data
formalapps safety     enc.v chk.v --data-width 8 --code-width 4 [--weight 2]
formalapps mutation   --dut dut.v --tb suite.sv --oracle oracle.sv [--num 32]
formalapps triage     dut.v ...  --top TOP  [--clock clk] [--cycles 40]
```

The six structural apps keep their own option sets — `formalapps <mode> --help`
prints the app's own help, and the mode must come first on the command line
because everything after it belongs to that app.  They are also runnable
directly as `python3 -m formalapps.<mode>`; both doors reach the same `main()`,
so there is only ever one definition of an app's command line.

Exit status is CI-friendly: `fpv` and `frv` return non-zero if any property or
contract is not proved; `vacuity` returns non-zero if any property is vacuous;
`sec` returns non-zero unless the designs are equivalent; `aip` returns
non-zero unless the DUT is compliant *and* the checks are non-vacuous; `aep`
returns non-zero if it found anything; `conn` returns non-zero unless every
route in the map is proven; `rdc` returns non-zero if any reset-domain crossing
was found and `cdc` if any crossing is unwaived-violating; `cdc_formal` returns
non-zero if any contract is violated; `safety` returns non-zero unless the
mechanism is `PROVEN`; `triage` returns non-zero if the trace is not clean; and
`mutation` returns non-zero when `--min-score` is given and not met.

## Gate

`tests/formalapps/` proves each property-level app FAIL→PASS on a buggy/fixed
design pair with exact, reproducible verdicts and witness depths:

```
make -C tests/formalapps test
```

`tests/formalapps_cdc/` is the pytest suite for the structural apps — the same
FAIL→PASS discipline on exact crossing counts, mutation scores and fault
vectors — plus the two entry-point gates: every module with a `__main__` block
must actually start (`test_entry_points_are_invocable.py`) and every mode
`cli.py` declares must be dispatchable through the documented invocation, with
its own help, and no app module may exist that the CLI cannot reach
(`test_cli_dispatch.py`):

```
python3 -m pytest tests/formalapps_cdc
```
