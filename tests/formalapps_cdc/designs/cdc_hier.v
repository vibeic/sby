// The unsynchronised crossing wrapped in hierarchy, so the roll-up has an
// instance path to attribute the violation to.
module cdc_src_blk (input clk, input d, output reg q);
    always @(posedge clk) q <= d;
endmodule

module cdc_dst_blk (input clk, input d, output reg q);
    always @(posedge clk) q <= d;
endmodule

module cdc_hier (
    input  clk_a,
    input  clk_b,
    input  d,
    output q_out
);
    wire m;
    cdc_src_blk u_src (.clk(clk_a), .d(d), .q(m));
    cdc_dst_blk u_dst (.clk(clk_b), .d(m), .q(q_out));
endmodule
