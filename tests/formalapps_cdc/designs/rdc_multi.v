// Two independent reset-domain crossings, to prove the detector reports an
// EXACT count (not just a boolean): a(rst_a)->x(rst_b) and p(rst_b)->y(rst_a).
module rdc_multi (
    input  clk,
    input  rst_a,
    input  rst_b,
    input  d0,
    input  d1,
    output q0,
    output q1
);
    reg a, x, p, y;
    always @(posedge clk or posedge rst_a) if (rst_a) a <= 0; else a <= d0;
    always @(posedge clk or posedge rst_b) if (rst_b) x <= 0; else x <= a;   // crossing 1
    always @(posedge clk or posedge rst_b) if (rst_b) p <= 0; else p <= d1;
    always @(posedge clk or posedge rst_a) if (rst_a) y <= 0; else y <= p;   // crossing 2
    assign q0 = x;
    assign q1 = y;
endmodule
