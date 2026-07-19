// The same pointer published as BINARY.  Every structural CDC check passes --
// the synchroniser on the far side is textbook-correct -- but 0011 -> 0100
// changes three bits at once, and the destination can latch a pointer value
// the source never held.  This is the classic async-FIFO corruption bug.
module cdcf_gray_bug (
    input        clk,
    input        inc,
    output [3:0] ptr
);
    reg [3:0] bin = 4'd0;
    always @(posedge clk)
        if (inc) bin <= bin + 4'd1;
    assign ptr = bin;
endmodule
