// The same controller with a contradictory entry condition on FIN, so FIN can
// never be entered at all: the state and everything it drives is dead logic,
// and the FIN arm of the case is unreachable code.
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
                IDLE:    if (go)             state <= RUN;
                RUN:                         state <= WAITD;
                WAITD:   if (done && !done)  state <= FIN;
                FIN:                         state <= IDLE;
                default:                     state <= IDLE;
            endcase

    assign busy = (state != IDLE);
endmodule
