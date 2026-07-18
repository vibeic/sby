// A pure datapath: a register that is accumulated, never decoded.  It is not
// control state, and the detector must not treat it as such -- otherwise AEP
// would report the 2^8 "dead encodings" of every accumulator in a design.
module ctrl (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] a,
    output reg  [7:0] y
);
    always @(posedge clk)
        if (rst)
            y <= 8'd0;
        else
            y <= y + a;
endmodule
