// SEC implementation: the SAME sequencer re-encoded one-hot (4 state bits
// instead of a 3-bit binary counter) and with the output taken straight off
// the state register.  Structurally different, sequentially equivalent -- the
// case a bit-level combinational equivalence checker cannot handle.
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
        else if (en)
            state <= {state[2:0], state[3]};

    assign out = state;
endmodule
