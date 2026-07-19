// A healthy four-state controller in a 3-bit state register.  Every named
// state is reachable and every one of them can be left again; the four unused
// encodings 4..7 are dead logic, which is a finding in its own right (a signed
// coverage exclusion) rather than a bug.
module ctrl (
    input  wire clk,
    input  wire rst,
    input  wire go,
    input  wire done,
    output wire busy
);
    localparam [2:0] IDLE = 3'd0, RUN = 3'd1, WAITD = 3'd2, FIN = 3'd3;

    reg [2:0] state;

    always @(posedge clk)
        if (rst)
            state <= IDLE;
        else
            case (state)
                IDLE:    if (go)   state <= RUN;
                RUN:               state <= WAITD;
                WAITD:   if (done) state <= FIN;
                FIN:               state <= IDLE;
                default:           state <= IDLE;
            endcase

    assign busy = (state != IDLE);
endmodule
