// Reset-domain-crossing BUG: flop `a` is asynchronously reset by rst_a, its
// output feeds flop `b` which is asynchronously reset by a DIFFERENT reset
// rst_b.  When rst_a asserts, `a` changes asynchronously to the rst_b domain
// and `b` can capture it metastably -> 1 reset-domain crossing.
module rdc_bug (
    input  clk,
    input  rst_a,
    input  rst_b,
    input  d,
    output q_out
);
    reg a, b;
    always @(posedge clk or posedge rst_a)
        if (rst_a) a <= 1'b0; else a <= d;
    always @(posedge clk or posedge rst_b)
        if (rst_b) b <= 1'b0; else b <= a;   // <-- crossing
    assign q_out = b;
endmodule
