// BUGGY: free-running 3-bit counter (missing the mod-5 wrap) -> phase reaches
// 5,6,7 and violates the [0,4] invariant.  p_lt8 still holds.
module phasectr(input clk, output reg [2:0] phase);
  initial phase = 0;
  always @(posedge clk) phase <= phase + 3'd1;              // BUG: no wrap
  always @(posedge clk) p_within: assert (phase <= 3'd4);   // now FALSIFIABLE
  always @(posedge clk) p_lt8:    assert (phase <= 3'd7);   // always-true control
endmodule
