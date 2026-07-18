// SEC implementation that is functionally identical to the reference but one
// pipeline stage deeper (the output is registered).  Equivalent only under
// latency alignment: gate(t) == gold(t-1).
module seq_gate (
    input  wire       clk,
    input  wire       rst,
    input  wire       en,
    output reg  [3:0] out
);
    reg [3:0] state;

    always @(posedge clk)
        if (rst) begin
            state <= 4'b0001;
            out   <= 4'b0001;
        end else begin
            if (en)
                state <= {state[2:0], state[3]};
            out <= state;
        end
endmodule
