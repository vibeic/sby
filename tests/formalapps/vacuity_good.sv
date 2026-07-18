// FIXED: gate condition (phase==2) is reachable -> the implication is
// non-vacuous (genuinely exercised).
module gated(input clk, output reg [2:0] phase);
  initial phase = 0;
  always @(posedge clk) phase <= (phase == 3'd4) ? 3'd0 : phase + 3'd1;
  wire gate = (phase == 3'd2);   // live antecedent
  always @(posedge clk) v_gated: assert (gate |-> (phase != 3'd7));
endmodule
