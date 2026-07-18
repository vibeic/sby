// An async-FIFO write pointer published to the other clock domain as GRAY
// code: successive values differ in exactly one bit, so a synchroniser that
// resolves each bit independently can only ever land on the old value or the
// new one.
module cdcf_gray_ok (
    input        clk,
    input        inc,
    output [3:0] ptr
);
    reg [3:0] bin = 4'd0;
    always @(posedge clk)
        if (inc) bin <= bin + 4'd1;
    assign ptr = bin ^ (bin >> 1);
endmodule
