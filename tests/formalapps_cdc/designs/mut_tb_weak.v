// WEAK assertion suite: only checks output bit 0.  Any mutation confined to
// bit 1 changes behaviour (the strong oracle catches it) but survives this
// suite -> a real mutation-coverage escape.
module tb(input [1:0] a, input [1:0] b);
    wire [1:0] y;
    dut u(.a(a), .b(b), .y(y));
    always @* assert (y[0] == (a[0] ^ b[0]));
endmodule
