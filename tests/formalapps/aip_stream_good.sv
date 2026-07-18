// A compliant valid/ready producer: once valid is raised it stays up until
// the consumer takes the beat, and the payload does not move underneath it.
module stream_src (
    input  wire       clk,
    input  wire       ready,
    input  wire       push,
    input  wire [7:0] din,
    output reg        valid = 1'b0,
    output reg  [7:0] data  = 8'd0
);
    always @(posedge clk) begin
        if (valid && ready)
            valid <= 1'b0;
        else if (!valid && push) begin
            valid <= 1'b1;
            data  <= din;
        end
    end
endmodule
