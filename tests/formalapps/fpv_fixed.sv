// FIXED: correct mod-5 phase counter -> invariant holds.
module phasectr(input clk, output reg [2:0] phase);
  initial phase = 0;
  always @(posedge clk) phase <= (phase == 3'd4) ? 3'd0 : phase + 3'd1;
  always @(posedge clk) p_within: assert (phase <= 3'd4);   // intended invariant
  always @(posedge clk) p_lt8:    assert (phase <= 3'd7);   // always-true control
endmodule
