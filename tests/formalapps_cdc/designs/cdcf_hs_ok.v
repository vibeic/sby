// A correct req/ack payload handoff: once the request is raised it is held,
// and the payload is frozen, until the far domain acknowledges.
module cdcf_hs_ok (
    input        clk,
    input        start,
    input        ack,
    input  [7:0] din,
    output reg       req,
    output reg [7:0] data
);
    initial begin req = 1'b0; data = 8'd0; end
    always @(posedge clk) begin
        if (req) begin
            if (ack) req <= 1'b0;      // hold until acknowledged
        end else if (start) begin
            req  <= 1'b1;
            data <= din;               // payload latched only when idle
        end
    end
endmodule
