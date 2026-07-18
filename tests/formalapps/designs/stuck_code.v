// BUG: the safety mechanism's error output is accidentally tied off (a real
// and common defect - the error flag is never wired / stuck at 0).  The
// encoder is the same good parity encoder, but the checker never flags a
// fault, so even a single-bit fault goes undetected.
module enc(input [3:0] data, output [4:0] code);
    assign code = {^data, data};
endmodule

module chk(input [4:0] code, output err);
    assign err = 1'b0;           // <-- safety mechanism disconnected
endmodule
