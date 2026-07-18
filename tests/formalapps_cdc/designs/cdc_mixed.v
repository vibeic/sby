// One source flop that reaches the destination domain BOTH ways: directly into
// a clean synchroniser, and through combinational logic into another.  Only
// the second crossing is glitch-prone; a checker that classified by the
// source's whole fan-out cone would wrongly flag both.
module cdc_mixed (
    input  clk_a,
    input  clk_b,
    input  d,
    input  g,
    output q_direct,
    output q_gated
);
    reg a, ga;
    reg s1, s2, t1, t2;
    always @(posedge clk_a) a  <= d;
    always @(posedge clk_a) ga <= g;
    wire gated = a & ga;

    always @(posedge clk_b) s1 <= a;        // direct   -> clean
    always @(posedge clk_b) s2 <= s1;
    always @(posedge clk_b) t1 <= gated;    // through logic -> glitch-prone
    always @(posedge clk_b) t2 <= t1;
    assign q_direct = s2;
    assign q_gated  = t2;
endmodule
