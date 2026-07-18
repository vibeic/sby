// CDC BUG: a clk_a flop feeds a clk_b flop directly.  One flop is not a
// synchroniser -- its output can still be metastable where it is used.
module cdc_unsync (
    input  clk_a,
    input  clk_b,
    input  d,
    output q_out
);
    reg a, b;
    always @(posedge clk_a) a <= d;
    always @(posedge clk_b) b <= a;      // <-- 1-stage: UNSYNCHRONIZED
    assign q_out = b;
endmodule
