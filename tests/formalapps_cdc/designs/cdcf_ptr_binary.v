// An async-FIFO-style pointer crossing whose SYNCHRONISER IS PERFECT: the
// pointer is registered in clk_a and captured by a clean two-stage
// synchroniser in clk_b, with nothing combinational in the path.  Every
// structural CDC check passes.  The bug is in the DATA: the pointer is binary,
// so several bits change at once and the destination can resolve a value the
// source never held.  Only the functional proof can see this.
module cdcf_ptr_binary (
    input        clk_a,
    input        clk_b,
    input        inc,
    output [3:0] ptr,
    output [3:0] ptr_sync
);
    reg [3:0] bin = 4'd0;
    always @(posedge clk_a)
        if (inc) bin <= bin + 4'd1;
    assign ptr = bin;

    reg [3:0] s1 = 4'd0, s2 = 4'd0;
    always @(posedge clk_b) s1 <= bin;
    always @(posedge clk_b) s2 <= s1;
    assign ptr_sync = s2;
endmodule
