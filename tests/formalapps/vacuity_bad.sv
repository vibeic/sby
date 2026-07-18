// OVER-CONSTRAINED: gate condition (phase==6) can never hold in a mod-5
// counter -> the implication passes only vacuously.
module gated(input clk, output reg [2:0] phase);
  initial phase = 0;
  always @(posedge clk) phase <= (phase == 3'd4) ? 3'd0 : phase + 3'd1;
  wire gate = (phase == 3'd6);   // dead antecedent
  always @(posedge clk) v_gated: assert (gate |-> (phase != 3'd7));
endmodule
