// The same crossing with the pointer published as registered GRAY code: the
// conversion happens before the flop, so the crossing signal comes straight
// off a register (no combinational glitch path) AND successive values differ
// in exactly one bit.  Structurally identical to the binary version; the
// difference is only visible to the functional proof.
module cdcf_ptr_gray (
    input        clk_a,
    input        clk_b,
    input        inc,
    output [3:0] ptr,
    output [3:0] ptr_sync
);
    reg [3:0] bin  = 4'd0;
    reg [3:0] gray = 4'd0;
    wire [3:0] bin_next = inc ? bin + 4'd1 : bin;
    always @(posedge clk_a) begin
        bin  <= bin_next;
        gray <= bin_next ^ (bin_next >> 1);
    end
    assign ptr = gray;

    reg [3:0] s1 = 4'd0, s2 = 4'd0;
    always @(posedge clk_b) s1 <= gray;
    always @(posedge clk_b) s2 <= s1;
    assign ptr_sync = s2;
endmodule
