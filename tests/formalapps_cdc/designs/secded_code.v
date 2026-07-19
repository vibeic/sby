// Extended Hamming (8,4) SECDED safety mechanism (minimum distance 4):
// detects ALL single- and double-bit faults (and triple), unlike single parity.
// code[7:0] = {p0, p3, p2, p1, d3, d2, d1, d0}
module enc(input [3:0] data, output [7:0] code);
    wire d0 = data[0], d1 = data[1], d2 = data[2], d3 = data[3];
    wire p1 = d0 ^ d1 ^ d3;
    wire p2 = d0 ^ d2 ^ d3;
    wire p3 = d1 ^ d2 ^ d3;
    wire p0 = d0 ^ d1 ^ d2 ^ d3 ^ p1 ^ p2 ^ p3;   // overall parity
    assign code = {p0, p3, p2, p1, d3, d2, d1, d0};
endmodule

module chk(input [7:0] code, output err);
    wire s1 = code[0] ^ code[1] ^ code[3] ^ code[4];
    wire s2 = code[0] ^ code[2] ^ code[3] ^ code[5];
    wire s3 = code[1] ^ code[2] ^ code[3] ^ code[6];
    wire s0 = ^code;                               // overall parity check
    assign err = s1 | s2 | s3 | s0;
endmodule
