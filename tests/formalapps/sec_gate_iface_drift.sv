// SEC implementation that is equivalent on the port it shares with the
// reference but has grown an extra output the reference does not have.  A SEC
// flow that quietly compared only the intersection would report a clean
// "EQUIVALENT" here; the interface_complete flag exists so that partial
// coverage of the interface is disclosed instead.
module seq_gate (
    input  wire       clk,
    input  wire       rst,
    input  wire       en,
    output wire [3:0] out,
    output wire       parity
);
    reg [3:0] state;

    always @(posedge clk)
        if (rst)
            state <= 4'b0001;
        else if (en)
            state <= {state[2:0], state[3]};

    assign out    = state;
    assign parity = ^state;
endmodule
