// mod-7: values 0..6.  bin@6 now REACHABLE -> must NOT be excluded.
module bins(input clk, output reg [2:0] v);
  initial v = 0;
  always @(posedge clk) v <= (v == 3'd6) ? 3'd0 : v + 3'd1;
  always @(posedge clk) cov_v2: cover (v == 3'd2);   // reachable
  always @(posedge clk) cov_v6: cover (v == 3'd6);   // now reachable
endmodule
