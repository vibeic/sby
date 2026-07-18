// COMBINATIONAL CDC: the destination synchroniser is textbook-correct, but the
// value it samples is the AND of two source flops.  Those two flops do not
// change simultaneously, so the combinational output can glitch to a value the
// source domain never published -- and the synchroniser will happily latch it.
module cdc_comb (
    input  clk_a,
    input  clk_b,
    input  d0,
    input  d1,
    output q_out
);
    reg a0, a1, s1, s2;
    always @(posedge clk_a) a0 <= d0;
    always @(posedge clk_a) a1 <= d1;
    wire cross = a0 & a1;                // <-- combinational logic in the path
    always @(posedge clk_b) s1 <= cross;
    always @(posedge clk_b) s2 <= s1;
    assign q_out = s2;
endmodule
