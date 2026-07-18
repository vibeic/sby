// The same controller, except FIN never returns to IDLE.  FIN is still
// reachable, but once entered the design can only leave it through reset --
// a deadlock no assertion in the RTL mentions.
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
                FIN:               state <= FIN;
                default:           state <= IDLE;
            endcase

    assign busy = (state != IDLE);
endmodule
