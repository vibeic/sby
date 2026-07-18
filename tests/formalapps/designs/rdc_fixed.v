// FIX for rdc_bug: both flops share a single async-reset domain (rst).  There
// is now no reset-domain crossing on the a->b path -> 0 crossings.
module rdc_fixed (
    input  clk,
    input  rst,
    input  d,
    output q_out
);
    reg a, b;
    always @(posedge clk or posedge rst)
        if (rst) a <= 1'b0; else a <= d;
    always @(posedge clk or posedge rst)
        if (rst) b <= 1'b0; else b <= a;
    assign q_out = b;
endmodule
