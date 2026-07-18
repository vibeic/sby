// mod-5: values 0..4 only.  bin@6 provably UNREACHABLE (signed exclusion).
module bins(input clk, output reg [2:0] v);
  initial v = 0;
  always @(posedge clk) v <= (v == 3'd4) ? 3'd0 : v + 3'd1;
  always @(posedge clk) cov_v2: cover (v == 3'd2);   // reachable
  always @(posedge clk) cov_v6: cover (v == 3'd6);   // UNREACHABLE here
endmodule
