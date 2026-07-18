// The same crossing done correctly: a two-stage synchroniser in the
// destination domain, nothing combinational in the path.  A CDC checker that
// flags this is as useless as one that flags nothing.
module cdc_sync2 (
    input  clk_a,
    input  clk_b,
    input  d,
    output q_out
);
    reg a, s1, s2;
    always @(posedge clk_a) a  <= d;
    always @(posedge clk_b) s1 <= a;
    always @(posedge clk_b) s2 <= s1;
    assign q_out = s2;
endmodule
