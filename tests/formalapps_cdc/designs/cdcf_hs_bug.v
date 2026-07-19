// The same handoff with both classic faults: the request is dropped after one
// cycle whether or not it was acknowledged, and the payload is reloaded
// whenever `start` is asserted -- including while a request is outstanding, so
// the far domain can sample a value the source has already replaced.
module cdcf_hs_bug (
    input        clk,
    input        start,
    input        ack,
    input  [7:0] din,
    output reg       req,
    output reg [7:0] data
);
    initial begin req = 1'b0; data = 8'd0; end
    always @(posedge clk) begin
        if (start)
            data <= din;               // moves under an outstanding request
        req <= start;                  // one-cycle pulse, ignores ack
    end
endmodule
