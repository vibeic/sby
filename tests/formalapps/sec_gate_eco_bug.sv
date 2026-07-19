// SEC implementation with a realistic ECO bug: the enable was dropped from
// the state update, so the sequencer free-runs.  Behaviour is identical for
// as long as `en` stays high and diverges the first cycle it is low -- the
// kind of bug a directed test with en tied high never sees.
module seq_gate (
    input  wire       clk,
    input  wire       rst,
    input  wire       en,
    output wire [3:0] out
);
    reg [3:0] state;

    always @(posedge clk)
        if (rst)
            state <= 4'b0001;
        else
            state <= {state[2:0], state[3]};

    assign out = state;
endmodule
