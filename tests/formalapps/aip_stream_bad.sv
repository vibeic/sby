// The same producer with the two classic valid/ready violations: it withdraws
// valid on an abort instead of waiting for the handshake, and it reloads the
// payload while the consumer is stalling.
module stream_src (
    input  wire       clk,
    input  wire       ready,
    input  wire       push,
    input  wire       abort,
    input  wire [7:0] din,
    output reg        valid = 1'b0,
    output reg  [7:0] data  = 8'd0
);
    always @(posedge clk) begin
        if (push)
            data <= din;

        if (valid && ready)
            valid <= 1'b0;
        else if (abort)
            valid <= 1'b0;
        else if (push)
            valid <= 1'b1;
    end
endmodule
