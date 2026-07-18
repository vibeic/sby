// SEC reference: a 4-phase sequencer whose output is a function of the phase.
// State is encoded as a 3-bit binary counter.
module seq_gold (
    input  wire       clk,
    input  wire       rst,
    input  wire       en,
    output wire [3:0] out
);
    reg [2:0] phase;

    always @(posedge clk)
        if (rst)
            phase <= 3'd0;
        else if (en)
            phase <= (phase == 3'd3) ? 3'd0 : phase + 3'd1;

    assign out = (phase == 3'd0) ? 4'd1 :
                 (phase == 3'd1) ? 4'd2 :
                 (phase == 3'd2) ? 4'd4 : 4'd8;
endmodule
