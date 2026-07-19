# SymbiYosys formal-application add-ons (vibeic fork).
#
# These are self-contained, program-first formal applications that sit on top of
# the yosys engine that sby already ships with.  They are deliberately kept out
# of the core sby_mode_*.py machinery so they can evolve independently:
#
#   rdc     - V39 : reset-domain-crossing structural detector
#   cdc     - V40 : clock-domain-crossing glitch / reconvergence /
#                   combinational CDC + hierarchical roll-up + waivers
#   cdc_formal - V38 : functional CDC -- prove the multi-bit coherency and
#                   req/ack handoff contracts a structural check cannot see
#   safety  - V49 : fault-injection / safety-mechanism proof (stuck-at)
#   vacuity - V30 : vacuity / dead-assume (unreachable-antecedent) detector
#   triage  - V46 : automated formal-trace triage -> structured JSON
#
# Everything here drives the stock `yosys` binary (coarse RTLIL for structural
# analysis, the built-in `sat` engine for proofs) so no external SMT solver is
# required.
