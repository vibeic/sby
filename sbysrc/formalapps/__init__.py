# SymbiYosys formal-application add-ons (vibeic fork).
#
# Reusable formal-verification "apps" on top of the sby core engine, wiring
# capabilities the plugin/spec layers need but that stock sby only exposes as
# raw modes:
#
#   fpv      Multi-property FPV: prove every labeled assert *in isolation* and
#            emit a per-property PASS/FAIL(+cex depth) status matrix + proof
#            summary (commercial: JasperGold FPV proof mgmt / VC Formal).
#
#   cover    Formal cover / reachability: prove each labeled cover point either
#            reachable (with the exact witness depth) or provably UNREACHABLE
#            (unbounded safety proof of its negation).  (commercial: JasperGold
#            cover / VC Formal FTA.)
#
#   unr      Formal-coverage / unreachability (FCA/UNR): the same reachability
#            analysis, reported as *signed coverage exclusions* -- each cover
#            bin proven unreachable becomes an exclusion that can be dropped
#            from coverage closure.  (commercial: VC Formal FCA / JasperGold
#            UNR / Questa CoverCheck.)
#
#   vacuity  Vacuity / dead-antecedent detection: for each implication assert
#            (A |-> B / A |=> B) prove whether the antecedent A is reachable at
#            all.  An unreachable antecedent means the assert passes only
#            vacuously -- false confidence.  (commercial: JasperGold vacuity /
#            VC Formal.)
#
#   sec      Sequential equivalence: prove two designs equivalent over their
#            whole interface -- different state encoding, pre-vs-post ECO,
#            retiming, clock gating, and with --latency a different pipeline
#            depth.  (commercial: JasperGold SEC / VC Formal SEQ / Questa
#            SLEC / OneSpin EC.)
#
#   frv      Formal register verification: prove a register map's RW/RO/W1C/
#            W1S/RC field semantics, reset values and address decode against
#            the DUT's own bus.  (commercial: VC Formal FRV / JasperGold CSR.)
#
#   aep      Auto-extracted structural properties: find the control state with
#            NO spec input, then classify every encoding reachable or dead, and
#            every reachable one as a sink or not.  (commercial: VC Formal AEP
#            / JasperGold Superlint / AutoProve.)
#
#   conn     Formal connectivity: prove a connectivity map's pin-to-pin routes,
#            each under its own condition and fixed latency.  (commercial: VC
#            Formal CC / JasperGold Connectivity.)
#
#   aip      Assertion IP: a reusable protocol property library bound to the
#            DUT by interface detection, with the other side's obligations
#            assumed, the DUT's asserted, and cover points that keep the
#            assumptions from silently making the checks vacuous.
#            (commercial: VC Formal AIP / JasperGold AIP / Questa QVIP.)
#
# The property-level apps reduce to one honest engine primitive that works with
# the owned abc PDR/BMC engine (no external SMT solver required):
#
#     reach(cond)  ==  falsify  assert(!cond)
#         cex @ frame N  =>  cond REACHABLE at depth N  (witness)
#         unbounded PASS =>  cond provably UNREACHABLE
#
# so a genuinely-reachable point yields a counterexample and a genuinely-
# unreachable point yields a proof -- the verdict is the raw engine result and
# cannot be faked by the driver.
#
# The structural / netlist-level apps (their own modules, driving the stock
# `yosys` binary directly -- coarse RTLIL for structural analysis, the built-in
# `sat` engine for proofs, so no external SMT solver is required):
#
#   rdc        V39 : reset-domain-crossing structural detector
#   cdc        V40 : clock-domain-crossing glitch / reconvergence /
#                    combinational CDC + hierarchical roll-up + waivers
#   cdc_formal V38 : functional CDC -- prove the multi-bit coherency and
#                    req/ack handoff contracts a structural check cannot see
#   safety     V49 : fault-injection / safety-mechanism proof (stuck-at)
#   mutation   V50 : mutation coverage (bakes yosys `mutate`)
#   triage     V46 : automated formal-trace triage -> structured JSON
#
# Shared primitives live in netlist.py (RTLIL loading, flip-flop / clock /
# reset classification, combinational fan-out), props.py (property parsing and
# rewriting), hdl.py (port interfaces, declarations, statement injection) and
# runner.py (sby invocation).  Keeping every app in this one package is what
# lets them share those primitives -- V38/V40 need netlist.py's comb-fanout
# walk, and the property apps and cdc_formal share hdl.py's `_decl`.
#
# The CLI entry point is cli.py (`tools/formalapps/formalapps.py` is a thin
# shim onto it).  Every app above is reachable through that ONE front door as
# `formalapps <mode> ...`; the structural modules additionally keep their own
# `main()` / `python3 -m formalapps.<app>` entry point, and cli.py dispatches
# to exactly that main() rather than re-declaring their options, so an app has
# a single definition of its command line no matter which door it is entered
# through.
