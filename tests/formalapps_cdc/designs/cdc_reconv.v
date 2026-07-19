// RECONVERGENCE: two source bits cross the same boundary through two SEPARATE
// two-stage synchronisers, then recombine in clk_b logic.  Each synchroniser
// resolves independently, so the destination can observe a combination of the
// two source bits that never existed in the source domain.
module cdc_reconv (
    input  clk_a,
    input  clk_b,
    input  d0,
    input  d1,
    output q_out
);
    reg a0, a1;
    reg p1, p2, r1, r2;
    always @(posedge clk_a) a0 <= d0;
    always @(posedge clk_a) a1 <= d1;
    always @(posedge clk_b) p1 <= a0;
    always @(posedge clk_b) p2 <= p1;
    always @(posedge clk_b) r1 <= a1;
    always @(posedge clk_b) r2 <= r1;
    assign q_out = p2 & r2;              // <-- the two resolve independently
endmodule
