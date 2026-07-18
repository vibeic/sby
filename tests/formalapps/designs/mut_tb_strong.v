// STRONG assertion suite: fully specifies both output bits of the XOR.
// Used both as the graded suite (100% mutation score) and as the reference
// oracle that defines which mutations are real (behaviour-changing) bugs.
module tb(input [1:0] a, input [1:0] b);
    wire [1:0] y;
    dut u(.a(a), .b(b), .y(y));
    always @* assert (y == (a ^ b));
endmodule
