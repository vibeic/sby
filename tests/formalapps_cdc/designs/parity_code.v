// Single even-parity safety mechanism over a 4-bit payload.
// codeword = {parity, data[3:0]}, parity = ^data  (5-bit codeword, distance 2).
// Detects every single-bit fault; CANNOT guarantee 2-bit faults.
module enc(input [3:0] data, output [4:0] code);
    assign code = {^data, data};
endmodule

module chk(input [4:0] code, output err);
    assign err = ^code;          // valid even-parity codeword -> ^code==0
endmodule
